# Venta AW730: LocalTuya → Apple Home comparison

## What differs

| Path | HomeKit export | Evidence |
| --- | --- | --- |
| LocalTuya through the stock HA Bridge | Standard humidifier; its target characteristic has only Humidify, even when HA lists Auto/Manual/Sleep. | HA 2026.11.1 source. In the comparator this is a synthetic LocalTuya-shaped entity, not a restored production configuration. |
| Previous Venta YAML + LocalTuya | Venta's extension adds four linked services to one humidifier. The useful parts are the separately named Auto switch and writable LED on/off and brightness on the same accessory. | `VentaEnhancedHumidifier`; offline comparator inspects serialized HAP, not the Apple Home display. The owner remembers the earlier setup as more functional. |
| Venta 1.3.13 native entity in the existing bridge | It deliberately starts without the old global class replacement when the native export is confirmed. The stock Bridge controls power and humidity. | Current Apple Home shows Humidify and Off; Auto and LED are absent. HA lists Auto, but the current mode readback is unknown. |

Stock mapping: [Home Assistant 2026.11.1](https://github.com/home-assistant/core/blob/2026.11.1/homeassistant/components/homekit/type_humidifiers.py).
Apple's [HAP target-mode contract](https://github.com/apple/HomeKitADK/blob/master/HAP/HAPCharacteristicTypes.h) reserves Humidify-or-Dehumidify for hardware that does both. Do not copy the old workaround that maps that value to Venta Auto. Do not report unknown mode as Manual or present a queued command as confirmed.

## Acceptance before enabling anything

1. Keep the existing Venta accessory and bridge. Any candidate must preserve its AID and the existing service and characteristic IIDs, leave other accessories untouched, and not add a separately exposed light, switch or bridge.
2. Compare the stock export with the historical extension in the offline identity smoke. Verify actual links and writable LED controls, not merely the existence of related HA entities. This comparison alone is **not** iOS acceptance.
3. On the iPhone, the existing Venta card must show both controls inside that card with no second tile. Test Auto readback and LED on/off and brightness only after the actual starting state is known, and restore it. If Apple Home renders the linked services separately or hides them, the candidate does not satisfy the requirement; leave the working bridge unchanged.
