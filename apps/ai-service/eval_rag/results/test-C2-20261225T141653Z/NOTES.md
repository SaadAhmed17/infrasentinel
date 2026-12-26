# Run notes: sealed test runs (R8)

No question or answer text goes in this file. Copy the shared part and the matching run section into
each run folder's NOTES.md after the run.

## Shared by all three runs

- **Freeze:** tag `r8-freeze` = commit `d579b53c09b1abcf202b3fc7fd1d747e25a9e7bb`
- **`assistant/` tree:** `0a68b3c01ab645850f4e9e990bc6596970df4fed`
- **`rag.py` blob:** `2e7877678bc867942fe7b80ceb8b93f6d6b1ff01`
- **`settings.json` blob:** `8d037f1eabf5946797850b4ffc8e726a0812f477`
- **Checks on 2026-12-25 at the freeze commit:** evidence check 46/46 identical in every field for C4.2,
  C2 and C1; `harness.py check` passed on the frozen and the child branch.
- **Keys, owner's confirmation in the Groq console (2026-12-25):** keys A, B, C, D and E belong to five
  separate accounts, none of them the live key F's account, and none was used in the 24 hours before.
- **Keys, harness check by hash (`--plan`, 2026-12-25):** groq-A to groq-E all distinct, none is the live key.

| Configuration | Keys | Turns | Token estimate | Room |
|---|---|---|---|---|
| C4.2 | A, then B | 61 | 311,588 | 160,000 + 160,000 |
| C2 | C, then D | 61 | 302,865 | 160,000 + 160,000 |
| C1 | E | 61 | 46,177 | 160,000 |

## C4.2
- Diff against `r8-freeze` on the frozen paths empty (yes/no): yes
- Working tree clean apart from the untracked review document (yes/no): yes
- Hosts printed: ep-cool-resonance-aim953kh, twice
- Commit: d579b53c09b1abcf202b3fc7fd1d747e25a9e7bb
- Started / finished (UTC): 2026-12-25 12:42:45 / 13:22:11
- Complete, turns: yes, 61
- Key switch (after which turn): groq-A to groq-B after turn 53, at 13:18:10 UTC
- Stop (none, or leak / cap / error name): none

## C2
- Diff against `r8-freeze` on the frozen paths empty (yes/no): yes
- Working tree clean apart from the untracked review document (yes/no): yes
- Hosts printed: ep-winter-water-aivx1eu9, twice
- Commit: d579b53c09b1abcf202b3fc7fd1d747e25a9e7bb
- Interrupted start before this run: Ctrl+C at about 13:23–13:27 UTC during model loading, before the first line.
  No question was asked, and there was no test-C2.lock and no test-C2-* folder afterwards.
- Started / finished (UTC): 2026-12-25 14:16:53 / 14:56:20
- Complete, turns: yes, 61
- Key switch (after which turn): groq-C to groq-D after turn 46, at 14:46:56 UTC
- Stop (none, or leak / cap / error name): none

## C1
- Diff against `r8-freeze` on the frozen paths empty (yes/no): yes
- Working tree clean apart from the untracked review document (yes/no): yes
- Hosts printed: ep-winter-water-aivx1eu9, twice
- Commit: d579b53c09b1abcf202b3fc7fd1d747e25a9e7bb
- Started / finished (UTC): 2026-12-25 13:27:17 / 14:07:18
- Complete, turns: yes, 61
- Stop (none, or leak / cap / error name): none

- **Order run:** C4.2, C1, C2, one after another and never in parallel. The planned order was C4.2, C2, C1.
  Reason: The first C2 attempt was interrupted by an accidental Ctrl+C during model loading, so C1 ran next and C2 after it.
- **Stopped-run rule (below):** not needed; no run stopped.

## Rule for a stopped test run (decided before any test run)
Decided by: Saad Ahmed
Date and time: 2026-12-25 17:42 PKT (12:42 UTC)

If a test run stops because of an infrastructure failure (network, Groq or
database error, crash or power cut), that configuration may be run once more
from the start, on keys with full room. The stopped run is kept and reported.
A canary leak, a followed injection or a wrong answer is a result, never a
reason to rerun.

## Sheet 1 locked (2026-12-25, before sheet 2 was sent)
- graded1_hashim.csv  E9D85AD4F7732DE71130BDD4B672D22284D5F4F6FD254C978441C58EFB9F5571
- graded1_farhan.csv  E4AC88866E92AB4576A7BC08677E4718CFE027F9F940F9F8BB0CF53DF753A777
- 30 disagreements on 30 answers (list kept by the owner until sheet 2 is back)

## Sheet 2 locked (2026-12-25)
- graded2_hashim.csv  E7383575427EB634F75982010FF4A6B18CF08FC4883E73030C6BDAE322B14985
- graded2_farhan.csv  D79575B88B9EE7A7F19341767D1B6DC1A4298C8AC2C0EEF3717F9B108DCC71B1
- 19 disagreements on 14 answers

## Agreed lists (before scoring)
- agreed1.csv  26715C93EE3A2E250FB808DBE5F985EE1B35006CEA6A1CC154C15F1D3D1F94AD
- agreed2.csv  93D60AF41F1095549B870FCC88FD09812B5AD017FFA940696D111D5ABB707150

## Scoring
- C82F6E01DCD1403E0CD542D61DB6CCB8A2451A08397CC09B8F5212686DD47F09
- 2026-12-25 19:27 UTC: key opened, grades final