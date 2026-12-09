"""Date-specific BaoStock CSRC classifications for the regular paper portfolio."""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


_SOURCE = "baostock.query_stock_industry"
_CLASS = "证监会行业分类"
# The 2026-12-08 reference has 5,564 codes, including 5,224 classified stocks.
_MIN_CODES = 5000
_TIMEOUT = 45


class _Incomplete(ValueError):
    pass


def _read_cursor(cursor) -> dict:
    """A dropped page can leave error_code at zero and next() returning False."""
    if cursor.error_code != "0":
        raise _Incomplete("行业表查询失败")
    size = int(cursor.per_page_count)
    rows = []
    if size <= 0:
        raise _Incomplete("分页大小无效")
    while cursor.next():
        if int(cursor.cur_page_num) != 1 + len(rows) // size:
            raise _Incomplete("行业表分页不连续")
        rows.append(cursor.get_row_data())
    if cursor.error_code != "0":
        raise _Incomplete("行业表取数中断")
    return {"source": _SOURCE, "fields": cursor.fields, "rows": rows,
            "page_size": size, "last_page": int(cursor.cur_page_num), "last_rows": len(cursor.data)}


def _fetch(date: str) -> dict:
    import baostock as bs

    if bs.login().error_code != "0":
        raise _Incomplete("行业源连接失败")
    try:
        requested = dt.datetime.strptime(date, "%Y%m%d").date()
        return _read_cursor(bs.query_stock_industry(date=requested.isoformat()))
    finally:
        bs.logout()


def _download(date: str) -> dict:
    # Bound the whole SDK call, including its socket read loop and logout.
    result = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), date],
                            capture_output=True, timeout=_TIMEOUT, check=True)
    raw = json.loads(result.stdout)
    if "error" in raw:
        raise _Incomplete(raw["error"])
    return raw


def _validate(raw: dict, date: str) -> tuple[str, dict[str, str]]:
    if raw["source"] != _SOURCE:
        raise _Incomplete("行业表来源不符")
    fields, rows = raw["fields"], raw["rows"]
    pages, tail = divmod(len(rows), raw["page_size"])
    if raw["last_page"] != pages + 1 or raw["last_rows"] != tail:
        raise _Incomplete("缺少完整尾页，已读 %d 行" % len(rows))
    indices = [fields.index(k) for k in ("updateDate", "code", "industryClassification", "industry")]
    updates, seen, mapping = set(), set(), {}
    for row in rows:
        update, ticker, standard, label = (row[i].strip() for i in indices)
        if standard != _CLASS or len(row) != len(fields):
            raise _Incomplete("行业分类口径或字段不一致")
        updates.add(update)
        if not re.fullmatch(r"(?:sh|sz|bj)\.[0-9]{6}", ticker) or ticker[-6:] in seen:
            raise _Incomplete("证券代码无效或重复")
        code = ticker[-6:]
        seen.add(code)
        if re.fullmatch(r"[A-S][0-9]{2}[\u4e00-\u9fff].*", label):
            mapping[code] = label
    if len(updates) != 1:
        raise _Incomplete("行业表更新日缺失或不一致")
    updated = dt.date.fromisoformat(updates.pop()).strftime("%Y%m%d")
    if updated > date:
        raise _Incomplete("行业表包含未来数据")
    if len(mapping) < max(_MIN_CODES, 0.90 * len(rows)):
        raise _Incomplete(f"有效行业覆盖不足，{len(mapping)}/{len(rows)}")
    return updated, mapping


def _store(path: Path, raw: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        draft = Path(staging) / path.name
        draft.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        os.replace(draft, path)


def load_industries(date: str, cache_dir: Path) -> tuple[str, dict[str, str]]:
    """Return the actual source date and six-digit mapping, or an empty fallback."""
    prior_date, prior = "", {}
    try:
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
        if not re.fullmatch(r"[0-9]{8}", date) or dt.datetime.strptime(date, "%Y%m%d").date() > today:
            raise ValueError("invalid request date")
    except (TypeError, ValueError):
        print("[warn] 行业查询日期无效或晚于今天，行业待核")
        return "", {}

    folder = cache_dir / "industry"
    try:
        paths = sorted(folder.glob("????????.json"), reverse=True)
    except OSError:
        paths = []
        print("[warn] 无法读取行业缓存目录")
    for path in paths:
        if path.stem > date or not re.fullmatch(r"[0-9]{8}", path.stem):
            continue
        if path.stem <= prior_date:
            break
        try:
            dt.datetime.strptime(path.stem, "%Y%m%d")
            updated, mapping = _validate(json.loads(path.read_bytes()), path.stem)
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, ZeroDivisionError):
            print(f"[warn] 忽略损坏或不完整的行业缓存 {path.name}")
            continue
        if path.stem == date:
            return updated, mapping
        if updated > prior_date:
            prior_date, prior = updated, mapping

    for attempt in (1, 2):
        try:
            raw = _download(date)
            updated, mapping = _validate(raw, date)
            if updated < prior_date or len(prior.keys() & mapping.keys()) < 0.98 * len(prior):
                raise _Incomplete("新表日期倒退或与旧表覆盖差异过大")
        except Exception as exc:
            reason = str(exc) if isinstance(exc, _Incomplete) else type(exc).__name__
            print(f"[warn] {date} 行业表第 {attempt} 次读取失败，{reason}")
            continue
        try:
            _store(folder / f"{date}.json", raw)
        except OSError:
            print(f"[warn] {date} 行业表未能缓存，本次仍使用已核对的 {updated} 数据")
        return updated, mapping
    if prior:
        print(f"[warn] {date} 行业表回退至证监会分类 {prior_date}，覆盖 {len(prior)} 只")
    else:
        print(f"[warn] {date} 无可用证监会分类，行业限制无法核实")
    return prior_date, prior


if __name__ == "__main__":
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            data = _fetch(sys.argv[1])
    except Exception as error:
        data = {"error": str(error) if isinstance(error, _Incomplete) else type(error).__name__}
    print(json.dumps(data))
