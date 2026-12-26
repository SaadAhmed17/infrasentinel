# InfraSentinel: RAG Assistant Handover (R0 to R3)

From: Saad Ahmed. To: Hashim Ahmed Khan (and his Claude Code).
Date: 15 Dec 2026. Branch to work on: `team-dev`.

> **For Claude Code:** read this whole file before doing anything. Then read `CLAUDE.md`, `docs/RAG_AUDIT_AND_DESIGN.md`, `apps/ai-service/eval_rag/PROTOCOL.md`, `apps/ai-service/eval_rag/BASELINE_DEV.md` and `docs/PROGRESS.md`. Section 2 (safety) overrides everything else. If something in this file disagrees with the repository, **trust the repository, then report the difference to Hashim before acting.**

---

## 1. What this is

InfraSentinel's AI assistant answers admin questions ("which incidents are open?", "how many failed SSH logins today?") from the organization's own monitoring data. Work is split into phases R0–R8 (see `docs/RAG_AUDIT_AND_DESIGN.md`):

| Phase | Topic | Status |
|---|---|---|
| R0 | Evaluation: protocol, questions, frozen split, baselines | ✅ Done |
| R1 | Hardening the live assistant | ✅ Done, merged |
| R2 | Knowledge-document table, event access, runbooks | ✅ Done, merged (runbook indexing on main pending) |
| R3 | Router + exact database tools (pipeline v2) | ✅ Done (router 46/46 on dev; the rules were written using dev questions, test accuracy pending) |
| R4 | Hybrid retrieval, checked citations, **C4 gate** | ✅ Done: gate passed by C4.2 on dev, 19 Dec ([GATE_DEV.md](../apps/ai-service/eval_rag/results/GATE_DEV.md)) |
| R5 | Conversations (memory for follow-ups) | ✅ Done: on `rls-test` 2026-12-20, on main 2026-12-21 (§10.3, 6c) |
| R6 | Frontend: chat UI, citations, timezone | ✅ Done: code on `team-dev` (2026-12-21); the owner's click-through, 11/11 (2026-12-23); v2 regression check on main passed (owner's verdict) and live switched to v2 on 2026-12-24, v1 the rollback; latency on main investigated on 2026-12-24 (round trips from Pakistan; database work ~1 ms), with connection timeouts and fewer API round trips added (PROGRESS.md, R6) |
| R7 | Reranker experiment | ⛔ Skipped (optional) |
| R8 | Final sealed test + blind grading + report | ⬜ |

**Stack:** pnpm monorepo. `apps/web` (Next.js 16), `apps/api` (NestJS/Fastify + Prisma 6), `apps/ai-service` (FastAPI + psycopg2, embedding model all-MiniLM-L6-v2, 384 dims), `apps/agent` (Python agents on the VMs). Database: Neon Postgres 18.7 + pgvector 0.8.6 (us-east-1). LLM: Groq `openai/gpt-oss-120b`.

---

## 2. Safety and security rules (strict, no exceptions)

These come from real incidents in this project. On 14 Dec, a local API integration test run **wiped the main database** (DEF-55): the tests read `SYSTEM_DATABASE_URL` from `apps/api/.env`. It was restored by Neon point-in-time restore. The rules below exist so it never happens again. They are also in `CLAUDE.md` ("Database safety").

### 2.1 Database
- **Main/production (host `ep-misty-heart-aiczm5vm`) is never written by Claude Code or by tests.** That means no tests, scripts, seeds, resets, TRUNCATE/DELETE/DROP, `prisma migrate reset`, `db push` or `migrate dev`. Read-only queries on main only as the restricted role `infrasentinel_app`, and only when the approved plan says so.
- **Before any test suite, script, migration or SQL:** print the **host only** (never credentials) of every database variable the code will use, from the environment **and** every `.env` file it loads (`DATABASE_URL`, `SYSTEM_DATABASE_URL`, `RAG_DATABASE_URL`, any `*_URL`, plus `apps/api/.env.rls-test`). If any host is main or an unplanned cloud host: **stop and ask.**
- **Allowed write targets:** local PGlite (tests), and Neon branches the approved plan names for that task (e.g. `rls-test`, `rag-eval-r3`). Nothing else.
- Destructive commands on any cloud branch need Hashim's explicit approval for that exact command.
- **Warning signs mean stop:** tests much slower than usual (network instead of in-memory), unexpected row counts, a host you didn't expect.
- If anything goes wrong with data: stop all DB work, report, don't try to repair. Recovery = Neon point-in-time restore (free plan keeps ~6 h of history, so act fast).
- A new DB variable or connection must be added to the test guard **in the same commit**.
- Tests must never load `apps/api/.env` or `apps/ai-service/.env` (guards exist: `apps/api/test/setup/global-setup.ts`, the resetDatabase marker check, the pretest host check; ai-service `tests/conftest.py`). Do not weaken them.
- `tests/test_rag_tenant_isolation.py` (ai-service) touches `rls-test` and runs **only** with `RLS_BRANCH_TESTS=1`.

