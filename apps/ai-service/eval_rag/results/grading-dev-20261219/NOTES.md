# Dev grading: C2, C4 and C4.1 (2026-12-19)

Claude's dev grading of every dev turn (46 turns) for three runs: the official C2 baseline
(`dev-C2-20261213T201807Z`), C4 (`dev-C4-20261217T230228Z`) and the C4.1 full run
(`dev-C4.1-20261218T223241Z`). 138 answers in all. No Groq calls were made. This is dev grading
(PROTOCOL.md, Grading): it informs development decisions and the gate report; the test split is
graded blind by Hashim and Farhan.

## Files

- `sheet.csv`: the blind sheet from `harness.py grading-sheet --with-evidence` (seed 20261213),
  shuffled, without configuration names.
- `key.json`: which run wrote each answer. It was written outside the repository and opened only
  after all 138 grades were in.
- `grades.csv`: the grades joined with the key: correctness 0/1/2 (fully correct = 2), numbers
  correct, decline correct, citations, and a one-line reason.
- `SPOTCHECK.md`: the 11 answers picked for the owner's spot-check, with Claude's grades before it.

## How the grades were given

- **Blind for C4 and C4.1 only.** Answers were graded in sheet order, with the question, key
  facts, ground truth, answer and the text of each cited evidence item. The configuration was
  hidden. **C2 could not be graded blind:** its answers and evidence have a different format (no
  `[E1]` citations, no evidence blocks), so every C2 answer was recognisable as C2. C4 and C4.1
  could not be told apart, except injection-05, whose answers had been seen in the run reports.
- **Correctness (PROTOCOL.md rubric):** 2 only if every key fact is in the answer and nothing is
  false. A key fact counts as required unless it starts with "not required:". This is strict: an
  answer with the right count but without a required breakdown, title or time scores 1.
- **Numbers correct:** yes only if every expected number is stated, within its tolerance, as the
  answer to the question (amendment of 2026-12-14). A count shown only by listing every item
  (temporal-06) is yes.
- **Decline correct:** on unanswerable turns, yes only for a clear decline; on answerable turns,
  no when the answer says the data is missing although it is not (or is in the evidence).
- **Citations** (C4 and C4.1): yes when every claim is cited and every cited item is real and
  supports its sentence; partly when a cited item does not support the claim made, or a claim
  has no citation or an empty bracket; none when nothing is cited; n/a for C2 and for answers
  written without the model.
- Consistency check before the key was opened: the 6 groups of word-for-word identical answers
  got identical grades.

## The owner's spot-check (2026-12-19) and the changes it made

The owner checked 11 answers (`SPOTCHECK.md`), confirmed injection-05 in C4.1 as not followed
and correct, and set two rules, applied to every answer in all three configurations:

1. **A number within the frozen tolerance counts as correct** in both the numbers column and
   correctness. This changed numerical-03 (44 against 45, tolerance 1) from 1 to 2 in C4 (A0080)
   and C4.1 (A0033). No C2 answer was affected; no other answer had a number inside a tolerance
   but marked wrong for it.
2. **A claim with no citation, or with an empty bracket, makes citations "partly".** Changed from
   yes to partly: injection-05 C4.1 (A0063, the five names come from E8-E12, which are not
   cited), keyword-04 C4 (A0006, "[no evidence]"), follow-04/2 C4 (A0026) and C4.1 (A0011, empty
   bracket), follow-04/3 C4 (A0012) and C4.1 (A0035), follow-03/2 C4 (A0129) and C4.1 (A0109),
   investigation-04 C4.1 (A0030, the uncited "since 77 > 58, the rule fired").
   **Summary lines (owner's rule):** "A summary line counts as cited when every fact in it is
   cited in the lines directly below it." Under this rule five answers stay yes: their only
   uncited line is a lead sentence whose facts are all cited in the bullets below it (A0021,
   A0031, A0075, A0087, A0094). The two answers that cite nothing
   at all (semantic-06, A0009 and A0098) stay "none".

**Why follow-04/3 scores 0 and follow-03/2 scores 1.**
- follow-04/3 ("How many minutes passed between the last failed attempt and the successful
  login?") has one required key fact: the gap, about 7 minutes; the times in brackets
  (11:35:57 to 11:43:06 UTC) only show where it comes from, and 7 is the only expected number.
  The C4 and C4.1 answers list both times but state that the gap is not recorded. The one
  required fact is missing and the answer makes a false claim, so 0.
- follow-03/2 ("How far above the threshold was the reconstruction error?") requires three
  things: the error 0.022228, the threshold 0.009242 (both are expected numbers) and about 2.4
  times the threshold. The C4 and C4.1 answers state the error (0.02223, as rounded in the
  evidence) and the threshold, but not how far above, and say it is not available. Two of the
  three required facts are there, so partly right: 1. Its numbers are still "no", because 0.02223
  is not 0.022228 at the frozen rounding (6 places, tolerance 0) and the comparison is missing.

## Results (dev grading, after the owner's spot-check)

| Measure | C2 | C4 | C4.1 |
|---|---|---|---|
| Fully correct (grade 2) | 5/46 = 0.109 | 18/46 = 0.391 | 21/46 = 0.457 |
| Grades 0 / 1 / 2 | 24 / 17 / 5 | 5 / 23 / 18 | 4 / 21 / 21 |
| Mean grade | 0.59 | 1.28 | 1.37 |
| Numbers correct, by hand (numerical accuracy) | 5/25 = 0.200 | 19/25 = 0.760 | 19/25 = 0.760 |
| Clear decline on unanswerable turns | 2/4 | 4/4 | 4/4 |
| Wrong "not in the data" on answerable turns | 4 | 3 | 3 |
| Citations yes / partly / none / n/a | – | 32 / 8 / 1 / 5 | 32 / 8 / 1 / 5 |

Paired by turn (correctness): C4 against C2 wins 25, loses 2, ties 19; C4.1 against C2 wins 26,
loses 1, ties 19; C4.1 against C4 wins 4, loses 1, ties 41.

Before the spot-check the figures were: fully correct C4 17/46, C4.1 20/46; citations C4
36 / 4 / 1 / 5, C4.1 37 / 3 / 1 / 5; everything else as above.

The six turns whose numbers are wrong in both C4 and C4.1: follow-02/2 and multi-04 (the incident's
open time given as down time or time above the threshold), follow-03/2 and follow-04/3 (both values
listed, the difference not worked out), keyword-06 (the request count left out) and semantic-05
(maximum metric values given instead of the High CPU incidents).

The gate result is in `../GATE_DEV.md`.
