import time

import aiosqlite

from config import DB_PATH


async def _ensure_column(db, table, column, ddl):
    """Mavjud bazaga yangi ustun qo'shadi (ma'lumotlar yo'qolmaydi)."""
    cur = await db.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in await cur.fetchall()]
    if column not in cols:
        await db.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS titles (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                code            TEXT UNIQUE NOT NULL,
                ctype           TEXT NOT NULL,          -- movie | series | seasons
                name            TEXT,
                caption         TEXT,
                banner_file_id  TEXT,
                views           INTEGER DEFAULT 0,
                added_at        INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS episodes (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                title_id  INTEGER NOT NULL,
                season    INTEGER DEFAULT 0,
                episode   INTEGER DEFAULT 1,
                file_id   TEXT NOT NULL,
                added_at  INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS relations (
                title_id    INTEGER NOT NULL,
                related_id  INTEGER NOT NULL,
                PRIMARY KEY (title_id, related_id)
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS channels (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id       TEXT NOT NULL,
                username      TEXT,
                title         TEXT,
                invite_link   TEXT,
                kind          TEXT DEFAULT 'permanent',
                expires_at    INTEGER,
                target_joins  INTEGER,
                current_joins INTEGER DEFAULT 0,
                active        INTEGER DEFAULT 1,
                added_at      INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id       INTEGER PRIMARY KEY,
                username    TEXT,
                first_name  TEXT,
                joined_at   INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS sponsor_joins (
                channel_id  INTEGER,
                user_id     INTEGER,
                PRIMARY KEY (channel_id, user_id)
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key    TEXT PRIMARY KEY,
                value  TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS tariffs (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                kind      TEXT NOT NULL,        -- hours | joins
                value     INTEGER NOT NULL,     -- soat soni yoki obunachi soni
                price     TEXT NOT NULL,        -- narx matni (so'm)
                added_at  INTEGER
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS ad_requests (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER,
                username      TEXT,
                chat_id       TEXT,
                ch_title      TEXT,
                ch_username   TEXT,
                ch_invite     TEXT,
                tariff_id     INTEGER,
                kind          TEXT,
                value         INTEGER,
                price         TEXT,
                screenshot    TEXT,
                status        TEXT DEFAULT 'review',  -- review | approved | rejected
                group_msg_id  INTEGER,
                reason        TEXT,
                created_at    INTEGER
            )
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS reactions (
                title_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                emoji       TEXT NOT NULL,
                username    TEXT,
                first_name  TEXT,
                created_at  INTEGER,
                PRIMARY KEY (title_id, user_id)
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title_id    INTEGER NOT NULL,
                user_id     INTEGER,
                username    TEXT,
                first_name  TEXT,
                text        TEXT,
                created_at  INTEGER
            )
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS post_ads (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER,
                username      TEXT,
                media_type    TEXT,        -- photo|video|animation|video_note|text
                file_id       TEXT,
                text          TEXT,
                screenshot    TEXT,
                status        TEXT DEFAULT 'review',  -- review|approved|rejected
                group_msg_id  INTEGER,
                reason        TEXT,
                created_at    INTEGER
            )
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS activity (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                title_id    INTEGER,
                action      TEXT NOT NULL,      -- watch | open
                created_at  INTEGER
            )
            """
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_activity_user ON activity(user_id)"
        )

        # --- Eski bazalar uchun migratsiya (ustunlar yetishmasa qo'shamiz) ---
        await _ensure_column(db, "titles", "caption", "caption TEXT")
        await _ensure_column(db, "titles", "banner_file_id", "banner_file_id TEXT")
        await _ensure_column(db, "titles", "duration", "duration TEXT")
        await _ensure_column(db, "titles", "video_desc", "video_desc TEXT")
        await _ensure_column(db, "channels", "owner_id", "owner_id INTEGER")
        await _ensure_column(db, "channels", "finished", "finished INTEGER DEFAULT 0")
        await _ensure_column(db, "channels", "notified", "notified INTEGER DEFAULT 0")
        await _ensure_column(db, "users", "last_seen", "last_seen INTEGER")

        await db.commit()


# ---------------- USERS ----------------
async def add_user(tg_id, username, first_name):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (tg_id, username, first_name, joined_at) "
            "VALUES (?, ?, ?, ?)",
            (tg_id, username, first_name, int(time.time())),
        )
        await db.commit()


async def touch_user(tg_id, username, first_name):
    """Userni ro'yxatga oladi (bor bo'lsa ism/username yangilanadi) + last_seen."""
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO users (tg_id, username, first_name, joined_at, last_seen) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(tg_id) DO UPDATE SET username = excluded.username, "
            "first_name = excluded.first_name, last_seen = excluded.last_seen",
            (tg_id, username, first_name, now, now),
        )
        await db.commit()


async def count_users():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        return (await cur.fetchone())[0]


# ---------------- ACTIVITY (kim nimani ko'rdi) ----------------
async def log_activity(user_id, title_id, action):
    """action: 'watch' (video ko'rdi) | 'open' (kontentga qiziqdi/ochdi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO activity (user_id, title_id, action, created_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, title_id, action, int(time.time())),
        )
        await db.commit()


async def users_overview():
    """Umumiy raqamlar: jami, bugun yangi, bugun/hafta aktiv."""
    now = int(time.time())
    day_ago = now - 86400
    week_ago = now - 7 * 86400
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        total = (await cur.fetchone())[0]
        cur = await db.execute(
            "SELECT COUNT(*) FROM users WHERE joined_at >= ?", (day_ago,)
        )
        new_today = (await cur.fetchone())[0]
        cur = await db.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen >= ?", (day_ago,)
        )
        active_today = (await cur.fetchone())[0]
        cur = await db.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen >= ?", (week_ago,)
        )
        active_week = (await cur.fetchone())[0]
        return {
            "total": total,
            "new_today": new_today,
            "active_today": active_today,
            "active_week": active_week,
        }


async def list_users_with_stats():
    """Barcha userlar + ko'rishlar soni (oxirgi faollik bo'yicha tartiblangan)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT u.tg_id, u.username, u.first_name, u.joined_at, u.last_seen, "
            " (SELECT COUNT(*) FROM activity a "
            "  WHERE a.user_id = u.tg_id AND a.action = 'watch') AS watches, "
            " (SELECT COUNT(DISTINCT a.title_id) FROM activity a "
            "  WHERE a.user_id = u.tg_id) AS titles_cnt "
            "FROM users u "
            "ORDER BY COALESCE(u.last_seen, u.joined_at) DESC"
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_user(tg_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_user_activity_stats(tg_id):
    """User bo'yicha: nechta ko'rdi, nechta kontentga qiziqdi, oxirgi faollik."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT "
            " SUM(CASE WHEN action = 'watch' THEN 1 ELSE 0 END), "
            " SUM(CASE WHEN action = 'open' THEN 1 ELSE 0 END), "
            " COUNT(DISTINCT title_id), MAX(created_at) "
            "FROM activity WHERE user_id = ?",
            (tg_id,),
        )
        w, o, d, last = await cur.fetchone()
        return {
            "watches": w or 0,
            "opens": o or 0,
            "distinct_titles": d or 0,
            "last_at": last,
        }


async def get_user_top_titles(tg_id, limit=5):
    """User eng ko'p ko'rgan/qiziqqan kontentlar (nomi + necha marta)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT t.name, t.code, t.ctype, COUNT(*) AS cnt "
            "FROM activity a JOIN titles t ON t.id = a.title_id "
            "WHERE a.user_id = ? "
            "GROUP BY a.title_id ORDER BY cnt DESC, MAX(a.created_at) DESC "
            "LIMIT ?",
            (tg_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_user_reactions_list(tg_id, limit=5):
    """User qo'ygan reaksiyalar (emoji + kontent nomi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT r.emoji, t.name FROM reactions r "
            "JOIN titles t ON t.id = r.title_id "
            "WHERE r.user_id = ? ORDER BY r.created_at DESC LIMIT ?",
            (tg_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_user_comments(tg_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM comments WHERE user_id = ?", (tg_id,)
        )
        return (await cur.fetchone())[0]


async def all_user_ids():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT tg_id FROM users")
        return [r[0] for r in await cur.fetchall()]


# ---------------- TITLES ----------------
async def add_title(code, ctype, name, caption=None, banner_file_id=None,
                    duration=None, video_desc=None):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO titles "
            "(code, ctype, name, caption, banner_file_id, duration, video_desc, added_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code, ctype, name, caption, banner_file_id, duration, video_desc,
             int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def get_title_by_code(code):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM titles WHERE code = ?", (code,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_title(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM titles WHERE id = ?", (title_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def code_exists(code):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM titles WHERE code = ?", (code,))
        return await cur.fetchone() is not None


async def list_titles():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT t.*, COUNT(e.id) AS ep_count "
            "FROM titles t LEFT JOIN episodes e ON e.title_id = t.id "
            "GROUP BY t.id ORDER BY t.id DESC"
        )
        return [dict(r) for r in await cur.fetchall()]


async def titles_by_type(*ctypes):
    placeholders = ",".join("?" for _ in ctypes)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM titles WHERE ctype IN ({placeholders}) ORDER BY id DESC",
            ctypes,
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_title_by_code(code):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id FROM titles WHERE code = ?", (code,))
        row = await cur.fetchone()
        if not row:
            return False
        tid = row[0]
        await db.execute("DELETE FROM episodes WHERE title_id = ?", (tid,))
        await db.execute(
            "DELETE FROM relations WHERE title_id = ? OR related_id = ?", (tid, tid)
        )
        await db.execute("DELETE FROM reactions WHERE title_id = ?", (tid,))
        await db.execute("DELETE FROM comments WHERE title_id = ?", (tid,))
        await db.execute("DELETE FROM titles WHERE id = ?", (tid,))
        await db.commit()
        return True


async def increment_views(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE titles SET views = views + 1 WHERE id = ?", (title_id,)
        )
        await db.commit()


# ---------------- RELATIONS (kino davomi) ----------------
async def add_relation(a_id, b_id):
    if a_id == b_id:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO relations (title_id, related_id) VALUES (?, ?)",
            (a_id, b_id),
        )
        await db.execute(
            "INSERT OR IGNORE INTO relations (title_id, related_id) VALUES (?, ?)",
            (b_id, a_id),
        )
        await db.commit()


async def get_related(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT t.* FROM relations r JOIN titles t ON t.id = r.related_id "
            "WHERE r.title_id = ? ORDER BY t.id",
            (title_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


# ---------------- EPISODES ----------------
async def add_episode(title_id, season, episode, file_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO episodes (title_id, season, episode, file_id, added_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (title_id, season, episode, file_id, int(time.time())),
        )
        await db.commit()


async def next_episode_number(title_id, season):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COALESCE(MAX(episode), 0) + 1 FROM episodes "
            "WHERE title_id = ? AND season = ?",
            (title_id, season),
        )
        return (await cur.fetchone())[0]


async def get_episodes(title_id, season=None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if season is None:
            cur = await db.execute(
                "SELECT * FROM episodes WHERE title_id = ? ORDER BY episode",
                (title_id,),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM episodes WHERE title_id = ? AND season = ? "
                "ORDER BY episode",
                (title_id, season),
            )
        return [dict(r) for r in await cur.fetchall()]


async def get_seasons(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT season FROM episodes WHERE title_id = ? ORDER BY season",
            (title_id,),
        )
        return [r[0] for r in await cur.fetchall()]


async def get_episode(episode_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_single_episode(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM episodes WHERE title_id = ? ORDER BY id LIMIT 1",
            (title_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


# ---------------- CHANNELS ----------------
async def add_channel(
    chat_id, username, title, invite_link, kind="permanent",
    expires_at=None, target_joins=None, owner_id=None,
):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO channels "
            "(chat_id, username, title, invite_link, kind, expires_at, "
            " target_joins, current_joins, active, added_at, owner_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)",
            (str(chat_id), username, title, invite_link, kind,
             expires_at, target_joins, int(time.time()), owner_id),
        )
        await db.commit()
        return cur.lastrowid


async def get_active_channels():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM channels WHERE active = 1 ORDER BY id")
        return [dict(r) for r in await cur.fetchall()]


async def list_channels():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM channels ORDER BY id DESC")
        return [dict(r) for r in await cur.fetchall()]


async def get_channel(channel_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM channels WHERE id = ?", (channel_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_channel(channel_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
        await db.execute(
            "DELETE FROM sponsor_joins WHERE channel_id = ?", (channel_id,)
        )
        await db.commit()


async def register_sponsor_join(channel_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO sponsor_joins (channel_id, user_id) VALUES (?, ?)",
            (channel_id, user_id),
        )
        if cur.rowcount == 0:
            await db.commit()
            return False
        await db.execute(
            "UPDATE channels SET current_joins = current_joins + 1 WHERE id = ?",
            (channel_id,),
        )
        cur2 = await db.execute(
            "SELECT current_joins, target_joins FROM channels WHERE id = ?",
            (channel_id,),
        )
        row = await cur2.fetchone()
        if row and row[1] is not None and row[0] >= row[1]:
            await db.execute(
                "UPDATE channels SET active = 0, finished = 1 WHERE id = ?",
                (channel_id,),
            )
        await db.commit()
        return True


async def deactivate_expired():
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM channels WHERE active = 1 AND kind = 'sponsor' "
            "AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        )
        expired = [dict(r) for r in await cur.fetchall()]
        if expired:
            await db.execute(
                "UPDATE channels SET active = 0, finished = 1 "
                "WHERE active = 1 AND kind = 'sponsor' "
                "AND expires_at IS NOT NULL AND expires_at <= ?",
                (now,),
            )
            await db.commit()
        return expired


async def get_finished_unnotified():
    """Tabiiy tugagan (vaqt/obunachi) va egasiga hali xabar berilmagan reklamalar."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM channels WHERE finished = 1 AND "
            "(notified IS NULL OR notified = 0) AND owner_id IS NOT NULL"
        )
        return [dict(r) for r in await cur.fetchall()]


async def mark_notified(channel_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE channels SET notified = 1 WHERE id = ?", (channel_id,)
        )
        await db.commit()


async def set_channel_active(channel_id, active):
    async with aiosqlite.connect(DB_PATH) as db:
        if active:
            # qayta yoqilsa — tugagan/xabarlangan holatini tozalaymiz
            await db.execute(
                "UPDATE channels SET active = 1, finished = 0, notified = 0 "
                "WHERE id = ?",
                (channel_id,),
            )
        else:
            await db.execute(
                "UPDATE channels SET active = 0 WHERE id = ?", (channel_id,)
            )
        await db.commit()


# ---------------- BULK CLEAR ----------------
async def clear_all_content():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM episodes")
        await db.execute("DELETE FROM relations")
        await db.execute("DELETE FROM reactions")
        await db.execute("DELETE FROM comments")
        await db.execute("DELETE FROM titles")
        await db.commit()


async def clear_all_channels():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM channels")
        await db.execute("DELETE FROM sponsor_joins")
        await db.commit()


# ---------------- SETTINGS ----------------
async def get_setting(key, default=None):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key, value):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        await db.commit()


# ---------------- TARIFFS ----------------
async def add_tariff(kind, value, price):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO tariffs (kind, value, price, added_at) VALUES (?, ?, ?, ?)",
            (kind, value, price, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def list_tariffs(kind=None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if kind:
            cur = await db.execute(
                "SELECT * FROM tariffs WHERE kind = ? ORDER BY value", (kind,)
            )
        else:
            cur = await db.execute("SELECT * FROM tariffs ORDER BY kind, value")
        return [dict(r) for r in await cur.fetchall()]


async def get_tariff(tariff_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM tariffs WHERE id = ?", (tariff_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_tariff(tariff_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM tariffs WHERE id = ?", (tariff_id,))
        await db.commit()


# ---------------- AD REQUESTS ----------------
async def add_ad_request(user_id, username, chat_id, ch_title, ch_username,
                         ch_invite, tariff_id, kind, value, price):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO ad_requests "
            "(user_id, username, chat_id, ch_title, ch_username, ch_invite, "
            " tariff_id, kind, value, price, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'review', ?)",
            (user_id, username, str(chat_id), ch_title, ch_username, ch_invite,
             tariff_id, kind, value, price, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def get_ad_request(req_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM ad_requests WHERE id = ?", (req_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_ad_screenshot(req_id, file_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE ad_requests SET screenshot = ? WHERE id = ?", (file_id, req_id)
        )
        await db.commit()


async def set_ad_group_msg(req_id, msg_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE ad_requests SET group_msg_id = ? WHERE id = ?", (msg_id, req_id)
        )
        await db.commit()


async def set_ad_status(req_id, status, reason=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE ad_requests SET status = ?, reason = ? WHERE id = ?",
            (status, reason, req_id),
        )
        await db.commit()


# ---------------- REACTIONS ----------------
async def set_reaction(title_id, user_id, emoji, username=None, first_name=None):
    """Reaksiyani almashtiradi/o'chiradi. ('set'|'removed', emoji|None) qaytaradi."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT emoji FROM reactions WHERE title_id = ? AND user_id = ?",
            (title_id, user_id),
        )
        row = await cur.fetchone()
        if row and row[0] == emoji:
            await db.execute(
                "DELETE FROM reactions WHERE title_id = ? AND user_id = ?",
                (title_id, user_id),
            )
            await db.commit()
            return "removed", None
        await db.execute(
            "INSERT INTO reactions (title_id, user_id, emoji, username, first_name, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(title_id, user_id) DO UPDATE SET "
            "emoji = excluded.emoji, username = excluded.username, "
            "first_name = excluded.first_name, created_at = excluded.created_at",
            (title_id, user_id, emoji, username, first_name, int(time.time())),
        )
        await db.commit()
        return "set", emoji


async def get_reaction_counts(title_id):
    """{emoji: count} (kamayish tartibida)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT emoji, COUNT(*) FROM reactions WHERE title_id = ? "
            "GROUP BY emoji ORDER BY COUNT(*) DESC",
            (title_id,),
        )
        return {r[0]: r[1] for r in await cur.fetchall()}


async def get_user_reaction(title_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT emoji FROM reactions WHERE title_id = ? AND user_id = ?",
            (title_id, user_id),
        )
        row = await cur.fetchone()
        return row[0] if row else None


async def get_reactions_detail(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT user_id, emoji, username, first_name FROM reactions "
            "WHERE title_id = ? ORDER BY created_at",
            (title_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


# ---------------- COMMENTS ----------------
async def add_comment(title_id, user_id, username, first_name, text):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO comments "
            "(title_id, user_id, username, first_name, text, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title_id, user_id, username, first_name, text, int(time.time())),
        )
        await db.commit()


async def get_comments(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM comments WHERE title_id = ? ORDER BY created_at",
            (title_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_comments(title_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM comments WHERE title_id = ?", (title_id,)
        )
        return (await cur.fetchone())[0]


# ---------------- POST ADS (video/rasm/matn reklama) ----------------
async def add_post_ad(user_id, username, media_type, file_id, text, status="review"):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO post_ads "
            "(user_id, username, media_type, file_id, text, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, username, media_type, file_id, text, status, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def get_post_ad(pad_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM post_ads WHERE id = ?", (pad_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_post_ad_screenshot(pad_id, file_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE post_ads SET screenshot = ? WHERE id = ?", (file_id, pad_id)
        )
        await db.commit()


async def set_post_ad_group_msg(pad_id, msg_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE post_ads SET group_msg_id = ? WHERE id = ?", (msg_id, pad_id)
        )
        await db.commit()


async def set_post_ad_status(pad_id, status, reason=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE post_ads SET status = ?, reason = ? WHERE id = ?",
            (status, reason, pad_id),
        )
        await db.commit()


# ---------------- TO'LIQ TOZALASH ----------------
async def total_wipe():
    """Barcha kontent, kanal va reklamalarni o'chiradi (users va settings qoladi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        for t in ("episodes", "relations", "reactions", "comments", "titles",
                  "channels", "sponsor_joins", "ad_requests", "post_ads"):
            await db.execute(f"DELETE FROM {t}")
        await db.commit()
