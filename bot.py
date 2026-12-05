"""Class Reminder Bot - Telegram bot for class group deadlines.

Commands
  /add <text>     e.g. /add DBMS file due Friday 5pm   (asks to confirm)
  /list           upcoming deadlines for THIS group
  /delete <id>    only the person who added it, or a group admin
  /week           deadlines in the next 7 days
  /help
"""
import html
import logging
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType, ParseMode
from telegram.error import Forbidden, BadRequest
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
)

import db
from config import (
    BOT_TOKEN, IST, PORT, WEEKLY_SUMMARY_HOUR, WEEKLY_SUMMARY_WEEKDAY,
)
from dateparse import ParseError, parse_deadline
from reminders import due_actions, initial_flags

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger("bot")


def fmt(dt_ist: datetime) -> str:
    return dt_ist.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def name_of(user) -> str:
    return user.first_name or user.username or "someone"


def deadline_line(row) -> str:
    due = db.from_utc_str(row["due_utc"])
    return f"#{row['id']} · <b>{html.escape(row['title'])}</b> — {fmt(due)}"


# ---------------- commands ----------------
HELP = (
    "<b>Class Reminder Bot</b>\n\n"
    "/add DBMS file due Friday 5pm — add a deadline\n"
    "/list — upcoming deadlines\n"
    "/week — next 7 days\n"
    "/delete 12 — delete deadline #12 (creator or admin)\n\n"
    "I understand: today/aaj, tomorrow/kal, parso, fri / next friday, "
    "12/11 (DD/MM), 20 dec, in 3 days, 5pm, 17:30, subah, shaam, raat.\n"
    "Reminders go out at 8 PM the evening before and 2 hours before. All times IST."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db.register_chat(update.effective_chat.id)
    await update.message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, user = update.effective_chat, update.effective_user
    db.register_chat(chat.id)
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text("Usage: /add DBMS file due Friday 5pm")
        return
    try:
        title, due, notes = parse_deadline(text, datetime.now(IST))
    except ParseError as e:
        await update.message.reply_text(str(e))
        return

    pid = db.add_pending(chat.id, user.id, name_of(user), title, due)
    note_txt = "".join(f"\n<i>({html.escape(n)})</i>" for n in notes)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Save", callback_data=f"ok:{pid}"),
        InlineKeyboardButton("❌ Cancel", callback_data=f"no:{pid}"),
    ]])
    await update.message.reply_text(
        f"Save this deadline?\n\n<b>{html.escape(title)}</b>\n🗓 {fmt(due)}{note_txt}",
        parse_mode=ParseMode.HTML, reply_markup=kb,
    )


async def confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    chat_id = q.message.chat.id
    action, pid = q.data.split(":")
    row = db.get_pending(int(pid), chat_id)
    if not row:
        await q.answer("This request has expired.")
        return
    if q.from_user.id != row["user_id"]:
        await q.answer("Only the person who typed /add can confirm this.", show_alert=True)
        return
    db.pop_pending(int(pid), chat_id)
    await q.answer()

    if action == "no":
        await q.edit_message_text("Cancelled. Try /add again with the right date.")
        return

    due = db.from_utc_str(row["due_utc"])
    now = datetime.now(IST)
    if due <= now:
        await q.edit_message_text("That time has already passed, so I didn't save it.")
        return
    sent_ev, sent_2h = initial_flags(due, now)
    did = db.add_deadline(chat_id, row["title"], due, row["user_id"], row["user_name"],
                          sent_ev, sent_2h)
    await q.edit_message_text(
        f"✅ Saved #{did}: <b>{html.escape(row['title'])}</b> — {fmt(due)}\n"
        f"Added by {html.escape(row['user_name'] or '')}",
        parse_mode=ParseMode.HTML,
    )


async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db.register_chat(update.effective_chat.id)
    rows = db.upcoming(update.effective_chat.id)
    if not rows:
        await update.message.reply_text("No upcoming deadlines 🎉")
        return
    body = "\n".join(deadline_line(r) for r in rows)
    await update.message.reply_text(f"<b>Upcoming</b>\n\n{body}", parse_mode=ParseMode.HTML)


