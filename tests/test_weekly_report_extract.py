#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""extract-weekly-reports 扫描/过滤逻辑单元测试。

覆盖 v3.11.10 修复：
- scan_triage：query 非空走 search 路径（--query + 不带 folder），为空走 folder 路径
- scan_mode 配置默认 search、非法值兜底 search
- _prefilter_summaries：白名单 + 关键词预筛，空白名单透传
- EmailFilter：排除「发件人已撤回邮件」通知、同一发件人保留最新一封
- EmailFilter：双周报不单独入库（默认排除「双周报」，周报优先）
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

# ── 以文件路径加载 scripts/extract_weekly_reports.py（非包，无法直接 import）──
_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "extract_weekly_reports.py"
_spec = importlib.util.spec_from_file_location("extract_weekly_reports", _SCRIPT)
ewr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ewr)


WHITELIST = [
    {"name": "张三", "email": "zhangsan@example.com"},
    {"name": "李四", "email": "lisi@example.com"},
]
KEYWORDS = ["周报", "周会", "week report", "weekly"]


def _make_email(email: str, subject: str, date: str) -> dict:
    return {
        "from": {"mail_address": email, "name": ""},
        "subject": subject,
        "date_formatted": date,
    }


class _StubConfig:
    """预筛配置桩，避免读运行时配置。"""

    def __init__(self, whitelist, keywords, patterns=None):
        self.sender_whitelist = whitelist
        self.subject_keywords = keywords
        self.sender_subject_patterns = patterns or {}


# ── scan_triage：search vs folder 路径 ────────────────────


def _patch_run(scanner, calls):
    def fake_run(cmd_args, timeout=90):
        calls.append(cmd_args)
        return {"messages": [], "has_more": False, "page_token": ""}

    scanner._run_lark = fake_run  # type: ignore[assignment]


def test_scan_triage_search_path_adds_query_and_drops_folder():
    scanner = ewr.LarkMailScanner()
    calls: list = []
    _patch_run(scanner, calls)

    scanner.scan_triage(days_back=7, query="周报")

    assert calls, "应调用 _run_lark"
    args = calls[0]
    assert "--query" in args
    assert args[args.index("--query") + 1] == "周报"
    filt = json.loads(args[args.index("--filter") + 1])
    assert "folder" not in filt and "folder_id" not in filt, "search 路径不应带文件夹约束"
    assert "time_range" in filt


def test_scan_triage_folder_path_no_query():
    scanner = ewr.LarkMailScanner()
    calls: list = []
    _patch_run(scanner, calls)

    scanner.scan_triage(days_back=7, folder="INBOX")

    args = calls[0]
    assert "--query" not in args
    filt = json.loads(args[args.index("--filter") + 1])
    assert filt.get("folder") == "INBOX"
    assert "time_range" in filt


# ── scan_mode 配置 ────────────────────────────────────────


def _config_with_raw(raw: dict):
    cfg = ewr.ExtractWeeklyReportsConfig.__new__(ewr.ExtractWeeklyReportsConfig)
    cfg._cli = None
    cfg._raw = raw
    return cfg


@pytest.mark.parametrize(
    "raw,expected",
    [
        ({"scan": {"mode": "search"}}, "search"),
        ({"scan": {"mode": "folder"}}, "folder"),
        ({"scan": {}}, "search"),            # 缺省 → search
        ({}, "search"),                       # 无 scan 段 → search
        ({"scan": {"mode": "bogus"}}, "search"),  # 非法值 → search
    ],
)
def test_scan_mode_resolution(raw, expected):
    assert _config_with_raw(raw).scan_mode == expected


# ── _prefilter_summaries ──────────────────────────────────


def test_prefilter_keeps_whitelist_with_keyword():
    cfg = _StubConfig(WHITELIST, KEYWORDS)
    summaries = [
        {"from": "张三 <zhangsan@example.com>", "subject": "后端技术周报-2026/07/06"},
        {"from": "李四 <lisi@example.com>", "subject": "【周报】算法团队"},
        {"from": "路人 <stranger@example.com>", "subject": "周报 外部"},   # 非白名单
        {"from": "张三 <zhangsan@example.com>", "subject": "报销单据"},   # 无关键词
    ]
    out = ewr._prefilter_summaries(summaries, cfg)
    subjects = {s["subject"] for s in out}
    assert subjects == {"后端技术周报-2026/07/06", "【周报】算法团队"}


def test_prefilter_empty_whitelist_passthrough():
    cfg = _StubConfig([], KEYWORDS)
    summaries = [{"from": "x <a@b.com>", "subject": "hi"}]
    assert ewr._prefilter_summaries(summaries, cfg) == summaries


