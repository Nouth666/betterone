import asyncio
import html
import json
import time
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import db
import keyboards as kb
from handlers.admin import IsAdmin, ui
from states import BroadcastSG
from utils import (
    CONTENT_TYPES,
    album_caption,
    buttons_to_text,
    dumps,
    extract_album,
    extract_content,
    fmt_ts,
    link_rows,
    parse_buttons,
    personalize,
    send_content,
)

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

RUNNING: dict[int, bool] = {}


class _Person:
    """Minimal stand-in so personalize() works for broadcast rows."""

    def __init__(self, user_id, first_name, last_name, username):
        self.id = user_id
        self.first_name = first_name
        self.last_name = last_name
        self.username = username


def personalize_row(text: str, first_name, last_name, username, user_id) -> str:
    return personalize(text, _Person(user_id, first_name, last_name, username))


def _markup(raw_buttons: str) -> Optional[InlineKeyboardMarkup]:
    try:
        buttons = json.loads(raw_buttons or "[]")
    except json.JSONDecodeError:
        buttons = []
    rows = link_rows(buttons)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def run_broadcast(bot: Bot, broadcast_id: int) -> None:
    record = await db.get_broadcast(broadcast_id)
    if not record:
        return
    recipients = await db.segment_users(record["segment"])
    await db.update_broadcast(
        broadcast_id,
        status="running",
        total=len(recipients),
        sent=0,
        failed=0,
        blocked=0,
        started_at=db.now(),
    )
    RUNNING[broadcast_id] = True
    markup = _markup(record["buttons"])
    try:
        media_group = json.loads(record.get("media_group") or "[]")
    except (json.JSONDecodeError, TypeError):
        media_group = []
    delay = 1 / max(1, db.get_int("broadcast_rate", 20))
    sent = failed = blocked = 0
    started = time.monotonic()

    for index, (user_id, first_name, last_name, username) in enumerate(recipients, start=1):
        if not RUNNING.get(broadcast_id):
            break
        body = personalize_row(record["text"] or "", first_name, last_name, username, user_id)
        try:
            await send_content(
                bot, user_id, record["content_type"], body, record["media_id"] or "",
                markup, media_group,
            )
            sent += 1
        except TelegramRetryAfter as error:
            await asyncio.sleep(error.retry_after + 1)
            try:
                await send_content(
                    bot, user_id, record["content_type"], body, record["media_id"] or "",
                    markup, media_group,
                )
                sent += 1
            except Exception:
                failed += 1
        except TelegramForbiddenError:
            blocked += 1
            await db.set_blocked(user_id, True)
        except TelegramBadRequest:
            failed += 1
        except Exception:
            failed += 1

        if index % 50 == 0:
            await db.update_broadcast(broadcast_id, sent=sent, failed=failed, blocked=blocked)
        await asyncio.sleep(delay)

    stopped = not RUNNING.get(broadcast_id, False)
    RUNNING.pop(broadcast_id, None)
    await db.update_broadcast(
        broadcast_id,
        status="stopped" if stopped else "done",
        sent=sent,
        failed=failed,
        blocked=blocked,
        finished_at=db.now(),
    )
    elapsed = int(time.monotonic() - started)
    report = (
        ("⛔️ <b>Рассылка остановлена</b>" if stopped else "✅ <b>Рассылка завершена</b>")
        + f"\n\n📨 Доставлено: <b>{sent}</b>"
        f"\n🚫 Заблокировали бота: {blocked}"
        f"\n⚠️ Ошибок: {failed}"
        f"\n👥 В сегменте было: {len(recipients)}"
        f"\n⏱ Заняло: {elapsed // 60} мин {elapsed % 60} сек"
    )
    for admin_id in await db.admin_ids():
        try:
            await bot.send_message(admin_id, report, reply_markup=kb.back_kb("adm:bc", "📨 К рассылкам"))
        except Exception:
            pass


async def scheduler(bot: Bot) -> None:
    while True:
        try:
            for record in await db.due_broadcasts():
                await db.update_broadcast(record["id"], status="queued")
                asyncio.create_task(run_broadcast(bot, record["id"]))
        except Exception:
            pass
        await asyncio.sleep(30)


# ------------------------------------------------------------------ screens
async def broadcast_home(event) -> None:
    active = await db.fetch(
        "SELECT id, sent, total, status FROM broadcasts "
        "WHERE status IN ('running', 'queued', 'scheduled') ORDER BY id DESC"
    )
    lines = ["📨 <b>Рассылка</b>", ""]
    if active:
        for bid, sent, total, status in active:
            if status == "scheduled":
                record = await db.get_broadcast(bid)
                lines.append(f"🕒 #{bid} запланирована на {fmt_ts(record['scheduled_at'])}")
            else:
                lines.append(f"🚀 #{bid} идёт сейчас: {sent} из {total}")
        lines.append("")
    total_alive = await db.segment_count("all")
    lines.append(f"Доступно получателей: <b>{total_alive}</b>")
    lines.append("")
    lines.append("Отправьте любое сообщение — текст, фото, видео, кружок — оно уйдёт как есть.")
    await ui(event, "\n".join(lines), kb.broadcast_home_kb(bool(active)))


