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
    ad_settings_keyboard,
    admin_menu,
    channels_keyboard,
    clear_confirm_keyboard,
    clear_menu_keyboard,
    content_type_keyboard,
    existing_series_keyboard,
    kind_keyboard,
    limit_type_keyboard,
    more_season_keyboard,
    paginate,
    relation_keyboard,
    skip_keyboard,
    tariff_kind_keyboard,
    tariffs_admin_keyboard,
    titles_nav_keyboard,
    total_delete_keyboard,
    user_detail_keyboard,
    users_list_keyboard,
)
from utils import is_private_invite, resolve_channel_from_message

router = Router()

# ==================== QISM (VIDEO) BUFERI ====================
# Admin serial qismlarini albom yoki tez ketma-ket yuborsa, aiogram ularni
# parallel qayta ishlaydi -> qismlar tartibsiz/dublikat raqam olishi mumkin.
# Shu sabab videolarni chat bo'yicha buferga yig'amiz, qisqa pauzadan so'ng
# message_id bo'yicha TARTIBLAB birdaniga bazaga yozamiz va bitta javob beramiz.
_ep_buffers = {}  # chat_id -> {"items": [(message_id, file_id)], "task": Task, "state": FSMContext, "message": Message}
_EP_FLUSH_DELAY = 1.5  # oxirgi videodan keyin shuncha soniya kutamiz


async def _flush_episodes(chat_id):
    """Buferdagi videolarni tartib bilan bazaga yozadi va yig'ma javob beradi."""
    buf = _ep_buffers.pop(chat_id, None)
    if not buf or not buf["items"]:
        return
    state = buf["state"]
    message = buf["message"]
    data = await state.get_data()
    if not data.get("title_id"):
        return
    season = data.get("current_season", 1)
    # message_id o'sish tartibida = yuborilish tartibida
    items = sorted(buf["items"], key=lambda x: x[0])
    start_n = await db.next_episode_number(data["title_id"], season)
    n = start_n
    for _mid, file_id in items:
        await db.add_episode(data["title_id"], season, n, file_id)
        n += 1
    added = len(items)
    await state.update_data(
        season_eps=data.get("season_eps", 0) + added,
        total_eps=data.get("total_eps", 0) + added,
    )
    if added == 1:
        await message.answer(f"✅ {start_n}-qism qo'shildi. Yana yuboring yoki /tugatdim")
    else:
        await message.answer(
            f"✅ {start_n}–{n - 1}-qismlar ({added} ta) tartib bilan qo'shildi.\n"
            "Yana yuboring yoki /tugatdim"
        )


async def _delayed_flush(chat_id):
    try:
        await asyncio.sleep(_EP_FLUSH_DELAY)
    except asyncio.CancelledError:
        return
    await _flush_episodes(chat_id)


async def _flush_pending(chat_id):
    """Kutayotgan buferni darhol yozib yuboradi (masalan /tugatdim bosilganda)."""
    buf = _ep_buffers.get(chat_id)
    if buf and buf.get("task"):
        buf["task"].cancel()
    await _flush_episodes(chat_id)


CTYPE_LABEL = {"movie": "🎬 Kino", "series": "📺 Serial", "seasons": "🎞 Sezonli serial"}
CTYPE_ICON = {"movie": "🎬", "series": "📺", "seasons": "🎞"}


class AddContent(StatesGroup):
    name = State()
    banner = State()
    caption = State()
    video_desc = State()
    duration = State()
    code = State()
    movie_video = State()
    season_no = State()
    episodes = State()
    season_more = State()
    relation = State()


class AddChannel(StatesGroup):
    waiting_channel = State()
    waiting_limit_value = State()


class AdSettings(StatesGroup):
    card = State()
    group = State()
    tariff_value = State()
    tariff_price = State()


def _admin(obj) -> bool:
    return is_admin(obj.from_user.id)


# ==================== ADMIN PANEL ====================
@router.message(Command("admin"))
@router.message(Command("panel"))
async def admin_panel(message: Message, state: FSMContext):
    if not _admin(message):
        return
    await state.clear()
    await message.answer(
        "🛠 <b>Admin panel</b>\nKerakli bo'limni tanlang:",
        reply_markup=admin_menu(),
    )


