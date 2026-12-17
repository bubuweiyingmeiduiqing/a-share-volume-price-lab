#!/usr/bin/env python3
"""Independent, allowlisted paper telemetry. Never run from the trading process."""
import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
import fcntl
import getpass
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

HOME = Path.home()
LOCAL = HOME / ".local/state/kai/feedback"
SECRET = HOME / ".config/kai/feedback.json"
RUN = HOME / "regular_paper"
SOURCE = HOME / "a-share-volume-price-lab"
BRANCH = "vps-runtime"
CN = timezone(timedelta(hours=8))
STATUS = "kai/paper-deploy"
SHA = r"[0-9a-f]{40}"
DAY = r"[0-9]{8}"


class Stop(Exception):
    """Only static, non-sensitive diagnostics may be logged."""


def require(ok, message):
    if not ok:
        raise Stop(message)


def text(x, pattern):
    if not isinstance(x, str) or not re.fullmatch(pattern, x):
        raise ValueError()
    return x


def number(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError()
    return x


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()


def read(path):
    return json.loads(path.read_bytes())


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def paper(account, beta=False):
    initial = number(account["initial"])
    if initial <= 0:
        raise ValueError()
    curve = []
    peak = 1.
    drawdown = 0.
    for row in account["equity_history"]:
        nav = number(row["equity"]) / initial
        peak = max(peak, nav)
        drawdown = max(drawdown, 1 - nav/peak)
        curve.append([text(row["date"], DAY), round(nav, 7), number(row["ret"])])
    def lot(row):
        return dict(code=text(row["code"], r"[0-9]{6}"),
                    lane=text(row["lane"], "B1|B2") if beta else "regular",
                    entry=text(row["entry_date"], DAY), price=number(row["entry_price"]))
    positions = [dict(lot(p), stop=number(p["stop"]), last=number(p["last_close"]),
                      pending_exit=bool(p.get("exit"))) for p in account["positions"]]
    # An exit may be partial. Do not treat exit rows as round trips.
    exits = [dict(lot(t), day=text(t["date"], DAY), exit_price=number(t["exit_price"]),
                  ret=number(t["ret"]), pnl_on_initial=round(number(t["pnl"])/initial, 9))
             for t in account["trades"]]
    return dict(as_of=curve[-1][0] if curve else None, nav=curve[-1][1] if curve else None,
                max_drawdown=round(drawdown, 7), curve=curve, positions=positions, exits=exits)


def beta_data(state):
    env = read(state/"beta2/book.json")
    b = env["book"]
    if hashlib.sha256(encode(b)).hexdigest() != env["sha256"]:
        raise ValueError()
    out = paper(b["account"], True)
    if out["as_of"] != b["date"]:
        raise ValueError()
    plan = b["plan"]
    f = plan["filters"]
    r = b["research"]
    summary = {}
    for lane in ("B1", "B2", "B1A"):
        rows = r[lane]
        summary[lane] = dict(watch=len(rows), passed=sum(bool(x.get("passed")) for x in rows),
                             ordered=sum(bool(x.get("ordered")) for x in rows),
                             codes=[text(x["code"], r"[0-9]{6}") for x in rows
                                    if x.get("passed") or lane == "B1A"])
    reasons = {"": "none", "市场状态禁开仓": "regime", "市场广度无效": "invalid_breadth",
               "市场广度不足": "breadth", "缺同日资金快照": "missing_flow",
               "无强势双流入概念": "no_strong_inflow"}
    out.update(block_reason=reasons.get(f["blocked"], "other"), version=text(f["version"], r"[0-9]{1,3}\.[0-9]{1,3}"),
               state=text(f["state"], "COLD|REPAIR|TREND|CRASH|HOT"),
               blocked=bool(f["blocked"]), strong=number(f["strong"]),
               valid=number(r["valid"]), pool=number(r["pool"]), errors=number(r["errors"]),
               signals=summary, plan_for=text(plan["for_date"], DAY) if plan["for_date"] else None,
               buys=[dict(code=text(x["code"], r"[0-9]{6}"), lane=text(x["lane"], "B1|B2"),
                          atr=number(x["atr14"]), limit=number(x["limit"]), stop=number(x["stop"]))
                     for x in plan["buys"]])
    return out


def jobs(state):
    uri = (state/"operations.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
        return [dict(day=text(d, DAY), job=text(j, "pre|close|check"),
                     stamp=text(t, r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}"), ok=bool(ok))
                for d,j,t,ok in db.execute(
                    "SELECT day,job,stamp,ok FROM runs WHERE job IN ('pre','close','check') "
                    "ORDER BY day DESC,stamp DESC LIMIT 21")]


def diagnostics(run):
    # Never copy log text, exception messages, URLs or account metadata.
    result = {}
    for name, path in (("sync",run.parent/"deploy-sync.log"), ("close",run/"logs/cron.log"),
                       ("pre",run/"logs/premarket.log"), ("check",run/"logs/watchdog.log")):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size-65536))
            sample = f.read(65536).lower()
        result[name] = dict(mtime=int(path.stat().st_mtime),
                            counts={key:sample.count(key.encode()) for key in
                                    ("traceback", "timeout", "error", "warn", "失败", "异常")})
    return result


def collect(run, now):
    state = run/"state"
    out = dict(schema=1, captured_at=now.isoformat(timespec="minutes"), issues=[])
    def part(key, fn):
        try:
            out[key] = fn()
        except Exception as e:
            out["issues"].append(key + (".missing" if isinstance(e, FileNotFoundError) else ".invalid"))

    def deployment():
        from deploy_check import check
        d = check(run)
        m = read(state/"deploy_manifest.json")
        if not m.get("files") or not m.get("config_files"):
            raise ValueError()
        return dict(commit=text(d["commit"], SHA), verified=bool(d["ok"]),
                    deployed_at=datetime.fromisoformat(d["deployed_at"]).isoformat(),
                    changed=len(d["bad"]), missing=len(d["missing"]), extra=len(d["extra"]))

    part("deployment", deployment)
    part("regular", lambda: paper(read(state/"account.json")))
    part("beta2", lambda: beta_data(state))
    part("jobs", lambda: jobs(state))
    part("logs", lambda: diagnostics(run))
    part("fetched_main", lambda: text(subprocess.check_output(
        ["git","-C",str(SOURCE),"rev-parse","refs/remotes/origin/main"],
        stderr=subprocess.DEVNULL, timeout=5, text=True).strip(), SHA))
    dep = out.get("deployment", {})
    if not dep.get("verified"):
        out["issues"].append("deploy.unverified")
    if dep.get("commit") != out.get("fetched_main"):
        out["issues"].append("deploy.out_of_sync")
    reg, beta = out.get("regular",{}), out.get("beta2",{})
    if not reg.get("as_of") or reg["as_of"] != beta.get("as_of"):
        out["issues"].append("settlement.date_mismatch")
    if reg.get("as_of"):
        try:
            out["settlement_age_days"] = (now.date() - datetime.strptime(reg["as_of"], "%Y%m%d").date()).days
        except ValueError:
            out["issues"].append("settlement.invalid_day")
    if beta.get("errors"):
        out["issues"].append("beta2.observation_errors")
    if not out.get("jobs"):
        out["issues"].append("jobs.unknown")
    else:
        latest = {}
        for row in out["jobs"]:
            latest.setdefault(row["job"], row)
        out["issues"].extend(j+".failed" for j,x in latest.items() if not x["ok"])
        if latest.get("close",{}).get("day") != reg.get("as_of"):
            out["issues"].append("jobs.close_mismatch")
    return out


class GitHub:
    def __init__(self, config):
        self.repo = text(config["repo"], r"[A-Za-z0-9_-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*")
        self.token = text(config["token"], r"github_pat_[A-Za-z0-9_]+")
        self.repo_id = config.get("id")

    def api(self, method, suffix, data=None, missing=False):
        # Fixed host, no redirect handling, no token in URLs or process arguments.
        conn = http.client.HTTPSConnection("api.github.com", timeout=18)
        try:
            conn.request(method, "/repos/"+self.repo+suffix,
                         None if data is None else encode(data),
                         {"Authorization":"Bearer "+self.token, "User-Agent":"kai-paper-feedback",
                          "Accept":"application/vnd.github+json", "Content-Type":"application/json"})
            res = conn.getresponse()
            if missing and res.status == 404:
                return None
            if res.status not in (200, 201):
                raise Stop(f"GitHub {method} {suffix.split('/')[1:2]} HTTP {res.status}")
            return json.loads(res.read())
        finally:
            conn.close()

    def verify(self):
        meta = self.api("GET", "")
        require(meta.get("private") is True and meta.get("visibility") == "private"
                and meta["full_name"].lower() == self.repo.lower()
                and not meta.get("archived"), "拒绝写入非私有、重定向或归档仓库")
        require(meta.get("default_branch") != BRANCH and meta.get("size") is not None,
                "请先建好默认分支，不能用 vps-runtime 作为默认分支")
        require(self.repo_id in (None, meta["id"]), "私库 ID 已变更，停止回传")
        self.repo_id = meta["id"]
        return self.repo_id

    def publish(self, snapshot):
        self.verify()
        head = self.api("GET", "/git/ref/heads/"+BRANCH, missing=True)
        if not head:
            self.api("GET", "/commits/HEAD")
        payload = encode(snapshot)
        require(len(payload) <= 4_000_000, "快照超过 4MB，已停止上传")
        stamp = snapshot["captured_at"]
        message = "kai-paper/v1 "+stamp+" "+hashlib.sha256(payload).hexdigest()+" [skip ci]"
        tree = {}
        parents = []
        previous = None
        if head:
            sha = text(head["object"]["sha"], SHA)
            previous = self.api("GET", "/git/commits/"+sha)
            require(previous["message"].startswith("kai-paper/v1 "), "分支已由其他用途占用")
            require(previous["message"].split()[1] <= stamp, "拒绝用旧快照覆盖较新记录")
            tree["base_tree"] = previous["tree"]["sha"]
            parents = [sha]
        if not previous or previous["message"].strip() != message:
            tree["tree"] = [dict(path=path, mode="100644", type="blob", content=payload.decode())
                            for path in ("latest.json", "daily/"+stamp[:10]+".json")]
            tree_sha = self.api("POST", "/git/trees", tree)["sha"]
            sha = self.api("POST", "/git/commits",
                           dict(message=message, tree=tree_sha, parents=parents))["sha"]
            self.verify()
            if head:
                self.api("PATCH", "/git/refs/heads/"+BRANCH, dict(sha=sha, force=False))
            else:
                self.api("POST", "/git/refs", dict(ref="refs/heads/"+BRANCH, sha=sha))
        saved = self.api("GET", "/git/ref/heads/"+BRANCH)
        require(saved["object"]["sha"] == sha, "远端分支校验失败")
        dep = snapshot.get("deployment", {})
        ok = bool(dep.get("verified") and dep.get("commit") == snapshot.get("fetched_main"))
        desc = ("deployed " + dep.get("commit","unknown")[:12] +
                (" verified" if ok else " check failed or behind fetched main"))
        self.api("POST", "/statuses/"+sha, dict(context=STATUS, description=desc,
                                                state="success" if ok else "failure"))
        return sha


def cron(enable):
    marker = "# kai-private-feedback-v1"
    env = dict(os.environ, LC_ALL="C")
    result = subprocess.run(["crontab","-l"], text=True, capture_output=True, env=env)
    require(result.returncode == 0 or (result.returncode == 1 and
            result.stderr.startswith("no crontab for ")), "无法读取 crontab，未更新")
    lines = [x for x in result.stdout.splitlines() if not x.endswith(marker)]
    if enable:
        # VPS uses CST. Outside the scheduled trading and watchdog windows.
        for when in ("5 9,16", "35 9,17", "50 16", "30 20"):
            lines.append(when+' * * * /usr/bin/timeout 240 /usr/bin/python3 -I '
                         '"$HOME/.local/state/kai/feedback/runtime_feedback.py" run '
                         '>> "$HOME/.local/state/kai/feedback/sync.log" 2>&1 '+marker)
    content = "".join(line+"\n" for line in lines)
    if content != result.stdout:
        atomic(LOCAL/"crontab.before", result.stdout.encode())
        subprocess.run(["crontab","-"], input=content, text=True, check=True, capture_output=True)


def upload(config, snapshot):
    gh = GitHub(config)
    commit = gh.publish(snapshot)
    print(snapshot["captured_at"], BRANCH, commit[:12], "issues", snapshot["issues"], flush=True)
    atomic(LOCAL/"receipt.json", encode(dict(time=snapshot["captured_at"], commit=commit,
                                             issues=snapshot["issues"])))
    return gh.repo_id


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install","run","preview","disable"])
    parser.add_argument("--repo", help="owner/private-repo for install")
    args = parser.parse_args()
    os.umask(0o077)
    LOCAL.mkdir(parents=True, exist_ok=True)
    with (LOCAL/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "disable":
            cron(False)
            print("回传定时任务已停，历史记录未删除")
            return
        here = Path(__file__).resolve().parent
        lib = here/"regular_paper" if (here/"regular_paper").is_dir() else here
        sys.path.insert(0, str(lib))
        require((RUN/"state").is_dir(), "找不到 regular_paper/state")
        if args.action == "install":
            require(args.repo and sys.stdin.isatty(), "安装需交互终端及 --repo owner/private-repo")
            require(time.localtime().tm_gmtoff == 28800, "请先确认 VPS cron 使用 UTC+8")
            config = dict(repo=args.repo, token=getpass.getpass("私库 fine-grained PAT（不回显）: ").strip())
        elif args.action == "run":
            require(not SECRET.is_symlink() and SECRET.stat().st_mode & 0o077 == 0
                    and SECRET.stat().st_uid == os.getuid(), "请检查令牌文件属主和权限")
            config = read(SECRET)
            require(type(config.get("id")) is int, "私库 ID 缺失，需重新安装")
        snapshot = collect(RUN, datetime.now(CN))
        if args.action == "preview":
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
            return
        if args.action == "install":
            config["id"] = upload(config, snapshot)
            atomic(SECRET, encode(config))
            for source in (Path(__file__).resolve(), lib/"deploy_check.py"):
                atomic(LOCAL/source.name, source.read_bytes())
            cron(True)
            print("已验证私库写入和 Commit Status，定时回传已安装")
            return
        # Rebuild from authoritative ledgers on each run. Retry one transient failure.
        try:
            upload(config, snapshot)
        except (OSError, http.client.HTTPException):
            time.sleep(5)
            upload(config, snapshot)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(datetime.now(CN).isoformat(timespec="seconds"), "回传失败",
              str(e) if isinstance(e, Stop) else type(e).__name__, file=sys.stderr)
        sys.exit(1)
