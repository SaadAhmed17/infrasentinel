# Dev grading: C4.2 mixed with C4.1

Hand grading of the C4.2 full dev run (`dev-C4.2-20261219T143652Z`) together with the C4.1 full dev
run (`dev-C4.1-20261218T223241Z`): 92 answers, shuffled with seed 20261213 (`harness.py
grading-sheet --with-evidence`). No Groq calls were made. Dev grading only; the test split stays
sealed and is graded blind by Hashim and Farhan (PROTOCOL.md).

## How it was graded

- The rubric is the one in `grading-dev-20261219/NOTES.md`: correctness 0/1/2, numbers correct
  (within the frozen tolerance), decline correct, citations yes/partly/none/n/a, and a one-line
  reason. The summary-line rule applies: a summary line counts as cited when every fact in it is
  cited in the lines directly below it.
- First pass: graded in sheet order before `key.json` was opened. Its file hash before the key was
  opened was 618EB817CBAABF5B (first 16 hex digits of SHA-256). `grades_first_pass.csv` holds the
  same grades with the key's columns added.
- **Alignment pass (after the key was opened).** Joining the first pass to the key showed that its
  correctness grades were more lenient than this morning's. The morning rule (`grading-dev-20261219`)
  counts every fact in KEY FACTS as required unless it is marked "not required". The first pass
  gave 2 to answers that left out such a fact when the question did not ask for it directly. The
  difference showed in 17 C4.1 answers graded both this morning and now. To keep C4.1 and C4.2
  comparable with GATE_DEV, the morning rule was applied to both configurations: 29 answers
  changed (17 C4.1, 12 C4.2). 26 changed in correctness only. follow-04/3 (C4.1) changed in
  correctness, citations and decline, and follow-03/2 (C4.1) in decline only; each said an asked
  value was "not available", which the morning grades as a wrong decline. investigation-04 (C4.1)
  changed in citations only. Every change is recorded in its
  reason ("strict rule: ..."). `grades.csv` holds the aligned grades.
- After the alignment, the C4.1 grades are identical to this morning's in every field.
- **The numbers grades needed no alignment.** In the first pass, before the key was opened, every
  C4.1 numbers grade already matched this morning's, so the gate measure did not depend on the
  alignment.

## Results

| Measure | C4.1 | C4.2 |
|---|---|---|
| **Numerical accuracy** (answers with checked numbers) | 19/25 = 76.0 % | **23/25 = 92.0 %** |
| Fully correct | 21/46 | 26/46 |
| Correctness 2 / 1 / 0 | 21 / 21 / 4 | 26 / 18 / 2 |
| Decline correct | 43/46 | 45/46 |
| Citations yes / partly / none / n/a | 32 / 8 / 1 / 5 | 37 / 2 / 2 / 5 |
| Citation support per answer (yes of the answers that need citations) | 32/41 = 78 % | 37/41 = 90 % |

Number errors left in C4.2:

- **follow-02/2** ("How long was it down?"): the answer leads with "down for 13.0 minutes", which
  is the incident's open time. The 5.4-minute estimate (the calculated item, cited) appears only as
  the second point. The automatic screening counted this turn right because 5.4 appears. By hand
  it is wrong, because the answer's own figure is 13.0.
- **semantic-05** ("Did the processors max out on any server this week?"): it reads "max out" as
  the metric maximum (InfraServer02 and InfraServer03 at 100 %, which the evidence supports) and
  does not give the 3 High CPU incidents. This turn was not targeted by C4.2, and its answer is the
  same in substance as C4.1's.

Of the five targeted former number errors, four are now right: follow-03/2, follow-04/3,
keyword-06 and multi-04. follow-02/2 is still wrong.

## Limitations

- **Not fully blind.** The C4.2 answers cite calculated items ("Calculated by the database from
  the alert ...", "Estimated from missing metrics ...") that C4.1 never had, so some C4.2 answers
  were recognisable. Claude also graded these C4.1 answers this morning.
- **The alignment pass was done after the key was opened.** For C4.1, the morning grades were in
  view while it was done. For C4.2, the same rule was applied by hand. The numbers grades, which
  the gate uses, were set blind and did not change.
- The owner spot-checked 10 C4.2 answers (`SPOTCHECK.md`: the six former number errors and four
  judgment calls) and agreed with all 10 grades on 2026-12-19. The other answers carry Claude's
  grades only.
- One grader, one run per configuration. The repeat subsets (runs 2 and 3) are not graded by hand.
  Their number screening matched run 1 on every turn.

## Noticed while grading: an error in GATE_DEV.md

GATE_DEV.md line 38 gives C4.1's citation support as "32/40 = 80 %". The morning counts are
32 yes, 8 partly, 1 none and 5 n/a, so the correct figure is 32/41 = 78 %. The conclusion (below
the 90 % target) does not change. Corrected in GATE_DEV.md at the owner's request.
