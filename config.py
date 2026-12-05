import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
DB_PATH = os.environ.get("DB_PATH", "deadlines.db")
PORT = int(os.environ.get("PORT", "0"))  # set on hosts that need a web port

# All human-facing times are IST. The server clock (usually UTC) is never trusted
# for "what time is it here" - we always convert explicitly.
IST = ZoneInfo("Asia/Kolkata")

EVENING_REMINDER_HOUR = 20   # 8 PM IST the day before
HOURS_BEFORE_REMINDER = 2
WEEKLY_SUMMARY_WEEKDAY = 6   # Sunday
WEEKLY_SUMMARY_HOUR = 19     # 7 PM IST