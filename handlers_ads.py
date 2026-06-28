import asyncio
import time

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import database as db
from config import is_admin
from keyboards import (
    ad_approval_keyboard,
    ad_kind_keyboard,
    ad_tariffs_keyboard,
    post_admin_confirm_keyboard,
    post_approval_keyboard,
)
from utils import (
    is_bot_admin,
    is_private_invite,
    resolve_channel_from_message,
)

router = Router()

UNIT = {"hours": "soat", "joins": "obunachi"}


class AdFlow(StatesGroup):
    waiting_channel = State()
    choosing = State()
    waiting_payment = State()


class AdReject(StatesGroup):
    waiting_reason = State()


class PostAd(StatesGroup):
    waiting_creative = State()
    waiting_payment = State()
    confirm = State()


class PostReject(StatesGroup):
    waiting_reason = State()


async def _ad_ready():
    """Reklama xizmati to'liq sozlanganmi (karta + guruh + tarif)?"""
    card = await db.get_setting("payment_card")
    group = await db.get_setting("ad_group_id")
    tariffs = await db.list_tariffs()
    return card and group and tariffs, card, group


# ==================== FOYDALANUVCHI REKLAMA OQIMI ====================
async def _start_ad(message: Message, state: FSMContext):
    ready, _, _ = await _ad_ready()
    if not ready:
        await message.answer(
            "ℹ️ Reklama xizmati hozircha mavjud emas. Keyinroq urinib ko'ring."
        )
        return
    await state.clear()
    await state.set_state(AdFlow.waiting_channel)
    await message.answer(
        "📣 <b>Kanalingizni reklama qilish</b>\n\n"
        "1️⃣ Avval mening botimni kanal/guruhingizga <b>ADMIN</b> qilib qo'shing.\n\n"
        "2️⃣ So'ng kanalni shu yerga yuboring:\n"
        "🔹 <b>OCHIQ</b> (public) bo'lsa — <b>@username</b> yuboring "
        "(masalan <code>@mychannel</code>).\n"
        "🔸 <b>YOPIQ</b> (private, faqat havola orqali kiriladigan) bo'lsa — "
        "undan biror <b>postni shu yerga FORWARD</b> qiling.\n\n"
        "⚠️ Bot admin bo'lmasa, reklamani qabul qila olmayman."
    )


@router.message(Command("reklama"), F.chat.type == "private")
async def reklama_cmd(message: Message, state: FSMContext):
    await _start_ad(message, state)


@router.callback_query(F.data == "ad:start")
async def reklama_cb(callback: CallbackQuery, state: FSMContext):
    await _start_ad(callback.message, state)
    await callback.answer()


@router.message(AdFlow.waiting_channel)
async def ad_channel(message: Message, state: FSMContext, bot: Bot):
    info = await resolve_channel_from_message(bot, message)
    if not info:
        if message.text and is_private_invite(message.text):
            await message.answer(
                "🔒 Bu <b>yopiq (private)</b> kanal — havola orqali topib bo'lmaydi.\n"
                "Iltimos kanaldan biror <b>postni shu yerga FORWARD</b> qiling."
            )
        else:
            await message.answer(
                "❌ Topa olmadim.\n"
                "🔹 Ochiq bo'lsa <b>@username</b> yuboring,\n"
                "🔸 Yopiq bo'lsa <b>postini forward</b> qiling.\n"
                "Bot kanalda admin bo'lsin."
            )
        return
    if not await is_bot_admin(bot, info["chat_id"]):
        await message.answer(
            "⚠️ Bot bu kanalda <b>admin emas</b>!\n"
            "Iltimos botni kanalga admin qiling va @username ni qayta yuboring."
        )
        return

    await state.update_data(**{
        "ch_chat_id": info["chat_id"],
        "ch_title": info["title"],
        "ch_username": info["username"],
        "ch_invite": info["invite_link"],
    })
    await state.set_state(AdFlow.choosing)
    await message.answer(
        f"✅ Kanal tasdiqlandi: <b>{info['title']}</b>\n\n"
        "Reklama narxini nimaga qarab tanlaysiz?",
        reply_markup=ad_kind_keyboard(),
    )


