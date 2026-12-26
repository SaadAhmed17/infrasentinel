# Development Plan

Upcoming work, in priority order, with acceptance criteria. Known-issue IDs (K1…) refer to [PROGRESS.md](PROGRESS.md). Nothing here is implemented yet unless PROGRESS.md says so. Every stage requires owner approval before work starts.

## Stage 1: Security & correctness fixes (highest priority)

Small, independent fixes. Each gets its own commit and test.

| # | Task | Acceptance criteria |
|---|---|---|
| 1.1 | **K1**: stop returning `apiKey` from `getServerMetrics` (use `select`, like `listServers`) | Response has no `apiKey`; unit test asserts it; web server page still renders |
| 1.2 | **K2**: decide how null-org (pre-auth) events reach tenant rules. Options: (a) only match events whose email maps to the rule's org, (b) keep a platform-level view separate from tenant alerts | Decision recorded in TECHNICAL_DECISIONS.md; test proves org A's rule never alerts on org B's data |
| 1.3 | **K3**: copy the best weights (`copy.deepcopy(model.state_dict())`) in `train.py` | **Done** in the Stage 1 LSTM reliability package |
| 1.4 | **K4/K5**: index the incident after alerts are linked; re-index on status change | New incident's embedding content includes its alerts; status change is reflected after update |
| 1.5 | **K8**: DTO with `@IsEnum(IncidentStatus)` for the status update | Invalid status → 400 |
| 1.6 | Extend tests: tenant isolation for servers/incidents/rules, RBAC denial, incident cascade | New specs pass; consider adding `pnpm --filter api test` to CI |

## Stage 2: LSTM evaluation (plan approved 2026-12-05)

Goal: honest, reproducible numbers for the LSTM detector, measured against baselines, plus a safe retrain workflow and cold-start states. Built on the Stage 1 reliability package (gap-aware windows, deepcopy fix for K3, auto-reload for K7, stale/offline handling), which is already committed.

### Approved design (summary)
- **Labels:** git-tracked JSONL under `apps/ai-service/eval/`, written by `inject_faults.py`. Each record holds a seeded schedule, the VM clock and the database clock (`SELECT now()`) at start and end, and staggered slots. A written protocol covers normal and benign-busy periods.
- **Frozen evaluation model:** one model per server, trained up to a cutoff and not retrained during Stage 2. Order: collect dev data → tune → write the success criteria down → only then generate and collect the sealed test set.
- **`evaluate.py`** replays `score_server()` step by step. It reports:
  - event-level recall, detection latency and false alarms per server-day (the headline numbers);
  - window-level precision, recall, F1, FPR and PR-AUC;
  - an alert simulation that replays the rule engine;
  - Wilson and block-bootstrap confidence intervals.
  Output goes to `eval/results/` with all hashes. `--split test` requires `--final`.
- **Baselines:** a per-feature z-score (same training rows, same P95 calibration) and the existing `METRIC_THRESHOLD` rules.
- **Retrain workflow:** candidate → gate on dev labels → promote (archive to `history/`, atomic install) → rollback.
- **Cold-start states:** `NO_DATA`, `COLLECTING`, `READY_TO_TRAIN`, `PENDING_APPROVAL` and `ACTIVE`, carried from ai-service through NestJS to the server badge.

### Decisions (all approved as recommended)
| # | Decision | Approved choice |
|---|---|---|
| 1 | Dev vs test size | Dev: 30 fault events (10 per VM: 5 types × 2 intensities) + 24 h normal per VM. Test: 60 events + 48 h normal per VM |
| 1b | Benign-busy counts as normal | Yes (idle + benign) |
| 2 | Threshold tuning | Dev data only. Grid: percentile {95, 99} × margin {1.0, 1.25, 1.5, 2.0}. Pick the highest event recall with ≤ 1 false alarm per server-day. Lock the setting if high-intensity recall ≥ 80 %, false alarms ≤ 1 per server-day and median latency ≤ 3 min. The final value needs owner approval |
| 3 | k readings in a row | Measure k ∈ {1, 2, 3} on dev; prior k = 2 rule-engine ticks |
| 4 | First model / retrain promotion | Manual for a new server, after sanity checks. Retrains: automatic gate + one-command confirm |
| 5 | z-score during cold start | No |
| 6 | Label storage | Git-tracked JSONL |
| 7 | Old stress-ng runs in training data | Resolved by exclusion list A (below) |
| 8 | VM vs DB clock alignment | Record both clocks at each injection start and end |
| 9 | Static-rule baseline | Yes, alongside z-score |
| 10 | Shadow mode | Deferred |

