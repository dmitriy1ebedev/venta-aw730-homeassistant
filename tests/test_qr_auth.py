"""V140-10 offline QR core: expiry, cancel, errors and secret hygiene, no network."""
import json
import pickle
import re
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "custom_components/venta_homekit_native/qr_auth.py"
M = runpy.run_path(str(SOURCE))
Secret, QrError, QrState, QrSession = M["Secret"], M["QrError"], M["QrState"], M["QrSession"]
QrChallenge, DiscoveredDevice, PollResult = M["QrChallenge"], M["DiscoveredDevice"], M["PollResult"]
redact, REDACTED, MAX_LIFETIME = M["redact"], M["REDACTED"], M["MAX_QR_LIFETIME"]

PAYLOAD = "tuyaSmart--qrLogin?token=QR-PAYLOAD-SECRET-1"
FAKE_DEVICE_KEY = "LOCAL-KEY-SECRET-2"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeClient:
    def __init__(self, polls=(), lifetime=120.0, start_error=None, cancel_error=None):
        self.polls = list(polls)
        self.lifetime = lifetime
        self.start_error = start_error
        self.cancel_error = cancel_error
        self.calls = []

    def start(self):
        self.calls.append("start")
        if self.start_error:
            raise self.start_error
        return QrChallenge("c-1", Secret(PAYLOAD), self.lifetime)

    def poll(self, challenge_id):
        self.calls.append(("poll", challenge_id))
        item = self.polls.pop(0) if self.polls else PollResult("pending")
        if isinstance(item, Exception):
            raise item
        return item

    def cancel(self, challenge_id):
        self.calls.append(("cancel", challenge_id))
        if self.cancel_error:
            raise self.cancel_error


def device():
    return DiscoveredDevice("bf0123456789", "Venta AW730", "pid-1", "AW730", Secret(FAKE_DEVICE_KEY))


def confirmed():
    return PollResult("confirmed", (device(),))


def session(client, clock=None):
    clock = clock or Clock()
    return QrSession(client, clock=clock), clock


class SecretTests(unittest.TestCase):
    def test_secret_is_never_printed_serialized_or_changed(self):
        secret = Secret(FAKE_DEVICE_KEY)
        for text in (repr(secret), str(secret), f"{secret}", "%s" % secret):
            self.assertNotIn(FAKE_DEVICE_KEY, text)
        self.assertEqual(secret.reveal(), FAKE_DEVICE_KEY)
        with self.assertRaises(TypeError):
            pickle.dumps(secret)
        with self.assertRaises(AttributeError):
            secret._value = "x"
        with self.assertRaises(TypeError):
            Secret(123)

    def test_dataclass_reprs_hide_payload_and_key(self):
        client = FakeClient()
        challenge = client.start()
        self.assertNotIn("QR-PAYLOAD-SECRET", repr(challenge))
        self.assertNotIn(FAKE_DEVICE_KEY, repr(device()))

    def test_redact_hides_secrets_by_key_and_by_type(self):
        data = {
            "local_key": FAKE_DEVICE_KEY,
            "nested": {"access_token": "t", "name": "Venta AW730"},
            "items": [{"qr_payload": PAYLOAD, "model": "AW730"}],
            "value": Secret("s"),
            "Session-ID": "abc",
        }
        out = redact(data)
        text = json.dumps(out)
        for leaked in (FAKE_DEVICE_KEY, PAYLOAD, '"t"', '"s"', "abc"):
            self.assertNotIn(leaked, text)
        self.assertEqual(out["nested"]["name"], "Venta AW730")
        self.assertEqual(out["items"][0]["model"], "AW730")
        self.assertEqual(out["local_key"], REDACTED)

    def test_module_has_no_network_or_ha_imports(self):
        source = SOURCE.read_text(encoding="utf-8")
        imports = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", source, re.M)
        forbidden = {"socket", "ssl", "asyncio", "aiohttp", "requests", "urllib",
                     "http", "tinytuya", "homeassistant", "tuya_sharing"}
        self.assertFalse(forbidden & {name.split(".")[0] for name in imports}, imports)


