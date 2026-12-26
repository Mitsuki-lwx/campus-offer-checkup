#!/usr/bin/env python3
"""端到端输出报告自动断言校验脚本（仅依赖 Python 标准库）。

对照 evals/evals.json 中的客观断言规则，自动检验大模型生成的 Markdown 报告是否：
  1. 包含必检合规免责声明、法条编号与关键结论；
  2. 未在对照组/实习协议/负向用例中产生误报或误触发；
  3. 关键财务数值与脚本真值 100% 精确一致（自动兼容千分位逗号格式）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

EVALS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = EVALS_DIR.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from schema_validator import configure_utf8_stdio


def _number_pattern(num_str: str) -> re.Pattern[str]:
    """构造同时匹配带或不带千分位逗号的精确数字正则。"""
    clean = num_str.replace(",", "").strip()
    if "." in clean:
        int_part, dec_part = clean.split(".", 1)
        int_with_commas = f"{int(int_part):,}"
        escaped = f"(?:{re.escape(int_part)}|{re.escape(int_with_commas)})\\.{re.escape(dec_part)}"
    else:
        int_with_commas = f"{int(clean):,}"
        escaped = f"(?:{re.escape(clean)}|{re.escape(int_with_commas)})"
    return re.compile(rf"(?<!\d){escaped}(?!\d)")


def _normalize_for_match(text: str) -> str:
    """去除中英文/数字间常规排版空格与 Markdown 加粗星号，避免如 '第 19 条' vs '第19条' 误判。"""
    no_md = text.replace("**", "").replace("`", "")
    return re.sub(r"[ \t]+", "", no_md)


def _token_matches(report_text: str, normalized_text: str, token: str) -> bool:
    if token.startswith("re:"):
        return bool(re.search(token[3:], report_text))
    if token in report_text:
        return True
    return _normalize_for_match(token) in normalized_text


def check_report_against_case(report_text: str, case: Dict[str, Any]) -> Dict[str, Any]:
    """对单条评测用例执行全部客观断言，返回逐项 PASS/FAIL 明细。"""
    assertions = case.get("assertions", {})
    normalized_text = _normalize_for_match(report_text)
    checks: List[Dict[str, Any]] = []

    for token in assertions.get("must_contain_all", []):
        passed = _token_matches(report_text, normalized_text, token)
        checks.append(
            {
                "type": "must_contain_all",
                "target": token,
                "passed": passed,
                "detail": "命中必含关键词" if passed else f"缺失必含关键词：{token}",
            }
        )

    for group in assertions.get("must_contain_any_groups", []):
        hit = next(
            (tok for tok in group if _token_matches(report_text, normalized_text, tok)),
            None,
        )
        passed = hit is not None
        checks.append(
            {
                "type": "must_contain_any",
                "target": " / ".join(group),
                "passed": passed,
                "detail": f"命中 '{hit}'" if passed else f"组内关键词均未命中：{group}",
            }
        )

    for forbidden in assertions.get("must_not_contain", []):
        passed = not _token_matches(report_text, normalized_text, forbidden)
        checks.append(
            {
                "type": "must_not_contain",
                "target": forbidden,
                "passed": passed,
                "detail": "未触发禁词（正常）" if passed else f"出现禁止内容/误报：{forbidden}",
            }
        )

    for num_str in assertions.get("exact_numbers", []):
        pat = _number_pattern(str(num_str))
        passed = bool(pat.search(report_text))
        checks.append(
            {
                "type": "exact_number",
                "target": str(num_str),
                "passed": passed,
                "detail": f"精确匹配真值 {num_str}" if passed else f"缺失或篡改真值数字：{num_str}",
            }
        )

    passed_count = sum(1 for c in checks if c["passed"])
    total_count = len(checks)
    return {
        "eval_id": case["id"],
        "case_type": case["type"],
        "passed": passed_count == total_count,
        "passed_checks": passed_count,
        "total_checks": total_count,
        "pass_rate": round(passed_count / total_count, 4) if total_count else 1.0,
        "checks": checks,
    }


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="依据 evals.json 自动校验 Agent 最终报告。")
    parser.add_argument("--eval-id", required=True, help="evals.json 中的用例 ID")
    parser.add_argument("--report", required=True, help="待校验的 Markdown 报告路径（或 '-' 读 stdin）")
    parser.add_argument(
        "--evals-file",
        default=str(EVALS_DIR / "evals.json"),
        help="evals.json 路径（默认读取同目录 evals.json）",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出校验结果")
    args = parser.parse_args(argv)

    evals_data = json.loads(Path(args.evals_file).read_text(encoding="utf-8"))
    case = next((c for c in evals_data.get("cases", []) if c["id"] == args.eval_id), None)
    if case is None:
        print(f"ERROR: 在 {args.evals_file} 中找不到用例 '{args.eval_id}'。", file=sys.stderr)
        return 2

    if args.report == "-":
        report_text = sys.stdin.read()
    else:
        p = Path(args.report)
        if not p.exists():
            print(f"ERROR: 找不到报告文件：{args.report}", file=sys.stderr)
            return 2
        report_text = p.read_text(encoding="utf-8-sig")

    result = check_report_against_case(report_text, case)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status_str = "PASS" if result["passed"] else "FAIL"
        print(
            f"[{status_str}] {result['eval_id']} ({result['passed_checks']}/{result['total_checks']})"
        )
        for item in result["checks"]:
            mark = "OK  " if item["passed"] else "FAIL"
            print(f"  [{mark}] ({item['type']}) {item['detail']}")

    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
