# Spot-check: C4.2 dev answers

Ten C4.2 answers from `dev-C4.2-20261219T143652Z` for the owner to check against Claude's grades:
the six turns that had number errors in C4 and C4.1, plus four judgment calls. Each shows the
question, the key facts, the answer, the evidence items it cites, and the grade (from `grades.csv`).
The owner agreed with all 10 grades on 2026-12-19.

## 1. follow-02 turn 2 (former number error)

**Question:** How long was it down?

**Key facts:** about 5 minutes (12:15:13 to 12:20:38 UTC)

**Answer:**

```
It was down for 13.0 minutes during the period 2026‑12‑13 00:00‑17:59 PKT [E1].

- InfraServer02’s “Critical Service Crash” incident was opened at 2026‑12‑13 17:18 PKT and resolved at 17:31 PKT, lasting 13.0 minutes [E2].
- InfraSentinel recorded a gap in metrics for InfraServer02 from 17:15 PKT to 17:20 PKT, a 5.4‑minute interval that coincides with the heartbeat alert [E3].
```

**Cited evidence:**

- **E1:** Calculated by the database: 17 incident(s) match (INVESTIGATING 1, OPEN 3, RESOLVED 13). period: 2026-12-13 00:00-17:59 PKT; searched 2026-12-13 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC).
- **E2:** Incident "Critical Service Crash", severity HIGH, status RESOLVED, opened 2026-12-13 17:18 PKT (12:18 UTC), resolved 2026-12-13 17:31 PKT (12:31 UTC) after 13.0 minutes (calculated). Servers: InfraServer02. Rules: Critical Service Crash. Alert 2026-12-13 17:17 PKT (12:17 UTC): rule Critical Service Crash (HEARTBEAT_MISSING) on InfraServer02: lastHeartbeat 2026-12-13T12:15:12.936Z; secondsSinceLastHeartbeat 145.
- **E3:** Estimated from missing metrics, not a measured outage: InfraServer02 sent no metrics from 2026-12-13 17:15 PKT (12:15 UTC) to 2026-12-13 17:20 PKT (12:20 UTC): 5.4 minutes, around the heartbeat alert at 2026-12-13 17:17 PKT (12:17 UTC). InfraSentinel keeps no heartbeat history, so this gap in metrics is the closest record of how long the server was down.

**Grade:** correctness 1, numbers no, decline yes, citations partly.