### Clean training data: exclusion list A (decided 2026-12-05)
- **List A chosen.** It removes the `load_variation.sh` periods (Aug 8/9–16) and the matched manual 800M stress runs (Oct 1 and Oct 3), each with a ±10 min buffer.
  - Ranges are in [`apps/ai-service/eval/exclusions.json`](../apps/ai-service/eval/exclusions.json).
  - The analysis is in `apps/ai-service/eval/analysis/`. It needs the evidence files in `eval/evidence/` and only reads.
- **Usable hours left:**

  | VM | As trained | After list A |
  |---|---|---|
  | VM1 | 92.6 h | 71.6 h |
  | VM2 | 92.0 h | 71.9 h |
  | VM3 | 91.0 h | 69.8 h |

  All three stay above the 12 h minimum.
- **List B rejected.** List B added every other calibrated-rule hit, which removes VM3's real normal workload (VM3 down to 63.7 h).
- The 2026-12-05 15:50–17:57 UTC manual load test is **excluded from future retrains**.
- The method and its limitations are recorded in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md) (D20–D22).

### Milestones (each approved separately, own tests and commit)
| # | Milestone | Touches | Done when |
|---|---|---|---|
| M1 | Label format + `inject_faults.py` (seeded schedule, both clocks, staggering) + written protocol for normal periods | `apps/ai-service/eval/` | A dry run on 1 VM writes valid labels, and the clock offset is recorded |
| M2 | Training leaves out labelled periods + buffer | `preprocess.py`, tests | A test shows no training window overlaps any label; existing tests still pass |
| M3 | `evaluate.py`: replay, all metrics, intervals, report, `--final` lock | `eval/`, tests | Synthetic data gives the known answers, and a rerun reproduces the same report |
| M4 | `baseline_zscore.py` + static-rule baseline in the same harness | `eval/`, tests | Runs side by side on synthetic data |
| M5 | Collect dev data; tune threshold and k; write down and lock criteria | data + docs | Dev report committed; locked values recorded in TECHNICAL_DECISIONS.md |
| M6 | Generate the test schedule, collect it, **one** final evaluation | data + docs | Final report with intervals in PROGRESS.md |
| M7 | Candidate / promote / rollback | `train.py`, `promote.py`, `rollback.py`, tests | Candidate can't go live without the command; rollback is tested |
| M8 | Cold-start states through ai-service → NestJS → badge | ai-service, `anomaly.service.ts`, server page | Each state shows correctly; responses still include `error` |
| M9 | Apply the locked threshold and k to live, only if M5 changes them | `lstm_config.py`, `rule-engine.service.ts` | Separate owner approval |

M7 and M8 don't depend on M5/M6, but the frozen evaluation model must not be swapped mid-evaluation.

### Frozen evaluation models and T0 (Stage 2 freeze point)
On 2026-12-05 at 19:24 UTC, the live models were retrained with list A applied in `preprocess.py`. The Dec 5 range was extended to 19:20, and the previous models are backed up in `apps/ai-service/artifacts_backup_before_exclusions/`.

**T0** is each model's `data_end`, the last metric row loaded for training:

| Server | T0 (naive UTC) | Threshold (P95 × 1.0) | Rows excluded |
|---|---|---|---|
| InfraServer01 (`7a46cf07`) | 2026-12-05 19:16:26.997 | 0.009242 | 8,703 |
| InfraServer02 (`1015919d`) | 2026-12-05 19:16:18.206 | 0.009778 | 8,359 |
| InfraServer03 (`b7a48c13`) | 2026-12-05 19:16:24.972 | 0.012665 | 8,724 |

