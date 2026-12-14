# API abuse and credential stuffing

Credential stuffing: one account has failed logins from several IP addresses followed by a successful login, which suggests leaked passwords being tried. API abuse: too many requests or failed logins from one source in a short time, raised by an event-frequency rule.

## Check

- Open the incident and note the account, the IP addresses, the number of failures and the time of the successful login, if any.
- A success after failures from many addresses is the most serious case: treat the account as compromised until shown otherwise.
- Check whether the same addresses appear in other incidents.

## Contain

- For a likely compromised account: reset its password, sign it out where possible, and tell the account owner.
- Block abusive addresses at the firewall or reverse proxy, and add rate limits where the team agrees.
- Encourage strong, unique passwords for platform users.

## Resolve and record

- Set the incident to INVESTIGATING while checking, and RESOLVED when the account is secured and the source is blocked.
- Record the addresses, the affected account and the actions taken.
