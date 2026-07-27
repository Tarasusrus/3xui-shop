"""Общий харнесс интеграционных тестов (3xui-shop-63.3).

Существующие тесты либо чистый hypothesis над копией логики, либо моки на уровне
хендлера. Ни то, ни другое не трогает БД и сервисы, поэтому бизнес-логику —
«триал выдан один раз», «дни не начислены дважды» — проверить было нечем.

Здесь: настоящая схема в sqlite in-memory, настоящие модели и сервисы, а
замокан только внешний мир (3x-ui и Crypto Pay). Всё, что фикстура отдаёт,
собрано из продового кода — тест, который сам себе строит объекты, проверяет
только себя.
"""

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import pytest_asyncio
from aiogram.utils.i18n import I18n
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.utils.constants import TransactionStatus
from app.db.models import Base, Server, Transaction, User

PANEL_HOST = "https://panel.test:37521/xr4admin"
SUBSCRIPTION_BASE = "https://vpn.test:2096/sub/"


@pytest.fixture(autouse=True)
def i18n():
    """Реальные локали проекта: без контекста i18n любой gettext падает LookupError.

    autouse, потому что форматтеры зовут `_()` глубоко внутри сервисов — без
    этого интеграционный тест валится не по своей причине.
    """
    instance = I18n(path=Path("app/locales"), default_locale="ru", domain="bot")
    I18n.set_current(instance)
    return instance


# --------------------------------------------------------------------------- БД


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    """Фабрика сессий — сервисы принимают именно её, а не сессию."""
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as session:
        yield session


# ----------------------------------------------------------------------- Данные


@pytest_asyncio.fixture
async def server(session_factory) -> Server:
    """Сервер с заполненным subscription_url — как после 3xui-shop-77."""
    async with session_factory() as session:
        server = Server(
            name="test-server",
            host=PANEL_HOST,
            subscription_url=SUBSCRIPTION_BASE,
            max_clients=100,
            online=True,
        )
        session.add(server)
        await session.commit()
        await session.refresh(server)
        return server


@pytest_asyncio.fixture
async def make_user(session_factory):
    """Фабрика пользователей: `await make_user(tg_id=1, server_id=...)`."""

    async def _make(**kwargs) -> User:
        payload = {
            "tg_id": kwargs.pop("tg_id", 1000),
            "vpn_id": kwargs.pop("vpn_id", str(uuid4())),
            "first_name": kwargs.pop("first_name", "Test"),
            "language_code": kwargs.pop("language_code", "ru"),
        }
        payload.update(kwargs)

        async with session_factory() as session:
            user = User(**payload)
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user

    return _make


@pytest_asyncio.fixture
async def user(make_user) -> User:
    return await make_user()


@pytest_asyncio.fixture
async def make_transaction(session_factory):
    """Фабрика транзакций. По умолчанию — PENDING с живым TTL."""

    async def _make(**kwargs) -> Transaction:
        payload = {
            "tg_id": kwargs.pop("tg_id", 1000),
            "payment_id": kwargs.pop("payment_id", f"cryptopay_{uuid4().hex[:12]}"),
            "subscription": kwargs.pop("subscription", "1:30:100"),
            "status": kwargs.pop("status", TransactionStatus.PENDING),
            "payment_type": kwargs.pop("payment_type", "cryptopay"),
            "expires_at": kwargs.pop("expires_at", datetime.utcnow() + timedelta(days=1)),
        }
        payload.update(kwargs)

        async with session_factory() as session:
            transaction = Transaction(**payload)
            session.add(transaction)
            await session.commit()
            await session.refresh(transaction)
            return transaction

    return _make


# --------------------------------------------------------------------- Конфиг


