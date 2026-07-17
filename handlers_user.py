from aiogram import Bot, F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

import database as db
from keyboards import (
    CTYPE_ICON,
    episodes_keyboard,
    reactions_keyboard,
    related_keyboard,
    seasons_keyboard,
    subscription_keyboard,
    user_start_keyboard,
)


async def _reactions_kb(title_id):
    counts = await db.get_reaction_counts(title_id)
    ccount = await db.count_comments(title_id)
    return reactions_keyboard(title_id, counts, ccount)


def _movie_video_caption(title):
    cap = f"🎬 <b>{title['name']}</b>"
    if title.get("duration"):
        cap += f"\n⏱ Davomiyligi: {title['duration']}"
    if title.get("video_desc"):
        cap += f"\n\n{title['video_desc']}"
    return cap

router = Router()

WELCOME = (
    "🎬 <b>FixelFlix</b> ga xush kelibsiz!\n\n"
    "Menga kino/serial <b>kodini</b> yuboring — men sizga yuboraman.\n\n"
    "Masalan: <code>123</code>\n\n"
    "📣 Kanalingizni reklama qilmoqchimisiz? Pastdagi tugmani bosing yoki "
    "/reklama yuboring."
)


@router.message(CommandStart())
async def start(message: Message):
    await db.touch_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name,
    )
    await message.answer(WELCOME, reply_markup=user_start_keyboard())


@router.callback_query(F.data == "noop")
async def noop_cb(callback: CallbackQuery):
    await callback.answer()


