"""Интеграционный тест VPNService.get_key на реальной БД (3xui-shop-82).

Юнит-тесты билдера не видят, как ссылка собирается ИЗ данных: какое поле
сервера читается, что происходит при NULL. Здесь sqlite in-memory с настоящими
моделями — регресс «бот отдал ссылку не того формата» ловится целиком.
"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.services.vpn import VPNService
from app.db.models import Base, Server, User

PANEL_HOST = "https://172.86.123.156:37521/xr4admin"
VPN_ID = "ff380846-7175-40ed-9de3-f954562164ed"


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _config(port: int = 2096, path: str = "/user/"):
    return SimpleNamespace(xui=SimpleNamespace(SUBSCRIPTION_PORT=port, SUBSCRIPTION_PATH=path))


async def _seed(session_factory, *, subscription_url: str | None, server: bool = True) -> User:
    async with session_factory() as session:
        if server:
            session.add(
                Server(
                    name="Dallas",
                    host=PANEL_HOST,
                    subscription_url=subscription_url,
                    max_clients=200,
                )
            )
            await session.commit()

        user = User(tg_id=1, vpn_id=VPN_ID, first_name="Test", server_id=1 if server else None)
        session.add(user)
        await session.commit()
        return user


def _service(session_factory, config=None) -> VPNService:
    return VPNService(
        config=config or _config(),
        session=session_factory,
        server_pool_service=SimpleNamespace(),
    )


@pytest.mark.asyncio
async def test_server_subscription_url_is_used(session_factory):
    user = await _seed(session_factory, subscription_url="https://vpn.mcpgate.org:2096/sub/")

    # Конфиг намеренно врёт (/user/) — значение сервера обязано победить.
    key = await _service(session_factory, _config(path="/user/")).get_key(user)

    assert key == f"https://vpn.mcpgate.org:2096/sub/{VPN_ID}"


@pytest.mark.asyncio
async def test_fallback_to_env_when_column_empty(session_factory):
    user = await _seed(session_factory, subscription_url=None)

    key = await _service(session_factory, _config(path="/sub/")).get_key(user)

    # Legacy-путь: hostname панели + порт/путь из конфига, base-path панели отброшен.
    assert key == f"https://172.86.123.156:2096/sub/{VPN_ID}"


@pytest.mark.asyncio
async def test_no_server_gives_no_key(session_factory):
    user = await _seed(session_factory, subscription_url=None, server=False)

    assert await _service(session_factory).get_key(user) is None


@pytest.mark.asyncio
async def test_broken_stored_url_gives_no_key(session_factory):
    # Битое значение в БД не должно превратиться в битую ссылку у пользователя.
    user = await _seed(session_factory, subscription_url="vpn.mcpgate.org:2096/sub/")

    assert await _service(session_factory).get_key(user) is None
