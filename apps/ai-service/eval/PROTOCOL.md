# Stage 2 labelling protocol

How fault, benign-busy and normal periods are produced and labelled for the LSTM evaluation (Stage 2, M1). The plan and decisions are in [docs/DEVELOPMENT_PLAN.md](../../../docs/DEVELOPMENT_PLAN.md) (Stage 2).

## Ground rules
- **After T0 only.** Every label must start after its server's T0 (the frozen models' `data_end`, about 2026-12-05 19:16 UTC). `plan`, `run`, `normal` and `validate` all enforce this.
- **The frozen models are not retrained** until the Stage 2 evaluation is finished.
- **One VM under load at a time.** Schedule slots are global, and each slot belongs to one VM.
- **Never edit label files by hand.** If a period went wrong, leave its row and record the problem in `docs/PROGRESS.md`.
- **Dry-run labels** (`split: "dryrun"`) never go into `labels/dev.jsonl` or `labels/test.jsonl`.
- **The test split stays sealed.** Generate the test schedule only after the M5 criteria are written down and locked.

## The host laptop (all 3 VMs and the API run on it)
For the whole session (fault slots **and** normal periods):
1. **Keep it plugged in, and disable sleep and hibernation.** If the host sleeps, all VMs pause and the data gets gaps. In an admin PowerShell:
   ```powershell
   powercfg /change standby-timeout-ac 0
   powercfg /change hibernate-timeout-ac 0
   ```
   Also keep the lid open, or set "When I close the lid" to *Do nothing*, and pause Windows Update for the session.
2. **Keep the host lightly used.** Host activity shows up on all 3 VMs at once, because they share its CPU, memory and disk. Avoid games, builds, large downloads, video calls, antivirus scans and VM snapshots. A browser left idle is fine.
3. **Keep the API running** for the whole session. The VMs use it for their clock measurements, and the agents need it to deliver metrics.
   - Run it from a build (`node dist/main`), not in watch mode.
4. **Keep at least 15 GB free on the laptop drive that holds the VMs, and pause OneDrive syncing.**
   - The VM disks grow on the host as the VMs write.
   - In dev part 2 the host disk filled up, and VMware paused VM2 and VM3 mid-fault.
   - The disk fault now overwrites one 512 MB file in place. Each disk event can grow a VM's disk by at most about 512 MB.
   - The script can only check the VM's own free space (it needs 2 GiB). It can't see the laptop's, so check that by hand.

## The VMs
- Hostnames are `server1`, `server2` and `server3`. The agent env file on VM N is `~/agent/.env.serverN`.
- **`--server` must match the env file.** `InfraServer0N` must be paired with `.env.serverN`, otherwise the script refuses to start.
- **The script reads only `API_URL`** from the env file. It never reads `API_KEY`, and VMs never get `DATABASE_URL`.
- **The metrics agent must be running** on every VM for the whole session.
- **No manual commands on any VM during a session.** Use `tmux` so a dropped SSH session doesn't stop the script.

## Clock alignment
- **How labels are timed.** Labels are in **API time**, taken from the HTTP `Date` header of `GET <API_URL>/health`.
  - The API answers 404, which is fine: only the header is needed.
  - `/health` is excluded from API request logging, so probes create no `API_REQUEST` events.
- **How the offset is measured.** 12 probes are timed by bisection, and each one narrows the guaranteed interval. The result is typically ±0.01 s on a local network.
  - Each label stores the offset and its bound at both the start and the end of the event.
  - An event is refused if the bound is wider than ±1 s.
- **Metric time vs API time.** Run `python eval/clock_check.py --api-url <same API_URL as the VMs> --record --note "<session> start"` on the laptop at the start and end of each session.
  - It measures `Metric.timestamp − API time` from each server's last heartbeat.
  - Measured on 2026-12-05: **+0.23 s** on all three servers, which is one database round trip. No correction is needed.
  - `Metric.timestamp` is stamped by the API host's clock (the laptop), not by Neon, so labels and metrics share one clock.
  - The VMs reach the API at the VMware host address on port 3001 (their `API_URL`). Pass only the URL to `--api-url`, not `API_URL=...`.
  - If the verdict ever says CHECK, M3 must correct label times.

