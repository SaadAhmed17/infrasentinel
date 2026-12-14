# Server not reporting (missing heartbeat)

A server stopped sending heartbeats. The agent normally reports every 10 seconds; the platform marks a server OFFLINE after about 60 seconds without one, and a heartbeat-missing rule opens an incident. Heartbeat incidents are resolved automatically when the server reports again.

## Check

- Is the machine running? Check the hypervisor or cloud console, and try to reach it with `ping` or SSH.
- Is the agent running? On the server, check that the agent process (agent.py) is running and look at its output for errors.
- Can the server reach the API? A changed API_URL, a firewall rule or a network fault stops reports while the server itself is fine.
- Is the agent's API key still valid? If the key was regenerated, the agent must be given the new one.

## Contain

- Restart the agent if the machine is up and the agent stopped.
- If the machine is down, follow the team's procedure for restarting it and check why it stopped (power, crash, maintenance).

## Resolve and record

- When the server reports again, it shows ONLINE and the incident resolves itself.
- Write down why it stopped reporting. Planned maintenance should be announced so the incident is expected.
