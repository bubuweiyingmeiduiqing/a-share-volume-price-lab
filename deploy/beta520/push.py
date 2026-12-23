# -*- coding: utf-8 -*-
"""PushPlus 推送。token 不写进仓库：优先环境变量，其次复用同机已有配置。"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from config import PUSH_TIMEOUT

PUSH_API = "https://www.pushplus.plus/send"


def load_tokens() -> list[str]:
    env = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if env:
        return [t.strip() for t in env.split(",") if t.strip()]

    for cfg in (
        Path.home() / "price_action_paper" / "config.py",
        Path.home() / "daban_paper" / "config.py",
    ):
        if not cfg.exists():
            continue
        ns: dict = {"__file__": str(cfg)}
        try:
            exec(compile(cfg.read_text(encoding="utf-8"), str(cfg), "exec"), ns)
        except Exception:
            continue
        got = ns.get("PUSH_TOKENS") or []
        if isinstance(got, str):
            got = [x.strip() for x in got.split(",") if x.strip()]
        got = [str(x) for x in got if str(x).strip()]
        if got:
            return got
    return []


def send(title: str, content: str, tokens: list[str] | None = None) -> int:
    tokens = tokens if tokens is not None else load_tokens()
    if not tokens:
        print("[warn] 没有 PushPlus token（PUSHPLUS_TOKEN / ~/price_action_paper/config.py）")
        return 0
    ok = 0
    for token in tokens:
        try:
            payload = json.dumps(
                {
                    "token": token,
                    "title": title,
                    "content": content,
                    "template": "markdown",
                },
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                PUSH_API,
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            resp = urllib.request.urlopen(req, timeout=PUSH_TIMEOUT).read().decode("utf-8", "replace")
            try:
                code = json.loads(resp).get("code")
            except Exception:
                code = None
            if code == 200 or '"code":200' in resp:
                ok += 1
            else:
                print(f"[warn] push 返回: {resp[:200]}")
        except Exception as e:  # noqa: BLE001
            print(f"[warn] push 失败: {e}")
    return ok
