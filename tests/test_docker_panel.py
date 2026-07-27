"""E2E против НАСТОЯЩЕЙ панели 3x-ui (3xui-shop-84).

Юнит-тесты с замоканной сессией не видят дрейф py3xui и панели: переезд
эндпоинта, смену метода, ужесточение типов. Здесь всё это ловится живым вызовом.

Запуск:
    docker compose -f docker-compose.test.yml up -d
    python scripts/seed_test_panel.py
    pytest -m docker

Без поднятой панели тесты пропускаются.
"""

import socket
from types import SimpleNamespace

import aiohttp
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.services.server_pool import ServerPoolService
from app.bot.services.vpn import VPNService
from app.db.models import Base, Server, User

PANEL_HOST = "http://127.0.0.1:37522"
PANEL_USER = "admin"
PANEL_PASSWORD = "admin"
SEED_SUB_ID = "seedsubid00000001"
SUB_PUBLIC = "http://127.0.0.1:2097/sub/"


def _panel_is_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 37522), timeout=2):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not _panel_is_up(), reason="тестовая панель не поднята"),
]


def _config() -> SimpleNamespace:
    return SimpleNamespace(
        xui=SimpleNamespace(
            USERNAME=PANEL_USER,
            PASSWORD=PANEL_PASSWORD,
            TOKEN=None,
            SUBSCRIPTION_PORT=2097,
            SUBSCRIPTION_PATH="/sub/",
        )
    )


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
async def test_panel_reports_its_subscription_uri(session_factory):
    """Автоподхват subURI работает против живой панели, а не против мока."""
    pool = ServerPoolService(config=_config(), session=session_factory)

    detected = await pool.fetch_subscription_url(PANEL_HOST)

    assert detected == SUB_PUBLIC


@pytest.mark.asyncio
async def test_get_key_link_is_served_by_the_panel(session_factory):
    """Полный путь: значение сервера -> get_key -> реальный HTTP-ответ панели."""
    pool = ServerPoolService(config=_config(), session=session_factory)
    detected = await pool.fetch_subscription_url(PANEL_HOST)

    async with session_factory() as session:
        session.add(
            Server(name="test", host=PANEL_HOST, subscription_url=detected, max_clients=10)
        )
        await session.commit()
        user = User(tg_id=777, vpn_id=SEED_SUB_ID, first_name="Seed", server_id=1)
        session.add(user)
        await session.commit()

    service = VPNService(config=_config(), session=session_factory, server_pool_service=pool)
    key = await service.get_key(user)

    assert key == f"{SUB_PUBLIC}{SEED_SUB_ID}"

    async with aiohttp.ClientSession() as http, http.get(key) as response:
        body = await response.read()

    assert response.status == 200
    assert body, "панель отдала пустую подписку"


@pytest.mark.asyncio
async def test_py3xui_still_lists_inbounds(session_factory):
    """Сторож дрейфа py3xui: смена сигнатуры/переезд символа падает здесь."""
    pool = ServerPoolService(config=_config(), session=session_factory)
    api = pool._build_api(host=PANEL_HOST, name="test")
    await api.login()

    inbounds = await api.inbound.get_list()

    assert any(inbound.port == 8443 for inbound in inbounds), "seed-инбаунд не найден"
