import asyncio
import datetime
import logging
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)

import database as db
import handlers_admin
import handlers_ads
import handlers_react
import handlers_user
from config import ADMIN_IDS, BOT_TOKEN
from keyboards import ad_continue_keyboard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def _fmt_ts(ts):
    if not ts:
        return "—"
    return datetime.datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


async def expiry_worker(bot: Bot):
    """Har 60s: vaqti tugagan reklamani o'chiradi va egasiga statistika yuboradi."""
    while True:
        try:
            await db.deactivate_expired()
            finished = await db.get_finished_unnotified()
            for ch in finished:
                start = _fmt_ts(ch.get("added_at"))
                end = _fmt_ts(ch.get("expires_at") or int(time.time()))
                joins = ch.get("current_joins", 0) or 0

                owner = ch.get("owner_id")
                if owner:
                    try:
                        await bot.send_message(
                            owner,
                            f"✅ <b>Reklamangiz yakunlandi!</b>\n\n"
                            f"📢 Kanal: <b>{ch['title']}</b>\n"
                            f"👥 Jami <b>{joins}</b> ta obunachi keltirdi\n"
                            f"🕒 Faol bo'lgan davr:\n   {start} — {end}\n\n"
                            f"Yana reklama qilmoqchimisiz? Quyidagi tugmani bosing 👇",
                            reply_markup=ad_continue_keyboard(ch["id"]),
                        )
                    except Exception:
                        pass

                for admin_id in ADMIN_IDS:
                    try:
                        await bot.send_message(
                            admin_id,
                            f"⏱ Reklama yakunlandi: <b>{ch['title']}</b>\n"
                            f"👥 {joins} obunachi · {start} — {end}",
                        )
                    except Exception:
                        pass

                await db.mark_notified(ch["id"])
        except Exception as e:
            logging.error("expiry_worker xato: %s", e)
        await asyncio.sleep(60)


async def setup_commands(bot: Bot):
    """Chat turiga qarab buyruqlar menyusi: oddiy foydalanuvchi va admin."""
    user_cmds = [
        BotCommand(command="start", description="🎬 Boshlash"),
        BotCommand(command="reklama", description="📣 Kanalni reklama qilish"),
    ]
    await bot.set_my_commands(user_cmds, scope=BotCommandScopeDefault())

    admin_cmds = user_cmds + [
        BotCommand(command="admin", description="🛠 Admin panel"),
        BotCommand(command="panel", description="🛠 Admin panel"),
        BotCommand(command="like", description="👍 Kino reaksiyalari"),
        BotCommand(command="comment", description="💬 Kino izohlari"),
        BotCommand(command="id", description="🆔 Chat ID (guruhda)"),
        BotCommand(command="total_delete", description="🗑 Hammasini o'chirish"),
    ]
    for admin_id in ADMIN_IDS:
        try:
            await bot.set_my_commands(
                admin_cmds, scope=BotCommandScopeChat(chat_id=admin_id)
            )
        except Exception as e:
            logging.warning("Admin %s uchun menyu o'rnatilmadi: %s", admin_id, e)


async def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "❌ BOT_TOKEN topilmadi! .env faylini to'ldiring (.env.example ga qarang)."
        )
    if not ADMIN_IDS:
        logging.warning("⚠️ ADMIN_IDS bo'sh — admin panel ishlamaydi!")

    await db.init_db()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    # Admin va reklama routerlari birinchi (FSM/buyruqlar ustuvor bo'lishi uchun),
    # user router (catch-all kod) eng oxirida.
    dp.include_router(handlers_admin.router)
    dp.include_router(handlers_ads.router)
    dp.include_router(handlers_react.router)
    dp.include_router(handlers_user.router)

    asyncio.create_task(expiry_worker(bot))

    await setup_commands(bot)
    logging.info("🤖 Bot ishga tushdi...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Bot to'xtatildi.")
