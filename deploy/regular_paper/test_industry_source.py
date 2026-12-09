"""Offline tests for the regular portfolio's industry source."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import industry as ind


FIELDS = ["updateDate", "code", "code_name", "industry", "industryClassification"]
DATE = "20261208"
FOLDER = Path("memory-cache")


def records(n=5, day="2026-12-07"):
    return [[day, f"sz.{i:06d}", "样例", "J66货币金融服务", "证监会行业分类"]
            for i in range(1, n + 1)]


class Cursor:
    fields = FIELDS
    error_code = "0"
    per_page_count = "2"

    def __init__(self, rows, *, disconnected=False):
        self.rows = rows
        self.disconnected = disconnected
        self.cur_page_num = "1"
        self.data = rows[:2]
        self.offset = 0

    def next(self):
        if self.offset == len(self.rows) and self.disconnected:
            return False  # The SDK can leave the previous full page and error_code=0.
        if self.offset % 2 == 0:
            self.cur_page_num = str(1 + self.offset // 2)
            self.data = self.rows[self.offset:self.offset + 2]
        return self.offset < len(self.rows)

    def get_row_data(self):
        self.offset += 1
        return self.rows[self.offset - 1]


@pytest.fixture
def cache(monkeypatch):
    files = {}
    monkeypatch.setattr(ind, "_MIN_CODES", 4)
    monkeypatch.setattr(Path, "glob", lambda *_: files.keys())
    monkeypatch.setattr(Path, "read_bytes", lambda path: files[path])
    monkeypatch.setattr(ind, "_store", lambda path, raw: files.__setitem__(path, json.dumps(raw).encode()))
    return files


def test_single_dated_market_query_and_cache_hit(monkeypatch, cache):
    provider = SimpleNamespace(login=Mock(return_value=SimpleNamespace(error_code="0")),
                               logout=Mock(), query_stock_industry=Mock(return_value=Cursor(records())))
    monkeypatch.setitem(sys.modules, "baostock", provider)
    monkeypatch.setattr(ind, "_download", ind._fetch)
    source_date, mapping = ind.load_industries(DATE, FOLDER)
    assert source_date == "20261207" and mapping["000001"] == "J66货币金融服务"
    assert len(mapping) == 5
    assert ind.load_industries(DATE, FOLDER) == (source_date, mapping)
    provider.query_stock_industry.assert_called_once_with(date="2026-12-08")
    provider.logout.assert_called_once()
    assert json.loads(next(iter(cache.values())))["rows"] == records()


@pytest.mark.parametrize("failure", ["disconnect", "future", "mixed", "update", "duplicate",
                                     "unknown", "small", "timeout", "source", "skipped_page"])
def test_incomplete_table_never_replaces_valid_cache(monkeypatch, cache, failure, capsys):
    good = ind._read_cursor(Cursor(records()))
    path = FOLDER / "industry" / "20261207.json"
    cache[path] = json.dumps(good).encode()
    before = dict(cache)
    raw = ind._read_cursor(Cursor(records()))
    if failure == "disconnect":
        raw = ind._read_cursor(Cursor(records(4), disconnected=True))
    elif failure == "future":
        raw["rows"] = records(day="2026-12-09")
    elif failure == "mixed":
        raw["rows"][1][4] = "申万一级行业"
    elif failure == "update":
        raw["rows"][1][0] = "2026-12-06"
    elif failure == "duplicate":
        raw["rows"][1][1] = raw["rows"][0][1]
    elif failure == "unknown":
        raw["rows"][1][3] = "未分类"
    elif failure == "small":
        raw = ind._read_cursor(Cursor(records(3)))
    elif failure == "source":
        raw["source"] = "another.provider"
    elif failure == "skipped_page":
        raw["last_page"] += 1
    fetch = Mock(return_value=raw)
    if failure == "timeout":
        fetch.side_effect = subprocess.TimeoutExpired("industry", 45)
    monkeypatch.setattr(ind, "_download", fetch)
    assert ind.load_industries(DATE, FOLDER) == ind._validate(good, DATE)
    assert cache == before and fetch.call_count == 2
    assert "回退至证监会分类 20261207" in capsys.readouterr().out


def test_no_future_cache_and_missing_data_keeps_exits_available(cache, monkeypatch):
    raw = ind._read_cursor(Cursor(records(day="2026-12-09")))
    cache[FOLDER / "industry" / "20261209.json"] = json.dumps(raw).encode()
    cache[FOLDER / "industry" / "20261207.json"] = b"{"
    fetch = Mock(side_effect=ConnectionError())
    monkeypatch.setattr(ind, "_download", fetch)
    assert ind.load_industries(DATE, FOLDER) == ("", {})
    assert fetch.call_count == 2


def test_empty_final_page_is_valid_and_retry_recovers(cache, monkeypatch):
    full = ind._read_cursor(Cursor(records(4)))
    assert (full["last_page"], full["last_rows"]) == (3, 0)
    fetch = Mock(side_effect=[TimeoutError(), full])
    monkeypatch.setattr(ind, "_download", fetch)
    updated, mapping = ind.load_industries(DATE, FOLDER)
    assert updated == "20261207" and len(mapping) == 4 and fetch.call_count == 2


def test_lost_coverage_rejected_even_with_valid_pagination(cache, monkeypatch):
    full = ind._read_cursor(Cursor(records()))
    cache[FOLDER / "industry" / "20261207.json"] = json.dumps(full).encode()
    monkeypatch.setattr(ind, "_download", lambda _: ind._read_cursor(Cursor(records(4))))
    assert ind.load_industries(DATE, FOLDER) == ind._validate(full, DATE)


def test_read_only_cache_still_returns_verified_table(cache, monkeypatch):
    raw = ind._read_cursor(Cursor(records()))
    monkeypatch.setattr(ind, "_download", lambda _: raw)
    monkeypatch.setattr(ind, "_store", Mock(side_effect=PermissionError()))
    assert ind.load_industries(DATE, FOLDER) == ind._validate(raw, DATE)


def test_full_reference_can_include_unclassified_stocks():
    rows = records(5564)
    for row in rows[5224:]:
        row[3] = ""
    raw = ind._read_cursor(Cursor(rows))
    updated, mapping = ind._validate(raw, DATE)
    assert (updated, len(mapping), len(raw["rows"])) == ("20261207", 5224, 5564)
    assert "005225" not in mapping
