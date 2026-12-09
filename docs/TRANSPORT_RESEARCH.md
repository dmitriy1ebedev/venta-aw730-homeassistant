# Venta AW730: transport research and economic decision (V200-01)

Reviewed 2026-11-26 against the pinned public sources below and the project's
existing compatibility evidence. This is a transport study, not approval to
connect to hardware, retrieve keys, change a broker, or migrate HA.

## Evidence and comparison

The existing AW730 Smart Life variant has operated with LocalTuya 2026.10.0,
Tuya LAN 3.4. Exact physical firmware, parallel connection limit, real command
latency, reconnect failure rate, CPU/RAM and key-rotation behavior are not
measured. The earlier project observations of healthy HA/Mosquitto/Zigbee2MQTT
are operational observations, not transport benchmarks.

| Alternative | Protocol and license evidence | Integration / maintenance cost | Decision |
|---|---|---|---|
| Existing xZetsubou LocalTuya | pinned 2026.10.0 const.py lists 3.1–3.5; GPL-3.0 repository | Already retains HA entity IDs, template, HomeKit bridge and Alice path; ongoing HA compatibility testing | Retain |
| make-all/tuya-local | MIT repository, README lists 3.1–3.5 and device variants | Different profile/config integration; no verified drop-in AW730 identity migration | Do not replace solely for a different implementation |
| Own Go client using cB-Sigma/tuyalan v0.3.0 | Apache-2.0; Go 1.22, upstream claims 3.4/3.5 authenticated sessions and independent frame tests | New protocol/session/reconnect maintenance, key custody, HA adapter and release/rollback work | Simulation only; no dependency adopted |
| Own Go client with tiny-go | Cached pkg.go.dev listing exists; upstream repository returned 404 on review | Source/license maintenance cannot be independently confirmed now | Exclude from candidate dependency selection |
| Optional MQTT fanout | HA MQTT documentation supports state, availability and discovery | Extra ACLs, broker and stale/retained message risks; no second writer | Only if an actual additional subscriber needs it |

TinyTuya (MIT) documents LAN 3.1–3.5; 3.4 and 3.5 use different authenticated
framing and per-session key negotiation. This is a community protocol
reference, not manufacturer certification for Venta. The TuyaOS vendor
documentation describes LAN binding/control as separate from cloud
activation. The LocalTuya guide advises closing Smart Life/Tuya Smart and
avoiding multiple local integrations because some devices permit one local
connection. tuya-local documents the same practical limitation and warns
that re-pairing changes the local key. The actual AW730 session limit and
rotation behavior remain unverified; do not deliberately re-pair to test it.

License assessment: GPL-3.0 obligations must be evaluated before distributing
a derivative of LocalTuya; do not copy its code into the MIT project.
MIT/Apache-2.0 dependencies require attribution/license preservation and
applicable notices. No upstream implementation is bundled or copied in this
prototype; the Go module uses only the standard library. Verify exact
license text, attribution, transitive dependencies and security review
before selecting any real client library. Existing template attribution
remains unchanged.

## Threats and operating constraints

- Device credentials remain in authorized private configuration. Key rotation
  is an authentication/reconciliation event: stop writes, obtain the updated
  key through the supported owner-authorized process, reconnect and read state.
  Never log keys, brute-force, or automatically re-pair.
- One active controller of a physical AW730; never test a second LAN client
  in parallel. Session generation, bounded retry, full-state reconciliation
  and no replay of unknown writes are required. A successful write dispatch
  is not evidence of state change.
- Strict known DP types/values, safe invalid/missing status handling and no
  unverified reset writes. Reject obsolete session responses and malformed
  data. Avoid new remote services or unnecessary cloud credentials.
- MQTT, if justified later, needs scoped credentials, authenticated access,
  availability and stale-state handling; never retain command messages,
  duplicate the HA device or feed a command loop.
- Preserve current config entries, entity IDs, HomeKit bridge/AID/IID, pairing
  and Alice exports; test reversible migration on synthetic fixtures first.
  No live action without separate explicit permission.

## Economic evaluation

Keeping LocalTuya adds zero new processes or credential stores. A replacement
adds a session client, HA integration boundary and independent maintenance
and migration burden; an MQTT path adds another delivery/security boundary.
Existing functioning controls provide a concrete baseline; no demonstrated
reduction in hardware errors, latency, maintenance or resource cost offsets
the added engineering and pairing risks. No monetary savings estimate is
claimed. Decision: **NO-GO for production replacement**; retain LocalTuya.
A simulated contract is worthwhile solely to validate safe state transitions
and rollback. Revisit only after a reproducible, separately approved,
single-writer device comparison with measured p50/p95 confirmation/reconnect
latency, error rate, CPU/RAM and preserved identities. No release 2.0 merely
to satisfy a version number.

## Measured evidence and decision boundary (V200-04)

