"""Bark notifications. No trading state writes. No keys in URLs or logs."""
from __future__ import annotations

import fcntl
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from datetime import datetime, timezone, timedelta

KEY = Path.home() / ".config" / "kai" / "bark.key"
STATE = Path.home() / ".local" / "state" / "kai" / "bark"
CN = timezone(timedelta(hours=8))


def post(key, title, body, group, level):
    payload = json.dumps(dict(device_key=key, title=title, body=body,
                              group=group, level=level), ensure_ascii=False).encode()
    conn = http.client.HTTPSConnection("api.day.app", timeout=4)
    try:
        conn.request("POST", "/push", payload, {"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(8192))["code"] == 200
    finally:
        conn.close()


def send(event, title, body, group, level="active"):
    try:
        key = os.getenv("BARK_KEY", "").strip()
        if not key and KEY.is_file():
            key = KEY.read_text().strip()
        if not key:
            print("[Bark] 未配置设备，跳过通知")
            return False
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        tag = hashlib.sha256(event.encode()).hexdigest()
        with (STATE / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            marker = STATE / tag
            if marker.exists():
                return True
            if not post(key, title, body, group, level):
                print("[Bark] 服务未确认接收")
                return False
            marker.touch(mode=0o600)
            try:
                (STATE / "last_success").touch(mode=0o600)
            except OSError:
                pass
            return True
    except Exception as exc:
        print("[Bark] 发送失败", type(exc).__name__)
        return False


def setup():
    if not sys.stdin.isatty():
        raise SystemExit("请在交互式终端配置")
    key = getpass.getpass("Bark 设备 Key（不回显，只输入 Key）：").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", key):
        raise SystemExit("请输入设备 Key，不含网址")
    if not post(key, "VPS · Bark 测试", "量价模拟盘通知通道测试", "部署", "active"):
        raise SystemExit("Bark 未确认接收，原配置未修改")
    KEY.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=KEY.parent, delete=False) as f:
        f.write(key)
    os.replace(f.name, KEY)
    print("Bark 已受理测试消息，设备 Key 已存入本机权限 600 的配置文件")


def alerts(book, previous=None):
    date = book["date"]
    research = book.get("research") or {}
    prior = (previous or {}).get("research") or {}
    for lane in ("B1", "B2"):
        buys = {p["code"]: p for p in book["plan"]["buys"] if p["lane"] == lane}
        old = {x["code"] for x in prior.get(lane, []) if x["passed"]}
        rows = {x["code"]: x for x in research.get(lane, [])
                if x["passed"] and x["code"] not in old}
        rows.update(buys)
        for code, x in rows.items():
            if code in buys:
                detail = "已列次日模拟计划，未成交｜" + x["signal"]
            else:
                detail = "已确认，未下单｜" + x["metrics"] + "｜" + x["status"]
            yield (f"{date}:{lane}:{code}:signal", f"{lane} 信号 · {x['name']} {code}",
                   f"{date} 收盘｜{detail}", lane)
    for p in book["account"]["positions"]:
        x = p.get("exit") or {}
        if x.get("date") != date or not x["reason"].startswith(
                ("止损", "买入日触及止损", "趋势走坏", "市场急跌", "放量急跌", "时间止损")):
            continue
        yield (f"{date}:{p['lane']}:{p['code']}:exit",
               f"{p['lane']} 结构失效 · {p['name']} {p['code']}",
               f"{date} 收盘｜{x['reason']}｜模拟退出待执行", p["lane"], "timeSensitive")


def notify_close(state, date):
    import beta
    root = Path(state) / beta.BOOK_DIR
    b = beta.read(root)
    if not b or b["date"] != date or date != datetime.now(CN).strftime("%Y%m%d"):
        return
    history = b["account"]["equity_history"]
    previous = None
    if len(history) >= 2:
        day = history[-2]["date"]
        try:
            env = json.loads((root / (day + ".snapshot")).read_bytes())
            if (env["book"]["date"] == day and
                    hashlib.sha256(beta.encode(env["book"])).hexdigest() == env["sha256"]):
                previous = env["book"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    events = list(alerts(b, previous))
    for kind in ("exit", "signal"):
        for lane in ("B1", "B2"):
            items = [e for e in events if e[3] == lane and e[0].endswith(":" + kind)]
            if not items:
                continue
            items.sort(key=lambda e: ("未下单" in e[2], e[0]))
            label = "结构失效" if kind == "exit" else "重要信号"
            detail = [e[1].split(" · ", 1)[1] + "｜" + e[2].split("｜", 1)[1]
                      for e in items[:5]]
            if len(items) > 5:
                detail.append("其余见当日 Beta 复盘")
            send(f"{date}:{lane}:{kind}", f"{lane} {label} · {len(items)} 只",
                 f"{date} 收盘模拟\n" + "\n".join(detail), lane,
                 "timeSensitive" if kind == "exit" else "active")


def deployment(kind, sha, apps):
    if kind == "update":
        send("update:" + sha, "量价系统 · 发现代码更新",
             f"main {sha[:7]}｜待部署 {apps}", "部署", "passive")
    elif kind == "success":
        send("success:" + sha + ":" + apps, "量价系统 · 部署成功",
             f"{apps}｜{sha[:7]}｜部署清单版本一致", "部署", "passive")
    else:
        raise ValueError("unknown event")


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        try:
            setup()
        except Exception as exc:
            raise SystemExit("配置失败：" + type(exc).__name__) from None
    else:
        deployment(*sys.argv[1:])
