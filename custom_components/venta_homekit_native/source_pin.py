"""Private fingerprint of the LocalTuya registry source the user confirmed."""
from hashlib import sha256
import json

FIELD = "native_source_pin"


def fingerprint(parts):
    if not all(isinstance(part, str) and part for part in parts):
        return None
    data = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return sha256(b"venta-localtuya-binding-v1\0" + data).hexdigest()


def matches(data, source):
    if FIELD not in data:
        return True  # Existing entries are not silently re-bound or migrated.
    expected = data[FIELD]
    if (type(expected) is not str or len(expected) != 64 or source is None
            or source.platform != "localtuya" or source.disabled_by is not None):
        return False
    return expected == fingerprint((
        source.config_entry_id, source.device_id, getattr(source, "unique_id", None),
    ))
