# Venta AW730 — privacy-safe diagnostics

In 1.3.12, the Venta config entry's **Download diagnostics** action includes
`homekit_layout_change`: `unchanged`, `aid_order_only`, `layout_changed`, or
`unverified`. This compares in-memory snapshots from the same Home Assistant
process; it is not a comparison across restarts. The integration payload does
not include HomeKit identifiers, raw descriptors, fingerprints, or pairing data.

The diagnostic service is included in published Venta 1.2.0. The older 1.0.4 rollback baseline does not provide it. See [release evidence](RELEASE_1_2_0.md). If the service is absent, verify the installed version rather than restarting, upgrading or resetting devices solely for diagnosis.

## How to collect a diagnostic report after an approved release

In Home Assistant, open **Developer Tools → Actions** and select
`venta_homekit_native.log_diagnostics`. Run it once to see the JSON response
in Developer Tools. If integration INFO logging is enabled, the same report is
also written to the Home Assistant log as `Venta diagnostic status:`; the
response does not depend on logger verbosity. The service is read-only:
it does **not** issue Tuya commands, reconnect devices, start a new HomeKit
server, reset service counters or modify pairings.

The output is a single JSON object with these core fields:

- `schema`: diagnostic schema version, currently `1`
- `integration_version`, `home_assistant_version`, `localtuya_version`: sanitized version strings or `unknown`
- `configuration`: `complete` or `incomplete` (presence of the six entity references and bridge entry)
- `localtuya`: `loaded`, `not_loaded`, `not_configured` or `unknown`
- `humidifier`: `on`, `off`, `unavailable`, `unknown`, `missing`, `not_configured` or `other`
- `linked_entities`: only availability statuses for fan, LED, brightness, temperature and humidity
- `homekit_bridge`: `ready`, `not_ready`, `not_found`, `not_configured` or `unknown`
- `recommendation`: one of the codes below
- `source_mode`: allow-listed status from the linked HA humidifier. A powered unit with missing, unknown or unrecognized mode may get `check_localtuya_mode_mapping`. This is not a diagnosis of a particular data point. The raw mode, available options, and LocalTuya configuration are never exported.
- `protocol_error`: currently always `not_available_from_entity_state`; the service **cannot** infer Tuya handshake failures from entity states alone

**No device identifiers, entity IDs, IP/MAC, token, local_key, pairing information, raw attributes or sensor measurements are included.** Diagnostics are generated locally and written to the HA log only when the service is called; no external telemetry.

The service also returns `homekit_layout_change`: `unchanged`, `aid_order_only`,
`layout_changed`, or `unverified`. It compares the selected bridge with its
first ready sample in the same HA process, without retaining its raw descriptor
or reporting AIDs or IIDs. It does not relax installation or rollback checks.

## Synthetic example of core fields (not a report from a real installation)

```json
{
  "schema": 1,
  "integration_version": "1.3.13",
  "home_assistant_version": "2026.11.1",
  "localtuya_version": "2026.10.0",
  "configuration": "complete",
  "localtuya": "loaded",
  "humidifier": "off",
  "source_mode": "not_applicable",
  "linked_entities": {
    "fan": "available", "led": "available", "brightness": "available",
    "temperature": "available", "humidity": "available"
  },
  "homekit_bridge": "ready",
  "native_ui": {"device_registered": false, "platforms_loaded": false, "control_status": "not_configured", "sensor_count": 0},
  "recommendation": "none",
  "protocol_error": "not_available_from_entity_state"
}
```

This fixture is compared with the actual diagnostic function by CI. A beta version string can appear as `unknown` because the sanitizer accepts numeric versions only; include the HA version separately in the issue form.

## По-русски

В HA откройте «Инструменты разработчика → Действия», выберите `venta_homekit_native.log_diagnostics` и выполните один раз. Скопируйте JSON-ответ после проверки на отсутствие личных данных. При недоступности соберите отчёт во время ошибки и после восстановления; сравните категории. Не вызывайте reset, не удаляйте мост и не меняйте параметры LocalTuya для получения отчёта. Укажите версии и краткие обезличенные шаги в [форме ошибки](../.github/ISSUE_TEMPLATE/bug_report.yml). Диагностика не определяет причину ошибки протокола по одному статусу unavailable.

## Recommendations

| Code | Safe next step |
|---|---|
| `none` | No problem visible in the current snapshot; this does not rule out intermittent failures |
| `review_venta_configuration` | Check the seven Venta YAML keys and the existing bridge title, without recreating HomeKit |
| `check_localtuya_configuration` | LocalTuya has no config entry; check whether it is configured (this alone does not mean not installed) |
| `check_localtuya_load_state` | Existing LocalTuya config entry is not loaded; review its HA integration error before changing it |
| `check_localtuya_connection_logs` | The humidifier is missing/unavailable/unknown; inspect redacted LocalTuya coordinator logs and confirm one LAN client |
| `check_localtuya_mode_mapping` | The powered source does not report a mapped mode; compare source and native state first |
| `check_existing_homekit_bridge` | Check the existing HomeKit Bridge runtime; avoid unpairing/recreating it |
| `check_missing_linked_entities` | Some fan, LED, brightness or sensor entities are not available; check LocalTuya device configuration first |

