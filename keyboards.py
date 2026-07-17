from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

CTYPE_ICON = {"movie": "🎬", "series": "📺", "seasons": "🎞"}
PAGE_SIZE = 10

# Video tagidagi reaksiya emojilari (tartibi muhim — callbackda indeks ishlatiladi)
REACTIONS = ["👍", "❤️", "🔥", "😂", "😮", "😢"]


def paginate(items, page):
    """items ro'yxatini sahifalaydi -> (sahifadagi elementlar, page, total_pages)."""
    total = len(items)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    return items[start:start + PAGE_SIZE], page, total_pages


def _nav_row(kb, prefix, page, total_pages):
    if total_pages <= 1:
        return
    row = []
    if page > 0:
        row.append(InlineKeyboardButton(text="⬅️", callback_data=f"{prefix}:{page - 1}"))
    row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        row.append(InlineKeyboardButton(text="➡️", callback_data=f"{prefix}:{page + 1}"))
    kb.row(*row)


def _channel_url(ch):
    if ch.get("invite_link"):
        return ch["invite_link"]
    if ch.get("username"):
        return f"https://t.me/{ch['username'].lstrip('@')}"
    return None


def subscription_keyboard(channels, code):
    kb = InlineKeyboardBuilder()
    for ch in channels:
        url = _channel_url(ch)
        if url:
            kb.row(
                InlineKeyboardButton(
                    text=f"📢 {ch.get('title') or 'Kanal'}", url=url
                )
            )
    kb.row(
        InlineKeyboardButton(text="✅ Obunani tekshirish", callback_data=f"check:{code}")
    )
    return kb.as_markup()


# ---- foydalanuvchi: serial/sezon navigatsiyasi (10 tadan) ----
def episodes_keyboard(episodes, page=0, back_title_id=None, season=0, title_id=None):
    kb = InlineKeyboardBuilder()
    page_items, page, total_pages = paginate(episodes, page)
    for ep in page_items:
        kb.button(text=f"{ep['episode']}-qism", callback_data=f"ep:{ep['id']}")
    kb.adjust(5)
    if total_pages > 1 and title_id is not None:
        _nav_row(kb, f"eppage:{title_id}:{season}", page, total_pages)
    if back_title_id is not None:
        kb.row(
            InlineKeyboardButton(
                text="🔙 Fasllar", callback_data=f"back:{back_title_id}"
            )
        )
    return kb.as_markup()


def seasons_keyboard(title_id, seasons):
    kb = InlineKeyboardBuilder()
    for s in seasons:
        kb.button(text=f"{s}-fasl", callback_data=f"se:{title_id}:{s}")
    kb.adjust(4)
    return kb.as_markup()


def related_keyboard(related):
    """Bog'liq kinolar — nom bo'yicha (serialdek '1-qism/2-qism' demaymiz)."""
    kb = InlineKeyboardBuilder()
    for t in related:
        kb.row(
            InlineKeyboardButton(
                text=f"▶️ {t['name']} ni ko'rish", callback_data=f"open:{t['id']}"
            )
        )
    return kb.as_markup()


def ad_continue_keyboard(channel_id):
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(
        text="♻️ Reklamani davom ettirish", callback_data=f"adagain:{channel_id}"
    ))
    return kb.as_markup()


def reactions_keyboard(title_id, counts, comment_count):
    """Video tagidagi reaksiya tugmalari + izoh tugmasi."""
    kb = InlineKeyboardBuilder()
    for i, e in enumerate(REACTIONS):
        c = counts.get(e, 0)
        kb.button(text=(f"{e} {c}" if c else e), callback_data=f"rx:{title_id}:{i}")
    kb.adjust(3)
    kb.row(InlineKeyboardButton(
        text=f"💬 Izoh qoldirish ({comment_count})", callback_data=f"cmt:{title_id}"
    ))
    return kb.as_markup()


def kstat_picker(titles, mode, page, total_pages):
    """Guruhda admin uchun: reaksiya/izohlarni ko'rish uchun kino tanlash."""
    kb = InlineKeyboardBuilder()
    for t in titles:
        ic = CTYPE_ICON.get(t["ctype"], "🎬")
        kb.row(InlineKeyboardButton(
            text=f"{ic} {t['name']} ({t['code']})",
            callback_data=f"kstat:{mode}:{t['id']}",
        ))
    _nav_row(kb, f"kstatpage:{mode}", page, total_pages)
    return kb.as_markup()