async def check_subscriptions(bot: Bot, user_id: int):
    """Foydalanuvchi obuna BO'LMAGAN aktiv kanallar ro'yxatini qaytaradi."""
    channels = await db.get_active_channels()
    not_subscribed = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(ch["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                not_subscribed.append(ch)
            elif ch["kind"] == "sponsor":
                await db.register_sponsor_join(ch["id"], user_id)
        except Exception:
            # bot kanalda admin emas yoki kanal noto'g'ri -> bloklamaymiz
            continue
    return not_subscribed


def _title_caption(title):
    ic = CTYPE_ICON.get(title["ctype"], "🎬")
    cap = f"{ic} <b>{title['name']}</b>"
    if title.get("caption"):
        cap += f"\n\n{title['caption']}"
    return cap


async def _send_banner(message: Message, title):
    """Banner (rasm) bo'lsa izoh bilan, bo'lmasa oddiy matn yuboradi."""
    caption = _title_caption(title)
    if title.get("banner_file_id"):
        try:
            await message.answer_photo(title["banner_file_id"], caption=caption)
            return
        except Exception:
            pass
    await message.answer(caption)


async def _send_related(message: Message, title):
    related = await db.get_related(title["id"])
    if related:
        await message.answer(
            "🎬 <b>Bu kinoning davomi / bog'liq qismi ham bor:</b>\n"
            "Ko'rish uchun tugmani bosing 👇",
            reply_markup=related_keyboard(related),
        )


async def present_title(message: Message, title, user_id=None):
    """Kontent turiga qarab chiroyli ko'rsatadi: banner + izoh + video/tugmalar."""
    if title["ctype"] == "movie":
        ep = await db.get_single_episode(title["id"])
        if not ep:
            await message.answer("⚠️ Bu kino hali yuklanmagan.")
            return
        # banner (poster) + nom va banner izohi
        await _send_banner(message, title)
        # video + nom, davomiylik va video uchun alohida izoh
        await message.answer_video(
            ep["file_id"],
            caption=_movie_video_caption(title),
            reply_markup=await _reactions_kb(title["id"]),
        )
        await db.increment_views(title["id"])
        if user_id:
            await db.log_activity(user_id, title["id"], "watch")
        await _send_related(message, title)

    elif title["ctype"] == "series":
        eps = await db.get_episodes(title["id"])
        if not eps:
            await message.answer("⚠️ Bu serialga hali qism qo'shilmagan.")
            return
        await _send_banner(message, title)
        await message.answer(
            "📺 Qismni tanlang:",
            reply_markup=episodes_keyboard(eps, title_id=title["id"], season=0),
        )
        await db.increment_views(title["id"])
        if user_id:
            await db.log_activity(user_id, title["id"], "open")

    else:  # seasons
        seasons = await db.get_seasons(title["id"])
        if not seasons:
            await message.answer("⚠️ Bu serialga hali fasl qo'shilmagan.")
            return
        await _send_banner(message, title)
        await message.answer(
            "🎞 Faslni tanlang:",
            reply_markup=seasons_keyboard(title["id"], seasons),
        )
        await db.increment_views(title["id"])
        if user_id:
            await db.log_activity(user_id, title["id"], "open")


async def _gate_and_present(message: Message, bot: Bot, user_id: int, title):
    """Obunani tekshiradi; o'tsa kontentni ko'rsatadi, aks holda obuna so'raydi."""
    not_sub = await check_subscriptions(bot, user_id)
    if not_sub:
        await message.answer(
            "🔒 Avval quyidagi kanal(lar)ga <b>obuna bo'ling</b>, "
            "so'ng <b>✅ Obunani tekshirish</b> tugmasini bosing:",
            reply_markup=subscription_keyboard(not_sub, title["code"]),
        )
        return False
    await present_title(message, title, user_id=user_id)
    return True


@router.message(F.text & ~F.text.startswith("/") & (F.chat.type == "private"))
async def get_code(message: Message, bot: Bot):
    await db.touch_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name,
    )
    code = message.text.strip()
    title = await db.get_title_by_code(code)
    if not title:
        await message.answer(
            "❌ Bunday kod topilmadi.\nIltimos, to'g'ri kodni yuboring."
        )
        return
    await _gate_and_present(message, bot, message.from_user.id, title)


@router.callback_query(F.data.startswith("check:"))
async def check_cb(callback: CallbackQuery, bot: Bot):
    code = callback.data.split(":", 1)[1]
    title = await db.get_title_by_code(code)
    if not title:
        await callback.answer("Kod topilmadi", show_alert=True)
        return

    not_sub = await check_subscriptions(bot, callback.from_user.id)
    if not_sub:
        await callback.answer(
            "❌ Siz hali barcha kanallarga obuna bo'lmadingiz!", show_alert=True
        )
        return

    try:
        await callback.message.delete()
    except Exception:
        pass
    await present_title(callback.message, title, user_id=callback.from_user.id)
    await callback.answer("✅ Marhamat!")


@router.callback_query(F.data.startswith("open:"))
async def open_related_cb(callback: CallbackQuery, bot: Bot):
    """Bog'liq (davomi) kinoni ochish."""
    title_id = int(callback.data.split(":", 1)[1])
    title = await db.get_title(title_id)
    if not title:
        await callback.answer("Topilmadi", show_alert=True)
        return
    await _gate_and_present(
        callback.message, bot, callback.from_user.id, title
    )
    await callback.answer()


@router.callback_query(F.data.startswith("se:"))
async def season_cb(callback: CallbackQuery, bot: Bot):
    _, title_id, season = callback.data.split(":")
    title_id, season = int(title_id), int(season)

    not_sub = await check_subscriptions(bot, callback.from_user.id)
    if not_sub:
        await callback.answer("❌ Avval kanallarga obuna bo'ling!", show_alert=True)
        return

    eps = await db.get_episodes(title_id, season)
    if not eps:
        await callback.answer("Bu faslda qism yo'q", show_alert=True)
        return
    title = await db.get_title(title_id)
    text = f"🎞 <b>{title['name']}</b> — {season}-fasl\nQismni tanlang:"
    kb = episodes_keyboard(
        eps, back_title_id=title_id, season=season, title_id=title_id
    )
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("eppage:"))
async def episode_page_cb(callback: CallbackQuery):
    _, title_id, season, page = callback.data.split(":")
    title_id, season, page = int(title_id), int(season), int(page)
    eps = await db.get_episodes(title_id, season if season else None)
    if not eps:
        await callback.answer("Qism yo'q", show_alert=True)
        return
    back = title_id if season else None
    kb = episodes_keyboard(
        eps, page=page, back_title_id=back, season=season, title_id=title_id
    )
    try:
        await callback.message.edit_reply_markup(reply_markup=kb)
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("back:"))
async def back_seasons_cb(callback: CallbackQuery):
    title_id = int(callback.data.split(":", 1)[1])
    title = await db.get_title(title_id)
    seasons = await db.get_seasons(title_id)
    text = f"🎞 <b>{title['name']}</b>\nFaslni tanlang:"
    kb = seasons_keyboard(title_id, seasons)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("ep:"))
async def episode_cb(callback: CallbackQuery, bot: Bot):
    ep_id = int(callback.data.split(":", 1)[1])
    ep = await db.get_episode(ep_id)
    if not ep:
        await callback.answer("Qism topilmadi", show_alert=True)
        return

    not_sub = await check_subscriptions(bot, callback.from_user.id)
    if not_sub:
        await callback.answer("❌ Avval kanallarga obuna bo'ling!", show_alert=True)
        return

    title = await db.get_title(ep["title_id"])
    cap = f"{CTYPE_ICON.get(title['ctype'], '📺')} <b>{title['name']}</b> — {ep['episode']}-qism"
    if title.get("caption"):
        cap += f"\n\n{title['caption']}"
    await callback.message.answer_video(
        ep["file_id"], caption=cap, reply_markup=await _reactions_kb(title["id"])
    )
    await db.log_activity(callback.from_user.id, title["id"], "watch")
    await callback.answer("✅")
