# SSH brute force

Many failed SSH logins from one IP address in a short time. InfraSentinel raises this with an event-frequency rule on SSH_LOGIN_FAILURE events grouped by IP address (for example, more than 5 failures within 300 seconds). The log agent reads the failures from /var/log/auth.log on the server.

## Check

- Open the incident and note the source IP address (groupValue), the server and the number of failures.
- Check whether the same IP address appears in other incidents or on other servers: an attack on several servers is more serious.
- Look for a successful login from that address after the failures. A success after many failures may mean a password was guessed; treat it as a possible compromise (see the unauthorized access runbook).
- On the server, `sudo grep "Failed password" /var/log/auth.log | tail -n 50` and `sudo last -n 20` show recent failures and logins.

## Contain

- Block the address at the firewall, for example `sudo ufw deny from <ip>`, or let fail2ban ban it.
- If the targeted usernames exist on the server, make sure they use strong passwords or SSH keys.
- Prefer key-based SSH and disable password login (`PasswordAuthentication no`) where the team agrees.

## Resolve and record

- Set the incident to INVESTIGATING while you work on it, and to RESOLVED when the address is blocked and no login succeeded.
- Write down the address, what was blocked and whether any login succeeded.
