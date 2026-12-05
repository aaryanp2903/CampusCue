"""Pure reminder logic (no Telegram here, so it is easy to test)."""
from datetime import datetime, timedelta, time

from config import IST, EVENING_REMINDER_HOUR, HOURS_BEFORE_REMINDER


def evening_time(due_ist: datetime) -> datetime:
    """8 PM IST on the day before the deadline."""
    day_before = due_ist.date() - timedelta(days=1)
    return datetime.combine(day_before, time(EVENING_REMINDER_HOUR, 0), IST)


def before_time(due_ist: datetime) -> datetime:
    return due_ist - timedelta(hours=HOURS_BEFORE_REMINDER)


def initial_flags(due_ist: datetime, now_ist: datetime):
    """When a deadline is added, skip reminders whose time has already passed."""
    sent_evening = evening_time(due_ist) <= now_ist or evening_time(due_ist) >= before_time(due_ist)
    sent_2h = before_time(due_ist) <= now_ist
    return sent_evening, sent_2h


def due_actions(due_ist: datetime, sent_evening: bool, sent_2h: bool, now_ist: datetime):
    """Return list of (column, action) where action is 'send' or 'skip'.

    'skip' = the window was missed (e.g. bot was asleep past the next reminder),
    so mark it done without sending a stale message.
    """
    actions = []
    ev, b2 = evening_time(due_ist), before_time(due_ist)
    if not sent_evening and now_ist >= ev:
        # if we are already inside the 2-hour window, the 2h reminder covers it
        actions.append(("sent_evening", "send" if now_ist < b2 else "skip"))
    if not sent_2h and now_ist >= b2:
        actions.append(("sent_2h", "send" if now_ist < due_ist else "skip"))
    return actions