# ==================== KONTENT QO'SHISH ====================
@router.callback_query(F.data == "adm:add_content")
async def add_content_start(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.clear()
    await callback.message.answer(
        "➕ <b>Nima qo'shamiz?</b>\nTurini tanlang:",
        reply_markup=content_type_keyboard(),
    )
    await callback.answer()


# ----- YANGI kontent: turini tanlash -----
@router.callback_query(F.data.in_({"ctype:movie", "ctype:series", "ctype:seasons"}))
async def choose_ctype(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    ctype = callback.data.split(":", 1)[1]
    await state.clear()
    await state.update_data(ctype=ctype, mode="new")
    await state.set_state(AddContent.name)
    await callback.message.answer(f"📝 <b>{CTYPE_LABEL[ctype]}</b> nomini yuboring:")
    await callback.answer()


# ----- MAVJUD serialga qism qo'shish -----
@router.callback_query(F.data == "ctype:append")
async def add_existing_start(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    series = await db.titles_by_type("series", "seasons")
    if not series:
        await callback.answer(
            "Hozircha serial yo'q. Avval yangi serial yarating.", show_alert=True
        )
        return
    await callback.message.answer(
        "➕ <b>Qaysi serialga qism qo'shamiz?</b>",
        reply_markup=existing_series_keyboard(series),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("addto:"))
async def add_existing_pick(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    tid = int(callback.data.split(":", 1)[1])
    title = await db.get_title(tid)
    if not title:
        await callback.answer("Topilmadi", show_alert=True)
        return
    await state.clear()
    await state.update_data(
        title_id=tid, ctype=title["ctype"], code=title["code"],
        name=title["name"], mode="append", total_eps=0,
    )
    if title["ctype"] == "series":
        await state.update_data(current_season=1, season_eps=0)
        await state.set_state(AddContent.episodes)
        await callback.message.answer(
            f"📺 <b>{title['name']}</b> ga qism qo'shamiz.\n"
            "Videolarni <b>ketma-ket</b> yuboring, tugagach <b>/tugatdim</b>."
        )
    else:  # seasons
        await state.set_state(AddContent.season_no)
        await callback.message.answer(
            f"🎞 <b>{title['name']}</b> ga fasl qo'shamiz.\n"
            "<b>Nechanchi fasl?</b> Raqam yuboring (masalan: <code>2</code>):"
        )
    await callback.answer()


# ----- nom -> banner -> izoh -> kod -----
@router.message(AddContent.name, F.text)
async def content_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip())
    await state.set_state(AddContent.banner)
    await message.answer(
        "🖼 Endi <b>banner (rasm)</b> yuboring.\n"
        "Kerak bo'lmasa ⏭ tugmasini bosing.",
        reply_markup=skip_keyboard(),
    )


async def _ask_caption(message: Message, state: FSMContext):
    await state.set_state(AddContent.caption)
    await message.answer(
        "✍️ <b>Banner ostidagi izoh</b> (tavsif) yuboring.\n"
        "Masalan: janr, yil, til, qisqa tavsif.\n"
        "Kerak bo'lmasa ⏭ tugmasini bosing.",
        reply_markup=skip_keyboard(),
    )


async def _after_caption(message: Message, state: FSMContext):
    """Kino bo'lsa video izohi + davomiylik so'raydi, aks holda kodga o'tadi."""
    data = await state.get_data()
    if data.get("ctype") == "movie":
        await _ask_video_desc(message, state)
    else:
        await _ask_code(message, state)


async def _ask_video_desc(message: Message, state: FSMContext):
    await state.set_state(AddContent.video_desc)
    await message.answer(
        "🎬 <b>Video ostidagi izoh</b> (video uchun alohida tavsif) yuboring.\n"
        "Bu video bilan birga ko'rinadi.\n"
        "Kerak bo'lmasa ⏭ tugmasini bosing.",
        reply_markup=skip_keyboard(),
    )


async def _ask_duration(message: Message, state: FSMContext):
    await state.set_state(AddContent.duration)
    await message.answer(
        "⏱ Kino <b>davomiyligini</b> yozing (video tagida ko'rinadi).\n"
        "Masalan: <code>2 soat 15 daqiqa</code>\n"
        "Kerak bo'lmasa ⏭ tugmasini bosing.",
        reply_markup=skip_keyboard(),
    )


async def _ask_code(message: Message, state: FSMContext):
    await state.set_state(AddContent.code)
    await message.answer(
        "🔢 Endi shu kontent uchun <b>kod</b> yuboring (masalan: <code>123</code>):"
    )


@router.callback_query(F.data == "skipstep", AddContent.video_desc)
async def skip_video_desc(callback: CallbackQuery, state: FSMContext):
    await state.update_data(video_desc=None)
    await callback.message.answer("⏭ Video izohi o'tkazib yuborildi.")
    await _ask_duration(callback.message, state)
    await callback.answer()


@router.message(AddContent.video_desc, F.text)
async def content_video_desc(message: Message, state: FSMContext):
    await state.update_data(video_desc=message.text.strip())
    await _ask_duration(message, state)


@router.callback_query(F.data == "skipstep", AddContent.duration)
async def skip_duration(callback: CallbackQuery, state: FSMContext):
    await state.update_data(duration=None)
    await callback.message.answer("⏭ Davomiylik o'tkazib yuborildi.")
    await _ask_code(callback.message, state)
    await callback.answer()


@router.message(AddContent.duration, F.text)
async def content_duration(message: Message, state: FSMContext):
    await state.update_data(duration=message.text.strip())
    await _ask_code(message, state)


@router.message(AddContent.banner, F.photo)
async def content_banner(message: Message, state: FSMContext):
    await state.update_data(banner_file_id=message.photo[-1].file_id)
    await _ask_caption(message, state)


@router.callback_query(F.data == "skipstep", AddContent.banner)
async def skip_banner(callback: CallbackQuery, state: FSMContext):
    await state.update_data(banner_file_id=None)
    await callback.message.answer("⏭ Banner o'tkazib yuborildi.")
    await _ask_caption(callback.message, state)
    await callback.answer()


@router.message(AddContent.banner)
async def banner_wrong(message: Message):
    await message.answer(
        "❗️ Banner uchun <b>rasm</b> yuboring yoki ⏭ tugmasini bosing."
    )


@router.callback_query(F.data == "skipstep", AddContent.caption)
async def skip_caption(callback: CallbackQuery, state: FSMContext):
    await state.update_data(caption=None)
    await callback.message.answer("⏭ Izoh o'tkazib yuborildi.")
    await _after_caption(callback.message, state)
    await callback.answer()


@router.message(AddContent.caption, F.text)
async def content_caption(message: Message, state: FSMContext):
    await state.update_data(caption=message.text.strip())
    await _after_caption(message, state)


@router.message(AddContent.code, F.text)
async def content_code(message: Message, state: FSMContext):
    code = message.text.strip()
    if " " in code or len(code) > 32:
        await message.answer("❗️ Kod bo'sh joysiz va 32 belgidan qisqa bo'lsin.")
        return
    if await db.code_exists(code):
        await message.answer("❗️ Bu kod band. Boshqa kod yuboring.")
        return

    data = await state.get_data()
    title_id = await db.add_title(
        code, data["ctype"], data["name"],
        data.get("caption"), data.get("banner_file_id"), data.get("duration"),
        data.get("video_desc"),
    )
    await state.update_data(code=code, title_id=title_id, total_eps=0)

    if data["ctype"] == "movie":
        await state.set_state(AddContent.movie_video)
        await message.answer("🎬 Endi kino <b>videosini</b> yuboring:")
    elif data["ctype"] == "series":
        await state.update_data(current_season=1, season_eps=0)
        await state.set_state(AddContent.episodes)
        await message.answer(
            "📺 Qismlarni <b>ketma-ket</b> (video) yuboring.\n"
            "Har bir video — keyingi qism bo'ladi.\n"
            "Tugagach <b>/tugatdim</b> yuboring."
        )
    else:  # seasons
        await state.set_state(AddContent.season_no)
        await message.answer(
            "🎞 <b>Nechanchi fasl?</b> Raqam yuboring (masalan: <code>1</code>):"
        )


# ----- KINO: yagona video -----
@router.message(AddContent.movie_video, F.video)
async def movie_video(message: Message, state: FSMContext):
    data = await state.get_data()
    await db.add_episode(data["title_id"], 0, 1, message.video.file_id)
    await message.answer("✅ Kino videosi qabul qilindi.")
    await _go_relation(message, state)


@router.message(AddContent.movie_video)
async def movie_video_wrong(message: Message):
    await message.answer("❗️ Iltimos <b>video</b> yuboring.")


# ----- SEZON: fasl raqami -----
@router.message(AddContent.season_no, F.text)
async def season_no(message: Message, state: FSMContext):
    v = message.text.strip()
    if not v.isdigit() or int(v) <= 0:
        await message.answer("❗️ Musbat raqam yuboring.")
        return
    await state.update_data(current_season=int(v), season_eps=0)
    await state.set_state(AddContent.episodes)
    await message.answer(
        f"📺 <b>{v}-fasl</b> qismlarini ketma-ket (video) yuboring.\n"
        "Fasl tugagach <b>/tugatdim</b> yuboring."
    )


@router.message(AddContent.season_no)
async def season_no_wrong(message: Message):
    await message.answer("❗️ Fasl raqamini (son) yuboring.")


# ----- SERIAL/SEZON: qismlar -----
@router.message(AddContent.episodes, F.video)
async def episode_video(message: Message, state: FSMContext):
    # Videoni darhol yozmaymiz — buferga qo'yamiz. Albom/ketma-ket kelgan
    # videolar tugagach, message_id bo'yicha tartib bilan birdaniga yoziladi.
    chat_id = message.chat.id
    buf = _ep_buffers.get(chat_id)
    if buf is None:
        buf = {"items": [], "task": None}
        _ep_buffers[chat_id] = buf
    buf["state"] = state
    buf["message"] = message
    buf["items"].append((message.message_id, message.video.file_id))
    if buf.get("task"):
        buf["task"].cancel()
    buf["task"] = asyncio.create_task(_delayed_flush(chat_id))


@router.message(AddContent.episodes, Command("tugatdim"))
async def finish_batch(message: Message, state: FSMContext):
    # Kutayotgan videolar bo'lsa avval ularni tartib bilan yozib olamiz
    await _flush_pending(message.chat.id)
    data = await state.get_data()
    if data.get("season_eps", 0) == 0:
        await message.answer("❗️ Kamida bitta qism (video) yuboring.")
        return

    if data["ctype"] == "series":
        if data.get("mode") == "append":
            await state.clear()
            await message.answer(
                f"✅ <b>{data['name']}</b> ga qism qo'shildi — "
                f"jami {data.get('total_eps', 0)} yangi qism.",
                reply_markup=admin_menu(),
            )
        else:
            await message.answer(
                f"✅ Serial saqlandi — jami {data.get('total_eps', 0)} qism."
            )
            await _go_relation(message, state)
    else:  # seasons
        await state.set_state(AddContent.season_more)
        await message.answer(
            f"✅ {data['current_season']}-fasl saqlandi "
            f"({data.get('season_eps', 0)} qism).\nYana fasl qo'shasizmi?",
            reply_markup=more_season_keyboard(),
        )


@router.message(AddContent.episodes)
async def episode_other(message: Message):
    await message.answer("❗️ <b>Video</b> yuboring yoki /tugatdim bosing.")


@router.callback_query(F.data == "more:yes", AddContent.season_more)
async def more_season_yes(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddContent.season_no)
    await callback.message.edit_text("🎞 Yangi <b>fasl raqamini</b> yuboring:")
    await callback.answer()


@router.callback_query(F.data == "more:no", AddContent.season_more)
async def more_season_no(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("mode") == "append":
        await state.clear()
        await callback.message.edit_text(
            f"✅ <b>{data['name']}</b> ga fasl qo'shildi — "
            f"jami {data.get('total_eps', 0)} yangi qism."
        )
        await callback.message.answer("🛠 Admin panel", reply_markup=admin_menu())
        await callback.answer()
        return
    await callback.message.edit_text(
        f"✅ Sezonli serial saqlandi — jami {data.get('total_eps', 0)} qism."
    )
    await _go_relation(callback.message, state)
    await callback.answer()


# ----- KINO DAVOMI (Avatar 1 ↔ Avatar 2) bog'lash -----
async def _finish_new(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await message.answer(
        f"✅ <b>{data.get('name')}</b> tayyor!\n"
        f"🔢 Kod: <code>{data.get('code')}</code>",
        reply_markup=admin_menu(),
    )


async def _go_relation(message: Message, state: FSMContext):
    data = await state.get_data()
    candidates = await db.titles_by_type("movie", "series", "seasons")
    candidates = [t for t in candidates if t["id"] != data.get("title_id")][:30]
    if not candidates:
        await _finish_new(message, state)
        return
    await state.set_state(AddContent.relation)
    await message.answer(
        "🔗 Bu kontent boshqa kino/serialning <b>davomimi</b>?\n"
        "(masalan: <i>Avatar 1 → Avatar 2</i>)\n\n"
        "Bog'lansangiz, birinchisini ko'rgan odamga ikkinchisi ham "
        "tugma orqali tavsiya qilinadi.\n\n"
        "Tegishlisini tanlang yoki ✅ Yo'q:",
        reply_markup=relation_keyboard(candidates),
    )


@router.callback_query(F.data.startswith("rel:"), AddContent.relation)
async def relation_pick(callback: CallbackQuery, state: FSMContext):
    val = callback.data.split(":", 1)[1]
    data = await state.get_data()
    if val != "none":
        await db.add_relation(data["title_id"], int(val))
        rel = await db.get_title(int(val))
        if rel:
            await callback.message.answer(
                f"🔗 <b>{data.get('name')}</b> ↔ <b>{rel['name']}</b> bog'landi."
            )
    await _finish_new(callback.message, state)
    await callback.answer()


# ==================== KONTENT RO'YXATI ====================
@router.callback_query(F.data.startswith("adm:titles"))
async def titles_list(callback: CallbackQuery):
    if not _admin(callback):
        return
    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 else 0
    titles = await db.list_titles()
    if not titles:
        await callback.answer("Hozircha kontent yo'q", show_alert=True)
        return
    page_items, page, total_pages = paginate(titles, page)
    text = f"🎬 <b>Kontent ro'yxati</b> (sahifa {page + 1}/{total_pages}):\n\n"
    for t in page_items:
        ic = CTYPE_ICON.get(t["ctype"], "🎬")
        extra = "" if t["ctype"] == "movie" else f", {t['ep_count']} qism"
        banner = "🖼 " if t.get("banner_file_id") else ""
        text += (
            f"{ic} <code>{t['code']}</code> — {t['name']} {banner}"
            f"(👁 {t['views']}{extra})\n"
        )
    text += "\n🗑 O'chirish: <code>/delete KOD</code>"
    kb = titles_nav_keyboard(page, total_pages)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()


@router.message(Command("delete"))
async def delete_cmd(message: Message):
    if not _admin(message):
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Foydalanish: <code>/delete KOD</code>")
        return
    ok = await db.delete_title_by_code(parts[1].strip())
    await message.answer("✅ O'chirildi." if ok else "❌ Bunday kod topilmadi.")


# ==================== KANAL QO'SHISH ====================
@router.callback_query(F.data == "adm:add_channel")
async def add_channel_start(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.set_state(AddChannel.waiting_channel)
    await callback.message.answer(
        "📢 <b>Kanal yoki guruh qo'shish</b>\n\n"
        "🔹 <b>OCHIQ</b> (public) bo'lsa — <b>@username</b> sini yuboring.\n"
        "   Masalan: <code>@mychannel</code>\n\n"
        "🔸 <b>YOPIQ</b> (private/chastniy, faqat havola orqali kiriladigan) "
        "bo'lsa — undan biror <b>postni shu yerga FORWARD</b> qiling.\n"
        "   (Yopiq kanalni @username orqali topib bo'lmaydi.)\n\n"
        "ℹ️ Guruh ham bo'lishi mumkin: ochiq guruh — @username; "
        "yopiq guruh — guruh ID (<code>-100...</code>) ni yuboring.\n\n"
        "⚠️ Bot o'sha kanal/guruhda <b>ADMIN</b> bo'lishi shart!"
    )
    await callback.answer()


@router.message(AddChannel.waiting_channel)
async def add_channel_resolve(message: Message, state: FSMContext, bot: Bot):
    info = await resolve_channel_from_message(bot, message)
    if not info:
        if message.text and is_private_invite(message.text):
            await message.answer(
                "🔒 Bu <b>yopiq (private)</b> kanal — havola orqali topib bo'lmaydi.\n"
                "Iltimos shu kanaldan biror <b>postni FORWARD</b> qiling "
                "(bot kanalda admin bo'lsin)."
            )
        else:
            await message.answer(
                "❌ Aniqlay olmadim.\n"
                "• Ochiq bo'lsa <b>@username</b> yuboring,\n"
                "• Yopiq bo'lsa <b>postini forward</b> qiling.\n"
                "Bot kanal/guruhda admin bo'lsin."
            )
        return

    try:
        me = await bot.get_me()
        m = await bot.get_chat_member(info["chat_id"], me.id)
        if m.status not in ("administrator", "creator"):
            await message.answer(
                "⚠️ Diqqat: bot bu kanalda admin emas. "
                "Obunani tekshirib bo'lmaydi! Botni admin qiling."
            )
    except Exception:
        await message.answer(
            "⚠️ Diqqat: botni kanalda topa olmadim. "
            "Botni kanalga admin qilib qo'shing."
        )

    await state.update_data(**info)
    link = info.get("invite_link") or (
        f"https://t.me/{info['username']}" if info.get("username") else "—"
    )
    await message.answer(
        f"📢 <b>{info['title']}</b>\n🔗 {link}\n\nKanal turini tanlang:",
        reply_markup=kind_keyboard(),
    )


@router.callback_query(F.data == "kind:permanent", AddChannel.waiting_channel)
async def channel_permanent(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await db.add_channel(
        data["chat_id"], data["username"], data["title"],
        data["invite_link"], kind="permanent",
    )
    await state.clear()
    await callback.message.edit_text(
        f"✅ Doimiy kanal qo'shildi: <b>{data['title']}</b>\n"
        "Endi foydalanuvchilar shu kanalga obuna bo'lishi shart."
    )
    await callback.message.answer("🛠 Admin panel", reply_markup=admin_menu())
    await callback.answer()


@router.callback_query(F.data == "kind:sponsor", AddChannel.waiting_channel)
async def channel_sponsor(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "📣 <b>Reklama (sponsor) kanal</b>\n\nLimit turini tanlang:",
        reply_markup=limit_type_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("lim:"), AddChannel.waiting_channel)
async def channel_limit_type(callback: CallbackQuery, state: FSMContext):
    lim = callback.data.split(":", 1)[1]
    await state.update_data(limit_type=lim)
    await state.set_state(AddChannel.waiting_limit_value)
    if lim == "hours":
        await callback.message.answer(
            "⏱ Reklama necha <b>soat</b> tursin? Raqam yuboring (masalan: <code>24</code>):"
        )
    else:
        await callback.message.answer(
            "👥 Necha <b>kishi</b> obuna bo'lguncha tursin? "
            "Raqam yuboring (masalan: <code>500</code>):"
        )
    await callback.answer()


@router.message(AddChannel.waiting_limit_value, F.text)
async def channel_limit_value(message: Message, state: FSMContext):
    val = message.text.strip()
    if not val.isdigit() or int(val) <= 0:
        await message.answer("❗️ Musbat butun raqam yuboring.")
        return
    val = int(val)
    data = await state.get_data()
    expires_at = None
    target_joins = None
    if data["limit_type"] == "hours":
        expires_at = int(time.time()) + val * 3600
        limit_text = f"⏱ {val} soat"
    else:
        target_joins = val
        limit_text = f"👥 {val} obunachi"

    await db.add_channel(
        data["chat_id"], data["username"], data["title"], data["invite_link"],
        kind="sponsor", expires_at=expires_at, target_joins=target_joins,
    )
    await state.clear()
    await message.answer(
        f"✅ Reklama kanali qo'shildi!\n\n📢 {data['title']}\n{limit_text}\n\n"
        f"Limit tugagach kanal avtomatik o'chadi.",
        reply_markup=admin_menu(),
    )


# ==================== KANALLAR RO'YXATI ====================
def _remaining_text(ch):
    if ch["kind"] != "sponsor":
        return "doimiy"
    parts = []
    if ch["expires_at"]:
        left = ch["expires_at"] - int(time.time())
        if left > 0:
            parts.append(f"⏱ {left // 3600}s {(left % 3600) // 60}d qoldi")
        else:
            parts.append("⏱ tugagan")
    if ch["target_joins"]:
        parts.append(f"👥 {ch['current_joins']}/{ch['target_joins']}")
    return ", ".join(parts) if parts else "sponsor"


def _channels_text(channels, page=0, total_pages=1):
    text = f"📢 <b>Kanallar</b> (sahifa {page + 1}/{total_pages}):\n\n"
    for ch in channels:
        status = "🟢 aktiv" if ch["active"] else "🔴 o'chiq"
        text += (
            f"• <b>{ch['title']}</b> [{ch['kind']}] — {status}\n"
            f"   {_remaining_text(ch)}\n"
        )
    return text


async def _render_channels(callback, page):
    channels = await db.list_channels()
    if not channels:
        try:
            await callback.message.edit_text("📢 Kanallar yo'q.")
        except Exception:
            await callback.message.answer("📢 Kanallar yo'q.")
        return
    page_items, page, total_pages = paginate(channels, page)
    text = _channels_text(page_items, page, total_pages)
    kb = channels_keyboard(page_items, page, total_pages)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("adm:channels"))
async def channels_list(callback: CallbackQuery):
    if not _admin(callback):
        return
    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 else 0
    channels = await db.list_channels()
    if not channels:
        await callback.answer("Hozircha kanal yo'q", show_alert=True)
        return
    await _render_channels(callback, page)
    await callback.answer()


@router.callback_query(F.data.startswith("chinfo:"))
async def channel_info(callback: CallbackQuery):
    cid = int(callback.data.split(":", 1)[1])
    ch = await db.get_channel(cid)
    if not ch:
        await callback.answer("Topilmadi", show_alert=True)
        return
    await callback.answer(f"{ch['title']}\n{_remaining_text(ch)}", show_alert=True)


@router.callback_query(F.data.startswith("chtog:"))
async def channel_toggle(callback: CallbackQuery):
    if not _admin(callback):
        return
    _, cid, page = callback.data.split(":")
    ch = await db.get_channel(int(cid))
    if not ch:
        await callback.answer("Topilmadi", show_alert=True)
        return
    await db.set_channel_active(int(cid), not ch["active"])
    await _render_channels(callback, int(page))
    await callback.answer("🟢 Yoqildi" if not ch["active"] else "🔴 O'chirildi")


@router.callback_query(F.data.startswith("chdel:"))
async def channel_delete(callback: CallbackQuery):
    if not _admin(callback):
        return
    parts = callback.data.split(":")
    cid = int(parts[1])
    page = int(parts[2]) if len(parts) > 2 else 0
    await db.delete_channel(cid)
    await _render_channels(callback, page)
    await callback.answer("🗑 O'chirildi")


# ==================== REKLAMA SOZLAMALARI ====================
async def _show_ad_settings(message: Message):
    card = await db.get_setting("payment_card")
    group = await db.get_setting("ad_group_id")
    await message.answer(
        "💳 <b>Reklama sozlamalari</b>\n\n"
        "Bu yerda to'lov kartasi, tekshiruv guruhi va tariflarni boshqarasiz.\n"
        "Foydalanuvchi reklama bersa, to'lov cheki shu guruhga tushadi.",
        reply_markup=ad_settings_keyboard(card, group),
    )


@router.callback_query(F.data == "adm:adsettings")
async def ad_settings_open(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.clear()
    await _show_ad_settings(callback.message)
    await callback.answer()


@router.callback_query(F.data == "set:card")
async def set_card_start(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.set_state(AdSettings.card)
    await callback.message.answer(
        "💳 To'lov <b>karta raqamini</b> (va egasi ismini) yuboring.\n"
        "Masalan: <code>8600 1234 5678 9012 — Falonchiyev F.</code>"
    )
    await callback.answer()


@router.message(AdSettings.card, F.text)
async def set_card_value(message: Message, state: FSMContext):
    await db.set_setting("payment_card", message.text.strip())
    await state.clear()
    await message.answer("✅ Karta saqlandi.")
    await _show_ad_settings(message)


@router.callback_query(F.data == "set:group")
async def set_group_start(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.set_state(AdSettings.group)
    await callback.message.answer(
        "👥 Tekshiruv <b>guruh ID</b> sini yuboring (masalan: <code>-1001234567890</code>).\n\n"
        "ℹ️ Guruh oching, botni unga <b>admin</b> qilib qo'shing. "
        "Guruh ID ni bilish uchun guruhga botni qo'shib, "
        "guruhda <code>/id</code> buyrug'ini yuboring."
    )
    await callback.answer()


@router.message(AdSettings.group, F.text)
async def set_group_value(message: Message, state: FSMContext):
    val = message.text.strip()
    if not val.lstrip("-").isdigit():
        await message.answer("❗️ Guruh ID raqam bo'lishi kerak (masalan -1001234567890).")
        return
    await db.set_setting("ad_group_id", val)
    await state.clear()
    await message.answer("✅ Tekshiruv guruhi saqlandi.")
    await _show_ad_settings(message)


@router.message(Command("id"))
async def chat_id_cmd(message: Message):
    await message.answer(
        f"🆔 Bu chat ID: <code>{message.chat.id}</code>\n"
        f"Sizning ID: <code>{message.from_user.id}</code>"
    )


# ---- TARIFLAR ----
async def _show_tariffs(message: Message):
    tariffs = await db.list_tariffs()
    text = "🏷 <b>Tariflar</b>\n\n"
    if tariffs:
        for t in tariffs:
            unit = "soat" if t["kind"] == "hours" else "obunachi"
            text += f"• {t['value']} {unit} — {t['price']} so'm\n"
    else:
        text += "Hozircha tarif yo'q. ➕ tugmasi orqali qo'shing."
    await message.answer(text, reply_markup=tariffs_admin_keyboard(tariffs))


@router.callback_query(F.data == "set:tariffs")
async def tariffs_open(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    await state.clear()
    await _show_tariffs(callback.message)
    await callback.answer()


@router.callback_query(F.data == "tadd")
async def tariff_add(callback: CallbackQuery):
    if not _admin(callback):
        return
    await callback.message.answer(
        "🏷 Qanday tarif qo'shamiz?", reply_markup=tariff_kind_keyboard()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tnew:"))
async def tariff_new_kind(callback: CallbackQuery, state: FSMContext):
    if not _admin(callback):
        return
    kind = callback.data.split(":", 1)[1]
    await state.update_data(t_kind=kind)
    await state.set_state(AdSettings.tariff_value)
    unit = "soat" if kind == "hours" else "obunachi"
    await callback.message.answer(
        f"🔢 Tarif uchun <b>{unit} sonini</b> yuboring (masalan: "
        f"<code>{'24' if kind == 'hours' else '500'}</code>):"
    )
    await callback.answer()


@router.message(AdSettings.tariff_value, F.text)
async def tariff_value(message: Message, state: FSMContext):
    v = message.text.strip()
    if not v.isdigit() or int(v) <= 0:
        await message.answer("❗️ Musbat butun son yuboring.")
        return
    await state.update_data(t_value=int(v))
    await state.set_state(AdSettings.tariff_price)
    await message.answer(
        "💰 Endi shu tarif <b>narxini</b> yuboring (so'mda, masalan: <code>50 000</code>):"
    )


@router.message(AdSettings.tariff_price, F.text)
async def tariff_price(message: Message, state: FSMContext):
    data = await state.get_data()
    await db.add_tariff(data["t_kind"], data["t_value"], message.text.strip())
    await state.clear()
    await message.answer("✅ Tarif qo'shildi.")
    await _show_tariffs(message)


@router.callback_query(F.data.startswith("tdel:"))
async def tariff_delete(callback: CallbackQuery):
    if not _admin(callback):
        return
    await db.delete_tariff(int(callback.data.split(":", 1)[1]))
    try:
        await callback.message.delete()
    except Exception:
        pass
    await _show_tariffs(callback.message)
    await callback.answer("🗑 O'chirildi")


# ==================== HAMMASINI TOZALASH ====================
@router.callback_query(F.data == "adm:clear")
async def clear_open(callback: CallbackQuery):
    if not _admin(callback):
        return
    await callback.message.answer(
        "🗑 <b>Tozalash</b>\nNimani butunlay o'chiramiz? Diqqat — qaytarib bo'lmaydi!",
        reply_markup=clear_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("clr:"))
async def clear_confirm(callback: CallbackQuery):
    if not _admin(callback):
        return
    what = callback.data.split(":", 1)[1]
    label = "barcha kino/seriallar" if what == "content" else "barcha kanallar"
    await callback.message.edit_text(
        f"⚠️ Rostdan ham <b>{label}</b>ni o'chirasizmi?",
        reply_markup=clear_confirm_keyboard(what),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("clrok:"))
async def clear_do(callback: CallbackQuery):
    if not _admin(callback):
        return
    what = callback.data.split(":", 1)[1]
    if what == "content":
        await db.clear_all_content()
        msg = "✅ Barcha kino/seriallar o'chirildi."
    else:
        await db.clear_all_channels()
        msg = "✅ Barcha kanallar o'chirildi."
    await callback.message.edit_text(msg)
    await callback.message.answer("🛠 Admin panel", reply_markup=admin_menu())
    await callback.answer()


@router.callback_query(F.data == "clrno")
async def clear_cancel(callback: CallbackQuery):
    await callback.message.edit_text("🔙 Bekor qilindi.")
    await callback.answer()


# ==================== /total_delete — TO'LIQ TOZALASH ====================
@router.message(Command("total_delete"))
async def total_delete_cmd(message: Message, state: FSMContext):
    if not _admin(message):
        return
    await state.clear()
    await message.answer(
        "⚠️ <b>DIQQAT!</b>\n\n"
        "Bu amal <b>barcha kino/seriallar, kanallar va reklamalarni</b> "
        "butunlay o'chiradi. Qaytarib bo'lmaydi!\n\n"
        "(Foydalanuvchilar ro'yxati va sozlamalar saqlanadi.)\n\n"
        "Rostdan davom etamizmi?",
        reply_markup=total_delete_keyboard(),
    )


@router.callback_query(F.data == "totaldel:yes")
async def total_delete_do(callback: CallbackQuery):
    if not _admin(callback):
        return
    await db.total_wipe()
    await callback.message.edit_text(
        "🗑 <b>Hammasi tozalandi!</b>\n"
        "Barcha kino, kanal va reklamalar o'chirildi."
    )
    await callback.message.answer("🛠 Admin panel", reply_markup=admin_menu())
    await callback.answer("Tozalandi")


@router.callback_query(F.data == "totaldel:no")
async def total_delete_cancel(callback: CallbackQuery):
    await callback.message.edit_text("🔙 Bekor qilindi.")
    await callback.answer()


# ==================== FOYDALANUVCHILAR ====================
def _fmt_ts(ts):
    if not ts:
        return "—"
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))


def _user_label(u):
    name = u.get("first_name") or "Nomsiz"
    if u.get("username"):
        name += f" (@{u['username']})"
    return name


@router.callback_query(F.data.startswith("adm:users"))
async def users_list(callback: CallbackQuery):
    if not _admin(callback):
        return
    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 else 0

    ov = await db.users_overview()
    users = await db.list_users_with_stats()
    if not users:
        await callback.answer("Hozircha foydalanuvchi yo'q", show_alert=True)
        return

    page_items, page, total_pages = paginate(users, page)
    text = (
        f"👥 <b>Foydalanuvchilar</b> (sahifa {page + 1}/{total_pages})\n\n"
        f"Jami: <b>{ov['total']}</b> | "
        f"Bugun yangi: <b>+{ov['new_today']}</b>\n"
        f"Bugun aktiv: <b>{ov['active_today']}</b> | "
        f"Haftada aktiv: <b>{ov['active_week']}</b>\n\n"
        "Batafsil ko'rish uchun foydalanuvchini tanlang 👇\n"
        "(👁 — nechta video ko'rgan)"
    )
    kb = users_list_keyboard(page_items, page, total_pages)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("uinfo:"))
async def user_info(callback: CallbackQuery):
    if not _admin(callback):
        return
    _, tg_id, page = callback.data.split(":")
    tg_id, page = int(tg_id), int(page)

    u = await db.get_user(tg_id)
    if not u:
        await callback.answer("Topilmadi", show_alert=True)
        return

    st = await db.get_user_activity_stats(tg_id)
    top = await db.get_user_top_titles(tg_id)
    reacts = await db.get_user_reactions_list(tg_id)
    comments = await db.count_user_comments(tg_id)

    text = (
        f"👤 <b>{_user_label(u)}</b>\n"
        f"🆔 <code>{tg_id}</code>\n\n"
        f"📅 Qo'shilgan: {_fmt_ts(u.get('joined_at'))}\n"
        f"🕐 Oxirgi faollik: {_fmt_ts(u.get('last_seen') or st['last_at'])}\n\n"
        f"👁 Ko'rgan videolari: <b>{st['watches']}</b>\n"
        f"🎬 Qiziqqan kontentlari: <b>{st['distinct_titles']}</b>\n"
        f"💬 Izohlari: <b>{comments}</b>\n"
    )

    if top:
        text += "\n🔥 <b>Nimalarni ko'rdi / qiziqdi:</b>\n"
        for t in top:
            ic = CTYPE_ICON.get(t["ctype"], "🎬")
            text += f"  {ic} {t['name']} (<code>{t['code']}</code>) — {t['cnt']} marta\n"
    else:
        text += "\n📭 Hali hech narsa ko'rmagan.\n"

    if reacts:
        text += "\n❤️ <b>Reaksiyalari:</b>\n"
        for r in reacts:
            text += f"  {r['emoji']} {r['name']}\n"

    kb = user_detail_keyboard(page)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()


# ==================== STATISTIKA ====================
@router.callback_query(F.data == "adm:stats")
async def stats(callback: CallbackQuery):
    if not _admin(callback):
        return
    ov = await db.users_overview()
    titles = await db.list_titles()
    channels = await db.get_active_channels()
    total_views = sum(t["views"] for t in titles)
    total_eps = sum(t["ep_count"] for t in titles)
    top = sorted(titles, key=lambda t: t["views"], reverse=True)[:5]
    text = (
        f"📊 <b>Statistika</b>\n\n"
        f"👤 Foydalanuvchilar: <b>{ov['total']}</b>\n"
        f"   ├ Bugun yangi: <b>+{ov['new_today']}</b>\n"
        f"   ├ Bugun aktiv: <b>{ov['active_today']}</b>\n"
        f"   └ Haftada aktiv: <b>{ov['active_week']}</b>\n\n"
        f"🎬 Kontent: <b>{len(titles)}</b>\n"
        f"🎞 Jami qismlar: <b>{total_eps}</b>\n"
        f"👁 Jami ko'rishlar: <b>{total_views}</b>\n"
        f"📢 Aktiv kanallar: <b>{len(channels)}</b>\n"
    )
    if top and top[0]["views"]:
        text += "\n🏆 <b>Eng ko'p ko'rilganlar:</b>\n"
        for t in top:
            if not t["views"]:
                continue
            ic = CTYPE_ICON.get(t["ctype"], "🎬")
            text += f"  {ic} {t['name']} — 👁 {t['views']}\n"
    await callback.message.answer(text)
    await callback.answer()
