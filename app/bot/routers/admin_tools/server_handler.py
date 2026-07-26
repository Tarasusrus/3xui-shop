import logging

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters import IsDev
from app.bot.models import ServicesContainer
from app.bot.routers.misc.keyboard import back_keyboard
from app.bot.utils.constants import (
    MAIN_MESSAGE_ID_KEY,
    SERVER_HOST_KEY,
    SERVER_MAX_CLIENTS_KEY,
    SERVER_NAME_KEY,
    SERVER_SUBSCRIPTION_URL_KEY,
)
from app.bot.utils.navigation import NavAdminTools
from app.bot.utils.network import ping_url, probe_subscription_url
from app.bot.utils.subscription_link import (
    SubscriptionUrlError,
    normalize_subscription_base,
)
from app.bot.utils.validation import is_valid_client_count, is_valid_host
from app.db.models import Server, User

from .keyboard import confirm_add_server_keyboard, server_keyboard, servers_keyboard

logger = logging.getLogger(__name__)
router = Router(name=__name__)


class AddServerStates(StatesGroup):
    name = State()
    host = State()
    subscription_url = State()
    max_clients = State()
    confirmation = State()


class EditServerStates(StatesGroup):
    subscription_url = State()


# Значение, которым админ подтверждает подхваченный из панели subURI.
KEEP_DETECTED_VALUE = "-"