## Fault catalogue (dev: 36 fault slots = 3 VMs × 6 types × 2 intensities)
| Type | Low | High | How |
|---|---|---|---|
| cpu | 2 cores at 40 % | 2 cores at 90 % | `stress-ng --cpu 2 --cpu-load P` |
| memory | 10 % of RAM | 20 % of RAM | `stress-ng --vm 1 --vm-bytes N --vm-hang 0` (allocate and hold) |
| memory_ramp | rising to 10 % of RAM | rising to 20 % | built-in worker: linear rise over the first 80 % of the event, then held (memory leak) |
| disk | 5 MB/s writes | 40 MB/s writes | built-in writer: writes fsync'd blocks to a temp file, then deletes it |
| network | 1 MB/s | 20 MB/s | built-in loopback TCP transfer (the agent's counters include `lo`) |
| combined | CPU 50 % + memory 10 % + network 5 MB/s | CPU 70 % + memory 15 % + network 10 MB/s | all three at once |

Memory sizes were lowered from 15 %/30 % after the M1 dry runs: the 1915 MiB VMs (VM1, VM3) could not hold 30 % above the 200 MiB floor. 20 % (383 MiB there) needs at least 583 MiB available, so check `free -m` on each VM before a session.

- **Duration.** Each fault lasts 180–300 s, chosen by the seed, inside a 15-minute slot, which leaves at least 10 minutes of cooldown.
- **Refusal rules.** An event is refused, skipped and **not labelled** if:
  - it would leave less than 200 MB of memory available;
  - disk free space is under 2 GiB;
  - it would run longer than 600 s;
  - its slot started more than 60 s ago;
  - it isn't after T0.
- **Benign-busy.** There are 2 slots per VM. Each is one of: a 500 MB file write and copy, a gzip archive of the Python standard library, or compiling a copy of the standard library. All run without `sudo`. They are labelled `benign_busy` and **count as normal** when scoring (decision 1b).
  - **Dev parts 1–3 ran each task once, which took only 2–12 s.** The benign redo part (`plan --redo-benign --name b1`) repeats each benign slot on the same VM with the same type, for 180–300 s (seeded). The task repeats until the time is up and may overrun by one repeat, about 15 s at most.
  - **Repeats reuse the same disk blocks**, so the VM disk doesn't grow on the laptop:
    - the copy overwrites one 500 MB file in place, and the archive does the same with one archive file;
    - the compile task copies and compiles once, then keeps compiling in memory.
  - **The redo events get new ids** (`dev-s42-b1-NN`), and each label row names the short event it replaces in `supersedes`.
- **Neighbour stress.** The other VMs' readings during a fault are not labelled here. M3 derives `neighbor_stress` from the fault rows and leaves them out of scoring.

## Running a fault session
1. **Laptop:** run the clock check with `--record`.
2. **Laptop:** generate the schedule and commit it:
   ```
   python eval/inject_faults.py plan --split dev --seed 42 --start <UTC> [--parts 2 --part 1]
   ```
   The full dev schedule is 42 slots, about 10.5 h. `--parts` splits it into sessions without changing the event set.
3. Copy the schedule JSON to `~/infrasentinel-eval/` on each VM.
4. **On each VM, inside tmux, before the first slot:**
   ```
   python3 ~/infrasentinel-eval/inject_faults.py run --server InfraServer0N --env-file ~/agent/.env.serverN --schedule ~/infrasentinel-eval/<schedule>.json
   ```
   Each VM runs only its own slots and writes `~/infrasentinel-eval/labels/<split>-InfraServer0N.jsonl`.
   - **A skipped slot** can be repeated at the end of a later part, with `plan ... --part 2 --extra <event id>`. It keeps its id and is marked `"rescheduled": true`. `plan` refuses if this would stress the same VM twice in a row.
   - **Starting the next part while one is still running:** use a second tmux session and `--workdir ~/infrasentinel-eval/<part>`, so logs and labels don't share files. Don't replace `inject_faults.py` while any `run` **or `normal`** is active: both re-read the script file when they write a label.
5. **When the session ends:**
   - copy the three label files back and append them to `eval/labels/<split>.jsonl`;
   - run `python eval/inject_faults.py validate eval/labels/<split>.jsonl`;
   - commit;
   - run the clock check again with `--record`.

## Recording normal periods
- **Target:** at least 24 h of normal data per VM for dev, for example three nights of 8 h.
- **How:** start this on **all three VMs at the same time**, in tmux:
  ```
  python3 ~/infrasentinel-eval/inject_faults.py normal --server InfraServer0N --env-file ~/agent/.env.serverN --schedule <schedule>.json --hours 8
  ```
  The schedule file only supplies the split, the server IDs and T0.
- **During the period:** no injections, no use of the VMs, and the host laptop idle or lightly used.
- **Stopping early:** Ctrl+C ends the period early. The row is kept, with `status: "stopped_early"`.
- **No overlap with fault slots:** a normal period must not overlap any fault or benign slot, or the 10 minutes after one. `validate` checks this.

## Label row (JSON Lines, one row per event)
| Field | Meaning |
|---|---|
| `schema`, `id`, `split` | Format version 1, a unique event id, and `dev`, `test` or `dryrun` |
| `schedule_id`, `schedule_sha256`, `script_sha256` | Which schedule and which script version produced the row |
| `server_id`, `server_name`, `hostname` | Database server id, `InfraServer0N`, and the VM's hostname |
| `kind`, `fault_type`, `intensity` | `fault` / `benign_busy` / `normal`; the type; `low` / `high` |
| `command`, `planned_duration_s` | What ran; commands joined with `+` were started together |
| `start_vm_utc`, `start_offset_s`, `start_offset_err_s`, `start_api_utc` | VM clock, API−VM offset ± bound, and the resulting API time at the start |
| `end_vm_utc`, `end_offset_s`, `end_offset_err_s`, `end_api_utc` | The same at the end |
| `status`, `exit_code`, `dry_run` | `completed` / `aborted` / `timeout` / `failed` / `stopped_early` |

Evaluation uses `start_api_utc` and `end_api_utc`, compared with `Metric.timestamp`. All times are naive UTC with milliseconds.
