# High CPU, memory or disk usage

A server's CPU, memory, disk, load or process count stays beyond a metric-threshold rule's limit for the rule's whole duration: every reading in that time must break the limit, so one short spike is not enough. For example, the project's own "High CPU alert" rule fires when CPU stays above 80 % for 100 seconds, and its "High Memory Alert" when memory stays above 90 % for 60 seconds; your organization's rules may use other values, and the alert shows the value and the threshold. The agent sends readings every 10 seconds and the rules are checked every 30 seconds.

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

- An OPEN incident of this kind resolves itself once the condition has been clear for 10 minutes: the alert closes when the value has stayed back within the limit for 10 minutes, and the incident closes when all its alerts are closed. Nothing is closed this way in the first 10 minutes after the InfraSentinel API starts.
- An incident set to INVESTIGATING is not closed automatically: set it to RESOLVED yourself once the cause is handled.
- Write down the cause and what was changed, so a repeat can be recognised.
