# Test grading, 2026-12-25: AI-assisted and not independent

The grades of the sealed test runs `test-C4.2-20261225T124245Z`, `test-C2-20261225T141653Z` and
`test-C1-20261225T132717Z`. **They are indicative only.** The protocol required blind, independent grading by two
people. Hashim and Farhan used AI tools, and their gradings were not independent. They reported the AI use after
scoring. The grades are kept as they were scored (`PROTOCOL.md`, note of 2026-12-26; `../REPORT_TEST.md`,
"Grading").

## Files

| File | What it is |
|---|---|
| `sheet1.csv` | Sheet 1 as generated, no marks: 127 answers (C4.2 61, C2 61, C1's 5 unanswerable turns), configuration not named |
| `sheet2.csv` | Sheet 2 as generated, no marks: C4.2's 59 model-written answers with their evidence |
| `graded1_hashim.csv`, `graded1_farhan.csv` | The returned copies of sheet 1 |
| `graded2_hashim.csv`, `graded2_farhan.csv` | The returned copies of sheet 2 |
| `agreed1.csv`, `agreed2.csv` | Every difference between the two copies, with the value used |
| `key.json` | Which run wrote each answer, and the shuffle seed. Opened 2026-12-25 19:27 UTC |
| `scores.json` | Output of `harness.py score-grades` |

## What limits these grades

- Which AI tools were used, and for which answers, was not recorded.
- A copy of sheet 1 under Farhan's name was identical to `graded1_hashim.csv` (same SHA-256). It is not kept here.
  `graded1_farhan.csv` differs from Hashim's on 30 of the 127 answers.
- All 30 of those differences were settled at Hashim's value, and all 19 on sheet 2 at the worse value (one of
  them as "no agreement"). No notes explain why.
- `scores.json` holds the disagreement rates that the tool always computes. They do not measure agreement between
  graders, because the two gradings were not independent.

## SHA-256

The graded sheets and agreed lists were hashed before scoring, and the scores right after. Git keeps these files
byte for byte (`.gitattributes`), so the hashes can be checked.

| File | SHA-256 |
|---|---|
| `sheet1.csv` | `a3e69f9ba51d537af85d46be41759c5bdbd2414fba416c916e160adb2fdd97af` |
| `sheet2.csv` | `b5ba676021e394a1fdf15af216ba6acf65a82c264c34049ba50c048481e1aa65` |
| `graded1_hashim.csv` | `e9d85ad4f7732de71130bdd4b672d22284d5f4f6fd254c978441c58efb9f5571` |
| `graded1_farhan.csv` | `e4ac88866e92ab4576a7bc08677e4718cfe027f9f940f9f8bb0cf53df753a777` |
| `graded2_hashim.csv` | `e7383575427eb634f75982010ff4a6b18cf08fc4883e73030c6bdae322b14985` |
| `graded2_farhan.csv` | `d79575b88b9ee7a7f19341767d1b6dc1a4298c8ac2c0eef3717f9b108dcc71b1` |
| `agreed1.csv` | `26715c93ee3a2e250fb808dbe5f985ee1b35006cea6a1cc154c15f1d3d1f94ad` |
| `agreed2.csv` | `93d60af41f1095549b870fcc88fd09812b5ad017ffa940696d111d5abb707150` |
| `key.json` | `afbccdec36a028cc198cf96a4061cd2cccc11343026bc4be38439934b5b783e0` |
| `scores.json` | `c82f6e01dcd1403e0cd542d61db6ccb8a2451a08397cc09b8f5212686dd47f09` |

The hashes of `sheet1.csv`, `sheet2.csv` and `key.json` were taken on 2026-12-26, after scoring.
