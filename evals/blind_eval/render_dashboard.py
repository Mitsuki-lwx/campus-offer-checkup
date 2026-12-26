#!/usr/bin/env python3
"""生成离线零依赖、单文件可交互的 v2.10.3 冻结终版两层七维跨模型盲测可视化 HTML 看板。"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

BLIND_DIR = Path(__file__).resolve().parent


def _pct(val: float) -> str:
    return f"{val * 100:.1f}%"


def build_dashboard_html(
    scores: Dict[str, Any],
    cases_data: Dict[str, Any],
    raw_runs: Dict[str, Any],
) -> str:
    models = scores["models"]
    labels = scores["model_labels"]
    order = scores["case_order"]
    cases_map = {c["id"]: c for c in cases_data["cases"]}
    groups = scores["groups"]
    per_case = scores["per_case"]
    stab = scores.get("cross_model_stability", {})
    manifest = scores.get("runtime_manifest") or {}

    m0, m1 = models[0], models[1]
    t_wos0 = groups[m0]["without_skill"]["avg_elapsed_sec"]
    t_ws0 = groups[m0]["with_skill"]["avg_elapsed_sec"]
    t_wos1 = groups[m1]["without_skill"]["avg_elapsed_sec"]
    t_ws1 = groups[m1]["with_skill"]["avg_elapsed_sec"]

    ws_stab = stab.get("with_skill", {})
    wos_stab = stab.get("without_skill", {})
    bundle_sha = manifest.get("runtime_bundle_sha256", "N/A")
    frozen_at = manifest.get("frozen_at_utc", "N/A")

    ws0 = groups[m0]["with_skill"]["metrics"]
    ws1 = groups[m1]["with_skill"]["metrics"]
    ws0_c = groups[m0]["with_skill"]["counts"]
    ws1_c = groups[m1]["with_skill"]["counts"]

    dim_specs = [
        ("Layer 1 · 1. 法律引用断言命中率 ↑（无免责兜底）", "legal_citation_accuracy", "legal", False),
        ("Layer 1 · 2. 高危风险共现断言命中率 ↑", "high_risk_recall", "recall", False),
        ("Layer 1 · 3. 误报率 (FPR) ↓", "false_positive_rate", "fp", True),
        ("Layer 1 · 4. 事实字段提取断言命中率 ↑", "fact_extraction_accuracy", "fact", False),
        ("Layer 1 · 5. 证据条款定位率 ↑", "evidence_localization_accuracy", "evidence", False),
        ("   └─ [P#] 精确段落溯源率 ↑", "p_tag_localization_rate", "p_tag", False),
        ("Layer 1 · 6. 数值计算精确匹配率 ↑", "numerical_accuracy", "numerical", False),
        ("Layer 2 · 结构化语义绑定核验率 ↑（定性×法条×定位同块）", "semantic_binding_accuracy", "semantic_binding", False),
    ]

    overview_rows_html: List[str] = []
    for title, mkey, ckey, lower_is_better in dim_specs:
        is_sub = title.startswith(" ")
        is_l2 = title.startswith("Layer 2")
        row_cls = ' class="sub-row"' if is_sub else (' class="l2-row"' if is_l2 else "")
        cells = [f"<td>{html.escape(title.strip())}</td>"]
        for mk in models:
            for cond in ("without_skill", "with_skill"):
                agg = groups[mk][cond]
                rate = agg["metrics"][mkey]
                num, den = agg["counts"][ckey]
                good = (rate == 0.0) if lower_is_better else (rate >= 0.90)
                warn = (rate > 0.0) if lower_is_better else (rate < 0.75)
                badge_cls = "pill-good" if (cond == "with_skill" and good) else ("pill-warn" if warn else "pill-neutral")
                pct_str = _pct(rate)
                bar_w = max(2, int(round(rate * 100))) if rate > 0 else 0
                bar_color = "#dc2626" if (lower_is_better and rate > 0) else ("#059669" if cond == "with_skill" else "#64748b")
                cells.append(
                    f'<td><div class="metric-cell">'
                    f'<span class="pill {badge_cls}">{pct_str}</span>'
                    f'<span class="frac">{num}/{den}</span>'
                    f'<div class="bar-track"><div class="bar-fill" style="width:{bar_w}%;background:{bar_color}"></div></div>'
                    f"</div></td>"
                )
        overview_rows_html.append(f"<tr{row_cls}>" + "".join(cells) + "</tr>")

    overview_rows_html.append(
        '<tr class="latency-row">'
        "<td><strong>平均单次耗时（含提取+脚本+复核）</strong></td>"
        f'<td>{t_wos0:.1f}s</td><td><strong>{t_ws0:.1f}s</strong> <span class="delta-note">({t_ws0 - t_wos0:+.1f}s)</span></td>'
        f'<td>{t_wos1:.1f}s</td><td><strong>{t_ws1:.1f}s</strong> <span class="delta-note">({t_ws1 - t_wos1:+.1f}s)</span></td>'
        "</tr>"
    )

    viewer_cases: List[Dict[str, Any]] = []
    for cid in order:
        cmeta = cases_map[cid]
        entry: Dict[str, Any] = {
            "id": cid,
            "mode": cmeta["mode"],
            "title": cmeta["title"],
            "prompt": cmeta["prompt"],
            "runs": {},
        }
        for mk in models:
            entry["runs"][mk] = {}
            for cond in ("without_skill", "with_skill"):
                rec = per_case[mk][cond][cid]
                raw_txt = raw_runs["runs"][mk][cond][cid].get("output_text", "")
                issues: List[str] = []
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
                            issues.append(f"[{cname}] 未命中：{d['desc']}")
                for d in rec["details"]["fp"]:
                    if d["false_positive"]:
                        issues.append(f"[L1-误报] 触发 {d['trigger']}：{d['desc']}")
                entry["runs"][mk][cond] = {
                    "counts": rec["counts"],
                    "rates": rec["rates"],
                    "elapsed_sec": rec.get("elapsed_sec", 0.0),
                    "issues": issues,
                    "output_preview": raw_txt[:5000] + ("\n\n…（报告较长，完整脱敏全文见 archived_outputs/）" if len(raw_txt) > 5000 else ""),
                }
        viewer_cases.append(entry)

    embedded_json = json.dumps(
        {"models": models, "model_labels": labels, "cases": viewer_cases},
        ensure_ascii=False,
    ).replace("</", "<\\/")

    l2_kpi_text = f"{_pct(ws0['semantic_binding_accuracy'])} / {_pct(ws1['semantic_binding_accuracy'])}"
    l2_kpi_sub = f"DeepSeek {ws0_c['semantic_binding'][0]}/{ws0_c['semantic_binding'][1]} ｜ Qwen {ws1_c['semantic_binding'][0]}/{ws1_c['semantic_binding'][1]}"
    num_kpi_text = f"{_pct(ws0['numerical_accuracy'])} / {_pct(ws1['numerical_accuracy'])}"
    fpr_kpi_text = f"{_pct(ws0['false_positive_rate'])} / {_pct(ws1['false_positive_rate'])}"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>campus-offer-checkup v2.10.3 冻结终版 · 两层七维跨模型盲测看板</title>
<style>
  :root {{
    --bg: #f8fafc; --card: #ffffff; --border: #e2e8f0; --text: #0f172a;
    --muted: #475569; --accent: #2563eb; --good: #059669; --good-bg: #ecfdf5;
    --warn: #d97706; --warn-bg: #fffbeb; --bad: #dc2626; --bad-bg: #fef2f2;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.6; }}
  .wrap {{ max-width: 1220px; margin: 0 auto; padding: 28px 20px 64px; }}
  .hero {{ background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%); color: #fff; border-radius: 16px; padding: 26px 30px; margin-bottom: 22px; box-shadow: 0 10px 25px rgba(15, 23, 42, 0.14); }}
  .hero h1 {{ margin: 0 0 8px; font-size: 23px; font-weight: 700; }}
  .hero p {{ margin: 4px 0; color: #cbd5e1; font-size: 13.5px; }}
  .tag-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
  .tag {{ background: rgba(255, 255, 255, 0.14); border: 1px solid rgba(255, 255, 255, 0.22); padding: 4px 10px; border-radius: 999px; font-size: 12px; color: #f8fafc; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap: 14px; margin-bottom: 22px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); font-weight: 600; }}
  .kpi-val {{ font-size: 24px; font-weight: 800; margin: 6px 0 4px; color: var(--good); }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px 24px; margin-bottom: 20px; }}
  .card h2 {{ margin: 0 0 14px; font-size: 18px; border-left: 4px solid var(--accent); padding-left: 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
  th, td {{ padding: 10px; border-bottom: 1px solid var(--border); text-align: center; vertical-align: middle; }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 700; color: #334155; }}
  tr.sub-row td:first-child {{ padding-left: 24px; color: var(--muted); font-size: 12.5px; }}
  tr.l2-row td {{ background: #eff6ff; font-weight: 600; }}
  tr.latency-row td {{ background: #f8fafc; }}
  .metric-cell {{ display: flex; flex-direction: column; align-items: center; gap: 4px; }}
  .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 12.5px; }}
  .pill-good {{ background: var(--good-bg); color: var(--good); }}
  .pill-warn {{ background: var(--bad-bg); color: var(--bad); }}
  .pill-neutral {{ background: #f1f5f9; color: #334155; }}
  .frac {{ font-size: 11.5px; color: var(--muted); }}
  .delta-note {{ font-size: 11.5px; color: var(--warn); }}
  .bar-track {{ width: 96px; height: 6px; background: #e2e8f0; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .notice {{ background: var(--warn-bg); border: 1px solid #fde68a; border-radius: 10px; padding: 14px 16px; font-size: 13px; color: #78350f; margin-top: 14px; }}
  .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }}
  .tab-btn {{ padding: 8px 14px; border: 1px solid var(--border); background: #fff; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600; color: #334155; }}
  .tab-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  .model-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 14px; }}
  @media (max-width: 860px) {{ .model-grid {{ grid-template-columns: 1fr; }} }}
  .run-box {{ border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fcfcfd; }}
  .run-box h4 {{ margin: 0 0 8px; font-size: 14px; display: flex; justify-content: space-between; align-items: center; }}
  .mini-stats {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }}
  .mini-chip {{ font-size: 12px; background: #f1f5f9; padding: 3px 8px; border-radius: 6px; }}
  .mini-chip.ok {{ background: var(--good-bg); color: var(--good); }}
  .mini-chip.err {{ background: var(--bad-bg); color: var(--bad); }}
  .issue-list {{ margin: 6px 0 10px; padding-left: 18px; font-size: 12.5px; color: var(--bad); }}
  pre.output-preview {{ background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; font-size: 12px; max-height: 280px; overflow: auto; white-space: pre-wrap; word-break: break-word; margin: 8px 0 0; }}
  .cond-switch {{ display: inline-flex; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; margin-bottom: 10px; }}
  .cond-btn {{ border: none; background: #fff; padding: 6px 14px; cursor: pointer; font-size: 12.5px; font-weight: 600; color: #334155; }}
  .cond-btn.active {{ background: #0f172a; color: #fff; }}
  .footer {{ text-align: center; font-size: 12px; color: var(--muted); margin-top: 28px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h1>应届生签约体检（campus-offer-checkup v2.10.3 冻结终版）· 两层七维跨模型盲测看板</h1>
    <p>运行时冻结时间：{html.escape(frozen_at)} ｜ 评测完成时间：{html.escape(scores["generated_at"])} ｜ 冻结 10 文件总指纹：<code>{html.escape(bundle_sha[:24])}...</code></p>
    <div class="tag-row">
      <span class="tag">先冻结后重跑（版本与 SHA-256 严格绑定 runtime_manifest.json）</span>
      <span class="tag">Layer 1 严格自动化断言 + Layer 2 同块语义绑定核验</span>
      <span class="tag">20 份完整脱敏原始输出已归档 archived_outputs/</span>
      <span class="tag">三套 Python 运行时 158/158 单测 PASS</span>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-label">Layer 1 · 数值计算精确匹配率（With Skill）</div>
      <div class="kpi-val">{num_kpi_text}</div>
      <div class="kpi-sub">DeepSeek / Qwen 分别对照裸跑 {_pct(groups[m0]["without_skill"]["metrics"]["numerical_accuracy"])} / {_pct(groups[m1]["without_skill"]["metrics"]["numerical_accuracy"])}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Layer 2 · 结构化语义绑定核验率（With Skill）</div>
      <div class="kpi-val">{l2_kpi_text}</div>
      <div class="kpi-sub">{l2_kpi_sub}（定性×法条×原文定位同块绑定）</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Layer 1 · 误报率 FPR ↓（With Skill）</div>
      <div class="kpi-val">{fpr_kpi_text}</div>
      <div class="kpi-sub">12 项保护性/合法干扰诱饵（Qwen 裸跑 {_pct(groups[m1]["without_skill"]["metrics"]["false_positive_rate"])}）</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">第 7 维 · 跨模型稳定性（DeepSeek vs Qwen）</div>
      <div class="kpi-val">{_pct(ws_stab.get("stability_score", 0.0))}</div>
      <div class="kpi-sub">逐项一致率 {_pct(ws_stab.get("item_agreement_rate", 0.0))} ({ws_stab.get("item_agreement_counts", [0,0])[0]}/{ws_stab.get("item_agreement_counts", [0,0])[1]})，裸跑 {_pct(wos_stab.get("item_agreement_rate", 0.0))}</div>
    </div>
  </div>

  <div class="card">
    <h2>一、两层七维核心指标与耗时对照总览</h2>
    <table>
      <thead>
        <tr>
          <th>评测分层与指标</th>
          <th>{html.escape(labels[m0])}<br>Without Skill</th>
          <th>{html.escape(labels[m0])}<br>With Skill</th>
          <th>{html.escape(labels[m1])}<br>Without Skill</th>
          <th>{html.escape(labels[m1])}<br>With Skill</th>
        </tr>
      </thead>
      <tbody>
        {"".join(overview_rows_html)}
      </tbody>
    </table>
    <div class="notice">
      <strong>评测可信度与三层边界声明：</strong>
      1）<strong>先冻结后盲测</strong>：本轮 20 路评测严格运行在最终冻结版 10 文件运行时包上，全部文件 SHA-256 固化于 <code>runtime_manifest.json</code>，20 份完整脱敏原始输出随包归档于 <code>archived_outputs/</code>；
      2）<strong>指标含义严谨区分</strong>：Layer 1 为严格自动化断言通过率（已彻底移除免责声明/纯公司名/孤立数字兜底），Layer 2 为同一风险局部语义块内「定性×法条×定位」绑定核验率；两者均<strong>不等同于</strong> Layer 3 人工法律专家抽样复核下的绝对法律正确率；
      3）<strong>样本规模与耗时代价</strong>：本轮为 n=5 组独立对抗样本单次运行，平均耗时由裸跑 <code>{min(t_wos0, t_wos1):.1f}s–{max(t_wos0, t_wos1):.1f}s</code> 增至 <code>{min(t_ws0, t_ws1):.1f}s–{max(t_ws0, t_ws1):.1f}s</code>；更大规模（30–50 组含扫描件/OCR）与多次重复方差评测规划于 v2.11。
    </div>
  </div>

  <div class="card">
    <h2>二、逐用例交互审阅（点击切换样本与对比条件）</h2>
    <div class="tabs" id="caseTabs"></div>
    <div class="cond-switch" id="condSwitch">
      <button class="cond-btn active" data-cond="with_skill">查看 With Skill 输出</button>
      <button class="cond-btn" data-cond="without_skill">查看 Without Skill 裸跑输出</button>
    </div>
    <div id="caseHeader" style="margin-bottom:10px;font-size:13.5px;color:#334155;"></div>
    <div class="model-grid" id="caseGrid"></div>
  </div>

  <div class="footer">
    campus-offer-checkup v2.10.3 冻结终版 · 纯离线静态 HTML 看板（零外部依赖）· 清单指纹 <code>{html.escape(bundle_sha)}</code>
  </div>
</div>

<script>
const DATA = {embedded_json};
let activeCaseIdx = 0;
let activeCond = "with_skill";

function esc(s) {{
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}}

function renderTabs() {{
  const el = document.getElementById("caseTabs");
  el.innerHTML = DATA.cases.map((c, idx) =>
    `<button class="tab-btn ${{idx === activeCaseIdx ? "active" : ""}}" onclick="selectCase(${{idx}})">${{esc(c.id)}}</button>`
  ).join("");
}}

function selectCase(idx) {{
  activeCaseIdx = idx;
  renderTabs();
  renderCase();
}}

document.querySelectorAll(".cond-btn").forEach(btn => {{
  btn.addEventListener("click", () => {{
    activeCond = btn.dataset.cond;
    document.querySelectorAll(".cond-btn").forEach(b => b.classList.toggle("active", b.dataset.cond === activeCond));
    renderCase();
  }});
}});

function renderCase() {{
  const c = DATA.cases[activeCaseIdx];
  document.getElementById("caseHeader").innerHTML =
    `<strong>[${{esc(c.mode)}}] ${{esc(c.title)}}</strong><div style="margin-top:4px;color:#64748b;">测试 Prompt：${{esc(c.prompt)}}</div>`;
  const grid = document.getElementById("caseGrid");
  grid.innerHTML = DATA.models.map(mk => {{
    const r = c.runs[mk][activeCond];
    const ct = r.counts;
    const fpCls = ct.fp[0] === 0 ? "ok" : "err";
    const numCls = ct.numerical[0] === ct.numerical[1] ? "ok" : "err";
    const lawCls = ct.legal[0] === ct.legal[1] ? "ok" : "err";
    const recCls = ct.recall[0] === ct.recall[1] ? "ok" : "err";
    const semCls = ct.semantic_binding[0] === ct.semantic_binding[1] ? "ok" : "err";
    const issuesHtml = r.issues.length
      ? `<ul class="issue-list">${{r.issues.map(x => `<li>${{esc(x)}}</li>`).join("")}}</ul>`
      : `<div style="font-size:12.5px;color:#059669;margin:6px 0 8px;">✅ 本用例 Layer 1 与 Layer 2 全部零失分、零误报</div>`;
    return `<div class="run-box">
      <h4><span>${{esc(DATA.model_labels[mk])}}</span><span style="font-size:12px;color:#64748b;">${{r.elapsed_sec.toFixed(1)}}s</span></h4>
      <div class="mini-stats">
        <span class="mini-chip ${{lawCls}}">法条 ${{ct.legal[0]}}/${{ct.legal[1]}}</span>
        <span class="mini-chip ${{recCls}}">召回 ${{ct.recall[0]}}/${{ct.recall[1]}}</span>
        <span class="mini-chip ${{fpCls}}">误报 ${{ct.fp[0]}}/${{ct.fp[1]}}</span>
        <span class="mini-chip">事实 ${{ct.fact[0]}}/${{ct.fact[1]}}</span>
        <span class="mini-chip">定位 ${{ct.evidence[0]}}/${{ct.evidence[1]}} ([P#] ${{ct.p_tag[0]}}/${{ct.p_tag[1]}})</span>
        <span class="mini-chip ${{numCls}}">数值 ${{ct.numerical[0]}}/${{ct.numerical[1]}}</span>
        <span class="mini-chip ${{semCls}}">L2绑定 ${{ct.semantic_binding[0]}}/${{ct.semantic_binding[1]}}</span>
      </div>
      ${{issuesHtml}}
      <details>
        <summary style="cursor:pointer;font-size:12.5px;color:#2563eb;font-weight:600;">展开模型原始输出预览</summary>
        <pre class="output-preview">${{esc(r.output_preview)}}</pre>
      </details>
    </div>`;
  }}).join("");
}}

renderTabs();
renderCase();
</script>
</body>
</html>
"""


def main() -> int:
    scores = json.loads((BLIND_DIR / "blind_eval_scores.json").read_text(encoding="utf-8"))
    cases_data = json.loads((BLIND_DIR / "blind_cases.json").read_text(encoding="utf-8"))
    raw_runs = json.loads((BLIND_DIR / "raw_runs_sanitized.json").read_text(encoding="utf-8"))
    out_html = build_dashboard_html(scores, cases_data, raw_runs)
    assert "http://" not in out_html and "https://" not in out_html, "Dashboard HTML must be 100% offline with zero external URLs"
    target = BLIND_DIR / "v2.10.3_七维跨模型盲测看板.html"
    target.write_bytes(out_html.replace("\r\n", "\n").encode("utf-8"))
    print(f"GENERATED {target} ({target.stat().st_size:,} bytes, zero external URLs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
