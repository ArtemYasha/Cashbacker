import calendar
from datetime import date
from typing import Optional


def reset_date_for_month(day_of_month: int, year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day_of_month, last_day))


def next_month(year: int, month: int) -> tuple[int, int]:
    if month == 12:
        return year + 1, 1
    return year, month + 1


def next_reset_date(day_of_month: int, today: Optional[date] = None) -> date:
    today = today or date.today()
    current = reset_date_for_month(day_of_month, today.year, today.month)
    if current >= today:
        return current

    year, month = next_month(today.year, today.month)
    return reset_date_for_month(day_of_month, year, month)
