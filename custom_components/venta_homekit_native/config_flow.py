"""Safe, single-instance Venta setup from existing LocalTuya and HomeKit entities.

The flow never operates a device, creates HomeKit accessories, changes a bridge,
or silently guesses the five related entities. The registry is re-read on submit.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from . import DOMAIN
from .source_pin import FIELD as NATIVE_SOURCE_PIN, fingerprint
from .install_localtuya_template import install as install_localtuya_template
from .qr_auth import QrError, QrSession, QrState
from .entity_discovery import (
    DiscoveryError,
    ROLES,
    discover_from_hass,
    validate_from_hass,
)


# Short QrError codes -> abort reasons shown to the user; anything else is "qr_failed".
QR_ABORTS = {
    "qr_expired": "qr_expired",
    "qr_cancelled": "qr_cancelled",
    "auth_denied": "qr_denied",
    "device_not_found": "qr_no_devices",
    "region_unsupported": "qr_region_unsupported",
}


class VentaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure the already-existing AW730 accessory, not a second bridge."""

    VERSION = 1

    def __init__(self) -> None:
        super().__init__()
        self._humidifier: str | None = None
        self._bridge_id: str | None = None
        self._migration_snapshot: tuple[str, ...] | None = None
        self._native_sources: dict[str, tuple[str, str, str]] | None = None
        self._existing_before_new_setup: frozenset[str] | None = None
        self._qr: QrSession | None = None
        self._qr_payload = None  # Secret; kept in memory only while the QR is shown

    def _choices(self) -> tuple[dict[str, str], dict[str, str]]:
        registry = er.async_get(self.hass)
        humidifiers = self._humidifier_labels(self._humidifier_entries(registry))
        bridges = {
            entry.entry_id: entry.title
            for entry in self.hass.config_entries.async_entries("homekit")
            if entry.options.get("mode", "bridge") == "bridge"
        }
        return dict(sorted(humidifiers.items())), dict(sorted(bridges.items()))

    @staticmethod
    def _humidifier_entries(registry):
        return {
            entry.entity_id: entry for entry in registry.entities.values()
            if isinstance(entry.entity_id, str)
            and entry.entity_id.startswith("humidifier.")
            and entry.platform == "localtuya"
            and entry.disabled_by is None
            and entry.hidden_by is None
            and bool(entry.device_id)
            and bool(entry.config_entry_id)
        }

    @staticmethod
    def _humidifier_labels(entries):
        def label(item):
            key, entry = item
            for text in (getattr(entry, "name", None), getattr(entry, "original_name", None)):
                if isinstance(text, str) and text.strip():
                    return text.strip()
            return key

        labels = {key: label((key, entry)) for key, entry in sorted(entries.items())}
        counts = Counter(title.casefold() for title in labels.values())
        return {key: f"{title} ({key})" if counts[title.casefold()] > 1 else title
                for key, title in labels.items()}

    def _native_candidates(self):
        entries = self._humidifier_entries(er.async_get(self.hass))
        identities = {}
        for key, entry in entries.items():
            binding = (entry.config_entry_id, entry.device_id, getattr(entry, "unique_id", None))
            if all(isinstance(part, str) and part for part in binding):
                identities[key] = binding
        return self._humidifier_labels({key: entries[key] for key in identities}), identities

    def _setup_candidates(self):
        labels, identities = self._native_candidates()
        if self._existing_before_new_setup is None:
            return labels, identities
        added = {key: value for key, value in identities.items()
                 if key not in self._existing_before_new_setup}
        return {key: labels[key] for key in added}, added

    def _bridge(self) -> Any | None:
        """Look up by stable ID on every request; titles are not unique."""
        return next(
            (
                entry
                for entry in self.hass.config_entries.async_entries("homekit")
                if entry.entry_id == self._bridge_id
            ),
            None,
        )

    def _bridge_error(self) -> str | None:
        bridge = self._bridge()
        if bridge is None or bridge.options.get("mode", "bridge") != "bridge":
            return "bridge_unavailable"
        filters = bridge.options.get("filter") or {}
        includes = filters.get("include_entities") or []
        excludes = filters.get("exclude_entities") or []
        if (includes and self._humidifier not in includes) or (
            self._humidifier in excludes
        ):
            return "bridge_excludes_humidifier"
        return None

    def _already_installed(self) -> bool:
        """Never combine UI setup with the existing YAML-driven global patch."""
        return bool(
            self.hass.data.get(DOMAIN, {}).get("patched")
            or self._async_current_entries()
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Choose one LocalTuya humidifier and an existing HomeKit bridge."""
        # Interactive migration is distinct from a second installation.
        # This never writes YAML, unloads HomeKit, or starts a second bridge.
        if self.hass.data.get(DOMAIN, {}).get("legacy_yaml"):
            return await self.async_step_existing_yaml()
        if self._already_installed():
            return self.async_abort(reason="single_instance_allowed")

        # Explicit legacy requests retain their original validation.
        if user_input is not None and "bridge_entry_id" in user_input and self._existing_before_new_setup is None:
            return await self.async_step_legacy_bridge(user_input)
        if (user_input is not None and user_input.get("add_new_device") is True
                and self._existing_before_new_setup is None):
            self._existing_before_new_setup = frozenset(self._native_candidates()[1])
            return await self.async_step_prepare_template()

        humidifiers, offered = self._setup_candidates()
        if not humidifiers:
            if self._existing_before_new_setup is not None:
                return await self.async_step_template_ready(user_input)
            if user_input is None:
                self._existing_before_new_setup = frozenset()
                return await self.async_step_prepare_template()
            return self.async_abort(reason="localtuya_humidifier_missing")
        errors = {}
        if user_input is not None:
            humidifier = user_input.get("humidifier_entity")
            if not isinstance(humidifier, str) or humidifier not in offered:
                errors["humidifier_entity"] = "invalid_humidifier"
            elif not self._native_sources or self._native_sources.get(humidifier) != offered[humidifier]:
                errors["humidifier_entity"] = "source_changed_review"
            elif (self._existing_before_new_setup is not None
                  and user_input.get("confirm_aw730") is not True):
                errors["confirm_aw730"] = "aw730_confirmation_required"
            else:
                await self.async_set_unique_id(humidifier)
                self._abort_if_unique_id_configured()
                # HA's unique-id check may await; do not save an identity
                # that changed while the wizard was resolving duplicates.
                _, current = self._setup_candidates()
                if current.get(humidifier) == offered[humidifier]:
                    return self.async_create_entry(
                        title="Venta AW730",
                        data={
                            "humidifier_entity": humidifier, "native_only": True,
                            NATIVE_SOURCE_PIN: fingerprint(current[humidifier]),
                        },
                    )
                humidifiers, offered = self._setup_candidates()
                if not humidifiers:
                    return self.async_abort(reason="localtuya_humidifier_missing")
                errors["humidifier_entity"] = "source_changed_review"
        self._native_sources = offered
        if self._existing_before_new_setup is None:
            fields = {
                vol.Optional("humidifier_entity"): vol.In(humidifiers),
                vol.Optional("add_new_device", default=False): bool,
            }
        else:
            fields = {
                vol.Required("humidifier_entity"): vol.In(humidifiers),
                vol.Optional("confirm_aw730", default=False): bool,
            }
        return self.async_show_form(step_id="user", data_schema=vol.Schema(fields), errors=errors)

    async def async_step_prepare_template(self, user_input=None):
        """Offer first-install preparation without requiring a terminal."""
        if self._already_installed() or self.hass.data.get(DOMAIN, {}).get("legacy_yaml"):
            return await self.async_step_user()
        if self._setup_candidates()[0]:
            return await self.async_step_user()

        errors = {}
        if user_input is not None:
            try:
                # The manual installer defaults to replace=False: an existing
                # custom template and the LocalTuya entry are never changed.
                await self.hass.async_add_executor_job(
                    install_localtuya_template, Path(self.hass.config.config_dir)
                )
            except (OSError, RuntimeError):
                errors["base"] = "template_prepare_failed"
            else:
                return await self.async_step_template_ready()
        return self.async_show_form(
            step_id="prepare_template", data_schema=vol.Schema({}), errors=errors,
        )

    async def async_step_template_ready(self, user_input=None):
        """Continue when the user has added the device in LocalTuya."""
        if (self._already_installed() or self.hass.data.get(DOMAIN, {}).get("legacy_yaml")
                or self._setup_candidates()[0]):
            return await self.async_step_user()
        errors = {"base": "localtuya_device_not_ready"} if user_input is not None else {}
        return self.async_show_form(
            step_id="template_ready", data_schema=vol.Schema({}), errors=errors,
        )

    def _qr_factory(self):
        """A QR client exists only if one was registered; none ships yet (V140-10)."""
        factory = self.hass.data.get(DOMAIN, {}).get("qr_client_factory")
        return factory if callable(factory) else None

    def _qr_close(self) -> None:
        self._qr_payload = None

    async def async_step_qr(self, user_input=None):
        """Hidden entry point (flow source "qr"): show the QR, poll, then pick a device.

        It is not offered by any menu and aborts unless a client factory is
        registered, so the normal wizard is unchanged. It never creates a LAN
        connection or an entry: the LocalTuya handoff is still an open decision.
        """
        factory = self._qr_factory()
        if factory is None or self._already_installed():
            return self.async_abort(reason="qr_unavailable")
        if self._qr is None:
            session = QrSession(factory())
            try:
                challenge = await self.hass.async_add_executor_job(session.begin)
            except QrError as err:
                return self.async_abort(reason=QR_ABORTS.get(err.code, "qr_failed"))
            self._qr, self._qr_payload = session, challenge.payload
        if self._qr_payload is None:
            return self.async_abort(reason="qr_unavailable")
        errors = {}
        if user_input is not None:
            if user_input.get("cancel") is True:
                await self.hass.async_add_executor_job(self._qr.cancel)
                self._qr_close()
                return self.async_abort(reason="qr_cancelled")
            state = await self.hass.async_add_executor_job(self._qr.poll)
            if state is QrState.CONFIRMED:
                self._qr_close()
                return await self.async_step_qr_pick()
            if state is not QrState.PENDING:
                self._qr_close()
                return self.async_abort(reason=QR_ABORTS.get(self._qr.error_code, "qr_failed"))
            errors["base"] = "qr_not_confirmed"
        return self.async_show_form(
            step_id="qr",
            data_schema=vol.Schema({vol.Optional("cancel", default=False): bool}),
            errors=errors,
            description_placeholders={"qr_payload": self._qr_payload.reveal()},
        )

    async def async_step_qr_pick(self, user_input=None):
        """Choose one device found by the confirmed QR; keys never leave the session."""
        if self._qr is None or self._qr.state is not QrState.CONFIRMED:
            return self.async_abort(reason="qr_unavailable")
        offered = {d.device_id: (d.name or d.device_id) for d in self._qr.devices}
        errors = {}
        if user_input is not None:
            if user_input.get("device") in offered:
                # Provisioning the key into LocalTuya without a second LAN client
                # is undecided, so nothing is saved here.
                return self.async_abort(reason="qr_handoff_pending")
            errors["device"] = "invalid_qr_device"
        return self.async_show_form(
            step_id="qr_pick",
            data_schema=vol.Schema({vol.Required("device"): vol.In(offered)}),
            errors=errors,
            description_placeholders={},
        )

    async def async_step_existing_yaml(self, user_input=None):
        """Render the named menu step that HA validates before dispatching it."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if not self.hass.data.get(DOMAIN, {}).get("legacy_yaml"):
            return self.async_abort(reason="yaml_migration_unavailable")
        return self.async_show_menu(
            step_id="existing_yaml", menu_options=["native_from_legacy", "migrate_yaml"],
        )

    async def async_step_native_from_legacy(self, user_input=None):
        """Create native entities for the same device without changing YAML/HomeKit."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        active = self.hass.data.get(DOMAIN, {})
        legacy = active.get("legacy_yaml")
        if not active.get("patched") or not isinstance(legacy, dict):
            return self.async_abort(reason="yaml_migration_unavailable")
        humidifier = legacy.get("humidifier_entity")
        humidifiers, _bridges = self._choices()
        if humidifier not in humidifiers:
            return self.async_abort(reason="localtuya_humidifier_missing")
        await self.async_set_unique_id(humidifier)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Venta AW730",
            data={"humidifier_entity": humidifier, "native_only": True},
        )

    async def async_step_legacy_bridge(self, user_input=None):
        """Retain the explicit legacy bridge workflow."""
        humidifiers, bridges = self._choices()
        if not bridges:
            return self.async_abort(reason="homekit_bridge_missing")

        errors: dict[str, str] = {}
        if user_input is not None:
            humidifier = user_input.get("humidifier_entity")
            bridge = user_input.get("bridge_entry_id")
            if humidifier not in humidifiers:
                errors["humidifier_entity"] = "invalid_humidifier"
            if bridge not in bridges:
                errors["bridge_entry_id"] = "bridge_unavailable"
            if not errors:
                self._humidifier = humidifier
                self._bridge_id = bridge
                if problem := self._bridge_error():
                    errors["bridge_entry_id"] = problem
                else:
                    try:
                        discover_from_hass(self.hass, humidifier)
                    except DiscoveryError:
                        errors["humidifier_entity"] = "invalid_humidifier"
                    else:
                        await self.async_set_unique_id(humidifier)
                        self._abort_if_unique_id_configured()
                        return await self.async_step_entities()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required("humidifier_entity"): vol.In(humidifiers),
                vol.Required("bridge_entry_id"): vol.In(bridges),
            }),
            errors=errors,
        )

    async def async_step_entities(self, user_input: dict[str, Any] | None = None):
        """Require explicit role choices and reject changed registrations."""
        if self._already_installed():
            return self.async_abort(reason="single_instance_allowed")
        if not self._humidifier or not self._bridge_id:
            return await self.async_step_user()
        if problem := self._bridge_error():
            return self.async_abort(reason=problem)

        try:
            plan = discover_from_hass(self.hass, self._humidifier)
        except DiscoveryError:
            return self.async_abort(reason="localtuya_humidifier_missing")
        if not plan["can_submit"]:
            return self.async_abort(reason="required_entities_missing")

        errors: dict[str, str] = {}
        if user_input is not None:
            selections = {
                role: user_input.get(f"{role}_entity")
                for role in ROLES
            }
            confirmed = frozenset(
                role for role in ("temperature", "humidity")
                if user_input.get(f"confirm_{role}", False) is True
            )
            try:
                problems = validate_from_hass(
                    self.hass,
                    self._humidifier,
                    selections,
                    confirmed_unclassified=confirmed,
                )
            except DiscoveryError:
                return self.async_abort(reason="localtuya_humidifier_missing")

            errors = {
                f"{role}_entity": "invalid_entity"
                for role in ROLES
                if role in problems
            }
            if problems.get("_form") or problems.get("_confirmation"):
                errors["base"] = "invalid_entity"
            if not errors:
                if self._bridge_error():
                    return self.async_abort(reason="bridge_unavailable")
                if self._already_installed():
                    return self.async_abort(reason="single_instance_allowed")
                await self.async_set_unique_id(self._humidifier)
                self._abort_if_unique_id_configured()
                bridge = self._bridge()
                return self.async_create_entry(
                    title="Venta AW730",
                    data={
                        "humidifier_entity": self._humidifier,
                        "bridge_entry_id": self._bridge_id,
                        "bridge_title": bridge.title,
                        "confirmed_unclassified": sorted(confirmed),
                        **{
                            f"{role}_entity": selections[role]
                            for role in ROLES
                        },
                    },
                )

        schema: dict[Any, Any] = {
            vol.Required(f"{role}_entity"): vol.In(
                plan["roles"][role]["options"]
            )
            for role in ROLES
        }
        for role in ("temperature", "humidity"):
            if plan["roles"][role]["unclassified"]:
                schema[vol.Optional(f"confirm_{role}", default=False)] = bool

        return self.async_show_form(
            step_id="entities",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_import(self, user_input: dict[str, Any] | None = None):
        """Never silently migrate YAML through the automatic import source."""
        return self.async_abort(reason="interactive_yaml_migration_required")

    async def async_step_migrate_yaml(
        self, user_input: dict[str, Any] | None = None
    ):
        """Opt-in, restart-bound transfer of the existing seven YAML values.

        Creating the entry does NOT remove or disable the active YAML patch.
        The entry intentionally fails to set up until YAML is removed and HA
        restarted; rollback is simply restoring the original seven YAML keys.
        """
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        active = self.hass.data.get(DOMAIN, {})
        legacy = active.get("legacy_yaml")
        required = (
            "humidifier_entity", "bridge_title", "fan_entity", "led_entity",
            "brightness_entity", "temperature_entity", "humidity_entity",
            "bridge_entry_id",
        )
        if not active.get("patched") or not isinstance(legacy, dict) or any(
            not isinstance(legacy.get(key), str) or not legacy[key]
            for key in required
        ):
            return self.async_abort(reason="yaml_migration_unavailable")

        fingerprint = tuple(legacy[key] for key in required)
        if self._migration_snapshot is None:
            self._migration_snapshot = fingerprint
        elif fingerprint != self._migration_snapshot:
            return self.async_abort(reason="yaml_migration_unavailable")

        self._humidifier = legacy["humidifier_entity"]
        self._bridge_id = legacy["bridge_entry_id"]
        if self._bridge_error():
            return self.async_abort(reason="bridge_unavailable")

        try:
            plan = discover_from_hass(self.hass, self._humidifier)
        except DiscoveryError:
            return self.async_abort(reason="localtuya_humidifier_missing")
        if not plan["can_submit"]:
            return self.async_abort(reason="required_entities_missing")

        choices = {
            role: legacy[f"{role}_entity"] for role in ROLES
        }
        errors: dict[str, str] = {}
        if user_input is not None:
            if (
                user_input.get("confirm_backup") is not True
                or user_input.get("confirm_remove_yaml_and_restart") is not True
            ):
                errors["base"] = "yaml_migration_confirmation_required"
            else:
                confirmed = frozenset(
                    role for role in ("temperature", "humidity")
                    if user_input.get(f"confirm_{role}") is True
                )
                try:
                    problems = validate_from_hass(
                        self.hass, self._humidifier, choices,
                        confirmed_unclassified=confirmed,
                    )
                except DiscoveryError:
                    return self.async_abort(reason="localtuya_humidifier_missing")
                if problems:
                    errors["base"] = "yaml_migration_entities_changed"
                elif self._bridge_error():
                    # A stale confirmation cannot bind another HomeKit bridge.
                    return self.async_abort(reason="yaml_migration_unavailable")
                elif self._async_current_entries():
                    return self.async_abort(reason="single_instance_allowed")
                else:
                    await self.async_set_unique_id(self._humidifier)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="Venta AW730",
                        data={
                            **{key: legacy[key] for key in required},
                            "confirmed_unclassified": sorted(confirmed),
                            "migration_from_yaml": True,
                        },
                    )

        schema: dict[Any, Any] = {
            vol.Required("confirm_backup", default=False): bool,
            vol.Required("confirm_remove_yaml_and_restart", default=False): bool,
        }
        for role in ("temperature", "humidity"):
            if choices[role] in plan["roles"][role]["unclassified"]:
                schema[vol.Required(f"confirm_{role}", default=False)] = bool
        return self.async_show_form(
            step_id="migrate_yaml",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Offer a safe, non-applying review of an existing UI config entry."""
        from .options_flow import VentaOptionsFlow

        return VentaOptionsFlow()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ):
        """Commit a reviewed same-bridge binding for the NEXT HA restart.

        No reload, HomeKit dispatch, accessory recreation or LocalTuya calls
        occur in this flow. A different bridge would change Apple Home
        identity and is deliberately rejected, even if its name is identical.
        """
        from .binding_review import (
            BRIDGE, SOURCE, ROLE_FIELDS, mapping_changed, review_proposal,
        )
        from .options_flow import PROPOSAL, SOURCE_SNAPSHOT, binding_snapshot

        entry = self._get_reconfigure_entry()
        current = dict(entry.data)
        active = self.hass.data.get(DOMAIN, {})
        if active.get("patched") and active.get("config_entry_id") != entry.entry_id:
            return self.async_abort(reason="yaml_or_other_owner")

        options = dict(entry.options)
        proposal = options.get(PROPOSAL)
        if not isinstance(proposal, dict) or (
            options.get(SOURCE_SNAPSHOT) != binding_snapshot(current)
        ):
            return self.async_abort(reason="no_valid_review_proposal")
        if proposal.get(SOURCE) != current.get(SOURCE):
            return self.async_abort(reason="wrong_humidifier")
        if proposal.get(BRIDGE) != current.get(BRIDGE):
            return self.async_abort(reason="bridge_change_requires_canary")
        if not mapping_changed(current, proposal):
            return self.async_abort(reason="no_changes")

        selections = {
            role: proposal.get(f"{role}_entity") for role in ROLES
        }
        try:
            confirmed = frozenset(proposal.get("confirmed_unclassified", []))
            problems, refreshed = review_proposal(
                self.hass, current, proposal.get(BRIDGE), selections,
                confirmed_unclassified=confirmed,
            )
        except (TypeError, ValueError):
            return self.async_abort(reason="staged_entities_changed")
        if problems or refreshed is None or any(
            proposal.get(key) != refreshed.get(key)
            for key in (SOURCE, BRIDGE, *ROLE_FIELDS)
        ):
            return self.async_abort(reason="staged_entities_changed")

        errors: dict[str, str] = {}
        if user_input is not None:
            if (
                user_input.get("confirm_backup") is not True
                or user_input.get("confirm_manual_restart") is not True
            ):
                errors["base"] = "restart_confirmation_required"
            else:
                await self.async_set_unique_id(current[SOURCE])
                self._abort_if_unique_id_mismatch()
                # A config-entry update must not retarget a running HAP
                # accessory. A fresh HA process applies the new role IDs.
                active = self.hass.data.get(DOMAIN, {})
                if active.get("patched") and active.get("config_entry_id") != entry.entry_id:
                    return self.async_abort(reason="yaml_or_other_owner")
                from .native_control import ControlError, review_role_change

                try:
                    native_pins = review_role_change(self.hass, current, {**current, **refreshed})
                except (ControlError, AttributeError, RuntimeError, TypeError, ValueError):
                    return self.async_abort(reason="staged_entities_changed")
                new_options = dict(options)
                new_options.pop(PROPOSAL, None)
                new_options.pop(SOURCE_SNAPSHOT, None)
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={**current, **refreshed, **native_pins},
                    options=new_options,
                )
                return self.async_abort(reason="restart_required_for_reconfigure")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({
                vol.Required("confirm_backup", default=False): bool,
                vol.Required("confirm_manual_restart", default=False): bool,
            }),
            errors=errors,
        )
