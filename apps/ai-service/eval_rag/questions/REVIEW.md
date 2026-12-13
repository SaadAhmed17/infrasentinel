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

## Teammates' items

Hashim and Farhan each write 8 items without seeing Claude's items or this sheet. Their items' ground truth is added and checked after they send them.