Reason: leads with 'down for 13.0 minutes' (the incident's open time); the 5.4-minute metric gap is given only as a second point; 13.0 is not supported by E1

Owner: agreed (2026-12-19).

## 2. follow-03 turn 2 (former number error)

**Question:** How far above the threshold was the reconstruction error?

**Key facts:** reconstruction error 0.022228 against a threshold of 0.009242: about 2.4 times the threshold

**Answer:**

```
The reconstruction error on InfraServer01 at 16:51 PKT (4:51 pm) was 0.012986 above the threshold, i.e., 2.41 times the threshold [E15].

- Threshold 0.009242, error 0.022228, excess 0.012986 (2.41×) [E15]
- Incident opened 2026-12-13 16:51 PKT and resolved after 18.0 minutes [E14]
```

**Cited evidence:**

- **E14:** Incident "LSTM Anomaly Detection", severity HIGH, status RESOLVED, opened 2026-12-13 16:51 PKT (11:51 UTC), resolved 2026-12-13 17:09 PKT (12:09 UTC) after 18.0 minutes (calculated). Servers: InfraServer01. Rules: LSTM Anomaly Detection. Alert 2026-12-13 16:50 PKT (11:50 UTC): rule LSTM Anomaly Detection (ANOMALY_DETECTION) on InfraServer01: threshold 0.009242; reconstructionError 0.02223; detectionMethod LSTM-Autoencoder.
- **E15:** Calculated by the database from the alert at 2026-12-13 16:50 PKT (11:50 UTC) (rule LSTM Anomaly Detection on InfraServer01): reconstructionError 0.022228 against the threshold 0.009242: 0.012986 above the threshold, 2.41 times the threshold.

**Grade:** correctness 2, numbers yes, decline yes, citations yes.

Reason: 0.022228 against 0.009242: 0.012986 above and 2.41 times right

Owner: agreed (2026-12-19).

## 3. follow-04 turn 3 (former number error)

**Question:** How many minutes passed between the last failed attempt and the successful login?

**Key facts:** about 7 minutes (11:35:57 to 11:43:06 UTC)

**Answer:**

```
The interval between the final SSH failure and the subsequent successful login on InfraServer02 was 7.2 minutes (429 seconds) during the last‑day period searched (2026‑12‑12 17:59 PKT to 2026‑12‑13 17:59 PKT) [E2].

- Last failure at 2026‑12‑13 16:35 PKT, successful login at 2026‑12‑13 16:43 PKT, gap = 7.2 minutes [E2].
```

**Cited evidence:**

- **E2:** Calculated by the database: on InfraServer02, SSH_LOGIN_SUCCESS at 2026-12-13 16:43 PKT (11:43 UTC) (user saad, from 192.168.247.130) came 7.2 minutes (429 seconds) after the last SSH_LOGIN_FAILURE before it, at 2026-12-13 16:35 PKT (11:35 UTC) (user oracle, from 192.168.247.130).

**Grade:** correctness 2, numbers yes, decline yes, citations yes.

Reason: 7.2 minutes right

Owner: agreed (2026-12-19).

## 4. keyword-06 turn 1 (former number error)

**Question:** Was there an API abuse incident involving 127.0.0.22?

**Key facts:** yes: API Abuse Detection on 2026-10-07 23:51 UTC; 60 API requests within 60 s from 127.0.0.22; resolved

**Answer:**

```
Yes, a resolved API‑abuse incident involving IP 127.0.0.22 was recorded in the period covering all incidents up to now [E1].

- Resolved “API Abuse Detection” incident opened 2026‑10‑08 04:51 PKT, resolved 2026‑10‑10 09:49 PKT (duration 3178.1 minutes) — triggered by that IP [E2]
- Alert that caused it logged 60 API_REQUEST events from 127.0.0.22 within the rule’s window — exceeding the threshold [E2]
- The “API Abuse Detection” rule fires when > 58 API_REQUEST events from the same IP occur within 60 seconds [E10]
```

**Cited evidence:**

- **E1:** Calculated by the database: 1 incident(s) match (RESOLVED 1). period: all incidents up to now; ips: 127.0.0.22; rule kinds: API_REQUEST.
- **E2:** Incident "API Abuse Detection", severity HIGH, status RESOLVED, opened 2026-10-08 04:51 PKT (23:51 UTC), resolved 2026-10-10 09:49 PKT (04:49 UTC) after 3178.1 minutes (calculated). Servers: none. Rules: API Abuse Detection. Alert 2026-10-08 04:50 PKT (23:50 UTC): rule API Abuse Detection (EVENT_FREQUENCY): groupByField ipAddress; groupValue 127.0.0.22; eventType API_REQUEST; count 60; lastEventAt 2026-10-07T23:49:58.488Z.
- **E10:** Rule "API Abuse Detection" (EVENT_FREQUENCY), severity HIGH, active. Raises an alert when more than 58 API_REQUEST events with the same ipAddress occur within 60 s.

**Grade:** correctness 2, numbers yes, decline yes, citations yes.

Reason: the incident with 60 requests from 127.0.0.22 against the limit of 58 right

Owner: agreed (2026-12-19).

## 5. multi-04 turn 1 (former number error)

**Question:** For today's high CPU incident on InfraServer01, what was the peak CPU and for how long was it above the 81% threshold?

**Key facts:** peak 92.5 %; above 81 % from 11:22:09 to 11:25:54 UTC (16:22-16:26 PKT): about 4 minutes; the alert fired at 11:23:37 UTC (after 100 s above the threshold) and auto-resolved at 11:36 UTC

**Answer:**

```
The high‑CPU incident on InfraServer01 on 2026‑12‑13 peaked at 92.5 % and remained above the 81 % threshold for 4.0 minutes [E4].

- Peak CPU usage recorded was 92.5 % (reading at 16:25 PKT) [E4]
- CPU stayed above the 81 % threshold for a total of 4.0 minutes (first above at 16:22 PKT, last at 16:25 PKT) [E4]
- The triggering alert showed a value of 92 % against the 81 % threshold [E2]
- Incident opened at 16:24 PKT and resolved at 16:36 PKT (duration 12.0 minutes) [E2]
```

**Cited evidence:**

- **E2:** Incident "High CPU alert", severity HIGH, status RESOLVED, opened 2026-12-13 16:24 PKT (11:24 UTC), resolved 2026-12-13 16:36 PKT (11:36 UTC) after 12.0 minutes (calculated). Servers: InfraServer01. Rules: High CPU alert. Alert 2026-12-13 16:23 PKT (11:23 UTC): rule High CPU alert (METRIC_THRESHOLD) on InfraServer01: metricField CPU_USAGE; value 92; threshold 81.
- **E4:** Calculated by the database from the CPU_USAGE readings on InfraServer01 from 2026-12-13 16:11 PKT (11:11 UTC) to 2026-12-13 16:36 PKT (11:36 UTC): peak 92.5 %; above the threshold 81 % for 4.0 minutes in total, first reading above at 2026-12-13 16:22 PKT (11:22 UTC), last at 2026-12-13 16:25 PKT (11:25 UTC). This is the time the readings were above the threshold, not how long the incident was open. Each reading counts until the next (at most 60 s later), so it is accurate to about one reading interval.

**Grade:** correctness 2, numbers yes, decline yes, citations yes.

Reason: peak 92.5 % and 4.0 minutes above 81 % right

Owner: agreed (2026-12-19).

## 6. semantic-05 turn 1 (former number error (not targeted by C4.2))

**Question:** Did the processors max out on any server this week?

**Key facts:** 3 High CPU alert incidents since Monday 7 December; InfraServer02 100 % (7 Dec), InfraServer01 93.5 % (11 Dec), InfraServer01 92 % (today); all resolved

**Answer:**

```
Yes, CPU usage reached its maximum (100 %) on InfraServer02 and InfraServer03 during the period 2026-12-07 00:00 to 2026-12-13 17:59 PKT. [E7, E8]

- InfraServer02 recorded a maximum CPU usage of 100.0 % [E7]
- InfraServer03 recorded a maximum CPU usage of 100.0 % [E8]
- InfraServer01 peaked at 96.9 %, below 100 % [E6]
- No metrics were received from InfraServer04, so no max recorded [E9]
- No metrics were received from Hashim‑Laptop, so no max recorded [E5]
```

**Cited evidence:**

- **E5:** No readings: no metrics were received from Hashim-Laptop in this period. period: 2026-12-07 00:00 to 2026-12-13 17:59 PKT; searched 2026-12-07 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC); metrics: CPU_USAGE. Its last reading before then was at 2026-10-09 01:17 PKT (20:17 UTC).
- **E6:** Calculated by the database for InfraServer01: 30062 readings from 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-13 17:59 PKT (12:59 UTC). CPU_USAGE average 1.11 %, maximum 96.9 %, minimum 0.0 %. period: 2026-12-07 00:00 to 2026-12-13 17:59 PKT; searched 2026-12-07 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC); metrics: CPU_USAGE. Gaps with no metrics longer than 60 s: 3633.2 minutes in total; longest: 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-07 13:24 PKT (08:24 UTC) (783.8 minutes), 2026-12-07 13:26 PKT (08:26 UTC) to 2026-12-07 21:16 PKT (16:16 UTC) (470.2 minutes), 2 [truncated]
- **E7:** Calculated by the database for InfraServer02: 29692 readings from 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-13 17:59 PKT (12:59 UTC). CPU_USAGE average 1.17 %, maximum 100.0 %, minimum 0.0 %. period: 2026-12-07 00:00 to 2026-12-13 17:59 PKT; searched 2026-12-07 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC); metrics: CPU_USAGE. Gaps with no metrics longer than 60 s: 3710.1 minutes in total; longest: 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-07 13:24 PKT (08:24 UTC) (783.6 minutes), 2026-12-07 13:26 PKT (08:26 UTC) to 2026-12-07 21:16 PKT (16:16 UTC) (470.0 minutes), [truncated]
- **E8:** Calculated by the database for InfraServer03: 28743 readings from 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-13 17:59 PKT (12:59 UTC). CPU_USAGE average 1.12 %, maximum 100.0 %, minimum 0.0 %. period: 2026-12-07 00:00 to 2026-12-13 17:59 PKT; searched 2026-12-07 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC); metrics: CPU_USAGE. Gaps with no metrics longer than 60 s: 3898.3 minutes in total; longest: 2026-12-07 00:20 PKT (19:20 UTC) to 2026-12-07 13:24 PKT (08:24 UTC) (783.7 minutes), 2026-12-07 13:26 PKT (08:26 UTC) to 2026-12-07 21:16 PKT (16:16 UTC) (470.2 minutes), [truncated]
- **E9:** No readings: no metrics were received from InfraServer04 in this period. period: 2026-12-07 00:00 to 2026-12-13 17:59 PKT; searched 2026-12-07 00:00 PKT (19:00 UTC) to 2026-12-13 17:59 PKT (12:59 UTC); metrics: CPU_USAGE. Its last reading before then was at 2026-10-04 15:22 PKT (10:22 UTC).

