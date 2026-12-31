#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""520 优化版每日选股 + 台账 + PushPlus。

用法：
  python3 run_daily.py                         # 交易日收盘后跑，推送
  python3 run_daily.py --test --date 2026-12-22 # 回放测试，不写台账
  python3 run_daily.py --dry-run --no-push      # 只计算，不推送
"""
from __future__ import annotations

# Check manual launches and child retries before loading application modules.
if __name__ == "__main__":
    import os as _os
    import sys as _sys
    _gate = _os.path.expanduser("~/.local/bin/rg-auto")
    if _os.path.isfile(_os.path.expanduser("~/.config/runguard/managed")):
        if _os.spawnv(_os.P_WAIT, _gate, [_gate, "preflight", _os.path.abspath(__file__), *_sys.argv[1:]]):
            raise SystemExit(2)

import argparse
import datetime as dt
import time
from pathlib import Path

import pandas as pd

import config as cfg
import data
import ledger as lg
import push
import review as rv
import security
import strategy


def _start(T: str, days: int) -> str:
    return (pd.Timestamp(T) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")


def _index_ready(T: str, cache_dir: Path | None) -> pd.DataFrame:
    for attempt in range(3):
        idx = data.fetch_index(_start(T, cfg.INDEX_DAYS), T, cache_dir)
        if not idx.empty and str(idx["date"].max()) >= T:
            return idx
        if cache_dir is not None:
            break
        print(f"[warn] 指数数据未更新到 {T}（最后 {idx['date'].max() if not idx.empty else '空'}），"
              f"120s 后重试 {attempt+1}/3", flush=True)
        if attempt < 2:
            time.sleep(120)
    return idx


def _probe_ready(T: str, cache_dir: Path | None) -> bool:
    probes = ["000001", "600000", "300750", "601318", "688500"]
    ok = 0
    for code in probes:
        df = data.fetch_stock(code, _start(T, cfg.FETCH_DAYS), T, cache_dir)
        if not df.empty and str(df["date"].max()) >= T:
            ok += 1
    return ok >= 2


def _fmt_ret(x) -> str:
    return "—" if pd.isna(x) else f"{float(x)*100:+.2f}%"


def _top_table(top, executable_codes, held_codes, trade_ok, slots) -> str:
    if not top:
        return "今日无原始形态信号。"
    lines = []
    for s in top:
        code = str(s["code"]).zfill(6)
        if not trade_ok:
            ex = "不买"
        elif code in executable_codes:
            ex = "是"
        elif code in held_codes:
            ex = "已持有"
        elif len(executable_codes) >= slots:
            ex = "无空位"
        else:
            ex = "否"
        name = str(s.get("name", ""))
        lines.append(f"- **{code}** {name} ｜ 评分 {s.get('score', 0):.1f} ｜ "
                     f"量比 {s.get('volr', 0):.2f} ｜ 可买：{ex}")
    return "\n".join(lines)


def _holdings_table(hold: pd.DataFrame) -> str:
    if hold is None or hold.empty:
        return "无"
    lines = []
    for _, r in hold.iterrows():
        status = str(r.get("status", ""))
        if status == "exit_pending":
            status = f"待离场（{r.get('exit_reason','')}，{r.get('exit_date','')}开盘）"
        elif status == "holding":
            status = "持有"
        lines.append(f"- **{r.get('code','')}** {r.get('name','')} ｜ 入场 {r.get('entry_date','')} ｜ "
                     f"买 {r.get('entry_px',0):.2f} ｜ 现 {r.get('last_px',0):.2f} ｜ "
                     f"{_fmt_ret(r.get('ret_to_date_net'))} ｜ 持 {r.get('held_sessions',0):.0f} 日 ｜ {status}")
    return "\n".join(lines)


def _exits_table(ex: pd.DataFrame, T: str) -> str:
    if ex is None or ex.empty:
        return "无"
    lines = []
    for _, r in ex.iterrows():
        status = str(r.get("status", ""))
        reason = str(r.get("exit_reason", ""))
        if status == "exit_pending":
            action = f"次日开盘卖"
        elif reason == "time_close":
            action = "今日收盘卖（时间止损）"
        elif str(r.get("exit_date", "")) == T:
            action = "今日开盘已卖"
        else:
            action = "已离场"
        lines.append(f"- **{r.get('code','')}** {r.get('name','')} ｜ {reason} ｜ "
                     f"信号 {r.get('exit_signal_date','')} ｜ {action}")
    return "\n".join(lines)


def step(work, data_by_code, T, calendar, idx, universe, next_T, record=True):
    """The only daily decision path. Never let replay see a future bar."""
    data_by_code = {c: frame.loc[frame.date <= T].reset_index(drop=True)
                    if not frame.empty and (not frame.date.is_monotonic_increasing or frame.date.iloc[-1] > T) else frame
                    for c, frame in data_by_code.items() if frame is not None}
    idx = idx.loc[idx.date <= T]
    if idx.empty or not idx.date.is_monotonic_increasing or not idx.date.is_unique:
        raise ValueError("invalid index dates")
    regime = strategy.market_regime(idx, T)
    if regime["date"] != T or T not in calendar or (next_T and next_T <= T):
        raise ValueError("invalid index or session")
    # 1) 先更新已有台账（入场/离场/收益/5日）
    work = lg.update(work, data_by_code, T, calendar, idx)

    # 2) 扫描全市场原始形态信号
    signals = []
    for rec in universe:
        code = rec["code"]
        name = str(rec.get("name", ""))
        if cfg.EXCLUDE_ST and "ST" in name.upper():
            continue
        if cfg.EXCLUDE_BSE and code.startswith(("920", "83", "87", "88", "43")):
            continue
        df = data_by_code.get(code)
        if not strategy.is_clean(df):
            continue
        if cfg.MIN_AMOUNT20 and float(df["amount"].tail(20).mean()) < cfg.MIN_AMOUNT20:
            continue
        f = strategy.features(df, T, calendar)
        if f and f["signal"]:
            f["code"] = code
            f["name"] = rec.get("name", "")
            signals.append(f)
    top, n_signals, batch_day, trade_ok = strategy.select(signals, regime["ok"])
    slots, held_codes = lg.open_slots(work, next_T)

    executable_codes: set[str] = set()
    if trade_ok:
        for s in top:
            if len(executable_codes) >= slots:
                break
            c = str(s["code"]).zfill(6)
            if c in held_codes:
                continue
            executable_codes.add(c)
    n_exec = len(executable_codes)

    # 3) 写入新观察/新可执行（仅 live；测试/dry-run 不动台账）
    if record:
        rows = lg.pick_rows(top, T, next_T, executable_codes)
        work = lg.append_picks(work, rows)

    return work, top, n_signals, batch_day, trade_ok, slots, held_codes, executable_codes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="指定信号日 YYYY-MM-DD；默认最近交易日")
    ap.add_argument("--test", action="store_true", help="回放测试：不写台账/状态")
    ap.add_argument("--dry-run", action="store_true", help="只计算/写报告，不推送、不写状态")
    ap.add_argument("--no-push", action="store_true", help="不推送")
    ap.add_argument("--force", action="store_true", help="忽略当日已推送标记")
    ap.add_argument("--force-review", action="store_true", help="强制生成5日统计")
    ap.add_argument("--limit", type=int, default=0, help="只扫描前 N 只（仅测试）")
    ap.add_argument("--threads", type=int, default=cfg.THREADS)
    ap.add_argument("--cache-dir", default="", help="本地缓存目录（sina/ + index_sh000300.csv）")
    ap.add_argument("--panel-cache", default="", help="hfq 历史缓存 panel.csv.gz")
    ap.add_argument("--print-content", action="store_true")
    args = ap.parse_args()

    lg.ensure_dirs()
    calendar = data.trade_calendar_dash()
    today = dt.date.today().strftime("%Y-%m-%d")
    if args.date:
        T = args.date
        if T not in calendar:
            raise SystemExit(f"[error] {T} 不是交易日")
    else:
        if today not in calendar:
            print(f"[info] {today} 非交易日，跳过")
            return
        T = today
    next_T = data.next_trade_date_dash(T)
    if not next_T:
        raise SystemExit(f"[error] 找不到 {T} 的下一交易日")

    live = not (args.test or args.dry_run or args.no_push)
    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    print(f"[run] T={T} next={next_T} live={live} cache={cache_dir}", flush=True)

    # 安全基线：在抓数据/跑策略之前执行；live 不通过则暂停选股并推送异常
    sec = security.run_checks()
    print(f"[security] {sec['summary']}", flush=True)
    if live:
        security.write_report(sec)
    if live and not sec["ok"]:
        detail = []
        for key, label in security.LABELS:
            for f in sec["checks"].get(key, {}).get("failures", [])[:3]:
                detail.append(f"- {label}：{f}")
        msg = "\n".join([f"## 安全基线异常 · {T}", f"- {sec['summary']}"] + detail +
                        ["", "今日选股已暂停；请检查后重新部署。"])
        print(msg)
        if cfg.PUSH_ENABLED:
            push.send(security.EXPECTED_TITLE, msg)
        return

    idx = _index_ready(T, cache_dir)
    if idx.empty or str(idx["date"].max()) < T:
        msg = f"## {T} 收盘\n\n指数数据未更新，今日暂停选股。"
        print(msg)
        if live and cfg.PUSH_ENABLED:
            push.send(cfg.PUSH_TITLE, msg)
        return
    if idx.empty or not idx.date.is_monotonic_increasing or not idx.date.is_unique:
        raise ValueError("invalid index dates")
    regime = strategy.market_regime(idx, T)
    print(f"[run] CSI300 close={regime['close']} ma200={regime['ma200']} ok={regime['ok']}", flush=True)

    panel_path = Path(args.panel_cache) if args.panel_cache else (cfg.PANEL_FILE if cfg.PANEL_FILE.exists() else None)
    use_panel = bool(panel_path and panel_path.exists() and not args.cache_dir)

    if live and not use_panel:
        ready = _probe_ready(T, cache_dir)
        tries = 0
        while not ready and tries < 2:
            print(f"[warn] 个股数据未更新到 {T}，120s 后重试 {tries+1}/2", flush=True)
            time.sleep(120)
            ready = _probe_ready(T, cache_dir)
            tries += 1
        if not ready:
            msg = f"## {T} 收盘\n\n个股数据未更新，今日暂停选股。"
            print(msg)
            if cfg.PUSH_ENABLED:
                push.send(cfg.PUSH_TITLE, msg)
            return

    state = lg.read_state()
    if live and not args.force and str(state.get("last_push_date", "")) == T:
        print(f"[info] {T} 已推送过，跳过（--force 可重跑）")
        return

    ledger_df = lg.read_ledger()
    work = ledger_df.copy()
    universe = data.load_universe()
    if args.limit:
        universe = universe[: args.limit]
        print(f"[warn] --limit {args.limit}，只扫描前 {len(universe)} 只（仅测试）", flush=True)

    # 数据：优先用 panel 历史缓存 + 每日新浪批量快照；没有 panel 时退回逐只抓取
    if use_panel:
        panel = data.load_panel(panel_path)
        print(f"[data] panel {len(panel)} codes from {panel_path}", flush=True)
        if live and not args.limit:
            codes = list(panel.keys())
            quotes = data.batch_quotes(codes, threads=args.threads)
            ready = sum(1 for q in quotes.values() if q.get("date") == T)
            tries = 0
            while ready < 100 and tries < 2:
                print(f"[warn] 批量快照未更新到 {T}（ready={ready}），60s 后重试 {tries+1}/2", flush=True)
                time.sleep(60)
                quotes = data.batch_quotes(codes, threads=args.threads)
                ready = sum(1 for q in quotes.values() if q.get("date") == T)
                tries += 1
            if ready < 100:
                msg = f"## {T} 收盘\n\n批量行情未更新，今日暂停选股。"
                print(msg)
                if cfg.PUSH_ENABLED:
                    push.send(cfg.PUSH_TITLE, msg)
                return
            panel, n_up = data.update_panel(panel, quotes, T)
            data.save_panel(panel, panel_path, keep_rows=cfg.PANEL_KEEP_ROWS)
            print(f"[data] panel update {n_up} codes, batch ready={ready}", flush=True)
        data_by_code = panel
    else:
        # 台账里的票（含已离场/观察）也要取数据，用于更新；不在 universe 的补进来
        ledger_codes = sorted(set(ledger_df["code"].astype(str).str.zfill(6))) if not ledger_df.empty else []
        uni_codes = {r["code"] for r in universe}
        extra = [{"code": c, "name": ""} for c in ledger_codes if c not in uni_codes]
        fetch_list = universe + extra
        data_by_code = data.fetch_universe(fetch_list, _start(T, cfg.FETCH_DAYS), T,
                                           threads=args.threads, cache_dir=cache_dir)

    work, top, n_signals, batch_day, trade_ok, slots, held_codes, executable_codes = step(
        work, data_by_code, T, calendar, idx, universe, next_T, live)
    n_exec = len(executable_codes)

    # 4) 今日离场/持仓
    ex = work[(work["executable"] == 1) &
              ((work["exit_signal_date"].astype(str) == T) |
               (work["exit_date"].astype(str) == T))].copy() if not work.empty else work
    hold = work[(work["executable"] == 1) &
                (work["status"].isin(["holding", "exit_pending"]))].copy() if not work.empty else work

    # 5) 5日复盘
    push_hist = lg.read_push_history()
    next_count = int(state.get("push_count", 0)) + 1
    review_due = bool(args.force_review or (live and next_count % 5 == 0))
    new_ph = dict(
        push_date=T, market_ok=regime["ok"], market_close=regime["close"],
        market_ma200=regime["ma200"], in_bear=not regime["ok"],
        n_signals=n_signals, batch_day=batch_day, trade_ok=trade_ok,
        n_top=len(top), n_executable=n_exec, free_slots=slots, push_count=next_count,
        report_path=str((cfg.REPORT_DIR / f"{T if live else ('test_' if args.test else 'dryrun_') + T}.md")),
    )
    ph_for_review = pd.concat([push_hist, pd.DataFrame([new_ph])], ignore_index=True)
    review_text = rv.build_review(work, ph_for_review) if review_due else ""
    if not review_due:
        if live:
            review_text = f"### 5日统计\n下次复盘：再推送 {5 - (next_count % 5) if next_count % 5 else 5} 次（本次第 {next_count} 次）"
        else:
            review_text = "### 5日统计\n测试/dry-run 不计入 5 日周期"

    # 6) 推送内容
    lines = [f"## {T} 收盘 · 520优化版"]
    lines.append(f"- {sec['summary']}")
    if args.test:
        lines.append("> 测试回放：不写入台账/状态")
    elif args.dry_run or args.no_push:
        lines.append("> dry-run：不推送/不写状态")
    if args.limit:
        lines.append(f"> 注意：本次只扫描前 {len(universe)} 只（LIMIT 测试）")
    ma = "—" if regime["ma200"] is None else f"{regime['ma200']:.2f}"
    lines.append(f"- 大盘：沪深300 收盘 {regime['close']:.2f} / MA200 {ma} → "
                 f"{'通过' if regime['ok'] else '不通过'}")
    lines.append(f"- 同类信号：{n_signals} 只；批量信号日：{'是' if batch_day else '否'}；"
                 f"策略：{'可交易' if trade_ok else ('空仓（批量日）' if batch_day else '空仓（大盘过滤）')}")
    if top:
        if trade_ok:
            lines.append("## 今日选股（T+1 开盘；可买=是，最多 10 只等权）")
        else:
            lines.append("## 观察池（不买；仅研究）")
        lines.append(_top_table(top, executable_codes, held_codes, trade_ok, slots))
    else:
        lines.append("今日无原始形态信号。")
    lines.append(f"- 组合：10 槽位，当前空位 {slots}；本次可执行 {n_exec} 只。"
                 + ("按排名填满空位。" if trade_ok else "本次不执行。"))
    lines.append("## 持仓（已入场）")
    lines.append(_holdings_table(hold))
    lines.append("## 今日离场")
    lines.append(_exits_table(ex, T))
    lines.append(review_text)
    lines.append("---")
    lines.append("研究/纸面跟踪，不构成投资建议。T+1 开盘买；涨停/停牌跳过；"
                 "死叉/7% 止损次日开盘，40 日时间止损当日收盘。"
                 "价格为新浪 hfq 复权价（与行情软件原始价不同）；数据源为 hfq 历史缓存 + 当日新浪批量快照。")
    content = "\n".join(lines)

    report_path = cfg.REPORT_DIR / (f"{T}.md" if live else (f"test_{T}.md" if args.test else f"dryrun_{T}.md"))
    report_path.write_text(content, encoding="utf-8")
    print(f"[report] {report_path}", flush=True)
    if args.print_content or args.test or args.dry_run:
        print(content)

    if not args.dry_run and not args.no_push and cfg.PUSH_ENABLED:
        n = push.send(cfg.PUSH_TITLE, content)
        print(f"[push] title={cfg.PUSH_TITLE!r} ok={n}", flush=True)
    elif not cfg.PUSH_ENABLED:
        print("[info] push disabled by BETA520_PUSH=0")

    if live:
        lg.write_ledger(work)
        lg.write_push_history(ph_for_review)
        state["push_count"] = next_count
        state["last_push_date"] = T
        state["last_signal_date"] = T
        lg.write_state(state)
        print(f"[state] push_count={next_count} last_push_date={T}", flush=True)
    else:
        print("[info] test/dry-run：未写台账/状态", flush=True)


if __name__ == "__main__":
    main()
