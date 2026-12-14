"""
The knowledge documents (assistant/documents.py): what each one says, what is redacted before it
is stored, and the identifiers, servers and rule types it carries for filtering.
"""

from datetime import datetime

from assistant import documents as D


def utc(text: str) -> datetime:
    """A naive UTC time, as the database returns TIMESTAMP(3) values."""
    return datetime.fromisoformat(text)

INCIDENT = {"id": "inc-1", "organizationId": "org-1", "title": "SSH Brute-Force Detection",
            "severity": "HIGH", "status": "INVESTIGATING", "createdAt": utc("2026-12-13T11:37:01"),
            "resolvedAt": None}
ALERTS = [
    {"ruleName": "SSH Brute-Force Detection", "ruleType": "EVENT_FREQUENCY", "serverId": "srv-2",
     "serverName": "InfraServer02", "createdAt": utc("2026-12-13T11:37:01"),
     "details": {"groupByField": "ipAddress", "groupValue": "203.0.113.7", "count": 25,
                 "eventType": "SSH_LOGIN_FAILURE", "eventId": "evt-9", "lastSeenAt": "2026-12-13T11:40:00Z"}},
    {"ruleName": "Unusual Sudo", "ruleType": "UNUSUAL_ACCESS", "serverId": "srv-2",
     "serverName": "InfraServer02", "createdAt": utc("2026-12-13T11:39:00"),
     "details": {"username": "Hashim", "command": "mysql -uroot -pS3cretPass prod",
                 "email": "saad@example.com", "reason": "not an approved user"}},
]


def test_an_incident_document_tells_the_incident_and_its_alerts_in_plain_text():
    doc = D.incident_document(INCIDENT, ALERTS)
    lines = doc.content.split("\n")
    assert lines[0] == ('Incident "SSH Brute-Force Detection", severity HIGH, status INVESTIGATING, '
                        "opened 2026-12-13 11:37 UTC.")
    assert lines[1] == "Servers: InfraServer02. Rules: SSH Brute-Force Detection, Unusual Sudo. Alerts: 2."
    assert lines[2] == ('- 2026-12-13 11:37 UTC: rule "SSH Brute-Force Detection" (EVENT_FREQUENCY) on server '
                        "InfraServer02: groupByField ipAddress; groupValue 203.0.113.7; eventType SSH_LOGIN_FAILURE; "
                        "count 25")
    assert "eventId" not in doc.content and "lastSeenAt" not in doc.content  # platform-only keys
    assert (doc.organization_id, doc.source_type, doc.source_id, doc.chunk_index) == ("org-1", "INCIDENT", "inc-1", 0)
    assert (doc.severity, doc.status, doc.occurred_at) == ("HIGH", "INVESTIGATING", INCIDENT["createdAt"])
    assert doc.server_ids == ["srv-2"] and doc.rule_types == ["EVENT_FREQUENCY", "UNUSUAL_ACCESS"]


def test_secrets_and_emails_are_redacted_before_a_document_is_stored():
    doc = D.incident_document(INCIDENT, ALERTS)
    stored = " ".join([doc.title, doc.content, *doc.identifiers])
    assert "S3cretPass" not in stored and "saad@example.com" not in stored
    assert "-p[REDACTED]" in doc.content and "s***@example.com" in doc.content
    assert "203.0.113.7" in doc.content and "Hashim" in doc.content  # kept: what an investigation needs


def test_ips_and_usernames_become_exact_match_identifiers():
    doc = D.incident_document(INCIDENT, ALERTS)
    assert doc.identifiers == ["203.0.113.7", "hashim"]
    by_user = dict(ALERTS[0], details={"groupByField": "username", "groupValue": "Deploy"})
    assert D.incident_document(INCIDENT, [by_user]).identifiers == ["deploy"]


def test_ip_addresses_are_validated_and_normalised():
    text = "from 203.0.113.7 and 2001:0db8:0000::1, not 999.1.1.1, not 11:37, not 1.2.3"
    assert D.ip_addresses(text) == ["203.0.113.7", "2001:db8::1"]


