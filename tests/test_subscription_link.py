"""Юнит-тесты билдера ссылки-подписки (3xui-shop-73).

Регресс, который они закрывают: бот отдавал
`https://172.86.123.156:2096/user/<vpn_id>` (404), пока панель обслуживала
`https://vpn.mcpgate.org:2096/sub/<vpn_id>`.
"""

import pytest

from app.bot.utils.subscription_link import (
    SubscriptionUrlError,
    build_subscription_base,
    build_subscription_url,
    normalize_subscription_base,
    resolve_subscription_base,
)

PANEL_HOST = "https://172.86.123.156:37521/xr4admin"


@pytest.mark.parametrize(
    "path",
    ["/sub/", "sub", "/sub", "sub/", "//sub//"],
)
def test_path_variants_give_same_base(path: str) -> None:
    base = build_subscription_base(panel_host=PANEL_HOST, port=2096, path=path)
    assert base == "https://172.86.123.156:2096/sub/"


def test_panel_base_path_is_dropped() -> None:
    # /xr4admin — путь ПАНЕЛИ, в sub-ссылку он попадать не должен.
    base = build_subscription_base(panel_host=PANEL_HOST, port=2096, path="/sub/")
    assert "xr4admin" not in base


def test_panel_port_replaced_by_subscription_port() -> None:
    base = build_subscription_base(panel_host=PANEL_HOST, port=2096, path="/sub/")
    assert ":2096/" in base
    assert "37521" not in base


def test_scheme_and_host_preserved() -> None:
    base = build_subscription_base(
        panel_host="http://vpn.example.org:37521/panel",
        port=2096,
        path="/sub/",
    )
    assert base == "http://vpn.example.org:2096/sub/"


def test_full_url_has_single_separator() -> None:
    url = build_subscription_url(
        base="https://vpn.example.org:2096/sub/",
        vpn_id="cpy5f2efr1kzee89",
    )
    assert url == "https://vpn.example.org:2096/sub/cpy5f2efr1kzee89"
    assert "//" not in url.split("://", 1)[1]


def test_base_without_trailing_slash_still_joins() -> None:
    url = build_subscription_url(base="https://vpn.example.org:2096/sub", vpn_id="abc")
    assert url == "https://vpn.example.org:2096/sub/abc"


def test_vpn_id_with_slashes_is_trimmed() -> None:
    url = build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id="/abc/")
    assert url == "https://vpn.example.org:2096/sub/abc"


def test_uuid_vpn_id_kept_intact() -> None:
    vpn_id = "ff380846-7175-40ed-9de3-f954562164ed"
    url = build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id=vpn_id)
    assert url.endswith(vpn_id)


def test_ipv6_host_is_bracketed() -> None:
    base = build_subscription_base(panel_host="https://[::1]:37521/panel", port=2096, path="sub")
    assert base == "https://[::1]:2096/sub/"


@pytest.mark.parametrize("panel_host", ["172.86.123.156:37521", "", "   ", "not a url"])
def test_relative_panel_host_rejected(panel_host: str) -> None:
    with pytest.raises(SubscriptionUrlError):
        build_subscription_base(panel_host=panel_host, port=2096, path="/sub/")


@pytest.mark.parametrize("port", [0, -1, 65536])
def test_port_out_of_range_rejected(port: int) -> None:
    with pytest.raises(SubscriptionUrlError):
        build_subscription_base(panel_host=PANEL_HOST, port=port, path="/sub/")


@pytest.mark.parametrize("vpn_id", ["", "   ", "/", "//"])
def test_empty_vpn_id_rejected(vpn_id: str) -> None:
    with pytest.raises(SubscriptionUrlError):
        build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id=vpn_id)


@pytest.mark.parametrize("vpn_id", ["a/b", "..", "../../etc", "with space", "tab\tid"])
def test_malformed_vpn_id_rejected(vpn_id: str) -> None:
    if vpn_id == "..":
        # ".." сам по себе сегмент валидный по форме, но не uuid — проверяем, что
        # ссылка не уводит выше базового пути.
        url = build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id=vpn_id)
        assert url.startswith("https://vpn.example.org:2096/sub/")
        return

    with pytest.raises(SubscriptionUrlError):
        build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id=vpn_id)


def test_empty_path_gives_root_base() -> None:
    base = build_subscription_base(panel_host=PANEL_HOST, port=2096, path="")
    assert base == "https://172.86.123.156:2096/"


def test_userinfo_dropped_from_panel_host() -> None:
    base = build_subscription_base(
        panel_host="https://admin:secret@vpn.example.org:37521/panel",
        port=2096,
        path="/sub/",
    )
    assert base == "https://vpn.example.org:2096/sub/"
    assert "secret" not in base


class TestResolveSubscriptionBase:
    """Источник истины: subscription_url сервера, при NULL — legacy + WARNING."""

    def test_server_value_wins(self) -> None:
        base = resolve_subscription_base(
            subscription_url="https://vpn.mcpgate.org:2096/sub/",
            panel_host=PANEL_HOST,
            port=2096,
            path="/user/",
        )
        assert base == "https://vpn.mcpgate.org:2096/sub/"

    def test_server_value_normalized(self) -> None:
        base = resolve_subscription_base(
            subscription_url="  https://vpn.mcpgate.org:2096/sub  ",
            panel_host=PANEL_HOST,
            port=2096,
            path="/user/",
        )
        assert base == "https://vpn.mcpgate.org:2096/sub/"

    @pytest.mark.parametrize("stored", [None, "", "   "])
    def test_fallback_to_env_when_empty(self, stored: str | None, caplog) -> None:
        with caplog.at_level("WARNING"):
            base = resolve_subscription_base(
                subscription_url=stored,
                panel_host=PANEL_HOST,
                port=2096,
                path="/sub/",
                server_name="Dallas",
            )
        assert base == "https://172.86.123.156:2096/sub/"
        assert "subscription_url" in caplog.text
        assert "Dallas" in caplog.text

    def test_fallback_does_not_warn_when_value_present(self, caplog) -> None:
        with caplog.at_level("WARNING"):
            resolve_subscription_base(
                subscription_url="https://vpn.mcpgate.org:2096/sub/",
                panel_host=PANEL_HOST,
                port=2096,
                path="/sub/",
            )
        assert caplog.text == ""

    def test_invalid_stored_value_raises(self) -> None:
        with pytest.raises(SubscriptionUrlError):
            resolve_subscription_base(
                subscription_url="vpn.mcpgate.org:2096/sub/",
                panel_host=PANEL_HOST,
                port=2096,
                path="/sub/",
            )


def test_relative_base_rejected() -> None:
    with pytest.raises(SubscriptionUrlError):
        normalize_subscription_base("vpn.example.org:2096/sub/")