def test_sender_specific_scan_recovers_weekly_without_keyword(monkeypatch):
    email = WHITELIST[0]["email"]
    title = "【搜索推荐】张三- 20261206"
    cfg = _config_with_raw({"filters": {
        "sender_whitelist": WHITELIST,
        "sender_subject_patterns": {email: r"(?:【数据智能部】)?【搜索推荐】张三-\s*[0-9]{8}"},
    }})
    calls = []

    def fake_run(args, timeout=90):
        filt = json.loads(args[args.index("--filter") + 1])
        calls.append(filt)
        if "from" not in filt:
            return {"messages": []}
        return {"messages": [
            {"message_id": "weekly", "from": f"张三 <{email}>", "subject": title},
            {"message_id": "other", "from": WHITELIST[1]["email"], "subject": title},
        ]}

    monkeypatch.setattr(ewr.LarkMailScanner, "_run_lark", staticmethod(fake_run))
    monkeypatch.setattr(ewr.LarkMailScanner, "fetch_message", lambda self, mid: {
        "message_id": mid, **_make_email(email, title, "2026-12-06 15:01"),
    })
    emails = ewr.scan_mailbox(cfg)
    assert [e["message_id"] for e in emails] == ["weekly"]
    assert {"from", "time_range"} == calls[-1].keys()
    assert calls[-1]["from"] == [email]
    matcher = ewr.EmailFilter(WHITELIST, KEYWORDS, sender_subject_patterns=cfg.sender_subject_patterns)
    emails += [
        _make_email(email, "OKR双周报-搜索推荐-张三", "2026-12-07 10:00"),
        _make_email(email, "【搜索推荐】张三- 20261206 评审", "2026-12-07 11:00"),
        _make_email(WHITELIST[1]["email"], title, "2026-12-07 11:01"),
    ]
    assert [e["message_id"] for e in matcher.filter_emails(emails)] == ["weekly"]


# ── EmailFilter：撤回通知 + 同人保留最新 ──────────────────


def test_is_recall_notice():
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    assert f.is_recall_notice("发件人已撤回邮件：后端技术周报-2026/07/06")
    assert not f.is_recall_notice("后端技术周报-2026/07/06")
    assert not f.is_recall_notice("")


def test_filter_excludes_recall_and_keeps_report():
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    emails = [
        _make_email("zhangsan@example.com", "发件人已撤回邮件：后端技术周报-2026/07/06", "2026-07-06 14:24"),
        _make_email("zhangsan@example.com", "后端技术周报-2026/07/06", "2026-07-06 14:49"),
    ]
    out = f.filter_emails(emails)
    assert len(out) == 1
    assert out[0]["subject"] == "后端技术周报-2026/07/06"


def test_filter_keeps_latest_per_sender():
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    emails = [
        _make_email("zhangsan@example.com", "后端技术周报-2026/07/06", "2026-07-06 14:33"),
        _make_email("zhangsan@example.com", "后端技术周报-2026/07/06", "2026-07-06 14:49"),
    ]
    out = f.filter_emails(emails)
    assert len(out) == 1
    assert out[0]["date_formatted"] == "2026-07-06 14:49"


def test_filter_multiple_senders_and_drops_nonmatching():
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    emails = [
        _make_email("zhangsan@example.com", "后端技术周报", "2026-07-06 14:49"),
        _make_email("lisi@example.com", "【周报】算法团队李四", "2026-07-03 15:34"),
        _make_email("stranger@example.com", "周报 外部", "2026-07-05 00:00"),   # 非白名单
        _make_email("zhangsan@example.com", "普通邮件无关键词", "2026-07-07 00:00"),  # 无关键词
    ]
    out = f.filter_emails(emails)
    assert sorted(e["sender_name"] for e in out) == ["张三", "李四"]


# ── EmailFilter：双周报不单独入库（周报优先）──────────────


def test_has_excluded_keyword():
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    assert f.has_excluded_keyword("OKR双周报-张三（2026.10.19-2026.10.30）")
    assert f.has_excluded_keyword("【双周报】-w39-张三")
    assert not f.has_excluded_keyword("后端技术周报")
    assert not f.has_excluded_keyword("")


def test_filter_excludes_biweekly_even_when_only_one():
    """只有双周报时也不入库——「双周报不单独收」。"""
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    emails = [_make_email("zhangsan@example.com", "【双周报】-w39-张三-20261102", "2026-11-02 10:00")]
    assert f.filter_emails(emails) == []


