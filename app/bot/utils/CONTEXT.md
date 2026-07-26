# app/bot/utils — CONTEXT

Вспомогательные функции без состояния. Ниже — только то, где есть нетривиальные решения.

## subscription_link.py — единственная точка построения sub-ссылки

**Зачем модуль существует.** Ссылка-подписка отдаётся пользователю из трёх мест:

- `app/bot/routers/profile/handler.py` («Мой ключ»)
- `app/bot/routers/download/handler.py` («Инструкции»)
- `app/bot/payment_gateways/_gateway.py` (сообщение после оплаты)

Все три идут через `VPNService.get_key()`, а тот — через этот модуль. **Собирать ссылку вручную где-либо ещё запрещено**: разъезд формата между местами = пользователь получает разные ссылки, часть из них нерабочие.

**API:**

| Функция | Что делает |
|---|---|
| `normalize_subscription_base(url)` | канонизирует базовый URL, гарантирует ровно один `/` на конце |
| `build_subscription_base(panel_host, port, path)` | legacy-режим: схема+hostname из host панели, порт и путь из конфига |
| `resolve_subscription_base(subscription_url, panel_host, port, path, server_name)` | выбирает источник: значение сервера, иначе legacy + WARNING |
| `build_subscription_url(base, vpn_id)` | финальная ссылка, ровно один разделитель на стыке |
| `SubscriptionUrlError` | некорректные входные данные (относительный URL, порт вне диапазона, пустой vpn_id) |

**Инварианты:**

- base-path **панели** (`/xr4admin`) в sub-ссылку не попадает — это разные эндпоинты
- порт панели (37521) заменяется на sub-порт (2096)
- `//` внутри пути не появляется ни при каких комбинациях слэшей на входе
- `vpn_id` не урезается: и uuid (`ff380846-...`), и 16-символьный панельный subId (`cpy5f2efr1kzee89`)
- IPv6-hostname оборачивается в скобки
- невалидный вход → `SubscriptionUrlError`, `get_key()` ловит его и возвращает `None` (ссылку лучше не показать, чем показать битую)

**Откуда взялось (3xui-shop-72/73).** Бот отдавал `https://172.86.123.156:2096/user/<vpn_id>` → 404, потому что host брался у панели (IP, не публичный домен), а `XUI_SUBSCRIPTION_PATH` в проде не задан → дефолт `/user/`, тогда как панель обслуживает `/sub/`. Рабочая ссылка: `https://vpn.mcpgate.org:2096/sub/<vpn_id>`.

**Источник истины (3xui-shop-75).** `servers.subscription_url` — полный базовый URL строкой, per-server. Глобальный env не может быть истиной: `server_pool` мультисерверный, а адрес панели и публичный sub-эндпоинт не связаны. При `NULL` работает legacy-путь (`build_subscription_base`: hostname панели + порт/путь из env) и пишется WARNING — миграция не должна ронять прод.

`vpn_id` обязан быть одним сегментом пути: слэш или пробел внутри → `SubscriptionUrlError` (битый id либо попытка увести путь выше базы).

## network.py

`parse_redirect_url` — разбор query-строки. `ping_url` — замер latency сервера (`ssl=False`, у панели самоподписанный серт).

`extract_base_url` удалён в 3xui-shop-73: он был вторым способом собрать ссылку и источником расхождения.

## Прочее

`validation.py` — валидация email (онбординг), `time.py` — работа с timestamp'ами 3x-ui (мс), `navigation.py` — callback_data константы.
