import html
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaAudio,
    InputMediaDocument,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
)

import db

URL_RE = re.compile(r"^(https?://|t\.me/|tg://)", re.IGNORECASE)

CONTENT_TYPES = {
    "photo": "фото",
    "video": "видео",
    "animation": "GIF",
    "document": "файл",
    "audio": "аудио",
    "voice": "голосовое",
    "video_note": "кружок",
    "sticker": "стикер",
    "text": "текст",
}


def extract_content(message: Message) -> dict:
    """Turns any admin message into a storable content bundle."""
    bundle = {"content_type": "text", "text": "", "media_id": ""}
    if message.photo:
        bundle["content_type"] = "photo"
        bundle["media_id"] = message.photo[-1].file_id
    elif message.video:
        bundle["content_type"] = "video"
        bundle["media_id"] = message.video.file_id
    elif message.animation:
        bundle["content_type"] = "animation"
        bundle["media_id"] = message.animation.file_id
    elif message.document:
        bundle["content_type"] = "document"
        bundle["media_id"] = message.document.file_id
    elif message.audio:
        bundle["content_type"] = "audio"
        bundle["media_id"] = message.audio.file_id
    elif message.voice:
        bundle["content_type"] = "voice"
        bundle["media_id"] = message.voice.file_id
    elif message.video_note:
        bundle["content_type"] = "video_note"
        bundle["media_id"] = message.video_note.file_id
    elif message.sticker:
        bundle["content_type"] = "sticker"
        bundle["media_id"] = message.sticker.file_id

    if message.text or message.caption:
        try:
            bundle["text"] = message.html_text
        except Exception:
            bundle["text"] = message.text or message.caption or ""
    return bundle


ALBUM_TYPES = {
    "photo": InputMediaPhoto,
    "video": InputMediaVideo,
    "document": InputMediaDocument,
    "audio": InputMediaAudio,
}


def extract_album(messages: list) -> list[dict]:
    """Turns an album (media group) into a storable list of media."""
    album: list[dict] = []
    for message in messages:
        bundle = extract_content(message)
        if bundle["media_id"] and bundle["content_type"] in ALBUM_TYPES:
            album.append({"type": bundle["content_type"], "id": bundle["media_id"]})
    return album[:10]


def build_album(media: list[dict]) -> list:
    """Telegram only mixes photo+video; documents and audio stay alone."""
    if not media:
        return []
    lead = media[0]["type"]
    if lead in ("photo", "video"):
        allowed = {"photo", "video"}
    else:
        allowed = {lead}
    return [
        ALBUM_TYPES[item["type"]](media=item["id"])
        for item in media
        if item["type"] in allowed and item["type"] in ALBUM_TYPES
    ][:10]


def album_caption(media: list[dict]) -> str:
    if not media:
        return "нет"
    kinds = {item["type"] for item in media}
    name = "фото" if kinds == {"photo"} else "медиа"
    return f"альбом, {len(media)} {name}"


def parse_buttons(raw: str) -> list[dict]:
    """`Текст | https://...` per line -> list of link buttons."""
    buttons: list[dict] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "|" in line:
            text, url = line.split("|", 1)
        elif " - http" in line:
            text, url = line.split(" - ", 1)
        else:
            continue
        text, url = text.strip(), url.strip()
        if not text or not URL_RE.match(url):
            continue
        if url.startswith("t.me/"):
            url = "https://" + url
        buttons.append({"text": text[:64], "url": url})
    return buttons


def buttons_to_text(buttons: list[dict]) -> str:
    if not buttons:
        return "— нет —"
    return "\n".join(f"{b['text']} | {b['url']}" for b in buttons)


def link_rows(buttons: list[dict]) -> list[list[InlineKeyboardButton]]:
    return [
        [InlineKeyboardButton(text=b["text"], url=b["url"])]
        for b in buttons
        if b.get("url")
    ]


async def send_content(
    bot: Bot,
    chat_id: int,
    content_type: str,
    text: str,
    media_id: str,
    markup: Optional[InlineKeyboardMarkup] = None,
    media_group: Optional[list] = None,
) -> Optional[Message]:
    """Sends a stored bundle; falls back to plain text if HTML is broken."""
    text = text or ""
    album = build_album(media_group or [])
    if len(album) >= 2:
        # Telegram forbids buttons on albums, so the text goes right after.
        await bot.send_media_group(chat_id, album)
        if text or markup:
            return await bot.send_message(
                chat_id, text[:4096] or "⬆️", reply_markup=markup
            )
        return None
    kwargs = {"reply_markup": markup}
    try:
        if content_type == "photo" and media_id:
            return await bot.send_photo(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "video" and media_id:
            return await bot.send_video(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "animation" and media_id:
            return await bot.send_animation(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "document" and media_id:
            return await bot.send_document(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "audio" and media_id:
            return await bot.send_audio(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "voice" and media_id:
            return await bot.send_voice(chat_id, media_id, caption=text[:1024] or None, **kwargs)
        if content_type == "video_note" and media_id:
            return await bot.send_video_note(chat_id, media_id, **kwargs)
        if content_type == "sticker" and media_id:
            return await bot.send_sticker(chat_id, media_id, **kwargs)
        return await bot.send_message(
            chat_id, text[:4096] or "—", disable_web_page_preview=False, **kwargs
        )
    except TelegramBadRequest as error:
        if "parse" in str(error).lower() or "tag" in str(error).lower():
            return await bot.send_message(
                chat_id, html.escape(re.sub(r"<[^>]+>", "", text))[:4096] or "—", **kwargs
            )
        raise


def personalize(text: str, user) -> str:
    if not text or "{" not in text:
        return text
    name = html.escape(user.first_name or "друг")
    full = html.escape(
        " ".join(filter(None, [user.first_name, user.last_name])).strip() or "друг"
    )
    username = f"@{user.username}" if user.username else name
    return (
        text.replace("{name}", name)
        .replace("{fullname}", full)
        .replace("{username}", username)
        .replace("{id}", str(user.id))
    )


def fmt_ts(ts: Optional[int]) -> str:
    if not ts:
        return "—"
    tz = timezone(timedelta(seconds=db.tz_seconds()))
    return datetime.fromtimestamp(ts, tz).strftime("%d.%m.%Y %H:%M")


def parse_dt(raw: str) -> Optional[int]:
    """`ДД.ММ.ГГГГ ЧЧ:ММ` in the bot timezone -> unix ts."""
    raw = raw.strip()
    for pattern in ("%d.%m.%Y %H:%M", "%d.%m.%y %H:%M", "%d.%m %H:%M"):
        try:
            parsed = datetime.strptime(raw, pattern)
        except ValueError:
            continue
        if pattern == "%d.%m %H:%M":
            parsed = parsed.replace(year=datetime.now().year)
        tz = timezone(timedelta(seconds=db.tz_seconds()))
        return int(parsed.replace(tzinfo=tz).timestamp())
    return None


def user_title(row: dict) -> str:
    name = " ".join(filter(None, [row.get("first_name"), row.get("last_name")])).strip()
    name = html.escape(name or "без имени")
    if row.get("username"):
        return f"{name} (@{row['username']})"
    return name


def bar(value: int, maximum: int, width: int = 12) -> str:
    if maximum <= 0:
        return "▁" * 0
    filled = max(1, round(value / maximum * width)) if value else 0
    return "█" * filled + "·" * (width - filled)


def dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False)