@router.callback_query(F.data.startswith("adkind:"), AdFlow.choosing)
async def ad_kind(callback: CallbackQuery, state: FSMContext):
    kind = callback.data.split(":", 1)[1]
    tariffs = await db.list_tariffs(kind)
    if not tariffs:
        await callback.answer("Bu turda hozircha tarif yo'q.", show_alert=True)
        return
    await callback.message.answer(
        f"🏷 <b>{UNIT[kind].capitalize()} bo'yicha tariflar.</b>\nBirini tanlang:",
        reply_markup=ad_tariffs_keyboard(tariffs),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adtarif:"), AdFlow.choosing)
async def ad_pick_tariff(callback: CallbackQuery, state: FSMContext):
    tariff = await db.get_tariff(int(callback.data.split(":", 1)[1]))
    if not tariff:
        await callback.answer("Tarif topilmadi", show_alert=True)
        return
    card = await db.get_setting("payment_card")
    await state.update_data(
        t_id=tariff["id"], t_kind=tariff["kind"],
        t_value=tariff["value"], t_price=tariff["price"],
    )
    await state.set_state(AdFlow.waiting_payment)
    await callback.message.answer(
        f"💳 <b>To'lov</b>\n\n"
        f"Tarif: <b>{tariff['value']} {UNIT[tariff['kind']]}</b>\n"
        f"Narx: <b>{tariff['price']} so'm</b>\n\n"
        f"Quyidagi kartaga to'lov qiling:\n<code>{card}</code>\n\n"
        f"To'lovdan so'ng <b>chek (skrinshot)</b> ni shu yerga rasm qilib yuboring."
    )
    await callback.answer()


@router.message(AdFlow.waiting_payment, F.photo)
async def ad_payment(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    group_id = await db.get_setting("ad_group_id")
    if not group_id:
        await message.answer("⚠️ Tekshiruv guruhi sozlanmagan. Admin bilan bog'laning.")
        await state.clear()
        return

    req_id = await db.add_ad_request(
        message.from_user.id, message.from_user.username,
        data["ch_chat_id"], data["ch_title"], data.get("ch_username"),
        data.get("ch_invite"), data["t_id"], data["t_kind"],
        data["t_value"], data["t_price"],
    )
    await db.set_ad_screenshot(req_id, message.photo[-1].file_id)

    uname = f"@{message.from_user.username}" if message.from_user.username else "—"
    link = data.get("ch_username") and f"@{data['ch_username']}" or data.get("ch_invite") or "—"
    caption = (
        f"🆕 <b>Yangi reklama so'rovi</b> #{req_id}\n\n"
        f"👤 Foydalanuvchi: {uname} (<code>{message.from_user.id}</code>)\n"
        f"📢 Kanal: <b>{data['ch_title']}</b>\n"
        f"🔗 {link}\n"
        f"🏷 Tarif: <b>{data['t_value']} {UNIT[data['t_kind']]}</b> — "
        f"{data['t_price']} so'm\n\n"
        f"💳 To'lov cheki yuqorida 👆"
    )
    try:
        sent = await bot.send_photo(
            int(group_id), message.photo[-1].file_id,
            caption=caption, reply_markup=ad_approval_keyboard(req_id),
        )
        await db.set_ad_group_msg(req_id, sent.message_id)
    except Exception:
        await message.answer(
            "⚠️ Tekshiruv guruhiga yubora olmadim. Admin guruh sozlamasini "
            "tekshirsin (bot guruhda admin bo'lsin)."
        )
        await state.clear()
        return

    await state.clear()
    await message.answer(
        "✅ <b>Chek qabul qilindi!</b>\n\n"
        "So'rovingiz ko'rib chiqilmoqda. Bir necha daqiqada tekshirilib, "
        "sizga javob beriladi. ⏳"
    )


@router.message(AdFlow.waiting_payment)
async def ad_payment_wrong(message: Message):
    await message.answer("❗️ Chekni <b>rasm (skrinshot)</b> ko'rinishida yuboring.")


# ==================== GURUHDA TASDIQLASH / RAD ETISH ====================
@router.callback_query(F.data.startswith("adok:"))
async def ad_approve(callback: CallbackQuery, bot: Bot):
    if not is_admin(callback.from_user.id):
        await callback.answer("Faqat admin tasdiqlay oladi.", show_alert=True)
        return
    req_id = int(callback.data.split(":", 1)[1])
    req = await db.get_ad_request(req_id)
    if not req:
        await callback.answer("So'rov topilmadi", show_alert=True)
        return
    if req["status"] != "review":
        await callback.answer(f"Allaqachon: {req['status']}", show_alert=True)
        return

    expires_at = None
    target_joins = None
    if req["kind"] == "hours":
        expires_at = int(time.time()) + req["value"] * 3600
    else:
        target_joins = req["value"]

    await db.add_channel(
        req["chat_id"], req["ch_username"], req["ch_title"], req["ch_invite"],
        kind="sponsor", expires_at=expires_at, target_joins=target_joins,
        owner_id=req["user_id"],
    )
    await db.set_ad_status(req_id, "approved")

    try:
        await callback.message.edit_caption(
            caption=(callback.message.caption or "")
            + f"\n\n✅ <b>TASDIQLANDI</b> — {callback.from_user.first_name}"
        )
    except Exception:
        pass

    try:
        await bot.send_message(
            req["user_id"],
            f"✅ <b>Reklamangiz tasdiqlandi!</b>\n\n"
            f"📢 {req['ch_title']} kanali efirga uzatildi.\n"
            f"🏷 {req['value']} {UNIT[req['kind']]} davomida foydalanuvchilar "
            f"shu kanalga obuna bo'lishadi. Rahmat! 🎉",
        )
    except Exception:
        pass
    await callback.answer("✅ Tasdiqlandi")


@router.callback_query(F.data.startswith("adno:"))
async def ad_reject_start(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Faqat admin rad eta oladi.", show_alert=True)
        return
    req_id = int(callback.data.split(":", 1)[1])
    req = await db.get_ad_request(req_id)
    if not req:
        await callback.answer("So'rov topilmadi", show_alert=True)
        return
    if req["status"] != "review":
        await callback.answer(f"Allaqachon: {req['status']}", show_alert=True)
        return
    await state.set_state(AdReject.waiting_reason)
    await state.update_data(req_id=req_id)
    await callback.message.reply(
        f"❌ #{req_id} so'rovni rad etish.\n"
        "Sababini yozib yuboring (foydalanuvchiga yuboriladi):"
    )
    await callback.answer()


@router.message(AdReject.waiting_reason, F.text)
async def ad_reject_reason(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    req_id = data["req_id"]
    reason = message.text.strip()
    req = await db.get_ad_request(req_id)
    await state.clear()
    if not req or req["status"] != "review":
        await message.answer("Bu so'rov allaqachon ko'rib chiqilgan.")
        return
    await db.set_ad_status(req_id, "rejected", reason)
    try:
        await bot.send_message(
            req["user_id"],
            f"❌ <b>Reklamangiz rad etildi.</b>\n\n"
            f"📢 Kanal: {req['ch_title']}\n"
            f"📝 Sabab: {reason}\n\n"
            f"To'g'rilab, /reklama orqali qayta yuborishingiz mumkin.",
        )
    except Exception:
        pass
    await message.answer(f"✅ #{req_id} rad etildi va foydalanuvchiga xabar berildi.")


# ==================== REKLAMANI DAVOM ETTIRISH ====================
@router.callback_query(F.data.startswith("adagain:"))
async def ad_again(callback: CallbackQuery, state: FSMContext, bot: Bot):
    ch_id = int(callback.data.split(":", 1)[1])
    ch = await db.get_channel(ch_id)
    if not ch:
        await callback.answer("Kanal topilmadi", show_alert=True)
        return
    ready, _, _ = await _ad_ready()
    if not ready:
        await callback.answer("Reklama xizmati hozircha mavjud emas.", show_alert=True)
        return
    if not await is_bot_admin(bot, ch["chat_id"]):
        await callback.message.answer(
            f"⚠️ Botni yana <b>{ch['title']}</b> kanaliga ADMIN qiling va "
            "qaytadan urinib ko'ring."
        )
        await callback.answer()
        return
    await state.clear()
    await state.update_data(
        ch_chat_id=ch["chat_id"], ch_title=ch["title"],
        ch_username=ch["username"], ch_invite=ch["invite_link"],
    )
    await state.set_state(AdFlow.choosing)
    await callback.message.answer(
        f"♻️ <b>{ch['title']}</b> kanali uchun reklamani davom ettiramiz.\n\n"
        "Yangi muddatni nimaga qarab tanlaysiz?",
        reply_markup=ad_kind_keyboard(),
    )
    await callback.answer()


# ==================== POST REKLAMA (video/rasm/matn) ====================
async def _send_creative(bot: Bot, chat_id, media_type, file_id, text):
    if media_type == "text":
        await bot.send_message(chat_id, text or "—")
    elif media_type == "photo":
        await bot.send_photo(chat_id, file_id, caption=text or None)
    elif media_type == "video":
        await bot.send_video(chat_id, file_id, caption=text or None)
    elif media_type == "animation":
        await bot.send_animation(chat_id, file_id, caption=text or None)
    elif media_type == "video_note":
        await bot.send_video_note(chat_id, file_id)


async def _broadcast(bot: Bot, media_type, file_id, text):
    uids = await db.all_user_ids()
    ok = 0
    for uid in uids:
        try:
            await _send_creative(bot, uid, media_type, file_id, text)
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    return ok, len(uids)


async def _start_post(message: Message, state: FSMContext, admin: bool):
    if not admin:
        card = await db.get_setting("payment_card")
        group = await db.get_setting("ad_group_id")
        if not (card and group):
            await message.answer("ℹ️ Reklama xizmati hozircha mavjud emas.")
            return
    await state.clear()
    await state.set_state(PostAd.waiting_creative)
    await message.answer(
        "🖼 <b>Post reklama</b>\n\n"
        "Reklama <b>postini</b> shu yerga yuboring:\n"
        "• 🎬 Video\n• 🖼 Rasm\n• 📝 Matn\n• ⭕️ Dumaloq video (video note)\n• 🎞 GIF\n\n"
        "(Rasm/videoga izoh ham yozsangiz, u ham yuboriladi.)\n"
        "Bekor qilish: /bekor"
    )


@router.callback_query(F.data == "adpost:start")
async def post_start_cb(callback: CallbackQuery, state: FSMContext):
    await _start_post(callback.message, state, is_admin(callback.from_user.id))
    await callback.answer()


@router.message(Command("post_reklama"), F.chat.type == "private")
async def post_start_cmd(message: Message, state: FSMContext):
    await _start_post(message, state, is_admin(message.from_user.id))


@router.message(PostAd.waiting_creative)
async def post_creative(message: Message, state: FSMContext):
    if message.text and message.text.startswith("/"):
        if message.text.startswith("/bekor"):
            await state.clear()
            await message.answer("🔙 Bekor qilindi.")
        else:
            await message.answer("Iltimos reklama postini yuboring (yoki /bekor).")
        return

    mt = fid = txt = None
    if message.photo:
        mt, fid, txt = "photo", message.photo[-1].file_id, message.caption
    elif message.video:
        mt, fid, txt = "video", message.video.file_id, message.caption
    elif message.animation:
        mt, fid, txt = "animation", message.animation.file_id, message.caption
    elif message.video_note:
        mt, fid = "video_note", message.video_note.file_id
    elif message.text:
        mt, txt = "text", message.text
    else:
        await message.answer("❗️ Video, rasm, matn yoki dumaloq video yuboring.")
        return

    await state.update_data(p_type=mt, p_file=fid, p_text=txt)

    if is_admin(message.from_user.id):
        await state.set_state(PostAd.confirm)
        await message.answer(
            "👆 Shu post <b>barcha foydalanuvchilarga</b> yuborilsinmi?\n"
            "(Admin uchun to'lov talab qilinmaydi.)",
            reply_markup=post_admin_confirm_keyboard(),
        )
    else:
        card = await db.get_setting("payment_card")
        await state.set_state(PostAd.waiting_payment)
        await message.answer(
            f"💳 <b>To'lov</b>\n\nPost reklama uchun quyidagi kartaga to'lang:\n"
            f"<code>{card}</code>\n\n"
            "To'lovdan so'ng <b>chek (skrinshot)</b> ni rasm qilib yuboring."
        )


@router.callback_query(F.data == "padpub", PostAd.confirm)
async def post_admin_publish(callback: CallbackQuery, state: FSMContext, bot: Bot):
    if not is_admin(callback.from_user.id):
        return
    data = await state.get_data()
    await state.clear()
    await db.add_post_ad(
        callback.from_user.id, callback.from_user.username,
        data["p_type"], data.get("p_file"), data.get("p_text"), status="approved",
    )
    try:
        await callback.message.edit_text("📢 E'lon yuborilmoqda...")
    except Exception:
        pass
    ok, total = await _broadcast(
        bot, data["p_type"], data.get("p_file"), data.get("p_text")
    )
    await callback.message.answer(
        f"✅ Post <b>{ok}/{total}</b> foydalanuvchiga yuborildi."
    )
    await callback.answer()


@router.callback_query(F.data == "padcancel", PostAd.confirm)
async def post_admin_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await callback.message.edit_text("🔙 Bekor qilindi.")
    except Exception:
        pass
    await callback.answer()


@router.message(PostAd.waiting_payment, F.photo)
async def post_payment(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    group_id = await db.get_setting("ad_group_id")
    if not group_id:
        await message.answer("⚠️ Tekshiruv guruhi sozlanmagan. Admin bilan bog'laning.")
        await state.clear()
        return

    pid = await db.add_post_ad(
        message.from_user.id, message.from_user.username,
        data["p_type"], data.get("p_file"), data.get("p_text"),
    )
    await db.set_post_ad_screenshot(pid, message.photo[-1].file_id)

    uname = f"@{message.from_user.username}" if message.from_user.username else "—"
    summary = (
        f"🆕 <b>Yangi POST reklama</b> #{pid}\n\n"
        f"👤 {uname} (<code>{message.from_user.id}</code>)\n"
        f"📦 Tur: {data['p_type']}\n\n"
        f"☝️ Reklama posti tepada · 💳 chek shu rasmda"
    )
    try:
        await _send_creative(
            bot, int(group_id), data["p_type"], data.get("p_file"), data.get("p_text")
        )
        sent = await bot.send_photo(
            int(group_id), message.photo[-1].file_id,
            caption=summary, reply_markup=post_approval_keyboard(pid),
        )
        await db.set_post_ad_group_msg(pid, sent.message_id)
    except Exception:
        await message.answer(
            "⚠️ Tekshiruv guruhiga yubora olmadim. Admin sozlamani tekshirsin."
        )
        await state.clear()
        return

    await state.clear()
    await message.answer(
        "✅ <b>Chek qabul qilindi!</b>\n\n"
        "Post reklamangiz ko'rib chiqilmoqda. Bir necha daqiqada javob beriladi. ⏳"
    )


@router.message(PostAd.waiting_payment)
async def post_payment_wrong(message: Message):
    await message.answer("❗️ Chekni <b>rasm (skrinshot)</b> ko'rinishida yuboring.")


@router.callback_query(F.data.startswith("padok:"))
async def post_approve(callback: CallbackQuery, bot: Bot):
    if not is_admin(callback.from_user.id):
        await callback.answer("Faqat admin tasdiqlay oladi.", show_alert=True)
        return
    pid = int(callback.data.split(":", 1)[1])
    pad = await db.get_post_ad(pid)
    if not pad:
        await callback.answer("Topilmadi", show_alert=True)
        return
    if pad["status"] != "review":
        await callback.answer(f"Allaqachon: {pad['status']}", show_alert=True)
        return
    await db.set_post_ad_status(pid, "approved")
    try:
        await callback.message.edit_caption(
            caption=(callback.message.caption or "")
            + f"\n\n✅ <b>TASDIQLANDI</b> — {callback.from_user.first_name}"
        )
    except Exception:
        pass
    try:
        await bot.send_message(
            pad["user_id"],
            "✅ <b>Post reklamangiz tasdiqlandi!</b>\n"
            "Hamma foydalanuvchilarga yuborilmoqda. 🎉",
        )
    except Exception:
        pass
    ok, total = await _broadcast(bot, pad["media_type"], pad["file_id"], pad["text"])
    try:
        await bot.send_message(
            pad["user_id"], f"📢 Reklamangiz {ok}/{total} foydalanuvchiga yetkazildi."
        )
    except Exception:
        pass
    await callback.answer("✅ Tasdiqlandi va yuborildi")


@router.callback_query(F.data.startswith("padno:"))
async def post_reject_start(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Faqat admin rad eta oladi.", show_alert=True)
        return
    pid = int(callback.data.split(":", 1)[1])
    pad = await db.get_post_ad(pid)
    if not pad:
        await callback.answer("Topilmadi", show_alert=True)
        return
    if pad["status"] != "review":
        await callback.answer(f"Allaqachon: {pad['status']}", show_alert=True)
        return
    await state.set_state(PostReject.waiting_reason)
    await state.update_data(pad_id=pid)
    await callback.message.reply(
        f"❌ #{pid} post reklamani rad etish.\n"
        "Sababini yozib yuboring (foydalanuvchiga yuboriladi):"
    )
    await callback.answer()


@router.message(PostReject.waiting_reason, F.text)
async def post_reject_reason(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    pid = data["pad_id"]
    reason = message.text.strip()
    pad = await db.get_post_ad(pid)
    await state.clear()
    if not pad or pad["status"] != "review":
        await message.answer("Bu so'rov allaqachon ko'rib chiqilgan.")
        return
    await db.set_post_ad_status(pid, "rejected", reason)
    try:
        await bot.send_message(
            pad["user_id"],
            f"❌ <b>Post reklamangiz rad etildi.</b>\n"
            f"📝 Sabab: {reason}\n\n"
            f"To'g'rilab qayta yuborishingiz mumkin.",
        )
    except Exception:
        pass
    await message.answer(f"✅ #{pid} rad etildi va foydalanuvchiga xabar berildi.")
