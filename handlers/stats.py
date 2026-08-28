import csv
import html
import io

from aiogram import Bot, F, Router
from aiogram.types import BufferedInputFile, CallbackQuery

import db
import keyboards as kb
from handlers.admin import IsAdmin, ui
from utils import bar, fmt_ts, user_title

router = Router()
router.callback_query.filter(IsAdmin())

DAY = 86400


async def _since(seconds: int, column: str = "created_at") -> int:
    return await db.scalar(
        f"SELECT COUNT(*) FROM users WHERE {column} >= strftime('%s','now') - ?", (seconds,)
    )


@router.callback_query(F.data == "adm:stats")
async def cb_stats(callback: CallbackQuery) -> None:
    total = await db.scalar("SELECT COUNT(*) FROM users")
    blocked = await db.scalar("SELECT COUNT(*) FROM users WHERE is_blocked = 1")
    today = await db.scalar(
        "SELECT COUNT(*) FROM users WHERE date(created_at + ?, 'unixepoch') "
        "= date(strftime('%s','now') + ?, 'unixepoch')",
        (db.tz_seconds(), db.tz_seconds()),
    )
    yesterday = await db.scalar(
        "SELECT COUNT(*) FROM users WHERE date(created_at + ?, 'unixepoch') "
        "= date(strftime('%s','now') + ?, 'unixepoch', '-1 day')",
        (db.tz_seconds(), db.tz_seconds()),
    )
    week = await _since(7 * DAY)
    month = await _since(30 * DAY)
    dau = await _since(DAY, "last_active")
    wau = await _since(7 * DAY, "last_active")
    mau = await _since(30 * DAY, "last_active")
    starts = await db.scalar("SELECT COUNT(*) FROM events WHERE type = 'start'")
    views = await db.scalar("SELECT COUNT(*) FROM events WHERE type = 'section'")
    reached = await db.scalar(
        "SELECT COUNT(DISTINCT user_id) FROM events WHERE type = 'section'"
    )
    conversion = f"{reached / total * 100:.1f}%" if total else "0%"
    top = await db.fetch(
        "SELECT s.title, COUNT(*) c FROM events e JOIN sections s ON s.id = CAST(e.target AS INTEGER) "
        "WHERE e.type = 'section' GROUP BY e.target ORDER BY c DESC LIMIT 3"
    )
    top_lines = "\n".join(f"   • {html.escape(t)} — {c}" for t, c in top) or "   • пока нет данных"

    text = (
        "📊 <b>Статистика</b>\n\n"
        f"👥 <b>Аудитория</b>\n"
        f"   Всего: <b>{total}</b>\n"
        f"   Живых (не заблокировали): <b>{total - blocked}</b>\n"
        f"   Заблокировали бота: <b>{blocked}</b>\n\n"
        f"🆕 <b>Пришли</b>\n"
        f"   Сегодня: <b>{today}</b>   Вчера: {yesterday}\n"
        f"   За 7 дней: <b>{week}</b>   За 30 дней: {month}\n\n"
        f"⚡️ <b>Активность</b>\n"
        f"   За сутки: <b>{dau}</b>\n"
        f"   За 7 дней: <b>{wau}</b>\n"
        f"   За 30 дней: <b>{mau}</b>\n\n"
        f"🖱 <b>Вовлечение</b>\n"
        f"   Запусков бота: {starts}\n"
        f"   Открытий разделов: {views}\n"
        f"   Дошли до разделов: <b>{reached}</b> ({conversion})\n\n"
        f"🔥 <b>Топ разделов</b>\n{top_lines}"
    )
    await callback.answer()
    await ui(callback, text, kb.stats_kb())


@router.callback_query(F.data == "adm:stats_days")
async def cb_stats_days(callback: CallbackQuery) -> None:
    offset = db.tz_seconds()
    rows = await db.fetch(
        "SELECT date(created_at + ?, 'unixepoch') d, COUNT(*) c FROM users "
        "GROUP BY d ORDER BY d DESC LIMIT 14",
        (offset,),
    )
    active = dict(
        await db.fetch(
            "SELECT date(created_at + ?, 'unixepoch') d, COUNT(DISTINCT user_id) c "
            "FROM events GROUP BY d ORDER BY d DESC LIMIT 14",
            (offset,),
        )
    )
    if not rows:
        body = "Пока нет данных."
    else:
        peak = max(c for _, c in rows)
        lines = []
        for day, count in rows:
            pretty = ".".join(reversed(day.split("-")[1:]))
            lines.append(f"<code>{pretty} {bar(count, peak)} {count:>3}</code>  ⚡️{active.get(day, 0)}")
        body = "\n".join(lines)
    text = (
        "📈 <b>По дням (14 дней)</b>\n\n"
        "Полоса — сколько новых пользователей пришло, ⚡️ — сколько человек проявляли активность.\n\n"
        f"{body}"
    )
    await callback.answer()
    await ui(callback, text, kb.back_kb("adm:stats"))


