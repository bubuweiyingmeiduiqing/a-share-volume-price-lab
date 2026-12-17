"""Manual, one-time Beta 1 -> 2.0 paper reset. Run from the VPS repository."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

HOME = Path.home()
REPO = HOME / "a-share-volume-price-lab"
RUN = HOME / "regular_paper"
STATE = RUN / "state"
MARK = STATE / "beta2-cutover.json"
DB = STATE / "operations.sqlite3"


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=REPO, text=True).strip()


def guard():
    require(not (STATE/"beta2"/"book.json").exists() and not any((STATE/"beta2").glob("*.snapshot")),
            "Beta 2.0 已有独立结算，跳过旧版迁移，无需重置。")
    require(not MARK.exists(), f"已切换，请查 {MARK}，不会重复清账")
    for folder in (STATE/"beta", RUN/"reports"/"beta"):
        require(not folder.is_symlink(), f"不处理符号链接 {folder}")
    path = STATE/"beta"/"book.json"
    if path.exists():
        book = json.loads(path.read_bytes())["book"]
        plan = book["plan"]
        require(not plan.get("filters"), "已有新版账本，拒绝清空。先核对首次结算日期。")
        print("旧 Beta", book["date"], "持仓", len(book["account"]["positions"]),
              "待买", len(plan["buys"]), "仅归档，不生成卖出交易")
    else:
        require(not any((STATE/"beta").glob("*.snapshot")), "有快照但缺账本，先检查数据")


def reset():
    guard()
    root = HOME / "deploy-backups"
    root.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="beta1-", dir=root))
    print("Beta 1 归档目录", backup, flush=True)
    moved = []
    try:
        with contextlib.ExitStack() as stack:
            if DB.exists():
                db = stack.enter_context(contextlib.closing(sqlite3.connect(DB, timeout=5)))
                stack.enter_context(db)
                db.execute("BEGIN IMMEDIATE")
                with contextlib.closing(sqlite3.connect(backup/DB.name)) as dest, \
                     contextlib.closing(sqlite3.connect(DB)) as reader:
                    reader.backup(dest)
                    require(dest.execute("PRAGMA quick_check").fetchone()[0] == "ok", "备份校验失败")
                for table in ("signals", "cohorts"):
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                  (table,)).fetchone():
                        # Keep regular records and all deployment/run history intact.
                        rows = db.execute(f"SELECT DISTINCT lane,version FROM {table} WHERE lane IN ('B1','B2')")
                        for lane, version in rows:
                            require(str(version).split(" / ")[0] == lane + " Beta 1",
                                    f"{table} 含非旧版归因，拒绝重置")
                        db.execute(f"DELETE FROM {table} WHERE lane IN ('B1','B2')")
            for src, name in ((STATE/"beta", "state-beta"), (RUN/"reports"/"beta", "reports-beta")):
                if src.exists():
                    src.rename(backup/name)
                    moved.append((src, backup/name))
            MARK.write_text(json.dumps(dict(archive=str(backup), version="2.0"))+"\n")
    except BaseException:
        MARK.unlink(missing_ok=True)
        for src, dest in reversed(moved):
            dest.rename(src)
        raise
    print("旧 Beta 已归档。新账户将在下一次正常收盘结算时建立。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="部署并归档旧 Beta，默认仅预检")
    args = parser.parse_args()
    os.umask(0o077)
    require(STATE.is_dir() and (STATE/"account.json").is_file(), "未找到常规盘账本")
    locks = HOME/".local/state/kai/locks"
    locks.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        for name in ("deploy-sync", "regular-watchdog", "regular-paper", "regular-premarket"):
            handle = stack.enter_context((locks/(name+".lock")).open("a"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit(name + " 正在运行，请稍后再试")
        guard()
        git("fetch", "origin", "refs/heads/main:refs/remotes/origin/main")
        sha = git("rev-parse", "origin/main")
        require(git("rev-parse", "HEAD") == sha, "请先快进本地 main 到 origin/main")
        require(git("show", sha+":deploy/cutover_beta2.py") == Path(__file__).read_text().strip(),
                "请先合并 PR 并更新 VPS 仓库")
        require('VERSION = "2.0"' in git("show", sha+":deploy/regular_paper/beta_v2.py"),
                "main 不是 Beta 2.0")
        # Verify the old book before changing runtime code as well.
        if (STATE/"beta"/"book.json").exists():
            subprocess.run([sys.executable, "-c",
                            "import beta; from pathlib import Path; beta.read(Path('state/beta'))"],
                           cwd=RUN, check=True)
        for name in ("regular_v1.yaml", "regular_CHANGELOG.md"):
            path = RUN/"config"/name
            if path.exists():
                require(path.read_bytes() == subprocess.check_output(
                    ["git", "show", sha+":config/"+name], cwd=REPO),
                    f"{name} 与 main 不同，请先核对本地配置，防止覆盖")
        cmd = ["bash", "deploy/deploy_vps.sh", "--app", "regular", "--branch", "main",
               "--repo-dir", str(REPO), "--commit", sha]
        if not args.apply:
            cmd.append("--dry-run")
        subprocess.run(cmd, cwd=REPO, check=True)
        if not args.apply:
            print("预检完成，未切换")
            return
        subprocess.run([sys.executable, "deploy_check.py", str(RUN)], cwd=RUN, check=True)
        require(json.loads((STATE/"deploy_manifest.json").read_bytes())["commit"] == sha,
                "部署版本不一致，未清理旧账")
        subprocess.run([sys.executable, "-c",
                        "import beta, beta_v2; from pathlib import Path; "
                        "beta.read(Path('state/beta')); "
                        "print('Beta', beta_v2.VERSION); "
                        "raise SystemExit(int(beta_v2.VERSION != '2.0'))"], cwd=RUN, check=True)
        reset()
        if subprocess.run([sys.executable, "ops_center.py"], cwd=RUN).returncode:
            print("切换成功，管理页刷新失败，勿重复清账")


if __name__ == "__main__":
    main()
