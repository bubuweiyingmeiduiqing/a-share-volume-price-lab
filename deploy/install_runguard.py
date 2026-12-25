#!/usr/bin/env python3
"""One-time integration for the local deployment account. No secrets in Git."""
import ast
import datetime
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
REPO = Path(__file__).resolve().parents[1]
CONF = HOME / ".config/runguard"
BASE = HOME / ".local/share/rg-vps"
LAUNCH = HOME / ".local/bin/rg-auto"
PY = BASE / "venv/bin/python"
SOURCE = "https://github.com/bubuweiyingmeiduiqing/RunGuard.git"
PIN = "2814af5825bc868059b246e77419308427105845"
JOBS = ("run_daily.py", "run_premarket.py", "watchdog.py", "ops_center.py")


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", "-C", REPO, *args], text=True).strip()


def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        f.write(data)
    os.chmod(f.name, mode)
    os.replace(f.name, path)


def tokens():
    file = CONF / "pushplus.tokens"
    if file.is_file() and not file.is_symlink():
        return file.read_text().strip()
    value = os.getenv("PUSHPLUS_TOKEN", "").strip()
    if value:
        return value
    # Parse only literal assignments. Never import or execute a local strategy.
    legacy = HOME / "price_action_paper/config.py"
    try:
        for item in ast.parse(legacy.read_text()).body:
            if isinstance(item, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "PUSH_TOKENS" for t in item.targets):
                value = ast.literal_eval(item.value)
                if isinstance(value, (list, tuple)):
                    return ",".join(str(x) for x in value if x)
                if isinstance(value, str):
                    return value
    except (OSError, SyntaxError, ValueError):
        pass
    require(sys.stdin.isatty(), "Set PUSHPLUS_TOKEN for non-interactive installation")
    return getpass.getpass("PushPlus token（仅写入本机，输入不回显）: ").strip()


def policy(remote):
    data = {"repositories": {"source": {"url": remote, "branch": "main"}}, "projects": {}}
    for path in sorted((REPO / "deploy").glob("*/run_daily.py")):
        folder = path.parent.name
        app = folder.removesuffix("_paper")
        root = HOME / folder
        require(not root.is_symlink(), "Refusing symlink deployment")
        commands = [["/usr/bin/python3", job] for job in JOBS if (path.parent / job).is_file()]
        if app == "workbench":
            commands.append(["/usr/bin/python3", "run_daily.py", "--ai"])
        entry = dict(repository="source", runtime=str(root), source="deploy/" + folder,
                     code=["*.py"], commands=commands, cache_seconds=86400,
                     receipt_file="state/deploy_manifest.json",
                     optional_config=["config/*.yaml", "config/*.yml", "config/*.json"],
                     deny_env=["RG_BAD_OVERRIDE"],
                     exclude=[p + "/**" for p in ("state", "cache", "reports", "logs", "out", "demo")])
        if app == "regular":
            rel = "config/regular_v1.yaml"
            entry.update(map_config={rel: rel}, version=dict(file=rel, field="meta.version"))
            entry["deny_env"] += ["REGULAR_CONFIG", "REGULAR_PROFILE"]
        if app == "beta520":
            entry["config"] = ["config.py", "security_baseline.json", "universe.csv"]
        data["projects"][app] = entry
    require(set(data["projects"]) == {"regular", "beta520", "workbench"}, "Unknown layout")
    return data


def launcher(data):
    cases = []
    for app, project in data["projects"].items():
        root = shlex.quote(project["runtime"])
        cases.append(f"    {root}/*) app={app} ;;")
    return """#!/bin/bash
set -euo pipefail
py=""" + shlex.quote(str(PY)) + """
if [[ "${1:-}" == preflight ]]; then
  case "$2" in
""" + "\n".join(cases) + """
    *) exit 2 ;;
  esac
  shift 2
  for arg in "$@"; do
    case "$arg" in
      --c*|--p|--pr|--pro|--prof|--profi|--profil|--profile|--pr*=*|--p=*) export RG_BAD_OVERRIDE=1 ;;
    esac
  done
  exec "$py" -I -m runguard.cli --offline check "$app"
fi
exec "$py" -I -m runguard.cli "$@"
"""