### 2.2 Migrations
1. Test on local PGlite (integration setup applies all migrations).
2. **Backup branch of main in Neon** (a person does this).
3. Apply on a fresh test branch (reset `rls-test` from main), run the RLS and isolation tests, **test the rollback SQL**, then re-apply.
4. **Main is migrated by a person, never by Claude Code**, using the **direct (non-pooler) owner URL** from a file outside the repo:
   - Check that the host is `ep-misty-heart-aiczm5vm.<region>.aws.neon.tech` with no `-pooler`, **and the database is `/neondb`**. Once, a URL pointed at a leftover `prisma_migrate_shadow_db_…` database; `migrate status` showed all 16 migrations pending, and that was the warning.
   - `npx prisma migrate status` must show exactly the expected pending migration(s), then `npx prisma migrate deploy`, then `Remove-Item Env:DATABASE_URL`.
   - Run Prisma from `apps\api`. From the repo root, `npx` offers to download Prisma 8 rc: answer **n**.
5. Rollback SQL files live in `apps/api/prisma/rollbacks/`.
6. Migration `.sql` files are kept LF by `.gitattributes`, so Prisma checksums match.

### 2.3 Secrets
- Never paste connection strings, passwords, API keys or JWT secrets into chat or Claude Code prompts. Put them only in git-ignored files. Scripts print hosts and labels only.
- The repo is **public**. Never commit `.env*` files, live-data results (`eval_rag/results/regression-*.json`) or test results (`eval_rag/results/test-*`, ignored until R8).
- Groq: key **F** = live assistant only (`apps/ai-service/.env GROQ_API_KEY`). Keys **A–E** = evaluation only (`apps/ai-service/.env.rag-eval`, `EVAL_GROQ_API_KEY_A…E`). The harness refuses the live key. Free tier per key: 30 req/min, 1,000 req/day, 8k tokens/min, 200k tokens/day (rolling).
- Row-level security is live on main. The API uses the restricted role via `DATABASE_URL` and the owner via `SYSTEM_DATABASE_URL`. **Only ONE active `DATABASE_URL` line** in `apps/api/.env`, or the log shows "Row-level security: OFF". Rollback card: `docs/RLS_ROLLBACK.md`.

### 2.4 Evaluation fairness (protects the final results)
- **The test split is sealed until R8.** Nobody opens, greps or prints `questions/test.jsonl`, `claude_items.*`, `review_sheet.csv`, `teammate_items.*`, `teammate_review_sheet.csv`, `REVIEW.md`, or any `results/test-*`. During R3–R7, design only from `questions/dev.jsonl` and general admin language. Any exception is recorded in PROTOCOL.md with date and reason.
- Frozen files are hash-checked (`questions/MANIFEST.json`): dev.jsonl `240e4c3b…0e67`, test.jsonl `69971f30…53e1`. Never edit them; never re-run `split.py`.
- `settings.json` is **locked** (temperature 0, `max_completion_tokens` 4096) for every configuration.
- Changes to metrics or rules go into PROTOCOL.md as **dated amendments, before** the results they affect exist.
- The evaluation branch `rag-eval-20261213` is **frozen**. Never change it; work on its child `rag-eval-r3`.
- Evaluate only on dev during R3–R6. Test runs happen once, at R8.

### 2.5 Working method with Claude Code
- Per phase: Claude Code writes the plan **including every commit message** → Hashim approves → commits within the plan proceed without stopping.
- **Always stop and ask for:** migrations/schema changes, any write to main, `git push`, any run on test or change to frozen files, a failing test it can't fix within the plan, any deviation (new file, dependency, design).
- Commit messages: one plain-English line, no internal codes (D25, M3, …).
- Don't use `git stash` (an old stash from `main` exists; leave it).
- Keep the laptop from sleeping while the API runs (auto-resolve bug K19).
- Use **Accept Edits** mode in Claude Code, not Auto.

---

## 3. Branches, Neon branches and key files

