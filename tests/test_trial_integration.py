"""Бизнес-логика триала на реальной БД (3xui-shop-63.5, строки 2.1–2.5 матрицы).

До этого триал был покрыт только через хендлер с замоканным сервисом — то есть
проверялось, что кнопка нажимается, а не что дни начисляются один раз. Здесь
настоящие `SubscriptionService` + `User` + sqlite, замокан только 3x-ui.

Ключевой инвариант (регресс 3xui-shop-57): между `is_trial_available()` и
`update_trial_status()` есть окно TOCTOU. Два одновременных `/start` проходят
проверку оба, и без условного UPDATE оба начисляют дни.
"""

import asyncio

import pytest

from app.bot.services.subscription import SubscriptionService
from app.db.models import User


@pytest.fixture
def subscription_service(config, session_factory, vpn_service) -> SubscriptionService:
    return SubscriptionService(
        config=config,
        session_factory=session_factory,
        vpn_service=vpn_service,
    )


# --------------------------------------------------------- 2.2 обычный триал


@pytest.mark.asyncio
async def test_trial_is_granted_once(subscription_service, user, session_factory):
    assert await subscription_service.gift_trial(user) is True

    async with session_factory() as session:
        stored = await User.get(session=session, tg_id=user.tg_id)

    assert stored.is_trial_used is True


@pytest.mark.asyncio
async def test_second_attempt_is_rejected(subscription_service, user, session_factory):
    await subscription_service.gift_trial(user)

    async with session_factory() as session:
        refreshed = await User.get(session=session, tg_id=user.tg_id)

    assert await subscription_service.gift_trial(refreshed) is False


@pytest.mark.asyncio
async def test_trial_unavailable_when_disabled(subscription_service, user, config):
    config.shop.TRIAL_ENABLED = False

    assert await subscription_service.is_trial_available(user) is False
    assert await subscription_service.gift_trial(user) is False


@pytest.mark.asyncio
async def test_trial_unavailable_for_user_with_server(subscription_service, make_user, server):
    """Уже есть подписка — триал не положен."""
    user = await make_user(tg_id=2000, server_id=server.id)

    assert await subscription_service.is_trial_available(user) is False


# ------------------------------------------------- 2.3 гонка (регресс 57)


@pytest.mark.asyncio
async def test_concurrent_grants_give_exactly_one_trial(
    subscription_service, user, session_factory, vpn_service
):
    """Два одновременных `/start` — триал ровно один.

    Оба вызова проходят is_trial_available() до того, как любой из них успевает
    записать флаг: это и есть TOCTOU-окно. Защищает условный UPDATE
    (WHERE is_trial_used=False) — rowcount=1 достаётся ровно одному.
    """
    calls: list[int] = []
    original = vpn_service.process_bonus_days

    async def counting(*args, **kwargs):
        calls.append(1)
        return await original(*args, **kwargs)

    vpn_service.process_bonus_days = counting

    results = await asyncio.gather(
        subscription_service.gift_trial(user),
        subscription_service.gift_trial(user),
    )

    assert sum(results) == 1, f"триал выдан {sum(results)} раз(а) вместо одного"
    assert len(calls) == 1, "дни начислены дважды — гонка не закрыта"

    async with session_factory() as session:
        stored = await User.get(session=session, tg_id=user.tg_id)
    assert stored.is_trial_used is True


@pytest.mark.asyncio
async def test_five_concurrent_grants_still_give_one(subscription_service, user):
    """Больше параллельных попыток — вывод не меняется."""
    results = await asyncio.gather(*(subscription_service.gift_trial(user) for _ in range(5)))

    assert sum(results) == 1


# --------------------------------------- 2.5 деградация: 3x-ui недоступен


@pytest.mark.asyncio
async def test_flag_is_released_when_provisioning_fails(
    config, session_factory, dead_server_pool, user
):
    """Панель упала — флаг триала не должен сгореть впустую.

    Иначе пользователь теряет право на триал, ничего не получив: дни не
    начислены, а повторная попытка отклоняется.
    """
    from app.bot.services.vpn import VPNService

    service = SubscriptionService(
        config=config,
        session_factory=session_factory,
        vpn_service=VPNService(
            config=config, session=session_factory, server_pool_service=dead_server_pool
        ),
    )

    assert await service.gift_trial(user) is False

    async with session_factory() as session:
        stored = await User.get(session=session, tg_id=user.tg_id)

    assert stored.is_trial_used is False, "право на триал сгорело при недоступной панели"
    assert await service.is_trial_available(stored) is True
