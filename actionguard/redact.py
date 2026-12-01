"""Remove secrets from action arguments before they are stored, audited, returned or streamed.

The engine always evaluates the ORIGINAL arguments; only the copy that leaves the engine is
redacted, so verdicts never change. Pattern matching cannot find every secret: fields declared
sensitive (by name, or in the policy's redact_fields) are guaranteed, free text is best effort.
"""
import re

SENSITIVE_KEY = re.compile(r"pass(word|wd)?$|pwd$|secret|token|api[_-]?key|authorization|private[_-]?key"
                           r"|credential|cookie|session", re.I)
PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")),
    ("aws-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("api-key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("bearer", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/-]+=*", re.I)),
    ("assignment", re.compile(r"\b\w*(?:password|passwd|pwd|secret|token|api_?key)\w*\s*[=:]\s*\S+", re.I)),
    ("card", re.compile(r"\b(?:\d[ -]?){12,15}\d\b")),
]


def redact(value, fields=()):
    """Return a redacted deep copy of a JSON value. Secret text becomes [REDACTED:<kind>]."""
    if isinstance(value, dict):
        return {k: "[REDACTED]" if (SENSITIVE_KEY.search(k) or k in fields) else redact(v, fields)
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, fields) for v in value]
    if isinstance(value, str):
        for kind, rx in PATTERNS:
            value = rx.sub(f"[REDACTED:{kind}]", value)
    return value