@router.callback_query(F.data == "adm:bc")
async def cb_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await broadcast_home(callback)


@router.callback_query(F.data == "adm:bc_new")
async def cb_broadcast_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BroadcastSG.content)
    await callback.answer()
    await ui(
        callback,
        "✏️ Пришлите сообщение для рассылки.\n\n"
        "Текст, фото, видео, GIF, файл, кружок, альбом — что угодно, с форматированием.\n"
        "Подстановки: <code>{name}</code>, <code>{username}</code>.",
        kb.back_kb("adm:bc", "❌ Отмена"),
    )


@router.message(BroadcastSG.content)
async def broadcast_content(
    message: Message, state: FSMContext, album: Optional[list] = None
) -> None:
    bundle = extract_content(message)
    media = extract_album(album) if album else []
    bundle["media_group"] = dumps(media)
    if media:
        bundle["content_type"] = media[0]["type"]
        bundle["media_id"] = media[0]["id"]
        for part in album or []:
            if (part.caption or "").strip():
                bundle["text"] = part.html_text
                break
    if not bundle["text"] and not bundle["media_id"]:
        await message.answer("❌ Пустое сообщение. Пришлите текст или медиа.")
        return
    await state.update_data(**bundle, buttons="[]")
    await state.set_state(BroadcastSG.confirm)
    await message.answer("👥 Кому отправляем?", reply_markup=await kb.segments_kb())


