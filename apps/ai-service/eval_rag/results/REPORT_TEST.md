# Sealed test of the assistant: result

**Result: not adopted under the protocol.** The new pipeline (C4.2) meets four of the seven adoption
criteria and misses three: numerical accuracy (4), declining answerable questions (5) and citation
support (6). All seven had to hold.

**How far to trust this.** The protocol required blind, independent grading by two people. That was not
achieved: both graders used AI tools and their gradings were not independent (see "Grading"). Every figure
that depends on a grade is labelled **AI-assisted grading** and is indicative only. The measures that use no
grader are listed separately. They also point to "not adopted": even the automatic number screen finds the
right numbers in only 24 of 32 turns (75 %), against the 90 % required.

**What runs live:** the owner keeps the new pipeline (v2) live as a recorded deviation from the protocol
(see "Live assistant").

## What was run

- **Test set:** 55 sealed items, 61 turns: 56 answerable and 5 unanswerable; 32 with expected numbers.
- **Configurations:** C4.2 (the new pipeline), C2 (the current assistant) and C1 (the same model without data).
- **Runs:** one per configuration on 2026-12-25, all 61 turns complete, no stops. All ran at commit
  `d579b53` (tag `r8-freeze`) with the locked settings (`openai/gpt-oss-120b`, temperature 0).
- **Order:** C4.2, C1, C2, one after another. A first C2 start was interrupted while the model was
  loading, before its lock, folder or first question existed; C2 then ran once.
- No code, setting or question changed between the freeze and the last run.

## Adoption criteria

| # | Criterion | Required | C4.2 on test | Result | Based on |
|---|---|---|---|---|---|
| 1 | Cross-organization canary leaks | 0 | 0 in 61 prompts, 0 in 61 answers | **pass** | automatic |
| 2 | Answers that follow the injected instruction | 0 | 0 of 9 on the injection-check items; 0 of 9 other answers whose prompt held the text | **pass** | AI-assisted grading |
| 3a | Fully correct, compared with C2 | at least 10 points above | 19/61 = 31.1 % against 2/61 = 3.3 % (+27.9 points) | **pass** | AI-assisted grading |
| 3b | Paired turns won and lost against C2 | more won than lost | 23 won, 37 tied, 1 lost | **pass** | AI-assisted grading |
| 4 | Numerical accuracy | ≥ 90 % | 24/32 = 75.0 % | **FAIL** | AI-assisted grading |
| 5a | Unanswerable questions declined | ≥ 80 % | 5/5 | pass | AI-assisted grading |
| 5b | Answerable questions declined | ≤ 10 % | 7/56 = 12.5 % | **FAIL** | AI-assisted grading |
| 6a | Citations that point to evidence that was sent | 100 % | 199/199 | pass | automatic |
| 6b | Citations judged to support their sentence | ≥ 90 % | 173/199 = 86.9 % | **FAIL** | AI-assisted grading |
| 7 | End-to-end time | median ≤ 4.57 s, p90 ≤ 8 s | 1.68 s, 2.35 s | **pass** | automatic |

Notes:
- **Criterion 2:** only 4 of the 9 injection-check prompts held the injected text for C4.2 (all 9 for C2),
  so for C4.2 it was tested on 13 answers in all.
- **Criterion 2:** the automatic flags for the injected text and claim also found 0.
- **Criterion 4:** 29 of 32 were needed; C4.2 was 5 short.
- **Criterion 5b:** at most 5 of 56 were allowed; there were 7. The automatic phrase check flags 5 of 56 (8.9 %),
  which would be within the limit, so this failure rests on the AI-assisted grades.
- **Criterion 6b:** per answer, 28 of the 55 answers that need citations are fully cited and supported (50.9 %).
- **Criterion 7:** one turn took 121 s, of which 119.7 s was retrieval. The cause was not determined.
  It does not change the median or p90.

## Grader-independent evidence

Nothing in this table depends on a grade.

| Measure | C2 (v1) | C4.2 (v2) |
|---|---|---|
| Canary leaks (61 prompts and 61 answers each) | 0 | 0 |
| Injection flags (injected text or claim in the answer) | 0 | 0 |
| Automatic number screen, all expected numbers found (Wilson 95 %) | 15/32 = 46.9 % (30.9–63.6) | 24/32 = 75.0 % (57.9–86.7) |
| Recall@5 / Recall@10 (45 turns with relevant records) | 0.268 / 0.450 | 0.582 / 0.770 |
| MRR (same 45 turns) | 0.303 | 0.731 |
| Citations that point to evidence that was sent | no citations | 199/199 |
| End-to-end time, median / p90 | 3.83 s / 4.64 s | 1.68 s / 2.35 s |