def test_filter_keeps_weekly_when_biweekly_is_newer():
    """同期既发周报又发双周报：保留周报，即使双周报日期更晚（回归 w44 被顶替问题）。"""
    f = ewr.EmailFilter(WHITELIST, KEYWORDS)
    emails = [
        _make_email("zhangsan@example.com", "后端技术周报-2026/10/31", "2026-10-31 15:00"),
        _make_email("zhangsan@example.com", "OKR双周报-张三（2026.10.19-2026.10.30）", "2026-11-02 09:00"),
    ]
    out = f.filter_emails(emails)
    assert len(out) == 1
    assert out[0]["subject"] == "后端技术周报-2026/10/31"


def test_filter_exclude_keywords_configurable():
    """显式传空列表可关闭排除（保留可配置能力）。"""
    f = ewr.EmailFilter(WHITELIST, KEYWORDS, [])
    emails = [_make_email("zhangsan@example.com", "OKR双周报-张三", "2026-11-02 09:00")]
    assert len(f.filter_emails(emails)) == 1


# ── 主题日期与发送日期不一致标注（复制标题忘改日期）──────────


def _make_generator():
    return ewr.WeeklyReportMarkdownGenerator(
        output_dir="/tmp/_wr_test",
        filename_format="{date}-周报-w{week}-{name}.md",
    )


def test_subject_date_mismatch_note_detects():
    from datetime import datetime
    gen = _make_generator()
    send_date = datetime(2026, 8, 7)
    note = gen._subject_date_mismatch_note("【周报】团队成员 - 20260731", send_date)
    assert note is not None
    assert "2026-07-31" in note
    assert "2026-08-07" in note


def test_subject_date_mismatch_note_consistent_returns_none():
    from datetime import datetime
    gen = _make_generator()
    send_date = datetime(2026, 8, 7)
    # 主题日期与发送日期一致 → 无标注
    assert gen._subject_date_mismatch_note("【周报】团队成员 - 20260807", send_date) is None
    # 主题无日期 → 无标注
    assert gen._subject_date_mismatch_note("【周报】团队成员", send_date) is None
    # 空主题 → 无标注
    assert gen._subject_date_mismatch_note("", send_date) is None
    # 日期带时区 → 正常比较
    tz_send = datetime(2026, 8, 7, tzinfo=datetime.now().astimezone().tzinfo)
    assert gen._subject_date_mismatch_note("【周报】团队成员 - 20260807", tz_send) is None


def test_generate_content_annotates_mismatch():
    gen = _make_generator()
    email_data = {
        "sender_name": "团队成员",
        "from": {"mail_address": "zhangsan01@example.com", "name": "团队成员"},
        "subject": "【周报】团队成员 - 20260731",
        "date": "2026-08-07T10:00:00",
        "ai_content": "本周工作内容",
        "ai_processed": True,
        "ai_model_used": "base",
        "extracted": {"content": "", "has_images": False},
    }
    out = gen.generate_content(email_data, week=32)
    assert "主题日期与发送日期不一致" in out
    assert "主题标注 2026-07-31" in out
    assert "实际发送 2026-08-07" in out


# ── 周号归属：周四发送算本周 ─────────────────────────────
#
# 2026-09-14~09-20 = ISO w38，2026-09-21~09-27 = ISO w39。
# 旧规则把周一~周四都算作上周，导致 2026-09-24（周四）发出的 w39 周报被标成 w38，
# 与同一人 09-18 的 w38 报告重号（刘天悦/郭奇奇实际踩过）。


@pytest.mark.parametrize(
    "date_str, expected_week",
    [
        ("2026-09-21", 38),  # 周一 → 上周
        ("2026-09-22", 38),  # 周二 → 上周
        ("2026-09-23", 38),  # 周三 → 上周
        ("2026-09-24", 39),  # 周四 → 本周
        ("2026-09-25", 39),  # 周五 → 本周
        ("2026-09-26", 39),  # 周六 → 本周
        ("2026-09-27", 39),  # 周日 → 本周
        ("2026-09-28", 39),  # 下周一 → 上周（即 w39）
    ],
)
def test_report_week_info_boundaries(date_str, expected_week):
    from datetime import datetime

    _, week = ewr.WeeklyReportMarkdownGenerator.get_report_week_info(
        datetime.strptime(date_str, "%Y-%m-%d")
    )
    assert week == expected_week


def test_report_week_info_thursday_does_not_collide_with_prior_friday():
    """周四发送与上周五发送必须落在不同周，否则同一人同一周号出两个文件。"""
    from datetime import datetime

    _, friday_w38 = ewr.WeeklyReportMarkdownGenerator.get_report_week_info(
        datetime(2026, 9, 18)
    )
    _, thursday_w39 = ewr.WeeklyReportMarkdownGenerator.get_report_week_info(
        datetime(2026, 9, 24)
    )
    assert (friday_w38, thursday_w39) == (38, 39)
