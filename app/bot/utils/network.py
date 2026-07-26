import time
from urllib.parse import parse_qs

import aiohttp


def parse_redirect_url(query_string: str) -> dict[str, str]:
    return {key: value[0] for key, value in parse_qs(query_string).items() if value}


async def ping_url(url: str, timeout: int = 5) -> float | None:
    try:
        async with aiohttp.ClientSession() as session:
            start_time = time.time()
            async with session.get(url=url, timeout=timeout, ssl=False) as response:
                if response.status != 200:
                    return None
                return round((time.time() - start_time) * 1000)
    except Exception:
        return None


async def probe_subscription_url(base: str, timeout: int = 5) -> int | None:
    """HTTP-статус базового sub-URL. None — хост не резолвится / сеть недоступна.

    Используется как предупреждение админу при сохранении сервера: битый хост
    (`vpn.mcpgate` без TLD) или разошедшийся путь (`/user/` вместо `/sub/`)
    видно сразу, а не через жалобу пользователя. Сохранение не блокирует —
    панель может отдавать 404 на голый base без vpn_id.
    """
    try:
        async with (
            aiohttp.ClientSession() as session,
            session.get(url=base, timeout=timeout, ssl=False) as response,
        ):
            return response.status
    except Exception:
        return None
