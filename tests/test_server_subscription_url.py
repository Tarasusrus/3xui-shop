"""Тесты шага sub-ссылки в админке (3xui-shop-76).

Инвариант: формат ссылки задаётся на сервере, а не в env. Админ либо принимает
подхваченный из панели `subURI`, либо вводит свой; мусор не сохраняется.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import app.bot.routers.admin_tools.server_handler as sh


def _state(data: dict):
    state = MagicMock()
    state.get_data = AsyncMock(return_value=data)
    state.set_state = AsyncMock()
    state.update_data = AsyncMock()
    return state


def _services():
    services = MagicMock()
    services.notification.notify_by_message = AsyncMock()
    services.notification.show_popup = AsyncMock()
    services.server_pool.fetch_subscription_url = AsyncMock(return_value=None)
    services.server_pool.sync_servers = AsyncMock()
    return services


@pytest.fixture(autouse=True)
def _no_i18n(monkeypatch):
    monkeypatch.setattr(sh, "_", lambda s: s)
    monkeypatch.setattr(sh, "show_add_server", AsyncMock())


@pytest.mark.asyncio
async def test_detected_value_accepted_by_dash(monkeypatch):
    detected = "https://vpn.example.org:2096/sub/"
    state = _state({sh.SERVER_SUBSCRIPTION_URL_KEY: detected})
    services = _services()
    message = MagicMock(text=sh.KEEP_DETECTED_VALUE)

    await sh.message_subscription_url(
        message=message, user=SimpleNamespace(tg_id=1), state=state, services=services
    )

    state.update_data.assert_awaited_once_with({sh.SERVER_SUBSCRIPTION_URL_KEY: detected})
    state.set_state.assert_awaited_once_with(sh.AddServerStates.max_clients)


@pytest.mark.asyncio
async def test_manual_value_overrides_detected_and_is_normalized():
    state = _state({sh.SERVER_SUBSCRIPTION_URL_KEY: "https://detected:2096/sub/"})
    services = _services()
    message = MagicMock(text="  https://vpn.example.org:2096/sub  ")

    await sh.message_subscription_url(
        message=message, user=SimpleNamespace(tg_id=1), state=state, services=services
    )

    state.update_data.assert_awaited_once_with(
        {sh.SERVER_SUBSCRIPTION_URL_KEY: "https://vpn.example.org:2096/sub/"}
    )


@pytest.mark.asyncio
async def test_relative_url_rejected_and_step_not_advanced():
    state = _state({sh.SERVER_SUBSCRIPTION_URL_KEY: None})
    services = _services()
    message = MagicMock(text="vpn.example.org:2096/sub/")

    await sh.message_subscription_url(
        message=message, user=SimpleNamespace(tg_id=1), state=state, services=services
    )

    state.set_state.assert_not_awaited()
    state.update_data.assert_not_awaited()
    assert services.notification.notify_by_message.await_args.kwargs["text"] == (
        "server_management:ntf:invalid_subscription_url"
    )


@pytest.mark.asyncio
async def test_dash_without_detected_value_is_rejected():
    state = _state({sh.SERVER_SUBSCRIPTION_URL_KEY: None})
    services = _services()
    message = MagicMock(text=sh.KEEP_DETECTED_VALUE)

    await sh.message_subscription_url(
        message=message, user=SimpleNamespace(tg_id=1), state=state, services=services
    )

    state.set_state.assert_not_awaited()
    assert services.notification.notify_by_message.await_args.kwargs["text"] == (
        "server_management:ntf:no_detected_subscription_url"
    )


@pytest.mark.asyncio
async def test_host_step_asks_panel_for_sub_uri(monkeypatch):
    monkeypatch.setattr(sh, "is_valid_host", lambda host: True)
    state = _state({})
    services = _services()
    services.server_pool.fetch_subscription_url = AsyncMock(
        return_value="https://vpn.example.org:2096/sub/"
    )
    message = MagicMock(text="https://172.86.123.156:37521/xr4admin")

    await sh.message_host(
        message=message, user=SimpleNamespace(tg_id=1), state=state, services=services
    )

    services.server_pool.fetch_subscription_url.assert_awaited_once_with(
        "https://172.86.123.156:37521/xr4admin"
    )
    assert state.update_data.await_args.args[0][sh.SERVER_SUBSCRIPTION_URL_KEY] == (
        "https://vpn.example.org:2096/sub/"
    )
    state.set_state.assert_awaited_once_with(sh.AddServerStates.subscription_url)


@pytest.mark.asyncio
async def test_existing_server_updated_in_place(monkeypatch):
    update_mock = AsyncMock(return_value=SimpleNamespace(name="Dallas"))
    monkeypatch.setattr(sh.Server, "update", update_mock)
    state = _state({sh.SERVER_NAME_KEY: "Dallas", sh.SERVER_SUBSCRIPTION_URL_KEY: None})
    services = _services()
    message = MagicMock(text="https://vpn.example.org:2096/sub/")

    await sh.message_edit_server_subscription(
        message=message,
        user=SimpleNamespace(tg_id=1),
        session=MagicMock(),
        state=state,
        services=services,
    )

    assert update_mock.await_args.kwargs["name"] == "Dallas"
    assert update_mock.await_args.kwargs["subscription_url"] == (
        "https://vpn.example.org:2096/sub/"
    )