GitHub Actions run 45767945176, job 139733316459, Go 1.26.11 linux/amd64:
253 Python tests, eight Go tests and five injected-fault subtests passed;
Go vet and race checks passed. The original in-memory readback benchmark
measured 69,072 operations at 1,657 ns/op (1,614 B/op, 15 allocations/op),
and reconnect 190,044 operations at 581.2 ns/op (672 B/op, 4 allocations/op).
This measures the initial simulation before the additional state-projection
check, not real LAN transport. Reproduction commands are in the prototype README.

| Comparison dimension | Existing LocalTuya | Go simulation | Evidence-based conclusion |
|---|---|---|---|
| Stability | Previously observed working AW730; current physical error rate unknown | Five injected write faults, reconnect and stale-writer tests | No comparative hardware reliability benefit established |
| Command latency | Real confirmation p50/p95 not measured | In-memory ns/op only | Not comparable to LAN latency; no speedup claim |
| Maintenance | Existing tested HA integrations and release checks | Adds a real client, authentication, migration and HA adapter if deployed | Additional maintenance burden, no proven savings |
| Locality | Existing local Tuya LAN path | No network at all; not a functional LAN client | No demonstrated locality gain |
| Update and identity risk | Existing compatibility history, entity IDs and pairing | Synthetic migration projection and rollback preserve fixture identities only | No proven production migration or pairing equivalence |

**Final decision: NO-GO for 2.0 production transport.** Keep LocalTuya; no
new network connection, credential store, MQTT route or 2.0 release. The
simulator and synthetic migration contract are research deliverables, not
an installable alternative. Any future reconsideration needs comparable
measurements on an approved single-writer real device and a separately
approved migration rehearsal. No missing measurement is substituted by a
simulation result.

## Reproducible research sources

- LocalTuya 2026.10.0, protocol list:
  https://github.com/xZetsubou/hass-localtuya/blob/7f3be1999f581863ffa984e86ed359857f8bcab1/custom_components/localtuya/const.py
- LocalTuya connection guidance:
  https://github.com/xZetsubou/hass-localtuya/blob/7f3be1999f581863ffa984e86ed359857f8bcab1/documentation/docs/usage/configure_add_device.md
- tuya-local pinned README and license:
  https://github.com/make-all/tuya-local/blob/e9064cf33d6c1138718b159770b386409a46dc8f/README.md
- TinyTuya pinned protocol reference:
  https://github.com/jasonacox/tinytuya/blob/b0482da13af473677a78ea76a94bd8ed2c37a3e7/PROTOCOL.md
- tuyalan v0.3.0 README, Go module and license metadata:
  https://github.com/cB-Sigma/tuyalan/tree/98aa6ce4eba103f55175a6d2b4ebfb20fa46798d
- https://pkg.go.dev/github.com/cB-Sigma/tuyalan
- https://pkg.go.dev/github.com/MXVXID/tiny-go/tuya
- https://developer.tuya.com/en/docs/iot-device-dev/TuyaOS-iot_abi_device_active_lan?id=Kcogfpv7g7eb9
- https://www.home-assistant.io/integrations/mqtt/
- [Existing project compatibility](compatibility.md)
- [Offline Go simulation](../extras/transport-poc/README.md)


## Smart Life QR: proof limits for AW730 (V140-07/09)

