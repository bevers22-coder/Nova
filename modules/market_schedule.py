from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


_NEW_YORK = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class MarketSchedule:
    status: str
    current: datetime
    event_label: str
    event_at: datetime
    seconds_to_event: int


def get_us_market_schedule(current: datetime | None = None) -> MarketSchedule:
    if current is None:
        current = datetime.now(_NEW_YORK)
    elif current.tzinfo is None:
        current = current.replace(tzinfo=_NEW_YORK)
    else:
        current = current.astimezone(_NEW_YORK)

    minute_of_day = current.hour * 60 + current.minute
    market_open = 9 * 60 + 30
    market_close = 16 * 60

    if current.weekday() < 5 and market_open <= minute_of_day < market_close:
        status = "OPEN"
        event_label = "CLOSES IN"
        event_at = current.replace(
            hour=16, minute=0, second=0, microsecond=0
        )
    else:
        if current.weekday() < 5 and minute_of_day < market_open:
            event_date = current.date()
        else:
            event_date = current.date() + timedelta(days=1)
        while event_date.weekday() >= 5:
            event_date += timedelta(days=1)
        status = (
            "PRE-MARKET"
            if current.weekday() < 5 and 4 * 60 <= minute_of_day < market_open
            else "AFTER-HOURS"
            if current.weekday() < 5 and market_close <= minute_of_day < 20 * 60
            else "CLOSED"
        )
        event_label = "OPENS IN"
        event_at = datetime.combine(
            event_date,
            time(9, 30),
            tzinfo=_NEW_YORK,
        )

    return MarketSchedule(
        status=status,
        current=current,
        event_label=event_label,
        event_at=event_at,
        seconds_to_event=max(0, int((event_at - current).total_seconds())),
    )
