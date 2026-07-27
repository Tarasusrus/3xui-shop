"""Смоук харнесса (3xui-shop-63.3).

Проверяет, что фикстуры дают рабочую связку «БД + сервис + замоканная панель»:
на этом стоят все тесты матрицы, и если харнесс молча деградирует (например,
сервис получает пустую БД), тесты поверх станут зелёными ни о чём.
"""

import pytest

from app.bot.utils.constants import TransactionStatus
from app.db.models import Transaction, User

from .conftest import SUBSCRIPTION_BASE


@pytest.mark.asyncio
async def test_db_schema_is_created(session_factory):
    async with session_factory() as session:
        assert await User.get(session=session, tg_id=999) is None


@pytest.mark.asyncio
async def test_user_fixture_is_persisted(user, session_factory):
    async with session_factory() as session:
        stored = await User.get(session=session, tg_id=user.tg_id)

    assert stored is not None
    assert stored.vpn_id == user.vpn_id
    assert stored.is_trial_used is False


@pytest.mark.asyncio
async def test_make_user_creates_distinct_users(make_user, session_factory):
    first = await make_user(tg_id=1, vpn_id="vpn-1")
    second = await make_user(tg_id=2, vpn_id="vpn-2")

    async with session_factory() as session:
        assert await User.get(session=session, tg_id=first.tg_id) is not None
        assert await User.get(session=session, tg_id=second.tg_id) is not None


@pytest.mark.asyncio
async def test_transaction_fixture_defaults_to_pending(make_transaction, user, session_factory):
    transaction = await make_transaction(tg_id=user.tg_id)

    async with session_factory() as session:
        stored = await Transaction.get_by_id(session=session, payment_id=transaction.payment_id)

    assert stored.status == TransactionStatus.PENDING
    assert stored.activation_applied is False


@pytest.mark.asyncio
async def test_vpn_service_reads_db_and_panel(vpn_service, make_user, server):
    """Сервис ходит в тестовую БД и в замоканную панель, а не мимо них."""
    user = await make_user(tg_id=1000, server_id=server.id)

    key = await vpn_service.get_key(user)
    client_data = await vpn_service.get_client_data(user)

    assert key == f"{SUBSCRIPTION_BASE}{user.vpn_id}"
    assert client_data is not None
    # expiry_time — форматированная строка; сырое значение в _expiry_time (мс).
    assert client_data._expiry_time > 0
    assert client_data.has_subscription_expired is False


@pytest.mark.asyncio
async def test_dead_pool_degrades_without_exception(config, session_factory, dead_server_pool):
    """Панель недоступна — сервис возвращает None, а не падает."""
    from app.bot.services.vpn import VPNService

    service = VPNService(
        config=config, session=session_factory, server_pool_service=dead_server_pool
    )
    async with session_factory() as session:
        session.add(User(tg_id=1, vpn_id="vpn-dead", first_name="T"))
        await session.commit()
        user = await User.get(session=session, tg_id=1)

    assert await service.get_client_data(user) is None
    assert await service.get_key(user) is None
