# Attacks on InfraSentinel logins and API

These rules watch InfraSentinel's own sign-in page and API, not the applications on your servers.

- Credential stuffing (a credential-stuffing rule): one InfraSentinel account signs in successfully after failed sign-ins from at least a set number of different IP addresses within the rule's window, which suggests leaked passwords being tried. For example, the project's own "Credential Stuffing Detection" rule needs 3 different addresses within 60 seconds.
- Login brute force (an event-frequency rule on AUTH_LOGIN_FAILURE, grouped by IP address): many failed sign-ins from one address. For example, the project's own "Login Brute-Force" rule fires at 10 failures within 300 seconds.
- API abuse (an event-frequency rule on API_REQUEST, grouped by IP address): many API requests from one address. For example, the project's own "API Abuse Detection" rule fires at 58 requests within 60 seconds. Agent traffic and the dashboard's regular refreshes are not counted.

Your organization's rules may use other values; the alert shows the counts.

## Check

- Open the incident and note the account, the IP addresses, the number of failures or requests and, for credential stuffing, the time of the successful sign-in.
- Credential stuffing is the most serious case, because someone got in: treat the account as compromised until shown otherwise.
- Check whether the same addresses appear in other incidents.

## Contain

- For a likely compromised account: reset its password, sign it out where possible, and tell the account owner.
- Block abusive addresses at the firewall or reverse proxy in front of InfraSentinel, and add rate limits where the team agrees.
- Encourage strong, unique passwords for InfraSentinel users.

## Resolve and record

- These incidents are never resolved automatically: security alerts stay open until a person resolves them.
- Set the incident to INVESTIGATING while checking, and RESOLVED when the account is secured and the source is blocked.
- Record the addresses, the affected account and the actions taken.
