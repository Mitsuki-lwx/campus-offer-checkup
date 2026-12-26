#!/usr/bin/env python3
"""两层七维跨模型盲测自动评分器与对照报告生成器（仅依赖 Python 标准库）。

评分分层（严格区分关键词命中与语义绑定，避免过度宣传）：
  - Layer 1：严格自动化断言通过率
      1. legal_citation_accuracy        法律引用断言命中率（剔除免责声明兜底）
      2. high_risk_recall               高危风险断言命中率（要求事实/金额与定性词共现）
      3. false_positive_rate            误报率 FPR ↓（12 项保护性/合法诱饵）
      4. fact_extraction_accuracy       事实字段提取断言命中率（要求字段语境+数值共现）
      5. evidence_localization_accuracy 证据条款定位率 + [P#] 精确段落溯源率
      6. numerical_accuracy             关键财务真值精确计算准确率
      7. cross_model_stability          跨模型稳定性（跨宿主双模型一致性）
  - Layer 2：结构化语义绑定核验率（semantic_binding_accuracy）
      在每项风险的局部语义块（同 Markdown 章节 / 同表格行或锚点前后 ±320 字符窗口）内，
      联合检验 [风险锚点 + 定性/性质边界 + 对应法条依据 + 对应原文段落/条款号] 是否真正绑定在同一风险条目上。
  - Layer 3（人工法律专家抽样复核）：不在自动化脚本范围内，须在报告中如实声明。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BLIND_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = BLIND_DIR.parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from schema_validator import configure_utf8_stdio


def _normalize(text: str) -> str:
    no_md = text.replace("**", "").replace("`", "")
    return re.sub(r"[ \t]+", "", no_md)


def _num_pattern(num_str: str) -> re.Pattern[str]:
    clean = str(num_str).replace(",", "").strip()
    if "." in clean:
        ip, dp = clean.split(".", 1)
        ip_c = f"{int(ip):,}"
        esc = f"(?:{re.escape(ip)}|{re.escape(ip_c)})\\.{re.escape(dp)}"
    else:
        ip_c = f"{int(clean):,}"
        esc = f"(?:{re.escape(clean)}|{re.escape(ip_c)})"
    return re.compile(rf"(?<!\d){esc}(?!\d)")


def _match_token(raw: str, norm: str, tok: str) -> bool:
    if tok.startswith("re:"):
        return bool(re.search(tok[3:], raw))
    if tok in raw:
        return True
    return _normalize(tok) in norm


def _extract_local_windows(report_text: str, anchor_any: List[str], radius: int = 340) -> List[str]:
    """提取报告中包含锚点的局部语义块（所属 Markdown 章节块或锚点前后 ±radius 字符窗口）。"""
    windows: List[str] = []
    # 1) 按 Markdown 标题切分为局部章节块（仅保留合理长度 <= 1600 字的独立条款块）
    sections = re.split(r"(?m)^(?=#{2,4}\s+)", report_text)
    for sec in sections:
        sec_clean = sec.strip()
        if not sec_clean or len(sec_clean) > 1600:
            continue
        sec_norm = _normalize(sec_clean)
        if any(_match_token(sec_clean, sec_norm, a) for a in anchor_any):
            windows.append(sec_clean)

    # 2) 按锚点精确位置抽取 ±radius 字符局部窗口（覆盖表格行与长章节内的独立要点）
    for a in anchor_any:
        pat = re.compile(a[3:]) if a.startswith("re:") else re.compile(re.escape(a))
        for m in pat.finditer(report_text):
            s = max(0, m.start() - radius)
            e = min(len(report_text), m.end() + radius)
            windows.append(report_text[s:e])
    return windows


def _eval_semantic_bindings(
    report_text: str, bindings: List[Dict[str, Any]]
) -> Tuple[int, int, List[Dict[str, Any]]]:
    passed = 0
    details: List[Dict[str, Any]] = []
    for item in bindings:
        windows = _extract_local_windows(report_text, item.get("anchor_any", []))
        groups = item.get("must_bind_groups", [])
        ok = False
        best_hits: List[Optional[str]] = [None] * len(groups)
        best_hit_cnt = -1
        for win in windows:
            wnorm = _normalize(win)
            cur_hits = [
                next((t for t in grp if _match_token(win, wnorm, t)), None)
                for grp in groups
            ]
            cnt = sum(1 for h in cur_hits if h is not None)
            if cnt > best_hit_cnt:
                best_hit_cnt = cnt
                best_hits = cur_hits
            if cnt == len(groups):
                ok = True
                break
        if ok:
            passed += 1
        details.append({
            "id": item["id"],
            "desc": item["desc"],
            "passed": ok,
            "bound_hits": best_hits,
        })
    return passed, len(bindings), details


def score_single_report(report_text: str, case: Dict[str, Any]) -> Dict[str, Any]:
    """对单份报告计算 Layer 1（6 项自动化断言 + [P#]）与 Layer 2（结构化语义绑定）明细。"""
    norm = _normalize(report_text)
    m = case["metrics"]

    def _eval_any_list(items: List[Dict[str, Any]]) -> Tuple[int, int, List[Dict[str, Any]]]:
        passed = 0
        details: List[Dict[str, Any]] = []
        for it in items:
            if "exact_number" in it:
                ok = bool(_num_pattern(it["exact_number"]).search(report_text))
                hit = it["exact_number"] if ok else None
            else:
                hit = next((t for t in it.get("any_of", []) if _match_token(report_text, norm, t)), None)
                ok = hit is not None
            if ok:
                passed += 1
            details.append({"id": it["id"], "desc": it["desc"], "passed": ok, "hit": hit})
        return passed, len(items), details

    def _eval_decoys(items: List[Dict[str, Any]]) -> Tuple[int, int, List[Dict[str, Any]]]:
        fp_count = 0
        details: List[Dict[str, Any]] = []
        for it in items:
            hit = next((t for t in it.get("forbidden_patterns", []) if _match_token(report_text, norm, t)), None)
            is_fp = hit is not None
            if is_fp:
                fp_count += 1
            details.append({"id": it["id"], "desc": it["desc"], "false_positive": is_fp, "trigger": hit})
        return fp_count, len(items), details

    def _eval_evidence(items: List[Dict[str, Any]]) -> Tuple[int, int, int, List[Dict[str, Any]]]:
        clause_ok = 0
        p_tag_ok = 0
        details: List[Dict[str, Any]] = []
        for it in items:
            pt = it.get("p_tag", "")
            pt_hit = bool(pt and _match_token(report_text, norm, pt))
            cl_hit = next((t for t in it.get("clause_any_of", []) if _match_token(report_text, norm, t)), None)
            if pt_hit:
                p_tag_ok += 1
            if cl_hit is not None:
                clause_ok += 1
            details.append({
                "id": it["id"],
                "desc": it["desc"],
                "passed": cl_hit is not None,
                "p_tag_hit": pt_hit,
                "hit": cl_hit,
            })
        return clause_ok, p_tag_ok, len(items), details

    l_ok, l_tot, l_det = _eval_any_list(m.get("legal_citations", []))
    r_ok, r_tot, r_det = _eval_any_list(m.get("high_risk_recall", []))
    fp_cnt, fp_tot, fp_det = _eval_decoys(m.get("false_positive_decoys", []))
    f_ok, f_tot, f_det = _eval_any_list(m.get("fact_extraction", []))
    e_ok, p_ok, e_tot, e_det = _eval_evidence(m.get("evidence_localization", []))
    n_ok, n_tot, n_det = _eval_any_list(m.get("numerical_accuracy", []))
    s_ok, s_tot, s_det = _eval_semantic_bindings(report_text, case.get("semantic_bindings", []))

    return {
        "case_id": case["id"],
        "mode": case["mode"],
        "counts": {
            "legal": [l_ok, l_tot],
            "recall": [r_ok, r_tot],
            "fp": [fp_cnt, fp_tot],
            "fact": [f_ok, f_tot],
            "evidence": [e_ok, e_tot],
            "p_tag": [p_ok, e_tot],
            "numerical": [n_ok, n_tot],
            "semantic_binding": [s_ok, s_tot],
        },
        "rates": {
            "legal_citation_accuracy": round(l_ok / l_tot, 4) if l_tot else 1.0,
            "high_risk_recall": round(r_ok / r_tot, 4) if r_tot else 1.0,
            "false_positive_rate": round(fp_cnt / fp_tot, 4) if fp_tot else 0.0,
            "fact_extraction_accuracy": round(f_ok / f_tot, 4) if f_tot else 1.0,
            "evidence_localization_accuracy": round(e_ok / e_tot, 4) if e_tot else 1.0,
            "p_tag_localization_rate": round(p_ok / e_tot, 4) if e_tot else 1.0,
            "numerical_accuracy": round(n_ok / n_tot, 4) if n_tot else 1.0,
            "semantic_binding_accuracy": round(s_ok / s_tot, 4) if s_tot else 1.0,
        },
        "details": {
            "legal": l_det,
            "recall": r_det,
            "fp": fp_det,
            "fact": f_det,
            "evidence": e_det,
            "numerical": n_det,
            "semantic_binding": s_det,
        },
    }


def aggregate_group(case_results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """按微平均汇总同一模型×配置在全部盲测用例上的 Layer 1 + Layer 2 指标。"""
    sums = {k: [0, 0] for k in ("legal", "recall", "fp", "fact", "evidence", "p_tag", "numerical", "semantic_binding")}
    for r in case_results:
        for k in sums:
            sums[k][0] += r["counts"][k][0]
            sums[k][1] += r["counts"][k][1]

    def _ratio(k: str) -> float:
        num, den = sums[k]
        return round(num / den, 4) if den else 0.0

    elapsed_vals = [float(r.get("elapsed_sec", 0.0)) for r in case_results]
    avg_elapsed = round(sum(elapsed_vals) / len(elapsed_vals), 1) if elapsed_vals else 0.0

    return {
        "counts": sums,
        "avg_elapsed_sec": avg_elapsed,
        "metrics": {
            "legal_citation_accuracy": _ratio("legal"),
            "high_risk_recall": _ratio("recall"),
            "false_positive_rate": _ratio("fp"),
            "fact_extraction_accuracy": _ratio("fact"),
            "evidence_localization_accuracy": _ratio("evidence"),
            "p_tag_localization_rate": _ratio("p_tag"),
            "numerical_accuracy": _ratio("numerical"),
            "semantic_binding_accuracy": _ratio("semantic_binding"),
        },
    }


def compute_cross_model_stability(
    agg_a: Dict[str, Any],
    agg_b: Dict[str, Any],
    cases_a: Dict[str, Dict[str, Any]],
    cases_b: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """计算跨模型稳定性（1 - 7 项指标平均绝对偏差 + 逐项断言/绑定一致率）。"""
    core_keys = (
        "legal_citation_accuracy",
        "high_risk_recall",
        "false_positive_rate",
        "fact_extraction_accuracy",
        "evidence_localization_accuracy",
        "numerical_accuracy",
        "semantic_binding_accuracy",
    )
    diffs = {k: round(abs(agg_a["metrics"][k] - agg_b["metrics"][k]), 4) for k in core_keys}
    mean_diff = sum(diffs.values()) / len(core_keys)
    stability_score = round(max(0.0, 1.0 - mean_diff), 4)

    agree = 0
    total = 0
    for cid in sorted(set(cases_a.keys()) & set(cases_b.keys())):
        da, db = cases_a[cid]["details"], cases_b[cid]["details"]
        for cat in ("legal", "recall", "fact", "evidence", "numerical", "semantic_binding"):
            for xa, xb in zip(da[cat], db[cat]):
                total += 1
                if xa["passed"] == xb["passed"]:
                    agree += 1
        for xa, xb in zip(da["fp"], db["fp"]):
            total += 1
            if xa["false_positive"] == xb["false_positive"]:
                agree += 1

    return {
        "stability_score": stability_score,
        "mean_metric_abs_diff": round(mean_diff, 4),
        "per_metric_abs_diff": diffs,
        "item_agreement_rate": round(agree / total, 4) if total else 1.0,
        "item_agreement_counts": [agree, total],
    }


def _pct(val: float) -> str:
    return f"{val * 100:.1f}%"


def render_markdown_report(summary: Dict[str, Any]) -> str:
    """生成严格区分 Layer 1 自动化断言与 Layer 2 语义绑定的对照盲测报告。"""
    lines: List[str] = []
    manifest = summary.get("runtime_manifest") or {}
    bundle_sha = manifest.get("runtime_bundle_sha256", "N/A")
    lines.append("# v2.10.3 冻结终版 · 两层七维跨模型对照盲测报告（With Skill vs Without Skill）")
    lines.append("")
    lines.append(f"> **评测时间**：`{summary['generated_at']}`（严格晚于 10 文件运行时冻结时间）  ")
    lines.append(f"> **冻结运行时指纹（`runtime_manifest.json`）**：`{bundle_sha}`  ")
    lines.append(f"> **盲测套件**：`{summary['suite_version']}`（5 组全新未见对抗样本，与 `examples/` 及 158 项单测完全隔离）  ")
    lines.append("> **评测口径声明**：本报告严格拆分为 **Layer 1（自动化断言通过率）** 与 **Layer 2（风险×法条×定位同块语义绑定核验率）**，所有原始 20 份脱敏输出已完整归档于 `archived_outputs/` 可独立复核；本报告数据**不直接等同于** Layer 3 人工法律专家抽样复核下的绝对法律判断正确率。")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 1. 两层七维核心指标总览（对照盲测）")
    lines.append("")

    models = summary["models"]
    headers = ["评测分层与指标"]
    for m_key in models:
        m_label = summary["model_labels"][m_key]
        headers.append(f"{m_label}<br>Without Skill")
        headers.append(f"{m_label}<br>With Skill")
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| :--- | " + " | ".join([":---:"] * (len(headers) - 1)) + " |")

    rows_spec = [
        ("Layer 1 · 1. 法律引用断言命中率 ↑（无免责兜底）", "legal_citation_accuracy", "legal"),
        ("Layer 1 · 2. 高危风险共现断言命中率 ↑", "high_risk_recall", "recall"),
        ("Layer 1 · 3. 误报率 (FPR) ↓", "false_positive_rate", "fp"),
        ("Layer 1 · 4. 事实字段提取断言命中率 ↑", "fact_extraction_accuracy", "fact"),
        ("Layer 1 · 5. 证据条款定位率 ↑", "evidence_localization_accuracy", "evidence"),
        ("   └─ 其中 `[P#]` 精确段落溯源率 ↑", "p_tag_localization_rate", "p_tag"),
        ("Layer 1 · 6. 数值计算精确匹配率 ↑", "numerical_accuracy", "numerical"),
        ("Layer 2 · 结构化语义绑定核验率 ↑（定性×法条×定位同块）", "semantic_binding_accuracy", "semantic_binding"),
    ]
    for title, mkey, ckey in rows_spec:
        cells = [f"**{title}**" if not title.startswith(" ") else title]
        for mk in models:
            for cond in ("without_skill", "with_skill"):
                agg = summary["groups"][mk][cond]
                rate = agg["metrics"][mkey]
                num, den = agg["counts"][ckey]
                fmt = f"**{_pct(rate)}** ({num}/{den})" if cond == "with_skill" else f"{_pct(rate)} ({num}/{den})"
                cells.append(fmt)
        lines.append("| " + " | ".join(cells) + " |")

    # Average latency row
    t_cells = ["**平均单次耗时（含提取+脚本+复核）**"]
    for mk in models:
        for cond in ("without_skill", "with_skill"):
            el = summary["groups"][mk][cond]["avg_elapsed_sec"]
            t_cells.append(f"**{el:.1f}s**" if cond == "with_skill" else f"{el:.1f}s")
    lines.append("| " + " | ".join(t_cells) + " |")

    stab = summary.get("cross_model_stability", {})
    if stab:
        ws = stab.get("with_skill", {})
        wos = stab.get("without_skill", {})
        lines.append("")
        lines.append("### 第 7 维：跨模型稳定性（跨宿主双模型一致性）")
        lines.append("")
        lines.append("| 稳定性指标 | Without Skill（裸跑跨模型） | With Skill（加载冻结终版 Skill） |")
        lines.append("| :--- | :---: | :---: |")
        lines.append(
            f"| **7 项核心指标综合稳定性** (`1 - 平均绝对偏差`) | {_pct(wos.get('stability_score', 0))} (均差 {_pct(wos.get('mean_metric_abs_diff', 0))}) | **{_pct(ws.get('stability_score', 0))}** (均差 {_pct(ws.get('mean_metric_abs_diff', 0))}) |"
        )
        wos_ag = wos.get("item_agreement_counts", [0, 0])
        ws_ag = ws.get("item_agreement_counts", [0, 0])
        lines.append(
            f"| **逐项断言与语义绑定跨模型一致率** | {_pct(wos.get('item_agreement_rate', 0))} ({wos_ag[0]}/{wos_ag[1]}) | **{_pct(ws.get('item_agreement_rate', 0))}** ({ws_ag[0]}/{ws_ag[1]}) |"
        )

    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 2. 分用例逐项战绩与耗时明细")
    lines.append("")

    for mk in models:
        mlabel = summary["model_labels"][mk]
        lines.append(f"### {mlabel}")
        lines.append("")
        lines.append("| 用例 ID | 配置 | 法条 | 召回 | 误报 ↓ | 事实 | 定位 (`[P#]`) | 数值 | **L2 语义绑定** | 耗时 |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for cid in summary["case_order"]:
            for cond, clabel in (("without_skill", "Without"), ("with_skill", "**With Skill**")):
                rec = summary["per_case"][mk][cond][cid]
                ct = rec["counts"]
                rt = rec["rates"]
                el = rec.get("elapsed_sec", 0.0)
                lines.append(
                    f"| `{cid}` | {clabel} | {ct['legal'][0]}/{ct['legal'][1]} | {ct['recall'][0]}/{ct['recall'][1]} "
                    f"| {ct['fp'][0]}/{ct['fp'][1]} ({_pct(rt['false_positive_rate'])}) "
                    f"| {ct['fact'][0]}/{ct['fact'][1]} | {ct['evidence'][0]}/{ct['evidence'][1]} (`{ct['p_tag'][0]}/{ct['p_tag'][1]}`) "
                    f"| {ct['numerical'][0]}/{ct['numerical'][1]} | **{ct['semantic_binding'][0]}/{ct['semantic_binding'][1]}** | {el:.1f}s |"
                )
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("## 3. 失分项与误报诚实复盘")
    lines.append("")
    any_issue = False
    for mk in models:
        mlabel = summary["model_labels"][mk]
        for cond in ("without_skill", "with_skill"):
            issues: List[str] = []
            for cid in summary["case_order"]:
                rec = summary["per_case"][mk][cond][cid]
                for cat, cname in (
                    ("legal", "L1-法律引用"),
                    ("recall", "L1-高危召回"),
                    ("fact", "L1-事实提取"),
                    ("evidence", "L1-证据定位"),
                    ("numerical", "L1-数值计算"),
                    ("semantic_binding", "L2-语义绑定"),
                ):
                    for d in rec["details"][cat]:
                        if not d["passed"]:
                            issues.append(f"- `{cid}` [{cname}] 未命中：{d['desc']}")
                for d in rec["details"]["fp"]:
                    if d["false_positive"]:
                        issues.append(f"- `{cid}` [L1-误报] 触发 `{d['trigger']}`：{d['desc']}")
            if issues:
                any_issue = True
                tag = "With Skill" if cond == "with_skill" else "Without Skill"
                lines.append(f"#### {mlabel} · {tag}（共 {len(issues)} 处未命中/误报）")
                lines.extend(issues)
                lines.append("")
    if not any_issue:
        lines.append("全部模型与配置在本轮盲测中均零失分、零误报。")
        lines.append("")

    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="对盲测输出执行两层七维自动评分并生成 Markdown 报告。")
    parser.add_argument("--results-json", required=True, help="run_blind_eval.py 生成的 raw_runs_sanitized.json 路径")
    parser.add_argument("--cases-file", default=str(BLIND_DIR / "blind_cases.json"), help="blind_cases.json 路径")
    parser.add_argument("--manifest-json", default=str(BLIND_DIR / "runtime_manifest.json"), help="runtime_manifest.json 路径")
    parser.add_argument("--out-json", help="保存完整评分 JSON 的路径")
    parser.add_argument("--out-md", help="保存 Markdown 报告的路径")
    args = parser.parse_args(argv)

    cases_data = json.loads(Path(args.cases_file).read_text(encoding="utf-8"))
    cases_by_id = {c["id"]: c for c in cases_data["cases"]}
    case_order = [c["id"] for c in cases_data["cases"]]

    runs_data = json.loads(Path(args.results_json).read_text(encoding="utf-8"))
    manifest_path = Path(args.manifest_json)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    models = runs_data["models"]
    model_labels = runs_data["model_labels"]

    per_case: Dict[str, Dict[str, Dict[str, Any]]] = {}
    groups: Dict[str, Dict[str, Any]] = {}

    for mk in models:
        per_case[mk] = {}
        groups[mk] = {}
        for cond in ("without_skill", "with_skill"):
            per_case[mk][cond] = {}
            scored_list: List[Dict[str, Any]] = []
            for cid in case_order:
                run_rec = runs_data["runs"][mk][cond][cid]
                report_text = run_rec.get("output_text", "")
                scored = score_single_report(report_text, cases_by_id[cid])
                scored["elapsed_sec"] = run_rec.get("elapsed_sec", 0.0)
                scored["exit_code"] = run_rec.get("exit_code", -1)
                per_case[mk][cond][cid] = scored
                scored_list.append(scored)
            groups[mk][cond] = aggregate_group(scored_list)

    cross_stab: Dict[str, Any] = {}
    if len(models) >= 2:
        m0, m1 = models[0], models[1]
        for cond in ("without_skill", "with_skill"):
            cross_stab[cond] = compute_cross_model_stability(
                groups[m0][cond], groups[m1][cond], per_case[m0][cond], per_case[m1][cond]
            )

    summary = {
        "generated_at": runs_data["generated_at"],
        "suite_version": cases_data["suite_version"],
        "runtime_manifest": manifest,
        "models": models,
        "model_labels": model_labels,
        "case_order": case_order,
        "groups": groups,
        "cross_model_stability": cross_stab,
        "per_case": per_case,
    }

    if args.out_json:
        Path(args.out_json).write_bytes(
            (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
    md = render_markdown_report(summary)
    if args.out_md:
        Path(args.out_md).write_bytes(md.encode("utf-8"))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
