import logging
from dataclasses import dataclass

import aiohttp
from py3xui import AsyncApi
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Config
from app.db.models import Server, User

logger = logging.getLogger(__name__)

# Эндпоинт настроек переезжал между версиями 3x-ui: 3.5.0 — /panel/api/setting/all,
# более старые (в т.ч. прод) — /panel/setting/all. Пробуем оба, порядок значения не имеет.
SETTINGS_PATHS = ("/panel/api/setting/all", "/panel/setting/all")


@dataclass
class Connection:
    server: Server
    api: AsyncApi


class ServerPoolService:
    def __init__(self, config: Config, session: async_sessionmaker) -> None:
        self.config = config
        self.session = session
        self._servers: dict[int, Connection] = {}
        logger.info("Server Pool Service initialized.")

    def _build_api(self, host: str, name: str) -> AsyncApi:
        return AsyncApi(
            host=host,
            username=self.config.xui.USERNAME,
            password=self.config.xui.PASSWORD,
            token=self.config.xui.TOKEN,
            # 3x-ui панель self-hosted на голом IP без валидного TLS-серта.
            # py3xui 0.6.0 включил use_tls_verify=True по умолчанию → login
            # падает (CERTIFICATE_VERIFY_FAILED) → пул пуст → VPN не выдаётся.
            # См. 3xui-shop-70.
            use_tls_verify=False,
            logger=logging.getLogger(f"xui_{name}"),
        )

    async def probe_connection(self, host: str) -> bool:
        """Проверяет, что по host реально логинится 3x-ui (схема + base-path).

        Ловит класс 3xui-shop-70: голый `http://IP:port` без `/xr4admin` или
        неверная схема → login падает (404 /csrf-token, SSL). Используется при
        добавлении сервера, чтобы не сохранить недоступный host → пустой пул.
        """
        try:
            await self._build_api(host=host, name="probe").login()
            return True
        except Exception as exception:
            logger.warning(f"Server host probe failed for {host}: {exception}")
            return False

    async def fetch_subscription_url(self, host: str) -> str | None:
        """Спрашивает у панели её собственный формат sub-ссылки (`subURI`).

        py3xui 0.6.0 своего API настроек не имеет, поэтому raw-запрос поверх её
        сессии: POST с cookie `3x-ui` и заголовком `X-CSRF-Token` (без токена
        панель отвечает 403, на GET — 404). См. spike 3xui-shop-74.

        Эндпоинт переехал между версиями панели: 3.5.0 отдаёт
        `/panel/api/setting/all`, версия на проде — `/panel/setting/all`.
        Поэтому пробуются оба (поймано контуром 3xui-shop-84).

        Возвращает `subURI` панели или None, если панель его не отдала —
        угадывать хост за неё нельзя, sub-домен с адресом панели не связан.
        """
        api = self._build_api(host=host, name="settings")

        try:
            await api.login()
            inbound = api.inbound
            cookies = {inbound.cookie_name: inbound.session}
            headers = inbound._generate_headers({})  # публичного API настроек нет

            async with aiohttp.ClientSession(cookies=cookies, headers=headers) as session:
                payload = None

                for path in SETTINGS_PATHS:
                    url = host.rstrip("/") + path
                    async with session.post(url, ssl=False) as response:
                        if response.status == 200:
                            payload = await response.json()
                            break
                        logger.debug(f"Panel settings {path}: HTTP {response.status}.")

                if payload is None:
                    logger.warning(f"Panel {host} did not answer on any settings endpoint.")
                    return None
        except Exception as exception:
            logger.warning(f"Failed to fetch panel settings from {host}: {exception}")
            return None

        sub_uri = (payload.get("obj") or {}).get("subURI") or ""

        if not sub_uri.strip():
            logger.info(f"Panel {host} has no subURI configured.")
            return None

        logger.info(f"Panel {host} reports subURI {sub_uri}.")
        return sub_uri.strip()

    async def _add_server(self, server: Server) -> None:
        if server.id not in self._servers:
            api = self._build_api(host=server.host, name=server.name)
            try:
                await api.login()
                server.online = True
                server_conn = Connection(server=server, api=api)
                self._servers[server.id] = server_conn
                logger.info(f"Server {server.name} ({server.host}) added to pool successfully.")
            except Exception as exception:
                server.online = False
                logger.error(f"Failed to add server {server.name} ({server.host}): {exception}")

            async with self.session() as session:
                await Server.update(session=session, name=server.name, online=server.online)

    def _remove_server(self, server: Server) -> None:
        if server.id in self._servers:
            try:
                del self._servers[server.id]
            except Exception as exception:
                logger.error(f"Failed to remove server {server.name}: {exception}")

    async def refresh_server(self, server: Server) -> None:
        if server.id in self._servers:
            self._remove_server(server)

        await self._add_server(server)
        logger.info(f"Server {server.name} reinitialized successfully.")

    async def get_inbound_id(self, api: AsyncApi) -> int | None:
        try:
            inbounds = await api.inbound.get_list()
        except Exception as exception:
            logger.error(f"Failed to fetch inbounds: {exception}")
            return None
        if not inbounds:
            logger.error("Inbound list is empty — cannot resolve inbound_id.")
            return None
        return inbounds[0].id

    async def get_connection(self, user: User) -> Connection | None:
        if not user.server_id:
            logger.debug(f"User {user.tg_id} not assigned to any server.")
            return None

        connection = self._servers.get(user.server_id)

        if not connection:
            available_servers = list(self._servers.keys())
            logger.critical(
                f"Server {user.server_id} not found in pool. "
                f"User assigned server: {user.server_id}, "
                f"Available servers in pool: {available_servers}"
            )

            async with self.session() as session:
                server = await Server.get_by_id(session=session, id=user.server_id)

            if server:
                logger.debug(f"Server {server.name} ({server.host}) found in database.")
                # TODO: Try to add server to pool
            else:
                logger.error(f"Server {user.server_id} not found in database.")

            return None

        async with self.session() as session:
            server = await Server.get_by_id(session=session, id=user.server_id)

        connection.server = server
        return connection

    async def sync_servers(self) -> None:
        async with self.session() as session:
            db_servers = await Server.get_all(session)

        if not db_servers and not self._servers:
            logger.warning("No servers found in the database.")
            return

        db_server_map = {server.id: server for server in db_servers}

        for server_id in list(self._servers.keys()):
            if server_id not in db_server_map:
                self._remove_server(self._servers[server_id].server)

        for server_id, conn in list(self._servers.items()):
            if db_server := db_server_map.get(server_id):
                conn.server = db_server
            await self.refresh_server(conn.server)

        for server in db_servers:
            if server.id not in self._servers:
                await self._add_server(server)

        logger.info(f"Sync complete. Currently active servers: {len(self._servers)}")

    async def assign_server_to_user(self, user: User) -> bool:
        server = await self.get_available_server()
        if not server:
            logger.error(f"Cannot assign server to user {user.tg_id}: no available servers.")
            return False
        async with self.session() as session:
            user.server_id = server.id
            await User.update(session=session, tg_id=user.tg_id, server_id=server.id)
        return True

    async def get_available_server(self) -> Server | None:
        await self.sync_servers()

        servers_with_free_slots = [
            conn.server
            for conn in self._servers.values()
            if conn.server.current_clients < conn.server.max_clients
        ]

        if servers_with_free_slots:
            server = sorted(servers_with_free_slots, key=lambda s: s.current_clients)[0]
            logger.debug(
                f"Found server with free slots: {server.name} "
                f"(clients: {server.current_clients}/{server.max_clients})"
            )
            return server

        servers_least_loaded = [conn.server for conn in self._servers.values()]
        if servers_least_loaded:
            server = sorted(servers_least_loaded, key=lambda s: s.current_clients)[0]
            logger.warning(
                f"No servers with free slots. Using least loaded server: {server.name} "
                f"(clients: {server.current_clients}/{server.max_clients})"
            )
            return server

        logger.critical("No available servers found in pool")
        return None
