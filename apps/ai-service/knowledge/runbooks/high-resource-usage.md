# High CPU, memory or disk usage

A server's CPU, memory or disk usage stays above a metric-threshold rule's limit (for example CPU above 80 % for 60 seconds). The agent sends these readings every 10 seconds. Metric-threshold incidents are resolved automatically when the value falls back below the limit.

## Check

- Open the incident and note the metric, the value and the threshold, and how long it has lasted.
- Compare with the server's recent history on its page: a short spike during a known job is different from a steady climb.
- CPU: `top` or `ps aux --sort=-%cpu | head` shows the busiest processes.
- Memory: `free -m` and `ps aux --sort=-%mem | head`. Rising memory with no matching load can mean a leak.
- Disk: `df -h` shows full file systems; `sudo du -xh / --max-depth=2 | sort -h | tail` shows what uses the space. Old logs and backups are common causes.

## Contain

- Stop or restart a runaway process only if you know what it is and the team agrees.
- Free disk space by removing or rotating old logs and archives; never delete files you do not recognise.
- If the load is real demand, plan more capacity instead of only clearing the alert.

## Resolve and record

- The incident resolves itself when the value returns below the threshold. Set it to RESOLVED yourself only once the cause is handled.
- Write down the cause and what was changed, so a repeat can be recognised.