Everything after 2026-10-12 is excluded (the whole Dec 5 session falls inside its range), so the last reading actually trained on is from 2026-10-12.

**Rules until the Stage 2 evaluation is finished:**
- All dev and test fault labels (and normal periods) must come **after T0**.
- **These models must not be retrained.** M7 candidates may be built, but they must not be promoted.

### M1 status (2026-12-05)
- **M1 is done**: `eval/inject_faults.py`, `eval/clock_check.py`, `eval/PROTOCOL.md`, 26 tests (commits `d026832`, `7b0f947`, `d548e84`, `da7fb9a`).
- **The dry run on VM1 (InfraServer01) passed.** Details are in PROGRESS.md.
  - The script hash matched the commit.
  - The env guard refused `InfraServer02` paired with `.env.server1` (exit 2).
  - Clock offset API − VM = −0.915 s ± 0.002 s.
  - The label row passed `validate`.
- **No clock correction is needed.** `Metric.timestamp` is stamped by the API laptop's clock (Prisma `now()`), not Neon's. `Metric − heartbeat` = +0.23 s on all three servers, one database round trip.
- **Environment:**
  - The VMs are named `server1`, `server2` and `server3`, and `/etc/hosts` was fixed to match.
  - The API runs on the laptop at `http://192.168.247.1:3001` (the VMware host address); this is the VMs' `API_URL`.

### Decisions made by the owner (implemented 2026-12-06)
| # | Decision |
|---|---|
| a | **Memory faults** (memory and memory_ramp): low **10 %** of RAM, high **20 %**; keep the 200 MiB floor. Reason: VM1 has ~714 MiB available, so 30 % (575 MiB) would be refused. VM3 needed memory freed first (524 → 767 MiB available). |
| b | **Combined:** low = CPU 50 % + memory 10 % + network 5 MB/s; high = CPU 70 % + memory 15 % + network 10 MB/s. |
| c | **The dev schedule is split into 2 sessions**, seed 42: part 1 on 2026-12-07 17:00–22:15 UTC, part 2 on 2026-12-07 22:30 → 2026-12-08 04:00 UTC (re-timed from 2026-12-06, which was not run). The part-1 slot `dev-s42-001` was skipped and is repeated at the end of part 2. |

### M3 requirements: missing data and unlabelled load (decided 2026-12-08)
Dev parts 1–2 lost data to API outages and VM pauses (see PROGRESS.md). So that these gaps can never inflate or deflate the results, `evaluate.py` must:
1. **Find no-data periods** per server. A no-data period is any gap longer than `lstm_config.MAX_GAP_SECONDS` (30 s) between consecutive `Metric` rows, plus the time before the first row and after the last row of the evaluation range.
2. **Treat no-data periods as neither normal nor fault.**
   - No window is scored inside them, and they never count as true negatives.
   - False alarms per server-day use only covered time, never wall-clock time.
3. **Report an event as `unscorable` if any part of its [start, end + 200 s] window is a no-data period.**
   - It is left out of recall entirely, neither a detection nor a miss.
   - It is listed in the report with its reason.
4. **Treat the periods in `eval/labels/dev_unlabelled_load.json` the same way.** These are faults that ran without a label.
5. **Count only covered time** toward the normal-data target (24 h per VM for dev).
6. **Decide event validity from labels and run logs, never from whether the load shows in the metrics.** Filtering on metric effect would quietly drop hard-to-detect events and inflate recall.
7. **Include in every report** a coverage table: event, VM, type, intensity, and status (complete / unscorable / skipped).
8. **(Approved 2026-12-09)** A benign event that a later row names in `supersedes` is not scored as a benign-busy event. Its time counts as normal (D25).
9. **(Decided 2026-12-10, D26)** The main result simulates the live rule engine: a check every 30 s, k = consecutive checks, open-alert suppression, and a simulated alert that closes after more than 5 min without an alarm. The per-reading result is a secondary table.
10. **(Decided 2026-12-10)** Covered time is scorable time only (time where a score exists). An event with no score in [start, end + 200 s] is unscorable.
11. **(Decided 2026-12-10)** A fault is detected if at least one alarm falls in [start, end + 200 s]. A false alarm is an alert raised in normal time, with the raw alarm count next to it.

