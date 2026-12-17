"""Read-only strategy observer. Writes only its own database and static page."""
from __future__ import annotations
import hashlib
import http.client
import json
import os
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import beta
import config
import deploy_check
import portfolio
import webboard

CN = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parent
REPO = Path.home() / "a-share-volume-price-lab"
# Update rule IDs only when decision logic changes. Engineering changes stay separate.
RULES = {"常规": "常规 1.1", "B1": "B1 Beta 1", "B2": "B2 Beta 1"}
NOTES = {
    "ops": ("运维", "上线移动端策略管理中心", "分开核验部署、结算与推送，按信号版本跟踪后续表现。"),
    "03c9716": ("展示", "增加扫描数和选股漏斗", "排查空仓是由市场限制还是筛选造成。"),
    "4cc899a": ("风控", "行业约束延伸到模拟成交", "核对行业分类日期及成交后集中度。"),
    "f508bdc": ("策略", "启用 B1 / B2，移除打板策略", "独立记账，比较确认信号与实际模拟成交。"),
    "cbdca32": ("研究", "增加观察名单与五日筛选复盘", "观察、初筛、确认、计划分开记录。"),
    "b1b83fe": ("运维", "加入 Bark 分级提醒", "核对新信号、结构失效和部署通知是否重复。"),
}