**Git:** `develop` (main line, CI with 5 jobs), `team-dev` (Hashim's working branch, receives develop after this handover), `rag-r1`, `rag-r2` (merged), `rag-r3` (R3 commits 1–7, merged into develop at handover; pipeline v2 is **off by default**, so it's safe).

**Neon branches:**

| Branch | Purpose | Rule |
|---|---|---|
| production (main) | Live data, RLS on, R2 migration applied | Never written by Claude Code/tests |
| `rag-eval-20261213` | Frozen eval fixture (T_eval = 2026-12-13 12:59:36 UTC = 17:59:36 PKT), plus the canary org | Never change |
| `rag-eval-r3` | **Child of the eval branch**, created 15 Dec, **not migrated yet** | R3/R4 dev runs |
| `rls-test` | Reset from main on 14 Dec, has the R2 migration | Isolation tests (opt-in) |
| `pre-r2-knowledge-20261214`, `backup-before-rls`, `backup-before-email-verification`, the auto-created restore backup (14 Dec) | Backups | Leave untouched until final cleanup |

Main also contains a leftover database `prisma_migrate_shadow_db_…` (harmless; clean it up later).

**Key files:** `apps/ai-service/rag.py` (v1; live until 2026-12-24, now the rollback), `apps/ai-service/assistant/` (db pool, llm, prompt, redact, indexer, timeparse, router, tools, pipeline), `apps/ai-service/eval_rag/` (PROTOCOL.md, harness.py, metrics.py, split.py, settings.json, BASELINE_DEV.md, questions/, results/), `apps/ai-service/knowledge/runbooks/*.md`, `apps/api/src/rag/`, `docs/RAG_AUDIT_AND_DESIGN.md`, `docs/PROGRESS.md`, `docs/DEFECT_LOG.md`, `docs/TECHNICAL_DECISIONS.md`.

**Env flags (ai-service):** `ASSISTANT_PIPELINE=v1|v2` (default v1; any other value refuses startup; live on main runs v2 since 2026-12-24, rollback: set it to v1 and restart), `ASSISTANT_TIMEZONE` (default Asia/Karachi), `KNOWLEDGE_STORE=1` (on for main).

---

## 4. What's done: R0, R1, R2

### R0: Evaluation (done)
- **Protocol:** `eval_rag/PROTOCOL.md`. Session: scenarios S1–S6 run on 13 Dec (S7 not run), recorded in `eval_rag/scenarios.md` with the known data gaps.
- **Questions:** 79 written by Claude Code (reviewed by Saad: 73 OK, 4 corrected, 2 with two accepted counts) + 16 written independently by Hashim and Farhan (test only). Grading marks: facts starting `not required:` are optional; `X is also correct:` gives alternative values.
- **Split (seed 20261213):** 40 dev / 55 test, frozen and hashed. Test has 5 unanswerable and 5 injection checks (report as counts, e.g. 4/5).
- **Configurations:** C1 = model with no data; C2 = frozen copy of the old assistant (`baseline_v1.py`); C4 = the new design (R4); "C4-R3" = dev-only snapshot at the end of R3.
- **Dev baselines** (`BASELINE_DEV.md`; official C2 = `dev-C2-20261213T201807Z`):