@router.callback_query(F.data.startswith("adm:bc_seg:"))
async def cb_broadcast_segment(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    if not data.get("text") and not data.get("media_id"):
        await callback.answer()
        await ui(
            callback,
            "⚠️ Черновик рассылки потерялся (бот перезапускался). Начните заново.",
            kb.back_kb("adm:bc", "📨 К рассылкам"),
        )
        return
    segment = callback.data.split(":")[2]
    await state.update_data(segment=segment)
    await state.set_state(BroadcastSG.confirm)
    await callback.answer()
    await show_broadcast_preview(callback, state, bot)


async def show_broadcast_preview(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    segment = data.get("segment", "all")
    count = await db.segment_count(segment)
    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_content(
        bot,
        callback.from_user.id,
        data.get("content_type", "text"),
        data.get("text", ""),
        data.get("media_id", ""),
        _markup(data.get("buttons", "[]")),
        json.loads(data.get("media_group", "[]") or "[]"),
    )
    try:
        buttons = json.loads(data.get("buttons", "[]") or "[]")
    except json.JSONDecodeError:
        buttons = []
    await bot.send_message(
        callback.from_user.id,
        "👆 <b>Так увидят подписчики</b>\n\n"
        f"Сегмент: <b>{db.SEGMENTS.get(segment, ('Все', ''))[0]}</b>\n"
        f"Получателей: <b>{count}</b>\n"
        f"Тип: {album_caption(json.loads(data.get('media_group', '[]') or '[]')) if data.get('media_group', '[]') != '[]' else CONTENT_TYPES.get(data.get('content_type', 'text'), 'текст')}\n"
        f"Кнопки:\n<code>{html.escape(buttons_to_text(buttons))}</code>",
        reply_markup=kb.broadcast_confirm_kb(),
    )


@router.callback_query(F.data == "adm:bc_btn", BroadcastSG.confirm)
async def cb_broadcast_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BroadcastSG.buttons)
    await callback.answer()
    await ui(
        callback,
        "🔗 Пришлите кнопки, по одной в строке:\n\n"
        "<code>Вступить в канал | https://t.me/+invite\n"
        "Оплатить | https://payment.link</code>",
        kb.back_kb("adm:bc", "❌ Отмена"),
    )


@router.message(BroadcastSG.buttons)
async def broadcast_buttons(message: Message, state: FSMContext, bot: Bot) -> None:
    raw = (message.text or "").strip()
    buttons = [] if raw == "-" else parse_buttons(raw)
    if raw != "-" and not buttons:
        await message.answer("❌ Формат строки: <code>Текст | https://ссылка</code>")
        return
    await state.update_data(buttons=dumps(buttons))
    await state.set_state(BroadcastSG.confirm)
    data = await state.get_data()
    segment = data.get("segment", "all")
    count = await db.segment_count(segment)
    await send_content(
        bot,
        message.from_user.id,
        data.get("content_type", "text"),
        data.get("text", ""),
        data.get("media_id", ""),
        _markup(data.get("buttons", "[]")),
        json.loads(data.get("media_group", "[]") or "[]"),
    )
    await message.answer(
        "👆 <b>Так увидят подписчики</b>\n\n"
        f"Сегмент: <b>{db.SEGMENTS.get(segment, ('Все', ''))[0]}</b>\n"
        f"Получателей: <b>{count}</b>",
        reply_markup=kb.broadcast_confirm_kb(),
    )


@router.callback_query(F.data == "adm:bc_go", BroadcastSG.confirm)
async def cb_broadcast_go(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    await state.clear()
    broadcast_id = await db.create_broadcast(
        content_type=data.get("content_type", "text"),
        text=data.get("text", ""),
        media_id=data.get("media_id", ""),
        media_group=data.get("media_group", "[]"),
        buttons=data.get("buttons", "[]"),
        segment=data.get("segment", "all"),
        status="queued",
        created_by=callback.from_user.id,
    )
    await callback.answer("Рассылка запущена")
    await ui(
        callback,
        f"🚀 Рассылка #{broadcast_id} запущена. Отчёт придёт сюда по завершении.",
        kb.back_kb("adm:bc", "📨 К рассылкам"),
    )
    asyncio.create_task(run_broadcast(bot, broadcast_id))


@router.callback_query(F.data == "adm:bc_sched", BroadcastSG.confirm)
async def cb_broadcast_schedule(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BroadcastSG.schedule)
    await callback.answer()
    await ui(
        callback,
        "🕒 Когда отправить? Пришлите дату и время в формате\n"
        "<code>25.12.2026 19:30</code>\n\n"
        f"Часовой пояс бота: UTC+{db.get('tz_offset')}",
        kb.back_kb("adm:bc", "❌ Отмена"),
    )


@router.message(BroadcastSG.schedule)
async def broadcast_schedule(message: Message, state: FSMContext) -> None:
    from utils import parse_dt

    when = parse_dt(message.text or "")
    if not when:
        await message.answer("❌ Не понял дату. Формат: <code>25.12.2026 19:30</code>")
        return
    if when < db.now():
        await message.answer("❌ Это время уже прошло. Укажите будущее.")
        return
    data = await state.get_data()
    await state.clear()
    broadcast_id = await db.create_broadcast(
        content_type=data.get("content_type", "text"),
        text=data.get("text", ""),
        media_id=data.get("media_id", ""),
        media_group=data.get("media_group", "[]"),
        buttons=data.get("buttons", "[]"),
        segment=data.get("segment", "all"),
        status="scheduled",
        scheduled_at=when,
        created_by=message.from_user.id,
    )
    await message.answer(
        f"🕒 Рассылка #{broadcast_id} запланирована на <b>{fmt_ts(when)}</b>.",
        reply_markup=kb.back_kb("adm:bc", "📨 К рассылкам"),
    )


@router.callback_query(F.data == "adm:bc_stop")
async def cb_broadcast_stop(callback: CallbackQuery) -> None:
    stopped = 0
    for broadcast_id in list(RUNNING):
        RUNNING[broadcast_id] = False
        stopped += 1
    for record in await db.fetch(
        "SELECT id FROM broadcasts WHERE status IN ('scheduled', 'queued')"
    ):
        await db.update_broadcast(record[0], status="stopped")
        stopped += 1
    await callback.answer(f"Остановлено: {stopped}", show_alert=True)
    await broadcast_home(callback)


@router.callback_query(F.data.in_({"adm:bc_go", "adm:bc_sched", "adm:bc_btn"}))
async def cb_broadcast_lost(callback: CallbackQuery, state: FSMContext) -> None:
    """Fires only when the confirm-state handlers above did not match."""
    await state.clear()
    await callback.answer()
    await ui(
        callback,
        "⚠️ Черновик рассылки потерялся (бот перезапускался). Начните заново.",
        kb.back_kb("adm:bc", "📨 К рассылкам"),
    )


@router.callback_query(F.data == "adm:bc_hist")
async def cb_broadcast_history(callback: CallbackQuery) -> None:
    records = await db.recent_broadcasts(10)
    if not records:
        await callback.answer()
        await ui(callback, "🗂 Рассылок ещё не было.", kb.back_kb("adm:bc"))
        return
    icons = {"done": "✅", "running": "🚀", "stopped": "⛔️", "scheduled": "🕒", "queued": "⏳"}
    lines = []
    for record in records:
        preview = html.escape((record["text"] or "")[:60].replace("\n", " ")) or "(без текста)"
        reach = f"{record['sent']}/{record['total']}"
        lines.append(
            f"{icons.get(record['status'], '•')} <b>#{record['id']}</b> "
            f"{fmt_ts(record['started_at'] or record['scheduled_at'] or record['created_at'])}\n"
            f"   {preview}\n"
            f"   Доставлено {reach}, блок {record['blocked']}, ошибок {record['failed']}"
        )
    await callback.answer()
    await ui(callback, "🗂 <b>История рассылок</b>\n\n" + "\n\n".join(lines), kb.back_kb("adm:bc"))