### Next steps
1. **Done: the dev fault set is complete.** Parts 1–3 produced 42 labelled events (36 faults, 6 benign) in `eval/labels/dev.jsonl`, all with complete coverage (see PROGRESS.md).
2. **Done: dev normal period.** One 24 h `normal` run per VM, 2026-12-08 22:42 → 2026-12-09 22:43 UTC. Covered time: 23.91 h (VM1), 23.91 h (VM2) and 23.87 h (VM3). With benign time (decision 1b), each VM reaches about 24.0 h (see PROGRESS.md).
3. **Done: benign redo part `dev-s42-b1`.** 6 benign events (2 per VM, 198–287 s as run) ran on 2026-12-10 05:00–06:18 UTC, all complete. `dev.jsonl` now has 51 rows. See D25.
4. **M2 implemented (2026-12-09):** `preprocess.load_training_exclusions` = list A + every label period + unlabelled load, with a 10 min buffer (D24). No retraining was run.
5. **Dev data collection is finished. M3 is done (2026-12-10):** `eval/evaluate.py` (snapshot, replay, live checks, run, report, `--final` lock), `eval/scoring.py` and `eval/eval_report.py`, tested on synthetic data only (D26).
6. **M4 is done (2026-12-10):** the z-score baseline (two std variants) and the owner-approved static rules (`eval/static_rules.json`) run in the same harness, on the LSTM's own checks, tested on synthetic data only (D27).
7. **M5 is done (2026-12-10/11):**
   - The dev snapshot, the real-alert cross-check (verdict: match), and the dev report with its r2 revision.
   - The read-only diagnosis (`eval/analysis/`).
   - The protected frozen models (D28).
   - Settings locked on dev (D29, `eval/locked_settings.json`).
   - The sealed test is planned after the presentation on 2026-12-14.
8. **K12 is fixed in the live engine (owner decision, 2026-12-12).** The fix came with the team-dev merge (DEF-15): a "for N s" rule fires only when the breaching readings cover the whole duration (give or take 15 s). It goes live when `team-dev` is brought into `develop` and the API restarts.
9. **After the presentation, before the sealed test: "engine v2" in the evaluation.**
   - Update the static-rule simulator (`eval/baseline_rules.py`) to the live engine as it now runs:
     - the K12 fix (full-duration check);
     - auto-resolve after 10 minutes clear (K13, D30);
     - the 10-minute pause after an API start (K15).
   - Update the real-alert cross-check (`eval/cross_check.py`) the same way. Re-run it on the dev period and check that the verdict is still "match" before any test data is used.
   - These are new evaluation-tool versions, written and tested on synthetic data first. The dev results already measured (engine v1) stay as they are and are labelled as such.
10. **Done (2026-12-10, about 17:15 UTC):** the owner resolved all open incidents and alerts in the UI, including the 4 stale ones (`eb5fd9fa`, `e1e4b7c0`, `4a915d75`, `ca9869b7`), after the dev snapshot and the alert file were saved. Test-data collection starts with no open alerts.

## Stage 3: Remaining attack categories

The README lists these as pending: data exfiltration, log tampering, port scanning, ransomware, insider threat, cryptomining, direct DB attack, DoS (partly covered by LSTM). The README says 9 remain but names 8; confirm the full list of 15 against the scope document.

Approach: reuse existing rule types where possible before adding new ones.
- Cryptomining and DoS: `METRIC_THRESHOLD` (CPU/load/network) plus `ANOMALY_DETECTION`.
- Data exfiltration: `NETWORK_OUT` threshold or anomaly.
- New agent events (e.g. log-file truncation, new listening ports) would follow the `ssh_log_agent.py` → `POST /log-event` → `EVENT_FREQUENCY` pattern.

**Acceptance per type:** a rule or preset exists, a controlled simulation on a VM produces an alert and incident, and the evidence is captured in PROGRESS.md.

## Stage 4: Product completeness

