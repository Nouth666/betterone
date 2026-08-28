import json
from typing import Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import db
from utils import link_rows

BACK_TO_ADMIN = "adm:home"


# ------------------------------------------------------------- user side
async def menu_kb(is_admin: bool = False) -> InlineKeyboardMarkup:
    sections = await db.get_sections(None, only_active=True)
    builder = InlineKeyboardBuilder()
    for section in sections:
        builder.button(text=section["title"], callback_data=f"sec:{section['id']}")
    columns = max(1, min(3, db.get_int("menu_columns", 1)))
    builder.adjust(columns)
    try:
        welcome_buttons = json.loads(db.get("welcome_buttons", "[]") or "[]")
    except json.JSONDecodeError:
        welcome_buttons = []
    for row in link_rows(welcome_buttons):
        builder.row(*row)
    if is_admin:
        builder.row(InlineKeyboardButton(text="🛠 Админ-панель", callback_data="adm:home"))
    return builder.as_markup()


async def section_kb(section: dict) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    children = await db.get_sections(section["id"], only_active=True)
    for child in children:
        builder.button(text=child["title"], callback_data=f"sec:{child['id']}")
    builder.adjust(1)
    for row in link_rows(section.get("buttons") or []):
        builder.row(*row)
    parent = section.get("parent_id")
    back_data = f"sec:{parent}" if parent else "menu"
    builder.row(
        InlineKeyboardButton(text=db.get("back_text", "◀️ Назад"), callback_data=back_data)
    )
    if parent:
        builder.row(
            InlineKeyboardButton(text=db.get("menu_text", "🏠 В меню"), callback_data="menu")
        )
    return builder.as_markup()


# ------------------------------------------------------------ admin side
def admin_home_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📊 Статистика", callback_data="adm:stats")
    builder.button(text="📂 Разделы", callback_data="adm:sections")
    builder.button(text="👋 Приветствие", callback_data="adm:welcome")
    builder.button(text="📨 Рассылка", callback_data="adm:bc")
    builder.button(text="⚙️ Настройки", callback_data="adm:settings")
    builder.button(text="👁 Как видит клиент", callback_data="adm:preview")
    builder.adjust(2, 2, 2)
    return builder.as_markup()


def back_kb(callback_data: str = BACK_TO_ADMIN, text: str = "◀️ Назад") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=callback_data)]]
    )


def stats_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📈 По дням", callback_data="adm:stats_days")
    builder.button(text="🔗 Источники", callback_data="adm:stats_src")
    builder.button(text="📂 Разделы", callback_data="adm:stats_sec")
    builder.button(text="🪜 Воронка", callback_data="adm:stats_funnel")
    builder.button(text="👥 Последние", callback_data="adm:stats_last")
    builder.button(text="📥 Выгрузить CSV", callback_data="adm:export")
    builder.button(text="🔄 Обновить", callback_data="adm:stats")
    builder.button(text="◀️ Назад", callback_data=BACK_TO_ADMIN)
    builder.adjust(2, 2, 2, 2)
    return builder.as_markup()


async def sections_kb(parent_id: Optional[int] = None) -> InlineKeyboardMarkup:
    sections = await db.get_sections(parent_id)
    builder = InlineKeyboardBuilder()
    for section in sections:
        mark = "🟢" if section["is_active"] else "⚪️"
        builder.row(
            InlineKeyboardButton(
                text=f"{mark} {section['title']}", callback_data=f"adm:sec:{section['id']}"
            ),
            InlineKeyboardButton(text="⬆️", callback_data=f"adm:secup:{section['id']}"),
            InlineKeyboardButton(text="⬇️", callback_data=f"adm:secdn:{section['id']}"),
        )
    parent_part = parent_id or 0
    builder.row(
        InlineKeyboardButton(text="➕ Добавить раздел", callback_data=f"adm:secadd:{parent_part}")
    )
    if parent_id:
        builder.row(InlineKeyboardButton(text="◀️ Назад", callback_data=f"adm:sec:{parent_id}"))
    else:
        builder.row(InlineKeyboardButton(text="◀️ Назад", callback_data=BACK_TO_ADMIN))
    return builder.as_markup()


