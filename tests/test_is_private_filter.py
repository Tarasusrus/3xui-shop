"""Регрессия 3xui-shop-96: IsPrivate на корневом фильтре dp.update.

aiogram 3.33+ зовёт корневые фильтры как filter(update, **kwargs), где
kwargs уже содержит event_chat -> «multiple values for argument 'event_chat'»
на любом апдейте с чатом. Тест гоняет настоящий Dispatcher, без моков.
"""

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Update

from app.bot.filters.is_private import IsPrivate


def _message_update(chat_type: str) -> Update:
    return Update.model_validate(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": 0,
                "text": "hi",
                "from": {"id": 1, "is_bot": False, "first_name": "u"},
                "chat": {"id": 1 if chat_type == "private" else -100, "type": chat_type},
            },
        }
    )


def _dispatcher(handled: list) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.update.filter(IsPrivate())
    router = Router()

    @router.message()
    async def handler(message) -> None:
        handled.append(message.chat.type)

    dispatcher.include_router(router)
    return dispatcher


@pytest.mark.asyncio
async def test_private_chat_reaches_handler() -> None:
    handled: list = []
    await _dispatcher(handled).feed_update(Bot("1:AAA"), _message_update("private"))
    assert handled == ["private"]


@pytest.mark.asyncio
async def test_group_chat_does_not_crash_dispatcher() -> None:
    # До aiogram 3.33 корневой фильтр на dp.update не вызывался вовсе, с 3.33
    # вызывается и отбрасывает группы. Контракт теста — только «без TypeError».
    await _dispatcher([]).feed_update(Bot("1:AAA"), _message_update("supergroup"))