def user_start_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(
        text="📣 Kanalimni reklama qilish", callback_data="ad:start"
    ))
    kb.row(InlineKeyboardButton(
        text="🖼 Post reklama (video/rasm/matn)", callback_data="adpost:start"
    ))
    return kb.as_markup()


def post_approval_keyboard(pad_id):
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"padok:{pad_id}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"padno:{pad_id}"),
    )
    return kb.as_markup()


def post_admin_confirm_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ E'lon qilish (hammaga)", callback_data="padpub"),
        InlineKeyboardButton(text="❌ Bekor", callback_data="padcancel"),
    )
    return kb.as_markup()


def total_delete_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text="🗑 HA, HAMMASINI O'CHIRISH", callback_data="totaldel:yes"
        )
    )
    kb.row(InlineKeyboardButton(text="🔙 Bekor", callback_data="totaldel:no"))
    return kb.as_markup()


# ==================== ADMIN ====================
def admin_menu():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="➕ Kino/Serial qo'shish", callback_data="adm:add_content"))
    kb.row(InlineKeyboardButton(text="🎬 Kontent ro'yxati", callback_data="adm:titles:0"))
    kb.row(
        InlineKeyboardButton(text="➕ Kanal qo'shish", callback_data="adm:add_channel"),
        InlineKeyboardButton(text="📢 Kanallar", callback_data="adm:channels:0"),
    )
    kb.row(InlineKeyboardButton(text="🖼 Post reklama (e'lon)", callback_data="adpost:start"))
    kb.row(InlineKeyboardButton(text="💳 Reklama sozlamalari", callback_data="adm:adsettings"))
    kb.row(
        InlineKeyboardButton(text="👥 Foydalanuvchilar", callback_data="adm:users:0"),
        InlineKeyboardButton(text="📊 Statistika", callback_data="adm:stats"),
    )
    kb.row(InlineKeyboardButton(text="🗑 Hammasini tozalash", callback_data="adm:clear"))
    return kb.as_markup()


def content_type_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🎬 Yangi kino (yagona video)", callback_data="ctype:movie"))
    kb.row(InlineKeyboardButton(text="📺 Yangi serial (qismli)", callback_data="ctype:series"))
    kb.row(InlineKeyboardButton(text="🎞 Yangi sezonli serial", callback_data="ctype:seasons"))
    kb.row(InlineKeyboardButton(text="➕ Mavjud serialga qism qo'shish", callback_data="ctype:append"))
    return kb.as_markup()


def existing_series_keyboard(titles):
    kb = InlineKeyboardBuilder()
    for t in titles:
        ic = CTYPE_ICON.get(t["ctype"], "📺")
        kb.row(
            InlineKeyboardButton(
                text=f"{ic} {t['name']} ({t['code']})",
                callback_data=f"addto:{t['id']}",
            )
        )
    return kb.as_markup()


def skip_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⏭ O'tkazib yuborish", callback_data="skipstep"))
    return kb.as_markup()


def relation_keyboard(titles):
    kb = InlineKeyboardBuilder()
    for t in titles:
        ic = CTYPE_ICON.get(t["ctype"], "🎬")
        kb.row(
            InlineKeyboardButton(
                text=f"{ic} {t['name']} ({t['code']})",
                callback_data=f"rel:{t['id']}",
            )
        )
    kb.row(InlineKeyboardButton(text="✅ Yo'q, tugatish", callback_data="rel:none"))
    return kb.as_markup()


def more_season_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="➕ Yana fasl", callback_data="more:yes"),
        InlineKeyboardButton(text="✅ Tugatish", callback_data="more:no"),
    )
    return kb.as_markup()


def kind_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="♾ Doimiy kanal", callback_data="kind:permanent"))
    kb.row(InlineKeyboardButton(text="📣 Reklama (sponsor)", callback_data="kind:sponsor"))
    return kb.as_markup()


def limit_type_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⏱ Soat bo'yicha", callback_data="lim:hours"))
    kb.row(InlineKeyboardButton(text="👥 Obunachi soni bo'yicha", callback_data="lim:joins"))
    return kb.as_markup()


def titles_nav_keyboard(page, total_pages):
    kb = InlineKeyboardBuilder()
    _nav_row(kb, "adm:titles", page, total_pages)
    return kb.as_markup()