async def week_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(week_text(update.effective_chat.id) or
                                    "Nothing due in the next 7 days 🎉",
                                    parse_mode=ParseMode.HTML)


def week_text(chat_id: int) -> str | None:
    until = db.to_utc_str(datetime.now(timezone.utc) + timedelta(days=7))
    rows = db.upcoming(chat_id, until)
    if not rows:
        return None
    return "<b>📅 This week</b>\n\n" + "\n".join(deadline_line(r) for r in rows)


async def is_admin(context, chat, user_id: int) -> bool:
    if chat.type == ChatType.PRIVATE:
        return True
    try:
        member = await context.bot.get_chat_member(chat.id, user_id)
        return member.status in ("administrator", "creator")
    except BadRequest:
        return False


async def delete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, user = update.effective_chat, update.effective_user
    if not context.args or not context.args[0].lstrip("#").isdigit():
        await update.message.reply_text("Usage: /delete 12   (see ids with /list)")
        return
    did = int(context.args[0].lstrip("#"))
    row = db.get_deadline(did, chat.id)   # scoped to this chat: can't touch other groups
    if not row:
        await update.message.reply_text(f"No deadline #{did} in this group.")
        return
    if row["created_by"] != user.id and not await is_admin(context, chat, user.id):
        await update.message.reply_text(
            "Only the person who added this deadline or a group admin can delete it.")
        return
    db.delete_deadline(did, chat.id)
    await update.message.reply_text(f"🗑 Deleted #{did}: {row['title']}")


# ---------------- scheduler ----------------
async def tick(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute. All state is in the DB, so restarts are safe:
    after waking up it sends anything still useful and skips stale reminders."""
    now = datetime.now(IST)
    for row in db.unsent_future():
        due = db.from_utc_str(row["due_utc"])
        for column, action in due_actions(due, bool(row["sent_evening"]),
                                          bool(row["sent_2h"]), now):
            if action == "send":
                if column == "sent_evening":
                    msg = f"🔔 Reminder: <b>{html.escape(row['title'])}</b> is due tomorrow, {fmt(due)}"
                else:
                    msg = f"⏰ 2 hours left: <b>{html.escape(row['title'])}</b> is due at {due:%I:%M %p}"
                try:
                    await context.bot.send_message(row["chat_id"], msg, parse_mode=ParseMode.HTML)
                except Forbidden:
                    log.warning("Bot removed from chat %s", row["chat_id"])
                except Exception:
                    log.exception("Send failed for #%s, will retry next tick", row["id"])
                    continue  # don't mark - retry in a minute
            db.mark_sent(row["id"], column)

    # Sunday evening weekly summary
    if now.weekday() == WEEKLY_SUMMARY_WEEKDAY and now.hour >= WEEKLY_SUMMARY_HOUR:
        today = now.date().isoformat()
        for chat in db.all_chats():
            if chat["last_summary_date"] == today:
                continue
            text = week_text(chat["chat_id"])
            if text:
                try:
                    await context.bot.send_message(chat["chat_id"], text, parse_mode=ParseMode.HTML)
                except Exception:
                    log.exception("Summary failed for %s", chat["chat_id"])
            db.set_summary_date(chat["chat_id"], today)

    # housekeeping: drop deadlines that ended over a week ago, stale confirmations
    if now.minute == 0:
        db.cleanup(db.to_utc_str(datetime.now(timezone.utc) - timedelta(days=7)))


# ---------------- keep-alive for free hosts ----------------
class Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def start_keepalive():
    if PORT:
        server = HTTPServer(("0.0.0.0", PORT), Ping)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("Keep-alive server on port %s", PORT)


def main():
    if not BOT_TOKEN:
        raise SystemExit("Set BOT_TOKEN in .env")
    db.init()
    start_keepalive()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("add", add))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("week", week_cmd))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CallbackQueryHandler(confirm, pattern=r"^(ok|no):\d+$"))
    app.job_queue.run_repeating(tick, interval=60, first=5)
    log.info("Bot started")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()