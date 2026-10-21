"""Opt-in durable scheduling. A tick only enqueues run jobs; it never sends.

Interval slots use elapsed UTC time anchored at immutable plan publication.
Civil report schedules use their explicitly supplied IANA time zone.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone as dt_timezone
import math
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from iris.core.exceptions import IrisValueError
from iris.broadcast_tracking.store import BroadcastStore

UTC = dt_timezone.utc


class SchedulerValueError(IrisValueError):
    """Invalid explicit schedule configuration."""


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, TypeError) as exc:
        raise SchedulerValueError("timezone must be an IANA time zone") from exc


def _aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SchedulerValueError("clock/as_of must be timezone-aware")
    return value.astimezone(UTC)


def _date(value: str | date) -> date:
    if isinstance(value, datetime):
        raise SchedulerValueError("business boundaries must be dates")
    if isinstance(value, date):
        return value
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise SchedulerValueError("business boundaries must be ISO dates") from exc
    if parsed.isoformat() != value:
        raise SchedulerValueError("business boundaries must be ISO dates")
    return parsed


def expected_report_dates(start: str | date, end: str | date, frequency: str = "daily",
                          timezone: str = "Asia/Shanghai", weekdays: list[int] | None = None,
                          publish_time: str = "09:00", grace_minutes: int = 0, *,
                          as_of: datetime) -> list[str]:
    """Return due business dates inclusive, after publication plus grace.

    Weekdays use ISO Monday=1..Sunday=7. Daily defaults to all days; weekly
    requires explicit weekday(s). Nonexistent DST civil times are skipped;
    ambiguous times occur once at the earlier instant. Grace is elapsed time.
    This does not infer a schedule from message silence.
    """
    first, last, zone, now = _date(start), _date(end), _zone(timezone), _aware(as_of)
    if last < first or (last - first).days > 3660:
        raise SchedulerValueError("date range must be ordered and at most 3660 days")
    if frequency not in {"daily", "weekly"} or (frequency == "weekly" and not weekdays):
        raise SchedulerValueError("daily or weekly with explicit weekdays required")
    selected = set(range(1, 8) if weekdays is None else weekdays)
    if any(isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 7 for day in selected):
        raise SchedulerValueError("weekdays must use ISO 1..7")
    if isinstance(grace_minutes, bool) or not isinstance(grace_minutes, int) or grace_minutes < 0:
        raise SchedulerValueError("grace_minutes must be nonnegative integer")
    try:
        clock = time.fromisoformat(publish_time)
    except (ValueError, TypeError) as exc:
        raise SchedulerValueError("publish_time must use HH:MM") from exc
    if len(publish_time) != 5 or clock.tzinfo is not None:
        raise SchedulerValueError("publish_time must use HH:MM")
    dates = []
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        if day.isoweekday() not in selected:
            continue
        civil = datetime.combine(day, clock).replace(tzinfo=zone, fold=0)
        instant = civil.astimezone(UTC)
        if instant.astimezone(zone).replace(tzinfo=None) != civil.replace(tzinfo=None):
            continue
        if instant + timedelta(minutes=grace_minutes) <= now:
            dates.append(day.isoformat())
    return dates


class Scheduler:
    """Durable slot cursor and enqueue share one immediate store transaction.

    Restart never grants an existing run new model budget: duplicate slots keep
    their job id and its durable attempt ledger. A new plan starts a new clock.
    No thread, timer, network, notification, lease claim or worker is started.
    """

    def __init__(self, store: BroadcastStore, enabled: bool = False,
                 clock: Callable[[], datetime] | None = None, max_catchup: int = 3):
        if isinstance(max_catchup, bool) or not isinstance(max_catchup, int) or not 1 <= max_catchup <= 100:
            raise SchedulerValueError("max_catchup must be between 1 and 100")
        self.store, self.enabled = store, enabled
        self.clock = clock or (lambda: datetime.now(UTC))
        self.max_catchup = max_catchup

    def tick(self) -> dict[str, Any]:
        result: dict[str, Any] = {"status": "disabled" if not self.enabled else "ok",
                                  "jobs": [], "gaps": [], "errors": []}
        if not self.enabled:
            return result
        instant = _aware(self.clock())
        for candidate in self.store.list_records("projects"):
            try:
                with self.store.transaction():
                    # Re-read inside lock: a pause/plan publication must not race enqueue.
                    project = self.store.get("projects", candidate["id"])
                    if not project or project["payload"].get("status") != "active":
                        continue
                    plan = self.store.get_published_plan(project["id"])
                    if not plan or plan["payload"].get("schedule", {}).get("mode") != "interval":
                        continue
                    self._schedule(plan, instant, result)
            except SchedulerValueError as exc:
                result["errors"].append({"project_id": candidate["id"], "message": str(exc)})
        if result["errors"]:
            result["status"] = "partial"
        return result

    def _schedule(self, plan: dict, instant: datetime, result: dict) -> None:
        now = instant.timestamp()
        config = plan["payload"]
        _zone(config.get("timezone", "Asia/Shanghai"))
        minutes = config["schedule"].get("interval_minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 5:
            raise SchedulerValueError("interval_minutes must be an integer >=5")
        anchor = plan["created_at"]
        if not isinstance(anchor, (int, float)) or not math.isfinite(anchor):
            raise SchedulerValueError("plan publication time is invalid")
        # Clock datetimes have microsecond precision. Normalize the stored
        # epoch to that same precision once, then use exact timedelta arithmetic;
        # subtracting raw float epochs can turn a due slot into N-1.
        anchor_instant = datetime.fromtimestamp(anchor, UTC)
        interval = timedelta(minutes=minutes)
        current_slot = (instant - anchor_instant) // interval
        if current_slot < 1:
            return
        project_id, key = plan["project_id"], "scheduler:" + plan["id"]
        cursor = self.store.find_by_key("coverage", project_id, key)
        # First enablement records, rather than silently hides, old due slots.
        previous = cursor["payload"]["last_slot"] if cursor else 0
        if current_slot <= previous:
            return
        first = max(previous + 1, current_slot - self.max_catchup + 1)
        if first > previous + 1:
            gap = {"kind": "scheduler_gap", "plan_id": plan["id"],
                   "missed_slots": first - previous - 1,
                   "start_utc": (anchor_instant + (previous + 1) * interval).isoformat(),
                   "end_utc": (anchor_instant + (first - 1) * interval).isoformat()}
            self.store.put_record("coverage", gap, project_id=project_id,
                                  unique_key=f"{key}:gap:{previous + 1}:{first - 1}")
            result["gaps"].append(gap)
        for slot in range(first, current_slot + 1):
            scheduled = anchor_instant + slot * interval
            business_day = scheduled.astimezone(_zone(config.get("timezone", "Asia/Shanghai"))).date().isoformat()
            job = self.store.enqueue_job(project_id, "run", {
                "start_date": business_day, "end_date": business_day,
                "trigger": "schedule", "scheduled_at": scheduled.isoformat(),
                "timezone": config.get("timezone", "Asia/Shanghai"), "slot": slot},
                request_id=f"schedule:{plan['id']}:{slot}", plan_id=plan["id"], available_at=now)
            result["jobs"].append(job)
        self.store.put_record("coverage", {"kind": "scheduler_cursor", "plan_id": plan["id"],
                              "last_slot": current_slot, "checked_at": now},
                              record_id=cursor["id"] if cursor else None, project_id=project_id,
                              unique_key=key, expected_revision=cursor["revision"] if cursor else None)