@router.callback_query(F.data == "adm:stats_src")
async def cb_stats_sources(callback: CallbackQuery) -> None:
    rows = await db.fetch(
        "SELECT COALESCE(NULLIF(source, ''), 'direct') s, COUNT(*) c FROM users "
        "GROUP BY s ORDER BY c DESC LIMIT 25"
    )
    total = sum(c for _, c in rows) or 1
    lines = []
    for source, count in rows:
        reached = await db.scalar(
            "SELECT COUNT(DISTINCT e.user_id) FROM events e JOIN users u ON u.user_id = e.user_id "
            "WHERE e.type = 'section' AND COALESCE(NULLIF(u.source, ''), 'direct') = ?",
            (source,),
        )
        conv = f"{reached / count * 100:.0f}%" if count else "0%"
        lines.append(
            f"• <code>{html.escape(source)}</code> — <b>{count}</b> "
            f"({count / total * 100:.0f}%), дошли до разделов: {conv}"
        )
    bot_info = await callback.bot.get_me()
    text = (
        "🔗 <b>Источники трафика</b>\n\n"
        + ("\n".join(lines) if lines else "Пока нет данных.")
        + "\n\n<b>Как метить ссылки:</b>\n"
        f"<code>https://t.me/{bot_info.username}?start=instagram</code>\n"
        f"<code>https://t.me/{bot_info.username}?start=reels_12</code>\n\n"
        "Метка после <code>?start=</code> сохраняется у пользователя навсегда."
    )
    await callback.answer()
    await ui(callback, text, kb.back_kb("adm:stats"))


@router.callback_query(F.data == "adm:stats_sec")
async def cb_stats_sections(callback: CallbackQuery) -> None:
    sections = await db.all_sections()
    if not sections:
        await callback.answer()
        await ui(callback, "📂 Разделов пока нет.", kb.back_kb("adm:stats"))
        return
    stats = []
    for section in sections:
        views = await db.scalar(
            "SELECT COUNT(*) FROM events WHERE type = 'section' AND target = ?",
            (str(section["id"]),),
        )
        uniques = await db.scalar(
            "SELECT COUNT(DISTINCT user_id) FROM events WHERE type = 'section' AND target = ?",
            (str(section["id"]),),
        )
        stats.append((section, views, uniques))
    stats.sort(key=lambda item: item[1], reverse=True)
    peak = max(v for _, v, _ in stats) or 1
    total_users = await db.scalar("SELECT COUNT(*) FROM users") or 1
    lines = []
    for section, views, uniques in stats:
        prefix = "└ " if section["parent_id"] else ""
        lines.append(
            f"{prefix}<b>{html.escape(section['title'])}</b>\n"
            f"<code>{bar(views, peak)}</code> {views} откр. / {uniques} чел. "
            f"({uniques / total_users * 100:.0f}% аудитории)"
        )
    await callback.answer()
    await ui(
        callback, "📂 <b>Разделы: популярность</b>\n\n" + "\n\n".join(lines), kb.back_kb("adm:stats")
    )


@router.callback_query(F.data == "adm:stats_funnel")
async def cb_stats_funnel(callback: CallbackQuery) -> None:
    total = await db.scalar("SELECT COUNT(*) FROM users") or 0
    opened = await db.scalar("SELECT COUNT(DISTINCT user_id) FROM events WHERE type = 'section'")
    deep = await db.scalar(
        "SELECT COUNT(*) FROM (SELECT user_id FROM events WHERE type = 'section' "
        "GROUP BY user_id HAVING COUNT(DISTINCT target) >= 2)"
    )
    returned = await db.scalar("SELECT COUNT(*) FROM users WHERE starts > 1")
    blocked = await db.scalar("SELECT COUNT(*) FROM users WHERE is_blocked = 1")

    def row(label: str, value: int) -> str:
        share = value / total * 100 if total else 0
        return f"<code>{bar(value, total or 1)}</code> {label}: <b>{value}</b> ({share:.0f}%)"

    text = (
        "🪜 <b>Воронка</b>\n\n"
        + "\n".join(
            [
                row("Запустили бота", total),
                row("Открыли хотя бы раздел", opened),
                row("Смотрели 2+ раздела", deep),
                row("Вернулись повторно", returned),
                row("Заблокировали бота", blocked),
            ]
        )
        + "\n\n<i>Переходы по кнопкам-ссылкам Telegram не отдаёт — "
        "чтобы их считать, ведите ссылку через сервис-сократитель со статистикой.</i>"
    )
    await callback.answer()
    await ui(callback, text, kb.back_kb("adm:stats"))


@router.callback_query(F.data == "adm:stats_last")
async def cb_stats_last(callback: CallbackQuery) -> None:
    rows = await db.fetch(
        "SELECT user_id, username, first_name, last_name, source, created_at "
        "FROM users ORDER BY created_at DESC LIMIT 15"
    )
    lines = []
    for user_id, username, first, last, source, created in rows:
        card = user_title(
            {"first_name": first, "last_name": last, "username": username}
        )
        lines.append(
            f"• {card} — <code>{html.escape(source or 'direct')}</code>, {fmt_ts(created)}"
        )
    await callback.answer()
    await ui(
        callback,
        "👥 <b>Последние 15 пользователей</b>\n\n" + ("\n".join(lines) or "Пока пусто."),
        kb.back_kb("adm:stats"),
    )


@router.callback_query(F.data == "adm:export")
async def cb_export(callback: CallbackQuery, bot: Bot) -> None:
    rows = await db.fetch(
        "SELECT user_id, username, first_name, last_name, source, created_at, "
        "last_active, starts, is_blocked FROM users ORDER BY created_at"
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        ["user_id", "username", "имя", "фамилия", "источник", "пришёл", "последняя активность",
         "запусков", "заблокировал"]
    )
    for row in rows:
        writer.writerow(
            [row[0], row[1] or "", row[2] or "", row[3] or "", row[4] or "direct",
             fmt_ts(row[5]), fmt_ts(row[6]), row[7], "да" if row[8] else "нет"]
        )
    data = buffer.getvalue().encode("utf-8-sig")
    await callback.answer("Готовлю файл")
    await bot.send_document(
        callback.from_user.id,
        BufferedInputFile(data, filename="users.csv"),
        caption=f"📥 Выгрузка пользователей: {len(rows)}",
    )
