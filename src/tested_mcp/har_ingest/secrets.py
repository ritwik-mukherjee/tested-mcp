"""Decides what counts as a credential, by name and by look."""
import re
from typing import Any

_SENSITIVE = re.compile(
    r"authorization|cookie|token|secret|passw(or)?d|passwd|api[-_]?key|csrf|xsrf|session|credential",
    re.IGNORECASE,
)
# Access keys often have harmless-looking names, so long random strings count too. UUIDs don't:
# their hyphens keep each part under the length limit. Nor do MongoDB-style ids, which agents need to
# name records: 24 lowercase hex digits starting with a timestamp from 2004 to 2038.
_RECORD_ID = r"(?![4-7][0-9a-f]{23}(?![A-Za-z0-9]))"
RANDOM = re.compile(rf"(?<![A-Za-z0-9]){_RECORD_ID}(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{{20,}}")


def is_sensitive(name: str) -> bool:
    return bool(_SENSITIVE.search(name))


def redact(value: Any, mask: str = "[redacted]", _secret: bool = False) -> Any:
    """A copy of JSON-like data with credential strings masked."""
    if isinstance(value, dict):
        return {k: redact(v, mask, _secret or is_sensitive(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, mask, _secret) for v in value]
    if isinstance(value, str) and value:
        return mask if _secret else RANDOM.sub(mask, value)
    return value
