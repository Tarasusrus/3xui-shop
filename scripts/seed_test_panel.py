"""Готовит тестовую панель 3x-ui из docker-compose.test.yml к прогону `pytest -m docker`.

Делает то же, что админ руками: логинится дефолтными кредами, включает
подписку с известным subURI и заводит inbound с клиентом, у которого есть subId.
После этого sub-эндпоинт отдаёт реальный конфиг, и тест проверяет полный путь
«код бота → py3xui → панель → ссылка».
"""

import asyncio
import sys

import aiohttp
from py3xui import AsyncApi, Client, Inbound
from py3xui.inbound import Settings, Sniffing, StreamSettings

PANEL = "http://127.0.0.1:37522"
SUB_PUBLIC = "http://127.0.0.1:2097/sub/"
USERNAME = "admin"
PASSWORD = "admin"
INBOUND_PORT = 8443
CLIENT_SUB_ID = "seedsubid00000001"
CLIENT_UUID = "11111111-2222-3333-4444-555555555555"
CLIENT_EMAIL = "seed-client"


async def authorized_api() -> AsyncApi:
    api = AsyncApi(PANEL, USERNAME, PASSWORD, use_tls_verify=False)
    await api.login()
    return api


def raw_session(api: AsyncApi) -> aiohttp.ClientSession:
    """Сессия для эндпоинтов, которых нет в py3xui: голый /login отдаёт 403 без CSRF."""
    inbound = api.inbound
    return aiohttp.ClientSession(
        cookies={inbound.cookie_name: inbound.session},
        headers=inbound._generate_headers({}),
    )


SETTINGS_PATHS = ("/panel/api/setting/all", "/panel/setting/all")
UPDATE_PATHS = ("/panel/api/setting/update", "/panel/setting/update")
INBOUND_ADD_PATHS = ("/panel/api/inbounds/add",)
INBOUND_LIST_PATHS = ("/panel/api/inbounds/list",)


async def post_first(session: aiohttp.ClientSession, paths, **kwargs) -> dict:
    """Первый эндпоинт, ответивший 200: пути переезжали между версиями панели."""
    for path in paths:
        async with session.post(f"{PANEL}{path}", **kwargs) as response:
            if response.status == 200:
                return await response.json()

    raise SystemExit(f"none of {paths} answered 200")


async def settings(session: aiohttp.ClientSession) -> dict:
    return (await post_first(session, SETTINGS_PATHS))["obj"]


async def enable_subscription(session: aiohttp.ClientSession) -> None:
    current = await settings(session)
    current.update({"subEnable": True, "subURI": SUB_PUBLIC, "subPath": "/sub/"})

    payload = await post_first(session, UPDATE_PATHS, data=current)

    if not payload.get("success"):
        raise SystemExit(f"setting update failed: {payload}")


async def create_inbound(api: AsyncApi) -> None:
    existing = await api.inbound.get_list()

    if any(inbound.port == INBOUND_PORT for inbound in existing):
        return

    # tg_id обязателен числом: панель 3.5.0 отвергает пустую строку, которую
    # py3xui 0.6 ставит по умолчанию ("cannot unmarshal string into ... int64").
    client = Client(
        tg_id=0,
        id=CLIENT_UUID,
        email=CLIENT_EMAIL,
        enable=True,
        limit_ip=5,
        total_gb=0,
        expiry_time=0,
        sub_id=CLIENT_SUB_ID,
        flow="",
    )
    inbound = Inbound(
        enable=True,
        port=INBOUND_PORT,
        protocol="vless",
        remark="seed",
        settings=Settings(clients=[client], decryption="none", fallbacks=[]),
        stream_settings=StreamSettings(security="none", network="tcp"),
        sniffing=Sniffing(enabled=False, dest_override=[]),
    )
    await api.inbound.add(inbound)


async def main() -> int:
    api = await authorized_api()
    await create_inbound(api)

    async with raw_session(api) as session:
        await enable_subscription(session)
        result = await settings(session)

    print(f"subURI={result.get('subURI')} subPath={result.get('subPath')}")
    print(f"sub link: {SUB_PUBLIC}{CLIENT_SUB_ID}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
