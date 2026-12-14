# Runbooks for the assistant

Shared guidance the assistant can quote next to an organization's incidents. Each `*.md` file here
(except this README) is split into one knowledge document per `## ` section and stored with no
organization, so every organization can read it and none can change it (D37).

- **Status: drafts.** Written for R2 and not yet approved by the team. They are indexed on the test
  branch only, and on main only after the team approves them.
- **Index them:** `python index_runbooks.py --env-file <file> --confirm-host <host>` (see the script).
  The command needs the owner connection: the restricted role cannot write shared rows.
- **Rules for the text:** advice for a person, written for InfraSentinel's rules and statuses. No
  secrets, no customer data, no organization names. The assistant only reads them; it never runs a
  command.
