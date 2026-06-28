from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import database as db
from config import is_admin
from keyboards import (
    CTYPE_ICON,
    REACTIONS,
    kstat_picker,
    paginate,
    reactions_keyboard,
)

router = Router()
TG_LIMIT = 3900


class CommentFSM(StatesGroup):
    writing = State()


def _who(row):
    if row.get("first_name"):
        return row["first_name"]
    if row.get("username"):
        return f"@{row['username']}"
    return f"ID {row.get('user_id', '?')}"


# ==================== FOYDALANUVCHI: REAKSIYA ====================
@router.callback_query(F.data.startswith("rx:"))
async def react_cb(callback: CallbackQuery):
    _, tid, idx = callback.data.split(":")
    tid, idx = int(tid), int(idx)
    if idx < 0 or idx >= len(REACTIONS):
        await callback.answer()
        return
    emoji = REACTIONS[idx]
    action, _ = await db.set_reaction(
        tid, callback.from_user.id, emoji,
        callback.from_user.username, callback.from_user.first_name,
    )
    counts = await db.get_reaction_counts(tid)
    ccount = await db.count_comments(tid)
    try:
        await callback.message.edit_reply_markup(
            reply_markup=reactions_keyboard(tid, counts, ccount)
        )
    except Exception:
        pass
    await callback.answer(
        f"✅ {emoji} qabul qilindi" if action == "set" else "↩️ Reaksiya olib tashlandi"
    )


# ==================== FOYDALANUVCHI: IZOH ====================
@router.callback_query(F.data.startswith("cmt:"))
async def comment_start(callback: CallbackQuery, state: FSMContext):
    tid = int(callback.data.split(":", 1)[1])
    title = await db.get_title(tid)
    if not title:
        await callback.answer("Topilmadi", show_alert=True)
        return
    await state.set_state(CommentFSM.writing)
    await state.update_data(c_title=tid, c_name=title["name"])
    await callback.message.answer(
        f"💬 <b>{title['name']}</b> uchun izohingizni yozib yuboring.\n"
        "(bekor qilish: /bekor)"
    )
    await callback.answer()


@router.message(CommentFSM.writing, Command("bekor"))
async def comment_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🔙 Izoh bekor qilindi.")


@router.message(CommentFSM.writing, F.text & ~F.text.startswith("/"))
async def comment_save(message: Message, state: FSMContext):
    data = await state.get_data()
    await db.add_comment(
        data["c_title"], message.from_user.id,
        message.from_user.username, message.from_user.first_name,
        message.text.strip(),
    )
    await state.clear()
    await message.answer(
        f"✅ Izohingiz qabul qilindi! Rahmat. 🙏\n"
        f"(<i>{data.get('c_name', '')}</i>)"
    )


# ==================== GURUH: ADMIN STATISTIKA ====================
async def _open_picker(message: Message, mode: str, page: int = 0):
    titles = await db.list_titles()
    if not titles:
        await message.answer("Hozircha kontent yo'q.")
        return
    page_items, page, total_pages = paginate(titles, page)
    head = (
        "👍 <b>Reaksiyalarni ko'rish</b> — kinoni tanlang:"
        if mode == "rx"
        else "💬 <b>Izohlarni ko'rish</b> — kinoni tanlang:"
    )
    await message.answer(
        head, reply_markup=kstat_picker(page_items, mode, page, total_pages)
    )


@router.message(Command("like"))
@router.message(Command("reaksiyalar"))
async def reactions_cmd(message: Message):
    if not is_admin(message.from_user.id):
        return
    await _open_picker(message, "rx")


@router.message(Command("comment"))
@router.message(Command("izohlar"))
async def comments_cmd(message: Message):
    if not is_admin(message.from_user.id):
        return
    await _open_picker(message, "cmt")


@router.callback_query(F.data.startswith("kstatpage:"))
async def kstat_page(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    _, mode, page = callback.data.split(":")
    titles = await db.list_titles()
    page_items, page, total_pages = paginate(titles, int(page))
    try:
        await callback.message.edit_reply_markup(
            reply_markup=kstat_picker(page_items, mode, page, total_pages)
        )
    except Exception:
        pass
    await callback.answer()


def _clip(text):
    return text if len(text) <= TG_LIMIT else text[:TG_LIMIT] + "\n…(qisqartirildi)"


@router.callback_query(F.data.startswith("kstat:"))
async def kstat_show(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    _, mode, tid = callback.data.split(":")
    tid = int(tid)
    title = await db.get_title(tid)
    if not title:
        await callback.answer("Topilmadi", show_alert=True)
        return
    ic = CTYPE_ICON.get(title["ctype"], "🎬")

    if mode == "rx":
        counts = await db.get_reaction_counts(tid)
        detail = await db.get_reactions_detail(tid)
        total = sum(counts.values())
        text = f"{ic} <b>{title['name']}</b> — reaksiyalar\n"
        text += f"Jami: <b>{total}</b> ta\n\n"
        if counts:
            text += "📊 " + "   ".join(f"{e} {c}" for e, c in counts.items()) + "\n\n"
        if detail:
            text += "👥 <b>Kim bosgan:</b>\n"
            for d in detail:
                text += f"• {_who(d)} — {d['emoji']}\n"
        else:
            text += "Hali hech kim reaksiya bermagan."
    else:
        comments = await db.get_comments(tid)
        text = f"{ic} <b>{title['name']}</b> — izohlar ({len(comments)})\n\n"
        if comments:
            for c in comments:
                text += f"• <b>{_who(c)}</b>:\n{c['text']}\n\n"
        else:
            text += "Hali izoh yo'q."

    await callback.message.answer(_clip(text))
    await callback.answer()
