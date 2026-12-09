"""Read-only classification of Venta humidifier exports.

Consumes in-memory HA inventory metadata. Does not read HA files, call services,
build mutation payloads, or treat export membership as accessory identity proof.
"""
import re

_ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_TARGETS = {"homekit": "homekit", "alice": "yandex_smart_home"}
_PROFILES = {
    "ha_only": frozenset(),
    "homekit": frozenset({"homekit"}),
    "alice": frozenset({"alice"}),
    "both": frozenset(_TARGETS),
}


def check_exports(exports, *, legacy, native, homekit, alice, profile="both"):
    """Classify only the supplied inventory; never authorize applying changes.

    Unselected targets must have no Venta export. Unknown rows are not treated
    as empty, even for the Home Assistant only profile.
    """
    baseline = {}
    reasons = set()
    target_keys = {(_TARGETS[role], entry): role
                   for role, entry in (("homekit", homekit), ("alice", alice))
                   if isinstance(entry, str) and entry}
    pair = (legacy, native)
    selected = _PROFILES.get(profile) if isinstance(profile, str) else None
    if (selected is None or set(target_keys.values()) != selected
            or any(entry is not None for role, entry in (("homekit", homekit), ("alice", alice))
                   if role not in selected)
            or not all(isinstance(e, str)
            and _ENTITY_ID.fullmatch(e) and e.startswith("humidifier.") for e in pair)
            or legacy == native or not isinstance(exports, list)):
        return {"baseline": {}, "status": "blocked", "reasons": ["invalid_export_inventory"]}
    seen = set()
    for row in exports:
        if not isinstance(row, dict):
            reasons.add("invalid_export_inventory")
            continue
        domain, entry = row.get("domain"), row.get("entry_id")
        if not isinstance(domain, str) or not domain or not isinstance(entry, str) or not entry:
            reasons.add("invalid_export_inventory")
            continue
        key = (domain, entry)
        if key in seen:
            reasons.add("invalid_export_inventory")
            continue
        seen.add(key)
        role = target_keys.get(key)
        entities = row.get("entities")
        if row.get("error") or not isinstance(entities, list) or not all(
                isinstance(entity, str) and _ENTITY_ID.fullmatch(entity) for entity in entities):
            reasons.add("unverified_export_entry")
            continue
        old_count, new_count = (entities.count(e) for e in pair)
        if old_count + new_count > 1:
            reasons.add("duplicate_venta_export")
        if role is None and old_count + new_count:
            reasons.add("unexpected_venta_export")
        if role is not None:
            if old_count + new_count == 1:
                baseline[role] = "legacy" if old_count else "native"
            elif not old_count and not new_count:
                baseline[role] = "absent"
                reasons.add("missing_venta_export")
    if target_keys.keys() - seen:
        reasons.add("missing_target")
    status = ("blocked" if reasons else "requires_identity_verification"
              if selected else "verified_no_external_export")
    return {"baseline": baseline, "status": status, "reasons": sorted(reasons)}