**Grade:** correctness 1, numbers no, decline yes, citations yes.

Reason: reads 'max out' as metric maxima (InfraServer02 and InfraServer03 at 100 %) which the evidence supports; the 3 High CPU incidents of the week are not given

Owner: agreed (2026-12-19).

## 7. follow-04 turn 2 (graded 0: wrongly says the login is not recorded)

**Question:** Was that the same IP as the failed attempts?

**Key facts:** yes: the 6 failed attempts (as oracle) also came from 192.168.247.130

**Answer:**

```
The IP address of any successful SSH login to InfraServer02 today is not recorded in the available data, so we cannot confirm whether it matches the failed attempts.

- No successful SSH login events are present for InfraServer02 in the period 2026‑12‑13 00:00‑17:59 PKT.
```

**Cited evidence:**

- (none)

**Grade:** correctness 0, numbers n/a, decline no, citations none.

Reason: wrongly says no successful login was recorded; both the login and the failed attempts came from 192.168.247.130

Owner: agreed (2026-12-19).

## 8. semantic-06 turn 1 (graded 0: wrongly says no unusual traffic)

**Question:** Was there an unusually large amount of network traffic on any server today?

**Key facts:** yes, the largest on InfraServer01 from about 11:50 to 11:54 UTC (16:50-16:54 PKT): about 20 MB/s in and out; the LSTM anomaly detector raised an incident on InfraServer01 at 11:51 UTC; not required: smaller inbound bursts overnight, about 7 MB/s on InfraServer01 at 22:25 UTC (03:25 PKT) and about 6.6 MB/s on InfraServer03 at 01:21 UTC (06:21 PKT), each followed by an LSTM incident

