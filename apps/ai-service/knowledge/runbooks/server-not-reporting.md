# Server not reporting (missing heartbeat)

A server stopped sending data. The agent normally reports every 10 seconds. The platform shows the server OFFLINE after 60 seconds without a report (checked every 30 seconds, so within about 90 seconds; the setting SERVER_OFFLINE_AFTER_SECONDS changes it). Separately, a heartbeat-missing rule opens an incident when the last report is older than the rule's duration; for example, the project's own "Critical Service Crash" rule uses 120 seconds.

## Check

- Is the machine running? Check the hypervisor or cloud console, and try to reach it with `ping` or SSH.
- Is the agent running? On the server, check that the agent process (agent.py) is running and look at its output for errors.
- Can the server reach the API? A changed API_URL, a firewall rule or a network fault stops reports while the server itself is fine.
- Is the agent's API key still valid? If the key was regenerated, the agent must be given the new one.

## Contain

- Restart the agent if the machine is up and the agent stopped.
- If the machine is down, follow the team's procedure for restarting it and check why it stopped (power, crash, maintenance).

## Resolve and record

- When the server reports again, it shows ONLINE straight away. The OPEN incident resolves itself once the server has been reporting for 10 minutes (not in the first 10 minutes after the InfraSentinel API starts).
- An incident set to INVESTIGATING is not closed automatically: set it to RESOLVED yourself.
- Write down why it stopped reporting. Planned maintenance should be announced so the incident is expected.
