"""Umumiy yordamchilar — kanalni aniqlash (admin va reklama oqimi uchun)."""

from aiogram import Bot
from aiogram.types import Message, MessageOriginChannel


async def _enrich(bot: Bot, chat):
    try:
        full = await bot.get_chat(chat.id)
    except Exception:
        full = chat
    invite = getattr(full, "invite_link", None)
    username = getattr(full, "username", None)
    if not invite and not username:
        try:
            invite = await bot.export_chat_invite_link(chat.id)
        except Exception:
            invite = None
    return {
        "chat_id": chat.id,
        "username": username,
        "title": getattr(full, "title", None) or "Kanal",
        "invite_link": invite,
    }


def is_private_invite(text) -> bool:
    """Matn yopiq (private) taklif havolasimi? (@ orqali kirib bo'lmaydi)."""
    t = (text or "").strip().lower()
    return "t.me/+" in t or "joinchat" in t or t.startswith("+")


async def resolve_channel_ref(bot: Bot, ref: str):
    """@username / t.me havola / -100... id orqali kanalni aniqlaydi."""
    ref = ref.strip()
    if "t.me/" in ref:
        part = ref.split("t.me/")[1].strip("/")
        ref = "@" + part if not part.startswith("+") else ref
    elif not ref.startswith("@") and not ref.lstrip("-").isdigit():
        ref = "@" + ref
    try:
        chat = await bot.get_chat(ref)
    except Exception:
        return None
    return await _enrich(bot, chat)


async def resolve_channel_from_message(bot: Bot, message: Message):
    """Forward qilingan post yoki matn (username/havola) orqali kanalni aniqlaydi."""
    origin = message.forward_origin
    if origin is not None and isinstance(origin, MessageOriginChannel):
        return await _enrich(bot, origin.chat)
    if message.text:
        return await resolve_channel_ref(bot, message.text)
    return None


async def is_bot_admin(bot: Bot, chat_id) -> bool:
    """Bot berilgan kanalda admin (yoki egasi) ekanini tekshiradi."""
    try:
        me = await bot.get_me()
        m = await bot.get_chat_member(chat_id, me.id)
        return m.status in ("administrator", "creator")
    except Exception:
        return False