class SessionFlowTests(unittest.TestCase):
    def test_happy_path_returns_devices_and_keeps_no_payload(self):
        client = FakeClient([PollResult("pending"), confirmed()])
        qr, _ = session(client)
        challenge = qr.begin()
        self.assertEqual(challenge.payload.reveal(), PAYLOAD)
        self.assertIs(qr.state, QrState.PENDING)
        self.assertIs(qr.poll(), QrState.PENDING)
        self.assertIs(qr.poll(), QrState.CONFIRMED)
        self.assertEqual([d.device_id for d in qr.devices], ["bf0123456789"])
        self.assertNotIn(PAYLOAD, repr(qr.__dict__))
        calls = len(client.calls)
        self.assertIs(qr.poll(), QrState.CONFIRMED)  # sticky: no extra request
        self.assertEqual(len(client.calls), calls)

    def test_begin_only_once(self):
        qr, _ = session(FakeClient())
        qr.begin()
        with self.assertRaises(QrError) as ctx:
            qr.begin()
        self.assertEqual(ctx.exception.code, "invalid_state")
        self.assertIs(qr.state, QrState.PENDING)

    def test_lifetime_is_capped(self):
        qr, _ = session(FakeClient(lifetime=99999))
        qr.begin()
        self.assertLessEqual(qr.remaining(), MAX_LIFETIME)

    def test_local_expiry_cancels_remote_and_stops_polling(self):
        client = FakeClient(lifetime=60)
        qr, clock = session(client)
        qr.begin()
        clock.now += 61
        self.assertIs(qr.poll(), QrState.EXPIRED)
        self.assertEqual(qr.error_code, "qr_expired")
        self.assertIn(("cancel", "c-1"), client.calls)
        self.assertNotIn(("poll", "c-1"), client.calls)
        self.assertEqual(qr.remaining(), 0.0)
        self.assertIs(qr.poll(), QrState.EXPIRED)

    def test_provider_reported_expiry(self):
        qr, _ = session(FakeClient([PollResult("expired")]))
        qr.begin()
        self.assertIs(qr.poll(), QrState.EXPIRED)
        self.assertEqual(qr.error_code, "qr_expired")

    def test_cancel_while_pending(self):
        client = FakeClient()
        qr, _ = session(client)
        qr.begin()
        self.assertIs(qr.cancel(), QrState.CANCELLED)
        self.assertEqual(qr.error_code, "qr_cancelled")
        self.assertIn(("cancel", "c-1"), client.calls)
        self.assertIs(qr.poll(), QrState.CANCELLED)

    def test_cancel_survives_remote_failure_without_leaking(self):
        qr, _ = session(FakeClient(cancel_error=RuntimeError(FAKE_DEVICE_KEY)))
        qr.begin()
        self.assertIs(qr.cancel(), QrState.CANCELLED)
        self.assertNotIn(FAKE_DEVICE_KEY, repr(qr) + json.dumps(qr.diagnostics()))

    def test_cancel_before_start_and_after_terminal(self):
        qr, _ = session(FakeClient())
        self.assertIs(qr.cancel(), QrState.CANCELLED)
        done, _ = session(FakeClient([confirmed()]))
        done.begin()
        done.poll()
        self.assertIs(done.cancel(), QrState.CONFIRMED)

    def test_denied_and_empty_confirmation_fail_closed(self):
        qr, _ = session(FakeClient([PollResult("denied")]))
        qr.begin()
        self.assertIs(qr.poll(), QrState.FAILED)
        self.assertEqual(qr.error_code, "auth_denied")
        empty, _ = session(FakeClient([PollResult("confirmed", ())]))
        empty.begin()
        self.assertIs(empty.poll(), QrState.FAILED)
        self.assertEqual(empty.error_code, "device_not_found")
        self.assertEqual(empty.devices, ())
        unknown, _ = session(FakeClient([PollResult("weird")]))
        unknown.begin()
        self.assertIs(unknown.poll(), QrState.FAILED)
        self.assertEqual(unknown.error_code, "client_error")

    def test_invalid_challenge_fails_closed(self):
        qr, _ = session(FakeClient(lifetime=0))
        with self.assertRaises(QrError):
            qr.begin()
        self.assertIs(qr.state, QrState.FAILED)
        self.assertEqual(qr.error_code, "client_error")

    def test_start_error_hides_provider_text(self):
        qr, _ = session(FakeClient(start_error=RuntimeError(f"boom {FAKE_DEVICE_KEY} {PAYLOAD}")))
        with self.assertRaises(QrError) as ctx:
            qr.begin()
        err = ctx.exception
        self.assertEqual(err.code, "client_error")
        self.assertEqual(str(err), "client_error")
        self.assertIsNone(err.__cause__)
        self.assertTrue(err.__suppress_context__)
        self.assertIs(qr.state, QrState.FAILED)

    def test_known_client_error_code_is_kept(self):
        qr, _ = session(FakeClient([QrError("region_unsupported")]))
        qr.begin()
        self.assertIs(qr.poll(), QrState.FAILED)
        self.assertEqual(qr.error_code, "region_unsupported")
        other, _ = session(FakeClient([ConnectionError(FAKE_DEVICE_KEY)]))
        other.begin()
        self.assertIs(other.poll(), QrState.FAILED)
        self.assertEqual(other.error_code, "client_error")

    def test_diagnostics_are_counts_and_codes_only(self):
        qr, _ = session(FakeClient([confirmed()]))
        qr.begin()
        qr.poll()
        info = qr.diagnostics()
        self.assertEqual(info["state"], "confirmed")
        self.assertEqual(info["devices"], 1)
        text = json.dumps(info) + repr(qr)
        for leaked in (PAYLOAD, FAKE_DEVICE_KEY, "bf0123456789", "Venta AW730", "pid-1"):
            self.assertNotIn(leaked, text)


if __name__ == "__main__":
    unittest.main()
