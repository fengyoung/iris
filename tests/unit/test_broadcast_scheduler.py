"""Durable scheduler tests use temporary SQLite, never external systems."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from iris.broadcast_tracking.scheduler import Scheduler, SchedulerValueError, expected_report_dates
from iris.broadcast_tracking.store import BroadcastStore

UTC = timezone.utc


@pytest.fixture
def setup(tmp_path):
    with BroadcastStore(tmp_path / "schedule.sqlite") as store:
        project = store.create_project({"status": "active"})
        store.save_draft(project["id"], {"schedule": {"mode": "interval", "interval_minutes": 60},
            "timezone": "Asia/Shanghai", "notification": {"paused": True}})
        plan = store.publish_plan(project["id"], 1)
        yield store, project, plan


def clock(plan, hours):
    return lambda: datetime.fromtimestamp(plan["created_at"], UTC) + timedelta(hours=hours)


def test_default_disabled_no_write(setup):
    store, project, plan = setup
    result = Scheduler(store, clock=clock(plan, 10)).tick()
    assert result["status"] == "disabled"
    assert store.list_jobs() == [] and store.list_records("coverage") == []


def test_durable_idempotent_slots_ignore_notification_pause(setup):
    store, project, plan = setup
    first = Scheduler(store, enabled=True, clock=clock(plan, 1)).tick()
    assert len(first["jobs"]) == 1
    assert first["jobs"][0]["kind"] == "run"
    payload = first["jobs"][0]["payload"]
    assert payload["start_date"] == payload["end_date"]
    assert not Scheduler(store, enabled=True, clock=clock(plan, 1)).tick()["jobs"]
    assert store.list_records("outbox") == []
    job = store.claim_job("test-worker", lease_seconds=7200,
                          now=clock(plan, 1)().timestamp())
    assert job["id"] == first["jobs"][0]["id"]
    attempt = store.reserve_attempt(job["id"], "image")
    with BroadcastStore(store.path) as reopened:
        Scheduler(reopened, enabled=True, clock=clock(plan, 1)).tick()
        assert reopened.list_attempts(first["jobs"][0]["id"])[0]["id"] == attempt["id"]


def test_concurrent_ticks_atomic_no_duplicates(setup):
    store, project, plan = setup
    def tick(_):
        return Scheduler(store, enabled=True, clock=clock(plan, 3)).tick()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(tick, range(8)))
    assert len(store.list_jobs()) == 3
    assert sum(len(result["jobs"]) for result in results) == 3


@pytest.mark.parametrize("status", ["paused", "archived"])
def test_paused_project_not_executed(setup, status):
    store, project, plan = setup
    current = store.get("projects", project["id"])
    store.update_project(project["id"], {"status": status}, current["revision"])
    assert not Scheduler(store, enabled=True, clock=clock(plan, 5)).tick()["jobs"]
    assert not store.list_jobs()


def test_bounded_recovery_gap_visible_and_not_repeated(setup):
    store, project, plan = setup
    Scheduler(store, enabled=True, clock=clock(plan, 1)).tick()
    result = Scheduler(store, enabled=True, clock=clock(plan, 100), max_catchup=2).tick()
    assert [job["payload"]["slot"] for job in result["jobs"]] == [99, 100]
    assert result["gaps"][0]["missed_slots"] == 97
    assert not Scheduler(store, enabled=True, clock=clock(plan, 100)).tick()["jobs"]
    assert len([row for row in store.list_records("coverage") if row["payload"]["kind"] == "scheduler_gap"]) == 1


def test_clock_rollback_does_not_requeue(setup):
    store, project, plan = setup
    Scheduler(store, enabled=True, clock=clock(plan, 3)).tick()
    assert not Scheduler(store, enabled=True, clock=clock(plan, 1)).tick()["jobs"]


def test_manual_plan_and_future_publication_no_schedule(setup):
    store, project, plan = setup
    assert not Scheduler(store, enabled=True, clock=clock(plan, -1)).tick()["jobs"]
    draft = store.save_draft(project["id"], {"schedule": {"mode": "manual"}}, expected_revision=1)
    store.publish_plan(project["id"], draft["revision"])
    assert not Scheduler(store, enabled=True, clock=clock(plan, 5)).tick()["jobs"]


def test_enqueue_failure_rolls_back_cursor_and_jobs(setup, monkeypatch):
    store, project, plan = setup
    enqueue = store.enqueue_job
    def fail(*args, **kwargs):
        enqueue(*args, **kwargs)
        raise RuntimeError("injected transaction failure")
    monkeypatch.setattr(store, "enqueue_job", fail)
    with pytest.raises(RuntimeError):
        Scheduler(store, enabled=True, clock=clock(plan, 10)).tick()
    assert store.list_jobs() == [] and store.list_records("coverage") == []


def test_invalid_schedule_reports_error_not_all_projects_abort(setup):
    store, project, plan = setup
    store.save_draft(project["id"], {"schedule": {"mode": "interval", "interval_minutes": 0}}, expected_revision=1)
    store.publish_plan(project["id"], 2)
    result = Scheduler(store, enabled=True, clock=clock(plan, 10)).tick()
    assert result["status"] == "partial" and result["errors"]


def test_expected_dates_publish_grace_weekends_and_utc():
    now = datetime(2026, 10, 19, 1, 30, tzinfo=UTC)
    kwargs = dict(timezone="Asia/Shanghai", weekdays=[1, 2, 3, 4, 5], publish_time="09:00", grace_minutes=31)
    assert expected_report_dates("2026-10-16", "2026-10-19", as_of=now, **kwargs) == ["2026-10-16"]
    assert expected_report_dates("2026-10-16", "2026-10-19", as_of=now + timedelta(minutes=1), **kwargs) == ["2026-10-16", "2026-10-19"]


def test_dst_spring_nonexistent_time_skipped():
    dates = expected_report_dates("2026-03-07", "2026-03-09", timezone="America/New_York",
        publish_time="02:30", as_of=datetime(2026, 3, 10, tzinfo=UTC))
    assert dates == ["2026-03-07", "2026-03-09"]


def test_dst_fall_ambiguous_time_first_instant_once():
    kwargs = dict(timezone="America/New_York", publish_time="01:30")
    assert expected_report_dates("2026-11-01", "2026-11-01", as_of=datetime(2026, 11, 1, 5, 29, tzinfo=UTC), **kwargs) == []
    assert expected_report_dates("2026-11-01", "2026-11-01", as_of=datetime(2026, 11, 1, 5, 30, tzinfo=UTC), **kwargs) == ["2026-11-01"]
    assert expected_report_dates("2026-11-01", "2026-11-01", as_of=datetime(2026, 11, 1, 6, 30, tzinfo=UTC), **kwargs) == ["2026-11-01"]


def test_weekly_explicit_schedule():
    result = expected_report_dates("2026-10-01", "2026-10-21", frequency="weekly", weekdays=[1],
                                   as_of=datetime(2026, 10, 22, tzinfo=UTC))
    assert result == ["2026-10-05", "2026-10-12", "2026-10-19"]


@pytest.mark.parametrize("kwargs", [{"timezone": "bad"}, {"frequency": "weekly"},
    {"weekdays": [0]}, {"grace_minutes": -1}, {"publish_time": "9:00"},
    {"as_of": datetime(2026, 10, 22)}])
def test_invalid_expected_configuration(kwargs):
    options = {"as_of": datetime(2026, 10, 22, tzinfo=UTC), **kwargs}
    with pytest.raises(SchedulerValueError):
        expected_report_dates("2026-10-01", "2026-10-21", **options)


@pytest.mark.parametrize("anchor", [1792553124.699497, 1792553124.0000002,
                                    1792553124.1234567, 1792553124.9999998])
def test_exact_slot_boundaries_after_float_publication(tmp_path, monkeypatch, anchor):
    monkeypatch.setattr("iris.broadcast_tracking.store.time.time", lambda: anchor)
    with BroadcastStore(tmp_path / "precision.sqlite") as store:
        project = store.create_project({"status": "active"})
        store.save_draft(project["id"], {
            "schedule": {"mode": "interval", "interval_minutes": 60}, "timezone": "UTC"})
        plan = store.publish_plan(project["id"], 1)
        due = datetime.fromtimestamp(plan["created_at"], UTC) + timedelta(hours=100)
        just_before = due - timedelta(microseconds=1)
        before = Scheduler(store, enabled=True, clock=lambda: just_before, max_catchup=2).tick()
        assert [job["payload"]["slot"] for job in before["jobs"]] == [98, 99]
        assert before["gaps"][0]["missed_slots"] == 97
        exact = Scheduler(store, enabled=True, clock=lambda: due, max_catchup=2).tick()
        assert [job["payload"]["slot"] for job in exact["jobs"]] == [100]
        assert exact["jobs"][0]["payload"]["scheduled_at"] == due.isoformat()
        assert not Scheduler(store, enabled=True, clock=lambda: due).tick()["jobs"]
        assert not Scheduler(store, enabled=True, clock=lambda: due + timedelta(microseconds=1)).tick()["jobs"]


@pytest.mark.parametrize("anchor", [1792553124.0000002, 1792553124.1234567])
def test_first_slot_not_early(tmp_path, monkeypatch, anchor):
    monkeypatch.setattr("iris.broadcast_tracking.store.time.time", lambda: anchor)
    with BroadcastStore(tmp_path / "first.sqlite") as store:
        project = store.create_project({"status": "active"})
        store.save_draft(project["id"], {"schedule": {"mode": "interval", "interval_minutes": 5}})
        plan = store.publish_plan(project["id"], 1)
        due = datetime.fromtimestamp(plan["created_at"], UTC) + timedelta(minutes=5)
        assert not Scheduler(store, enabled=True, clock=lambda: due - timedelta(microseconds=1)).tick()["jobs"]
        result = Scheduler(store, enabled=True, clock=lambda: due).tick()
        assert [job["payload"]["slot"] for job in result["jobs"]] == [1]


def test_scheduler_requires_aware_clock(setup):
    store, _, _ = setup
    with pytest.raises(SchedulerValueError):
        Scheduler(store, enabled=True, clock=lambda: datetime(2026, 1, 1)).tick()
