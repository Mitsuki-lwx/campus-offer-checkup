#!/usr/bin/env python3
"""跨宿主 × 跨模型隔离盲测执行器（With Skill vs Without Skill，支持按宿主限流、断点续跑与实时落盘）。

执行流程：
  1. 校验并锁定全部 10 个冻结运行时文件的 SHA-256 及宿主 CLI 版本，写入 runtime_manifest.json；
  2. 在全新隔离临时目录按宿主并发上限并发运行 20 路对照评测（Without Skill 零技能 vs With Skill 10 文件纯净包）；
  3. 每完成 1 路立即脱敏落盘至 archived_outputs/ 与 raw_runs_sanitized.json，支持 --resume 断点续跑与上游瞬断自动重试。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BLIND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BLIND_DIR.parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from schema_validator import configure_utf8_stdio

RUNTIME_FILES = [
    "SKILL.md",
    "LICENSE",
    "requirements.txt",
    "references/doc_schema.json",
    "references/labor_law_campus.md",
    "references/tripartite_traps.md",
    "scripts/schema_validator.py",
    "scripts/extract_text.py",
    "scripts/audit_rules.py",
    "scripts/compare_offers.py",
]

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LOCAL_PATH_RE = re.compile(r"[A-Za-z]:\\+Users\\+[^\\/\s\"']+(?:\\+[^\\/\s\"']*)*", re.IGNORECASE)


def _strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def _sanitize_text(s: str) -> str:
    """移除可能出现在日志或文本中的本机绝对用户路径，防止隐私泄露。"""
    cleaned = _strip_ansi(s).replace("\r\n", "\n")
    return LOCAL_PATH_RE.sub("<LOCAL_SANDBOX_PATH>", cleaned)


def _get_cli_version(cmd: List[str]) -> str:
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=10, shell=(os.name == "nt"), encoding="utf-8", errors="replace"
        )
        return (r.stdout or r.stderr or "").strip().splitlines()[0]
    except Exception as exc:
        return f"unknown ({exc})"


def build_runtime_manifest(targets: List[Tuple[str, str, str, str]]) -> Dict[str, Any]:
    """锁定并记录全部 10 个运行时文件的 SHA-256 指纹与运行环境元信息。"""
    file_hashes: Dict[str, Dict[str, Any]] = {}
    h_bundle = hashlib.sha256()
    for rel in RUNTIME_FILES:
        p = REPO_ROOT / rel
        raw = p.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        file_hashes[rel] = {"bytes": len(raw), "sha256": sha}
        h_bundle.update(f"{rel}:{sha}\n".encode("utf-8"))

    return {
        "manifest_version": "1.0",
        "skill_name": "campus-offer-checkup",
        "skill_version": "2.10.3",
        "frozen_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "runtime_file_count": len(RUNTIME_FILES),
        "runtime_bundle_sha256": h_bundle.hexdigest(),
        "runtime_files": file_hashes,
        "hosts_and_models": [
            {
                "model_key": mk,
                "host": host,
                "host_cli_version": _get_cli_version([host, "--version"]),
                "model_id": mid,
                "display_label": label,
            }
            for mk, host, mid, label in targets
        ],
    }


def _prepare_workspace(case: Dict[str, Any], host: str, with_skill: bool) -> Path:
    td = Path(tempfile.mkdtemp(prefix=f"blind_{host}_{'ws' if with_skill else 'wos'}_{case['id']}_"))
    for rel in case["input_files"]:
        src = REPO_ROOT / rel
        shutil.copy2(src, td / src.name)
    if with_skill:
        skill_sub = ".claude/skills/campus-offer-checkup" if host == "claude" else ".opencode/skills/campus-offer-checkup"
        for rf in RUNTIME_FILES:
            dst = td / skill_sub / rf
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / rf, dst)
    return td


def _run_one_attempt(
    host: str,
    model_id: str,
    with_skill: bool,
    case: Dict[str, Any],
    timeout_sec: int,
) -> Dict[str, Any]:
    ws = _prepare_workspace(case, host, with_skill)
    t0 = time.monotonic()
    prompt = case["prompt"]
    try:
        if host == "claude":
            cmd: List[str] = [
                "claude",
                "-p",
                prompt,
                "--model",
                model_id,
                "--no-session-persistence",
                "--strict-mcp-config",
            ]
            if with_skill:
                cmd += ["--permission-mode", "bypassPermissions", "--allowedTools", "Read,Write,Bash,Skill"]
            else:
                cmd += ["--disable-slash-commands", "--allowedTools", "Read"]
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                shell=(os.name == "nt"),
            )
            out_text = _sanitize_text(proc.stdout or "").strip()
            err_text = _sanitize_text(proc.stderr or "").strip()
        elif host == "opencode":
            cmd = [
                "opencode",
                "run",
                "--pure",
                "--auto",
                "--dir",
                str(ws),
                "-m",
                model_id,
                prompt,
            ]
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                shell=(os.name == "nt"),
            )
            out_text = _sanitize_text(proc.stdout or "").strip()
            err_text = _sanitize_text(proc.stderr or "").strip()
            out_text = re.sub(r"^\s*>\s*build\s*·[^\n]*\n+", "", out_text).strip()
        else:
            raise ValueError(f"Unsupported host: {host}")

        elapsed = round(time.monotonic() - t0, 2)
        return {
            "exit_code": proc.returncode,
            "elapsed_sec": elapsed,
            "output_chars": len(out_text),
            "output_sha256": hashlib.sha256(out_text.encode("utf-8")).hexdigest(),
            "output_text": out_text,
            "stderr_tail": err_text[-500:] if err_text else "",
        }
    except subprocess.TimeoutExpired:
        elapsed = round(time.monotonic() - t0, 2)
        return {
            "exit_code": 124,
            "elapsed_sec": elapsed,
            "output_chars": 0,
            "output_sha256": "",
            "output_text": "",
            "stderr_tail": f"TIMEOUT after {timeout_sec}s",
        }
    except Exception as exc:
        elapsed = round(time.monotonic() - t0, 2)
        return {
            "exit_code": -1,
            "elapsed_sec": elapsed,
            "output_chars": 0,
            "output_sha256": "",
            "output_text": "",
            "stderr_tail": f"EXCEPTION: {_sanitize_text(str(exc))}",
        }
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def _run_with_retry(
    model_key: str,
    host: str,
    model_id: str,
    cond: str,
    case: Dict[str, Any],
    timeout_sec: int,
    sem: threading.Semaphore,
    retries: int = 1,
) -> Tuple[str, str, str, Dict[str, Any]]:
    with_skill = cond == "with_skill"
    rec: Dict[str, Any] = {}
    for attempt in range(1, retries + 2):
        with sem:
            rec = _run_one_attempt(host, model_id, with_skill, case, timeout_sec)
        ok = rec["exit_code"] == 0 and rec["output_chars"] >= 200
        if ok or attempt > retries:
            break
        print(
            f"[RETRY] {model_key} | {cond:13s} | {case['id']:33s} | attempt={attempt} failed (exit={rec['exit_code']}, chars={rec['output_chars']}) -> backoff 12s",
            flush=True,
        )
        time.sleep(12)

    print(
        f"[DONE] {model_key} | {cond:13s} | {case['id']:33s} | exit={rec['exit_code']} | {rec['elapsed_sec']:5.1f}s | {rec['output_chars']:5d} chars",
        flush=True,
    )
    return model_key, cond, case["id"], rec


def _write_single_archive(archive_root: Path, mk: str, cond: str, cid: str, rec: Dict[str, Any]) -> None:
    out_f = archive_root / mk / cond / f"{cid}.md"
    out_f.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"<!-- model_key={mk} condition={cond} case_id={cid} "
        f"exit_code={rec['exit_code']} elapsed_sec={rec['elapsed_sec']} "
        f"output_sha256={rec.get('output_sha256', '')} -->\n\n"
    )
    out_f.write_bytes((header + rec.get("output_text", "") + "\n").encode("utf-8"))


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="冻结运行时清单并按宿主限流并发执行 20 路跨模型对照盲测。")
    parser.add_argument("--cases-file", default=str(BLIND_DIR / "blind_cases.json"))
    parser.add_argument("--out-json", default=str(BLIND_DIR / "raw_runs_sanitized.json"))
    parser.add_argument("--manifest-json", default=str(BLIND_DIR / "runtime_manifest.json"))
    parser.add_argument("--archive-dir", default=str(BLIND_DIR / "archived_outputs"))
    parser.add_argument("--per-host-workers", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--resume", action="store_true", help="复用相同 runtime_bundle_sha256 下已成功的运行记录")
    args = parser.parse_args(argv)

    cases_data = json.loads(Path(args.cases_file).read_text(encoding="utf-8"))
    cases = cases_data["cases"]

    targets = [
        ("claude_deepseek", "claude", "codearts/deepseek-v4.1-flash-1017[1m]", "Claude Code × DeepSeek V4.1 Flash"),
        ("opencode_qwen", "opencode", "alibaba-cn/qwen3.8-flash", "OpenCode × Qwen 3.8 Flash"),
    ]

    manifest_path = Path(args.manifest_json)
    manifest = build_runtime_manifest(targets)
    if manifest_path.exists():
        old_m = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old_m.get("runtime_bundle_sha256") == manifest["runtime_bundle_sha256"]:
            # 保留原始冻结时间戳，避免无意义漂移
            manifest["frozen_at_utc"] = old_m.get("frozen_at_utc", manifest["frozen_at_utc"])
    manifest_path.write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"[MANIFEST] Frozen 10 runtime files: bundle_sha256={manifest['runtime_bundle_sha256'][:16]}...", flush=True)

    runs: Dict[str, Dict[str, Dict[str, Any]]] = {
        mk: {"without_skill": {}, "with_skill": {}} for mk, _, _, _ in targets
    }
    out_p = Path(args.out_json)
    archive_root = Path(args.archive_dir)

    reused = 0
    if args.resume and out_p.exists():
        prev = json.loads(out_p.read_text(encoding="utf-8"))
        if prev.get("runtime_bundle_sha256") == manifest["runtime_bundle_sha256"]:
            for mk, _, _, _ in targets:
                for cond in ("without_skill", "with_skill"):
                    for case in cases:
                        cid = case["id"]
                        rec = prev.get("runs", {}).get(mk, {}).get(cond, {}).get(cid)
                        if isinstance(rec, dict) and rec.get("exit_code") == 0 and rec.get("output_chars", 0) >= 200:
                            runs[mk][cond][cid] = rec
                            _write_single_archive(archive_root, mk, cond, cid, rec)
                            reused += 1
            print(f"[RESUME] Reused {reused}/20 completed runs for identical bundle_sha256.", flush=True)

    jobs = []
    # Interleave hosts so both Claude and OpenCode start immediately
    for cond in ("without_skill", "with_skill"):
        for case in cases:
            for mk, host, mid, _ in targets:
                if case["id"] not in runs[mk][cond]:
                    jobs.append((mk, host, mid, cond, case))

    if not jobs:
        print("All 20 runs already complete!", flush=True)
        return 0

    sems = {host: threading.Semaphore(args.per_host_workers) for _, host, _, _ in targets}
    write_lock = threading.Lock()
    total_workers = args.per_host_workers * len(sems)

    def _checkpoint() -> None:
        payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "runtime_bundle_sha256": manifest["runtime_bundle_sha256"],
            "models": [mk for mk, _, _, _ in targets],
            "model_labels": {mk: label for mk, _, _, label in targets},
            "runs": runs,
        }
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print(
        f"Starting {len(jobs)} isolated blind-eval runs (per_host_workers={args.per_host_workers}, total={total_workers}, timeout={args.timeout}s)...",
        flush=True,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=total_workers) as pool:
        futs = [
            pool.submit(_run_with_retry, mk, host, mid, cond, case, args.timeout, sems[host], args.retries)
            for mk, host, mid, cond, case in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            mk, cond, cid, rec = fut.result()
            with write_lock:
                runs[mk][cond][cid] = rec
                _write_single_archive(archive_root, mk, cond, cid, rec)
                _checkpoint()

    ok_cnt = sum(
        1
        for mk, _, _, _ in targets
        for cond in ("without_skill", "with_skill")
        for case in cases
        if runs[mk][cond].get(case["id"], {}).get("exit_code") == 0
        and runs[mk][cond].get(case["id"], {}).get("output_chars", 0) >= 200
    )
    print(f"Finished: {ok_cnt}/20 runs succeeded. Saved to {out_p} and {archive_root}", flush=True)
    return 0 if ok_cnt == 20 else 1


if __name__ == "__main__":
    sys.exit(main())
