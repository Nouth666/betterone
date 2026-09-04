import html
import json
from typing import Optional, Union

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import db
import keyboards as kb
from states import SectionSG, SettingsSG, WelcomeSG
from utils import (
    CONTENT_TYPES,
    album_caption,
    buttons_to_text,
    dumps,
    extract_album,
    extract_content,
    parse_buttons,
    send_content,
)

router = Router()


class IsAdmin(BaseFilter):
    async def __call__(self, event: Union[Message, CallbackQuery]) -> bool:
        return bool(event.from_user) and await db.is_admin(event.from_user.id)


router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


async def ui(
    event: Union[Message, CallbackQuery],
    text: str,
    markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """Renders an admin screen, editing in place when possible."""
    if isinstance(event, CallbackQuery):
        message = event.message
        try:
            await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            return
        except Exception:
            try:
                await message.delete()
            except Exception:
                pass
            await message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        return
    await event.answer(text, reply_markup=markup, disable_web_page_preview=True)


async def home_text() -> str:
    users = await db.scalar("SELECT COUNT(*) FROM users")
    today = await db.scalar(
        "SELECT COUNT(*) FROM users WHERE created_at >= strftime('%s','now') - 86400"
    )
    sections = await db.scalar("SELECT COUNT(*) FROM sections WHERE is_active = 1")
    return (
        "🛠 <b>Админ-панель</b>\n\n"
        f"👥 Пользователей: <b>{users}</b>  (+{today} за сутки)\n"
        f"📂 Активных разделов: <b>{sections}</b>\n\n"
        "Выберите, что настроить."
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(await home_text(), reply_markup=kb.admin_home_kb())


@router.callback_query(F.data == "adm:home")
async def cb_home(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await ui(callback, await home_text(), kb.admin_home_kb())


# --------------------------------------------------------------- welcome
def welcome_text_screen() -> str:
    ctype = db.get("welcome_type", "text")
    media = "нет" if not db.get("welcome_media") else CONTENT_TYPES.get(ctype, ctype)
    try:
        buttons = json.loads(db.get("welcome_buttons", "[]") or "[]")
    except json.JSONDecodeError:
        buttons = []
    body = db.get("welcome_text") or "— пусто —"
    return (
        "👋 <b>Приветственное сообщение</b>\n"
        "Показывается при /start и при возврате в меню.\n\n"
        f"<b>Медиа:</b> {media}\n"
        f"<b>Кнопки-ссылки:</b>\n<code>{html.escape(buttons_to_text(buttons))}</code>\n\n"
        f"<b>Текст:</b>\n{body}"
    )


@router.callback_query(F.data == "adm:welcome")
async def cb_welcome(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await ui(callback, welcome_text_screen(), kb.welcome_kb())


@router.callback_query(F.data == "adm:wtext")
async def cb_welcome_text(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(WelcomeSG.text)
    await callback.answer()
    await ui(
        callback,
        "📝 Пришлите новый текст приветствия.\n\n"
        "Можно использовать жирный, курсив, ссылки — форматирование сохранится.\n"
        "Доступные подстановки: <code>{name}</code> — имя пользователя.",
        kb.back_kb("adm:welcome"),
    )


@router.message(WelcomeSG.text)
async def set_welcome_text(message: Message, state: FSMContext) -> None:
    await db.set_setting("welcome_text", message.html_text)
    await state.clear()
    await message.answer("✅ Текст приветствия обновлён.")
    await message.answer(welcome_text_screen(), reply_markup=kb.welcome_kb())


@router.callback_query(F.data == "adm:wmedia")
async def cb_welcome_media(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(WelcomeSG.media)
    await callback.answer()
    await ui(
        callback,
        "🖼 Пришлите фото, видео, GIF или файл — оно станет обложкой приветствия.\n"
        "Подпись к медиа заменит текст приветствия, если вы её добавите.",
        kb.back_kb("adm:welcome"),
    )


@router.message(WelcomeSG.media)
async def set_welcome_media(message: Message, state: FSMContext) -> None:
    bundle = extract_content(message)
    if not bundle["media_id"]:
        await message.answer("❌ Это не медиа. Пришлите фото, видео, GIF или файл.")
        return
    await db.set_setting("welcome_type", bundle["content_type"])
    await db.set_setting("welcome_media", bundle["media_id"])
    if bundle["text"]:
        await db.set_setting("welcome_text", bundle["text"])
    await state.clear()
    await message.answer("✅ Медиа приветствия обновлено.")
    await message.answer(welcome_text_screen(), reply_markup=kb.welcome_kb())


@router.callback_query(F.data == "adm:wmediadel")
async def cb_welcome_media_del(callback: CallbackQuery) -> None:
    await db.set_setting("welcome_media", "")
    await db.set_setting("welcome_type", "text")
    await callback.answer("Медиа убрано")
    await ui(callback, welcome_text_screen(), kb.welcome_kb())


@router.callback_query(F.data == "adm:wbtn")
async def cb_welcome_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(WelcomeSG.buttons)
    await callback.answer()
    await ui(
        callback,
        "🔗 Пришлите кнопки-ссылки, по одной в строке:\n\n"
        "<code>Написать мне | https://t.me/username\n"
        "Оплатить | https://payment.link</code>\n\n"
        "Они появятся под кнопками разделов. Чтобы убрать все — отправьте <code>-</code>",
        kb.back_kb("adm:welcome"),
    )


@router.message(WelcomeSG.buttons)
async def set_welcome_buttons(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    buttons = [] if raw == "-" else parse_buttons(raw)
    if raw != "-" and not buttons:
        await message.answer(
            "❌ Не разобрал ни одной кнопки. Формат строки: <code>Текст | https://ссылка</code>"
        )
        return
    await db.set_setting("welcome_buttons", dumps(buttons))
    await state.clear()
    await message.answer(f"✅ Сохранено кнопок: {len(buttons)}")
    await message.answer(welcome_text_screen(), reply_markup=kb.welcome_kb())


# -------------------------------------------------------------- sections
async def sections_screen(parent_id: Optional[int] = None) -> tuple[str, InlineKeyboardMarkup]:
    if parent_id:
        parent = await db.get_section(parent_id)
        title = f"📁 <b>Подразделы: {html.escape(parent['title'])}</b>"
    else:
        title = "📂 <b>Разделы главного меню</b>"
    sections = await db.get_sections(parent_id)
    lines = [title, ""]
    if not sections:
        lines.append("Пока пусто. Нажмите «➕ Добавить раздел».")
    else:
        for index, section in enumerate(sections, start=1):
            views = await db.scalar(
                "SELECT COUNT(*) FROM events WHERE type = 'section' AND target = ?",
                (str(section["id"]),),
            )
            children = await db.scalar(
                "SELECT COUNT(*) FROM sections WHERE parent_id = ?", (section["id"],)
            )
            extra = f", подразделов: {children}" if children else ""
            lines.append(
                f"{index}. {html.escape(section['title'])} — открытий: {views}{extra}"
            )
        lines.append("\nСтрелки меняют порядок кнопок в меню.")
    return "\n".join(lines), await kb.sections_kb(parent_id)


@router.callback_query(F.data == "adm:sections")
async def cb_sections(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    text, markup = await sections_screen(None)
    await ui(callback, text, markup)


@router.callback_query(F.data.startswith("adm:subs:"))
async def cb_subsections(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    parent_id = int(callback.data.split(":")[2])
    await callback.answer()
    text, markup = await sections_screen(parent_id or None)
    await ui(callback, text, markup)


async def section_screen(section_id: int) -> Optional[tuple[str, InlineKeyboardMarkup]]:
    section = await db.get_section(section_id)
    if not section:
        return None
    views = await db.scalar(
        "SELECT COUNT(*) FROM events WHERE type = 'section' AND target = ?", (str(section_id),)
    )
    uniques = await db.scalar(
        "SELECT COUNT(DISTINCT user_id) FROM events WHERE type = 'section' AND target = ?",
        (str(section_id),),
    )
    if section.get("media_group"):
        media = album_caption(section["media_group"])
    elif section["media_id"]:
        media = CONTENT_TYPES.get(section["content_type"], "есть")
    else:
        media = "нет"
    body = section["text"] or "— пусто —"
    text = (
        f"📄 <b>{html.escape(section['title'])}</b>\n\n"
        f"Статус: {'🟢 показывается' if section['is_active'] else '⚪️ скрыт'}\n"
        f"Открытий: <b>{views}</b> (уникальных: {uniques})\n"
        f"Медиа: {media}\n"
        f"Кнопки-ссылки:\n<code>{html.escape(buttons_to_text(section['buttons']))}</code>\n\n"
        f"<b>Текст:</b>\n{body}"
    )
    return text, kb.section_admin_kb(section)


@router.callback_query(F.data.startswith("adm:sec:"))
async def cb_section_card(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    screen = await section_screen(int(callback.data.split(":")[2]))
    if not screen:
        await callback.answer("Раздел удалён", show_alert=True)
        return
    await callback.answer()
    await ui(callback, *screen)


@router.callback_query(F.data.startswith("adm:secadd:"))
async def cb_section_add(callback: CallbackQuery, state: FSMContext) -> None:
    parent_id = int(callback.data.split(":")[2]) or None
    await state.set_state(SectionSG.title)
    await state.update_data(parent_id=parent_id)
    await callback.answer()
    await ui(
        callback,
        "➕ Пришлите <b>название кнопки</b> нового раздела.\n\n"
        "Например: <code>Что внутри?</code>, <code>Отзывы</code>, <code>Оплата</code>",
        kb.back_kb(f"adm:subs:{parent_id or 0}" if parent_id else "adm:sections"),
    )


@router.message(SectionSG.title)
async def add_section_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title or len(title) > 60:
        await message.answer("❌ Название нужно текстом, до 60 символов.")
        return
    data = await state.get_data()
    section_id = await db.create_section(title, data.get("parent_id"))
    await state.set_state(SectionSG.content)
    await state.update_data(section_id=section_id)
    await message.answer(
        f"✅ Раздел «{html.escape(title)}» создан.\n\n"
        "Теперь пришлите его содержимое: текст, фото, видео, GIF, файл или "
        "альбом из нескольких фото — с подписью или без.\n"
        "Можно пропустить и заполнить позже — отправьте <code>-</code>"
    )


def _content_fields(message: Message, album: Optional[list]) -> dict:
    """Single message or a whole album -> fields for the sections table."""
    bundle = extract_content(message)
    media = extract_album(album) if album else []
    bundle["media_group"] = dumps(media)
    if media:
        bundle["content_type"] = media[0]["type"]
        bundle["media_id"] = media[0]["id"]
        for part in album or []:
            caption = (part.caption or "").strip()
            if caption:
                bundle["text"] = part.html_text
                break
    return bundle


@router.message(SectionSG.content)
async def add_section_content(
    message: Message, state: FSMContext, album: Optional[list] = None
) -> None:
    data = await state.get_data()
    section_id = data.get("section_id")
    await state.clear()
    if (message.text or "").strip() != "-":
        await db.update_section(section_id, **_content_fields(message, album))
    screen = await section_screen(section_id)
    await message.answer("✅ Раздел сохранён.")
    if screen:
        await message.answer(screen[0], reply_markup=screen[1])


@router.callback_query(F.data.startswith("adm:sectitle:"))
async def cb_section_title(callback: CallbackQuery, state: FSMContext) -> None:
    section_id = int(callback.data.split(":")[2])
    await state.set_state(SectionSG.edit_title)
    await state.update_data(section_id=section_id)
    await callback.answer()
    await ui(callback, "✏️ Пришлите новое название кнопки.", kb.back_kb(f"adm:sec:{section_id}"))


@router.message(SectionSG.edit_title)
async def set_section_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title or len(title) > 60:
        await message.answer("❌ Название нужно текстом, до 60 символов.")
        return
    data = await state.get_data()
    await db.update_section(data["section_id"], title=title)
    await state.clear()
    screen = await section_screen(data["section_id"])
    await message.answer("✅ Название обновлено.")
    if screen:
        await message.answer(screen[0], reply_markup=screen[1])


@router.callback_query(F.data.startswith("adm:seccontent:"))
async def cb_section_content(callback: CallbackQuery, state: FSMContext) -> None:
    section_id = int(callback.data.split(":")[2])
    await state.set_state(SectionSG.edit_content)
    await state.update_data(section_id=section_id)
    await callback.answer()
    await ui(
        callback,
        "📝 Пришлите новое содержимое раздела: текст, фото, видео, GIF, файл или "
        "альбом из нескольких фото.\n"
        "Старое будет заменено полностью.",
        kb.back_kb(f"adm:sec:{section_id}"),
    )


@router.message(SectionSG.edit_content)
async def set_section_content(
    message: Message, state: FSMContext, album: Optional[list] = None
) -> None:
    data = await state.get_data()
    await db.update_section(data["section_id"], **_content_fields(message, album))
    await state.clear()
    screen = await section_screen(data["section_id"])
    await message.answer("✅ Содержимое обновлено.")
    if screen:
        await message.answer(screen[0], reply_markup=screen[1])


@router.callback_query(F.data.startswith("adm:secbtn:"))
async def cb_section_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    section_id = int(callback.data.split(":")[2])
    await state.set_state(SectionSG.edit_buttons)
    await state.update_data(section_id=section_id)
    await callback.answer()
    await ui(
        callback,
        "🔗 Пришлите кнопки-ссылки для этого раздела, по одной в строке:\n\n"
        "<code>Оплатить картой | https://payment.link\n"
        "Написать в личку | https://t.me/username</code>\n\n"
        "Убрать все кнопки — отправьте <code>-</code>",
        kb.back_kb(f"adm:sec:{section_id}"),
    )


@router.message(SectionSG.edit_buttons)
async def set_section_buttons(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    buttons = [] if raw == "-" else parse_buttons(raw)
    if raw != "-" and not buttons:
        await message.answer(
            "❌ Не разобрал ни одной кнопки. Формат: <code>Текст | https://ссылка</code>"
        )
        return
    data = await state.get_data()
    await db.update_section(data["section_id"], buttons=dumps(buttons))
    await state.clear()
    screen = await section_screen(data["section_id"])
    await message.answer(f"✅ Сохранено кнопок: {len(buttons)}")
    if screen:
        await message.answer(screen[0], reply_markup=screen[1])


@router.callback_query(F.data.startswith("adm:sectoggle:"))
async def cb_section_toggle(callback: CallbackQuery) -> None:
    section_id = int(callback.data.split(":")[2])
    section = await db.get_section(section_id)
    if not section:
        await callback.answer("Раздел удалён", show_alert=True)
        return
    await db.update_section(section_id, is_active=0 if section["is_active"] else 1)
    await callback.answer("Готово")
    screen = await section_screen(section_id)
    if screen:
        await ui(callback, *screen)


@router.callback_query(F.data.startswith("adm:secup:"))
@router.callback_query(F.data.startswith("adm:secdn:"))
async def cb_section_move(callback: CallbackQuery) -> None:
    _, action, raw_id = callback.data.split(":")
    section = await db.get_section(int(raw_id))
    if not section:
        await callback.answer("Раздел удалён", show_alert=True)
        return
    await db.move_section(int(raw_id), -1 if action == "secup" else 1)
    await callback.answer("Порядок изменён")
    text, markup = await sections_screen(section["parent_id"])
    await ui(callback, text, markup)


@router.callback_query(F.data.startswith("adm:secprev:"))
async def cb_section_preview(callback: CallbackQuery, bot: Bot) -> None:
    section = await db.get_section(int(callback.data.split(":")[2]))
    if not section:
        await callback.answer("Раздел удалён", show_alert=True)
        return
    await callback.answer("Отправил предпросмотр")
    preview_text = section["text"]
    if not preview_text:
        if section.get("media_group"):
            preview_text = f"<b>{html.escape(section['title'])}</b>"
        elif not section["media_id"]:
            preview_text = "<i>Содержимое ещё не заполнено.</i>"
    await send_content(
        bot,
        callback.from_user.id,
        section["content_type"],
        preview_text,
        section["media_id"],
        await kb.section_kb(section),
        section.get("media_group"),
    )


@router.callback_query(F.data.startswith("adm:secdel:"))
async def cb_section_delete(callback: CallbackQuery) -> None:
    section_id = int(callback.data.split(":")[2])
    section = await db.get_section(section_id)
    if not section:
        await callback.answer("Раздел удалён", show_alert=True)
        return
    children = await db.scalar(
        "SELECT COUNT(*) FROM sections WHERE parent_id = ?", (section_id,)
    )
    warning = f"\n\n⚠️ Вместе с ним удалятся подразделы: {children}" if children else ""
    await callback.answer()
    await ui(
        callback,
        f"🗑 Удалить раздел «{html.escape(section['title'])}»?{warning}\n\nДействие необратимо.",
        InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Да, удалить", callback_data=f"adm:secdelok:{section_id}"
                    ),
                    InlineKeyboardButton(
                        text="❌ Отмена", callback_data=f"adm:sec:{section_id}"
                    ),
                ]
            ]
        ),
    )


@router.callback_query(F.data.startswith("adm:secdelok:"))
async def cb_section_delete_ok(callback: CallbackQuery) -> None:
    section_id = int(callback.data.split(":")[2])
    section = await db.get_section(section_id)
    parent_id = section["parent_id"] if section else None
    await db.delete_section(section_id)
    await callback.answer("Раздел удалён")
    text, markup = await sections_screen(parent_id)
    await ui(callback, text, markup)


# -------------------------------------------------------------- preview
@router.callback_query(F.data == "adm:preview")
async def cb_preview(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer("Отправил предпросмотр")
    await send_content(
        bot,
        callback.from_user.id,
        db.get("welcome_type", "text"),
        db.get("welcome_text"),
        db.get("welcome_media"),
        await kb.menu_kb(False),
    )
    await bot.send_message(
        callback.from_user.id,
        "👆 Так бота видит клиент.",
        reply_markup=kb.back_kb("adm:home", "🛠 В админ-панель"),
    )
