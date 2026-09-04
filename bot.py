import asyncio
import logging
import sys
from typing import Any, Awaitable, Callable, Optional

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    Message,
    TelegramObject,
    Update,
)

import db
from config import ADMIN_IDS, BOT_TOKEN
from handlers import admin, broadcast, settings, stats, user

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("welcome-bot")


class ActivityMiddleware(BaseMiddleware):
    """Keeps last_active fresh without touching the handlers."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: dict[str, Any],
    ) -> Any:
        telegram_user = data.get("event_from_user")
        if telegram_user and not telegram_user.is_bot:
            try:
                await db.touch_user(telegram_user.id)
            except Exception:
                logger.exception("activity update failed")
        return await handler(event, data)


class AlbumMiddleware(BaseMiddleware):
    """Collects a media group into one handler call with `album` in data."""

    def __init__(self, latency: float = 1.0) -> None:
        self.latency = latency
        self.albums: dict[str, list[Message]] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: dict[str, Any],
    ) -> Optional[Any]:
        group_id = getattr(event, "media_group_id", None)
        if not group_id:
            return await handler(event, data)
        if group_id in self.albums:
            self.albums[group_id].append(event)
            return None  # остальные части альбома проглатываем
        self.albums[group_id] = [event]
        await asyncio.sleep(self.latency)
        parts = sorted(self.albums.pop(group_id, [event]), key=lambda m: m.message_id)
        data["album"] = parts
        return await handler(parts[0], data)


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands(
        [BotCommand(command="start", description="Начать сначала")],
        scope=BotCommandScopeDefault(),
    )
    for admin_id in await db.admin_ids():
        try:
            await bot.set_my_commands(
                [
                    BotCommand(command="start", description="Начать сначала"),
                    BotCommand(command="menu", description="Главное меню"),
                    BotCommand(command="admin", description="Админ-панель"),
                ],
                scope=BotCommandScopeChat(chat_id=admin_id),
            )
        except Exception:
            pass


async def main() -> None:
    if not BOT_TOKEN:
        sys.exit("BOT_TOKEN не задан. Заполните файл .env рядом с bot.py")
    if not ADMIN_IDS:
        logger.warning("ADMIN_IDS пуст — админ-панель будет недоступна до заполнения .env")

    await db.init_db()

    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.update.outer_middleware(ActivityMiddleware())
    dispatcher.message.outer_middleware(AlbumMiddleware())

    dispatcher.include_router(admin.router)
    dispatcher.include_router(settings.router)
    dispatcher.include_router(stats.router)
    dispatcher.include_router(broadcast.router)
    dispatcher.include_router(user.router)

    await set_commands(bot)
    asyncio.create_task(broadcast.scheduler(bot))

    me = await bot.get_me()
    logger.info("Бот @%s запущен. Админы: %s", me.username, await db.admin_ids())
    await bot.delete_webhook(drop_pending_updates=True)
    await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Остановлено")
