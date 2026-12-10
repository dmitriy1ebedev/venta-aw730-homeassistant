<p align="center">
  <img src="assets/venta-aw730-banner.svg" alt="Venta AW730 air washer" width="100%" />
</p>

# Venta AW730

[![Validation](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/actions/workflows/validate.yml/badge.svg)](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/actions/workflows/validate.yml)
[![Version 1.3.11](https://img.shields.io/badge/version-1.3.11-yellow)](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/releases)

**Published release: [1.3.7](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/releases/tag/v1.3.7).** The setup below reuses the LocalTuya connection.
[![Home Assistant](https://img.shields.io/badge/Home_Assistant-2026.11%2B-41BDF5?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Apple HomeKit](https://img.shields.io/badge/Apple-HomeKit-111111?logo=apple&logoColor=white)](https://www.home-assistant.io/integrations/homekit/)
[![Yandex Alice](https://img.shields.io/badge/Yandex-Alice-FFCC00)](https://docs.yaha-cloud.ru/)
[![LocalTuya](https://img.shields.io/badge/LocalTuya-Tuya%203.4-2185D0)](https://github.com/xZetsubou/hass-localtuya)
[![RU / EN](https://img.shields.io/badge/README-RU%20%7C%20EN-5865F2)](README.ru.md)
[![MIT](https://img.shields.io/badge/license-MIT-00897B)](LICENSE)

[English](README.md) · [Русский](README.ru.md)

Connect the **Venta AW730 AeroStyle Compact** air washer to [Home Assistant](https://www.home-assistant.io/), [Apple Home / Siri](https://www.home-assistant.io/integrations/homekit/), and [Yandex Alice](https://docs.yaha-cloud.ru/). The complete Venta LocalTuya template **is bundled with this repository**; no separate template download is required.

## Features

Power, target humidity 30–70%, Auto / Manual / Sleep, five fan speeds, LED controls and sensors. A **single Apple Home accessory** with **Auto / Humidify / Off**.

## Installation

**Before installing.** For a new AW730, confirm that your unit supports Smart Life / Tuya and appears in your account. A Tuya 3.4 variant was verified; not every regional revision was tested. [LocalTuya requires the Device ID and local key](https://github.com/xZetsubou/hass-localtuya/blob/master/documentation/docs/usage/configure_add_device.md). Credential-free onboarding for a new unit is not yet verified.

**1. Install [LocalTuya](https://github.com/xZetsubou/hass-localtuya).** The connection uses Tuya LAN protocol 3.4 and your own Smart Life / Tuya device credentials.

**2. Install Venta AW730 as a custom Marketplace repository.** In HA 2026.11+, open Settings → Marketplace → Add from link and enter `dmitriy1ebedev/venta-aw730-homeassistant` (type Integration if prompted). A GitHub connection is required for custom repositories. This is not a default catalog listing; see [catalog status](docs/MARKETPLACE.md). Select the published release, not an unreleased source branch.

<!-- ha-marketplace:exclude-start -->
[![Add to Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dmitriy1ebedev&repository=venta-aw730-homeassistant&category=integration)
<!-- ha-marketplace:exclude-end -->

The [`venta_aw730.yaml` template](custom_components/venta_homekit_native/templates/venta_aw730.yaml) is included. Once Venta is configured and Home Assistant starts, the template is automatically made available in LocalTuya. Add the device with this template; do not download another one.

If you are adding the device **before** configuring the Venta HomeKit extension, register the template once with `python3 /config/custom_components/venta_homekit_native/install_localtuya_template.py` in the Home Assistant terminal (for Container installations, run it via `docker exec`).

**Updates:** after updating Venta through Marketplace and restarting Home Assistant, an unmodified managed LocalTuya template is synchronized automatically with a backup of the prior version. Customized templates are never overwritten. LocalTuya stores already configured device entities separately, so changes to their mappings must be reviewed; the update does not silently rewrite device credentials or entity IDs. For fresh setup, export only the native humidifier; updates do not switch existing exports automatically.

**Home Assistant:** once the humidifier is available in LocalTuya, open Settings → Devices & services → Add integration → Venta AW730 and select it. This creates a native Venta device. You do not need Apple Home or Alice to complete this step.

**Apple Home:** include the native Venta humidifier in the filter of your existing [HomeKit Bridge](https://www.home-assistant.io/integrations/homekit/#configure-filter). If you do not have a bridge yet, set up the standard Home Assistant bridge and scan its QR code in Apple Home. A dedicated Venta bridge is not needed. If the washer already appears via LocalTuya, do not add a second instance; [migration](docs/YAML_MIGRATION.md) is separate from new setup.

**Alice:** configure [Yaha Cloud](https://docs.yaha-cloud.ru/) and include only the native Venta humidifier in its export list. Link the service in the Yandex Smart Home app and refresh the device list. If the washer is already listed via LocalTuya, do not duplicate it. External apps do not necessarily expose every HA feature.

## Service advisories (1.3.0)

Service notifications are optional and read-only. In an existing UI-configured
Venta entry, open **Options**, select the LocalTuya sensors for water level (%),
filter, cleaning and service intervals (days), then explicitly confirm the
choice. Only sensors registered to the same LocalTuya device are offered.
The setting does not touch the running HomeKit bridge or restart Home Assistant:
it takes effect on the next separately approved safe start.

For YAML configuration, the optional keys are `water_level_entity`,
`filter_days_entity`, `cleaning_days_entity` and `service_days_entity`.
Unspecified sensors remain disabled. Repeated relevant sensor events are
required for warnings; a startup `unavailable` state does not generate an
alert. Nothing writes or resets a device maintenance counter; reset testing
requires separate owner consent.

## Compatibility

Verified on one Venta AW730 Smart Life/Tuya 3.4 installation with LocalTuya 2026.10.0 and Home Assistant 2026.11.1. HA 2026.11.2, 2026.11.3 and 2026.12.0b0 have passed isolated CI only; other models and untested versions are not verified. See the [compatibility and troubleshooting matrix](docs/compatibility.md). The extension depends on internal HomeKit APIs and may need updates after major HA releases.

## Optional dashboard and support

The [standalone dashboard](extras/dashboard/README.md) is a development asset installed manually, not part of the released integration package. For errors, use the [read-only diagnostic guide](docs/DIAGNOSTICS.md) and [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml). Do not send credentials or pairing files, and do not reset the device to diagnose an issue.

## License

MIT © Dmitriy Lebedev. Tuya mappings adapted from [Shinz2711](https://github.com/Shinz2711/venta-aw730-localtuya) (MIT; [attribution](THIRD_PARTY_NOTICES.md)).

Project: [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Release process](docs/RELEASING.md) · [Diagnostic guide](docs/DIAGNOSTICS.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md)
