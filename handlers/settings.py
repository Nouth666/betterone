import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import db
import keyboards as kb
from config import ADMIN_IDS
from handlers.admin import IsAdmin, ui
from states import SettingsSG

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


def settings_text() -> str:
    return (
        "⚙️ <b>Настройки</b>\n\n"
        "• <b>Тексты кнопок</b> — подписи «назад» и «в меню».\n"
        "• <b>Кнопок в ряд</b> — как располагаются разделы в меню.\n"
        "• <b>Чистить чат</b> — бот удаляет прошлое сообщение при переходе, "
        "чат остаётся с одним экраном.\n"
        "• <b>Уведомления</b> — приходят при каждом новом пользователе.\n"
        "• <b>Скорость рассылки</b> — сообщений в секунду, безопасно 15–25.\n"
        "• <b>Бот выключен</b> — клиенты видят текст техработ, админы работают как обычно."
    )


@router.callback_query(F.data == "adm:settings")
async def cb_settings(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await ui(callback, settings_text(), kb.settings_kb())


async def _toggle(callback: CallbackQuery, key: str) -> None:
    await db.set_setting(key, "0" if db.get(key) == "1" else "1")
    await callback.answer("Готово")
    await ui(callback, settings_text(), kb.settings_kb())


@router.callback_query(F.data == "adm:set_clean")
async def cb_clean(callback: CallbackQuery) -> None:
    await _toggle(callback, "clean_chat")


@router.callback_query(F.data == "adm:set_notify")
async def cb_notify(callback: CallbackQuery) -> None:
    await _toggle(callback, "notify_new_user")


@router.callback_query(F.data == "adm:set_enabled")
async def cb_enabled(callback: CallbackQuery) -> None:
    await _toggle(callback, "bot_enabled")


@router.callback_query(F.data == "adm:set_cols")
async def cb_columns(callback: CallbackQuery) -> None:
    current = db.get_int("menu_columns", 1)
    await db.set_setting("menu_columns", current % 3 + 1)
    await callback.answer("Готово")
    await ui(callback, settings_text(), kb.settings_kb())


@router.callback_query(F.data == "adm:set_back")
async def cb_set_back(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.back_text)
    await callback.answer()
    await ui(
        callback,
        "↩️ Пришлите новую подпись кнопки «назад».\n"
        f"Сейчас: <code>{html.escape(db.get('back_text'))}</code>",
        kb.back_kb("adm:settings"),
    )


@router.callback_query(F.data == "adm:set_menu")
async def cb_set_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.menu_text)
    await callback.answer()
    await ui(
        callback,
        f"🏠 Пришлите новую подпись кнопки «в меню».\nСейчас: <code>{html.escape(db.get('menu_text'))}</code>",
        kb.back_kb("adm:settings"),
    )


@router.callback_query(F.data == "adm:set_tz")
async def cb_set_tz(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.tz)
    await callback.answer()
    await ui(
        callback,
        "🕒 Пришлите смещение часового пояса числом.\n"
        "Москва — <code>3</code>, Киев — <code>2</code>, Алматы — <code>5</code>.",
        kb.back_kb("adm:settings"),
    )


@router.callback_query(F.data == "adm:set_rate")
async def cb_set_rate(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.rate)
    await callback.answer()
    await ui(
        callback,
        "⚡️ Сколько сообщений в секунду отправлять при рассылке?\n"
        "Рекомендую <code>20</code>. Больше 30 — риск лимитов Telegram.",
        kb.back_kb("adm:settings"),
    )


@router.callback_query(F.data == "adm:set_maint")
async def cb_set_maint(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.maintenance)
    await callback.answer()
    await ui(
        callback,
        "🛠 Пришлите текст, который увидят клиенты, пока бот выключен.",
        kb.back_kb("adm:settings"),
    )


async def _saved(message: Message, state: FSMContext, note: str) -> None:
    await state.clear()
    await message.answer(note)
    await message.answer(settings_text(), reply_markup=kb.settings_kb())


@router.message(SettingsSG.back_text)
async def set_back_text(message: Message, state: FSMContext) -> None:
    await db.set_setting("back_text", (message.text or "").strip()[:32])
    await _saved(message, state, "✅ Сохранено.")


@router.message(SettingsSG.menu_text)
async def set_menu_text(message: Message, state: FSMContext) -> None:
    await db.set_setting("menu_text", (message.text or "").strip()[:32])
    await _saved(message, state, "✅ Сохранено.")


@router.message(SettingsSG.maintenance)
async def set_maintenance(message: Message, state: FSMContext) -> None:
    await db.set_setting("maintenance_text", message.html_text)
    await _saved(message, state, "✅ Сохранено.")


@router.message(SettingsSG.tz)
async def set_tz(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("+", "")
    try:
        value = float(raw)
    except ValueError:
        await message.answer("❌ Нужно число, например <code>3</code>.")
        return
    if not -12 <= value <= 14:
        await message.answer("❌ Смещение бывает от -12 до 14.")
        return
    await db.set_setting("tz_offset", value)
    await _saved(message, state, f"✅ Часовой пояс: UTC+{value:g}")


@router.message(SettingsSG.rate)
async def set_rate(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit() or not 1 <= int(raw) <= 30:
        await message.answer("❌ Нужно целое число от 1 до 30.")
        return
    await db.set_setting("broadcast_rate", int(raw))
    await _saved(message, state, f"✅ Скорость: {raw} сообщений/сек")


# --------------------------------------------------------------- admins
async def admins_screen() -> tuple[str, InlineKeyboardMarkup]:
    extra = await db.list_admins()
    lines = ["👮 <b>Админы</b>", ""]
    for admin_id in sorted(ADMIN_IDS):
        lines.append(f"• <code>{admin_id}</code> — главный (из настроек сервера)")
    if extra:
        for admin_id in extra:
            lines.append(f"• <code>{admin_id}</code> — добавлен через панель")
    lines.append("")
    lines.append("Админ видит панель и получает отчёты о рассылках.")
    builder = [[InlineKeyboardButton(text="➕ Добавить админа", callback_data="adm:admadd")]]
    for admin_id in extra:
        builder.append(
            [InlineKeyboardButton(text=f"🗑 Убрать {admin_id}", callback_data=f"adm:admdel:{admin_id}")]
        )
    builder.append([InlineKeyboardButton(text="◀️ Назад", callback_data="adm:settings")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=builder)


@router.callback_query(F.data == "adm:admins")
async def cb_admins(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    text, markup = await admins_screen()
    await ui(callback, text, markup)


@router.callback_query(F.data == "adm:admadd")
async def cb_admin_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsSG.add_admin)
    await callback.answer()
    await ui(
        callback,
        "➕ Пришлите Telegram ID нового админа числом.\n"
        "Свой ID человек узнает у бота @userinfobot.",
        kb.back_kb("adm:admins"),
    )


@router.message(SettingsSG.add_admin)
async def set_admin(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("❌ Нужен ID числом, например <code>123456789</code>.")
        return
    await db.add_admin(int(raw), message.from_user.id)
    await state.clear()
    await message.answer(f"✅ Админ <code>{raw}</code> добавлен.")
    text, markup = await admins_screen()
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("adm:admdel:"))
async def cb_admin_del(callback: CallbackQuery) -> None:
    await db.remove_admin(int(callback.data.split(":")[2]))
    await callback.answer("Удалён")
    text, markup = await admins_screen()
    await ui(callback, text, markup)
