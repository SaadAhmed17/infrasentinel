# Real-alert cross-check of the static-rule simulator

Verdict: **match**

| Input | File | sha256 |
|---|---|---|
| Metric snapshot | dev-20261210T070000.csv | `5e38c397ebe34a86146a61422d80a1773aac653cf14e65d149b8e706f69e74fe` |
| Real alerts | dev-20261210T070000-alerts.json | `4367ecbb3498a2558eeea61100ca6898c0279639e279b4971924659e1faab60d` |
| Approved static rules | static_rules.json | `d786109db6c69ca07c6e3d56c6ec56a46b6cd6aee7c1d810085390b98c7d6cb2` |

Rules checked: High CPU alert, High Disk Usage, High Memory Alert, High process count. Left out: High Load Alert.

| Rule | VM | Real alerts | Explained (A) | Not simulated (A) | Firing starts | Raised (B) | Suppressed (B) | No alert (B) |
|---|---|---|---|---|---|---|---|---|
| High CPU alert | InfraServer01 | 0 | 0 | 0 | 3 | 0 | 3 | 0 |
| High CPU alert | InfraServer02 | 1 | 1 | 0 | 2 | 1 | 1 | 0 |
| High CPU alert | InfraServer03 | 0 | 0 | 0 | 1 | 0 | 1 | 0 |
| High Disk Usage | InfraServer01 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High Disk Usage | InfraServer02 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High Disk Usage | InfraServer03 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High Memory Alert | InfraServer01 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High Memory Alert | InfraServer02 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High Memory Alert | InfraServer03 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High process count | InfraServer01 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High process count | InfraServer02 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| High process count | InfraServer03 | 1 | 1 | 0 | 2 | 1 | 1 | 0 |
| **Total** | | 2 | 2 | 0 | 8 | 2 | 6 | 0 |

## Real alerts the simulation does not explain (A)

None.

## Simulated firing starts without a real alert (B)

None.

## Notes

- Checks every 30 s at :00 and :30 of the API clock in (T0, end] per server, as the live engine runs.
- Check A: a real alert is explained when its rule fires on its server at the check before its creation time or at the creation time itself (live reads the rows a moment after the check), and the threshold stored in the alert equals the approved one.
- Check B: a simulated firing start is 'raised' when a real alert was created by the same check or the one before or after it (in [start - 30 s, start + 60 s)), 'suppressed' when an earlier alert of the same rule and server was still open (status OPEN today, or resolved after the firing start), otherwise it is a mismatch.
- Alert open times are approximate: the database keeps only an incident's latest resolve time, and reopening an incident sets its alerts back to OPEN.
- The live engine only ran while the API ran; metrics are stored by the API, so periods with metric rows are periods in which the rule engine was running.