@router.callback_query(F.data == NavAdminTools.SERVER_MANAGEMENT, IsDev())
async def callback_server_management(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    logger.info(f"Dev {user.tg_id} opened servers.")
    await state.set_state(None)
    text = _("server_management:message:main")
    servers = await Server.get_all(session)
    # for server in servers:
    #     ping = await ping_url(server.host)
    #     online = True if ping else False
    #     if online != server.online:
    #         await Server.update(session=session, name=server.name, online=online)

    if not servers:
        text += _("server_management:message:empty")

    await callback.message.edit_text(text=text, reply_markup=servers_keyboard(servers))


@router.callback_query(F.data == NavAdminTools.SYNC_SERVERS, IsDev())
async def callback_sync_servers(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    logger.info(f"Dev {user.tg_id} sync servers.")
    await services.server_pool.sync_servers()

    try:
        await callback_server_management(
            callback=callback, user=user, session=session, state=state
        )
    except Exception:
        pass

    await services.notification.show_popup(
        callback=callback,
        text=_("server_management:popup:synced"),
    )


# region Add Server
async def show_add_server(message: Message, state: FSMContext) -> None:
    current_state = await state.get_state()
    data = await state.get_data()
    main_message_id = data.get(MAIN_MESSAGE_ID_KEY)

    text = _("server_management:message:add")
    name = _("server_management:message:name").format(server_name=data.get(SERVER_NAME_KEY))
    host = _("server_management:message:host").format(server_host=data.get(SERVER_HOST_KEY))
    max_clients = _("server_management:message:max_clients").format(
        server_max_clients=data.get(SERVER_MAX_CLIENTS_KEY)
    )
    subscription_url = _("server_management:message:subscription_url").format(
        server_subscription_url=data.get(SERVER_SUBSCRIPTION_URL_KEY) or "—"
    )
    reply_markup = back_keyboard(NavAdminTools.ADD_SERVER_BACK)

    match current_state:
        case AddServerStates.name:
            text += _("server_management:message:enter_name")
            reply_markup = back_keyboard(NavAdminTools.SERVER_MANAGEMENT)
        case AddServerStates.host:
            text += name + "\n"
            text += _("server_management:message:enter_host")
        case AddServerStates.subscription_url:
            text += name + host + "\n"
            text += _("server_management:message:enter_subscription_url").format(
                detected=data.get(SERVER_SUBSCRIPTION_URL_KEY) or "—",
                keep=KEEP_DETECTED_VALUE,
            )
        case AddServerStates.max_clients:
            text += name + host + subscription_url + "\n"
            text += _("server_management:message:enter_max_clients")
        case AddServerStates.confirmation:
            text += name + host + subscription_url + max_clients + "\n"
            text += _("server_management:message:confirm")
            reply_markup = confirm_add_server_keyboard()

    await message.bot.edit_message_text(
        text=text,
        chat_id=message.chat.id,
        message_id=main_message_id,
        reply_markup=reply_markup,
    )


@router.callback_query(StateFilter("*"), F.data == NavAdminTools.ADD_SERVER_BACK, IsDev())
async def callback_add_server_back(callback: CallbackQuery, state: FSMContext) -> None:
    current_state = await state.get_state()

    match current_state:
        case AddServerStates.host:
            await state.set_state(AddServerStates.name)
        case AddServerStates.subscription_url:
            await state.set_state(AddServerStates.host)
        case AddServerStates.max_clients:
            await state.set_state(AddServerStates.subscription_url)
        case AddServerStates.confirmation:
            await state.set_state(AddServerStates.max_clients)

    await show_add_server(message=callback.message, state=state)


@router.callback_query(F.data == NavAdminTools.ADD_SERVER, IsDev())
async def callback_add_server(callback: CallbackQuery, user: User, state: FSMContext) -> None:
    logger.info(f"Dev {user.tg_id} started adding server.")
    await state.set_state(AddServerStates.name)
    await show_add_server(message=callback.message, state=state)


@router.message(AddServerStates.name, IsDev())
async def message_name(
    message: Message,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    server_name = message.text.strip()
    logger.info(f"Dev {user.tg_id} entered server name: {server_name}")
    existing_server = await Server.get_by_name(session=session, name=server_name)

    if not existing_server:
        await state.set_state(AddServerStates.host)
        await state.update_data({SERVER_NAME_KEY: server_name})
        await show_add_server(message=message, state=state)
    else:
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:name_exists"),
            duration=5,
        )


@router.message(AddServerStates.host, IsDev())
async def message_host(
    message: Message,
    user: User,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    server_host = message.text.strip()
    logger.info(f"Dev {user.tg_id} entered server host: {server_host}")

    if is_valid_host(server_host):
        # Панель знает свой формат ссылки (subURI) — спрашиваем её, чтобы админ
        # не вводил его вручную и не разошёлся с реальным subPath. 3xui-shop-74.
        detected = await services.server_pool.fetch_subscription_url(server_host)
        await state.set_state(AddServerStates.subscription_url)
        await state.update_data(
            {SERVER_HOST_KEY: server_host, SERVER_SUBSCRIPTION_URL_KEY: detected}
        )
        await show_add_server(message=message, state=state)
    else:
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:invalid_host"),
            duration=5,
        )


@router.message(AddServerStates.subscription_url, IsDev())
async def message_subscription_url(
    message: Message,
    user: User,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    entered = message.text.strip()
    data = await state.get_data()
    detected = data.get(SERVER_SUBSCRIPTION_URL_KEY)
    logger.info(f"Dev {user.tg_id} entered subscription url: {entered}")

    if entered == KEEP_DETECTED_VALUE:
        if not detected:
            await services.notification.notify_by_message(
                message=message,
                text=_("server_management:ntf:no_detected_subscription_url"),
                duration=5,
            )
            return
        subscription_url = detected
    else:
        subscription_url = entered

    try:
        subscription_url = normalize_subscription_base(subscription_url)
    except SubscriptionUrlError as exception:
        logger.warning(f"Rejected subscription url {subscription_url}: {exception}")
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:invalid_subscription_url"),
            duration=5,
        )
        return

    await state.set_state(AddServerStates.max_clients)
    await state.update_data({SERVER_SUBSCRIPTION_URL_KEY: subscription_url})
    await show_add_server(message=message, state=state)


@router.message(AddServerStates.max_clients, IsDev())
async def message_max_clients(
    message: Message,
    user: User,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    server_max_clients = message.text.strip()
    logger.info(f"Dev {user.tg_id} entered server max clients: {server_max_clients}")

    if is_valid_client_count(server_max_clients):
        await state.set_state(AddServerStates.confirmation)
        await state.update_data({SERVER_MAX_CLIENTS_KEY: server_max_clients})
        await show_add_server(message=message, state=state)
    else:
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:invalid_max_clients"),
            duration=5,
        )


async def _warn_if_subscription_url_unreachable(
    callback: CallbackQuery,
    services: ServicesContainer,
    subscription_url: str | None,
) -> None:
    """Дёргает sub-URL и предупреждает админа, если он не отвечает.

    Сохранение не блокирует: панель может отдавать не-200 на голый base без
    vpn_id. Цель — поймать неотвечающий хост сразу, а не по жалобе клиента.
    """
    if not subscription_url:
        return

    status = await probe_subscription_url(subscription_url)
    logger.info(f"Subscription url probe {subscription_url} -> {status}.")

    if status is None:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:subscription_url_unreachable"),
        )


@router.callback_query(AddServerStates.confirmation, IsDev())
async def callback_confirmation(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    logger.info(f"Dev {user.tg_id} confirmed adding server.")
    data = await state.get_data()

    # Probe login before saving: a syntactically valid but wrong host (bare
    # http://IP without the panel base-path, wrong scheme) passes is_valid_host
    # yet leaves the pool empty and breaks VPN delivery. See 3xui-shop-71 / -70.
    host = data.get(SERVER_HOST_KEY)
    if not await services.server_pool.probe_connection(host):
        logger.warning(f"Rejected server host {host}: 3x-ui login probe failed.")
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:host_unreachable"),
        )
        return

    server = await Server.create(
        session=session,
        name=data.get(SERVER_NAME_KEY),
        host=host,
        subscription_url=data.get(SERVER_SUBSCRIPTION_URL_KEY),
        max_clients=data.get(SERVER_MAX_CLIENTS_KEY),
        # online=online,
    )

    if server:
        await _warn_if_subscription_url_unreachable(
            callback=callback,
            services=services,
            subscription_url=data.get(SERVER_SUBSCRIPTION_URL_KEY),
        )
        await services.server_pool.sync_servers()
        await state.set_state(None)
        await callback_server_management(
            callback=callback, user=user, session=session, state=state
        )
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:added_success"),
        )

    else:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:add_failed"),
        )