# ---- foydalanuvchilar ro'yxati (admin) ----
def users_list_keyboard(users, page, total_pages):
    """Har bir user uchun tugma — bosilsa batafsil ma'lumot ochiladi."""
    kb = InlineKeyboardBuilder()
    for u in users:
        name = u.get("first_name") or u.get("username") or str(u["tg_id"])
        uname = f" (@{u['username']})" if u.get("username") else ""
        kb.row(InlineKeyboardButton(
            text=f"👤 {name}{uname} — 👁 {u['watches']}",
            callback_data=f"uinfo:{u['tg_id']}:{page}",
        ))
    _nav_row(kb, "adm:users", page, total_pages)
    return kb.as_markup()


def user_detail_keyboard(page):
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(
        text="🔙 Foydalanuvchilar ro'yxati", callback_data=f"adm:users:{page}"
    ))
    return kb.as_markup()


def channels_keyboard(channels, page, total_pages):
    kb = InlineKeyboardBuilder()
    for ch in channels:
        status = "🟢" if ch["active"] else "🔴"
        label = ch.get("title") or ch.get("username") or ch["chat_id"]
        kb.row(InlineKeyboardButton(
            text=f"{status} {label}", callback_data=f"chinfo:{ch['id']}"
        ))
        toggle_txt = "🔴 O'chirish" if ch["active"] else "🟢 Yoqish"
        kb.row(
            InlineKeyboardButton(text=toggle_txt, callback_data=f"chtog:{ch['id']}:{page}"),
            InlineKeyboardButton(text="🗑 Butunlay", callback_data=f"chdel:{ch['id']}:{page}"),
        )
    _nav_row(kb, "adm:channels", page, total_pages)
    return kb.as_markup()


# ---- reklama sozlamalari (admin) ----
def ad_settings_keyboard(card, group_id):
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(
        text=f"💳 To'lov kartasi: {card or '—'}", callback_data="set:card"
    ))
    kb.row(InlineKeyboardButton(
        text=f"👥 Tekshiruv guruhi: {group_id or '—'}", callback_data="set:group"
    ))
    kb.row(InlineKeyboardButton(text="🏷 Tariflar", callback_data="set:tariffs"))
    return kb.as_markup()


def tariff_kind_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⏱ Soatlik tarif qo'shish", callback_data="tnew:hours"))
    kb.row(InlineKeyboardButton(text="👥 Obunachi tarif qo'shish", callback_data="tnew:joins"))
    return kb.as_markup()


def tariffs_admin_keyboard(tariffs):
    kb = InlineKeyboardBuilder()
    for t in tariffs:
        unit = "soat" if t["kind"] == "hours" else "obunachi"
        kb.row(
            InlineKeyboardButton(
                text=f"{t['value']} {unit} — {t['price']} so'm", callback_data="noop"
            ),
            InlineKeyboardButton(text="🗑", callback_data=f"tdel:{t['id']}"),
        )
    kb.row(InlineKeyboardButton(text="➕ Yangi tarif", callback_data="tadd"))
    return kb.as_markup()


# ---- foydalanuvchi reklama oqimi ----
def ad_kind_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⏱ Soat bo'yicha", callback_data="adkind:hours"))
    kb.row(InlineKeyboardButton(text="👥 Obunachi soni bo'yicha", callback_data="adkind:joins"))
    return kb.as_markup()


def ad_tariffs_keyboard(tariffs):
    kb = InlineKeyboardBuilder()
    for t in tariffs:
        unit = "soat" if t["kind"] == "hours" else "obunachi"
        kb.row(InlineKeyboardButton(
            text=f"{t['value']} {unit} — {t['price']} so'm",
            callback_data=f"adtarif:{t['id']}",
        ))
    return kb.as_markup()


def ad_approval_keyboard(req_id):
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"adok:{req_id}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"adno:{req_id}"),
    )
    return kb.as_markup()


# ---- tozalash tasdiqi ----
def clear_menu_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🗑 Barcha kontent (kino/serial)", callback_data="clr:content"))
    kb.row(InlineKeyboardButton(text="🗑 Barcha kanallar", callback_data="clr:channels"))
    return kb.as_markup()


def clear_confirm_keyboard(what):
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ Ha, o'chirish", callback_data=f"clrok:{what}"),
        InlineKeyboardButton(text="🔙 Bekor", callback_data="clrno"),
    )
    return kb.as_markup()
