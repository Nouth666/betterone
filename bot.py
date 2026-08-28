import asyncio
import logging
import sys
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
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
