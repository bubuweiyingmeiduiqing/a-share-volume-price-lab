#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行前安全基线：代码 / 配置 / 权限 / 环境。

安全模型：
- 代码基线 = 部署清单 state/deploy_manifest.json（部署时从 GitHub commit 生成，
  含所有 .py 与 baseline_files 的 sha256）；若配置了 git_clone，还会把当前文件
  与 manifest commit 的 Git blob 逐文件比对，并确认 commit 在 origin/main 上。
- 配置基线 = security_baseline.json 里的 params，逐项对比运行中的 config 模块。
- 权限基线 = 运行账号/组、app 目录、代码与运行时文件的 owner/group/权限/符号链接。
- 环境基线 = Python 版本/实现/解释器、akshare/pandas/numpy 精确版本。

注意：这是进程内自检，用于发现未走 GitHub 部署的漂移、误改参数/权限/环境；
拥有 app 写权限的人理论上可以同时改检查代码，不能替代 OS 账号隔离和审计。
"""
from __future__ import annotations

import datetime as dt
import grp
import hashlib
import json
import os
import platform
import pwd
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import config as cfg

BASELINE_FILE = "security_baseline.json"
EXPECTED_TITLE = "趋势根据 Beta"
LABELS = (("code", "代码"), ("config", "配置"),
          ("permissions", "权限"), ("environment", "环境"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load_baseline(base: Path | None = None):
    base = Path(base or cfg.BASE)
    p = base / BASELINE_FILE
    if not p.exists():
        return None, f"缺少 {BASELINE_FILE}"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return None, f"{BASELINE_FILE} 解析失败: {e}"
    if str(data.get("app", "")) != "beta520":
        return None, "app 不是 beta520"
    if not isinstance(data.get("params"), dict):
        return None, "params 为空"
    return data, ""


def check_config_values(params: dict, mod=cfg) -> list[str]:
    failures: list[str] = []
    for key, expected in params.items():
        if not hasattr(mod, key):
            failures.append(f"{key}: 配置缺失")
            continue
        actual = getattr(mod, key)
        if isinstance(expected, bool):
            ok = isinstance(actual, bool) and actual is expected
        elif expected is None:
            ok = actual is None
        elif isinstance(expected, (int, float)):
            try:
                ok = abs(float(actual) - float(expected)) <= 1e-12
            except Exception:  # noqa: BLE001
                ok = False
        else:
            ok = str(actual) == str(expected)
        if not ok:
            failures.append(f"{key}: 基线={expected!r} 实际={actual!r}")
    return failures


def _git(clone: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(clone), *args],
                          capture_output=True, timeout=15, check=False)


def check_code(baseline: dict, base: Path | None = None) -> dict:
    base = Path(base or cfg.BASE)
    code_cfg = baseline.get("code", {}) if isinstance(baseline.get("code"), dict) else {}
    manifest_rel = str(code_cfg.get("manifest") or "state/deploy_manifest.json")
    manifest_path = base / manifest_rel
    failures: list[str] = []
    detail = {"manifest": str(manifest_path), "commit": "", "files_checked": 0,
              "baseline_files_checked": 0, "git_checked": False}
    if not manifest_path.exists():
        return {"ok": False, "failures": [f"缺少部署清单 {manifest_rel}"], **detail}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "failures": [f"部署清单解析失败: {e}"], **detail}
    if str(manifest.get("app", "")) != "beta520":
        failures.append(f"部署清单 app 不是 beta520: {manifest.get('app')!r}")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        failures.append("部署清单 files 为空")
        files = {}
    commit = str(manifest.get("commit", ""))
    detail["commit"] = commit
    if not commit:
        failures.append("部署清单缺少 commit")

    # 1) 当前文件 vs 部署清单
    for rel, expected in files.items():
        p = base / str(rel)
        if not p.is_file():
            failures.append(f"缺少文件: {rel}")
            continue
        try:
            actual = _sha256_file(p)
        except Exception as e:  # noqa: BLE001
            failures.append(f"无法读取 {rel}: {e}")
            continue
        if actual != str(expected):
            failures.append(f"文件被修改: {rel}")
    detail["files_checked"] = len(files)

    # 2) 根目录多余 .py
    extra = sorted(p.name for p in base.glob("*.py") if p.name not in files)
    for name in extra:
        failures.append(f"未登记的 .py: {name}")

    # 3) baseline_files（安全基线 JSON、universe.csv 等）vs 部署清单
    baseline_files = manifest.get("baseline_files")
    if not isinstance(baseline_files, dict) or not baseline_files:
        failures.append("部署清单缺少 baseline_files")
        baseline_files = {}
    for rel, expected in baseline_files.items():
        p = base / str(rel)
        if not p.is_file():
            failures.append(f"缺少基线文件: {rel}")
            continue
        try:
            actual = _sha256_file(p)
        except Exception as e:  # noqa: BLE001
            failures.append(f"无法读取基线文件 {rel}: {e}")
            continue
        if actual != str(expected):
            failures.append(f"基线文件被修改: {rel}")
    detail["baseline_files_checked"] = len(baseline_files)
    if files and BASELINE_FILE not in baseline_files:
        failures.append(f"部署清单未登记 {BASELINE_FILE}")

    # 4) Git blob 校验：当前文件必须等于 deployed commit 的 Git 内容，且 commit 在 origin/main 上
    if code_cfg.get("require_git", True):
        clone = Path(str(code_cfg.get("git_clone") or ""))
        repo_subdir = str(code_cfg.get("repo_subdir") or "deploy/beta520").rstrip("/")
        if not commit:
            pass
        elif shutil.which("git") is None:
            failures.append("Git 校验失败: 找不到 git")
        elif not clone.exists():
            failures.append(f"Git 校验失败: clone 不存在 {clone}")
        else:
            rev = _git(clone, "rev-parse", "--verify", f"{commit}^{{commit}}")
            if rev.returncode != 0:
                failures.append(f"Git 校验失败: commit 不存在 {commit[:12]}")
            else:
                branch = str(manifest.get("branch") or "origin/main")
                anc = _git(clone, "merge-base", "--is-ancestor", commit, branch)
                if anc.returncode != 0:
                    failures.append(f"Git 校验失败: commit 不在 {branch} 上")
                else:
                    detail["git_checked"] = True
                    rels = list(files.keys()) + list(baseline_files.keys())
                    for rel in rels:
                        p = base / str(rel)
                        shown = _git(clone, "show", f"{commit}:{repo_subdir}/{rel}")
                        if shown.returncode != 0:
                            failures.append(f"Git 校验失败: {rel} 不在 commit 中")
                            continue
                        if not p.is_file():
                            failures.append(f"Git 校验失败: 当前缺少 {rel}")
                            continue
                        if _sha256_bytes(shown.stdout) != _sha256_file(p):
                            failures.append(f"Git 校验失败: {rel} 与 commit 内容不一致")
    return {"ok": not failures, "failures": failures, **detail}


def check_permissions(baseline: dict, base: Path | None = None) -> dict:
    base = Path(base or cfg.BASE)
    conf = baseline.get("permissions", {}) if isinstance(baseline.get("permissions"), dict) else {}
    failures: list[str] = []
    expected_user = str(conf.get("run_user") or "")
    expected_group = str(conf.get("run_group") or "")
    allow_group_write = bool(conf.get("allow_group_write", False))
    forbid_world_write = bool(conf.get("forbid_world_write", True))
    forbid_symlinks = bool(conf.get("forbid_symlinks", True))
    runtime_dirs = conf.get("runtime_dirs") or []

    try:
        current_user = pwd.getpwuid(os.geteuid()).pw_name
        current_group = grp.getgrgid(os.getegid()).gr_name
    except Exception as e:  # noqa: BLE001
        current_user, current_group = "?", "?"
        failures.append(f"无法读取运行账号: {e}")
    if expected_user and current_user != expected_user:
        failures.append(f"运行账号={current_user}，基线={expected_user}")
    if expected_group and current_group != expected_group:
        failures.append(f"运行组={current_group}，基线={expected_group}")
    expected_app = str(conf.get("app_dir") or "")
    if expected_app and str(base) != expected_app:
        failures.append(f"app 目录={base}，基线={expected_app}")

    # 检查 app 目录 + 所有运行时文件（跳过 __pycache__/*.pyc）
    paths = [base]
    for p in base.rglob("*"):
        if "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        paths.append(p)
    checked = 0
    for p in paths:
        if not p.exists() and not p.is_symlink():
            failures.append(f"路径不存在: {p.relative_to(base)}")
            continue
        if forbid_symlinks and p.is_symlink():
            failures.append(f"不允许符号链接: {p.relative_to(base)}")
            continue
        try:
            st = p.lstat()
        except Exception as e:  # noqa: BLE001
            failures.append(f"无法 stat {p}: {e}")
            continue
        checked += 1
        try:
            owner = pwd.getpwuid(st.st_uid).pw_name
            group = grp.getgrgid(st.st_gid).gr_name
        except Exception:  # noqa: BLE001
            owner, group = str(st.st_uid), str(st.st_gid)
        if expected_user and owner != expected_user:
            failures.append(f"owner 不符: {p.relative_to(base)}={owner}")
        if expected_group and group != expected_group:
            failures.append(f"group 不符: {p.relative_to(base)}={group}")
        if forbid_world_write and (st.st_mode & 0o002):
            failures.append(f"world-writable: {p.relative_to(base)}")
        if not allow_group_write and (st.st_mode & 0o020):
            failures.append(f"group-writable: {p.relative_to(base)}")
    for d in runtime_dirs:
        p = base / str(d)
        if not p.is_dir():
            failures.append(f"运行时目录缺失: {d}")
    return {"ok": not failures, "failures": failures, "paths_checked": checked,
            "user": current_user, "group": current_group}


def check_environment(baseline: dict) -> dict:
    env = baseline.get("environment", {}) if isinstance(baseline.get("environment"), dict) else {}
    failures: list[str] = []
    py_expected = str(env.get("python_version") or "")
    impl_expected = str(env.get("python_implementation") or "")
    exe_expected = str(env.get("python_executable") or "")
    actual_py = platform.python_version()
    actual_impl = platform.python_implementation()
    if py_expected and actual_py != py_expected:
        failures.append(f"Python={actual_py}，基线={py_expected}")
    if impl_expected and actual_impl != impl_expected:
        failures.append(f"实现={actual_impl}，基线={impl_expected}")
    if exe_expected:
        try:
            if Path(sys.executable).resolve() != Path(exe_expected).resolve():
                failures.append(f"解释器={sys.executable}，基线={exe_expected}")
        except Exception as e:  # noqa: BLE001
            failures.append(f"解释器解析失败: {e}")
    deps = env.get("dependencies") or {}
    actual_deps = {}
    for pkg, expected in deps.items():
        try:
            actual = metadata.version(pkg)
        except Exception as e:  # noqa: BLE001
            actual = ""
            failures.append(f"依赖缺失 {pkg}: {e}")
        actual_deps[pkg] = actual
        if expected and actual and actual != str(expected):
            failures.append(f"{pkg}={actual}，基线={expected}")
    return {"ok": not failures, "failures": failures, "python": actual_py,
            "implementation": actual_impl, "executable": sys.executable,
            "dependencies": actual_deps}


def run_checks(base: Path | None = None) -> dict:
    base = Path(base or cfg.BASE)
    baseline, err = load_baseline(base)
    checks = {
        "code": {"ok": False, "failures": []},
        "config": {"ok": False, "failures": []},
        "permissions": {"ok": False, "failures": []},
        "environment": {"ok": False, "failures": []},
    }
    commit = ""
    if baseline is None:
        for k in checks:
            checks[k]["failures"] = [err]
    else:
        code = check_code(baseline, base)
        cfg_fail = check_config_values(baseline.get("params", {}))
        perm = check_permissions(baseline, base)
        env = check_environment(baseline)
        checks["code"] = code
        checks["config"] = {"ok": not cfg_fail, "failures": cfg_fail}
        checks["permissions"] = perm
        checks["environment"] = env
        commit = str(code.get("commit", ""))
    result = {
        "checked_at": _now(),
        "base": str(base),
        "commit": commit,
        "summary": "",
        "ok": all(bool(c.get("ok")) for c in checks.values()),
        "checks": checks,
    }
    result["summary"] = short_summary(result)
    return result


def short_summary(result: dict) -> str:
    parts = []
    n = 0
    for key, label in LABELS:
        ok = bool(result.get("checks", {}).get(key, {}).get("ok"))
        parts.append(f"{label}{'✓' if ok else '✗'}")
        n += int(ok)
    return f"安全基线：{'通过' if result.get('ok') else '异常'}（{' '.join(parts)}；{n}/4）"


def write_report(result: dict, base: Path | None = None) -> Path:
    base = Path(base or cfg.BASE)
    p = base / "state" / "security_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def main() -> None:
    res = run_checks()
    print(res["summary"])
    for key, label in LABELS:
        c = res["checks"].get(key, {})
        for f in c.get("failures", [])[:10]:
            print(f"  [{label}] {f}")
    print(f"  manifest commit: {res.get('commit') or '—'}")
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
