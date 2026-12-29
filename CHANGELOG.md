# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-29

First release.

### Added
- Multi-tenant architecture, JWT auth with refresh tokens and automatic silent-refresh, 6-role RBAC
- Organization invitations, full member invite/role management UI
- Server monitoring: 9-feature metrics agent, live multi-panel dashboards, full server CRUD (create, rename, delete)
- Generic Event pipeline: auth events, real SSH auth-log events, real sudo-command events, API request logging
- SIEM rule engine — 6 rule types (metric-threshold, event-frequency, heartbeat-missing, credential-stuffing, anomaly-detection, unusual-access); scheduled evaluation with deduplication and alert-to-incident correlation
- Full Rules and Incidents management UI: create, edit, delete, one-click presets
- Confirmed real-data attack detections: SSH brute-force, web login brute-force, credential stuffing, service crash, unauthorized root access, API abuse
- LSTM-Autoencoder anomaly detection: per-server training pipeline, real-time inference, automatic alerting integrated into the SIEM pipeline, live dashboard badge
- RAG AI Incident Assistant: pgvector retrieval, multi-tenant isolation, hybrid semantic + recency retrieval, date-aware generation, source-attributed chat UI, automatic incident indexing on creation
- Dashboard overview page with live summary cards and recent alerts feed
- CI pipeline, unit tests for core auth/rule-engine logic
- Email verification at signup (off by default), and password reset by email
- Rules for unapproved sudo use and access outside business hours, and for API abuse
- Alerts resolve automatically once their condition has been clear for 10 minutes
- New assistant pipeline, switched on with `ASSISTANT_PIPELINE=v2` (the default is v1): fixed-rule question router, exact database tools, hybrid search over incidents, rules and runbooks, and checked citations linked to the records
- Assistant conversations that are saved, private to each user, and understand follow-up questions
- Redesigned web app with light and dark themes, an alert bell and public pages (home, about, contact)
- Evaluation toolkits for the LSTM and the assistant. On its sealed test the new assistant met 4 of 7 criteria and was not adopted under the protocol; see `apps/ai-service/eval_rag/results/REPORT_TEST.md`
- Automated tests for the API, the AI service and the monitoring agent, run in CI, and SQA documents

### Changed
- Related alerts join the open incident instead of creating a new one
- Deleting a rule keeps its alerts and incidents
- LSTM training and scoring handle gaps in the data, choose features per server and use a threshold at the 95th percentile of validation error

### Fixed
- CORS configuration missing PATCH method
- Generic incident titles now use the triggering rule's name
- Several Python path-resolution bugs in ai-service that only surfaced depending on process launch directory
- Groq client instantiation made lazy so importing the AI service doesn't require a live API key
- RAG retrieval failing to surface recent/date-specific incidents (added hybrid retrieval + current-date system prompt)
- NestJS middleware dependency resolution requiring explicit re-export of imported modules

### Security
- PostgreSQL row-level security separates organizations in the database, using a restricted role
- Agent API keys are shown only when created or regenerated
- Only an owner can grant or change the owner role
- Event rules read only their own organization's events, and rules can't be moved to another organization
- Changing or resetting a password signs out other sessions
- Emails and secrets in incident text are masked before it is sent to the language model
- Next.js upgraded from 16.2.10 to 16.4.6, which fixes five critical advisories

### Planned
- Remaining SIEM attack types (data exfiltration, log tampering, port scanning, ransomware, insider threat, cryptomining, direct DB attack)
- Alert notifications by email
- Billing/subscription tiers