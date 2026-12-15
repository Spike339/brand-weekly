"""Shared calendar and interval rules for scan, grouping and export (Beijing time)."""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

BJ = dt.timezone(dt.timedelta(hours=8))
DATE_POLICY = 'weekly-observed-v2'
_DAY = dt.timedelta(days=1)
_TICK = dt.timedelta(microseconds=1)
_UNITS = {'分钟': 60, '小时': 3600, '天': 86400, '周': 604800,
          '月': 2592000, '个月': 2592000, '年': 31536000}
_DATE = re.compile(
    r'(?:(\d{4})[年/.-])?(\d{1,2})[月/.-](\d{1,2})日?'
    r'(?:(?:\s+|T|(?<=日))(\d{1,2}):(\d{2})(?::(\d{2}))?)?'
)
_ISO = re.compile(
    r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?'
)


def instant(value: str) -> dt.datetime:
    """Internal observation, window and task timestamps always include a zone."""
    try:
        stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError()
        return stamp.astimezone(BJ)
    except (ValueError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError('时间字段需要有效的日期、时刻和时区。') from exc


def as_time(value):
    """User-entered table times without an explicit zone are Beijing times."""
    stamp = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(
        str(value).strip().replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=BJ)
    return stamp.astimezone(BJ)


def _bounds(start, end, precision):
    return dict(start=start.isoformat(), end=end.isoformat(), precision=precision)


def _day(start, inferred=False):
    return _bounds(start, start + _DAY - _TICK, 'day_inferred_year' if inferred else 'day')


def date_bounds(raw, observed_at):
    """Use the first observation of a card, independently of when it is exported."""
    reference = instant(observed_at)
    try:
        if isinstance(raw, dt.datetime):
            value = as_time(raw)
            return _bounds(value, value, 'second')
        if isinstance(raw, dt.date):
            return _day(dt.datetime.combine(raw, dt.time.min, tzinfo=BJ))
        text = unicodedata.normalize('NFKC', str(raw or '')).strip()
        if _ISO.fullmatch(text):
            value = as_time(text)
            precision = 'second' if text[16:17] == ':' else 'minute'
            return _bounds(value, value, precision)
        full = _DATE.fullmatch(text)
        if full:
            year, month, day, hour, minute, second = full.groups()
            years = [int(year)] if year else [reference.year, reference.year - 1]
            for y in years:
                try:
                    value = dt.datetime(y, int(month), int(day), int(hour or 0), int(minute or 0),
                                        int(second or 0), tzinfo=BJ)
                except ValueError:
                    continue
                if not year and value.date() > reference.date():
                    continue
                if hour is None:
                    return _day(value, inferred=not year)
                precision = 'second' if second is not None else 'minute'
                return _bounds(value, value, precision if year else precision + '_inferred_year')
            return None

        text = re.sub(r'\s+', '', text)
        days = {'今天': 0, '昨天': 1, '前天': 2}
        if text in days:
            midnight = reference.replace(hour=0, minute=0, second=0, microsecond=0)
            return _day(midnight - dt.timedelta(days=days[text]))
        if text in ('刚刚', '1分钟内'):
            seconds = 60 if text == '1分钟内' else 300
            return _bounds(reference - dt.timedelta(seconds=seconds), reference, 'relative')
        relative = re.fullmatch(r'(\d+)(分钟|小时|天|周|个?月|年)前', text)
        if relative:
            n, unit = int(relative[1]), _UNITS[relative[2]]
            # Support rounding and truncation. A positive label cannot mean "now".
            # Cap rounding uncertainty at one day for week/month/year labels.
            slack = min(unit // 2, 86400)
            youngest = max(0, n * unit - slack)
            oldest = (n + 1) * unit
            return _bounds(reference - dt.timedelta(seconds=oldest),
                           reference - dt.timedelta(seconds=youngest), 'relative')
    except (ValueError, OverflowError):
        return None
    return None


def time_relation(bounds, window, observed_at=None):
    if not bounds:
        return 'unknown'
    low, high = instant(bounds['start']), instant(bounds['end'])
    start, end = instant(window['from']), instant(window['to'])
    if high < start:
        return 'old'
    # A scan happens after its cutoff. If the source already showed an exact
    # publication time later than the scan itself, surface that contradiction
    # instead of silently calling the project empty.
    if (observed_at and bounds['precision'] in ('minute', 'second')
            and low > instant(observed_at)):
        return 'conflict'
    if low > end:
        return 'future'
    if low >= start and high <= end:
        return 'inside'
    return 'boundary'


def classify_date(raw, stamp, window, *, captured=False):
    """A reference time for relative dates need not be a real first observation."""
    return time_relation(date_bounds(raw, stamp), window, stamp if captured else None)
