# Venta 1.2.0 — migration from seven-key YAML (V120-03)

**Published in 1.2.0; the operational canary retained YAML.** This is an interactive,
two-start transition. The integration must continue to use the **same**
LocalTuya humidifier entity, the **same** HomeKit bridge entry ID and the
same five associated entities. Do not reset Apple Home pairing, create another
HomeKit bridge or edit Home Assistant `.storage` manually.

## Before entering the wizard

1. Verify the currently installed YAML-based Venta works, including its
   existing bridge in Apple Home. Export and **test** an HA configuration backup
   which includes `configuration.yaml` and `.storage`. Do not expose the
   contents publicly. A successful archive listing alone is not a restore test.
2. Confirm seven YAML keys exist in `venta_homekit_native`:
   `humidifier_entity`, `bridge_title`, `fan_entity`, `led_entity`,
   `brightness_entity`, `temperature_entity`, `humidity_entity`.
3. Use **Settings → Devices & services → Add integration → Venta**.
   When an active YAML installation exists, the wizard offers
   `migrate_yaml`, not another installation. It pins the actual HomeKit
   `entry_id`, verifies the LocalTuya entity registry and asks for explicit
   backup and restart acknowledgements. Any unclassified temperature/humidity
   sensor requires an additional manual confirmation.

## Applying the transition

4. Submit the migration only if the linked entity IDs and bridge are correct.
   This creates **one** Venta config entry. **The running YAML controller is
   not unloaded or modified.** Home Assistant may temporarily show a setup
   error for the new entry while the YAML owner still runs; this is intentional
   fail-closed behavior. Do **not** attempt to re-pair HomeKit.
5. Remove **only** the entire `venta_homekit_native:` block containing the
   seven keys from `configuration.yaml`. Leave the existing `homekit:`,
   LocalTuya, device registry, bridge and pairing storage untouched.
   Run HA's configuration validation before an approved restart.
6. Restart HA once and check the new config entry; the same pinned HomeKit
   bridge and humidifier entity must be reused. Verify AID/IID/paired identity
   and other HomeKit accessories. Do not accept if duplicated accessories or
   errors occur.

## Rollback

If validation fails **before restart**, restore the original seven YAML keys
from backup and do not restart. The YAML controller continues to own Venta.
If restart has occurred, restore the original YAML block and perform an
approved HA restart; the new config entry fails closed while YAML is present.
**Do not delete the new config entry, reset HomeKit, re-pair, or hand-edit
`.storage` as part of automatic rollback.** Entry cleanup and safe unload
belong to V120-04 and require separate acceptance.

Automatic `SOURCE_IMPORT` intentionally aborts rather than importing YAML
unattended. Entry creation requires the owner's explicit confirmation;
all operations are inert until the installation and restart gates.
The disposable smoke tests use synthetic LocalTuya registries and never
send physical commands.

## Dry-run and rollback rehearsal (10 December 2026)

The dry-run is synthetic and read-only; no live migration, export change or HA
restart was performed. On the live registry the native integration still had
19 records on seven platforms while 18 LocalTuya source records remained; no
native entity appeared in the HomeKit or Yandex exports and the legacy
humidifier stayed in both. The migration flow was exercised only against
synthetic LocalTuya entities and bridges:

- the two confirmations are mandatory, automatic `SOURCE_IMPORT` aborts, and
  an existing entry blocks a repeated migration;
- a successful migration preserves all seven YAML values, the exact existing
  bridge entry ID and the source humidifier unique ID;
- changed bridge, missing bridge, changed device ownership and an unclassified
  sensor fail closed before an entry is created;
- snapshot capture → cutover → restore restores the exact original bytes,
  leaves unrelated files and `.storage` untouched, and refuses a second
  capture, a corrupt snapshot, a changed cutover file or a nested snapshot;
- the export guard rejects broad filters, native entities and Venta domains.

These are regression tests, not proof of a live Apple Home or Alice identity
retention. Until that comparison exists, the working export remains unchanged
and rollback is the documented restoration of the original YAML block.

## Keep the existing Apple Home and Alice devices

Changing which entity is exported is a separate operation from making Venta
native in Home Assistant. On an existing installation, keep the working exports
in place until both the new export and its rollback can be verified.

| Platform | Compare before and after | What is not proof |
|---|---|---|
| Apple Home | Same bridge and pairing, same accessory AID and service/characteristic IIDs, one washer, existing scenes still work. In [HA 2026.11.1](https://github.com/home-assistant/core/blob/2026.11.1/homeassistant/components/homekit/aidmanager.py#L128-L160) the allocation prefers a platform/domain/unique-ID key; matching display names is not sufficient when switching platforms. | The same HA entity name, a healthy bridge, or a matching device count. |
| Alice | Same skill, same provider `external_id` and same Yandex device `id`; verify one washer, existing room, aliases and routines. [Yandex's device details](https://yandex.ru/dev/dialogs/smart-home/doc/ru/concepts/platform-device-info) exposes the IDs separately. [Current Yaha source](https://github.com/dext0r/yandex_smart_home/blob/dev/custom_components/yandex_smart_home/handlers.py#L80-L95) routes the provider ID to HA state as an entity ID; confirm the installed version before relying on this behavior. | Identical friendly names or removing the old entry only from the HA export filter. [Yandex discovery](https://yandex.ru/dev/dialogs/smart-home/doc/ru/reference/get-devices) documents that devices omitted by the provider may be retained in the app. |

Record comparison results, not actual IDs, household names, pairing files or
tokens. If any cloud or Apple-side result is unavailable, mark that side
unverified. A local backup can restore HA configuration, but does not prove a
deleted controller-side device or its routines can be restored. So do not
delete or rename an existing accessory or add a parallel export as a test.
For first-time setup with no legacy export, use the existing bridges and
export only the native washer.

**По-русски:** миграция в HA не требует менять рабочие экспорты.
В Apple Дом проверяем прежний мост, AID/IID и сценарии; в Алисе — прежний
навык, внешний ID провайдера и ID устройства Яндекса, комнату и сценарии.
Исключение из фильтра HA само по себе не доказывает исчезновение старой карточки
в Алисе. Не удаляем старую карточку, не добавляем дубль для проверки.
Если нет возможности подтвердить сохранение идентичности и откат, оставляем
действующие экспорты. При первой установке без старого экспорта публикуем только
нативную мойку через существующие интеграции.

## Acceptance scope

The ROADMAP records the V120-03 isolated migration and rollback gates as accepted on 2026-11-23. [Release evidence](RELEASE_1_2_0.md) distinguishes the published 1.2.0 and the operational canary from a live UI cutover, which has not been performed. Green isolated CI does not authorize a production migration.