For intermittent outages, collect one status while disconnected and another after
recovery. Compare only the status categories. Correlate with **redacted** LocalTuya
logs and router observations from the same interval. The service does **not**
keep an outage history or automatically identify the origin of a handshake
timeout. A router showing a device online does not prove that Tuya LAN is
responding.

## Power is on but the mode is `unknown`

The supported-mode list describes configuration, not the current mode. First compare the source LocalTuya humidifier and Venta in the same Home Assistant snapshot. If the source is fresh and reports a mapped mode while Venta does not, investigate the Venta projection. If the source itself reports `unknown`, the native card cannot establish the appliance mode from that attribute.

The bundled AW730 template uses datapoint 24 with `normal` → Manual, `automatic` → Auto, and `sleep` → Sleep. In LocalTuya 2026.10.0, the supported [configuration selector](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/custom_components/localtuya/config_flow.py#L93-L122) stores a string DP ID. The [humidifier](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/custom_components/localtuya/humidifier.py#L120-L137) passes a **configuration field name** into [`dp_value`](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/custom_components/localtuya/entity.py#L267-L282): its fallback looks up the configured ID verbatim. A number in legacy/custom config may therefore miss a string-keyed cache, but this is not expected from the current selector or bundled template and is not verified on the live unit. The [mode mapping](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/custom_components/localtuya/const.py#L237-L245) is exact; a missing/null DP and an unmapped value both yield `unknown`. The normal HA entity state cannot distinguish them; `raw_state` reports power.

A useful receipt would come from the **already connected** source cache: configured DP ID matches template (yes/no/unverified), configured key type, DP presence/null, value type and mapping matched (yes/no/unverified). Do not collect raw values, credentials, or full state/event payloads. The pinned [LocalTuya device diagnostics](https://github.com/xZetsubou/hass-localtuya/blob/2026.10.0/custom_components/localtuya/diagnostics.py#L50-L75) includes the unredacted device configuration and is not a safe way to get this receipt. Do not open a second Tuya connection or change mode without a known original setting for rollback.

**По-русски:** если режим `unknown`, сравните Venta с исходной сущностью LocalTuya. В 2026.10.0 штатный мастер сохраняет DP строкой; но при чтении режима LocalTuya берёт ID из конфигурации без преобразования, поэтому в старой ручной конфигурации числовой ID может не совпасть со строковым ключом. Это не доказанная причина для конкретной мойки. Отсутствие DP 24 и незнакомое значение одинаково выглядят в HA. Для различения нужен обезличенный результат из уже открытого кэша, не полный файл диагностики LocalTuya: в нём может быть локальный ключ. Не открывайте второе подключение и не переключайте режим без известного значения для отката.

## HomeKit fingerprint changes during HA startup

When the HA diagnostic download shows `layout_changed`, the optional
`homekit_layout_detail` distinguishes a changed accessory identifier set,
changed service/characteristic ID associations, or a changed descriptor with
the same associations. The last category can include metadata or inner
ordering differences. Only categories are returned, not the IDs or fingerprints.

On the tested upstream versions, [PyHAP writes the descriptor fingerprint at
driver startup](https://github.com/ikalchev/HAP-python/blob/5.0.0/pyhap/accessory_driver.py#L2783-L2795).
[Home Assistant recalculates it after a scoped bridge accessory
reload](https://github.com/home-assistant/core/blob/2026.11.1/homeassistant/components/homekit/__init__.py#L3032-L3092).
An early fingerprint can therefore differ from the final one. The running
layout category and the persisted release check answer different questions.

A controlled fixture showed that the release check rejects an early mismatch
before its first health probe, and accepts an exact match once the fixture
returns to its baseline. This is not proof that a real startup mismatch
would settle. A rejected production attempt did not retain the candidate
descriptor, so it could not distinguish order, membership, or metadata.
Do not rewrite HomeKit storage, treat a different hash as success, or restart a
working bridge solely to recreate that evidence. Future diagnosis needs distinct
startup and stable snapshots and must protect pairing, AID/IID, and config entries.

## Regression coverage and scope

`tests/test_diagnostics.py` validates missing LocalTuya, unloaded entries,
unavailable/missing entities, incorrect configuration, bridge startup and
reconnect, malformed manifest versions, private data redaction and absence of
service calls. The service-registration test exercises actual
`venta_homekit_native.async_setup` against isolated HA stubs.

A passing unit test or isolated Home Assistant CI run is **not** evidence that
this service has been installed or executed on a live HA system.

For the 2026-11-22 LocalTuya handshake incident see
[issue #6](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/issues/6).
For release compatibility consult [compatibility.md](compatibility.md).
