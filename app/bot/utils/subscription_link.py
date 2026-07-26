"""Единственная точка построения ссылки-подписки.

Ссылка отдаётся пользователю из трёх мест (профиль, инструкции, сообщение после
оплаты) и обязана быть везде одинаковой, поэтому собирать её вручную где-либо
ещё нельзя — только через `build_subscription_url`.

Формат ссылки — свойство сервера, а не процесса бота: host панели
(`https://IP:37521/xr4admin`) и публичный sub-эндпоинт
(`https://vpn.example.org:2096/sub/`) это разные адреса, выводить второй из
первого нельзя. Пока в БД нет per-server значения, работает legacy-режим
(hostname панели + порт/путь из конфига) — см. 3xui-shop-75.
"""

import logging
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)


class SubscriptionUrlError(ValueError):
    """Из переданных данных нельзя собрать корректную ссылку-подписку."""


def normalize_subscription_base(url: str) -> str:
    """Приводит базовый sub-URL к каноничному виду со слэшем на конце."""
    parsed = urlsplit(url.strip())

    if not parsed.scheme or not parsed.netloc:
        raise SubscriptionUrlError(f"Subscription base URL must be absolute: {url!r}")

    path = "/" + parsed.path.strip("/")

    if not path.endswith("/"):
        path += "/"

    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def build_subscription_base(panel_host: str, port: int, path: str) -> str:
    """Собирает базовый sub-URL из host панели, порта и пути.

    Legacy-режим: base-path панели отбрасывается, берутся только схема и
    hostname. Порт панели заменяется на sub-порт.
    """
    parsed = urlsplit(panel_host.strip())

    if not parsed.scheme or not parsed.hostname:
        raise SubscriptionUrlError(f"Server host must be an absolute URL: {panel_host!r}")

    if not 1 <= port <= 65535:
        raise SubscriptionUrlError(f"Subscription port out of range: {port!r}")

    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return normalize_subscription_base(f"{parsed.scheme}://{host}:{port}/{path.strip('/')}")


def resolve_subscription_base(
    subscription_url: str | None,
    panel_host: str,
    port: int,
    path: str,
    server_name: str = "?",
) -> str:
    """Выбирает базовый sub-URL: сначала значение сервера, иначе legacy-режим.

    `servers.subscription_url` — источник истины. Пока он не заполнен, ссылка
    строится по-старому (hostname панели + порт/путь из конфига) — это рабочий,
    но неверный по сути путь: адрес панели и публичный sub-эндпоинт не связаны,
    поэтому каждый такой случай логируется как WARNING.
    """
    if subscription_url and subscription_url.strip():
        return normalize_subscription_base(subscription_url)

    logger.warning(
        f"Server {server_name} has no subscription_url, "
        f"falling back to panel host + env ({path!r}:{port}). "
        f"Link may be wrong — see 3xui-shop-75."
    )
    return build_subscription_base(panel_host=panel_host, port=port, path=path)


def build_subscription_url(base: str, vpn_id: str) -> str:
    """Финальная ссылка для клиента: базовый sub-URL + vpn_id."""
    vpn_id = vpn_id.strip().strip("/")

    if not vpn_id:
        raise SubscriptionUrlError("vpn_id must not be empty")

    # vpn_id — последний сегмент пути: слэши внутри означают битый id (или обход пути),
    # пробелы дают невалидный URL. Лучше не отдать ссылку, чем отдать неверную.
    if "/" in vpn_id or any(char.isspace() for char in vpn_id):
        raise SubscriptionUrlError(f"vpn_id must be a single path segment: {vpn_id!r}")

    return normalize_subscription_base(base) + vpn_id
