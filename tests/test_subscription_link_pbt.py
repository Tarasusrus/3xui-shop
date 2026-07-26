"""Property-based тесты билдера sub-ссылки (3xui-shop-86).

Здесь проверяются не примеры, а свойства, обязанные держаться на ЛЮБОМ входе.
Тестируется продовый код напрямую (не копия логики) — иначе тест разойдётся
с реализацией и станет пустым.

Регресс, ради которого свойства сформулированы: пользователь получил ссылку с
хостом `vpn.mcpgate` (без TLD) → NXDOMAIN, и ссылку с путём `/user/` вместо
`/sub/` → 404.
"""

from urllib.parse import urlsplit

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from app.bot.utils.subscription_link import (
    SubscriptionUrlError,
    build_subscription_base,
    build_subscription_url,
    normalize_subscription_base,
    resolve_subscription_base,
)

schemes = st.sampled_from(["http", "https"])
hostnames = st.sampled_from(
    [
        "vpn.example.org",
        "vpn.mcpgate.org",
        "sub.vpn.example.co.uk",
        "172.86.123.156",
        "10.0.0.1",
        "localhost",
    ]
)
ports = st.integers(min_value=1, max_value=65535)
# Пути с любым сочетанием слэшей — источник багов вида `//` и склейки без разделителя.
paths = st.sampled_from(["/sub/", "sub", "/sub", "sub/", "//sub//", "/sub/v2/", "", "/"])
panel_base_paths = st.sampled_from(["", "/", "/xr4admin", "/xr4admin/", "/panel/admin"])
# uuid из БД бота и 16-символьный subId, который выдаёт сама панель.
vpn_ids = st.one_of(
    st.uuids().map(str),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=8, max_size=32),
)


@st.composite
def panel_hosts(draw) -> str:
    return f"{draw(schemes)}://{draw(hostnames)}:{draw(ports)}{draw(panel_base_paths)}"


class TestBaseProperties:
    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_base_always_ends_with_single_slash(self, panel_host, port, path):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert base.endswith("/")
        assert not base.endswith("//")

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_no_double_slash_inside_path(self, panel_host, port, path):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert "//" not in urlsplit(base).path

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_port_is_always_the_subscription_port(self, panel_host, port, path):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert urlsplit(base).port == port

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_hostname_survives_unchanged(self, panel_host, port, path):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert urlsplit(base).hostname == urlsplit(panel_host).hostname

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_hostname_is_resolvable_shape(self, panel_host, port, path):
        """Регресс `vpn.mcpgate`: хост либо с точкой, либо IP, либо localhost."""
        host = urlsplit(build_subscription_base(panel_host, port, path)).hostname
        assert host
        assert "." in host or host == "localhost"

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_normalize_is_idempotent(self, panel_host, port, path):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert normalize_subscription_base(base) == base

    @given(panel_host=panel_hosts(), port=ports, path=paths)
    def test_panel_base_path_never_leaks(self, panel_host, port, path):
        """Путь ПАНЕЛИ и путь подписки — разные эндпоинты."""
        assume("xr4admin" in panel_host or "/panel/admin" in panel_host)
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        assert "xr4admin" not in base
        assert "/panel/admin" not in base


class TestUrlProperties:
    @given(panel_host=panel_hosts(), port=ports, path=paths, vpn_id=vpn_ids)
    def test_url_ends_with_vpn_id_intact(self, panel_host, port, path, vpn_id):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        url = build_subscription_url(base=base, vpn_id=vpn_id)
        assert url.endswith(vpn_id)
        assert url == base + vpn_id

    @given(panel_host=panel_hosts(), port=ports, path=paths, vpn_id=vpn_ids)
    def test_exactly_one_separator(self, panel_host, port, path, vpn_id):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        url = build_subscription_url(base=base, vpn_id=vpn_id)
        assert "//" not in urlsplit(url).path

    @given(panel_host=panel_hosts(), port=ports, path=paths, vpn_id=vpn_ids)
    def test_url_is_always_absolute_and_parseable(self, panel_host, port, path, vpn_id):
        base = build_subscription_base(panel_host=panel_host, port=port, path=path)
        parsed = urlsplit(build_subscription_url(base=base, vpn_id=vpn_id))
        assert parsed.scheme in ("http", "https")
        assert parsed.hostname
        assert parsed.port

    @given(base=st.builds(lambda h, p: f"https://{h}:{p}/sub/", hostnames, ports), vpn_id=vpn_ids)
    def test_build_is_deterministic(self, base, vpn_id):
        assert build_subscription_url(base, vpn_id) == build_subscription_url(base, vpn_id)


class TestSourceOfTruth:
    """Свойства перехода «какой источник победил»."""

    @given(
        stored=st.builds(lambda h, p: f"https://{h}:{p}/sub/", hostnames, ports),
        panel_host=panel_hosts(),
        port=ports,
        path=paths,
    )
    def test_stored_value_always_wins(self, stored, panel_host, port, path):
        base = resolve_subscription_base(
            subscription_url=stored, panel_host=panel_host, port=port, path=path
        )
        assert base == normalize_subscription_base(stored)

    @given(panel_host=panel_hosts(), port=ports, path=paths, blank=st.sampled_from([None, "", " "]))
    def test_blank_value_falls_back_to_legacy(self, panel_host, port, path, blank):
        assert resolve_subscription_base(
            subscription_url=blank, panel_host=panel_host, port=port, path=path
        ) == build_subscription_base(panel_host=panel_host, port=port, path=path)

    @given(
        stored=st.builds(lambda h, p: f"https://{h}:{p}/sub/", hostnames, ports),
        vpn_id=vpn_ids,
    )
    def test_all_call_sites_get_identical_link(self, stored, vpn_id):
        """Профиль, инструкции и сообщение после оплаты идут одним путём."""
        links = {
            build_subscription_url(
                resolve_subscription_base(stored, "https://p:1/x", 2096, "/sub/"), vpn_id
            )
            for _ in range(3)
        }
        assert len(links) == 1


class TestRejection:
    @given(
        vpn_id=st.text(min_size=1).filter(
            # Обрамляющие пробелы и слэши срезаются намеренно (админ/копипаста),
            # поэтому свойство — про то, что остаётся ПОСЛЕ среза.
            lambda s: "/" in s.strip().strip("/") or any(c.isspace() for c in s.strip())
        )
    )
    def test_malformed_vpn_id_never_silently_accepted(self, vpn_id):
        with pytest.raises(SubscriptionUrlError):
            build_subscription_url(base="https://vpn.example.org:2096/sub/", vpn_id=vpn_id)

    @given(vpn_id=st.text(alphabet="abcdef0123456789-", min_size=4, max_size=40))
    def test_surrounding_whitespace_is_tolerated(self, vpn_id):
        """Обратная сторона: обрамляющие пробелы не должны ломать валидный id."""
        url = build_subscription_url(
            base="https://vpn.example.org:2096/sub/", vpn_id=f"  {vpn_id}  "
        )
        assert url.endswith(vpn_id)

    @given(port=st.one_of(st.integers(max_value=0), st.integers(min_value=65536)))
    def test_port_out_of_range_rejected(self, port):
        with pytest.raises(SubscriptionUrlError):
            build_subscription_base(
                panel_host="https://vpn.example.org:37521/x", port=port, path="/sub/"
            )

    @given(url=st.text(max_size=40).filter(lambda s: "://" not in s))
    def test_non_absolute_base_rejected(self, url):
        with pytest.raises(SubscriptionUrlError):
            normalize_subscription_base(url)
