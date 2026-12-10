# AW730 functional parity / Функциональный паритет AW730

P06.3 acceptance record. Runtime: primary Home Assistant, Venta 1.3.7
(component from `b69d80a`). The 10 December 2026 read-only registry snapshot
still contained 19 native records on seven platforms and 18 LocalTuya source
records, all native records on one device; the three reset buttons stayed
disabled by default; no native entity was exported to HomeKit or Yandex.
The 9 December 2026 HA inventory contained the same 19 native records. A
registry record alone does not establish device behavior. “Live” below means
observed in primary HA. Native and LocalTuya readbacks share one transport, so
they are not independent physical measurements. DP numbers are from the
bundled template, not a discovery result. `scripts/check_functional_parity.py`
re-validates a sanitized snapshot and fails closed; it does not fetch or
authenticate evidence, and a snapshot is not independently certified device
behavior.

| Function / Функция | Template DP | Evidence / Проверка |
| --- | --- | --- |
| Humidifier power / Питание | 1 | On 1.3.7 native turn-on and turn-off were confirmed against both HA states on 9 December. The final state was off on both. |
| Target humidity / Уставка | 13 | On 1.3.7 the humidifier path confirmed 55→60→55 in primary HA. The separate native number setter also confirmed 55→60→55 on both humidifiers and both number entities. |
| Room RH and temperature / Влажность и температура | 14, 10 | Both native and source report values; latest checked 50% and 23 °C. Sensor calibration not tested. |
| Mode / Режим | 24 | Source and native reported `unknown`, including with power on. The list Auto/Manual/Sleep is available but does not prove a running mode. No live mode writes. |
| Five fan speeds / Скорости | 105 | Native speed selector confirmed 3→2→3 after installation of 1.3.7. Native percentage fan service can also select Manual; that separate path is not accepted while the starting mode is unknown. |
| LED power and brightness / Свет и яркость | 114, 106 | On powered 1.3.7 native `light.turn_on` (223 then 255) produced 8→7→8 on both selectors; native `light.turn_off` extinguished the LED while the washer remained on. On one snapshot after power-on the proxy switch lagged the source/light; re-read before commands. The final LED was off with level 8 and AQI. |
| Eight LED colours / Цвета LED | 113 | On powered 1.3.7, the native colour selector produced AQI→blue→AQI on both selectors; brightness remained at 8. Legacy template switches were not tested individually. |
| Hybrid and RH correction / Гибрид и поправка RH | 112, 116 | Hybrid was on and not changed. On powered 1.3.7 the native RH offset setter produced +10→+9→+10 on both sources. While off the +9 write was not confirmed and both stayed at +10. |
| PM2.5 and water level / PM2.5 и вода | 32, 102 | Native and source reported matching values in primary HA; no physical calibration or low-water simulation. |
| Filter, cleaning and service counters / Счётчики | 101, 109, 111 | Native and source values were present and matched in primary HA. |
| Filter, cleaning and service resets / Сбросы | 28, 104, 108 | Existing registry records are not proof that reset works. No reset was sent. All three native reset buttons are disabled by default and only reachable by a manual `button.press`; there is no automatic reset path. The bundled mapping itself warns that reset was not confirmed. |
| Legacy template functions (9) / Девять шаблонных функций | — | The existing `light.venta_led` and eight `switch.venta_led_*` template entities remain unchanged and keep their Yandex export. Native light, colour and brightness select cover the same functions without duplicating or migrating those template records. They were not tested individually in P06.3. |
| Apple Home and Alice / Apple Home и Алиса | — | Existing exports still use the legacy humidifier; Alice also lists legacy LED shortcuts. No native entity is exported. No migration or external-command acceptance in P06.3. |

## Next checks / Что проверять дальше

- Compare the actual configured mode selector and already cached mode value
  only through a supported read-only, sanitized diagnostic. Distinguish no
  cached DP, a numeric/string lookup mismatch and an unmapped enum. The template
  maps `normal` to Manual, `automatic` to Auto and `sleep` to Sleep, but
  it does not prove the running mapping. No second Tuya connection, raw
  diagnostics dump, LocalTuya key collection, or blind mapping change.
- With a verified, restorable starting state, test reversible operations on the
  primary HA: mode, native fan and hybrid mode. Compare each command against source readback and restore the
  original state. Matching state without a transition is not a command test.
- Do not use a reset to prove parity or start Turbo without the manufacturer’s
  required purifier setup and empty tray. Preserve both existing exports.
