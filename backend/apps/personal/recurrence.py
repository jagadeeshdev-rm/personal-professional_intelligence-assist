"""Recurrence rules for personal routines/habits. Pure functions."""

from __future__ import annotations

from datetime import date, timedelta

FREQS = {"once", "daily", "weekdays", "weekly", "custom"}


def validate_rule(rule) -> dict:
    if not isinstance(rule, dict):
        raise ValueError("recurrence rule must be an object")
    freq = rule.get("freq")
    if freq not in FREQS:
        raise ValueError(f"unknown freq: {freq!r}")
    interval = rule.get("interval", 1)
    if not isinstance(interval, int) or isinstance(interval, bool) or interval < 1:
        raise ValueError("interval must be a positive integer")
    days = rule.get("days")
    if days is not None:
        if not isinstance(days, list) or any(
            not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in days
        ):
            raise ValueError("days must be a list of weekday numbers 0-6")
    return {"freq": freq, "interval": interval, "days": days}


def occurrences(rule, start: date, end: date | None, range_start: date, range_end: date):
    """Dates (inclusive range) on which the rule fires, within [start, end]."""
    r = validate_rule(rule)
    lo = max(start, range_start)
    hi = range_end if end is None else min(end, range_end)
    out: list[date] = []
    d = lo
    while d <= hi:
        if _fires(r, start, d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _fires(r: dict, start: date, d: date) -> bool:
    freq, interval = r["freq"], r["interval"]
    if freq == "once":
        return d == start
    if freq == "daily" or freq == "custom":
        return (d - start).days % interval == 0
    if freq == "weekdays":
        return d.weekday() < 5
    if freq == "weekly":
        days = r["days"] if r["days"] is not None else [start.weekday()]
        week0 = start - timedelta(days=start.weekday())
        weeks = (d - timedelta(days=d.weekday()) - week0).days // 7
        return d.weekday() in days and weeks % interval == 0
    return False
