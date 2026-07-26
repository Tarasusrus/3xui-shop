# app/bot/services — CONTEXT

Бизнес-логика между роутерами и внешними системами (3x-ui, платежи, БД).

## vpn.py — VPNService

Единственный владелец операций над клиентом в 3x-ui.

| Метод | Что делает |
|---|---|
| `create_client / update_client` | создаёт/правит клиента: `limit_ip=devices`, `expiry_time`, `sub_id=vpn_id` |
| `create_subscription / extend_subscription / change_subscription` | обёртки над ними для покупки, продления, смены плана |
| `get_client_data` | читает состояние из панели (`max_devices`, трафик, `expiry_time`) |
| `get_key` | **единственная** точка выдачи sub-ссылки пользователю |
| `process_bonus_days` | начисление бонусных дней (рефералка, онбординг) |

**Устройства = `limit_ip` в 3x-ui.** `limit_ip=0` панель трактует как «без лимита», поэтому `get_client_data` мапит `0 → -1` (unlimited). Значение приходит из плана (`plans.json`), для триала — из `SHOP_BONUS_DEVICES_COUNT`.

**`get_key` (3xui-shop-72).** База берётся через `resolve_subscription_base`: сначала `server.subscription_url`, при NULL — legacy (hostname панели + env) с WARNING. Ссылка собирается только `app/bot/utils/subscription_link` — собирать её где-то ещё запрещено, иначе профиль, инструкции и сообщение после оплаты разъедутся. Невалидные данные → `SubscriptionUrlError` → `None` (битую ссылку пользователю не показываем).

**Нет `subscription_end` в БД.** Дата окончания живёт только в панели (`_expiry_time`, мс; `-1` = бессрочно), поэтому любая проверка срока — сетевой вызов.

## server_pool.py — ServerPoolService

Пул подключений к панелям, выбор сервера с минимумом клиентов.

- `_build_api` — `use_tls_verify=False`: панель на голом IP с самоподписанным сертом, иначе py3xui 0.6 падает на login (3xui-shop-70).
- `probe_connection(host)` — логин-проба перед сохранением сервера: синтаксически валидный, но неверный host иначе оставит пул пустым (3xui-shop-71).
- `fetch_subscription_url(host)` — спрашивает у панели её `subURI`: `POST {host}/panel/setting/all`, cookie `3x-ui` + заголовок `X-CSRF-Token` поверх сессии py3xui (своего API настроек у неё нет; без CSRF → 403, на GET → 404). Возвращает None, если панель ничего не отдала — угадывать хост за неё нельзя.

## subscription.py, referral.py, notification.py, plan.py

`subscription.py` — триалы (`gift_trial`, `is_trial_available`) и создание подписки. `referral.py` — одноуровневая схема, бонус рефереру после оплаты. `plan.py` — чтение `plans.json` (устройства × длительности × цены). `notification.py` — попапы и сообщения пользователю/админу.