def cron_text(text, data):
    lines, manual = [], []
    for num, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("#") and "rg-auto" not in line:
            for app, project in data["projects"].items():
                folder = Path(project["runtime"]).name
                if not re.search(r"\bcd\s+[^\s;]*?/" + re.escape(folder) + r"/?(?=\s|$)", line):
                    continue
                if not any(job in line for job in JOBS):
                    continue
                for command in sorted(project["commands"], key=len, reverse=True):
                    suffix = r"\s+".join(re.escape(v) for v in command[1:])
                    pattern = r"(?<!\S)(?:/usr/bin/)?python3\s+(?:\./)?" + suffix
                    match = re.search(pattern + r"(?=\s*(?:[>]|2>|$))", line)
                    if match:
                        replacement = "$HOME/.local/bin/rg-auto run " + app + " -- " + shlex.join(command)
                        line = line[:match.start()] + replacement + line[match.end():]
                        break
                else:
                    manual.append(num)
                break
        lines.append(line)
    if not any("# rg-managed-check" in s for s in lines):
        lines.append("*/5 * * * * $HOME/.local/bin/rg-auto check --all >/dev/null # rg-managed-check")
    return "\n".join(lines) + "\n", manual


def main():
    os.umask(0o077)
    require(sys.version_info >= (3, 10) and os.geteuid() != 0, "Use the scheduler account and Python 3.10+")
    require(all(shutil.which(x) for x in ("git", "rsync", "flock", "crontab")), "Missing tools")
    require(not git("status", "--porcelain", "--untracked-files=no"), "Tracked files changed")
    remote = git("remote", "get-url", "origin")
    require(re.fullmatch(r"(https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+", remote),
            "Use a GitHub remote without embedded credentials")
    subprocess.run(["git", "-C", REPO, "fetch", "origin", "main"], check=True)
    require(git("rev-parse", "HEAD") == git("rev-parse", "FETCH_HEAD"), "Update main first")
    data = policy(remote)
    old = subprocess.check_output(["crontab", "-l"], text=True)
    new, manual = cron_text(old, data)
    require(not manual, "Unsupported cron lines (unchanged): " + str(manual))
    token = tokens()
    require(any(t.strip() for t in token.replace(",", "\n").splitlines()), "No PushPlus token")
    for d in (CONF, CONF / ".runguard", BASE, LAUNCH.parent):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        require(d.is_dir() and not d.is_symlink(), "Unsafe directory")
    backup = BASE / ("backup-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    backup.mkdir(mode=0o700)
    atomic(backup / "crontab", old)
    config = CONF / "projects.yaml"
    if config.exists():
        existing = json.loads(config.read_text())
        require(set(existing["projects"]) <= set(data["projects"]), "Custom policy found, stopping")
        shutil.copyfile(config, backup / "projects.yaml")
    if LAUNCH.exists():
        shutil.copyfile(LAUNCH, backup / "rg-auto")
    print("Private backup:", backup, flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run(["git", "clone", "-q", "--no-checkout", SOURCE, src], check=True)
        subprocess.run(["git", "-C", src, "checkout", "--detach", "-q", PIN], check=True)
        subprocess.run([sys.executable, "-m", "venv", BASE / "venv"], check=True)
        subprocess.run([PY, "-I", "-m", "pip", "install", "--quiet", src], check=True)
        subprocess.run([PY, "-I", "-m", "runguard.cli", "--version"], check=True)
    atomic(CONF / "pushplus.tokens", token + "\n")
    atomic(config, json.dumps(data, indent=2) + "\n")
    atomic(LAUNCH, launcher(data), 0o700)
    subprocess.run(["bash", "-n", LAUNCH], check=True)
    atomic(CONF / "managed", "v1\n")
    # Always redeploy from Git, even if a previous local manifest claims to be current.
    subprocess.run(["bash", "deploy/deploy_vps.sh", "--app", "all", "--repo-dir", REPO,
                    "--commit", "origin/main"], cwd=REPO, check=True)
    subprocess.run([LAUNCH, "check", "--all"], check=True)
    require(subprocess.check_output(["crontab", "-l"], text=True) == old, "Concurrent cron edit")
    if new != old:
        subprocess.run(["crontab", "-"], input=new, text=True, check=True)
    print("RunGuard enabled. No per-deployment approval required.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError):
        sys.exit("Setup incomplete. Check the last successful stage. Do not disable verification.")

