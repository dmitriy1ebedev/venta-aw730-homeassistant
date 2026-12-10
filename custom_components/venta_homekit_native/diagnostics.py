"""Read-only, privacy-safe diagnostics for a YAML-configured Venta integration.

Only allow-listed statuses and semver values leave this module. Never report
entity IDs, attributes, keys, network identifiers, or HomeKit pairing data.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from collections.abc import Mapping
from typing import Any

_STATUS = {"on", "off", "unavailable", "unknown"}
_LINKED = ("fan", "led", "brightness", "temperature", "humidity")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?$")


def _safe_version(value: Any) -> str:
    return value if isinstance(value, str) and _VERSION.fullmatch(value) else "unknown"


def _manifest_version(path: Path) -> str:
    """Read only version from a local manifest; never copy arbitrary JSON values."""
    if path.is_symlink() or not path.is_file():
        return "unknown"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return "unknown"
    return _safe_version(data.get("version")) if isinstance(data, dict) else "unknown"


def _entity_status(states: Any, entity_id: Any, *, is_device: bool = False) -> str:
    if not isinstance(entity_id, str) or not entity_id.strip():
        return "not_configured"
    try:
        item = states.get(entity_id)
    except (AttributeError, KeyError, TypeError):
        return "unknown"
    if item is None:
        return "missing"
    value = getattr(item, "state", None)
    if is_device:
        return value if value in _STATUS else "other"
    return "unavailable" if value in ("unavailable", "unknown") else "available"


def _source_mode_status(states: Any, source: Any, power: str) -> str:
    """Classify cached mode evidence without exposing raw attributes."""
    if power != "on":
        return "not_applicable"
    try:
        attrs = getattr(states.get(source), "attributes", None)
    except (AttributeError, KeyError, TypeError):
        return "missing"
    if not isinstance(attrs, Mapping):
        return "missing"
    mode = attrs.get("mode")
    if mode is None:
        return "missing"
    if not isinstance(mode, str):
        return "unrecognized"
    if mode in ("unknown", "unavailable"):
        return "unknown"
    choices = attrs.get("available_modes")
    if mode not in ("Auto", "Manual", "Sleep") or not isinstance(choices, (list, tuple)):
        return "unrecognized"
    return "reported" if mode in choices else "unrecognized"


def _localtuya_status(entries: Any) -> str:
    if entries is None:
        return "unknown"
    if not entries:
        return "not_configured"
    if any(getattr(getattr(entry, "state", None), "value", None) == "loaded"
           or getattr(entry, "state", None) == "loaded" for entry in entries):
        return "loaded"
    return "not_loaded"


def _bridge_status(hass: Any, entry_id: Any, ready_state: Any) -> str:
    if not isinstance(entry_id, str) or not entry_id.strip():
        return "not_configured"
    try:
        entry = hass.config_entries.async_get_entry(entry_id)
    except (AttributeError, KeyError, TypeError):
        return "unknown"
    if entry is None:
        return "not_found"
    runtime = getattr(entry, "runtime_data", None)
    homekit = getattr(runtime, "homekit", None)
    if homekit is None:
        return "not_ready"
    ready = (
        getattr(homekit, "status", None) == ready_state
        and getattr(homekit, "driver", None) is not None
        and getattr(homekit, "bridge", None) is not None
    )
    return "ready" if ready else "not_ready"


def native_ui_status(hass: Any) -> dict[str, Any]:
    """Bounded status only; no registry identifiers or raw sensor values."""
    result = {"device_registered": False, "platforms_loaded": False,
              "control_status": "not_configured", "sensor_count": 0}
    try:
        active = getattr(hass, "data", {}).get("venta_homekit_native", {})
        result["device_registered"] = bool(active.get("native_device"))
        result["platforms_loaded"] = active.get("native_ui_platforms_loaded") is True
        controller = active.get("native_control")
        if controller is None:
            return result
        if not result["platforms_loaded"]:
            result["control_status"] = "not_enabled"
        elif controller.admission is None or not controller.admission():
            result["control_status"] = "review_exports"
        else:
            from .native_control import ControlError
            try:
                controller.state("humidifier")
            except ControlError:
                result["control_status"] = "source_unavailable"
            else:
                result["control_status"] = "ready"
        sensors = active.get("native_sensors")
        if sensors is not None:
            result["sensor_count"] = 2 + sum(
                role in sensors.roles for role in ("pm25", "water_level", "filter_days", "cleaning_days", "service_days"))
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        result["control_status"] = "unknown"
    return result


def collect_diagnostics(
    hass: Any,
    *,
    entity_ids: dict[str, Any],
    bridge_entry_id: str | None,
    home_assistant_version: str,
    integration_dir: Path,
    homekit_ready_state: Any = "running",
) -> dict[str, Any]:
    """Return strict allow-listed schema; never include an entity ID or raw state."""
    required = ("humidifier",) + _LINKED
    config_state = "complete" if all(
        isinstance(entity_ids.get(k), str) and entity_ids[k].strip()
        for k in required
    ) and isinstance(bridge_entry_id, str) and bridge_entry_id.strip() else "incomplete"
    try:
        entries = hass.config_entries.async_entries("localtuya")
    except (AttributeError, KeyError, TypeError):
        entries = None
    localtuya = _localtuya_status(entries)
    config_dir = getattr(getattr(hass, "config", None), "config_dir", None)
    if isinstance(config_dir, str) and config_dir:
        localtuya_version = _manifest_version(
            Path(config_dir) / "custom_components" / "localtuya" / "manifest.json"
        )
    else:
        localtuya_version = "unknown"
    humidifier = _entity_status(
        hass.states, entity_ids.get("humidifier"), is_device=True
    )
    linked = {key: _entity_status(hass.states, entity_ids.get(key)) for key in _LINKED}
    bridge = _bridge_status(hass, bridge_entry_id, homekit_ready_state)
    source_mode = _source_mode_status(hass.states, entity_ids.get("humidifier"), humidifier)

    if config_state != "complete":
        recommendation = "review_venta_configuration"
    elif localtuya == "not_configured":
        recommendation = "check_localtuya_configuration"
    elif localtuya == "not_loaded":
        recommendation = "check_localtuya_load_state"
    elif humidifier in ("unavailable", "unknown", "missing"):
        recommendation = "check_localtuya_connection_logs"
    elif bridge != "ready":
        recommendation = "check_existing_homekit_bridge"
    elif any(value != "available" for value in linked.values()):
        recommendation = "check_missing_linked_entities"
    elif source_mode in ("missing", "unknown", "unrecognized"):
        recommendation = "check_localtuya_mode_mapping"
    else:
        recommendation = "none"

    return {
        "schema": 1,
        "integration_version": _manifest_version(integration_dir / "manifest.json"),
        "home_assistant_version": _safe_version(home_assistant_version),
        "localtuya_version": localtuya_version,
        "configuration": config_state,
        "localtuya": localtuya,
        "humidifier": humidifier,
        "source_mode": source_mode,
        "linked_entities": linked,
        "homekit_bridge": bridge,
        "native_ui": native_ui_status(hass),
        "recommendation": recommendation,
        # Historical LocalTuya handshake errors are NOT observable via HA
        # state alone. Never infer a root cause from 'unavailable'.
        "protocol_error": "not_available_from_entity_state",
    }


class _HAPSnapshot:
    """Ephemeral evidence. Never print digests or store raw HAP descriptors."""
    __slots__ = ("_ordered", "_by_aid", "_members", "_allocation")

    def __init__(self, ordered: bytes, by_aid: bytes, members: bytes, allocation: bytes) -> None:
        self._ordered = ordered
        self._by_aid = by_aid
        self._members = members
        self._allocation = allocation


def _capture_hap(bridge) -> _HAPSnapshot | None:
    """Take a value-free, read-only view of the selected runtime HAP driver."""
    try:
        # AccessoryDriver.get_accessories may log the entire descriptor at
        # DEBUG level. Serialize the selected bridge directly instead.
        accessories = bridge.to_HAP(include_value=False)
        if not isinstance(accessories, list) or not 1 <= len(accessories) <= 150:
            return None

        def register_id(obj, key, seen):
            value = obj[key]
            if type(value) is not int or value <= 0 or value in seen:
                raise ValueError("invalid_hap_id")
            seen.add(value)

        aids = set()
        for accessory in accessories:
            register_id(accessory, "aid", aids)
            iids = set()
            services = accessory["services"]
            if not isinstance(services, list):
                return None
            for service in services:
                register_id(service, "iid", iids)
                chars = service["characteristics"]
                if not isinstance(chars, list):
                    return None
                for char in chars:
                    register_id(char, "iid", iids)
                    if "value" in char:
                        return None
        if 1 not in aids:
            return None

        def fingerprint(nodes):
            encoded = json.dumps(
                nodes, sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode()
            if len(encoded) > 1024 * 1024:
                raise ValueError("hap_descriptor_too_large")
            return hashlib.sha256(encoded).digest()

        # Normalize only the outer AID order. Any IID/metadata/order change
        # inside an accessory is intentionally classified as a layout change.
        ordered_by_aid = sorted(accessories, key=lambda node: node["aid"])
        assignments = [
            (acc["aid"], sorted(
                (svc["iid"], sorted(char["iid"] for char in svc["characteristics"]))
                for svc in acc["services"]
            ))
            for acc in ordered_by_aid
        ]
        return _HAPSnapshot(
            fingerprint(accessories),
            fingerprint(ordered_by_aid),
            fingerprint(sorted(aids)),
            fingerprint(assignments),
        )
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
        return None


def _classify_hap(before: _HAPSnapshot | None, after: _HAPSnapshot | None) -> str:
    """Output only a category. This diagnostic never changes release gates."""
    if before is None or after is None:
        return "unverified"
    if before._by_aid != after._by_aid:
        return "layout_changed"
    if before._ordered != after._ordered:
        return "aid_order_only"
    return "unchanged"


def _classify_hap_detail(before: _HAPSnapshot | None, after: _HAPSnapshot | None) -> str:
    """Distinguish loss of an AID and changed IID associations without exporting IDs."""
    category = _classify_hap(before, after)
    if category != "layout_changed" or before is None or after is None:
        return category
    if before._members != after._members:
        return "accessory_set_changed"
    if before._allocation != after._allocation:
        return "service_or_characteristic_ids_changed"
    return "descriptor_changed"


def _selected_hap_bridge(hass: Any, entry_id: str | None, ready_state: Any) -> Any:
    """Only read the configured, running bridge, never an accessory-mode entry."""
    if not isinstance(entry_id, str) or not entry_id:
        return None
    try:
        entry = hass.config_entries.async_get_entry(entry_id)
        homekit = entry.runtime_data.homekit
        if entry.domain != "homekit" or homekit.status != ready_state:
            return None
        bridge = homekit.bridge
        driver = homekit.driver
        if bridge is not None and driver.accessory is bridge:
            return bridge
    except (AttributeError, KeyError, TypeError):
        pass
    return None


def remember_homekit_layout(
    hass: Any, entry_id: str | None, *, ready_state: Any,
) -> None:
    """Keep only fingerprints from the first readiness sample, in memory."""
    all_data = getattr(hass, "data", None)
    if all_data is None:
        return
    data = all_data.get("venta_homekit_native")
    key = "homekit_layout_at_ready"
    if not isinstance(data, dict) or key in data:
        return
    snapshot = _capture_hap(_selected_hap_bridge(hass, entry_id, ready_state))
    if snapshot is not None:
        data[key] = (entry_id, snapshot)


def homekit_layout_change(
    hass: Any, entry_id: str | None, *, ready_state: Any, detailed: bool = False,
) -> str:
    """Report one class. No configuration, storage or pairing data are read."""
    all_data = getattr(hass, "data", None)
    data = all_data.get("venta_homekit_native") if all_data is not None else None
    sample = data.get("homekit_layout_at_ready") if isinstance(data, dict) else None
    if sample is None or sample[0] != entry_id:
        return "unverified"
    classify = _classify_hap_detail if detailed else _classify_hap
    return classify(sample[1], _capture_hap(_selected_hap_bridge(hass, entry_id, ready_state)))


def _native_binding_status(hass: Any, entry: Any) -> str:
    """Classify the configured LocalTuya registry source without exposing IDs."""
    from .proxy import is_bound_root, source_root

    try:
        root = source_root(hass, entry)
        if root is None:
            return "missing"
        if root.platform == "localtuya" and root.disabled_by is not None:
            return "disabled"
        return "registered" if is_bound_root(root) else "invalid"
    except (AttributeError, KeyError, TypeError, ValueError):
        return "unknown"


def _native_diagnostics(hass: Any, entry: Any, source: Any) -> dict[str, str]:
    result = {
        "profile": "native_only", "source_binding": "invalid",
        "source_state": "not_checked",
    }
    if (not isinstance(source, str) or not source.startswith("humidifier.")
            or not source.partition(".")[2]):
        return result
    binding = _native_binding_status(hass, entry)
    result["source_binding"] = binding
    if binding == "registered":
        # This is the cached HA state, not a network or MQTT probe.
        state = _entity_status(getattr(hass, "states", None), source, is_device=True)
        result["source_state"] = state if state in ("off", "on", "missing", "unavailable") else "unknown"
    return result


async def async_get_config_entry_diagnostics(hass: Any, entry: Any) -> dict[str, str]:
    """Expose only privacy-safe status through the standard HA download."""
    domain = "venta_homekit_native"
    result = {"homekit_layout_change": "unverified"}
    if getattr(entry, "domain", None) != domain:
        return result
    entry_data = getattr(entry, "data", None)
    if entry_data is not None and entry_data.get("native_only") is True:
        return _native_diagnostics(hass, entry, entry_data.get("humidifier_entity"))
    data = getattr(hass, "data", {}).get(domain)
    if not isinstance(data, dict):
        return result
    owner = data.get("config_entry_id")
    if owner is not None and owner != getattr(entry, "entry_id", None):
        return result
    detailed = data.get("homekit_diagnostic_detail")
    if callable(detailed):
        detail = detailed()
        if type(detail) is str:
            if detail in {"accessory_set_changed", "service_or_characteristic_ids_changed", "descriptor_changed"}:
                return {"homekit_layout_change": "layout_changed", "homekit_layout_detail": detail}
            if detail in {"unchanged", "aid_order_only"}:
                return {"homekit_layout_change": detail}
        return result
    sample = data.get("homekit_diagnostic")
    if callable(sample):
        category = sample()
        if type(category) is str and category in {"unchanged", "aid_order_only", "layout_changed"}:
            result["homekit_layout_change"] = category
    return result