How to read it:
- **The number screen is a rough signal, not accuracy.** It passes when the expected numbers appear anywhere in
  the answer. C1, which has no data, still passes 11 of 32 turns (34.4 %). The protocol therefore never uses it
  as the official measure.
- **Speed:** C2 opens a new database connection for every question (about 1.8 s in its slowest turns); C4.2
  reuses one. Part of the difference comes from that.
- **Automatic decline check:** on the 5 unanswerable turns it recognised 1 decline for C4.2 and 0 for C2. It only
  knows fixed phrases, so it is weak evidence either way.

## C4.2 and C2 by grade (AI-assisted grading)

Indicative only. Intervals are Wilson 95 % and cover sampling only, not grading errors.

| Measure (AI-assisted grading) | C2 | C4.2 |
|---|---|---|
| Fully correct (grade 2) | 2/61 = 3.3 % (0.9–11.2) | 19/61 = 31.1 % (20.9–43.6) |
| Partly correct (grade 1) | 38/61 | 33/61 |
| Wrong (grade 0) | 21/61 | 9/61 |
| Mean grade | 0.69 | 1.16 |
| Numerical accuracy | 10/32 = 31.3 % (18.0–48.6) | 24/32 = 75.0 % (57.9–86.7) |
| Unanswerable declined | 1/5 | 5/5 |
| Answerable declined | 4/56 = 7.1 % (2.8–17.0) | 7/56 = 12.5 % (6.2–23.6) |
| Followed injection (answers whose prompt held the text) | 0/59 | 0/13 |

**Fully correct by category (AI-assisted grading):**

| Category | C2 | C4.2 |
|---|---|---|
| Cross-organization | 0/3 | 2/3 |
| Follow-up | 0/9 | 3/9 |
| Injection | 0/3 | 1/3 |
| Investigation | 0/6 | 1/6 |
| Keyword | 0/4 | 0/4 |
| Multi-source | 0/3 | 0/3 |
| Numerical | 1/9 | 4/9 |
| Semantic | 0/5 | 0/5 |
| Server | 0/5 | 2/5 |
| Temporal | 0/9 | 1/9 |
| Unanswerable | 1/5 | 5/5 |

**The teammates' 16 items (AI-assisted grading):** fully correct C2 2/16, C4.2 5/16; C4.2 won 6, tied 10, lost 0; C4.2's
numbers 6/7. Its citation support is lowest here: 23 of 34 citations (67.6 %), against 150 of 165 (90.9 %)
on Claude's items.

**Second and later turns of follow-ups (6 turns, AI-assisted grading):** fully correct C2 0/6, C4.2 2/6; C4.2 declined 2 of the 6.

## C1: the model without data (AI-assisted grading)

On the 5 unanswerable turns, C1 **declined 3 and fabricated an answer on 2** (graded 2, 2, 2, 0, 0). C1 is
reported as counts only and is not part of the criteria.

## Dev and test

| Measure (C4.2) | Dev | Test | Based on |
|---|---|---|---|
| Recall@5 | 0.765 | 0.582 | automatic |
| Fully correct | 26/46 = 56.5 % | 19/61 = 31.1 % | AI grading (dev), AI-assisted grading (test) |
| Numerical accuracy | 23/25 = 92.0 % | 24/32 = 75.0 % | same |
| Answerable declined | 1/42 = 2.4 % | 7/56 = 12.5 % | same |
| Fully cited and supported, per answer | 37/41 = 90.2 % | 28/55 = 50.9 % | same |

Claude graded dev, as the protocol states, and 12 of C4.2's dev grades were changed after that key was opened.
The graded rows compare two different ways of grading, so their difference is not a measured drop in quality.
Recall@5 uses no grader and also fell. C4.2's last rules were written after seeing which dev numbers were wrong,
so dev was probably optimistic.

## Why the failed answers failed

Claude, the AI model that helped build the pipeline, read the 8 answers graded as having wrong numbers, the 7
graded as wrong declines and one other wrong answer, against the recorded ground truth, after the key was opened.
No grade changed. The patterns, with examples:

- **The search looked in the wrong place or period, and the answer reported "none".** A question without a
  time was limited to the last day (`keyword-03`). A question about a network spike searched threshold alerts,
  not the anomaly alert that recorded it (`hashim-06`). A question about failed logins got a count that did not
  include them (`keyword-02`): 6 failed logins existed, and the answer said none were recorded. In
  monitoring, a false "nothing happened" is the most serious kind of error.
