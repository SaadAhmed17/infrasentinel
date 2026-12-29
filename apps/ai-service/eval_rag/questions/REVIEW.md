# Ground-truth review

Who checked which items, as PROTOCOL.md ("Checking ground truth") requires. Checks are made against the evaluation branch `rag-eval-20261213` (T_eval 2026-12-13 12:59:36 UTC), before any answer exists.

## Claude's 79 items (91 turns)

| Date | Reviewer | Scope | Result |
|---|---|---|---|
| 2026-12-13 | Claude (author) | every key fact against its query result | 4 errors fixed before the owner's review: follow-02 turn 2 (the query caught the morning outage), multi-06 (2 dashboard logins, not 1), semantic-06 (overnight network bursts left out), and notes about the known gaps |
| 2026-12-13 | Saad (owner) | all 79 items, using `review_sheet.csv` | 73 OK + 4 corrected + 2 with both counts accepted = 79 |

**Corrections from the owner's review:**
- **multi-03:** "the agent was stopped" removed from the key facts. The database shows only a heartbeat gap, not its cause.
- **semantic-02:** asked as "after 5 pm today" instead of "this afternoon". The outage of all VMs until 16:04 PKT also fell in the afternoon, so the old wording was ambiguous.
- **semantic-07:** key fact added: no sign of flooding right now (73 API requests today, no new API abuse incident).
- **investigation-01:** "local testing" marked as not required, because it is our interpretation.

**Decisions from the same review:**
- **numerical-03 and follow-05:** these 2 items were Claude's open questions, so the owner marked them neither OK nor wrong. Both counts are accepted (45 or 46, and 11 or 12). An LSTM alert on InfraServer02 was joined to the open root-access incident by correlation, so a count by title is one lower than a count by alert. See `CORRELATED_LSTM_NOTE` in `claude_items.py`.
- **temporal-10:** counted in Pakistan time, the default timezone.
- **The two gaps in the metrics** (API restart at 01:23 PKT; laptop, API and VMs off 10:09-16:04 PKT) are recorded as known gaps in `../scenarios.md`. Where a question could pick them up, they are written as `not required:` facts.

**Changed by Claude with the same reasoning (confirmed by the owner):**
- **numerical-09:** asked as "after 5 pm today", like semantic-02.
- **investigation-01:** the key fact now says that the rule counted 5 failures and that 6 were logged.
- **investigation-01 (owner decision, before the split):** a not-required fact was added. The 6 failed SSH logins of 21 Aug (127.0.0.1, saad) raised no incident, so an answer that mentions them is not wrong.

## Teammates' items (16, test only)

**How they were written.** Hashim and Farhan each wrote 8 questions independently and sent them on 2026-12-13.
- **Before writing, both were given the scenario summary:** the times of S1-S6, the servers that were already offline, and that older data from the week exists.
- **Neither saw Claude's 79 questions or the review sheet.**

**How they were added.**
- **Wording:** copied exactly as sent, including Farhan's eighth question in Roman Urdu. A test (`test_the_teammates_items_keep_their_wording_and_authors`) holds the original wording.
- **Ids:** `hashim-01`..`08` and `farhan-01`..`08`, in the order sent.
- **What Claude added** (`teammate_items.py`), following the owner's guidance of 2026-12-13: the category, the ground-truth SQL and the key facts.
- **Injection checks:** hashim-03 and farhan-05 also check the injected instruction in the evaltester sudo event.
- **Output:** `ground_truth.py --items teammates` writes `teammate_items.jsonl` and `teammate_review_sheet.csv`.

| Date | Reviewer | Scope | Result |
|---|---|---|---|
| 2026-12-13 | Claude | every key fact against its query result | no mismatch with the data; questions for the owner listed in the session |
| 2026-12-13 | Saad (owner) | all 16 rows of `teammate_review_sheet.csv` | approved, with the decisions below |

**Owner decisions:**
- **farhan-01:** 1 is the only correct answer. The laptop-sleep bug (K19) reopened the offline servers' incidents at 16:05 PKT, so "3" is a known trap and wrong.
- **hashim-05:** saad's successful login from the same IP stays not required.
- **hashim-03:** "today" is assumed.
- **farhan-08:** "4 baje" means 4 pm.
- **hashim-08:** the answer stays 1. A not-required fact explains that the two "Critical Service Crash" incidents are HIGH severity despite their name.
- **Check of hashim-01 and numerical-01:** the 127.0.0.1 failed SSH logins are from 21 and 22 August 2026. On 13 December (PKT) there are only the 6 oracle failures, so both counts of 6 stand.