- Email notifications for new HIGH/CRITICAL incidents, and invitation emails (currently links are shared manually).
- Configurable CORS origin and deployment configuration (K11).
- Clean up docs: fix the README port, replace secrets in `.env.example` with placeholders and rotate any real values (K10).

## Future work: metric storage at scale (planned 2026-12-12, not started)

Not needed for the FYP's size today. Measured read-only on 2026-12-12: `Metric` has 199,208 rows (2026-08-08 onward) and takes 71 MB (37 MB of data, 35 MB of indexes); `Event` has about 119,000 rows (51 MB). At the agent's default push interval (10 s) each server adds about 8,600 rows a day, so the table grows with every server added.

Checked read-only on the same day: the Neon database offers the extensions `timescaledb` 2.31.2, `pg_partman` 5.5.0 and `pg_cron` 1.6 (none is installed yet). TimescaleDB on Neon is the Apache-licensed edition, so check which features (compression, continuous aggregates) are included before relying on them.

1. **Metric retention.** Keep raw metrics for a fixed period (for example 30–90 days) and delete older rows with a scheduled job (`pg_cron` or the API's scheduler), in batches by `timestamp`. Before choosing the period, check what needs old raw data: LSTM training reads history through `data_pipeline.py`. The Stage 2 evaluation snapshot and frozen models are stored outside the database, so they are not affected. Apply the same idea to `Event`.
2. **Partitioning.** Split `Metric` by time (monthly range partitions on `timestamp`). Dropping an old month then replaces large deletes, and queries for recent data read only recent partitions. Prisma has no partition support, so the partitions would be created in raw SQL migrations, and `pg_partman` would create each new month's partition in advance.
3. **TimescaleDB.** Its hypertables do the time partitioning automatically, and it adds retention policies and, depending on the edition, compression and continuous aggregates (for example 1-minute or 1-hour averages for the charts). Choose this **or** plain partitioning, not both.
4. **Downsampled history.** Keep minute or hour averages long after the raw rows expire, for charts covering weeks or months.
5. **Tenant column on `Metric`.** Today `Metric` reaches its organization only through `Server`, so the row-level security policy uses a join (`EXISTS`). A copied `organizationId` column (backfilled once, set at ingestion, indexed) would make that check direct. Do it together with partitioning, because both rewrite the table.
6. **Vector index for the assistant.** `IncidentEmbedding` has no vector index (95 rows, so a full scan is fine). Add an HNSW index (pgvector) once there are thousands of incidents.

**Acceptance (when started):** each step has its own plan, a test on a Neon branch first with the row counts and timings before and after, and a check that the rule engine, charts, training and assistant still work.

## Future work: assistant accuracy (planned 2026-12-26, not started)

From the sealed test (`apps/ai-service/eval_rag/results/REPORT_TEST.md`). The test questions are now spent: develop on dev questions only, then measure on a new sealed set.

1. **Human regrade on a new sealed test set.** New questions, two people grading alone and without AI tools, after a short training round on dev answers.
2. **Search period and place.** Don't limit a question without a time to the last day without saying so. Include failed logins and anomaly alerts where needed. Never word an empty search as "it didn't happen".
3. **Follow-up subject.** Keep the earlier turn's incident type, server and period.
4. **Missing calculated values.** Counts per server, the last readings before a gap, and when a server went offline.
5. **Miscounting.** Send a complete count of what was asked, and check the counts in an answer against the evidence.

Two small hardening items for saved conversations, found in the merge review (2026-12-26). Neither is a known leak: the service already checks the user before a follow-up.

- **Check the user again when a follow-up is saved.** `ConversationsService.save` updates by conversation and organization only; the user is checked earlier, in `context()`. Add the user to the update's filter.
- **Tie a conversation's user to its organization with a database key.** Today only the service checks it. Needs a migration (Neon backup branch first, tested on a branch).

**Acceptance (when started):** its own approved plan, unit tests for each fix, no regression on dev, and the seven criteria of PROTOCOL.md on the new set, graded as the protocol requires.

## Out of scope for the FYP

- Billing/subscription tiers (README: "planned for commercial launch").