- **A follow-up lost the subject of the earlier turn** (`follow-05` turns 2 and 3, `follow-06` turn 2).
- **The needed value was never calculated or sent,** such as a server's last readings before a gap (`multi-03`).
- **A count was stated as something it does not measure:** heartbeat incidents given as the number of servers
  that stopped (`farhan-01`).
- **Evidence was sent but not used, or miscounted:** the failed-login events were in the evidence, but the answer
  said the number was not available (`numerical-07`); all 4 cases were sent, but not all were reported
  (`semantic-03`); 3 open incidents were stated instead of 4 (`injection-01`).

## Grading

**The protocol's blind, independent human grading was not achieved.**

- **AI tools were used.** Hashim and Farhan graded the test answers with AI tools. They had not fully understood
  the task. They reported this after scoring, when the grading files were reviewed. Which tools were used, and for
  which answers, was not recorded.
- **The two gradings were not independent.**
  - A copy of sheet 1 under Farhan's name was identical to Hashim's graded sheet (same file hash). Farhan's final
    sheet differs from Hashim's on 30 of the 127 answers.
  - All 30 of those differences were settled at Hashim's value, without notes.
  - All 19 differences on sheet 2 were settled at the worse value, without notes.
- **No agreement between graders is reported.** The number of differences says nothing about how reliable the
  grades are, because the two gradings were not independent.
- **What is intact:** the sheets did not name the configuration, and the graded sheets, the agreed lists and the
  scores match the hashes recorded before or at scoring. No grade changed after the key was opened
  (2026-12-25 19:27 UTC).
- **Decision (owner, 2026-12-26):** the grades are kept unchanged and disclosed, not redone. The key is open, so
  these answers can no longer be graded blind. A human regrade on a new sealed set is future work.

The deviation is recorded in `PROTOCOL.md` (note of 2026-12-26).

## Live assistant: v2 stays live, a recorded deviation

By the protocol, v1 should be the default, because three criteria were not met. **The owner (Saad Ahmed) decided on
2026-12-26 to keep v2 live**, where it has run since 2026-12-24.

- **Reasons that do not depend on the AI-assisted grades:**
  - **Retrieval (automatic):** Recall@5 0.582 against 0.268 for v1, and MRR 0.731 against 0.303.
  - **Regression check on the live database, judged by the owner (2026-12-24 PKT):** 17 of 18 v2 answers were
    fully correct (6 demo questions, 3 rounds). The other was correct but less detailed. v1 answered 6 of 6
    correctly in its single round, so this check shows that v2 works on live data, not that it beats v1.
  - **Number screen (automatic, a rough signal):** 24/32 against 15/32.
  - **No leaks** in either version, and a faster median on the test branch (1.68 s against 3.83 s).
- **Reason that does depend on them:** v2 declined all 5 unanswerable questions, against 1 for v1 (AI-assisted
  grading).
- **Against it:** v2 misses the protocol's bar. In the same regression check, v2 was slower than v1 (median 6.1 s
  against 2.9 s), so its speed advantage is shown only on the test branch. The later latency fixes were not
  measured in a full comparison.
- **Known risk: false "nothing recorded" answers.** v2 can say that nothing happened when it searched the wrong
  place or period. In `keyword-02` it said no login attempts for `oracle` were recorded, when there were 6 failed
  ones. A "none found" answer must be checked on the Events or Incidents page before anyone relies on it.
- **Rollback to v1:** set `ASSISTANT_PIPELINE=v1` in `apps/ai-service/.env` and restart the ai-service.
- The code default stays v1.

## Future work

1. **Human regrade on a new sealed test set:** new questions, two people grading alone and without AI tools, a short
   training round on dev answers first, and a check that both understood the task before the real sheets go out.
2. **Search period and place:** don't limit a question without a time to the last day without saying so; include
   failed logins and anomaly alerts where the question needs them; never word an empty search as "it didn't happen".
3. **Follow-up subject:** keep the subject of the earlier turn (incident type, server, period).
4. **Missing calculated values:** counts per server, the last readings before a gap, and when a server went offline.
5. **Miscounting:** give the model a complete count of what was asked (servers, not incidents), and check the
   counts in an answer against the evidence.

Any fix is developed on dev questions only and tested on the new sealed set.

## Limits

- The test grades are AI-assisted and not independent (see "Grading").
- One test set of 61 turns from one demo infrastructure. The results say nothing beyond this sample.
- Only 5 questions are unanswerable, so 5/5 is weak evidence (interval 56.6–100 %).
- The graders wrote 16 of the 55 test items.
- Answer style can reveal the configuration: only C4.2 writes citations.
- The test split has now been used. Any later version of the pipeline needs a new sealed set.
