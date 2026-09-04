import html

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

import db
import keyboards as kb
from utils import personalize, send_content, user_title

router = Router()


async def _cleanup(bot: Bot, user_id: int) -> None:
    if db.get("clean_chat") != "1":
        return
    last = await db.get_last_bot_msg(user_id)
    if last:
        try:
            await bot.delete_message(user_id, last)
        except Exception:
            pass


async def show_menu(bot: Bot, user_id: int, is_admin: bool = False, user=None) -> None:
    await _cleanup(bot, user_id)
    text = db.get("welcome_text")
    if user is not None:
        text = personalize(text, user)
    message = await send_content(
        bot,
        user_id,
        db.get("welcome_type", "text"),
        text,
        db.get("welcome_media"),
        await kb.menu_kb(is_admin),
    )
    if message:
        await db.set_last_bot_msg(user_id, message.message_id)


async def show_section(bot: Bot, user_id: int, section: dict, user=None) -> None:
    await _cleanup(bot, user_id)
    text = section["text"]
    if not text:
        if section.get("media_group"):
            # под альбомом кнопки живут отдельным сообщением — ему нужен заголовок
            text = f"<b>{html.escape(section['title'])}</b>"
        elif not section["media_id"]:
            text = "<i>Содержимое раздела ещё не заполнено.</i>"
    if user is not None:
        text = personalize(text, user)
    message = await send_content(
        bot,
        user_id,
        section["content_type"],
        text,
        section["media_id"],
        await kb.section_kb(section),
        section.get("media_group"),
    )
    if message:
        await db.set_last_bot_msg(user_id, message.message_id)


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
    source = (command.args or "direct").strip()[:64] if command else "direct"
    is_new = await db.upsert_user(message.from_user, source)
    await db.log_event(message.from_user.id, "start", source)

    is_admin = await db.is_admin(message.from_user.id)
    if db.get("bot_enabled") != "1" and not is_admin:
        await message.answer(db.get("maintenance_text"))
        return

    await show_menu(bot, message.from_user.id, is_admin, message.from_user)

    if is_new and db.get("notify_new_user") == "1":
        card = user_title(
            {
                "first_name": message.from_user.first_name,
                "last_name": message.from_user.last_name,
                "username": message.from_user.username,
            }
        )
        total = await db.scalar("SELECT COUNT(*) FROM users")
        note = (
            f"🆕 Новый пользователь: {card}\n"
            f"ID: <code>{message.from_user.id}</code>\n"
            f"Источник: <code>{html.escape(source)}</code>\n"
            f"Всего в боте: {total}"
        )
        for admin_id in await db.admin_ids():
            try:
                await bot.send_message(admin_id, note)
            except Exception:
                pass


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer()
    await db.log_event(callback.from_user.id, "menu")
    await show_menu(
        bot,
        callback.from_user.id,
        await db.is_admin(callback.from_user.id),
        callback.from_user,
    )


@router.callback_query(F.data.startswith("sec:"))
async def cb_section(callback: CallbackQuery, bot: Bot) -> None:
    section_id = int(callback.data.split(":")[1])
    section = await db.get_section(section_id)
    if not section or not section["is_active"]:
        await callback.answer("Раздел недоступен", show_alert=True)
        return
    await callback.answer()
    await db.log_event(callback.from_user.id, "section", section_id)
    await show_section(bot, callback.from_user.id, section, callback.from_user)


@router.callback_query(F.data.startswith("adm:"))
async def cb_admin_denied(callback: CallbackQuery) -> None:
    """Non-admins land here because admin routers are filtered."""
    await callback.answer("Этот раздел доступен только администратору", show_alert=True)


@router.message(F.text == "/menu")
async def cmd_menu(message: Message, bot: Bot) -> None:
    await show_menu(
        bot,
        message.from_user.id,
        await db.is_admin(message.from_user.id),
        message.from_user,
    )


@router.message()
async def fallback(message: Message, bot: Bot) -> None:
    await db.upsert_user(message.from_user, count_start=False)
    is_admin = await db.is_admin(message.from_user.id)
    if db.get("bot_enabled") != "1" and not is_admin:
        await message.answer(db.get("maintenance_text"))
        return
    await show_menu(bot, message.from_user.id, is_admin, message.from_user)
