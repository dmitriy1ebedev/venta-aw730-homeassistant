"""Offline core of the V140-10 QR onboarding: session state machine and secret hygiene.

Pure Python: no Home Assistant, no network, no third-party SDK. The real Tuya
Device Sharing client is *not* part of this module; it plugs in through
``QrAuthClient`` once the dependency and a live test are approved. The client
methods are synchronous; Home Assistant callers run them in an executor.

Rules enforced here:
* the QR payload and any local key are ``Secret`` values: never shown by
  ``repr``/``str``, never pickled, and replaced by ``redact`` for logs and
  diagnostics;
* the session does not retain the QR payload, only the challenge id;
* a QR is valid for at most ``MAX_QR_LIFETIME`` seconds, whatever the provider says;
* provider exceptions never leak their message: callers see a short error code.

This module only models authorization. It never creates a LAN connection, so it
cannot become a second client for the AW730.
"""
import enum
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol

MAX_QR_LIFETIME = 600.0
REDACTED = "**REDACTED**"

# Substrings of mapping keys whose values must never reach logs or diagnostics.
SENSITIVE_PARTS = (
    "key", "token", "secret", "password", "passwd", "qr", "user_code",
    "authorization", "cookie", "session", "uid",
)

ERR_EXPIRED = "qr_expired"
ERR_CANCELLED = "qr_cancelled"
ERR_DENIED = "auth_denied"
ERR_NO_DEVICES = "device_not_found"
ERR_CLIENT = "client_error"
ERR_STATE = "invalid_state"


class Secret:
    """Holds a sensitive string; the value is only available through ``reveal``."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("Secret holds a string")
        object.__setattr__(self, "_value", value)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("Secret is immutable")

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return f"Secret({REDACTED})"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("Secret cannot be serialized")


class QrError(Exception):
    """Carries only a short machine-readable code, never provider text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class QrState(str, enum.Enum):
    IDLE = "idle"
    PENDING = "pending"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    FAILED = "failed"


TERMINAL = frozenset({QrState.CONFIRMED, QrState.EXPIRED, QrState.CANCELLED, QrState.FAILED})


@dataclass(frozen=True)
class QrChallenge:
    challenge_id: str
    payload: Secret
    lifetime: float


@dataclass(frozen=True)
class DiscoveredDevice:
    device_id: str
    name: str
    product_id: str | None = None
    model: str | None = None
    local_key: Secret | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PollResult:
    status: str  # "pending", "confirmed", "expired" or "denied"
    devices: tuple[DiscoveredDevice, ...] = ()


class QrAuthClient(Protocol):
    def start(self) -> QrChallenge: ...

    def poll(self, challenge_id: str) -> PollResult: ...

    def cancel(self, challenge_id: str) -> None: ...


def _sensitive(key: Any) -> bool:
    text = str(key).lower().replace("-", "_")
    return any(part in text for part in SENSITIVE_PARTS)


def redact(value: Any) -> Any:
    """Return a copy of ``value`` that is safe for logs and diagnostics."""
    if isinstance(value, Secret):
        return REDACTED
    if isinstance(value, Mapping):
        return {key: REDACTED if _sensitive(key) else redact(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(item) for item in value]
    return value


class QrSession:
    """One QR authorization attempt. Terminal states are sticky."""

    def __init__(self, client: QrAuthClient, *,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._client = client
        self._clock = clock
        self._state = QrState.IDLE
        self._error: str | None = None
        self._challenge_id: str | None = None
        self._deadline = 0.0
        self._devices: tuple[DiscoveredDevice, ...] = ()

    @property
    def state(self) -> QrState:
        return self._state

    @property
    def error_code(self) -> str | None:
        return self._error

    @property
    def devices(self) -> tuple[DiscoveredDevice, ...]:
        return self._devices

    def remaining(self) -> float:
        if self._state is not QrState.PENDING:
            return 0.0
        return max(0.0, self._deadline - self._clock())

    def _fail(self, code: str) -> QrState:
        self._state, self._error = QrState.FAILED, code
        return self._state

    def _cancel_remote(self) -> None:
        if self._challenge_id is None:
            return
        try:
            self._client.cancel(self._challenge_id)
        except Exception:  # best effort; the provider message is never kept
            pass

    def begin(self) -> QrChallenge:
        """Start once. The returned challenge is the only holder of the payload."""
        if self._state is not QrState.IDLE:
            raise QrError(ERR_STATE)
        try:
            challenge = self._client.start()
        except QrError as err:
            self._fail(err.code)
            raise QrError(err.code) from None
        except Exception:
            self._fail(ERR_CLIENT)
            raise QrError(ERR_CLIENT) from None
        lifetime = min(float(challenge.lifetime), MAX_QR_LIFETIME)
        if not challenge.challenge_id or lifetime <= 0:
            self._fail(ERR_CLIENT)
            raise QrError(ERR_CLIENT)
        self._challenge_id = challenge.challenge_id
        self._deadline = self._clock() + lifetime
        self._state = QrState.PENDING
        return challenge

    def poll(self) -> QrState:
        if self._state is not QrState.PENDING:
            return self._state
        if self._clock() >= self._deadline:
            self._cancel_remote()
            self._state, self._error = QrState.EXPIRED, ERR_EXPIRED
            return self._state
        try:
            result = self._client.poll(self._challenge_id)
        except QrError as err:
            return self._fail(err.code)
        except Exception:
            return self._fail(ERR_CLIENT)
        if result.status == "pending":
            return self._state
        if result.status == "confirmed":
            if not result.devices:
                return self._fail(ERR_NO_DEVICES)
            self._devices, self._state = tuple(result.devices), QrState.CONFIRMED
            return self._state
        if result.status == "expired":
            self._state, self._error = QrState.EXPIRED, ERR_EXPIRED
            return self._state
        if result.status == "denied":
            return self._fail(ERR_DENIED)
        return self._fail(ERR_CLIENT)

    def cancel(self) -> QrState:
        """User cancelled. Safe to call at any time; terminal states are kept."""
        if self._state in TERMINAL:
            return self._state
        if self._state is QrState.PENDING:
            self._cancel_remote()
        self._state, self._error = QrState.CANCELLED, ERR_CANCELLED
        return self._state

    def diagnostics(self) -> dict[str, Any]:
        """Counts and codes only: no ids, names, payload or keys."""
        return {"state": self._state.value, "error": self._error,
                "remaining_seconds": int(self.remaining()),
                "devices": len(self._devices)}

    def __repr__(self) -> str:
        return f"QrSession(state={self._state.value}, error={self._error})"
