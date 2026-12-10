<p align="center">
  <img src="assets/venta-aw730-banner.svg" alt="Мойка воздуха Venta AW730" width="100%" />
</p>

# Venta AW730

[![Проверки CI](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/actions/workflows/validate.yml/badge.svg)](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/actions/workflows/validate.yml)
[![Версия 1.3.11](https://img.shields.io/badge/version-1.3.11-yellow)](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/releases)

**Опубликованная версия: [1.3.7](https://github.com/dmitriy1ebedev/venta-aw730-homeassistant/releases/tag/v1.3.7).** Описанный ниже мастер использует подключение LocalTuya.
[![Home Assistant](https://img.shields.io/badge/Home_Assistant-2026.11%2B-41BDF5?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Apple HomeKit](https://img.shields.io/badge/Apple-HomeKit-111111?logo=apple&logoColor=white)](https://www.home-assistant.io/integrations/homekit/)
[![Алиса](https://img.shields.io/badge/Yandex-Alice-FFCC00)](https://docs.yaha-cloud.ru/)
[![LocalTuya](https://img.shields.io/badge/LocalTuya-Tuya%203.4-2185D0)](https://github.com/xZetsubou/hass-localtuya)
[![RU / EN](https://img.shields.io/badge/README-RU%20%7C%20EN-5865F2)](README.md)
[![MIT](https://img.shields.io/badge/license-MIT-00897B)](LICENSE)

[Русский](README.ru.md) · [English](README.md)

Подключение мойки воздуха **Venta AW730 AeroStyle Compact** к [Home Assistant](https://www.home-assistant.io/), [Apple Home / Siri](https://www.home-assistant.io/integrations/homekit/) и [Алисе](https://docs.yaha-cloud.ru/). **Весь шаблон Venta уже в этом репозитории** — отдельно скачивать шаблон с другого GitHub не нужно.

## Что умеет

Питание, влажность 30–70%, режимы Авто / Ручной / Сон, пять скоростей вентилятора, подсветка и датчики. В Apple Home — одно устройство с переключателем **«Авто / Увлажнение / Выкл.»**.

## Установка

**Перед установкой.** Для новой AW730 сначала проверьте, что экземпляр поддерживает Smart Life / Tuya и виден в вашем аккаунте. Работа подтверждена на варианте Tuya 3.4, а не на всех региональных ревизиях. [LocalTuya требует Device ID и local key](https://github.com/xZetsubou/hass-localtuya/blob/master/documentation/docs/usage/configure_add_device.md). Подключение новой мойки без ручных данных пока не принято.

**1. Установите [LocalTuya](https://github.com/xZetsubou/hass-localtuya).** Он подключает мойку локально по протоколу Tuya 3.4. Для добавления устройства потребуются ваши данные подключения из Smart Life / Tuya.

**2. Добавьте Venta AW730 как пользовательский репозиторий Marketplace.** В HA 2026.11+ откройте «Настройки → Marketplace → Добавить по ссылке», введите `dmitriy1ebedev/venta-aw730-homeassistant` и при необходимости выберите тип «Интеграция». Для пользовательского репозитория требуется подключение GitHub. Это не публикация в общем каталоге; см. [статус допуска](docs/MARKETPLACE.md). Выберите опубликованный выпуск, а не ветку разработки.

<!-- ha-marketplace:exclude-start -->
[![Добавить в Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dmitriy1ebedev&repository=venta-aw730-homeassistant&category=integration)
<!-- ha-marketplace:exclude-end -->

Шаблон [`venta_aw730.yaml`](custom_components/venta_homekit_native/templates/venta_aw730.yaml) уже в комплекте. После настройки Venta и запуска Home Assistant он автоматически появляется в LocalTuya. Добавьте устройство и выберите этот шаблон — скачивать его отдельно не нужно.

Если вы добавляете устройство **до** настройки расширения Venta для HomeKit, один раз зарегистрируйте шаблон командой `python3 /config/custom_components/venta_homekit_native/install_localtuya_template.py` в терминале Home Assistant (для Container — через `docker exec`).

**Обновления:** после установки новой версии Venta через Marketplace и перезапуска Home Assistant неизменённый шаблон LocalTuya синхронизируется автоматически, прежняя копия сохраняется. Пользовательский шаблон не перезаписывается. Конфигурации ранее добавленных устройств хранятся в LocalTuya отдельно; изменения их сопоставлений требуют проверки. Учётные данные и идентификаторы сущностей автоматически не переписываются. Для свежей установки экспортируйте только нативный увлажнитель; при обновлении существующие экспорты автоматически не переключаются.

**Home Assistant:** после появления увлажнителя в LocalTuya откройте «Настройки → Устройства и службы → Добавить интеграцию → Venta AW730» и выберите этот увлажнитель. Появится нативное устройство Venta. Для этого шага HomeKit и Алиса не нужны.

**Apple Home:** включите один нативный увлажнитель Venta в фильтр существующего [HomeKit Bridge](https://www.home-assistant.io/integrations/homekit/#configure-filter). Если HomeKit Bridge ещё не настроен, добавьте обычный мост Home Assistant и отсканируйте его QR-код в Apple Доме. Отдельный мост для Venta не нужен. Если в Apple Доме уже есть эта мойка через LocalTuya, не добавляйте второй экземпляр: [миграция](docs/YAML_MIGRATION.md) отдельна от новой установки.

**Алиса:** настройте [Yaha Cloud](https://docs.yaha-cloud.ru/) и включите один нативный увлажнитель Venta в список экспорта. Затем свяжите сервис в приложении «Дом с Алисой» и обновите список устройств. Если там уже есть мойка через LocalTuya, не добавляйте нативный дубль. Не все режимы и функции HA обязаны отображаться во внешних приложениях.

## Сервисные уведомления (1.3.0)

Уведомления добровольные и работают только на чтение. В уже настроенной
интеграции Venta откройте **Параметры**, выберите датчики LocalTuya для уровня
воды (%) и интервалов фильтра, чистки и обслуживания (дни), затем явно
подтвердите включение. Предлагаются только датчики этого же устройства.
Сохранение не меняет работающий мост HomeKit и не перезапускает Home Assistant:
настройка вступит в силу после следующего отдельно согласованного запуска.

При конфигурации через YAML допускаются необязательные ключи
`water_level_entity`, `filter_days_entity`, `cleaning_days_entity`,
`service_days_entity`. Без выбранного датчика уведомление выключено.
Предупреждения требуют подтверждённого изменения соответствующего датчика;
первоначальная недоступность не вызывает тревогу. Команды сброса счётчиков
не выполняются и требуют отдельного согласования для испытаний.

## Совместимость

Проверена одна Venta AW730 Smart Life/Tuya 3.4 с LocalTuya 2026.10.0 и Home Assistant 2026.11.1. HA 2026.11.2, 2026.11.3 и 2026.12.0b0 проверены только в изолированном CI; другие модели и непроверенные версии HA не подтверждены. См. [матрицу совместимости и диагностику](docs/compatibility.md). Расширение HomeKit зависит от внутренних API Home Assistant; после крупных обновлений может понадобиться адаптация.

## Дополнительная панель и поддержка

[Самостоятельная панель](extras/dashboard/README.md) — ресурс разработки для ручной установки, не входящий в выпущенный пакет интеграции. При ошибке используйте [диагностику только для чтения](docs/DIAGNOSTICS.md) и [форму обращения](.github/ISSUE_TEMPLATE/bug_report.yml). Не отправляйте ключи и файлы сопряжения, не сбрасывайте устройство для диагностики.

## Лицензия

MIT © Dmitriy Lebedev. Сопоставления Tuya адаптированы из проекта [Shinz2711](https://github.com/Shinz2711/venta-aw730-localtuya) (MIT; [атрибуция](THIRD_PARTY_NOTICES.md)).

Проект: [Дорожная карта](ROADMAP.md) · [История изменений](CHANGELOG.md) · [Процедура выпуска](docs/RELEASING.md) · [Диагностика](docs/DIAGNOSTICS.md) · [Участие](CONTRIBUTING.md) · [Безопасность](SECURITY.md) · [Правила сообщества](CODE_OF_CONDUCT.md)
