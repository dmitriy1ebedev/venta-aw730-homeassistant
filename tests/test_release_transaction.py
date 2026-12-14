"""Synthetic guarded release transactions: no Docker or owner data."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import ha_release_transaction as rel


class VentaReleaseTransactionTests(unittest.TestCase):
    BRIDGE = "ci-homekit-bridge"
    ENTITY = "humidifier.fixture_venta"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "ha"
        self.ledger = self.base / "release-ledger"
        self.scratch = self.base / "ram"
        self.scratch.mkdir()
        self.source = self.base / "source"
        self.component = self.root / "custom_components/venta_homekit_native"
        self.component.mkdir(parents=True)
        new = self.source / "custom_components/venta_homekit_native"
        new.mkdir(parents=True)
        (new / "templates").mkdir()
        (new / "manifest.json").write_text(
            json.dumps({"domain": rel.DOMAIN, "version": rel.NEW}),
            encoding="utf-8",
        )
        (new / "__init__.py").write_text("VERSION = '1.2.0'\n")
        (new / "services.yaml").write_text("reload_venta:\n")
        (new / "install_localtuya_template.py").write_text("pass\n")
        (new / "templates/venta_aw730.yaml").write_text("name: fixture\n")
        (self.source / "VERSION").write_text(rel.NEW + "\n")
        (self.component / "manifest.json").write_text(
            json.dumps({"domain": rel.DOMAIN, "version": rel.EXPECTED_OLD}),
            encoding="utf-8",
        )
        (self.component / "__init__.py").write_text("ORIGINAL_INSTALL\n")
        (self.component / "user-custom.conf").write_text("custom content\n")
        (self.root / ".storage").mkdir()
        (self.root / "configuration.yaml").write_text(
            f"venta_homekit_native:\n  humidifier_entity: {self.ENTITY}\n",
            encoding="utf-8",
        )
        entries = {
            "data": {"entries": [{
                "domain": "homekit",
                "entry_id": self.BRIDGE,
                "options": {
                    "mode": "bridge", "filter": {"include_entities": [self.ENTITY]},
                },
            }]}
        }
        (self.root / ".storage/core.config_entries").write_text(json.dumps(entries))
        self.files = {
            f".storage/homekit.{self.BRIDGE}.aids": b'{"data":{"aids":{}}}',
            f".storage/homekit.{self.BRIDGE}.iids": b'{"data":{"iids":{}}}',
            f".storage/homekit.{self.BRIDGE}.state":
                b'{"private_key":"fixture","public_key":"fixture","paired_clients":{"fixture":{}},"config_version":1}',
        }
        for name, body in self.files.items():
            (self.root / name).write_bytes(body)

    def stage(self):
        with patch.object(rel, "verify_baseline", return_value=(
            self.BRIDGE, self.root / "backups/fake.tar"
        )):
            return rel.stage(self.source, self.root, self.ledger, self.scratch)

    def install(self):
        return rel.install(self.root, self.ledger)

    def test_fresh_backup_is_selected_by_authenticated_receipt_id_not_filename(self):
        def backup(name, slug):
            path = self.root / "backups" / name
            path.parent.mkdir(exist_ok=True)
            data = json.dumps({"slug": slug}).encode()
            with tarfile.open(path, "w") as archive:
                info = tarfile.TarInfo("./backup.json")
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            return path

        wanted = backup("Manual_backup_actual_format.tar", "0123abcd")
        backup("Custom_backup_unrelated.tar", "fedcba98")
        self.assertEqual(rel.fresh_backup_by_id(self.root, "0123abcd"), wanted)
        with self.assertRaisesRegex(ValueError, "invalid_native_backup_id"):
            rel.fresh_backup_by_id(self.root, "../invalid")
        repeat = backup("same_receipt_second_copy.tar", "0123abcd")
        with self.assertRaisesRegex(ValueError, "fresh_requested_native_backup_not_unique"):
            rel.fresh_backup_by_id(self.root, "0123abcd")
        repeat.unlink()
        stale = time.time() - 3 * 3600
        os.utime(wanted, (stale, stale))
        with self.assertRaisesRegex(ValueError, "fresh_requested_native_backup_not_unique"):
            rel.fresh_backup_by_id(self.root, "0123abcd")

    def _native_bridge_fixture(self):
        entries_file = self.root / ".storage/core.config_entries"
        entries = json.loads(entries_file.read_text())
        exposed = entries["data"]["entries"][0]["options"]["filter"]["include_entities"]
        exposed[:] = ["humidifier.venta_native"]
        entries["data"]["entries"].append({
            "domain": rel.DOMAIN, "entry_id": "native-fixture",
            "data": {"native_only": True, "humidifier_entity": self.ENTITY},
        })
        entries_file.write_text(json.dumps(entries))
        registry_file = self.root / ".storage/core.entity_registry"
        registered = [
            {"entity_id": "humidifier.venta_native", "platform": rel.DOMAIN,
             "config_entry_id": "native-fixture"},
            {"entity_id": self.ENTITY, "platform": "localtuya"},
        ]
        registry_file.write_text(json.dumps({"data": {"entities": registered}}))
        return registry_file, registered

    def test_1312_recognizes_confirmed_native_export_without_changing_yaml(self):
        self._native_bridge_fixture()
        config = self.root / "configuration.yaml"
        before = config.read_bytes()
        for version in ("1.3.12", "1.3.13"):
            with self.subTest(version=version), patch.object(rel, "NEW", version):
                self.assertEqual(rel.select_bridge(self.root), self.BRIDGE)
        self.assertEqual(config.read_bytes(), before)

    def test_1312_refuses_wrong_or_disabled_native_export(self):
        registry_file, registered = self._native_bridge_fixture()
        with patch.object(rel, "NEW", "1.3.12"):
            for edits in (
                {"config_entry_id": "unrelated-fixture"},
                {"platform": "localtuya"},
                {"disabled_by": "user"},
            ):
                with self.subTest(edits=edits):
                    mismatched = {**registered[0], **edits}
                    registry_file.write_text(json.dumps(
                        {"data": {"entities": [mismatched, registered[1]]}}
                    ))
                    with self.assertRaisesRegex(ValueError, "legacy_yaml_binding_not_present"):
                        rel.select_bridge(self.root)
            registry_file.write_text(json.dumps(
                {"data": {"entities": [*registered, registered[0]]}}
            ))
            with self.assertRaisesRegex(ValueError, "legacy_yaml_binding_not_present"):
                rel.select_bridge(self.root)

    def test_patch_transfer_keeps_rollback_outside_ha_component_discovery(self):
        parent = self.component.parent
        legacy = parent / ".venta-previous-1.2.0"
        legacy.mkdir()
        (legacy / "manifest.json").write_text(json.dumps({
            "domain": rel.DOMAIN, "version": "1.0.4",
        }))
        (legacy / "unchanged.txt").write_text("keep this previous backup")
        new = self.source / "custom_components" / rel.DOMAIN
        (new / "manifest.json").write_text(json.dumps({
            "domain": rel.DOMAIN, "version": "1.3.2",
        }))
        with patch.object(rel, "NEW", "1.3.2"):
            paths = rel.paths(self.root, self.ledger, rel.NEW)
            self.assertEqual(self.stage()["stage"], "READY")
            self.assertFalse(legacy.exists())
            saved = paths["staged"].parent / "legacy-1.2.0.backup"
            self.assertEqual((saved / "unchanged.txt").read_text(),
                             "keep this previous backup")
            self.assertEqual(self.install()["stage"], "INSTALLED_NEEDS_RESTART")
            self.assertNotEqual(paths["displaced"].parent, parent)
            self.assertEqual(sorted(x.name for x in parent.iterdir()), [rel.DOMAIN])
            self.assertEqual(rel.rollback(self.root, self.ledger, restore_storage=False)["status"],
                             "ROLLBACK_FILES_RESTORED")
            self.assertEqual(sorted(x.name for x in parent.iterdir()), [rel.DOMAIN])
            self.assertTrue(saved.exists())

    def test_133_pins_baseline_and_preserves_cold_rollback_layout(self):
        self._assert_out_of_scan_patch_roundtrip("1.3.3")

    def test_134_pins_baseline_and_preserves_cold_rollback_layout(self):
        self._assert_out_of_scan_patch_roundtrip("1.3.4")

    def test_135_pins_baseline_and_preserves_cold_rollback_layout(self):
        self._assert_out_of_scan_patch_roundtrip("1.3.5")

    def test_136_pins_baseline_and_preserves_cold_rollback_layout(self):
        self._assert_out_of_scan_patch_roundtrip("1.3.6")

    def test_patch_profiles_reject_homekit_drift_and_verify_137_rollback(self):
        for profile in ("patch-1.3.9", "patch-1.3.10", "patch-1.3.11"):
            with self.subTest(profile=profile):
                old, _, baseline_init = rel.RELEASE_PROFILES[profile]
                self.assertEqual(old, "1.3.7")
                self.assertEqual(baseline_init, rel.RELEASE_PROFILES["patch-1.3.8"][2])
                self.assertEqual(rel.EXPECTED_OLD_TREES[profile],
                                 rel.EXPECTED_OLD_TREES["patch-1.3.8"])
                self._assert_homekit_drift_rollback(profile)

    def test_1312_pins_verified_1311_and_restores_it_after_identity_drift(self):
        profile = "patch-1.3.12"
        # Immutable source of the verified 1.3.11 install: a4a1129.
        self.assertEqual(rel.RELEASE_PROFILES[profile], (
            "1.3.11", "1.3.12",
            "ea1507ede1744659f69dd6fbae36eae38d212fbdf8cdd0813f392659c7f1bb38",
        ))
        self.assertEqual(
            rel.EXPECTED_OLD_TREES[profile],
            "c49f7f3c82dd8608522985c84678a40c609f5ae25924225b9a6ccb46fa4a2194",
        )
        self._assert_homekit_drift_rollback(profile)

    def test_1313_pins_installed_1312_and_preserves_its_rollback(self):
        profile = "patch-1.3.13"
        self.assertEqual(rel.RELEASE_PROFILES[profile], (
            "1.3.12", "1.3.13",
            "ea1507ede1744659f69dd6fbae36eae38d212fbdf8cdd0813f392659c7f1bb38",
        ))
        self.assertEqual(
            rel.EXPECTED_OLD_TREES[profile],
            "f79513e3bec62ef2f7458b86b6147e244e398d6c0849f46cb316245d9751abe7",
        )
        self._assert_homekit_drift_rollback(profile)

    def test_1314_pins_installed_1313_and_preserves_its_rollback(self):
        profile = "patch-1.3.14"
        self.assertEqual(rel.RELEASE_PROFILES[profile], (
            "1.3.13", "1.3.14",
            "e3d28fabb23f670553667b4f0859b7f1ef7d8f02437aad2e26e62e875bee04fc",
        ))
        self.assertEqual(
            rel.EXPECTED_OLD_TREES[profile],
            "d0fd2289cfd4d4dc4c47e4fb83c88f67fd19646eaa89be79fb710069d66cb6c6",
        )
        self._assert_homekit_drift_rollback(profile)

    def test_1315_pins_installed_1314_and_preserves_its_rollback(self):
        profile = "patch-1.3.15"
        self.assertEqual(rel.RELEASE_PROFILES[profile], (
            "1.3.14", "1.3.15",
            "dd63eb9dc3e5352bae4e882497cde71673ed840a1dc8c78eb7b592f8cab6fb93",
        ))
        self.assertEqual(
            rel.EXPECTED_OLD_TREES[profile],
            "5dd70d8e8898781140a401080d4f9ffe6695d9cb17bf7ac0e4fbc83a570c19dc",
        )
        self._assert_homekit_drift_rollback(profile)

    def test_1316_pins_installed_1315_and_preserves_its_rollback(self):
        profile = "patch-1.3.16"
        self.assertEqual(rel.RELEASE_PROFILES[profile], (
            "1.3.15", "1.3.16",
            "dd63eb9dc3e5352bae4e882497cde71673ed840a1dc8c78eb7b592f8cab6fb93",
        ))
        self.assertEqual(
            rel.EXPECTED_OLD_TREES[profile],
            "793205f157717ab214f42d8712a286d99e5379e7984d70f866687138998317bc",
        )
        self.assertIn("1.3.16", rel.PATCH_TRANSFER_VERSIONS)
        self._assert_homekit_drift_rollback(profile)

    def _assert_homekit_drift_rollback(self, profile):
        old, new, _ = rel.RELEASE_PROFILES[profile]
        for directory, version in (
            (self.component, old), (self.source / "custom_components" / rel.DOMAIN, new),
        ):
            (directory / "manifest.json").write_text(json.dumps({
                "domain": rel.DOMAIN, "version": version,
            }))
        (self.source / "VERSION").write_text(new + "\n")
        original_component = rel.component_fingerprint(self.component)
        original_init = rel.sha((self.component / "__init__.py").read_bytes())
        with (
            patch.object(rel, "NEW", new),
            patch.object(rel, "EXPECTED_OLD", old),
            patch.object(rel, "EXPECTED_OLD_INIT_SHA256", original_init),
        ):
            self.stage()
            self.install()
            state = self.root / f".storage/homekit.{self.BRIDGE}.state"
            original_state = state.read_bytes()
            info = json.loads(original_state)
            info.update(private_key="different", config_version=2)
            state.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError,
                                        "IDENTITY_DRIFT_homekit_pairing_or_settings"):
                rel.verify(self.root, self.ledger, check_health=False)
            with patch.object(rel.subprocess, "run", side_effect=[
                SimpleNamespace(returncode=0, stdout="true"),
                SimpleNamespace(returncode=0),
            ]):
                rel.rollback(self.root, self.ledger)
            self.assertEqual(rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
                             "ROLLBACK_VERIFIED")
            self.assertEqual(state.read_bytes(), original_state)
            self.assertEqual(rel.component_fingerprint(self.component), original_component)

    def _assert_out_of_scan_patch_roundtrip(self, version):
        old, new, expected_init_sha = rel.RELEASE_PROFILES["patch-" + version]
        self.assertEqual((old, new), ("1.3.0", version))
        self.assertEqual(expected_init_sha, rel.RELEASE_PROFILES["patch-1.3.2"][2])
        for directory, version in (
            (self.component, old), (self.source / "custom_components" / rel.DOMAIN, new),
        ):
            (directory / "manifest.json").write_text(json.dumps({
                "domain": rel.DOMAIN, "version": version,
            }))
        (self.source / "VERSION").write_text(new + "\n")
        init = self.component / "__init__.py"
        saved_init = init.read_bytes()
        with (
            patch.object(rel, "NEW", new),
            patch.object(rel, "EXPECTED_OLD", old),
            patch.object(rel, "EXPECTED_OLD_INIT_SHA256", rel.sha(saved_init)),
        ):
            self.assertEqual(self.stage()["stage"], "READY")
            paths = rel.paths(self.root, self.ledger, new)
            self.assertNotEqual(paths["staged"].parent, self.component.parent)
            self.assertEqual(self.install()["stage"], "INSTALLED_NEEDS_RESTART")
            self.assertEqual(sorted(x.name for x in self.component.parent.iterdir()), [rel.DOMAIN])
            self.assertEqual(rel.verify(self.root, self.ledger, check_health=False)["status"],
                             "PRODUCTION_VERIFY_PASS")
            self.assertEqual(rel.rollback(self.root, self.ledger, restore_storage=False)["status"],
                             "ROLLBACK_FILES_RESTORED")
            self.assertEqual(rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
                             "ROLLBACK_VERIFIED")
            self.assertEqual(init.read_bytes(), saved_init)

    def test_patch_transfer_refuses_an_unrecognized_duplicate_manifest(self):
        parent = self.component.parent
        duplicate = parent / ".unknown-backup"
        duplicate.mkdir()
        (duplicate / "manifest.json").write_bytes((self.component / "manifest.json").read_bytes())
        with patch.object(rel, "NEW", "1.3.2"):
            paths = rel.paths(self.root, self.ledger, rel.NEW)
            with self.assertRaisesRegex(ValueError, "duplicate_venta_manifest_in_homeassistant_scan"):
                rel.prepare_patch_transfer(self.root, paths)
        self.assertTrue(duplicate.exists())
        self.assertTrue(self.component.exists())

    def test_patch_profile_checks_baseline_code_and_rechecks_at_install(self):
        old, new, fingerprint = rel.RELEASE_PROFILES["patch-1.3.1"]
        self.assertEqual((old, new), ("1.3.0", "1.3.1"))
        self.assertEqual(len(fingerprint), 64)
        baseline = self.component / "__init__.py"
        expected = rel.sha(baseline.read_bytes())
        rel.validate_live_code(self.component, expected)
        self.stage()
        baseline.write_text("DIFFERENT_COMPONENT")
        with patch.object(rel, "EXPECTED_OLD_INIT_SHA256", expected):
            with self.assertRaisesRegex(ValueError, "existing_code_fingerprint_mismatch"):
                self.install()
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"),
                         rel.EXPECTED_OLD)
        self.assertFalse(rel.paths(self.root, self.ledger, rel.NEW)["displaced"].exists())

    def test_source_version_and_existing_bridge_are_exact(self):
        self.assertEqual(rel.source_version(self.source), rel.NEW)
        self.assertEqual(rel.select_bridge(self.root), self.BRIDGE)

    def test_full_install_verify_and_rollback_no_live_ha(self):
        self.assertEqual(self.stage()["stage"], "READY")
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"),
                         rel.EXPECTED_OLD)
        self.assertEqual(self.install()["stage"], "INSTALLED_NEEDS_RESTART")
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"),
                         rel.NEW)
        self.assertEqual(
            rel.verify(self.root, self.ledger, check_health=False)["status"],
            "PRODUCTION_VERIFY_PASS",
        )
        self.assertEqual(
            rel.rollback(self.root, self.ledger, restore_storage=False)["status"],
            "ROLLBACK_FILES_RESTORED",
        )
        self.assertEqual(
            rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
            "ROLLBACK_VERIFIED",
        )
        self.assertEqual((self.component / "user-custom.conf").read_text(),
                         "custom content\n")
        self.assertEqual((self.component / "__init__.py").read_text(),
                         "ORIGINAL_INSTALL\n")

    def test_staging_never_modifies_old_component_or_yaml(self):
        old = (self.component / "manifest.json").read_bytes()
        yaml = (self.root / "configuration.yaml").read_bytes()
        self.stage()
        self.assertEqual((self.component / "manifest.json").read_bytes(), old)
        self.assertEqual((self.root / "configuration.yaml").read_bytes(), yaml)
        self.assertEqual(rel.receipt(
            rel.paths(self.root, self.ledger, rel.NEW)["meta"]
        )["status"], "STAGED")

    def test_invalid_new_manifest_prevents_preflight(self):
        p = self.source / "custom_components/venta_homekit_native/manifest.json"
        p.write_text('{"domain":"venta_homekit_native","version":"1.0.4"}')
        with self.assertRaises(ValueError):
            rel.source_version(self.source)
        self.assertFalse(self.ledger.exists())

    def test_modified_source_version_refuses_preflight(self):
        (self.source / "VERSION").write_text("1.0.4\n")
        with self.assertRaises(ValueError):
            rel.source_version(self.source)

    def test_no_automatic_duplicate_release_attempt(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.stage()

    def test_repeated_install_is_not_silently_idempotent(self):
        self.stage()
        self.install()
        with self.assertRaises(ValueError):
            self.install()

    def test_change_of_old_install_after_stage_blocks_apply(self):
        self.stage()
        original = self.component / "manifest.json"
        original.write_text(
            '{"domain":"venta_homekit_native","version":"1.0.4","note":"new"}'
        )
        with self.assertRaises(ValueError):
            self.install()

    def test_changed_legacy_yaml_is_detected_by_verify(self):
        self.stage()
        self.install()
        (self.root / "configuration.yaml").write_bytes(
            b"venta_homekit_native: changed\n"
        )
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_homekit_iids_changed_is_detected_by_verify(self):
        self.stage()
        self.install()
        (self.root / f".storage/homekit.{self.BRIDGE}.iids").write_text(
            '{"data":{"iids":{"changed":true}}}'
        )
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_known_unstable_homekit_baseline_does_not_authorize_restart(self):
        def sample(source="import", entity="media_player.synthetic", settings=None):
            return json.dumps({"data": {"entries": [{
                "entry_id": "synthetic", "domain": "homekit", "source": source,
                "options": {"entity_config": {entity: settings or {}}},
            }]}}).encode()

        rel.check_homekit_yaml_boot_baseline(sample(settings={"name": "TV"}))
        for field in sorted(rel.HOMEKIT_RUNTIME_MEDIA_FIELDS):
            enriched = sample(settings={"name": "TV", field: "private-fixture"})
            with self.assertRaisesRegex(ValueError, "^homekit_yaml_runtime_metadata_in_baseline$"):
                rel.check_homekit_yaml_boot_baseline(enriched)
            self.assertFalse(rel.protected_identity_matches(
                enriched, sample(settings={"name": "TV"}), ".storage/core.config_entries"
            ))
        rel.check_homekit_yaml_boot_baseline(sample(source="user", settings={"model": "fixture"}))
        rel.check_homekit_yaml_boot_baseline(sample(entity="sensor.synthetic", settings={"model": "fixture"}))
        with self.assertRaisesRegex(ValueError, "homekit_yaml_boot_baseline_unreadable"):
            rel.check_homekit_yaml_boot_baseline(b'{"data":{"entries":null}}')

    def test_patch_refuses_runtime_fields_at_stage_and_if_they_appear_before_swap(self):
        path = self.root / ".storage/core.config_entries"
        fixture = json.loads(path.read_bytes())
        row = fixture["data"]["entries"][0]
        row["source"] = "import"
        row["options"]["entity_config"] = {"media_player.synthetic": {"name": "TV"}}
        live_unsafe = json.loads(json.dumps(fixture))
        live_unsafe["data"]["entries"][0]["options"]["entity_config"]["media_player.synthetic"]["model"] = "derived"
        with patch.object(rel, "PATCH_TRANSFER_VERSIONS", {rel.NEW}):
            path.write_text(json.dumps(live_unsafe))
            with self.assertRaisesRegex(ValueError, "homekit_yaml_runtime_metadata_in_baseline"):
                self.stage()
            self.assertFalse((self.ledger / rel.NEW).exists())
            path.write_text(json.dumps(fixture))
            self.stage()
            path.write_text(json.dumps(live_unsafe))
            with self.assertRaisesRegex(ValueError, "homekit_yaml_runtime_metadata_in_baseline"):
                self.install()
            row["options"]["entity_config"]["media_player.synthetic"]["name"] = "unexpected change"
            path.write_text(json.dumps(fixture))
            with self.assertRaisesRegex(ValueError, "protected_config_entries_changed_since_stage"):
                self.install()
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"), rel.EXPECTED_OLD)

    def test_patch_rejects_pairing_drift_before_swap_without_restoring_it(self):
        name = f".storage/homekit.{self.BRIDGE}.state"
        path = self.root / name
        with patch.object(rel, "PATCH_TRANSFER_VERSIONS", {rel.NEW}):
            self.stage()
            updated = json.loads(self.files[name])
            updated["private_key"] = "changed_pairing_material"
            path.write_text(json.dumps(updated))
            with self.assertRaisesRegex(
                ValueError, "protected_homekit_pairing_or_settings_changed_since_stage"
            ):
                self.install()
            with patch.object(rel.subprocess, "run") as docker:
                rel.rollback(self.root, self.ledger)
            docker.assert_not_called()
        self.assertEqual(json.loads(path.read_bytes()), updated)
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"),
                         rel.EXPECTED_OLD)

    def test_patch_tolerates_order_only_hash_churn_before_swap(self):
        name = f".storage/homekit.{self.BRIDGE}.state"
        path = self.root / name
        with patch.object(rel, "PATCH_TRANSFER_VERSIONS", {rel.NEW}):
            self.stage()
            updated = json.loads(self.files[name])
            updated["accessories_hash"] = "new_boot_order"
            updated["config_version"] += 1
            path.write_text(json.dumps(updated))
            self.assertEqual(self.install()["stage"], "INSTALLED_NEEDS_RESTART")

    def test_patch_allows_homekit_revision_only_before_swap(self):
        path = self.root / f".storage/homekit.{self.BRIDGE}.state"
        with patch.object(rel, "PATCH_TRANSFER_VERSIONS", {rel.NEW}):
            self.stage()
            updated = json.loads(path.read_bytes())
            updated["config_version"] += 1
            path.write_text(json.dumps(updated))
            self.install()
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"), rel.NEW)

    def test_postboot_metadata_changes_do_not_trigger_rollback(self):
        entry_file = self.root / ".storage/core.config_entries"
        original = json.loads(entry_file.read_text())
        original["data"]["entries"].append({
            "entry_id": "unrelated_intents_entry", "domain": "yandex_station_intents",
            "data": {"revision": 1}, "modified_at": "before",
        })
        entry_file.write_text(json.dumps(original))
        self.stage()
        self.install()
        current = json.loads(entry_file.read_text())
        current["data"]["entries"][-1]["data"] = {"revision": 2}
        current["data"]["entries"][-1]["modified_at"] = "after"
        entry_file.write_text(json.dumps(current))
        state_file = self.root / f".storage/homekit.{self.BRIDGE}.state"
        state = json.loads(state_file.read_text())
        state["config_version"] += 1
        state_file.write_text(json.dumps(state))
        for _ in range(2):
            self.assertEqual(rel.verify(self.root, self.ledger, check_health=False)["status"],
                             "PRODUCTION_VERIFY_PASS")

    def test_production_verify_rejects_late_homekit_pairing_drift(self):
        self.stage()
        self.install()
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        saved = state.read_bytes()
        now = 0
        def sleep(seconds):
            nonlocal now
            now += seconds
            if now >= 240:
                data = json.loads(saved)
                data["private_key"] = "changed_after_boot"
                data["config_version"] += 1
                state.write_text(json.dumps(data))
        clock = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
        with patch.object(rel, "healthy", return_value=True), patch.object(rel, "time", clock):
            with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
                rel.verify(self.root, self.ledger)
        self.assertEqual(now, 240)
        self.assertEqual(
            rel.receipt(rel.paths(self.root, self.ledger, rel.NEW)["meta"])["status"],
            "INSTALLED_NEEDS_RESTART",
        )

    def test_production_verify_accepts_order_only_hash_churn(self):
        self.stage()
        self.install()
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        saved = json.loads(state.read_text())
        now = 0
        def sleep(seconds):
            nonlocal now
            now += seconds
            if now >= 240:
                # A plain restart of unchanged code reproduces this: HomeKit
                # recomputes its order-sensitive hash, AIDs and IIDs stay.
                state.write_text(json.dumps({
                    **saved,
                    "config_version": saved["config_version"] + 1,
                    "accessories_hash": "different_order_only_hash",
                }))
        clock = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
        with patch.object(rel, "healthy", return_value=True), patch.object(rel, "time", clock):
            result = rel.verify(self.root, self.ledger)
        self.assertEqual(result["status"], "PRODUCTION_VERIFY_PASS")
        meta = rel.receipt(rel.paths(self.root, self.ledger, rel.NEW)["meta"])
        self.assertIs(meta.get("layout_churn_observed"), True)

    def test_production_verify_rejects_hash_churn_when_topology_changes(self):
        self.stage()
        self.install()
        aids = self.root / f".storage/homekit.{self.BRIDGE}.aids"
        aids.write_text(json.dumps({"accessories": {"2": "humidifier.synthetic_venta"}}))
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        saved = json.loads(state.read_text())
        state.write_text(json.dumps({
            **saved,
            "config_version": saved["config_version"] + 1,
            "accessories_hash": "different_topology_hash",
        }))
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT_homekit_aids"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_production_verify_waits_through_entire_stability_window(self):
        self.stage()
        self.install()
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        saved = json.loads(state.read_text())
        now = 0
        def sleep(seconds):
            nonlocal now
            now += seconds
            if now >= 240:
                # Ordinary revision change, with unchanged HAP description.
                state.write_text(json.dumps({
                    **saved, "config_version": saved["config_version"] + 1,
                }))
        clock = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
        with patch.object(rel, "healthy", return_value=True), patch.object(rel, "time", clock):
            result = rel.verify(self.root, self.ledger)
        self.assertEqual(result["status"], "PRODUCTION_VERIFY_PASS")
        self.assertEqual(now, 270)

    def test_guard_tolerates_order_only_hash_and_classifies_pairing_drift(self):
        self.stage()
        self.install()
        relpath = f".storage/homekit.{self.BRIDGE}.state"
        state = self.root / relpath
        before = state.read_bytes()
        data = json.loads(before)
        data["accessories_hash"] = "do_not_print_this_hash_or_identifier"
        data["config_version"] += 1
        after = json.dumps(data).encode()
        state.write_bytes(after)
        # A plain restart of unchanged code reproduces this: order churn with
        # identical AID/IID maps is not a pairing identity change.
        self.assertEqual(
            rel.verify(self.root, self.ledger, check_health=False)["status"],
            "PRODUCTION_VERIFY_PASS",
        )
        evidence = rel.paths(self.root, self.ledger, rel.NEW)["base"] / "first_identity_drift"
        self.assertFalse(evidence.exists())

        data["private_key"] = "do_not_print_this_pairing_material"
        state.write_bytes(json.dumps(data).encode())
        with self.assertRaisesRegex(ValueError,
                                    "^IDENTITY_DRIFT_homekit_pairing_or_settings$"):
            rel.verify(self.root, self.ledger, check_health=False)
        self.assertEqual(evidence.read_bytes(), b"homekit_pairing_or_settings\n")
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        self.assertEqual(rel.protected_identity_problem(before, json.dumps(data).encode(), relpath),
                         "homekit_pairing_or_settings")
        self.assertEqual(rel.protected_identity_problem(before, b"broken", relpath),
                         "homekit_state_invalid")
        self.assertEqual(rel.protected_identity_problem(before, None, relpath),
                         "homekit_state_unreadable")
        self.assertEqual(rel.protected_identity_problem(before, after, relpath),
                         "homekit_accessories_hash")
        self.assertEqual(rel.protected_identity_problem(before, after, ".storage/core.config_entries"),
                         "protected_config_entries")

        # Pairing drift gone again: rollback must keep HomeKit's own order-only
        # rewrite instead of restoring a stale hash that would churn again.
        state.write_bytes(after)
        with patch.object(rel.subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout="false",
        )):
            rel.rollback(self.root, self.ledger)
        meta = rel.receipt(rel.paths(self.root, self.ledger, rel.NEW)["meta"])
        self.assertEqual(meta["rollback_drift_categories"], [])
        self.assertEqual(state.read_bytes(), after)
        self.assertEqual(evidence.read_bytes(), b"homekit_pairing_or_settings\n")
        restored = rel.verify_rollback(self.root, self.ledger, check_health=False)
        self.assertEqual(restored["status"], "ROLLBACK_VERIFIED")
        self.assertEqual(restored["identity_witness"], {
            "first_rejection": "homekit_pairing_or_settings",
            "before_restore": [],
        })
        # A malformed supplemental receipt cannot leak or change guard semantics.
        evidence.write_text("do_not_print_this_pairing_material")
        saved = rel.paths(self.root, self.ledger, rel.NEW)["meta"]
        meta["rollback_drift_categories"] = [
            "homekit_pairing_or_settings", "do_not_print_this_hash_or_identifier",
        ]
        rel.save_receipt(saved, meta)
        restored = rel.verify_rollback(self.root, self.ledger, check_health=False)
        self.assertEqual(restored["status"], "ROLLBACK_VERIFIED")
        self.assertEqual(restored["identity_witness"], {
            "first_rejection": None,
            "before_restore": None,
        })
        self.assertNotIn("do_not_print_this", json.dumps(restored))

    def test_deployment_failure_report_preserves_only_verified_rollback_evidence(self):
        witness = {
            "first_rejection": "homekit_accessories_hash",
            "before_restore": ["homekit_accessories_hash", "homekit_iids"],
        }
        failure = ValueError("IDENTITY_DRIFT_homekit_accessories_hash")
        verified = {"status": "ROLLBACK_VERIFIED", "version": rel.EXPECTED_OLD,
                    "identity_witness": witness}
        result = rel.deployment_failure_report(failure, verified)
        self.assertEqual(result, {
            "status": "ROLLED_BACK", "rollback_verified": True,
            "failed_stage": "IDENTITY_DRIFT_homekit_accessories_hash",
            "identity_witness": witness,
        })
        result = rel.deployment_failure_report(
            RuntimeError("SECRETLIKEIDENTIFIER"),
            {**verified, "version": "other"},
        )
        self.assertEqual(result, {
            "status": "ROLLBACK_FAILED", "rollback_verified": False,
            "failed_stage": "RELEASE_GATE_FAILED",
        })
        tampered = rel.deployment_failure_report(failure, {
            **verified, "identity_witness": {
                "first_rejection": "SECRETLIKEIDENTIFIER",
                "before_restore": ["secret", "homekit_iids"],
            },
        })
        self.assertEqual(tampered["identity_witness"], {
            "first_rejection": None, "before_restore": None,
        })

    def test_first_drift_write_failure_does_not_change_guard_failure(self):
        self.stage()
        self.install()
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        state.write_bytes(b"invalid")
        with patch.object(rel.os, "link", side_effect=PermissionError("synthetic")), \
                self.assertRaisesRegex(ValueError, "^IDENTITY_DRIFT_homekit_state_invalid$"):
            rel.verify(self.root, self.ledger, check_health=False)
        base = rel.paths(self.root, self.ledger, rel.NEW)["base"]
        self.assertFalse((base / "first_identity_drift").exists())
        self.assertEqual(list(base.glob(".identity-drift-*")), [])

    def test_homekit_pairing_change_still_fails_verify(self):
        self.stage()
        self.install()
        state_file = self.root / f".storage/homekit.{self.BRIDGE}.state"
        value = json.loads(state_file.read_text())
        value["paired_clients"]["intruder"] = {}
        state_file.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_decreasing_homekit_config_version_fails_verify(self):
        self.stage()
        self.install()
        state_file = self.root / f".storage/homekit.{self.BRIDGE}.state"
        value = json.loads(state_file.read_text())
        value["config_version"] = 0
        state_file.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_homekit_bridge_config_entry_change_fails_verify(self):
        self.stage()
        self.install()
        path = self.root / ".storage/core.config_entries"
        value = json.loads(path.read_text())
        value["data"]["entries"][0]["options"]["filter"]["include_entities"] = []
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_duplicate_entry_id_fails_verify_even_if_unrelated(self):
        self.stage()
        self.install()
        path = self.root / ".storage/core.config_entries"
        value = json.loads(path.read_text())
        other = dict(value["data"]["entries"][0])
        other["domain"] = "unrelated"
        value["data"]["entries"].append(other)
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "IDENTITY_DRIFT"):
            rel.verify(self.root, self.ledger, check_health=False)

    def test_rollback_after_live_update_stops_ha_then_restores_pairing(self):
        self.stage()
        self.install()
        state = self.root / f".storage/homekit.{self.BRIDGE}.state"
        state.write_bytes(b"changed")
        with patch.object(rel.subprocess, "run", side_effect=[
            SimpleNamespace(returncode=0, stdout="true"),
            SimpleNamespace(returncode=0),
        ]) as docker:
            rel.rollback(self.root, self.ledger)
        self.assertEqual(docker.call_count, 2)
        self.assertEqual(state.read_bytes(), self.files[
            f".storage/homekit.{self.BRIDGE}.state"
        ])
        self.assertEqual(
            rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
            "ROLLBACK_VERIFIED",
        )

    def test_rollback_quarantines_candidate_on_config_mount(self):
        self.stage()
        self.install()
        from errno import EXDEV

        candidate = rel.component_fingerprint(self.component)
        replace = os.replace

        def mounted_replace(src, dest):
            if Path(src).is_relative_to(self.ledger) != Path(dest).is_relative_to(self.ledger):
                raise OSError(EXDEV, "simulated separate release-ledger mount")
            return replace(src, dest)

        with patch.object(rel.os, "replace", side_effect=mounted_replace), patch.object(
            rel.subprocess, "run", side_effect=[
                SimpleNamespace(returncode=0, stdout="true"),
                SimpleNamespace(returncode=0),
            ],
        ):
            rel.rollback(self.root, self.ledger)
        quarantined = self.root / ".venta-release-transfer" / (".venta-failed-" + rel.NEW)
        self.assertEqual(rel.component_fingerprint(quarantined), candidate)
        self.assertEqual(
            rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
            "ROLLBACK_VERIFIED",
        )

    def test_rollback_rejects_existing_quarantine_before_stopping_ha(self):
        self.stage()
        self.install()
        transfer = self.root / ".venta-release-transfer"
        transfer.mkdir(mode=0o700, exist_ok=True)
        quarantine = transfer / (".venta-failed-" + rel.NEW)
        for symlink in (False, True):
            with self.subTest(symlink=symlink):
                if symlink:
                    quarantine.symlink_to(transfer / "missing", target_is_directory=True)
                else:
                    quarantine.mkdir()
                with patch.object(rel.subprocess, "run") as docker:
                    with self.assertRaisesRegex(ValueError, "canary_quarantine_already_exists"):
                        rel.rollback(self.root, self.ledger)
                docker.assert_not_called()
                self.assertEqual(rel.manifest_version(self.component / "manifest.json"), rel.NEW)
                if symlink:
                    quarantine.unlink()
                else:
                    quarantine.rmdir()

    def test_rollback_preserves_unrelated_ha_changes_and_hap_revision(self):
        self.stage()
        self.install()
        entry_file = self.root / ".storage/core.config_entries"
        contents = json.loads(entry_file.read_text())
        contents["data"]["entries"].append({
            "domain": "unrelated", "entry_id": "keep-new-integration",
            "data": {"new_setting": True},
        })
        entry_file.write_text(json.dumps(contents))
        state_file = self.root / f".storage/homekit.{self.BRIDGE}.state"
        state = json.loads(state_file.read_text())
        state["config_version"] += 1
        state_file.write_text(json.dumps(state))
        with patch.object(rel.subprocess, "run", side_effect=[
            SimpleNamespace(returncode=0, stdout="true"),
            SimpleNamespace(returncode=0),
        ]):
            self.assertEqual(
                rel.rollback(self.root, self.ledger)["status"],
                "ROLLBACK_FILES_RESTORED",
            )
        remaining = json.loads(entry_file.read_text())
        self.assertEqual(len(remaining["data"]["entries"]), 2)
        self.assertEqual(json.loads(state_file.read_text())["config_version"], 2)
        self.assertEqual(
            rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
            "ROLLBACK_VERIFIED",
        )

    def test_missing_config_entries_is_restored_during_rollback(self):
        self.stage()
        self.install()
        config = self.root / ".storage/core.config_entries"
        config.unlink()
        with patch.object(rel.subprocess, "run", side_effect=[
            SimpleNamespace(returncode=0, stdout="true"),
            SimpleNamespace(returncode=0),
        ]):
            rel.rollback(self.root, self.ledger)
        self.assertEqual(
            rel.verify_rollback(self.root, self.ledger, check_health=False)["status"],
            "ROLLBACK_VERIFIED",
        )

    def test_pre_install_failure_does_not_stop_homeassistant(self):
        self.stage()
        original = (self.root / "configuration.yaml").read_bytes()
        with patch.object(rel.subprocess, "run") as docker:
            rel.rollback(self.root, self.ledger)
        docker.assert_not_called()
        self.assertEqual(
            (self.root / "configuration.yaml").read_bytes(), original
        )

    def test_crash_between_atomic_directory_moves_restores_previous(self):
        self.stage()
        real_replace = os.replace
        count = [0]

        def fail_second(src, dest):
            count[0] += 1
            if count[0] == 2:
                raise OSError("simulated power cut")
            return real_replace(src, dest)

        with patch.object(rel.os, "replace", side_effect=fail_second):
            with self.assertRaises(OSError):
                self.install()
        with patch.object(rel.subprocess, "run", side_effect=[
            SimpleNamespace(returncode=0, stdout="true"),
            SimpleNamespace(returncode=0),
        ]):
            rel.rollback(self.root, self.ledger)
        self.assertEqual(rel.manifest_version(self.component / "manifest.json"),
                         rel.EXPECTED_OLD)

    def test_restored_homekit_material_is_checksum_checked(self):
        self.stage()
        self.install()
        path = rel.paths(self.root, self.ledger, rel.NEW)["guard"]
        (path / "configuration.yaml").write_text("tampered")
        with patch.object(rel.subprocess, "run") as docker:
            with self.assertRaises(ValueError):
                rel.rollback(self.root, self.ledger)
        docker.assert_not_called()

    def test_homekit_bridge_ambiguity_refused(self):
        p = self.root / ".storage/core.config_entries"
        data = json.loads(p.read_text())
        extra = dict(data["data"]["entries"][0])
        extra["entry_id"] = "another-homekit-bridge"
        data["data"]["entries"].append(extra)
        p.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            rel.select_bridge(self.root)

    def test_no_humidifier_in_legacy_yaml_refused(self):
        (self.root / "configuration.yaml").write_text(
            "venta_homekit_native:\n  humidifier_entity: humidifier.other\n"
        )
        with self.assertRaises(ValueError):
            rel.select_bridge(self.root)

    def test_symlinked_component_input_refused(self):
        p = self.source / "custom_components/venta_homekit_native/secret.py"
        target = self.root / "configuration.yaml"
        p.symlink_to(target)
        with self.assertRaises(ValueError):
            rel.source_version(self.source)

    def test_recipe_includes_rollback_and_bounded_verify(self):
        recipe = json.loads((Path(__file__).resolve().parents[1] /
                             ".mcpshka/release.json").read_text())
        self.assertEqual(recipe["schema"], "mcpshka.release/v1")
        self.assertEqual(recipe["version_file"], "VERSION")
        self.assertEqual(recipe["rollback_from"], "install")
        self.assertEqual(recipe["rollback"]["name"], "restore")
        names = [item["name"] for item in recipe["steps"]]
        self.assertEqual(names, ["backup", "preflight", "stage", "install",
                                 "restart", "verify"])
        version = (Path(__file__).resolve().parents[1] / "VERSION").read_text().strip()
        profile = "patch-" + version
        self.assertEqual(recipe["steps"][0]["capture"],
                         {"backup_id": '"backup_id": "([a-f0-9]{8})"'})
        for step in recipe["steps"][1:]:
            if step["name"] == "restart":
                continue
            self.assertIn("--profile", step["argv"])
            self.assertEqual(step["argv"][step["argv"].index("--profile") + 1], profile)
        self.assertEqual(recipe["steps"][1]["argv"][-2:],
                         ["--backup-id", "{backup_id}"])
        self.assertEqual(recipe["steps"][2]["argv"][-2:],
                         ["--backup-id", "{backup_id}"])
        self.assertEqual(recipe["rollback"]["argv"][-2:], ["--profile", profile])
        self.assertIn("IDENTITY_DRIFT", recipe["steps"][-1]["fail"])


    def test_rollback_after_container_already_stopped_does_not_stop_again(self):
        self.stage()
        self.install()
        with patch.object(rel.subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout="false"
        )) as docker:
            result = rel.rollback(self.root, self.ledger)
        self.assertEqual(result["status"], "ROLLBACK_FILES_RESTORED")
        docker.assert_called_once()
        self.assertEqual(docker.call_args.args[0][1], "inspect")


if __name__ == "__main__":
    unittest.main()
