"""Mask emails and secrets in incident text before it is sent to the language model.

Alert details hold text from monitored servers, such as a command line that a person typed, which
can include a password or a token. The owner's decision for the assistant: emails and secrets are
masked; IP addresses are kept, because they are what an investigation is about. This applies when
the prompt is built; stored summaries are redacted when they are stored, in a later phase (R2).
"""

import re

REDACTED = "[REDACTED]"

_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

# A group named "keep" is kept in front of the mask. Not "pwd": in sudo logs PWD= is the working directory.
_SECRETS = [
    # key=value or key: value for secret-looking names (also DB_PASSWORD=, and inside JSON)
    re.compile(r'(?P<keep>(?<![A-Za-z0-9])(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)'
                r'\\?"?\s*[=:]\s*\\?"?)[^\s"\\,;&]+', re.IGNORECASE),
    # --password=x / --password x
    re.compile(r"(?P<keep>--password[= ])\S+", re.IGNORECASE),
    # mysql -pSECRET (the password written straight after -p); "mkdir -p dir" has a space and stays
    re.compile(r"(?P<keep>\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n]*?\s-p)(?!\s)[^\s\"\\]+"),
    # user:password@ inside a connection string
    re.compile(r"(?P<keep>\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+(?=@)", re.IGNORECASE),
    # Authorization: Bearer <token>
    re.compile(r"(?P<keep>\bBearer\s+)[A-Za-z0-9._~+/-]+=*", re.IGNORECASE),
    # well-known key formats
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:gsk|sk|ghp|gho|xox[abpr])[_-][A-Za-z0-9_-]{16,}\b"),
    # JWT-like: three base64url parts, the first starting with eyJ
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b"),
]


def _mask(match: re.Match) -> str:
    keep = match.groupdict().get("keep") or ""
    return keep + REDACTED


def redact(text: str) -> str:
    """The text with emails shortened to their first letter and domain (s***@example.com) and
    secrets replaced by [REDACTED]. IP addresses and everything else are unchanged."""
    if not text:
        return text
    for pattern in _SECRETS:
        text = pattern.sub(_mask, text)
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
