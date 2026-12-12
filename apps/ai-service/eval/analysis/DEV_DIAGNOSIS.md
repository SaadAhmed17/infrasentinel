# Dev diagnosis of the first dev run (2026-12-10)

Read-only analysis of the first dev evaluation (`eval/results/dev-dev-20261210T070000/`), done before
any decision about settings. Nothing was re-tuned, no criterion was added, and the sealed test data
was not touched. The scripts read only the saved dev snapshot (sha256 `5e38c397…`), the dev labels,
that report, and the protected frozen models (`eval/frozen_models/`). Their output is saved in
`output/`.

Run from `apps/ai-service` with the venv active, e.g. `python eval/analysis/dev_loss_curves.py`.

| Script | Question | Output |
|---|---|---|
| `dev_loss_curves.py` | Did the 50-epoch cap stop the models while they were still improving? | `output/dev_loss_curves.txt` |
| `dev_false_alarms_drift_misses.py` | Where the LSTM's false alarms come from (VM, time, feature, cause); drift of each feature against the training rows; which faults the LSTM candidate misses and why | `output/dev_false_alarms_drift_misses.txt` |
| `dev_memory_faults.py` | Memory level during memory faults against each model's training memory range | `output/dev_memory_faults.txt` |
| `dev_zscore_memory_detections.py` | For faults the z-score candidate detected: was it already over its threshold before the fault, and which feature drove it | `output/dev_zscore_memory_detections.txt` |
| `dev_alarming_before_fault.py` | For every detector: how many detections were already over the threshold in the 3 minutes before the fault | `output/dev_alarming_before_fault.txt` |

## Findings

1. **LSTM false alarms (live setting P95 × 1, k = 1: 21 alerts in about 72 normal hours).**
   - 8 came from benign tasks, 3 from the Ubuntu update window (about 01:00–02:00 UTC) and 10 from ordinary quiet time.
   - In all 21, disk read or write rate was the feature with the largest error.
   - In ordinary normal time only 0.3–1.1 % of windows are above the threshold, against 5 % on validation by design. At one check every 30 s, that still gives several alerts a day.
2. **Drift: the VMs are much quieter than in training, but stay inside the training range** (0 % of readings outside the scaler's range).
   - CPU median is 0.5 % (training 13–18 %), and disk I/O is about 0.
   - Memory is lower: VM3 54.5 % against 81 % in training.
   - The LSTM's error in normal time is 0.8–1.06 × its validation level.
   - The z-score is hurt more: during the fault days memory sat far below its training mean, so it was already over its threshold before many faults.
3. **Faults the LSTM candidate (P99 × 1.5, k = 1) misses.**
   - It misses all 12 memory and memory-ramp faults, 4 of 6 disk faults, and the 3 low CPU faults.
   - The cause is not duration: missed faults have a median of 228 s, caught ones 261 s, against a window of about 240 s.
   - Memory faults lift memory from the low dev level into ordinary training levels. For example, VM3 went from 43 % to 64 %, which is training P8.
   - Low CPU and disk faults are weaker than the disk-I/O noise.
4. **The 50-epoch cap.** All three models had their best validation loss at epoch 50, with a new best in 7–9 of the last 10 epochs. Validation loss was still falling 4–6 % per 10 epochs, and training and validation loss stay close (no overfitting).
5. **z-score detections.** 14 of the z-score candidate's 26 detected faults were already over the threshold before the fault started; the LSTM had none. This led to the "alert already open at the fault start" column. It was added to the report after this run (revision r2) and is not a lock criterion.