@pytest.fixture
def config():
    """Изолированный конфиг: тесты не должны зависеть от .env машины."""
    return SimpleNamespace(
        bot=SimpleNamespace(
            DEV_ID=1,
            SUPPORT_ID=2,
            ADMINS=[1],
            DOMAIN=None,
            POLLING=True,
        ),
        xui=SimpleNamespace(
            USERNAME="test",
            PASSWORD="test",
            TOKEN=None,
            SUBSCRIPTION_PORT=2096,
            SUBSCRIPTION_PATH="/sub/",
        ),
        shop=SimpleNamespace(
            CURRENCY="RUB",
            TRIAL_ENABLED=True,
            TRIAL_PERIOD=3,
            REFERRED_TRIAL_ENABLED=False,
            REFERRED_TRIAL_PERIOD=7,
            REFERRER_REWARD_ENABLED=True,
            REFERRER_LEVEL_ONE_PERIOD=30,
            REFERRER_MIN_SUBSCRIPTION_DAYS=30,
            BONUS_DEVICES_COUNT=0,
            ONBOARDING_BONUS_DAYS=4,
            PAYMENT_CRYPTOPAY_ENABLED=True,
            CRYPTOPAY_TOKEN="test-token",
            CRYPTOPAY_TESTNET=True,
        ),
    )


# ------------------------------------------------------------- Внешний мир


@pytest.fixture
def xui_client():
    """Клиент 3x-ui в терминах py3xui: то, что панель вернула бы для email."""

    def _make(*, limit_ip: int = 1, expiry_days: int = 30, total: int = 0) -> MagicMock:
        expiry_ms = int((datetime.utcnow() + timedelta(days=expiry_days)).timestamp() * 1000)
        return MagicMock(
            email="1000",
            id=str(uuid4()),
            enable=True,
            limit_ip=limit_ip,
            expiry_time=expiry_ms,
            total=total,
            up=0,
            down=0,
        )

    return _make


@pytest.fixture
def server_pool(server, xui_client):
    """Пул с одним живым сервером. Панель отвечает, клиент существует."""
    api = MagicMock()
    api.login = AsyncMock()
    api.client.get_by_email = AsyncMock(return_value=xui_client())
    api.client.add = AsyncMock()
    api.client.update = AsyncMock()

    inbound = MagicMock()
    inbound.settings.clients = [xui_client()]
    api.inbound.get_list = AsyncMock(return_value=[inbound])

    pool = MagicMock()
    pool.api = api
    pool.get_connection = AsyncMock(return_value=SimpleNamespace(server=server, api=api))
    pool.assign_server_to_user = AsyncMock(return_value=True)
    pool.get_inbound_id = AsyncMock(return_value=1)
    pool.sync_servers = AsyncMock()
    pool.probe_connection = AsyncMock(return_value=True)
    pool.fetch_subscription_url = AsyncMock(return_value=SUBSCRIPTION_BASE)
    return pool


@pytest.fixture
def dead_server_pool():
    """Панель недоступна: соединения нет, сервер не назначается.

    Отдельная фикстура, потому что деградация — половина строк матрицы
    (docs/sdd/test_matrix.md), и «3x-ui упал» обязано быть так же легко
    воспроизводимо, как счастливый путь.
    """
    pool = MagicMock()
    pool.get_connection = AsyncMock(return_value=None)
    pool.assign_server_to_user = AsyncMock(return_value=False)
    pool.sync_servers = AsyncMock()
    return pool


@pytest.fixture
def cryptopay_api():
    """Crypto Pay: создание инвойса и опрос статуса."""
    api = MagicMock()
    api.create_invoice = AsyncMock(
        return_value=SimpleNamespace(invoice_id=42, pay_url="https://t.me/CryptoBot?start=x")
    )
    api.get_invoices = AsyncMock(return_value=[])
    return api


@pytest.fixture
def notification():
    notification = MagicMock()
    notification.notify_by_message = AsyncMock()
    notification.notify_developer = AsyncMock()
    notification.show_popup = AsyncMock()
    return notification


@pytest.fixture
def vpn_service(config, session_factory, server_pool):
    """Настоящий VPNService поверх тестовой БД и замоканной панели."""
    from app.bot.services.vpn import VPNService

    return VPNService(
        config=config,
        session=session_factory,
        server_pool_service=server_pool,
    )