def read(path):
    try:
        obj = json.loads(path.read_text())
        return obj if isinstance(obj, dict) else {}
    except (ValueError, OSError):
        return {}


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS releases(sha TEXT PRIMARY KEY, day TEXT, title TEXT, parent TEXT);
    CREATE TABLE IF NOT EXISTS deployments(stamp TEXT, sha TEXT, verified INTEGER, params TEXT,
        pool TEXT, PRIMARY KEY(stamp,sha));
    CREATE TABLE IF NOT EXISTS runs(day TEXT, job TEXT, stamp TEXT, ok INTEGER, sha TEXT,
        PRIMARY KEY(day,job));
    CREATE TABLE IF NOT EXISTS signals(day TEXT,lane TEXT,code TEXT,version TEXT,price REAL,
        planned INTEGER,filled INTEGER,r5 REAL,r10 REAL,r20 REAL,PRIMARY KEY(day,lane,code));
    CREATE TABLE IF NOT EXISTS cohorts(entry TEXT,code TEXT,lane TEXT,version TEXT,
        PRIMARY KEY(entry,code,lane));
    """)


def git_history(db):
    try:
        raw = subprocess.check_output(["git", "-C", str(REPO), "log", "-80",
              "--format=%H%x09%ct%x09%p%x09%s", "origin/main"], timeout=3,
              stderr=subprocess.DEVNULL, text=True)
        records = []
        for line in raw.splitlines():
            sha, day, parent, title = line.split("\t", 3)
            records.append((sha, datetime.fromtimestamp(int(day),CN).isoformat(), title[:160], parent[:7]))
        db.executemany("INSERT OR IGNORE INTO releases VALUES(?,?,?,?)", records)
        return records[0][0]
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return ""


def versions(p):
    opts = {k:v for k,v in p.values.items() if k.startswith("universe.")}
    pool = hashlib.sha256(json.dumps(opts, sort_keys=True).encode()).hexdigest()[:7]
    return f"{p.meta.get('version','?')} · {p.digest[:7]}", f"前{p.get('universe.max_scan')} · {pool}"


def track(db, day, market, p, plan, book, acct):
    if not market or market.date != day:
        return
    import data
    days = [d for d in (data._CAL or []) if d <= day]
    params, pool = versions(p)
    def version(lane, entry=None):
        label = RULES[lane]
        if lane != "常规":
            v = (entry.get("beta_version", "1") if entry is not None else
                 (book or {}).get("plan", {}).get("filters", {}).get("version", "1"))
            label = f"{lane} Beta {v}"
        return f"{label} / {params} / {pool}"
    for lane, a in (("常规", acct), ("Beta", (book or {}).get("account", {}))):
        for pos in a.get("positions", []) + a.get("trades", []):
            if pos["entry_date"] != day:
                continue
            tag = "常规" if lane == "常规" else pos.get("lane")
            if tag not in RULES:
                continue
            # Prefer the version that produced the order, even after a deployment.
            rec = db.execute("SELECT version FROM signals WHERE day=? AND lane=? AND code=?",
                             (days[-2], tag, pos["code"])).fetchone() if len(days)>1 and days[-1]==day else None
            db.execute("INSERT OR IGNORE INTO cohorts VALUES(?,?,?,?)",
                       (day, pos["code"], tag, rec[0] if rec else version(tag, pos)))
    signals = [("常规", x["code"], None) for x in plan.get("candidates", [])]
    if book and book["date"] == day:
        for lane in ("B1", "B2"):
            signals.extend((lane, x["code"], int(x["ordered"]))
                           for x in (book.get("research") or {}).get(lane, []) if x["passed"])
    for lane, code, ordered in signals:
        bar = market.bar(code)
        if bar is not None and float(bar.close) > 0:
            db.execute("INSERT OR IGNORE INTO signals(day,lane,code,version,price,planned) VALUES(?,?,?,?,?,?)",
                       (day,lane,code,version(lane),float(bar.close),ordered))
    if not days or days[-1] != day:
        return
    if len(days) > 1:
        for lanes, valid in [(("常规",),acct.get("last_run")==day),
                             (("B1","B2"),book and book["date"]==day)]:
            if valid:
                for lane in lanes:
                    db.execute("""UPDATE signals SET filled=EXISTS(SELECT 1 FROM cohorts c WHERE
                        c.entry=? AND c.lane=signals.lane AND c.code=signals.code)
                        WHERE day=? AND lane=?""",(day,days[-2],lane))
    for n in (5,10,20):
        if len(days)<=n:
            continue
        for (code,) in db.execute("SELECT DISTINCT code FROM signals WHERE day=?",(days[-1-n],)).fetchall():
            bar = market.bar(code)
            if bar is not None and float(bar.close)>0:
                db.execute(f"UPDATE signals SET r{n}=?/price-1 WHERE day=? AND code=?",
                           (float(bar.close),days[-1-n],code))


def performance(db, acct, book):
    result = []
    cohorts = {(d,c,l):v for d,c,l,v in db.execute("SELECT * FROM cohorts")}
    for lane in RULES:
        a = acct if lane=="常规" else (book or {}).get("account", {})
        closed = [t for t in portfolio.closed_trades(a) if lane=="常规" or t.get("lane")==lane] if a else []
        by = {}
        for t in closed:
            k = cohorts.get((t["entry_date"],t["code"],lane), "历史未分版")
            by.setdefault(k,[]).append(t["ret"])
        # Keep old rows in SQLite for audit, outside both aggregate and per-version results.
        pattern = "%" if lane == "常规" else f"{lane} Beta {beta.v2.VERSION} / %"
        groups = [x[0] for x in db.execute(
            "SELECT version FROM signals WHERE lane=? AND version LIKE ? GROUP BY version ORDER BY max(day) DESC",
            (lane, pattern))]
        for key in dict.fromkeys([None]+groups+list(by)):
            trades = by.get(key,[]) if key else [t["ret"] for t in closed]
            wins, losses = [v for v in trades if v>0], [-v for v in trades if v<0]
            avg = lambda vals: sum(vals)/len(vals) if vals else None
            samples = list(db.execute("""SELECT filled,r5,r10,r20 FROM signals
                WHERE lane=? AND version LIKE ? AND (? IS NULL OR version=?)""",(lane,pattern,key,key)))
            counts = [len(samples),sum(s[0]==1 for s in samples),sum(s[0]==0 for s in samples)]
            returns = []
            for i in (1,2,3):
                vals = [s[i] for s in samples if s[i] is not None]
                missed = [s[i] for s in samples if s[i] is not None and s[0]==0]
                returns.append((avg(vals),len(vals),avg(missed),len(missed)))
            result.append(dict(lane=lane,version=key,counts=counts,returns=returns,closed=len(trades),
                  win=len(wins)/len(trades) if trades else None,mean=avg(trades),
                  ratio=avg(wins)/avg(losses) if wins and losses else None))
    return result


def beat(job, ok):
    url = os.getenv("KAI_HC_"+job.upper(), "")
    if not url:
        return
    try:
        u = urlsplit(url)
        if u.scheme!="https" or not u.hostname or u.query or not u.path.strip("/"):
            return
        c = http.client.HTTPSConnection(u.hostname, u.port, timeout=3)
        try:
            c.request("GET", u.path.rstrip("/") + ("" if ok else "/fail"))
            if c.getresponse().status != 200:
                print("[ops] 心跳未确认")
        finally:
            c.close()
    except Exception as e:
        print("[ops] 心跳异常", type(e).__name__)


def modified(path):
    try:
        return datetime.fromtimestamp(path.stat().st_mtime,CN).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "无记录"


def publish(job, day, p, state, ok=True, market=None):
    if Path(state).resolve()!=config.STATE_DIR.resolve() or not p.rt("board","enabled",default=False):
        return ""
    now = datetime.now(CN)
    if day != now.strftime("%Y%m%d"):
        return ""
    out = webboard.site_dir(p)
    if not out or not out.parent.is_dir():
        return ""
    out.mkdir(exist_ok=True)
    state = Path(state)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    acct, plan = read(state/"account.json"), read(state/"plan.json")
    try:
        book = beta.read(state/beta.BOOK_DIR)
        error = ""
    except Exception:
        book,error = None,"账本校验失败"
    close_day = acct.get("last_run") or ""
    if job=="pre":
        ok = bool(ok and plan.get("for_date")==day and book and book["plan"].get("for_date")==day)
    if job=="check":
        ok = bool(ok and book and book["date"]==day and close_day==day)
    if job=="close":
        ok = bool(ok and close_day==day and book and book["date"]==day and book.get("research") and not book["research"].get("errors"))
    dc = deploy_check.check(ROOT)
    sha = dc.get("commit","")
    param,pool = versions(p)
    with closing(sqlite3.connect(state/"operations.sqlite3",timeout=4)) as db, db:
        init(db)
        remote = git_history(db)
        if sha:
            db.execute("INSERT OR REPLACE INTO deployments VALUES(?,?,?,?,?)",
                       (dc.get("deployed_at",""),sha,int(bool(dc.get("ok"))),param,pool))
        if job!="refresh":
            db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",(day,job,stamp,int(bool(ok)),sha))
        if job=="close":
            track(db,day,market,p,plan,book,acct)
        runs = {j:(d,t,success,commit[:7]) for d,j,t,success,commit in db.execute(
            "SELECT * FROM runs ORDER BY day DESC LIMIT 12").fetchall()[::-1]}
        releases = db.execute("""SELECT r.sha,r.day,r.title,r.parent,max(d.stamp)
            FROM releases r LEFT JOIN deployments d ON d.sha=r.sha
            GROUP BY r.sha ORDER BY r.day DESC LIMIT 80""").fetchall()
        log = db.execute("SELECT stamp,sha,verified,params,pool FROM deployments ORDER BY stamp DESC LIMIT 30").fetchall()
        metrics = performance(db,acct,book)
        import ops_view
        page = ops_view.render(dict(now=stamp,day=day,job=job,dc=dc,remote=remote,param=param,pool=pool,
            acct=acct,plan=plan,book=book,error=error,runs=runs,log=log,metrics=metrics,
            releases=releases,notes=NOTES,assess=read(state/"iteration_notes.json"),push=read(state/"push_counter.json"),
            work=modified(Path.home()/"workbench/out/workbench_snapshot.json"),
            pa=modified(Path.home()/"price_action_paper/state/account.json"),
            bark=modified(Path.home()/".local/state/kai/bark/last_success")))
        with tempfile.NamedTemporaryFile(mode="w",dir=out,encoding="utf8",delete=False) as f:
            f.write(page)
        os.chmod(f.name,0o644)
        os.replace(f.name,out/"ops.html")
    if job!="refresh":
        beat(job, bool(ok and dc.get("ok")))
    return True


if __name__=="__main__":
    publish("refresh",datetime.now(CN).strftime("%Y%m%d"),config.load_params(),config.STATE_DIR)