- The [Tuya Sharing SDK device model](https://github.com/tuya/tuya-device-sharing-sdk/blob/dev/tuya_sharing/device.py#L792-L807) exposes a local key field. [Tuya Local 2026.11.2](https://github.com/make-all/tuya-local/blob/2026.11.2/custom_components/tuya_local/cloud.py#L988-L1040) actually takes that field from authorized Smart Life devices. This is separate from the [LocalTuya setup](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/documentation/docs/usage/configure_add_device.md) used by Venta. No supported no-input credential handoff to LocalTuya has been verified.
- The [Tuya Local device list](https://github.com/make-all/tuya-local/blob/2026.11.2/DEVICES.md) identifies AH510 but does not confirm AW730. A successful QR scan, a device listing and a usable local key are distinct checks; matching a product code does not test the transport.
- For a live spike use an authorized integration/client and explicit account-holder participation. Record only whether the selected AW730 was listed, a key was present, and its profile was identified. Do not copy integration identities, read stored credentials or change the current device/account binding. If a separate authorized client or a supported LocalTuya handoff is unavailable, the no-manual-key workflow stays unverified.

### Reproduce the decision: reuse yes, new QR transport blocked

| Route | Evidence and scope |
|---|---|
| Reuse configured AW730 LocalTuya | On the primary HA, the [observed native and LocalTuya readbacks](FUNCTIONAL_PARITY.md) demonstrate use of the existing local link (Tuya LAN 3.4). The Venta [wizard](../custom_components/venta_homekit_native/config_flow.py) stores the selected humidifier entity, not device credentials. Inspect the creation path and the existing-source tests; no cloud region or Tuya account is needed after that link is configured. |
| LocalTuya 2026.10.0 cloud setup | Its [official project setup instructions](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/documentation/docs/cloud_api.md) require a cloud project, an account linked in the correct data center and project API permissions. Its [local setup instructions](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/documentation/docs/usage/configure_add_device.md) still require the device ID and local key if not supplied via that integration's cloud setup. Neither supplies the no-project, no-manual-ID import required here. |
| Smart Life Device Sharing | The [SDK QR methods](https://github.com/tuya/tuya-device-sharing-sdk/blob/dev/tuya_sharing/user.py#L15-L33) require an application client identity and schema for issuance, and again the client identity for redemption. [Tuya Local 2026.11.2](https://github.com/make-all/tuya-local/blob/2026.11.2/custom_components/tuya_local/cloud.py#L57-L130) uses its configured integration identity, then the endpoint returned by login; it is not a general invitation to reuse that identity. The authorized account and its region determine visibility; availability for this AW730 account, regional variant and product identifier is not yet verified. Neither an endpoint nor a returned key proves LAN protocol compatibility. |
| SDK and comparison licenses | [Tuya SDK: MIT](https://github.com/tuya/tuya-device-sharing-sdk/blob/dev/LICENSE), [Tuya Local: MIT](https://github.com/make-all/tuya-local/blob/2026.11.2/LICENSE.md), [tuya-local-key: Apache-2.0](https://github.com/vineetchoudhary/tuya-local-key/blob/main/LICENSE). These source licenses are not authorization to use an application's cloud credentials or access a Smart Life account. |

**Concrete blocker for an independent Venta QR workflow:** no authorized client
identity for this integration is in place, and no supported handoff into the
installed xZetsubou LocalTuya transport has been demonstrated. Trying another
integration's identity or opening a second LAN client is not an acceptable
test. To revisit: obtain authorization for the chosen client and an approved
account scan; record only login success, AW730 visibility, presence of the three
required fields (device ID, local key, product ID), and region/profile support.
Then verify a supported transport handoff or keep the existing LocalTuya setup.
This is a research disposition, not a positive live QR or migration result.

## AW730 factory-new local pairing (V142-02)

**Decision: NO-GO for a supported, entirely offline first pairing on stock
AW730 as of 2026-12-10.** This is a research decision, not a hardware test
or a claim that all custom firmware is impossible. Reproduce it as follows:

1. Open the [AW730/AW735 manufacturer manual, pp. 39–40](https://www.venta-air.com/media/bb/1e/2c/1785255024/Venta-Manual_Aerostyle-Compact-AW7xx-int-2026-07.pdf?ts=1785255024#page=39).
   It confirms a factory-start hotspot and a Bluetooth-assisted Smart Life
   setup on 2.4 GHz, requiring an account sign-in. It does not document a
   standalone AW730 browser setup, offline activation, or key export.
2. Compare [Tuya Smart App SDK AP mode, Get a token](https://developer.tuya.com/en/docs/app-development/hotspot-mode?id=Kaixk6wxla1oy)
   and [TuyaOS Device Binding over LAN](https://developer.tuya.com/en/docs/iot-device-dev/TuyaOS-iot_abi_device_active_lan?id=Kcogfpv7g7eb9).
   Standard AP pairing needs a token from the cloud. The TuyaOS LAN
   binding reference still sends an activation token; support for the
   Tuya LAN 3.4 runtime does not establish the required factory feature.
3. Check the strongest apparent exception, [TuyaOS Activate Devices in AP
   Without Internet](https://developer.tuya.com/en/docs/iot-device-dev/TuyaOS-iot_abi_device_active_AP?id=Kc67tav8dr57j).
   The device itself can lack internet, but the phone still proxies
   activation to the cloud. That does not satisfy no internet at either end.
4. The [Venta firmware updater](https://www.venta-air.com/en_ch/Service/App-Update-Original-Connect/)
   names Original Connect, not AW730/AW735. Do not use its image or setup
   procedure as AW730 evidence. The checked AW730 vendor materials establish
   supported pairing and radio capabilities, not module silicon, firmware
   payload, or an official standalone AW730 updater. No verified public
   AW730 image was identified; nothing was downloaded or flashed.

Reopen only for an AW730-specific supported offline provisioning contract
or an approved stock AW730 sample demonstrating initial activation and
local set/readback while both the device and commissioning client lack
internet. Neither a hotspot alone nor LAN control after prior cloud
pairing would qualify. Preserve existing LocalTuya and Smart Life setup;
V140-10 QR onboarding and V140-11 offline runtime remain distinct open
items.

## По-русски

Первичная настройка AW730 по подтверждённому штатному пути требует
входа в Smart Life. Локальная точка доступа служит для связи с мойкой,
а не заменяет облачную активацию. Даже сценарий Tuya с устройством без
интернета выполняет активацию через телефон. Поэтому полностью офлайн
настройку не обещаем; это не ограничение уже настроенного локального
управления. Рабочую мойку и её привязку не меняли.

Штатный LocalTuya остаётся рабочим транспортом. Публичные исходники
подтверждают различия протоколов, возможность смены ключа при повторном
сопряжении и ограничение числа локальных подключений у части устройств.
Это не измерения AW730. Исследовательский Go-адаптер не открывает сокеты и не
хранит ключи. Переход на него экономически не обоснован: выгода не доказана,
а дополнительные расходы на сопровождение и риски миграции известны.
