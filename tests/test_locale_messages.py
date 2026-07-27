"""Сторож текстов, уходящих пользователю (3xui-shop-88).

Битая HTML-разметка или превышение лимита Telegram роняют отправку сообщения
в рантайме, а не на сборке: пользователь видит пустой экран вместо раздела.
"""

import gettext
import re
from pathlib import Path

import pytest

LOCALES_DIR = Path(__file__).resolve().parent.parent / "app" / "locales"
LOCALES = ("ru", "en")
TELEGRAM_TEXT_LIMIT = 4096

# Ключи, которые целиком уходят в edit_text/answer как готовые сообщения.
MESSAGE_KEYS = (
    "support:message:main",
    "support:message:how_to_connect",
    "support:message:vpn_not_working",
    "support:message:enter_text",
)


def _catalog(locale: str) -> gettext.NullTranslations:
    return gettext.translation("bot", str(LOCALES_DIR), languages=[locale])


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("key", MESSAGE_KEYS)
def test_message_is_translated(locale: str, key: str) -> None:
    text = _catalog(locale).gettext(key)
    assert text != key, f"{key} не переведён в {locale}"


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("key", MESSAGE_KEYS)
def test_message_fits_telegram_limit(locale: str, key: str) -> None:
    text = _catalog(locale).gettext(key)
    assert len(text) <= TELEGRAM_TEXT_LIMIT


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("key", MESSAGE_KEYS)
def test_html_tags_are_balanced(locale: str, key: str) -> None:
    text = _catalog(locale).gettext(key)
    opened = re.findall(r"<([a-z]+)>", text)
    closed = re.findall(r"</([a-z]+)>", text)
    assert sorted(opened) == sorted(closed), f"незакрытая разметка в {key} ({locale})"


@pytest.mark.parametrize("locale", LOCALES)
def test_vpn_not_working_covers_known_failures(locale: str) -> None:
    """Раздел должен закрывать обращения, которые уже приходили в личку."""
    text = _catalog(locale).gettext("support:message:vpn_not_working").lower()

    # Запуск от админа — подтверждённое решение 'failed to start background core'.
    assert "administrator" in text or "администратора" in text
    assert "failed to start background core" in text
    assert "failed host lookup" in text