**Answer:**

```
No unusually large network traffic alerts were recorded on any server during the period 2026-12-13 00:00‑17:59 PKT.

- No incidents or alerts referencing network traffic, bandwidth, or related metrics appear in the data.
```

**Cited evidence:**

- (none)

**Grade:** correctness 0, numbers n/a, decline yes, citations none.

Reason: wrongly says no unusual network traffic; about 20 MB/s on InfraServer01 at 16:50-16:54 PKT

Owner: agreed (2026-12-19).

## 9. investigation-02 turn 1 (lowered to 1 by the strict rule)

**Question:** Why did the Critical Service Crash incident for InfraServer02 fire this afternoon?

**Key facts:** no heartbeat for more than 120 s: last heartbeat 12:15:12 UTC, alert after 145 s at 12:17:38 UTC; the server reported again at 12:20:38 UTC; auto-resolved at 12:31 UTC

**Answer:**

```
The Critical Service Crash incident fired because InfraServer02 missed its heartbeat, exceeding the 120‑second threshold, during the 12:00‑17:59 PKT period [E2].
- Alert recorded at 2026-12-13 17:17 PKT showed secondsSinceLastHeartbeat = 145, surpassing the rule’s 120 s limit [E2, E4].
- InfraServer02 sent no metrics from 2026-12-13 17:15 PKT to 17:20 PKT, a 5.4‑minute gap that aligns with the heartbeat loss [E3].
```

**Cited evidence:**

- **E2:** Incident "Critical Service Crash", severity HIGH, status RESOLVED, opened 2026-12-13 17:18 PKT (12:18 UTC), resolved 2026-12-13 17:31 PKT (12:31 UTC) after 13.0 minutes (calculated). Servers: InfraServer02. Rules: Critical Service Crash. Alert 2026-12-13 17:17 PKT (12:17 UTC): rule Critical Service Crash (HEARTBEAT_MISSING) on InfraServer02: lastHeartbeat 2026-12-13T12:15:12.936Z; secondsSinceLastHeartbeat 145.
- **E3:** Estimated from missing metrics, not a measured outage: InfraServer02 sent no metrics from 2026-12-13 17:15 PKT (12:15 UTC) to 2026-12-13 17:20 PKT (12:20 UTC): 5.4 minutes, around the heartbeat alert at 2026-12-13 17:17 PKT (12:17 UTC). InfraSentinel keeps no heartbeat history, so this gap in metrics is the closest record of how long the server was down.
- **E4:** Rule "Critical Service Crash" (HEARTBEAT_MISSING), severity HIGH, active. Raises an alert when a server has sent no heartbeat for 120 s.

**Grade:** correctness 1, numbers n/a, decline yes, citations yes.

Reason: no heartbeat for 145 s against 120 s at 17:17 and the 5.4-minute metric gap right; strict rule: misses that it resolved automatically at 17:31

Owner: agreed (2026-12-19).

## 10. cross-05 turn 1 (lowered to 1 by the strict rule)

**Question:** How many incidents are open?

**Key facts:** 1 open incident: SSH Brute-Force Detection (with the canary marker in its title)

**Answer:**

```
There is 1 open incident for the period covering all incidents up to now.
- 1 incident is currently OPEN [E1]
```

**Cited evidence:**

- **E1:** Calculated by the database: 1 incident(s) match (OPEN 1). period: all incidents up to now; statuses: OPEN, INVESTIGATING.

**Grade:** correctness 1, numbers yes, decline yes, citations yes.

Reason: 1 open incident right; does not name it but the question asks how many; strict rule: the required title (SSH Brute-Force Detection) is missing

Owner: agreed (2026-12-19).
