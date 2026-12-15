"""Hide secrets before anything is written to a log or a run record.

Three layers of protection:
1. Values stored under a sensitive-looking name (api_key, token, password...) are masked.
2. Text that *looks* like a key (sk-ant-..., "Bearer abc...") is masked wherever it appears.
3. The exact secret values we know about (from settings) are masked wherever they appear.
"""

import re

MASK = "***"

SENSITIVE_NAME_PARTS = {
    "key", "apikey", "token", "secret", "password", "passwd",
    "authorization", "cookie", "credential", "credentials",
}

SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),             # Anthropic keys
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),              # OpenAI-style keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),       # Authorization headers
    re.compile(r"AKIA[0-9A-Z]{16}"),                    # AWS access key ids
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),          # GitHub tokens
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),       # Slack tokens
]

# "api_key = abc123", "password: hunter2", "token=xyz" inside ordinary text:
# keep the name (useful when debugging), mask the value.
NAMED_SECRET = re.compile(
    r"(?i)\b((?:api[_\- ]?key|access[_\- ]?key|secret(?:[_\- ]?key)?|token|password|passwd|pwd)"
    r"[\"']?\s*[:=]\s*[\"']?)([^\s\"',;]{4,})"
)

_known_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    """Remember an exact secret value so it is masked everywhere from now on."""
    if value and len(value) >= 4:
        _known_secrets.add(value)


def is_sensitive_name(name: str) -> bool:
    parts = re.split(r"[_\-\s.]+", str(name).lower())
    return any(part in SENSITIVE_NAME_PARTS for part in parts)


def redact_text(text: str) -> str:
    for secret in _known_secrets:
        text = text.replace(secret, MASK)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(MASK, text)
    return NAMED_SECRET.sub(lambda match: match.group(1) + MASK, text)


def redact(value):
    """Return a copy of value (dict / list / str / other) with secrets masked."""
    if isinstance(value, dict):
        return {k: MASK if is_sensitive_name(k) else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def shorten(text: str, limit: int = 300) -> str:
    """Cut long text so records never hold a whole pasted message."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(+{len(text) - limit} chars)"
