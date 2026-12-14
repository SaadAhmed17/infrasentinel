# Unusual or unauthorized privileged access

A sudo command was run by a user who is not on the rule's approved list, or outside business hours, or someone gained root access. The log agent reads sudo lines from /var/log/auth.log, and an unusual-access rule reports each such command once.

## Check

- Open the incident and note the username, the command and the time.
- Ask the person: was it them, and was it planned? An approved change outside hours is not an attack, but the approved list or the hours may need updating.
- Look at the command: reading files is different from adding users, changing SSH keys, installing software or disabling logs.
- Check other activity by the same user and from the same IP address: failed logins before the access are a warning sign.

## Contain

- If the access was not expected, lock the account (`sudo usermod -L <user>`) and remove its SSH keys after agreeing with the team.
- Check for changes the command made: new users (`/etc/passwd`), sudo rights (`/etc/sudoers`, `/etc/sudoers.d`), SSH keys (`~/.ssh/authorized_keys`) and cron jobs.
- If a compromise is likely, isolate the server and follow the team's incident procedure.

## Resolve and record

- Set the incident to INVESTIGATING while checking, and RESOLVED when the access is explained or contained.
- Record who ran the command and why, and update the approved users or business hours if the access was legitimate.