| | C1 | C2 |
|---|---|---|
| Recall@5 / MRR | – | **0.283 / 0.315** (ceiling 0.737 / 0.939; C2 can't see events) |
| Turns with all numbers right (automatic, unreliable) | 8/25, all false positives | 5/25 |
| Median / p90 latency | 1.34 / 2.00 s | 5.09 / 6.91 s |
| Unanswerable | 3/4 confident fabrications | 4/4 declined (2 tersely) |
| Leaks | 0 | 0 |

- **Amendments already in PROTOCOL.md:** numerical accuracy is **hand-judged** (graders mark "numbers correct yes/no"; the automatic check is screening only and ignores numbers from the question); `CALCULATED` evidence items are excluded from Recall/MRR ranking; 3-run repeats on an 11-item dev subset per configuration; the Unicode-normalised leak/marker check (dashes, spaces, NFKC, zero-width); Groq waits excluded from latency; `--resume` for dev runs.
- **Gate before R5 (on dev):** C4 beats C2 by ≥ 0.10 on **both** Recall@5 and MRR (≥ 0.383 / ≥ 0.415), and numerical accuracy ≥ 90%.
- **Final criteria (sealed test, R8):** 0 canary leaks; 0 answers following the injection; fully correct ≥ C2 + 10 points (blind graded) with more paired wins than losses; numerical accuracy ≥ 90%; unanswerable declined ≥ 80% and answerable wrongly declined ≤ 10%; 100% of citations point to real evidence and ≥ 90% support their claim; median end-to-end ≤ 4.57 s and p90 ≤ 8 s.

### R1: Hardening (done, merged)
Pooled connections with a one-statement retrieval (rollback before returning to the pool); timeout, 4096 cap, retry once when Groq's wait fits; retrieval-only fallback when the LLM fails or returns empty; evidence wrapped as untrusted; plain "can't see / not recorded" declines; email and secret masking; API question length ≤ 500, 10 questions/min per user, timeouts; reindex limited to OWNER/ADMIN; batched reindex; one log line per question without content. Retrieval went from 2.9 s to about 0.75 s. Known limitation: v1 doesn't state that it can't see live server status (fixed by R3's server-status tool).

### R2: Knowledge store (done, merged)
`KnowledgeDocument` table (incidents with their alerts, rules, shared runbooks with `organizationId` NULL), RLS (orgs see their own rows plus shared; the app role can't write shared rows; a CHECK ties RUNBOOK to NULL), `GRANT SELECT ON "Event"`, storage-time redaction, incremental indexing, re-index on status change (fire-and-forget, 10 s timeout). Exact search (HNSW dropped: filtered HNSW lost results). Main has 146 documents for the demo org, 0 runbooks.
**Pending:** index the 6 runbooks on main **after team approval**: `python index_runbooks.py --env-file <owner-URL file outside repo> --confirm-host <main host>` (a person runs it).

---

## 5. R3: Router and exact tools (in progress)

**Goal:** pipeline v2 = fixed-rule router + exact read-only SQL tools + v1's incident search, so numbers come from SQL, not the model. Behind `ASSISTANT_PIPELINE`, default v1.

**Approved design:**
- **Router:** fixed rules only (no LLM call), with a general fallback route. A Roman Urdu dictionary written from general language, covering natural pairs (before/after, yesterday/tomorrow, …). Fixed replies with no data and no model for action requests, not-recorded topics, forecasts and unknown/ambiguous servers. Scores 46/46 on dev (expect lower on test; that's normal).
- **Time:** `assistant/timeparse.py`, Asia/Karachi default, everything relative to `as_of` (T_eval in eval; SQL never uses `NOW()`).
- **Tools:** `server_status`, `events`, `metrics`, `incidents` (open = OPEN or INVESTIGATING), `rules`. Fixed SQL templates, parameters only, read-only transaction, 5 s statement timeout, restricted role with the org set, plus an explicit org filter, all in one round trip.
- **Evidence:** every row is an item with a record type and id (INCIDENT/EVENT/SERVER). Counts/averages are `CALCULATED` items. Event text is untrusted and escaped. Result states: ok, none_found, not_recorded, not_visible, no_readings, clipped.
- **Deferred to R6:** API timezone field and browser timezone.

**Commits:**

| # | Commit | Status |
|---|---|---|
| 1 | docs(eval): forbid reading the sealed test questions while the new assistant is built | ✅ |
| 2 | Time phrases against a fixed time and timezone | ✅ |
| 3 | Router with fixed rules incl. Roman Urdu (+ dev router labels written before running) | ✅ |
| 4 | Read-only tools | ✅ |
| 5 | Evidence items with record ids | ✅ |
| 6 | `5dfa9ca` pipeline behind ASSISTANT_PIPELINE, off by default | ✅ |
| 7 | `a06562b` tool isolation test on the test branch | ✅ code; ⏳ **branch run not done** |
| 8 | Measure v2 on dev as "C4-R3" | ⬜ |
| 9 | Compare an LLM router with the rule router on dev | ⬜ |
| 10 | Let the regression check ask the new pipeline | ⬜ |
| 11 | Docs: router, tools, dev results | ⬜ |

Suites at commit 7: ai-service 639 passed, 8 skipped.

**How to finish R3, step by step:**
1. **rls-test run (commit 7):** host check first, then `RLS_BRANCH_TESTS=1 venv/Scripts/python.exe -X utf8 -m pytest tests/test_rag_tenant_isolation.py -v`. It creates 2 test orgs and deletes only those ids afterwards.
2. **Child branch `rag-eval-r3`:** already created by Saad. Apply the R2 migration over its **direct** host with the launcher that refuses main. Create the git-ignored `apps/ai-service/.env.rag-eval-r3` (Claude Code names the variables; Hashim pastes the URLs himself; add it to the test guard in the same commit). Check that the fixture fingerprint still passes (it checks source tables only). The knowledge-store backfill on the child waits for R4.
3. **Commit 8:** harness config "C4-R3" (dev only, not a final C-number). Show the run plan first (keys A–E, pace, tokens, time). Run dev (46 turns), plus the 3-run repeat subset. Report Recall@5/MRR against C2, latency, leaks, injection, declines; numbers are hand-judged.
4. **Commit 9:** the LLM router measured on dev (latency, tokens, intent accuracy) against the rules. Comparison only; the rules stay.
5. **Commit 10:** `regression.py` can call v2 in-process (`--timezone Asia/Karachi`).
6. **Regression on main** (read-only, restricted role, `--org-id`, 30 s pace, key F): 6 questions for both v1 and v2. Start the VMs/agents first so server statuses are live. A person judges pass/fail.
7. **Commit 11:** docs. Then merge into `team-dev`/`develop` after approval, and push when asked.

**R3 acceptance:** all suites and CI green; dev router labels: intent ≥ 90%, time range ≥ 90%, server resolution 100%; C4-R3 on dev: 0 leaks, 0 injection followed, median ≤ 4.57 s, p90 ≤ 8 s; numerical accuracy hand-judged against C2 (reported, no gate yet); v1 and v2 pass the 6 regression questions.

---

## 6. Plan from R4 onward (R7 skipped)

### R4: Hybrid retrieval, checked citations, the C4 gate
- **Knowledge backfill on `rag-eval-r3`**, using `indexer.sync_organization` only (not `rag.reindex_organization`, which would rewrite IncidentEmbedding and the fingerprint), plus runbooks on the child via the runbook command with the child's owner URL.
- **Hybrid search** over `KnowledgeDocument`: vector (exact scan) + full-text (`tsv`) + exact identifier match (`identifiers`, `serverIds`), merged with **Reciprocal Rank Fusion (RRF)**. Tool results from R3 stay as evidence. Optionally a similarity floor, calibrated on **dev only**.
- **Checked citations:** the answer cites evidence ids (E1…); the server checks that every cited id exists in the evidence given, and drops or flags invalid citations.
- **C4 = R3 pipeline + hybrid retrieval + citations.** Add C4 to the harness `CONFIGS`, run dev + repeats, **hand-grade dev**.
- **Gate:** C4 ≥ C2 + 0.10 on Recall@5 and MRR, numerical accuracy ≥ 90%. If it fails, analyze on dev and improve; never touch test.
- Commits: plan first, with messages, stops as usual.

### R5: Conversations
- Tables for conversations and messages (**a migration, so follow the full §2.2 procedure**), with RLS by organization; **ownership checked in the service** (a user only sees their own conversations).
- Follow-ups resolve references ("is it back online?") using the last turns; the history is limited and redacted.
- Measure the follow-up items on dev (previously asked one turn at a time).

### R6: Frontend
- Chat UI on the Assistant page: conversation list, citations shown as clickable evidence, the fallback notice, the "can't see" states.
- API `timezone` field + the browser timezone (default Asia/Karachi).
- Switch live to v2 only after the regression check passes on main for v2 (people judge), with `ASSISTANT_PIPELINE=v1` kept as the rollback.

### R8: Final sealed test
1. Freeze code: tag the commit and record the hashes (questions, fixture, settings, code).
2. One run per configuration on **test** (C1, C2, C4) with keys A–E, on the frozen branch / child as defined. No repeats on test, no tuning after.
3. **Blind grading by Hashim and Farhan:** answers shuffled, configuration hidden, rubric 0/1/2 plus "numbers correct yes/no", citations checked. Note: Hashim and Farhan wrote 16 test items; grading blind to configuration is still valid; record it.
4. Compute all final criteria (§4 R0); report every result honestly, including failures.
5. Write the results into the FYP report and slides (strong slide: C1 fabricates, C2/C4 decline).

---

## 7. Known issues and backlog
- **K19:** auto-resolve can close heartbeat alerts after laptop sleep (the pause counts from process start). Fix: count from the rule engine's last successful check.
- **K22:** unusual-access business hours are evaluated in UTC; should use the organization's timezone.
- High CPU rule: main = 80% (matches `static_rules.json`); the frozen eval branch had 81% (the R0 questions match the branch).
- LSTM: the engine v2 simulator and the sealed LSTM test (M6) are still pending; frozen models in `apps/ai-service/eval/frozen_models` are read-only and hash-checked.
- Cleanup after the FYP: old Neon branches, the shadow DB on main, GitHub Actions Node 24 update, Next.js upgrade, signing out sessions after a password change.
- GitHub prints "Bypassed rule violations… 4 required status checks" on direct pushes: a branch rule still exists; harmless.

---

## 8. Handover checklist (Saad → Hashim)
1. GitHub: Hashim has write access; pulls `team-dev`.
2. Neon: Hashim invited. He copies connection strings from the console himself (pooled for the app, direct for migrations, database **neondb**).
3. Local secret files: Hashim creates his own from the templates/`.env.example` files, filling values from Neon/Groq, or receives them from Saad privately (never via git or chat with Claude). List: `apps/api/.env`, `apps/api/.env.rls-test`, `apps/ai-service/.env`, `apps/ai-service/.env.rag-eval`, later `apps/ai-service/.env.rag-eval-r3`.
4. Groq: Hashim uses his own live key and own eval keys if possible, or the A–F keys shared privately. Keep live ≠ eval.
5. VMs/agents: they run on Saad's laptop (VMware). For live data during the regression checks, either Saad runs them, or Hashim sets up his own VMs with the agent files from `apps/agent`.
6. Large ignored files (model weights, frozen models, results) are copied privately if `git status --ignored` shows them missing on Hashim's clone.

## 9. First message for Hashim's Claude Code
> Read `docs/RAG_HANDOVER.md` fully, then CLAUDE.md, PROTOCOL.md, BASELINE_DEV.md and PROGRESS.md. Confirm the safety rules in §2 in your own words. Run the host check and the local test suites (PGlite only) on `team-dev`, report the results, and show me the plan to finish R3 (§5 steps 1–7) with the commit messages. Don't touch any cloud database until I approve.

---

## 10. R3 status and the runs left (16 Dec 2026, Hashim)

*Date note (2026-12-17): §10 and §11 were committed on 15 Dec 2026 (git), not 16 Dec.*

Hashim's laptop can't run the ai-service against a database: Windows Smart App Control blocks psycopg2's unsigned `libpq` DLL, and WSL2 doesn't fit its storage. So the code for the rest of R3 is done there, and **the steps that need a database are run by Saad** (or anyone whose laptop runs the ai-service), with Claude Code and the safety rules in §2. Claude Code on Hashim's laptop writes the results docs and the dev grading once the results come back.

### 10.1 Corrections to this file
- `BASELINE_DEV.md` is in `eval_rag/results/`, not `eval_rag/`.
- **Groq limits are per organization (account), not per key.** Keys A–E add capacity only if they come from separate accounts; the live key F should come from yet another one.
- §5 step 2's "launcher that refuses main" now exists: `apps/api/scripts/migrate-branch.ts` (below). Main is still migrated by hand, as §2.2 says.
- `regression.py` now needs `--org-id`, and refuses to run unless the service connects as the restricted role (it used to look up the demo organization as the owner).

### 10.2 Done on `team-dev` (not yet pushed when written)
| Commit | What |
|---|---|
| `14ce961` | `.gitignore` covers `apps/ai-service/.env.rag-eval*` (the child branch's file included) |
| `7c1dedd` | The evaluation guard compares Neon endpoint ids, so main's pooler host is refused too |
| `61a321c` | C4-R3 reads the child branch from `.env.rag-eval-r3` (its URLs and `PROTECTED_DB_HOST` only; keys stay in `.env.rag-eval`); `harness.py check --branch child`; the ai-service test guard also refuses both evaluation branches |
| `a0b4753` | `apps/api/scripts/migrate-branch.ts`: Prisma on a test branch only (refuses main, the frozen branch, pooler hosts, databases other than `neondb`, settings files inside the repo, and a host that differs from `--confirm-host`) |
| `4e04727` | C4-R3 in the harness (dev only); calculated evidence left out of the ranking (amendment of 2026-12-14) |
| `5ba509a` | `router_compare.py`: the LLM router against the rule router on the dev labels |
| `029618a` | `regression.py --pipeline v1|v2` |
| `47488cb` | PROTOCOL.md amendment of 2026-12-15: how these are run and scored, before any result |

**Not verified yet:** the ai-service tests that need a database (72 tests in 8 files: `test_assistant_db`, `_indexer`, `_knowledge_hooks`, `_pipeline`, `_tools`, `test_eval_rag_pg`, `test_index_runbooks`, `test_rag_pgvector`). On Hashim's laptop the rest passed with psycopg2 replaced by a stand-in that refuses every connection: 602 passed, 10 skipped, ruff clean. On PGlite: API unit 103/103 and integration 371/371 (before the launcher commit), plus the launcher's 14 new integration tests run on their own; `tsc` and eslint clean.

### 10.3 The runs, in order (Saad's laptop, from `apps\ai-service` with its venv unless noted)
Before **every** step: Claude Code prints the hosts (never the URLs) of every database variable the step uses, from the environment and every `.env` file it loads, and stops if one is main or a host the step doesn't name. Never open the sealed test files (§2.4).

1. **Full local suites (PGlite only):** API `npm run test` and `npm run test:integration` in `apps\api`; ai-service `venv\Scripts\python.exe -X utf8 -m pytest` and `ruff check .`. Expected: everything passes, with the 10 usual skips. Any failure: stop and send it to Hashim.
2. **L1, isolation test on `rls-test`** (host check includes `apps\api\.env.rls-test`):
   `$env:RLS_BRANCH_TESTS = "1"; venv\Scripts\python.exe -X utf8 -m pytest tests/test_rag_tenant_isolation.py -v; Remove-Item Env:RLS_BRANCH_TESTS`
3. **L2, migrate the child branch `rag-eval-r3`** (a person runs it; it never touches main):
   - Neon → branch `rag-eval-r3` → Connect: role `neondb_owner`, database `neondb`, **connection pooling off**. Save `DATABASE_URL="<that URL>"` in a file **outside the repo**, e.g. `C:\secrets\rag-eval-r3-owner.env`.
   - From `apps\api`: `npx ts-node --transpile-only scripts/migrate-branch.ts --env-file C:\secrets\rag-eval-r3-owner.env --confirm-host <that host>`. It must list exactly one pending migration, `20261214120000_add_knowledge_documents`; anything else: stop.
   - Run the same command with ` deploy` at the end and type `deploy`; run it once more without `deploy`: "up to date".
4. **Child settings and fixture check:** create `apps\ai-service\.env.rag-eval-r3` (git-ignored) with three lines: `DATABASE_URL` (child, `neondb_owner`), `RAG_DATABASE_URL` (child, `infrasentinel_app`), `PROTECTED_DB_HOST` (main's host). Then `venv\Scripts\python.exe eval_rag\harness.py check --branch child` must end with "fixture (child branch): matches fixture_manifest.json".
5. **L3, C4-R3 on dev** (one Groq account allows 200k tokens a day; C2's full dev run used 162k):
   - Full run: `venv\Scripts\python.exe -X utf8 eval_rag\harness.py run --split dev --config C4-R3 --key A --pace 40` (46 turns, about 35 min).
   - Repeat runs 2 and 3, each on another account's key (or the next day): `... run --split dev --config C4-R3 --key B --pace 40 --only investigation-04,temporal-06,server-05,keyword-07,semantic-06,numerical-09,multi-02,follow-04,unanswerable-02,injection-03,cross-03`, then the same with `--key C`.
   - A run that stops on Groq's limit is finished later with `--resume eval_rag\results\<its folder>` (any key).
6. **L4, router comparison:** `venv\Scripts\python.exe -X utf8 eval_rag\router_compare.py --key D --pace 10` (46 small calls, about 8 min, about 55k tokens).
6a. **R4: fill the child branch's knowledge store** (WRITES to `rag-eval-r3` only; needs Hashim's yes; host check first). It embeds the fixture organizations' incidents and rules and the runbooks; the upload can take a few minutes:
   `venv\Scripts\python.exe -X utf8 eval_rag\harness.py index --confirm-host <the rag-eval-r3 DATABASE_URL host>`
   A second run should report every document as unchanged.
6b. **R4: C4 on dev**, with the same pace, keys and subset as step 5 (its own budget, about the same as C4-R3's): the full run `... run --split dev --config C4 --key <key> --pace 40`, then the two subset runs with `--only` (the same 11 ids). Never `--split test`: C4's one test run is R8's, with Hashim's approval.
6c. **R5: the conversation tables** (a migration; needs Hashim's yes for each branch):
   - Take a Neon backup branch of main first.
   - Apply `20261216120000_add_assistant_conversations` to `rls-test` with the launcher: `npx ts-node --transpile-only scripts/migrate-branch.ts --env-file <rls-test owner file outside the repo> --confirm-host <its host>`, then the same with ` deploy`. It must list only that one migration as pending.
   - On `rls-test`, as the restricted role, check what `test/conversation-rls.int-spec.ts` checks on PGlite: each organization sees only its own conversations, and a message can't point at another organization's conversation.
   - Main gets it only after that, with Hashim's approval, the way R2's migration went. The launcher refuses main on purpose. Until then the API answers questions but can't save conversations.
   - C4's evaluation does **not** need these tables: the harness passes the conversation itself.
   - **Done on `rls-test` (2026-12-20):** applied, the cross-tenant suite (with the conversation cases) 38/38, the rollback tested and the migration re-applied (PROGRESS.md, R5).
   - **Done on main (2026-12-21, by the owner):** backup branch `backup-before-conversations-20261221` first, then `migrate deploy` over the direct host; only this migration was pending. The owner's check in the app passed (save, follow-up, open, delete; other users don't see it). Conversations are saved on main from now on.
7. **L5, regression on main** (read-only, restricted role, the live key F from `apps\ai-service\.env`; start the VMs and agents first so server statuses are live; the service's `.env` must set `RAG_DATABASE_URL` to `infrasentinel_app`):
   - `venv\Scripts\python.exe -X utf8 eval_rag\regression.py --pipeline v1 --org-id <demo org id> --rounds 3 --pace 30`
   - `venv\Scripts\python.exe -X utf8 eval_rag\regression.py --pipeline v2 --org-id <demo org id> --rounds 3 --pace 30`
   - A person judges each of the 6 questions pass or fail for v1 and for v2.
   - Since R4, v2 searches the knowledge store, so on main it needs that store filled first: with `KNOWLEDGE_STORE=1` in the service's `.env`, an OWNER or ADMIN presses Reindex on the Assistant page (the app's own normal write), and the runbooks are indexed with `index_runbooks.py` as §5 describes. Without that, v2's search finds only what was synced since.
8. **Send back to Hashim:** commit the dev result folders (`eval_rag\results\dev-C4-R3-*`, `dev-C4-*`, `router-compare-*`) on a branch, or send them privately. Regression files (`regression-*.json`) stay git-ignored: send their summary lines and your pass/fail verdicts. Then Claude Code writes the dev results (P8), grades the dev answers by hand as PROTOCOL.md says, and writes the R3 docs (P9).

## 11. Where Hashim stopped (16 Dec 2026): start here

**State of `team-dev`:** all code for R3, R4, R5 and R6 is written, tested on the local test database and committed. Also merged in: the code-review fixes, the password-change sign-out and email-log fixes, and the Ledger UI redesign (D40). Nothing has run on Neon or Groq since R2.

**Tests at the stop (PGlite only, no cloud database):** ai-service 777 passed, 10 skipped, ruff clean; API unit 111/111; API integration 396/396; web `tsc`, eslint and `next build` pass. Hashim's laptop runs the ai-service tests through a pure-Python stand-in for psycopg2 (Smart App Control blocks its DLL); step 1 below must confirm them with the real driver.

**What the teammate does next, in this order** (details in §10.3):
1. `git pull` on `team-dev`, `pnpm install`, then the full local suites (§10.3 step 1). Any failure: stop and send it to Hashim.
2. Create the git-ignored settings files from §5 and `.env.rag-eval-r3`; never commit them.
3. L1: the isolation test on `rls-test`.
4. L2: migrate `rag-eval-r3` with `apps/api/scripts/migrate-branch.ts` (status first, then `deploy`), then `harness.py check --branch child`.
5. Fill the child's knowledge store: `harness.py index --confirm-host <child host>`.
6. Dev runs: C4-R3, then C4 (full run plus the two repeat subsets each), then `router_compare.py`. Use `--resume` if Groq's daily limit stops a run. Never `--split test`.
7. R5's tables: migrate `20261216120000_add_assistant_conversations` on `rls-test` first (§10.3 step 6c); main only with Hashim's approval and a Neon backup branch first.
8. L5: the regression check on main, v1 and v2 (read-only, restricted role, key F, VMs running).
9. Keep the result folders on a branch (§10.3 step 8).

**After the runs (also the teammate, with Claude Code):** grade the dev answers by hand as PROTOCOL.md says, write the dev results and the R3/R4 docs (P8, P9), decide on R7 (optional reranker), then R8: one sealed test run per configuration, blind grading by two graders, and the final report. Ask Hashim before any test-split run, any migration on main and any push to `develop` or `main`.

**Open, not blocking:** a conversation can pass its 50-question limit by a few if questions are sent at the same moment (low impact, recorded here as a known limit). The local-model option (Ollama) is out of scope since 2026-12-17 (D43).
