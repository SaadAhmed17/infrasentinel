# Unusual or unauthorized privileged access

A sudo command was run on a server by a user who is not on the rule's approved list, or at an hour outside the rule's business hours (in UTC). An unusual-access rule may check the approved users, the business hours, or both; the alert's reason says which one applied. The log agent reads sudo lines from /var/log/auth.log, including attempts that sudo refused, and each sudo command is reported once.

## Check

- Open the incident and note the username, the command, the time and the reason (unapproved_user or outside_business_hours).
- Check the outcome: SUCCESS means sudo ran the command; FAILURE means sudo refused it (wrong password or not allowed), which can still be a warning sign.
- Ask the person: was it them, and was it planned? An approved change outside hours is not an attack, but the approved list or the hours may need updating.
- Look at the command: reading files is different from adding users, changing SSH keys, installing software or disabling logs.
- Check other activity by the same user on the same server, such as SSH logins and failed logins shortly before.

## Contain

- If the access was not expected, lock the account (`sudo usermod -L <user>`) and remove its SSH keys after agreeing with the team.
- Check for changes the command made: new users (`/etc/passwd`), sudo rights (`/etc/sudoers`, `/etc/sudoers.d`), SSH keys (`~/.ssh/authorized_keys`) and cron jobs.
- If a compromise is likely, isolate the server and follow the team's incident procedure.

## Resolve and record

- This incident is never resolved automatically: security alerts stay open until a person resolves them.
- Set the incident to INVESTIGATING while checking, and RESOLVED when the access is explained or contained.
- Record who ran the command and why, and update the approved users or business hours if the access was legitimate.
