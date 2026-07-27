"""Живой смоук: боевой get_key() отдаёт ссылку, и она реально отвечает.

Запускается ВНУТРИ контейнера бота (нужны его зависимости и его БД):

    docker compose exec -T bot poetry run python /scripts/check_subscription_links.py

(без `poetry run` возьмётся системный python без зависимостей бота)

Смысл — проверять тот же код, что выдаёт ссылку пользователю. Проверка,
собирающая URL самостоятельно, доказывает только саму себя: именно так прод
полгода раздавал `/user/<id>` → 404 при живой панели на `/sub/`.

Выход: 0 — все ссылки отвечают ожидаемым статусом; 1 — есть провалы.
vpn_id в выводе маскируется: логи CI хранятся дольше, чем живут ключи.
"""

import asyncio
import sys

import aiohttp
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.services.vpn import VPNService
from app.config import load_config
from app.db.models import User

OK_STATUSES = {200}
TIMEOUT_SEC = 10


def mask(vpn_id: str) -> str:
    return f"{vpn_id[:4]}…{vpn_id[-4:]}" if len(vpn_id) > 8 else "…"


async def main() -> int:
    config = load_config()
    engine = create_async_engine(config.database.url())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    service = VPNService(config=config, session=factory, server_pool_service=None)

    async with factory() as session:
        users = (await session.execute(select(User).where(User.server_id.is_not(None)))).scalars()
        users = list(users)

    if not users:
        print("SKIP: ни один пользователь не привязан к серверу")
        await engine.dispose()
        return 0

    failures = 0

    async with aiohttp.ClientSession() as http:
        for user in users:
            key = await service.get_key(user)

            if not key:
                print(f"FAIL tg_id={user.tg_id}: get_key вернул None")
                failures += 1
                continue

            shown = key.replace(user.vpn_id, mask(user.vpn_id))

            try:
                async with http.get(key, timeout=TIMEOUT_SEC) as response:
                    status = response.status
                    body = await response.read()
            except Exception as exception:
                print(f"FAIL tg_id={user.tg_id}: {shown} -> {type(exception).__name__}")
                failures += 1
                continue

            if status not in OK_STATUSES:
                print(f"FAIL tg_id={user.tg_id}: {shown} -> HTTP {status}")
                failures += 1
            elif not body:
                # 200 с пустым телом = подписка есть, конфигов в ней нет.
                print(f"FAIL tg_id={user.tg_id}: {shown} -> HTTP 200, пустое тело")
                failures += 1
            else:
                print(f"OK   tg_id={user.tg_id}: {shown} -> HTTP {status}, {len(body)} байт")

    await engine.dispose()
    print(f"\nПроверено: {len(users)}, провалов: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