def test_the_hash_changes_with_the_text_and_the_builder_version_only(monkeypatch):
    first = D.incident_document(INCIDENT, ALERTS).content_hash
    assert D.incident_document(INCIDENT, ALERTS).content_hash == first
    assert D.incident_document(dict(INCIDENT, status="RESOLVED"), ALERTS).content_hash != first
    monkeypatch.setattr(D, "DOC_VERSION", D.DOC_VERSION + 1)
    assert D.incident_document(INCIDENT, ALERTS).content_hash != first


def test_an_incident_without_alerts_or_servers_still_reads_well():
    doc = D.incident_document(dict(INCIDENT, status="RESOLVED", resolvedAt=utc("2026-12-13T12:00:00")), [])
    assert doc.content == ('Incident "SSH Brute-Force Detection", severity HIGH, status RESOLVED, '
                           "opened 2026-12-13 11:37 UTC, resolved 2026-12-13 12:00 UTC.\n"
                           "Servers: none named. Rules: none. Alerts: 0.")
    assert doc.server_ids == [] and doc.identifiers == []


RULE = {"id": "rule-1", "organizationId": "org-1", "name": "High CPU", "ruleType": "METRIC_THRESHOLD",
        "isActive": True, "severity": "HIGH", "metricField": "CPU_USAGE", "operator": "GREATER_THAN",
        "threshold": 80.0, "durationSeconds": 60}


def test_a_rule_document_says_what_the_rule_checks():
    doc = D.rule_document(RULE)
    assert doc.content == ('Rule "High CPU" (METRIC_THRESHOLD), severity HIGH, active. Raises an alert when '
                           "CPU_USAGE is GREATER_THAN 80 sustained for 60 s on a server.")
    assert (doc.source_type, doc.source_id, doc.organization_id, doc.rule_types, doc.status) == (
        "RULE", "rule-1", "org-1", ["METRIC_THRESHOLD"], "ACTIVE")
    ssh = D.rule_document({"id": "rule-2", "organizationId": "org-1", "name": "SSH Brute-Force Detection",
                           "ruleType": "EVENT_FREQUENCY", "isActive": False, "severity": "HIGH",
                           "eventType": "SSH_LOGIN_FAILURE", "groupByField": "ipAddress", "maxCount": 5,
                           "windowSeconds": 300})
    assert ssh.content.endswith("inactive. Raises an alert when more than 5 SSH_LOGIN_FAILURE events with the "
                                "same ipAddress occur within 300 s.")


def test_an_unusual_access_rule_lists_its_approved_users_as_identifiers():
    doc = D.rule_document({"id": "rule-3", "organizationId": "org-1", "name": "Unusual Sudo",
                           "ruleType": "UNUSUAL_ACCESS", "isActive": True, "severity": "MEDIUM",
                           "approvedUsernames": "Saad, deploy", "businessHourStartUTC": 4,
                           "businessHourEndUTC": 13})
    assert doc.content.endswith("Raises an alert for each sudo command by a user not in the approved list "
                                "(Saad, deploy) or outside business hours 04:00-13:00 UTC.")
    assert doc.identifiers == ["deploy", "saad"]


RUNBOOK = """# SSH brute force

Repeated failed SSH logins from one address.

## Check

Look up 203.0.113.7 in the incident.

## Contain

Block the address at the firewall. Never paste a password such as password=hunter2 here.
"""


def test_a_runbook_is_split_into_shared_sections():
    docs = D.runbook_documents("ssh-brute-force", RUNBOOK)
    assert [(d.chunk_index, d.title) for d in docs] == [
        (0, "SSH brute force: Overview"), (1, "SSH brute force: Check"), (2, "SSH brute force: Contain")]
    assert all(d.organization_id is None and d.source_type == "RUNBOOK" and d.source_id == "ssh-brute-force"
               for d in docs)
    assert docs[1].content == "Look up 203.0.113.7 in the incident." and docs[1].identifiers == ["203.0.113.7"]
    assert "hunter2" not in docs[2].content and "password=[REDACTED]" in docs[2].content