def section_admin_kb(section: dict) -> InlineKeyboardMarkup:
    sid = section["id"]
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Название", callback_data=f"adm:sectitle:{sid}")
    builder.button(text="📝 Содержимое", callback_data=f"adm:seccontent:{sid}")
    builder.button(text="🔗 Кнопки-ссылки", callback_data=f"adm:secbtn:{sid}")
    builder.button(
        text="🟢 Включён" if section["is_active"] else "⚪️ Выключен",
        callback_data=f"adm:sectoggle:{sid}",
    )
    builder.button(text="📁 Подразделы", callback_data=f"adm:subs:{sid}")
    builder.button(text="👁 Предпросмотр", callback_data=f"adm:secprev:{sid}")
    builder.button(text="🗑 Удалить", callback_data=f"adm:secdel:{sid}")
    parent = section.get("parent_id")
    builder.button(
        text="◀️ Назад",
        callback_data=f"adm:subs:{parent}" if parent else "adm:sections",
    )
    builder.adjust(2, 2, 2, 2)
    return builder.as_markup()


def welcome_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📝 Текст", callback_data="adm:wtext")
    builder.button(text="🖼 Медиа", callback_data="adm:wmedia")
    builder.button(text="🔗 Кнопки-ссылки", callback_data="adm:wbtn")
    builder.button(text="🗑 Убрать медиа", callback_data="adm:wmediadel")
    builder.button(text="👁 Предпросмотр", callback_data="adm:preview")
    builder.button(text="◀️ Назад", callback_data=BACK_TO_ADMIN)
    builder.adjust(2, 2, 2)
    return builder.as_markup()


def settings_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="↩️ Текст «назад»", callback_data="adm:set_back")
    builder.button(text="🏠 Текст «в меню»", callback_data="adm:set_menu")
    builder.button(
        text=f"🧱 Кнопок в ряд: {db.get_int('menu_columns', 1)}", callback_data="adm:set_cols"
    )
    builder.button(
        text=f"🧹 Чистить чат: {'вкл' if db.get('clean_chat') == '1' else 'выкл'}",
        callback_data="adm:set_clean",
    )
    builder.button(
        text=f"🔔 Уведомления о новых: {'вкл' if db.get('notify_new_user') == '1' else 'выкл'}",
        callback_data="adm:set_notify",
    )
    builder.button(text=f"🕒 Часовой пояс: UTC+{db.get('tz_offset')}", callback_data="adm:set_tz")
    builder.button(
        text=f"⚡️ Скорость рассылки: {db.get_int('broadcast_rate', 20)}/сек",
        callback_data="adm:set_rate",
    )
    builder.button(
        text=f"🤖 Бот: {'работает' if db.get('bot_enabled') == '1' else 'выключен'}",
        callback_data="adm:set_enabled",
    )
    builder.button(text="🛠 Текст техработ", callback_data="adm:set_maint")
    builder.button(text="👮 Админы", callback_data="adm:admins")
    builder.button(text="◀️ Назад", callback_data=BACK_TO_ADMIN)
    builder.adjust(2, 2, 2, 2, 2, 1)
    return builder.as_markup()


def broadcast_home_kb(has_running: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Новая рассылка", callback_data="adm:bc_new")
    builder.button(text="🗂 История", callback_data="adm:bc_hist")
    if has_running:
        builder.button(text="⛔️ Остановить активную", callback_data="adm:bc_stop")
    builder.button(text="◀️ Назад", callback_data=BACK_TO_ADMIN)
    builder.adjust(2, 1, 1)
    return builder.as_markup()


async def segments_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for key, (title, _) in db.SEGMENTS.items():
        count = await db.segment_count(key)
        builder.button(text=f"{title} — {count}", callback_data=f"adm:bc_seg:{key}")
    builder.button(text="◀️ Отмена", callback_data="adm:bc")
    builder.adjust(1)
    return builder.as_markup()


def broadcast_confirm_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🚀 Отправить сейчас", callback_data="adm:bc_go")
    builder.button(text="🕒 Запланировать", callback_data="adm:bc_sched")
    builder.button(text="🔗 Добавить кнопки", callback_data="adm:bc_btn")
    builder.button(text="❌ Отменить", callback_data="adm:bc")
    builder.adjust(1, 2, 1)
    return builder.as_markup()