# endregion


# region Server
@router.callback_query(F.data.startswith(NavAdminTools.SHOW_SERVER), IsDev())
async def callback_show_server(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
) -> None:
    server_name = callback.data.split("_")[2]
    logger.info(f"Dev {user.tg_id} open server {server_name}.")
    server = await Server.get_by_name(session=session, name=server_name)
    status = (
        _("server_management:message:status_online")
        if server.online
        else _("server_management:message:status_offline")
    )
    text = _("server_management:message:server_info").format(
        server_name=server.name,
        host=server.host,
        subscription_url=server.subscription_url or "—",
        status=status,
        clients=server.current_clients,
        max_clients=server.max_clients,
    )
    await callback.message.edit_text(
        text=text,
        reply_markup=server_keyboard(server_name),
    )


@router.callback_query(F.data.startswith(NavAdminTools.PING_SERVER), IsDev())
async def callback_ping_server(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    services: ServicesContainer,
) -> None:
    server_name = callback.data.split("_")[2]
    logger.info(f"Dev {user.tg_id} pinging server {server_name}.")
    server = await Server.get_by_name(session=session, name=server_name)
    ping = await ping_url(server.host)
    # online = True if ping else False
    # if online != server.online:
    #    await Server.update(session=session, name=server.name, online=online)
    if ping:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:ping").format(server_name=server_name, ping=ping),
        )
    else:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:ping_failed").format(server_name=server_name),
        )


@router.callback_query(F.data.startswith(NavAdminTools.EDIT_SERVER_SUBSCRIPTION), IsDev())
async def callback_edit_server_subscription(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    server_name = callback.data.split("_", 3)[3]
    logger.info(f"Dev {user.tg_id} edits subscription url of server {server_name}.")
    server = await Server.get_by_name(session=session, name=server_name)

    if not server:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:not_found"),
        )
        return

    detected = await services.server_pool.fetch_subscription_url(server.host)
    await state.set_state(EditServerStates.subscription_url)
    await state.update_data({SERVER_NAME_KEY: server_name, SERVER_SUBSCRIPTION_URL_KEY: detected})
    await callback.message.edit_text(
        text=_("server_management:message:edit_subscription_url").format(
            server_name=server_name,
            current=server.subscription_url or "—",
            detected=detected or "—",
            keep=KEEP_DETECTED_VALUE,
        ),
        reply_markup=back_keyboard(NavAdminTools.SERVER_MANAGEMENT),
    )


@router.message(EditServerStates.subscription_url, IsDev())
async def message_edit_server_subscription(
    message: Message,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    entered = message.text.strip()
    data = await state.get_data()
    server_name = data.get(SERVER_NAME_KEY)
    detected = data.get(SERVER_SUBSCRIPTION_URL_KEY)

    subscription_url = detected if entered == KEEP_DETECTED_VALUE else entered

    if not subscription_url:
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:no_detected_subscription_url"),
            duration=5,
        )
        return

    try:
        subscription_url = normalize_subscription_base(subscription_url)
    except SubscriptionUrlError as exception:
        logger.warning(f"Rejected subscription url {subscription_url}: {exception}")
        await services.notification.notify_by_message(
            message=message,
            text=_("server_management:ntf:invalid_subscription_url"),
            duration=5,
        )
        return

    updated = await Server.update(
        session=session,
        name=server_name,
        subscription_url=subscription_url,
    )
    await state.set_state(None)

    if updated:
        await services.server_pool.sync_servers()
        logger.info(f"Dev {user.tg_id} set subscription url {subscription_url} for {server_name}.")
        status = await probe_subscription_url(subscription_url)
        logger.info(f"Subscription url probe {subscription_url} -> {status}.")

    await services.notification.notify_by_message(
        message=message,
        text=(
            _("server_management:ntf:subscription_url_updated")
            if updated
            else _("server_management:ntf:subscription_url_update_failed")
        ),
        duration=5,
    )


@router.callback_query(F.data.startswith(NavAdminTools.DELETE_SERVER), IsDev())
async def callback_delete_server(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    services: ServicesContainer,
) -> None:
    server_name = callback.data.split("_")[2]
    logger.info(f"Dev {user.tg_id} open server {server_name}.")
    deleted = await Server.delete(session=session, name=server_name)
    await callback_server_management(callback=callback, user=user, session=session, state=state)

    if deleted:
        await services.server_pool.sync_servers()
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:deleted_success"),
        )
    else:
        await services.notification.show_popup(
            callback=callback,
            text=_("server_management:popup:delete_failed"),
        )


# endregion
