#!/usr/bin/env python3
"""Offer 交叉比对（--mode diff）与多 Offer 实际待遇核算（--mode compare）确定性脚本。

仅依赖 Python 标准库，确保所有差额、折损、双口径年包与等效时薪计算口径严谨、零双算：
  - --mode diff：支持 --offer + 可选 --promises（HR 口头/微信承诺）与 --contract 逐字段对齐，
    区分“一致 / 缩水 / 遗漏 / 模糊化 / 优于承诺 / 合同新增（待核实）”，
    支持城市名行政后缀归一化（深圳 == 深圳市），绝不将 Offer 未提但合同给低基数的条款误标“一致”。
  - --mode compare：双口径并列（首年实收含签字费 vs 次年稳态年包算等效时薪）；
    综合价值 = 税前保底现金 + 公司单边额外缴存公积金（避免将税前工资内含的个人缴存部分重复计算！）；
    严格区分 0 与 null，关键字段缺失的 Offer 不参与完整综合排序（防止排名颠倒），并自动生成 HR 追问清单。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from schema_validator import (
    SchemaValidationError,
    configure_utf8_stdio,
    load_json_input,
    resolve_probation_pay,
    lookup_housing_fund_cap,
    validate_document,
)

DISCLAIMER = (
    "【合规声明】本比对与待遇核算结果基于输入文本自动计算，仅作为校招签约风险提示与待遇核算参考，"
    "不构成正式法律意见（亦不构成税务筹划建议）。"
)

WAIVER_RANK = {"free": 2, "conditional": 1, "none": 0}
WAIVER_LABEL = {
    "free": "明确免除违约金",
    "conditional": "附条件免责/减免",
    "none": "明确不免责（须赔违约金）",
    None: "未提及",
}


def _fmt_money(val: Optional[float], *, suffix: str = " 元") -> str:
    if val is None:
        return "待确认"
    if abs(val - round(val)) < 1e-6:
        return f"{val:,.0f}{suffix}"
    return f"{val:,.2f}{suffix}"


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "待确认"
    return f"{val * 100:.1f}%"


def _fmt_months(val: Optional[float], unit: str = " 个月") -> str:
    if val is None:
        return "待确认"
    return f"{val:g}{unit}"


def _normalize_city(city: str) -> str:
    """归一化城市名称，兼容 '广东省深圳市'、'深圳市'、'北京市海淀区' 与 '深圳'/'北京'，且避免仅填省份碰撞为空串。"""
    s = re.sub(r"\s+", "", city).lower()
    # 仅在后面仍有具体地级市/区县名称时才剥离省/自治区前缀（避免“广东省”与“江苏省”双双被剥为空串）
    s = re.sub(
        r"^[\u4e00-\u9fff]{2,8}?(?:省|维吾尔自治区|回族自治区|壮族自治区|自治区)(?=[\u4e00-\u9fff]{2,})",
        "",
        s,
    )
    # 若带“市+区/县”，取市级主体；否则剥离末尾常见行政后缀
    m = re.match(r"^([\u4e00-\u9fff]{2,}?)(?:市|特别行政区)", s)
    if m:
        return m.group(1)
    return re.sub(r"(?:省|市|自治区|特别行政区)$", "", s)


def _clean_md_inline(val: Any) -> str:
    """折叠 Markdown 标题/正文行内各类换行符，避免注入伪造标题或断行。"""
    return str(val).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _esc_md(val: Any) -> str:
    """转义 Markdown 表格单元格中的反斜杠、管道符与各类换行，防止表格错列或断行。"""
    return _clean_md_inline(val).replace("\\", "\\\\").replace("|", "\\|")


def _resolve_fixed_base(doc: Dict[str, Any]) -> Optional[float]:
    """统一推导固定基本月薪（显式 fixed_base 优先；缺 fixed 但有 base+perf 时自动反推）。"""
    fb = doc.get("fixed_base_monthly_salary")
    if fb is not None:
        return float(fb)
    base = doc.get("base_monthly_salary")
    perf = doc.get("performance_monthly_salary")
    if base is not None and perf is not None:
        return round(max(0.0, float(base) - float(perf)), 2)
    return None


# ==============================================================================
# 模式 A：--mode diff（Offer + 可选 HR 口头承诺 vs 正式三方/劳动合同）
# ==============================================================================

def _pick_promised(
    field: str,
    offer: Dict[str, Any],
    promises: Optional[Dict[str, Any]],
    conflicts: List[str],
    display_name: str,
) -> Tuple[Any, str]:
    o_val = offer.get(field)
    p_val = promises.get(field) if promises else None
    if o_val is not None and p_val is not None:
        if o_val != p_val:
            conflicts.append(
                f"【承诺内部冲突】{display_name}：Offer 书面为 {o_val!r}，但 HR 口头/微信记录为 {p_val!r}（已优先以 Offer 书面为准）。"
            )
        return o_val, "Offer 书面"
    if o_val is not None:
        return o_val, "Offer 书面"
    if p_val is not None:
        return p_val, "HR 口头/微信"
    return None, "未提及"


def _diff_numeric(
    *,
    field: str,
    label: str,
    promised_val: Optional[float],
    source: str,
    contract_val: Optional[float],
    higher_is_better: bool,
    formatter,
    diff_formatter,
    treat_contract_added_as_shrink: bool = False,
    contract_added_risk_note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if promised_val is None and contract_val is None:
        return None

    if promised_val is not None and contract_val is None:
        note = (
            "HR 口头/微信承诺未写入正式合同，举证困难且易被整份协议条款覆盖，务必补签书面确认。"
            if source == "HR 口头/微信"
            else "Offer 书面承诺未写入正式合同，签约前请要求补充写入。"
        )
        return {
            "field": field,
            "label": label,
            "source": source,
            "promised_display": formatter(promised_val),
            "contract_display": "未写入（遗漏）",
            "status": "遗漏",
            "delta": None,
            "note": note,
        }

    if promised_val is None and contract_val is not None:
        if treat_contract_added_as_shrink and contract_val > 0:
            return {
                "field": field,
                "label": label,
                "source": "合同新增",
                "promised_display": "未提及",
                "contract_display": formatter(contract_val),
                "status": "缩水",
                "delta": contract_val,
                "note": "Offer 未提及但正式合同新增了对员工不利的负担条款，务必核查合法性并沟通删除。",
            }
        if contract_added_risk_note:
            return {
                "field": field,
                "label": label,
                "source": "合同新增",
                "promised_display": "未提及",
                "contract_display": formatter(contract_val),
                "status": "缩水",
                "delta": None,
                "note": contract_added_risk_note,
            }
        return {
            "field": field,
            "label": label,
            "source": "合同新增",
            "promised_display": "未提及",
            "contract_display": formatter(contract_val),
            "status": "待核实",
            "delta": None,
            "note": "Offer 未注明该项，合同首次写入了具体数值，请核实是否符合预期（切勿默认等同于一致）。",
        }

    assert promised_val is not None and contract_val is not None
    diff = round(contract_val - promised_val, 4)
    if abs(diff) < 1e-6:
        note = "口头承诺已落实到书面合同。" if source == "HR 口头/微信" else "书面条款完全一致。"
        return {
            "field": field,
            "label": label,
            "source": source,
            "promised_display": formatter(promised_val),
            "contract_display": formatter(contract_val),
            "status": "一致",
            "delta": 0,
            "note": note,
        }

    is_worse = (diff < 0) if higher_is_better else (diff > 0)
    status = "缩水" if is_worse else "优于承诺"
    note = (
        f"较 {source} 不利变动 {diff_formatter(diff)}，建议签约前与 HR 核实修正。"
        if is_worse
        else f"较 {source} 有利变动 {diff_formatter(diff)}。"
    )
    return {
        "field": field,
        "label": label,
        "source": source,
        "promised_display": formatter(promised_val),
        "contract_display": formatter(contract_val),
        "status": status,
        "delta": diff,
        "note": note,
    }


def diff_offer_and_contract(
    raw_offer: Any,
    raw_contract: Any,
    raw_promises: Optional[Any] = None,
    *,
    expand_consistent: bool = False,
) -> Dict[str, Any]:
    """执行 Offer (+ 可选 HR 口头承诺) 与正式三方/劳动合同的字段级交叉比对。"""
    offer = validate_document(raw_offer, label="offer")
    contract = validate_document(raw_contract, label="contract")
    promises = (
        validate_document(raw_promises, label="promises")
        if raw_promises is not None
        else None
    )
    role_errors: List[str] = []
    if offer["doc_type"] != "offer":
        role_errors.append(
            f"业务类型不匹配：--offer 须为校招 Offer（doc_type='offer'），当前收到 '{offer['doc_type']}'。"
        )
    if contract["doc_type"] not in ("labor_contract", "tripartite", "internship"):
        role_errors.append(
            f"业务类型不匹配：--contract 须为正式协议/合同（doc_type 应为 labor_contract / tripartite / internship），当前收到 '{contract['doc_type']}'。"
        )
    if promises is not None and promises["doc_type"] != "hr_promise":
        role_errors.append(
            f"业务类型不匹配：--promises 须为 HR 口头/微信承诺（doc_type='hr_promise'），当前收到 '{promises['doc_type']}'。"
        )
    if role_errors:
        raise SchemaValidationError(role_errors)

    conflicts: List[str] = []
    rows: List[Dict[str, Any]] = []

    # 1. 基础文本项（岗位、城市；城市支持 '深圳' == '深圳市' 归一化）
    for field, label in (("role", "录用岗位"), ("city", "工作城市")):
        p_val, src = _pick_promised(field, offer, promises, conflicts, label)
        c_val = contract.get(field)
        if p_val is None and c_val is None:
            continue
        if p_val is not None and c_val is None:
            rows.append(
                {
                    "field": field,
                    "label": label,
                    "source": src,
                    "promised_display": str(p_val),
                    "contract_display": "未写入（遗漏）",
                    "status": "遗漏",
                    "delta": None,
                    "note": f"合同未明确写明{label}，建议补充以防入职后随意调岗或异地派遣。",
                }
            )
        elif p_val is None and c_val is not None:
            rows.append(
                {
                    "field": field,
                    "label": label,
                    "source": "合同新增",
                    "promised_display": "未提及",
                    "contract_display": str(c_val),
                    "status": "待核实",
                    "delta": None,
                    "note": f"Offer 未写明{label}，合同补充为“{c_val}”，请核对确认。",
                }
            )
        elif p_val is not None and c_val is not None:
            if field == "city":
                same = _normalize_city(p_val) == _normalize_city(c_val)
            else:
                same = re.sub(r"\s+", "", p_val).lower() == re.sub(r"\s+", "", c_val).lower()
            rows.append(
                {
                    "field": field,
                    "label": label,
                    "source": src,
                    "promised_display": str(p_val),
                    "contract_display": str(c_val),
                    "status": "一致" if same else "缩水",
                    "delta": None,
                    "note": "完全匹配。" if same else f"合同{label}与承诺不一致，请确认是否被调岗/变更地点。",
                }
            )

    # 2. 合同期限类型/月数与试用期
    term_type_label = {
        "fixed": "固定期限",
        "open_ended": "无固定期限",
        "task_based": "以完成一定工作任务为期限",
        "probation_only": "仅签试用期合同（涉嫌违法）",
    }

    def _fmt_term(tt: Optional[str], tm: Optional[float]) -> str:
        if tt == "open_ended":
            return "无固定期限"
        if tt == "task_based":
            return "以完成一定工作任务为期限"
        if tt == "probation_only":
            return "单独试用期合同"
        if tm is not None:
            return f"固定期限 {tm:g} 个月"
        if tt is not None:
            return term_type_label.get(tt, tt)
        return "未提及"

    p_term_type, src_term_type = _pick_promised(
        "contract_term_type", offer, promises, conflicts, "合同期限类型"
    )
    p_term, src_term = _pick_promised(
        "contract_term_months", offer, promises, conflicts, "合同期限"
    )
    c_term_type = contract.get("contract_term_type")
    c_term = contract.get("contract_term_months")
    eff_term_src = src_term if src_term != "未提及" else src_term_type

    if p_term_type is not None or p_term is not None or c_term_type is not None or c_term is not None:
        if c_term_type == "probation_only" and p_term_type != "probation_only":
            t_status, t_note = "缩水", "正式协议降级为单独试用期合同，涉嫌违反《劳动合同法》第19条第4款！"
        elif p_term_type != "open_ended" and c_term_type == "open_ended":
            t_status, t_note = "优于承诺", "正式合同升级为无固定期限劳动合同，稳定性优于原承诺。"
        elif p_term_type == "open_ended" and c_term_type != "open_ended":
            if c_term_type is None and c_term is None:
                t_status, t_note = "遗漏", "原承诺无固定期限劳动合同，但正式协议未写明合同期限。"
            else:
                t_status, t_note = "缩水", f"原承诺无固定期限劳动合同，正式协议降级为 {_fmt_term(c_term_type, c_term)}。"
        elif p_term_type == "open_ended" and c_term_type == "open_ended":
            t_status, t_note = "一致", "双方均约定无固定期限劳动合同。"
        elif p_term_type == "task_based" and c_term_type == "task_based":
            t_status, t_note = "一致", "双方均约定以完成一定工作任务为期限的劳动合同（依法不得约定试用期）。"
        elif p_term_type == "probation_only" and c_term_type == "probation_only":
            t_status, t_note = "一致", "双方均仅约定试用期（涉嫌违反《劳动合同法》第19条第4款）。"
        elif p_term_type != c_term_type and p_term_type is not None and c_term_type is not None:
            t_status, t_note = (
                "模糊化",
                f"合同期限类型由 {term_type_label.get(p_term_type, p_term_type)} 变为 {term_type_label.get(c_term_type, c_term_type)}，请核实对应法定试用期上限。",
            )
        elif (p_term_type is not None or p_term is not None) and (c_term_type is None and c_term is None):
            t_status, t_note = "遗漏", "合同未明确期限。"
        elif p_term is not None and c_term is None:
            t_status, t_note = "模糊化", "合同仅写明了期限类型，未明确具体合同期限月数。"
        elif (p_term_type is None and p_term is None) and (c_term_type is not None or c_term is not None):
            t_status, t_note = (
                "待核实",
                "Offer 未注明合同期限，合同写入了该期限，请核实对应试用期上限是否合规。",
            )
        elif p_term is None and c_term is not None:
            t_status, t_note = (
                "待核实",
                "Offer 未注明具体期限月数，合同写入了该期限，请核实对应试用期上限是否合规。",
            )
        elif p_term is not None and c_term is not None:
            same = abs(p_term - c_term) < 1e-6
            t_status = "一致" if same else ("缩水" if c_term < p_term else "优于承诺")
            t_note = (
                "一致。"
                if same
                else f"合同期限由 {p_term:g} 个月变为 {c_term:g} 个月（注意同步复核法定试用期上限是否随之降低）。"
            )
        elif p_term_type == c_term_type and p_term is None and c_term is None:
            t_status, t_note = "一致", "双方约定的合同期限类型一致（均未写明具体月数）。"
        else:
            t_status, t_note = "待核实", "请核实双方约定的合同期限类型与月数。"

        rows.append(
            {
                "field": "contract_term_months",
                "label": "合同期限",
                "source": eff_term_src if (p_term_type is not None or p_term is not None) else "合同新增",
                "promised_display": _fmt_term(p_term_type, p_term),
                "contract_display": _fmt_term(c_term_type, c_term) if (c_term_type is not None or c_term is not None) else "未写入（遗漏）",
                "status": t_status,
                "delta": round(c_term - p_term, 2) if (p_term is not None and c_term is not None) else None,
                "note": t_note,
            }
        )

    p_prob_m, src_prob_m = _pick_promised(
        "probation_months", offer, promises, conflicts, "试用期时长"
    )
    r = _diff_numeric(
        field="probation_months",
        label="试用期时长",
        promised_val=p_prob_m,
        source=src_prob_m,
        contract_val=contract.get("probation_months"),
        higher_is_better=False,
        formatter=lambda x: _fmt_months(x),
        diff_formatter=lambda d: f"{d:+g} 个月",
        treat_contract_added_as_shrink=True,
    )
    if r:
        rows.append(r)

    _, o_prob_ratio, _ = resolve_probation_pay(offer)
    _, pr_prob_ratio, _ = resolve_probation_pay(promises) if promises else (None, None, False)
    _, c_prob_ratio, _ = resolve_probation_pay(contract)
    if o_prob_ratio is not None and pr_prob_ratio is not None:
        if abs(o_prob_ratio - pr_prob_ratio) > 0.005:
            conflicts.append(
                f"【承诺内部冲突】试用期工资比例：Offer 书面为 {o_prob_ratio * 100:.1f}%，"
                f"但 HR 口头/微信记录为 {pr_prob_ratio * 100:.1f}%（已优先以 Offer 书面为准）。"
            )
        p_ratio, src_ratio = o_prob_ratio, "Offer 书面"
    elif o_prob_ratio is not None:
        p_ratio, src_ratio = o_prob_ratio, "Offer 书面"
    elif pr_prob_ratio is not None:
        p_ratio, src_ratio = pr_prob_ratio, "HR 口头/微信"
    else:
        p_ratio, src_ratio = None, "未提及"
    r = _diff_numeric(
        field="probation_salary_ratio",
        label="试用期工资比例",
        promised_val=p_ratio,
        source=src_ratio,
        contract_val=c_prob_ratio,
        higher_is_better=True,
        formatter=_fmt_pct,
        diff_formatter=lambda d: f"{d * 100:+.1f} 个百分点",
        contract_added_risk_note=(
            f"Offer 未注明试用期打折，合同按 {c_prob_ratio * 100:.1f}% 发放，请确认首年折损额及是否合法。"
            if (p_ratio is None and c_prob_ratio is not None and c_prob_ratio < 0.999)
            else None
        ),
    )
    if r:
        rows.append(r)

    # 3. 薪资总额 + 底薪/绩效结构拆分检测
    p_base, src_base = _pick_promised(
        "base_monthly_salary", offer, promises, conflicts, "转正税前月薪"
    )
    r = _diff_numeric(
        field="base_monthly_salary",
        label="转正税前月薪",
        promised_val=p_base,
        source=src_base,
        contract_val=contract.get("base_monthly_salary"),
        higher_is_better=True,
        formatter=lambda x: _fmt_money(x, suffix=" 元/月"),
        diff_formatter=lambda d: f"{d:+,.0f} 元/月",
    )
    if r:
        rows.append(r)

    c_base = contract.get("base_monthly_salary")
    c_fixed = _resolve_fixed_base(contract)
    c_perf = contract.get("performance_monthly_salary")
    o_base = offer.get("base_monthly_salary")
    o_fixed_explicit = _resolve_fixed_base(offer)
    o_fixed = o_fixed_explicit if o_fixed_explicit is not None else o_base
    if c_base is not None and c_base > 0 and c_fixed is not None:
        c_fixed_ratio = c_fixed / c_base
        o_fixed_ratio = (
            (o_fixed / o_base) if (o_base is not None and o_base > 0 and o_fixed is not None) else 1.0
        )
        if c_fixed < c_base - 1.0 and c_fixed_ratio < o_fixed_ratio - 0.05:
            rows.append(
                {
                    "field": "salary_structure_split",
                    "label": "月薪结构（固定底薪占比）",
                    "source": "Offer 书面",
                    "promised_display": f"固定底薪占比 {o_fixed_ratio * 100:.0f}%（未拆分高额绩效）"
                    if o_fixed_ratio >= 0.99
                    else f"固定底薪 {_fmt_money(o_fixed)}（占比 {o_fixed_ratio * 100:.0f}%）",
                    "contract_display": f"拆为固定底薪 {_fmt_money(c_fixed)} + 绩效 {_fmt_money(c_perf if c_perf is not None else (c_base - c_fixed))}（底薪仅占 {c_fixed_ratio * 100:.0f}%）",
                    "status": "模糊化",
                    "delta": round(c_fixed - (o_fixed if o_fixed is not None else c_base), 2),
                    "note": "合同将月薪拆分为低底薪 + 高月度绩效，实质上把固定薪资模糊化为浮动考核收入，可能压低加班费/社保基数并增加绩效扣薪风险。",
                }
            )
        elif o_fixed_explicit is not None and c_fixed_ratio > o_fixed_ratio + 0.05:
            rows.append(
                {
                    "field": "salary_structure_split",
                    "label": "月薪结构（固定底薪占比）",
                    "source": "Offer 书面",
                    "promised_display": f"固定底薪 {_fmt_money(o_fixed)}（占比 {o_fixed_ratio * 100:.0f}%）",
                    "contract_display": f"固定底薪 {_fmt_money(c_fixed)}（占比 {c_fixed_ratio * 100:.0f}%）",
                    "status": "优于承诺",
                    "delta": round(c_fixed - o_fixed, 2) if o_fixed is not None else None,
                    "note": "正式合同固定底薪占比高于 Offer 原约定（若仍低于 70% 建议继续关注绩效考核细则）。",
                }
            )

    p_pf, src_pf = _pick_promised(
        "performance_guaranteed_floor", offer, promises, conflicts, "月度绩效书面保底额"
    )
    r_pf = _diff_numeric(
        field="performance_guaranteed_floor",
        label="月度绩效书面保底额",
        promised_val=p_pf,
        source=src_pf,
        contract_val=contract.get("performance_guaranteed_floor"),
        higher_is_better=True,
        formatter=lambda x: _fmt_money(x, suffix=" 元/月"),
        diff_formatter=lambda d: f"{d:+,.0f} 元/月",
    )
    if r_pf:
        rows.append(r_pf)

    # 4. 保底发薪月数与年终奖保障口径
    p_gm, src_gm = _pick_promised(
        "guaranteed_months", offer, promises, conflicts, "书面保底发薪月数"
    )
    r = _diff_numeric(
        field="guaranteed_months",
        label="书面保底发薪月数",
        promised_val=p_gm,
        source=src_gm,
        contract_val=contract.get("guaranteed_months"),
        higher_is_better=True,
        formatter=lambda x: f"{x:g} 薪",
        diff_formatter=lambda d: f"{d:+g} 个月",
    )
    if r:
        rows.append(r)

    p_bwg, src_bwg = _pick_promised(
        "bonus_written_guaranteed", offer, promises, conflicts, "年终奖/额外月薪保障口径"
    )
    c_bwg = contract.get("bonus_written_guaranteed")
    p_tb, src_tb = _pick_promised(
        "target_bonus_months", offer, promises, conflicts, "目标浮动年终月数"
    )
    c_tb = contract.get("target_bonus_months")

    promised_guaranteed_extra = (p_bwg is True) or (p_gm is not None and p_gm > 12)
    contract_blurred_bonus = (c_bwg is False) and (
        (promised_guaranteed_extra and (contract.get("guaranteed_months") or 0) < (p_gm or 12))
        or (p_bwg is True)
    )
    if contract_blurred_bonus:
        rows.append(
            {
                "field": "bonus_written_guaranteed",
                "label": "额外月薪/年终奖保障口径",
                "source": src_bwg if p_bwg is not None else src_gm,
                "promised_display": "书面保底发放（不与绩效挂钩）",
                "contract_display": "视公司经营及个人绩效酌情发放（不保底）",
                "status": "模糊化",
                "delta": None,
                "note": "原本保底的额外月薪/年终奖在合同中被弱化为‘视绩效酌情发放’，公司届时可少发或不发。",
            }
        )
    if p_tb is not None or c_tb is not None:
        r = _diff_numeric(
            field="target_bonus_months",
            label="目标浮动年终奖月数",
            promised_val=p_tb,
            source=src_tb,
            contract_val=c_tb,
            higher_is_better=True,
            formatter=lambda x: _fmt_months(x),
            diff_formatter=lambda d: f"{d:+g} 个月",
        )
        if r:
            rows.append(r)

    # 5. 签字费、固定补贴、公积金基数与比例；只有明确城市+年度+官方来源匹配时才认定已触及上限。
    c_hf_base = contract.get("housing_fund_base")
    c_hf_rate = contract.get("housing_fund_rate")
    c_hf_cap_info = lookup_housing_fund_cap(contract.get("city"), contract.get("housing_fund_policy_year"))
    c_hf_cap = c_hf_cap_info[1] if c_hf_cap_info else None
    c_hf_cap_reached = bool(c_hf_cap is not None and c_base and c_base > c_hf_cap and c_hf_base is not None and c_hf_base >= c_hf_cap - 0.01)
    low_hf_base_note = (
        f"合同公积金基数 {c_hf_base:,.0f} 元低于名义月薪 {c_base:,.0f} 元的 85%；当前未能确认已达到 {contract.get('city') or '未知城市'} {contract.get('housing_fund_policy_year') or '未知年度'} 官方上限，请核实基数计算期间和当地公积金中心通知。"
        if (c_hf_base is not None and c_base and c_hf_base < c_base * 0.85 and not c_hf_cap_reached)
        else None
    )
    low_hf_rate_note = (
        f"Offer 未注明公积金比例，合同仅按法定底线 {c_hf_rate * 100:.1f}% 缴存（非高比例），请核实是否符合预期。"
        if (c_hf_rate is not None and c_hf_rate <= 0.05 + 1e-6)
        else None
    )

    for field, label, fmt, dfmt, added_risk in (
        ("sign_on_bonus", "一次性签字费", lambda x: _fmt_money(x), lambda d: f"{d:+,.0f} 元", None),
        (
            "monthly_allowances",
            "固定月度补贴（房补/餐补等）",
            lambda x: _fmt_money(x, suffix=" 元/月"),
            lambda d: f"{d:+,.0f} 元/月",
            None,
        ),
        (
            "housing_fund_base",
            "公积金缴存基数",
            lambda x: _fmt_money(x),
            lambda d: f"{d:+,.0f} 元",
            low_hf_base_note,
        ),
        (
            "housing_fund_rate",
            "公积金单边比例",
            _fmt_pct,
            lambda d: f"{d * 100:+.1f} 个百分点",
            low_hf_rate_note,
        ),
        (
            "housing_fund_employee_rate",
            "公积金个人缴存比例",
            _fmt_pct,
            lambda d: f"{d * 100:+.1f} 个百分点",
            None,
        ),
    ):
        p_val, src = _pick_promised(field, offer, promises, conflicts, label)
        r = _diff_numeric(
            field=field,
            label=label,
            promised_val=p_val,
            source=src,
            contract_val=contract.get(field),
            higher_is_better=True,
            formatter=fmt,
            diff_formatter=dfmt,
            contract_added_risk_note=added_risk,
        )
        if r:
            if field == "housing_fund_base" and contract.get("housing_fund_base") is not None:
                if p_val is None:
                    r["status"] = "待核实"
                    r["note"] = low_hf_base_note or (
                        f"Offer 未明确公积金基数；合同写入 {contract.get('housing_fund_base'):,.0f} 元/月。"
                        "请核对缴存工资口径、适用年度及当地官方上下限，不能仅凭合同新增数值判定缩水。"
                    )
                elif c_hf_cap_reached:
                    r["status"] = "待核实"
                    r["note"] = (
                        f"合同基数已达到可核验的 {c_hf_cap_info[0]} {contract.get('housing_fund_policy_year')} 年度上限 "
                        f"{c_hf_cap:,.0f} 元/月；请核验工资口径及适用期间后再判断是否缩水。"
                    )
            rows.append(r)

    # 6. 考研/考公解约免责
    p_waiver, src_waiver = _pick_promised(
        "grad_school_civil_service_waiver", offer, promises, conflicts, "考研/考公解约免责"
    )
    c_waiver = contract.get("grad_school_civil_service_waiver")
    if p_waiver is not None or c_waiver is not None:
        if p_waiver is not None and c_waiver is None:
            note = (
                "HR 口头/微信承诺的考研/考公免责未写入正式协议，一旦解约极易被要求赔付违约金，务必补签书面免责条款！"
                if src_waiver == "HR 口头/微信"
                else "Offer 承诺的考研/考公免责未写入正式协议，请要求补充。"
            )
            rows.append(
                {
                    "field": "grad_school_civil_service_waiver",
                    "label": "考研/考公解约免责",
                    "source": src_waiver,
                    "promised_display": WAIVER_LABEL[p_waiver],
                    "contract_display": "未写入（遗漏）",
                    "status": "遗漏",
                    "delta": None,
                    "note": note,
                }
            )
        elif p_waiver is None and c_waiver is not None:
            rows.append(
                {
                    "field": "grad_school_civil_service_waiver",
                    "label": "考研/考公解约免责",
                    "source": "合同新增",
                    "promised_display": "未提及",
                    "contract_display": WAIVER_LABEL[c_waiver],
                    "status": "缩水" if c_waiver == "none" else "待核实",
                    "delta": None,
                    "note": "Offer 未提免责，合同明确约定升学/考公不免违约金，请务必评估违约成本。"
                    if c_waiver == "none"
                    else "合同补充了该项免责口径，请核对具体证明材料与截止时间。",
                }
            )
        elif p_waiver is not None and c_waiver is not None:
            if p_waiver == c_waiver:
                status = "一致"
                note = "免责口径一致。"
            elif p_waiver == "free" and c_waiver == "conditional":
                status = "模糊化"
                note = "从无条件免责缩窄为附条件免责，请仔细核对提交证明的时间截止线。"
            elif WAIVER_RANK[c_waiver] < WAIVER_RANK[p_waiver]:
                status = "缩水"
                note = "协议推翻了此前承诺的考研/考公免责，需立即与 HR 交涉。"
            else:
                status = "优于承诺"
                note = "协议免责条件比此前承诺更友好。"
            rows.append(
                {
                    "field": "grad_school_civil_service_waiver",
                    "label": "考研/考公解约免责",
                    "source": src_waiver,
                    "promised_display": WAIVER_LABEL[p_waiver],
                    "contract_display": WAIVER_LABEL[c_waiver],
                    "status": status,
                    "delta": None,
                    "note": note,
                }
            )

    # 7. 违约金（越低越好；合同凭空新增违约金判缩水）
    p_dmg, src_dmg = _pick_promised(
        "liquidated_damages_amount", offer, promises, conflicts, "离职/解约违约金"
    )
    r = _diff_numeric(
        field="liquidated_damages_amount",
        label="离职/解约违约金",
        promised_val=p_dmg,
        source=src_dmg,
        contract_val=contract.get("liquidated_damages_amount"),
        higher_is_better=False,
        formatter=lambda x: _fmt_money(x),
        diff_formatter=lambda d: f"{d:+,.0f} 元",
        treat_contract_added_as_shrink=True,
    )
    if r:
        rows.append(r)

    # 8. 竞业限制条款比对（捕获“Offer 未提竞业，合同暗塞竞业”或竞业期限/补偿缩水）
    def _fmt_nc(nc: Optional[Dict[str, Any]]) -> str:
        if not isinstance(nc, dict) or nc.get("exists") is None:
            return "未提及"
        if nc.get("exists") is False:
            return "无竞业限制"
        m = nc.get("months")
        m_str = f"{m:g} 个月" if m is not None else "期限未注明"
        has_comp = nc.get("has_monthly_compensation")
        comp_ratio = nc.get("compensation_ratio")
        if has_comp is False:
            comp_str = "无月度补偿"
        elif comp_ratio is not None:
            comp_str = f"月补偿 {comp_ratio * 100:.0f}%"
        elif has_comp is True:
            comp_str = "有月度补偿"
        else:
            comp_str = "补偿标准未注明"
        extras: List[str] = []
        if nc.get("scope_unreasonably_broad") is True:
            extras.append("范围偏宽")
        elif nc.get("scope_unreasonably_broad") is False:
            extras.append("范围合理")
        if nc.get("has_confidential_access") is True:
            extras.append("涉及商业秘密")
        elif nc.get("has_confidential_access") is False:
            extras.append("不接触商业秘密")
        extra_str = f"，{'，'.join(extras)}" if extras else ""
        return f"有竞业（{m_str}，{comp_str}{extra_str}）"

    o_nc = offer.get("non_compete_clause")
    pr_nc = promises.get("non_compete_clause") if promises else None
    c_nc = contract.get("non_compete_clause")
    if isinstance(o_nc, dict) and o_nc.get("exists") is not None:
        p_nc, src_nc = o_nc, "Offer 书面"
        if isinstance(pr_nc, dict) and pr_nc.get("exists") is not None and pr_nc.get("exists") != o_nc.get("exists"):
            conflicts.append(
                f"【承诺内部冲突】竞业限制：Offer 书面为 {_fmt_nc(o_nc)}，但 HR 口头/微信记录为 {_fmt_nc(pr_nc)}（已优先以 Offer 书面为准）。"
            )
    elif isinstance(pr_nc, dict) and pr_nc.get("exists") is not None:
        p_nc, src_nc = pr_nc, "HR 口头/微信"
    else:
        p_nc, src_nc = None, "未提及"

    p_nc_exists = p_nc.get("exists") if isinstance(p_nc, dict) else None
    c_nc_exists = c_nc.get("exists") if isinstance(c_nc, dict) else None
    if p_nc_exists is not None or c_nc_exists is not None:
        eff_nc_src = src_nc
        if p_nc_exists in (None, False) and c_nc_exists is True:
            nc_status = "缩水"
            if p_nc_exists is None:
                eff_nc_src = "合同新增"
            nc_note = (
                "Offer/承诺未提及或明确无竞业限制，但正式合同新增了竞业限制条款！"
                "请核实岗位是否实际接触商业秘密及补偿/名单边界（参考 2025《司法解释（二）》第13条）。"
            )
        elif p_nc_exists is True and c_nc_exists is False:
            nc_status = "优于承诺"
            nc_note = "正式合同取消了原先提及的竞业限制要求，对员工更有利。"
        elif p_nc_exists is False and c_nc_exists is False:
            nc_status = "一致"
            nc_note = "双方均明确不设立竞业限制。"
        elif p_nc_exists is True and c_nc_exists is None:
            nc_status = "遗漏"
            nc_note = "Offer 提及竞业限制但本合同未写明，须确认是否另有单独签署的《竞业限制协议》。"
        elif p_nc_exists is None and c_nc_exists is False:
            nc_status = "一致"
            eff_nc_src = "合同新增"
            nc_note = "合同明确不设立竞业限制。"
        elif p_nc_exists is False and c_nc_exists is None:
            nc_status = "一致"
            nc_note = "Offer 明确无竞业限制且正式合同未约定竞业限制条款（入职签署附件时仍须留意是否另附独立竞业协议）。"
        else:
            # 双方均 exists=True，全面对比期限、补偿有无、0% 归零、补偿比例、竞业范围合理性及保密接触属性
            pm, cm = p_nc.get("months"), c_nc.get("months")
            pcomp, ccomp = p_nc.get("has_monthly_compensation"), c_nc.get("has_monthly_compensation")
            pratio, cratio = p_nc.get("compensation_ratio"), c_nc.get("compensation_ratio")
            pbroad, cbroad = p_nc.get("scope_unreasonably_broad"), c_nc.get("scope_unreasonably_broad")
            pacc, cacc = p_nc.get("has_confidential_access"), c_nc.get("has_confidential_access")
            p_is_no_comp = (pcomp is False) or (pratio is not None and pratio <= 1e-6)
            p_has_any_comp = not p_is_no_comp and ((pcomp is True) or (pratio is not None and pratio > 1e-6))
            p_no_comp_specified = (pcomp is None) and (pratio is None)
            c_is_no_comp = (ccomp is False) or (cratio is not None and cratio <= 1e-6)
            c_has_pos_comp = not c_is_no_comp and ((ccomp is True) or (cratio is not None and cratio > 1e-6))
            c_no_comp_specified = (ccomp is None) and (cratio is None)
            c_dropped_ratio = (pratio is not None and pratio > 1e-6) and (cratio is None) and not c_is_no_comp
            if (
                (pm is not None and cm is not None and cm > pm)
                or (not p_is_no_comp and c_is_no_comp)
                or (pratio is not None and cratio is not None and cratio < pratio - 1e-6)
                or (pbroad is not True and cbroad is True)
            ):
                nc_status = "缩水"
                nc_note = "正式合同竞业期限变长、明确无月度经济补偿（或0%）、下调了补偿比例，或将竞业范围扩大至明显超出合理比例。"
            elif (
                (p_has_any_comp and c_no_comp_specified)
                or c_dropped_ratio
                or (pm is not None and cm is None)
                or (pbroad is False and cbroad is None)
            ):
                nc_status = "模糊化"
                nc_note = "Offer/承诺写明了竞业期限、月度经济补偿标准或合理范围边界，但正式合同未写明对应细则。"
            elif (
                (pm is not None and cm is not None and cm < pm and not c_is_no_comp)
                or (pratio is not None and cratio is not None and cratio > pratio + 1e-6)
                or (p_is_no_comp and c_has_pos_comp)
                or (pbroad is True and cbroad is False)
            ):
                nc_status = "优于承诺"
                nc_note = "正式合同竞业期限缩短、月度经济补偿标准提升，或竞业范围收缩至合理区间。"
            elif (
                (pm is None and cm is not None)
                or (pm is not None and cm is not None and cm < pm and c_is_no_comp)
                or (p_no_comp_specified and c_has_pos_comp)
                or (p_is_no_comp and c_no_comp_specified)
                or (pratio is None and cratio is not None and not c_is_no_comp)
                or (pbroad is None and cbroad is False)
                or (pbroad is True and cbroad is None)
                or (pacc != cacc)
            ):
                nc_status = "待核实"
                nc_note = "正式合同补充或变更了竞业期限、补偿比例、范围或保密接触属性口径，请结合 2025《司法解释（二）》第13条核实是否符合预期。"
            else:
                nc_status = "一致"
                nc_note = "竞业核心约定一致（请仍结合法条核查补偿标准与范围）。"
            if nc_status != "待核实":
                if pacc != cacc:
                    nc_note += "（注：接触商业秘密属性口径较承诺侧发生变化，请结合 2025《司法解释（二）》第13条单独核实。）"
                if nc_status == "优于承诺" and pbroad is True and cbroad is None:
                    nc_note += "（注：合同未明示竞业范围合理性边界，请确认原偏宽范围已实质缩窄。）"
        rows.append(
            {
                "field": "non_compete_clause",
                "label": "竞业限制条款",
                "source": eff_nc_src,
                "promised_display": _fmt_nc(p_nc),
                "contract_display": _fmt_nc(c_nc),
                "status": nc_status,
                "delta": None,
                "note": nc_note,
            }
        )

    # 9. 估算周工时
    p_hrs, src_hrs = _pick_promised(
        "weekly_work_hours_est", offer, promises, conflicts, "工作制/周工时承诺"
    )
    r = _diff_numeric(
        field="weekly_work_hours_est",
        label="工作制/周工时",
        promised_val=p_hrs,
        source=src_hrs,
        contract_val=contract.get("weekly_work_hours_est"),
        higher_is_better=False,
        formatter=lambda x: f"{x:g} 小时/周",
        diff_formatter=lambda d: f"{d:+g} 小时/周",
    )
    if r:
        rows.append(r)

    status_counts = {
        s: sum(1 for row in rows if row["status"] == s)
        for s in ("缩水", "遗漏", "模糊化", "待核实", "一致", "优于承诺")
    }

    badge = {
        "缩水": "🔴 缩水",
        "遗漏": "🟠 遗漏",
        "模糊化": "🟡 模糊化",
        "待核实": "🔵 合同新增（待核实）",
        "一致": "✅ 一致",
        "优于承诺": "🟢 优于承诺",
    }

    md_lines = [
        f"> {DISCLAIMER}",
        "",
        f"### Offer / 承诺与正式协议交叉比对矩阵（{_clean_md_inline(contract.get('company_name') or offer.get('company_name') or '目标公司')}）",
        (
            f"- **差异总览**：🔴 缩水 `{status_counts['缩水']}` 项 | 🟠 遗漏 `{status_counts['遗漏']}` 项 | "
            f"🟡 模糊化 `{status_counts['模糊化']}` 项 | 🔵 合同新增待核实 `{status_counts['待核实']}` 项 | "
            f"✅ 一致 `{status_counts['一致']}` 项 | 🟢 优于承诺 `{status_counts['优于承诺']}` 项"
        ),
    ]
    if conflicts:
        md_lines.append("")
        for c in conflicts:
            md_lines.append(f"- ⚠️ {_clean_md_inline(c)}")

    if expand_consistent:
        table_rows = rows
        consistent_rows: List[Dict[str, Any]] = []
    else:
        table_rows = [row for row in rows if row["status"] != "一致"]
        consistent_rows = [row for row in rows if row["status"] == "一致"]

    if table_rows:
        md_lines.extend(
            [
                "",
                "| 比对维度 | 承诺来源 | Offer / HR 承诺 | 正式协议 / 合同 | 判定状态 | 风险说明 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for row in table_rows:
            md_lines.append(
                f"| {_esc_md(row['label'])} | {_esc_md(row['source'])} | {_esc_md(row['promised_display'])} | "
                f"{_esc_md(row['contract_display'])} | {_esc_md(badge.get(row['status'], row['status']))} | {_esc_md(row['note'])} |"
            )
    elif consistent_rows:
        md_lines.extend(["", "- ✅ 所有可比对维度均一致，未检出缩水、遗漏或模糊化项。"])

    if consistent_rows:
        consistent_items: List[str] = []
        for row in consistent_rows:
            val_disp = (
                row["contract_display"]
                if row["contract_display"] != "未提及"
                else row["promised_display"]
            )
            consistent_items.append(
                f"{_clean_md_inline(row['label'])}（{_clean_md_inline(val_disp)}）"
            )
        md_lines.extend(
            [
                "",
                f"- **已核对一致项（{len(consistent_rows)} 项，表内已折叠）**：{'、'.join(consistent_items)}",
            ]
        )

    return {
        "mode": "diff",
        "disclaimer": DISCLAIMER,
        "company_name": contract.get("company_name") or offer.get("company_name"),
        "has_hr_promises": promises is not None,
        "promise_conflicts": conflicts,
        "status_counts": status_counts,
        "diff_rows": rows,
        "markdown_table": "\n".join(md_lines),
    }


# ==============================================================================
# 模式 B：--mode compare（多 Offer 双口径真实待遇核算与横向对比）
# ==============================================================================

def _compute_single_offer_metrics(doc: Dict[str, Any], idx: int) -> Dict[str, Any]:
    name = doc.get("company_name") or f"Offer #{idx}"
    role = doc.get("role") or "未注明岗位"
    city = doc.get("city") or "未注明"
    base = doc.get("base_monthly_salary")
    gm = doc.get("guaranteed_months")
    tb = doc.get("target_bonus_months")
    sign_on = doc.get("sign_on_bonus")
    allowances = doc.get("monthly_allowances")
    prob_months = doc.get("probation_months")
    hf_base = doc.get("housing_fund_base")
    hf_rate = doc.get("housing_fund_rate")
    hours = doc.get("weekly_work_hours_est")

    missing_items: List[str] = []
    warnings: List[str] = []

    if base is None:
        missing_items.append("转正税前月薪（base_monthly_salary）")
    if gm is None:
        missing_items.append("书面保底发薪月数（guaranteed_months）")
    if allowances is None:
        missing_items.append("固定月度现金补贴（房补/餐补/交通补）")
    if sign_on is None:
        missing_items.append("是否有一次性签字费/安家费（及离职退还条件）")
    if tb is None:
        missing_items.append("目标浮动年终奖月数与考核口径")

    # 1. 试用期首年现金折损（按不超过 min(gm, 12) 个月封顶，避免极小 gm 出现负数现金）
    eff_prob_sal, eff_prob_ratio, discounted_on_fixed = resolve_probation_pay(doc)
    probation_loss: Optional[float] = None
    if prob_months == 0:
        probation_loss = 0.0
    elif prob_months is None:
        missing_items.append("试用期时长及试用期薪资比例")
    elif base is not None and eff_prob_sal is not None:
        cap_m = (
            min(float(prob_months), float(gm), 12.0)
            if gm is not None
            else min(float(prob_months), 12.0)
        )
        probation_loss = round(max(0.0, (base - eff_prob_sal) * cap_m), 2)
    else:
        missing_items.append("试用期薪资比例/金额")

    if discounted_on_fixed:
        warnings.append("试用期疑似按拆分后的低固定底薪打折")
    fixed_base = _resolve_fixed_base(doc)
    if base and fixed_base is not None and fixed_base / base < 0.7:
        warnings.append(
            f"月薪拆分风险（固定底薪 {fixed_base:,.0f} 元仅占 {fixed_base / base * 100:.0f}%）"
        )

    # 2. 公积金核算（严格区分：公司单边净增值 vs 双边入账参考；支持单位/个人非对称比例；且与现行条例第十七条一致：首年 11 个月，次年稳态 12 个月）
    # 关键风控：若原文未明确缴存基数（hf_base is None 且 hf_rate > 0），绝不直接按全额月薪混入正式综合排名，
    # 而是保持正式值为 None 并排除出综合排名，仅单独输出按全额月薪估算的参考情景供决策参考。
    hf_emp_rate_raw = doc.get("housing_fund_employee_rate")
    eff_employee_rate = hf_emp_rate_raw if hf_emp_rate_raw is not None else hf_rate
    hf_policy_year = doc.get("housing_fund_policy_year")
    hf_cap_info = lookup_housing_fund_cap(doc.get("city"), hf_policy_year)
    hf_cap_check: Optional[Dict[str, Any]] = None
    hf_employer_first_year: Optional[float] = None
    hf_employer_annual: Optional[float] = None
    hf_employee_annual: Optional[float] = None
    hf_both_sides_annual: Optional[float] = None
    hf_est_first_year: Optional[float] = None
    hf_est_annual: Optional[float] = None
    hf_est_both_annual: Optional[float] = None
    hf_estimated = False
    if hf_rate is None:
        missing_items.append("住房公积金缴存基数与单边比例（如 5%~12%）")
    elif hf_rate == 0:
        hf_employer_first_year = 0.0
        hf_employer_annual = 0.0
        if hf_emp_rate_raw is not None and hf_emp_rate_raw > 0:
            if hf_base is not None:
                hf_employee_annual = round(hf_base * hf_emp_rate_raw * 12.0, 2)
                hf_both_sides_annual = round(hf_employer_annual + hf_employee_annual, 2)
            else:
                hf_employee_annual = None
                hf_both_sides_annual = None
                missing_items.append(
                    "住房公积金实际缴存基数（个人缴存比例 > 0% 但未写明基数，无法核算双边年入账额）"
                )
        else:
            hf_employee_annual = 0.0
            hf_both_sides_annual = 0.0
    elif hf_base is not None:
        hf_employer_first_year = round(hf_base * hf_rate * 11.0, 2)
        hf_employer_annual = round(hf_base * hf_rate * 12.0, 2)
        hf_employee_annual = round(hf_base * (eff_employee_rate or 0.0) * 12.0, 2)
        hf_both_sides_annual = round(hf_employer_annual + hf_employee_annual, 2)
        if hf_cap_info is not None:
            cap_city, cap_amount, cap_source = hf_cap_info
            if hf_base > cap_amount + 0.01:
                capped_fy = round(cap_amount * hf_rate * 11.0, 2)
                capped_ann = round(cap_amount * hf_rate * 12.0, 2)
                excess_ann = round(max(0.0, hf_employer_annual - capped_ann), 2)
                hf_cap_check = {
                    "status": "exceeds_official_cap",
                    "city": cap_city,
                    "policy_year": hf_policy_year,
                    "official_cap_base": cap_amount,
                    "official_source": cap_source,
                    "capped_employer_first_year": capped_fy,
                    "capped_employer_annual": capped_ann,
                    "overestimated_employer_annual": excess_ann,
                }
                warnings.append(
                    f"公积金缴存基数 {hf_base:,.0f} 元/月超过{cap_city} {hf_policy_year} 年度官方上限 {cap_amount:,.0f} 元/月（{cap_source}）；"
                    f"若无补充公积金，实际公司侧年净增值封顶约 {capped_ann:,.0f} 元（首年11月约 {capped_fy:,.0f} 元），"
                    f"按名义基数核算可能高估约 {excess_ann:,.0f} 元/年，请向 HR 核实封顶口径"
                )
            else:
                hf_cap_check = {
                    "status": "within_official_cap",
                    "city": cap_city,
                    "policy_year": hf_policy_year,
                    "official_cap_base": cap_amount,
                    "official_source": cap_source,
                }
    elif base is not None:
        hf_est_first_year = round(base * hf_rate * 11.0, 2)
        hf_est_annual = round(base * hf_rate * 12.0, 2)
        hf_est_both_annual = round(hf_est_annual + base * (eff_employee_rate or 0.0) * 12.0, 2)
        hf_estimated = True
        missing_items.append(
            "住房公积金实际缴存基数及签约城市年度封顶上限（未写明基数，已排除出正式综合排名，仅提供按全额月薪估算参考情景）"
        )
        if hf_cap_info is not None:
            cap_city, cap_amount, cap_source = hf_cap_info
            if base > cap_amount + 0.01:
                capped_fy = round(cap_amount * hf_rate * 11.0, 2)
                capped_ann = round(cap_amount * hf_rate * 12.0, 2)
                hf_cap_check = {
                    "status": "estimated_base_exceeds_official_cap",
                    "city": cap_city,
                    "policy_year": hf_policy_year,
                    "official_cap_base": cap_amount,
                    "official_source": cap_source,
                    "capped_employer_first_year": capped_fy,
                    "capped_employer_annual": capped_ann,
                    "overestimated_employer_annual": round(max(0.0, hf_est_annual - capped_ann), 2),
                }
                warnings.append(
                    f"名义月薪 {base:,.0f} 元/月超过{cap_city} {hf_policy_year} 年度公积金官方上限 {cap_amount:,.0f} 元/月（{cap_source}）；"
                    f"全额月薪估算参考情景可能高估公积金，按封顶基数估算公司侧年净增值上限约为 {capped_ann:,.0f} 元/年"
                )
            else:
                hf_cap_check = {
                    "status": "within_official_cap",
                    "city": cap_city,
                    "policy_year": hf_policy_year,
                    "official_cap_base": cap_amount,
                    "official_source": cap_source,
                }
    else:
        missing_items.append("住房公积金缴存基数")

    # 3. 稳态保底年现金（严格书面底薪保底 vs 绩效按1.0满发）/ 纸面预期总包 / 首年实际现金（含/不含条件性签字费）/ 综合价值 / 等效时薪
    perf_monthly = doc.get("performance_monthly_salary")
    perf_floor = doc.get("performance_guaranteed_floor")
    strict_guaranteed_monthly: Optional[float] = None
    floating_monthly_perf: float = 0.0
    if base is not None:
        if fixed_base is not None and fixed_base < base - 1e-6:
            strict_guaranteed_monthly = round(min(base, fixed_base + (perf_floor or 0.0)), 2)
            floating_monthly_perf = round(max(0.0, base - strict_guaranteed_monthly), 2)
        elif perf_monthly is not None and perf_monthly > 1e-6:
            inferred_fixed = max(0.0, base - perf_monthly)
            strict_guaranteed_monthly = round(min(base, inferred_fixed + (perf_floor or 0.0)), 2)
            floating_monthly_perf = round(max(0.0, base - strict_guaranteed_monthly), 2)
        else:
            strict_guaranteed_monthly = base
            floating_monthly_perf = 0.0

    steady_guaranteed_cash: Optional[float] = None
    strict_guaranteed_steady_cash: Optional[float] = None
    floating_annual_perf_cash: Optional[float] = None
    floating_first_year_perf_cash: Optional[float] = None
    paper_total_package: Optional[float] = None
    first_year_unconditional_cash: Optional[float] = None
    strict_first_year_unconditional_cash: Optional[float] = None
    first_year_guaranteed_cash: Optional[float] = None
    strict_guaranteed_first_year_cash: Optional[float] = None
    first_year_unconditional_comprehensive: Optional[float] = None
    strict_first_year_unconditional_comprehensive: Optional[float] = None
    first_year_comprehensive: Optional[float] = None
    strict_guaranteed_first_year_comprehensive: Optional[float] = None
    steady_comprehensive: Optional[float] = None
    strict_guaranteed_steady_comprehensive: Optional[float] = None
    steady_hourly_rate: Optional[float] = None
    strict_guaranteed_steady_hourly_rate: Optional[float] = None
    first_year_hourly_rate: Optional[float] = None
    strict_first_year_unconditional_hourly_rate: Optional[float] = None
    strict_guaranteed_first_year_hourly_rate: Optional[float] = None
    lower_bound_steady_hourly_cash_only: Optional[float] = None
    lower_bound_strict_steady_hourly_cash_only: Optional[float] = None

    # 严格区分稳态与首年缺失项：未提及一次性签字费不应给“次年稳态现金/稳态时薪”误打（*）
    has_partial_missing_steady_cash = allowances is None
    has_partial_missing_first_year_uncond = (allowances is None) or (probation_loss is None)
    has_partial_missing_first_year_cash = (
        (allowances is None) or (sign_on is None) or (probation_loss is None)
    )
    has_partial_missing_paper = (allowances is None) or (sign_on is None) or (tb is None)
    # 若核心项（公积金比例、基数、月薪或保底月数）缺失，不给出伪完整的综合价值，也不参与综合排名，防止排名颠倒！
    missing_core_for_ranking = (base is None) or (gm is None) or (hf_employer_annual is None)

    if base is not None and gm is not None:
        steady_guaranteed_cash = round(base * gm + (allowances or 0.0) * 12.0, 2)
        strict_monthly_eff = (
            strict_guaranteed_monthly if strict_guaranteed_monthly is not None else base
        )
        strict_guaranteed_steady_cash = round(
            strict_monthly_eff * gm + (allowances or 0.0) * 12.0,
            2,
        )
        floating_annual_perf_cash = round(floating_monthly_perf * gm, 2)
        paper_total_package = round(
            steady_guaranteed_cash + base * (tb or 0.0) + (sign_on or 0.0), 2
        )
        capped_months = (
            min(float(prob_months), float(gm), 12.0)
            if (prob_months is not None and prob_months > 0)
            else 0.0
        )
        full_prob_monthly = (
            min(base, float(eff_prob_sal))
            if (capped_months > 0.0 and eff_prob_sal is not None)
            else base
        )
        first_year_unconditional_cash = round(
            (
                base * gm
                if (capped_months <= 0.0 or full_prob_monthly == base)
                else base * (gm - capped_months) + full_prob_monthly * capped_months
            )
            + (allowances or 0.0) * 12.0,
            2,
        )
        first_year_guaranteed_cash = round(
            first_year_unconditional_cash + (sign_on or 0.0), 2
        )

        # 首年严格书面底薪保底现金（统一无分段单次舍入公式：无折损时直算 strict*gm 消除 1-ULP 浮点分裂，恒满足 strict <= full 且严格 0.00 容差单调不减）
        strict_prob_monthly = strict_monthly_eff
        if capped_months > 0.0:
            raw_prob_sal = doc.get("probation_monthly_salary")
            raw_prob_ratio = doc.get("probation_salary_ratio")
            if raw_prob_sal is not None:
                if raw_prob_ratio is not None:
                    strict_prob_monthly = min(
                        strict_monthly_eff,
                        float(raw_prob_sal),
                        round(strict_monthly_eff * float(raw_prob_ratio), 2),
                    )
                else:
                    strict_prob_monthly = min(strict_monthly_eff, float(raw_prob_sal))
            elif raw_prob_ratio is not None and float(raw_prob_ratio) < 1.0:
                strict_prob_monthly = round(strict_monthly_eff * float(raw_prob_ratio), 2)
        strict_first_year_unconditional_cash = round(
            (
                strict_monthly_eff * gm
                if (capped_months <= 0.0 or strict_prob_monthly == strict_monthly_eff)
                else strict_monthly_eff * (gm - capped_months) + strict_prob_monthly * capped_months
            )
            + (allowances or 0.0) * 12.0,
            2,
        )
        strict_guaranteed_first_year_cash = round(
            strict_first_year_unconditional_cash + (sign_on or 0.0), 2
        )
        floating_first_year_perf_cash = (
            0.0
            if floating_monthly_perf <= 0.0
            else round(max(0.0, first_year_guaranteed_cash - strict_guaranteed_first_year_cash), 2)
        )

        if hf_employer_annual is not None and hf_employer_first_year is not None:
            # 严谨财务口径：税前现金（已包含员工个人缴存部分）+ 公司单边额外缴存公积金（净增值）
            # 首年按《住房公积金管理条例》第十七条第二个月起缴（11个月）核算；次年稳态按 12 个月核算
            steady_comprehensive = round(steady_guaranteed_cash + hf_employer_annual, 2)
            strict_guaranteed_steady_comprehensive = round(
                strict_guaranteed_steady_cash + hf_employer_annual, 2
            )
            first_year_unconditional_comprehensive = round(
                first_year_unconditional_cash + hf_employer_first_year, 2
            )
            strict_first_year_unconditional_comprehensive = round(
                strict_first_year_unconditional_cash + hf_employer_first_year, 2
            )
            first_year_comprehensive = round(first_year_guaranteed_cash + hf_employer_first_year, 2)
            strict_guaranteed_first_year_comprehensive = round(
                strict_guaranteed_first_year_cash + hf_employer_first_year, 2
            )
            if hours is not None and hours > 0:
                steady_hourly_rate = round(steady_comprehensive / (hours * 50.0), 2)
                strict_guaranteed_steady_hourly_rate = round(
                    strict_guaranteed_steady_comprehensive / (hours * 50.0), 2
                )
                first_year_hourly_rate = round(first_year_comprehensive / (hours * 50.0), 2)
                strict_first_year_unconditional_hourly_rate = round(
                    strict_first_year_unconditional_comprehensive / (hours * 50.0), 2
                )
                strict_guaranteed_first_year_hourly_rate = round(
                    strict_guaranteed_first_year_comprehensive / (hours * 50.0), 2
                )
        elif hours is not None and hours > 0:
            lower_bound_steady_hourly_cash_only = round(steady_guaranteed_cash / (hours * 50.0), 2)
            lower_bound_strict_steady_hourly_cash_only = round(
                strict_guaranteed_steady_cash / (hours * 50.0), 2
            )

        if hours is None or hours <= 0:
            missing_items.append("团队实际工作制与估算周工时（如双休 40h / 大小周 50h+）")
    elif hours is None or hours <= 0:
        missing_items.append("团队实际工作制与估算周工时（如双休 40h / 大小周 50h+）")

    hf_estimated_scenario: Optional[Dict[str, Any]] = None
    if hf_estimated and hf_est_annual is not None and hf_est_first_year is not None:
        hf_estimated_scenario = {
            "assumption": "假设按全额月薪缴存且未触及当地年度上限（仅供参考情景，不参与正式综合排名）",
            "employer_first_year": hf_est_first_year,
            "employer_annual": hf_est_annual,
            "both_sides_annual": hf_est_both_annual,
            "first_year_unconditional_comprehensive_ref": (
                round(first_year_unconditional_cash + hf_est_first_year, 2)
                if first_year_unconditional_cash is not None
                else None
            ),
            "strict_first_year_unconditional_comprehensive_ref": (
                round(strict_first_year_unconditional_cash + hf_est_first_year, 2)
                if strict_first_year_unconditional_cash is not None
                else None
            ),
            "first_year_comprehensive_ref": (
                round(first_year_guaranteed_cash + hf_est_first_year, 2)
                if first_year_guaranteed_cash is not None
                else None
            ),
            "strict_guaranteed_first_year_comprehensive_ref": (
                round(strict_guaranteed_first_year_cash + hf_est_first_year, 2)
                if strict_guaranteed_first_year_cash is not None
                else None
            ),
            "steady_comprehensive_ref": (
                round(steady_guaranteed_cash + hf_est_annual, 2)
                if steady_guaranteed_cash is not None
                else None
            ),
            "strict_guaranteed_steady_comprehensive_ref": (
                round(strict_guaranteed_steady_cash + hf_est_annual, 2)
                if strict_guaranteed_steady_cash is not None
                else None
            ),
        }

    if doc.get("liquidated_damages_amount") and doc.get("grad_school_civil_service_waiver") in (
        None,
        "none",
    ):
        warnings.append("三方违约金未明确考研/考公免责")
    if sign_on and sign_on > 0:
        warnings.append(
            f"含一次性条件性签字费 {sign_on:,.0f} 元（常附服务期及提前离职退还义务，次年无；排序已单列“不含签字费无条件首年保底”供对比）"
        )
    if (tb or 0.0) > 0.0 and base and fixed_base is not None and fixed_base < base * 0.85:
        warnings.append(
            f"浮动年终奖（{tb:g} 个月）当前纸面总包按名义月薪 {base:,.0f} 元估算；因存在底薪拆绩效，请向 HR 核实年终奖是按全额月薪还是仅按固定底薪 {fixed_base:,.0f} 元计发"
        )

    return {
        "offer_label": f"{name}（{city}）",
        "company_name": name,
        "role": role,
        "city": city,
        "base_monthly_salary": base,
        "strict_guaranteed_monthly_salary": strict_guaranteed_monthly,
        "floating_monthly_performance": floating_monthly_perf,
        "guaranteed_months": gm,
        "target_bonus_months": tb,
        "probation_months": prob_months,
        "probation_effective_ratio": eff_prob_ratio,
        "probation_first_year_loss": probation_loss,
        "sign_on_bonus": sign_on,
        "monthly_allowances": allowances,
        "housing_fund_rate": hf_rate,
        "housing_fund_employee_rate": hf_emp_rate_raw,
        "housing_fund_base": hf_base,
        "housing_fund_cap_check": hf_cap_check,
        "housing_fund_employer_first_year": hf_employer_first_year,
        "housing_fund_employer_annual": hf_employer_annual,
        "housing_fund_employee_annual": hf_employee_annual,
        "housing_fund_annual_both_sides": hf_both_sides_annual,
        "housing_fund_estimated": hf_estimated,
        "housing_fund_estimated_scenario": hf_estimated_scenario,
        "weekly_work_hours_est": hours,
        "paper_total_package": paper_total_package,
        "first_year_unconditional_cash": first_year_unconditional_cash,
        "strict_first_year_unconditional_cash": strict_first_year_unconditional_cash,
        "strict_guaranteed_first_year_cash": strict_guaranteed_first_year_cash,
        "strict_guaranteed_steady_cash": strict_guaranteed_steady_cash,
        "floating_first_year_performance_cash": floating_first_year_perf_cash,
        "floating_annual_performance_cash": floating_annual_perf_cash,
        "steady_guaranteed_cash": steady_guaranteed_cash,
        "first_year_guaranteed_cash": first_year_guaranteed_cash,
        "first_year_unconditional_comprehensive": first_year_unconditional_comprehensive,
        "strict_first_year_unconditional_comprehensive": strict_first_year_unconditional_comprehensive,
        "first_year_comprehensive_value": first_year_comprehensive,
        "strict_guaranteed_first_year_comprehensive": strict_guaranteed_first_year_comprehensive,
        "steady_comprehensive_value": steady_comprehensive,
        "strict_guaranteed_steady_comprehensive": strict_guaranteed_steady_comprehensive,
        "steady_hourly_rate": steady_hourly_rate,
        "strict_guaranteed_steady_hourly_rate": strict_guaranteed_steady_hourly_rate,
        "first_year_hourly_rate": first_year_hourly_rate,
        "strict_first_year_unconditional_hourly_rate": strict_first_year_unconditional_hourly_rate,
        "strict_guaranteed_first_year_hourly_rate": strict_guaranteed_first_year_hourly_rate,
        "lower_bound_steady_hourly_cash_only": lower_bound_steady_hourly_cash_only,
        "lower_bound_strict_steady_hourly_cash_only": lower_bound_strict_steady_hourly_cash_only,
        "rankable": not missing_core_for_ranking,
        "partial_flags": {
            "paper_total": has_partial_missing_paper,
            "steady_cash": has_partial_missing_steady_cash,
            "first_year_unconditional_cash": has_partial_missing_first_year_uncond,
            "first_year_cash": has_partial_missing_first_year_cash,
            "steady_comprehensive": has_partial_missing_steady_cash or hf_estimated or missing_core_for_ranking,
            "first_year_unconditional_comprehensive": has_partial_missing_first_year_uncond or hf_estimated or missing_core_for_ranking,
            "first_year_comprehensive": has_partial_missing_first_year_cash or hf_estimated or missing_core_for_ranking,
        },
        "missing_items_to_ask_hr": missing_items,
        "warnings": warnings,
    }


def _fmt_with_star(
    val: Optional[float], star: bool, suffix: str = " 元", *, bold: bool = False
) -> str:
    if val is None:
        return "待确认"
    text = _fmt_money(val, suffix=suffix)
    if bold:
        return f"**{text}**（*）" if star else f"**{text}**"
    return f"{text}（*）" if star else text


def compare_multiple_offers(raw_offers: List[Any]) -> Dict[str, Any]:
    """对 2 份及以上 Offer 执行双口径精确待遇核算并渲染标准 Markdown 对比表。"""
    if len(raw_offers) < 2:
        raise SchemaValidationError(["--mode compare 至少需要提供 2 份 Offer JSON 文件进行横向对比。"])

    computed: List[Dict[str, Any]] = []
    role_errors: List[str] = []
    for i, raw in enumerate(raw_offers, start=1):
        doc = validate_document(raw, label=f"offer_{i}")
        if doc["doc_type"] != "offer":
            role_errors.append(
                f"业务类型不匹配：[offer_{i}] --mode compare 仅用于校招 Offer 横向对比（doc_type 须为 'offer'），"
                f"当前收到 '{doc['doc_type']}'；若需对合同/三方协议合规排雷或与 Offer 交叉比对，请使用 audit_rules.py 或 --mode diff。"
            )
        else:
            computed.append(_compute_single_offer_metrics(doc, i))
    if role_errors:
        raise SchemaValidationError(role_errors)

    # 若存在同公司同城的多岗位 Offer，自动拼接岗位名或编号避免 offer_label 碰撞
    label_counts: Dict[str, int] = {}
    for c in computed:
        label_counts[c["offer_label"]] = label_counts.get(c["offer_label"], 0) + 1
    if any(cnt > 1 for cnt in label_counts.values()):
        seen_disamb: Dict[str, int] = {}
        for c in computed:
            if label_counts[c["offer_label"]] > 1:
                candidate = f"{c['company_name']}·{c['role']}（{c['city']}）"
                seen_disamb[candidate] = seen_disamb.get(candidate, 0) + 1
                c["offer_label"] = (
                    f"{candidate}#{seen_disamb[candidate]}"
                    if seen_disamb[candidate] > 1
                    else candidate
                )

    # 仅对核心字段完整的可比 Offer 排序，缺失公积金等关键项的 Offer 单独标注“暂不参与综合排名”
    rankable_offers = [c for c in computed if c["rankable"]]
    excluded_offers = [c for c in computed if not c["rankable"]]

    by_steady_hourly = sorted(
        [c for c in rankable_offers if c["steady_hourly_rate"] is not None],
        key=lambda x: x["steady_hourly_rate"],
        reverse=True,
    )
    by_strict_hourly = sorted(
        [c for c in rankable_offers if c["strict_guaranteed_steady_hourly_rate"] is not None],
        key=lambda x: x["strict_guaranteed_steady_hourly_rate"],
        reverse=True,
    )
    by_strict_first_year_uncond_hourly = sorted(
        [c for c in rankable_offers if c["strict_first_year_unconditional_hourly_rate"] is not None],
        key=lambda x: x["strict_first_year_unconditional_hourly_rate"],
        reverse=True,
    )
    by_strict_first_year_hourly = sorted(
        [c for c in rankable_offers if c["strict_guaranteed_first_year_hourly_rate"] is not None],
        key=lambda x: x["strict_guaranteed_first_year_hourly_rate"],
        reverse=True,
    )
    by_strict_first_year_uncond_comp = sorted(
        [c for c in rankable_offers if c["strict_first_year_unconditional_comprehensive"] is not None],
        key=lambda x: x["strict_first_year_unconditional_comprehensive"],
        reverse=True,
    )
    by_first_year_uncond_comp = sorted(
        [c for c in rankable_offers if c["first_year_unconditional_comprehensive"] is not None],
        key=lambda x: x["first_year_unconditional_comprehensive"],
        reverse=True,
    )
    by_first_year_comp = sorted(
        [c for c in rankable_offers if c["first_year_comprehensive_value"] is not None],
        key=lambda x: x["first_year_comprehensive_value"],
        reverse=True,
    )
    by_strict_first_year_comp = sorted(
        [c for c in rankable_offers if c["strict_guaranteed_first_year_comprehensive"] is not None],
        key=lambda x: x["strict_guaranteed_first_year_comprehensive"],
        reverse=True,
    )
    by_steady_comp = sorted(
        [c for c in rankable_offers if c["steady_comprehensive_value"] is not None],
        key=lambda x: x["steady_comprehensive_value"],
        reverse=True,
    )
    by_strict_comp = sorted(
        [c for c in rankable_offers if c["strict_guaranteed_steady_comprehensive"] is not None],
        key=lambda x: x["strict_guaranteed_steady_comprehensive"],
        reverse=True,
    )
    has_any_salary_split = any((c["floating_monthly_performance"] or 0.0) > 0.0 for c in computed)
    has_any_sign_on = any((c["sign_on_bonus"] or 0.0) > 0.0 for c in computed)

    headers = ["核算维度"] + [c["offer_label"] for c in computed]
    sep = [":---"] + [":---:" for _ in computed]

    def _row(title: str, values: List[str]) -> str:
        return "| " + " | ".join([_esc_md(title)] + [_esc_md(v) for v in values]) + " |"

    def _bonus_str(c: Dict[str, Any]) -> str:
        if c["guaranteed_months"] is None:
            return "待确认"
        tb_str = (
            f"{c['target_bonus_months']:g} 月浮动"
            if c["target_bonus_months"] is not None
            else "浮动年终待确认"
        )
        return f"{c['guaranteed_months']:g} 薪保底 + {tb_str}"

    def _comp_cell(
        c: Dict[str, Any],
        key: str,
        cash_key: str,
        flag_key: str,
        ref_key: Optional[str] = None,
    ) -> str:
        val = c[key]
        if val is not None:
            return _fmt_with_star(val, c["partial_flags"][flag_key], bold=True)
        cash_val = c[cash_key]
        if cash_val is not None:
            scen = c.get("housing_fund_estimated_scenario")
            if ref_key and scen and scen.get(ref_key) is not None:
                return (
                    f"待确认（仅现金下限 {_fmt_money(cash_val)}；"
                    f"全额基数估算参考 {_fmt_money(scen[ref_key])}，不入正式排名）"
                )
            return f"待确认（仅现金下限 {_fmt_money(cash_val)}）"
        return "待确认"

    def _hourly_cell(c: Dict[str, Any]) -> str:
        if c["steady_hourly_rate"] is not None:
            base_s = _fmt_with_star(
                c["steady_hourly_rate"],
                c["partial_flags"]["steady_comprehensive"],
                suffix=" 元/小时",
                bold=True,
            )
            if (
                c["first_year_hourly_rate"] is not None
                and abs(c["first_year_hourly_rate"] - c["steady_hourly_rate"]) >= 0.05
            ):
                fy_hr_str = _fmt_with_star(
                    c["first_year_hourly_rate"],
                    c["partial_flags"]["first_year_comprehensive"],
                    suffix=" 元/h",
                )
                base_s += f"（首年 {fy_hr_str}）"
            return base_s
        if c["lower_bound_steady_hourly_cash_only"] is not None:
            strict_lb = c.get("lower_bound_strict_steady_hourly_cash_only")
            if (
                (c["floating_monthly_performance"] or 0.0) > 0.0
                and strict_lb is not None
                and abs(strict_lb - c["lower_bound_steady_hourly_cash_only"]) >= 0.01
            ):
                return (
                    f"待确认（严格底薪现金下限 {_fmt_money(strict_lb, suffix=' 元/小时')}；"
                    f"绩效满发现金 {_fmt_money(c['lower_bound_steady_hourly_cash_only'], suffix=' 元/小时')}）"
                )
            return (
                f"待确认（仅现金下限 "
                f"{_fmt_money(c['lower_bound_steady_hourly_cash_only'], suffix=' 元/小时')}）"
            )
        return "待确认"

    table_rows = [
        _row("岗位", [c["role"] for c in computed]),
        _row(
            "转正税前月薪",
            [_fmt_money(c["base_monthly_salary"], suffix=" 元/月") for c in computed],
        ),
        _row("发薪结构（保底 + 浮动目标）", [_bonus_str(c) for c in computed]),
        _row(
            "纸面预期总包（税前，含浮动与签字费）",
            [
                _fmt_with_star(c["paper_total_package"], c["partial_flags"]["paper_total"])
                for c in computed
            ],
        ),
        _row(
            "试用期首年现金折损（扣减项）",
            [
                f"-{_fmt_money(c['probation_first_year_loss'])}"
                if (c["probation_first_year_loss"] or 0) > 0
                else ("0 元（无折损）" if c["probation_first_year_loss"] == 0 else "待确认")
                for c in computed
            ],
        ),
        _row("一次性签字费（仅首年，常附服务期/返还条件）", [_fmt_money(c["sign_on_bonus"]) for c in computed]),
        *(
            [
                _row(
                    "**首年无条件保底现金（绩效按1.0满发，不含条件性签字费）**"
                    if has_any_salary_split
                    else "**首年无条件保底现金（不含条件性签字费）**",
                    [
                        _fmt_with_star(
                            c["first_year_unconditional_cash"],
                            c["partial_flags"]["first_year_unconditional_cash"],
                            bold=True,
                        )
                        + (
                            f"（⚠️含首年浮动月度绩效 {_fmt_money(c['floating_first_year_performance_cash'])}）"
                            if (c["floating_first_year_performance_cash"] or 0.0) > 0.0
                            else ""
                        )
                        for c in computed
                    ],
                )
            ]
            if has_any_sign_on
            else []
        ),
        *(
            [
                _row(
                    "**首年严格书面底薪无条件保底现金（剔除浮动绩效与条件性签字费）**",
                    [
                        _fmt_with_star(
                            c["strict_first_year_unconditional_cash"],
                            c["partial_flags"]["first_year_unconditional_cash"],
                            bold=True,
                        )
                        for c in computed
                    ],
                )
            ]
            if (has_any_salary_split and has_any_sign_on)
            else []
        ),
        _row(
            "**首年实际年现金（绩效按1.0满发，含条件性签字费）**"
            if (has_any_salary_split and has_any_sign_on)
            else "**首年实际年现金（绩效按1.0满发）**"
            if has_any_salary_split
            else "**首年实际保底现金（税前，含条件性签字费）**"
            if has_any_sign_on
            else "**首年实际保底现金（税前）**",
            [
                _fmt_with_star(
                    c["first_year_guaranteed_cash"],
                    c["partial_flags"]["first_year_cash"],
                    bold=True,
                )
                + (
                    f"（⚠️含首年浮动月度绩效 {_fmt_money(c['floating_first_year_performance_cash'])}）"
                    if (c["floating_first_year_performance_cash"] or 0.0) > 0.0
                    else ""
                )
                for c in computed
            ],
        ),
        *(
            [
                _row(
                    "**首年严格书面底薪保底现金（剔除浮动绩效，含条件性签字费）**"
                    if has_any_sign_on
                    else "**首年严格书面底薪保底现金（剔除浮动月度绩效）**",
                    [
                        _fmt_with_star(
                            c["strict_guaranteed_first_year_cash"],
                            c["partial_flags"]["first_year_cash"],
                            bold=True,
                        )
                        for c in computed
                    ],
                )
            ]
            if has_any_salary_split
            else []
        ),
        _row(
            "**次年稳态保底年现金（绩效按1.0满发，不含签字费）**"
            if has_any_salary_split
            else "**次年稳态保底年现金（税前，不含签字费）**",
            [
                _fmt_with_star(
                    c["steady_guaranteed_cash"],
                    c["partial_flags"]["steady_cash"],
                    bold=True,
                )
                + (
                    f"（⚠️含浮动月度绩效 {_fmt_money(c['floating_annual_performance_cash'])}）"
                    if (c["floating_annual_performance_cash"] or 0.0) > 0.0
                    else ""
                )
                for c in computed
            ],
        ),
        *(
            [
                _row(
                    "**严格书面底薪保底年现金（剔除浮动月度绩效）**",
                    [
                        _fmt_with_star(
                            c["strict_guaranteed_steady_cash"],
                            c["partial_flags"]["steady_cash"],
                            bold=True,
                        )
                        for c in computed
                    ],
                )
            ]
            if has_any_salary_split
            else []
        ),
        _row(
            "公司额外缴存公积金（单边净增值，免税）",
            [
                (
                    f"首年11月 {_fmt_money(c['housing_fund_employer_first_year'])} / "
                    f"次年12月 {_fmt_money(c['housing_fund_employer_annual'])}"
                    + (
                        (
                            f"（单位 {_fmt_pct(c['housing_fund_rate'])} / 个人 {_fmt_pct(c['housing_fund_employee_rate'])}；"
                            + (
                                f"双边年入账 {_fmt_money(c['housing_fund_annual_both_sides'])}"
                                if c["housing_fund_annual_both_sides"] is not None
                                else "双边待确认基数"
                            )
                            + "）"
                        )
                        if (
                            c.get("housing_fund_employee_rate") is not None
                            and abs(c["housing_fund_employee_rate"] - (c["housing_fund_rate"] or 0.0)) > 1e-6
                        )
                        else f"（{_fmt_pct(c['housing_fund_rate'])}；双边年入账 {_fmt_money(c['housing_fund_annual_both_sides'])}）"
                    )
                    + (
                        f"（⚠️超{c['housing_fund_cap_check']['city']}{c['housing_fund_cap_check']['policy_year']}上限 "
                        f"{c['housing_fund_cap_check']['official_cap_base']:,.0f} 元，封顶参考次年 "
                        f"{_fmt_money(c['housing_fund_cap_check']['capped_employer_annual'])}）"
                        if (
                            c.get("housing_fund_cap_check")
                            and c["housing_fund_cap_check"].get("status") == "exceeds_official_cap"
                        )
                        else ""
                    )
                )
                if c["housing_fund_employer_annual"] is not None
                else (
                    f"待确认基数（{_fmt_pct(c['housing_fund_rate'])}；若按全额估算参考：首年11月 "
                    f"{_fmt_money(c['housing_fund_estimated_scenario']['employer_first_year'])} / 次年12月 "
                    f"{_fmt_money(c['housing_fund_estimated_scenario']['employer_annual'])}，未含当地上限，不入正式排名）"
                    if c.get("housing_fund_estimated_scenario")
                    else "待确认"
                )
                for c in computed
            ],
        ),
        _row(
            "**首年综合价值（绩效按1.0满发，含条件性签字费+首年11月公司公积金）**"
            if (has_any_salary_split and has_any_sign_on)
            else "**首年综合价值（绩效按1.0满发+首年11月公司公积金）**"
            if has_any_salary_split
            else "**首年综合保底价值（税前现金含条件性签字费+公司单边公积金）**"
            if has_any_sign_on
            else "**首年综合保底价值（税前现金+公司单边公积金）**",
            [
                _comp_cell(
                    c,
                    "first_year_comprehensive_value",
                    "first_year_guaranteed_cash",
                    "first_year_comprehensive",
                    ref_key="first_year_comprehensive_ref",
                )
                for c in computed
            ],
        ),
        *(
            [
                _row(
                    "**首年严格底薪无条件保底综合价值（剔除浮动绩效与条件性签字费）**",
                    [
                        _comp_cell(
                            c,
                            "strict_first_year_unconditional_comprehensive",
                            "strict_first_year_unconditional_cash",
                            "first_year_unconditional_comprehensive",
                            ref_key="strict_first_year_unconditional_comprehensive_ref",
                        )
                        for c in computed
                    ],
                )
            ]
            if (has_any_salary_split and has_any_sign_on)
            else []
        ),
        *(
            [
                _row(
                    "**首年严格底薪保底综合价值（剔除浮动绩效，含条件性签字费）**"
                    if has_any_sign_on
                    else "**首年严格底薪保底综合价值（剔除浮动月度绩效）**",
                    [
                        _comp_cell(
                            c,
                            "strict_guaranteed_first_year_comprehensive",
                            "strict_guaranteed_first_year_cash",
                            "first_year_comprehensive",
                            ref_key="strict_guaranteed_first_year_comprehensive_ref",
                        )
                        for c in computed
                    ],
                )
            ]
            if has_any_salary_split
            else []
        ),
        _row(
            "**次年稳态综合价值（绩效按1.0满发+次年12月公司公积金）**"
            if has_any_salary_split
            else "**次年稳态综合保底价值（税前现金+公司单边公积金）**",
            [
                _comp_cell(
                    c,
                    "steady_comprehensive_value",
                    "steady_guaranteed_cash",
                    "steady_comprehensive",
                    ref_key="steady_comprehensive_ref",
                )
                for c in computed
            ],
        ),
        *(
            [
                _row(
                    "**次年稳态严格底薪保底综合价值（剔除浮动月度绩效）**",
                    [
                        _comp_cell(
                            c,
                            "strict_guaranteed_steady_comprehensive",
                            "strict_guaranteed_steady_cash",
                            "steady_comprehensive",
                            ref_key="strict_guaranteed_steady_comprehensive_ref",
                        )
                        for c in computed
                    ],
                )
            ]
            if has_any_salary_split
            else []
        ),
        _row(
            "估算周工时",
            [
                f"{c['weekly_work_hours_est']:g} 小时/周"
                if c["weekly_work_hours_est"] is not None
                else "待确认"
                for c in computed
            ],
        ),
        _row("**稳态保底等效时薪（次年可持续）**", [_hourly_cell(c) for c in computed]),
    ]

    md_lines = [
        f"> {DISCLAIMER}",
        "",
        "### 多 Offer 真实待遇双口径对比表",
        "",
        "| " + " | ".join(_esc_md(h) for h in headers) + " |",
        "| " + " | ".join(sep) + " |",
        *table_rows,
        "",
        "> **严谨口径注释**：",
        "> 1. **杜绝公积金重复计算（支持非对称比例）**：税前工资中已包含员工个人缴存的公积金部分，因此**综合保底价值 = 税前保底现金 + 公司单边额外缴存公积金**（免税净增值）；若个人缴存比例高于单位比例（如深圳政策），双边年入账额按各自比例分别核算。未折算个税与五险个人扣款；若输入同时提供已收录城市与明确政策年度且基数超上限，已在表内与追问清单标注封顶参考，其余城市/年度须自行核对当地官方上下限。",
        "> 2. **住房公积金首年 11 个月口径**：依据现行《住房公积金管理条例》第十七条（2026 年 9 月 20 日施行的国务院令第 844 号修订版延续适用），新参加工作的职工从参加工作第二个月起缴存住房公积金，因此**首年综合保底价值按 11 个月公司侧公积金核算**，次年稳态按 12 个月核算（若企业入职当月即开缴则首年多 1 个月）。",
        "> 3. **底薪拆绩效与条件性签字费防误导**：未书面保底的月度绩效不计入**严格书面底薪保底**口径；附带服务期或离职返还条件的一次性签字费不计入**首年无条件保底**口径；浮动年终奖在纸面总包中按名义月薪估算，若公司拆薪请核实是否仅按基本底薪计发。",
        "> 4. **缺失项不参与混排**：带 `（*）` 表示含未注明补贴/浮动项；公积金基数未明确或核心字段缺失的 Offer 不参与正式综合排名（防止排名颠倒），仅提供已知现金下限与参考情景。",
        "> 5. **等效时薪公式**：`次年稳态综合保底价值 ÷ (周工时 × 50 周)`（剔除一次性签字费与试用期折损）。",
    ]

    def _fmt_rank_chain(items: List[Dict[str, Any]], val_key: str, flag_key: str, suffix: str = " 元") -> str:
        parts: List[str] = []
        for idx, c in enumerate(items):
            seg = f"{_clean_md_inline(c['offer_label'])}（{_fmt_with_star(c[val_key], c['partial_flags'][flag_key], suffix=suffix)}）"
            if idx > 0:
                prev_val = items[idx - 1][val_key]
                curr_val = c[val_key]
                sep = " = " if abs(prev_val - curr_val) < 1e-6 else " > "
                parts.append(sep + seg)
            else:
                parts.append(seg)
        return "".join(parts)

    md_lines.extend(["", "### 关键维度客观排序（仅含核心字段完整的可比 Offer）"])
    if has_any_salary_split and has_any_sign_on and by_strict_first_year_uncond_comp:
        md_lines.append(
            f"- **首年严格书面底薪无条件保底综合价值（剔除浮动绩效与条件性签字费，最稳健）**："
            f"{_fmt_rank_chain(by_strict_first_year_uncond_comp, 'strict_first_year_unconditional_comprehensive', 'first_year_unconditional_comprehensive')}"
        )
    if has_any_salary_split and by_strict_first_year_comp:
        strict_fy_rank_label = (
            "首年严格书面底薪保底综合价值（剔除浮动月度绩效，含条件性签字费）"
            if has_any_sign_on
            else "首年严格书面底薪保底综合价值（剔除浮动月度绩效，最稳健）"
        )
        md_lines.append(
            f"- **{strict_fy_rank_label}**："
            f"{_fmt_rank_chain(by_strict_first_year_comp, 'strict_guaranteed_first_year_comprehensive', 'first_year_comprehensive')}"
        )
    if has_any_salary_split and by_strict_comp:
        md_lines.append(
            f"- **次年稳态严格书面底薪保底综合价值（剔除浮动月度绩效，最稳健）**："
            f"{_fmt_rank_chain(by_strict_comp, 'strict_guaranteed_steady_comprehensive', 'steady_comprehensive')}"
        )
    if has_any_salary_split and has_any_sign_on and by_strict_first_year_uncond_hourly:
        md_lines.append(
            f"- **首年严格底薪无条件保底等效时薪（剔除浮动绩效与条件性签字费，最稳健）**："
            f"{_fmt_rank_chain(by_strict_first_year_uncond_hourly, 'strict_first_year_unconditional_hourly_rate', 'first_year_unconditional_comprehensive', suffix=' 元/小时')}"
        )
    if has_any_salary_split and by_strict_first_year_hourly:
        strict_fy_hr_label = (
            "首年严格底薪保底等效时薪（含条件性签字费）"
            if has_any_sign_on
            else "首年严格底薪保底等效时薪"
        )
        md_lines.append(
            f"- **{strict_fy_hr_label}**："
            f"{_fmt_rank_chain(by_strict_first_year_hourly, 'strict_guaranteed_first_year_hourly_rate', 'first_year_comprehensive', suffix=' 元/小时')}"
        )
    if has_any_salary_split and by_strict_hourly:
        md_lines.append(
            f"- **次年稳态严格底薪保底等效时薪**："
            f"{_fmt_rank_chain(by_strict_hourly, 'strict_guaranteed_steady_hourly_rate', 'steady_comprehensive', suffix=' 元/小时')}"
        )
    if has_any_sign_on and by_first_year_uncond_comp:
        uncond_rank_label = (
            "首年无条件综合保底价值（绩效按1.0满发，不含附服务期条件性签字费）"
            if has_any_salary_split
            else "首年无条件综合保底价值（不含附服务期条件性签字费）"
        )
        md_lines.append(
            f"- **{uncond_rank_label}**："
            f"{_fmt_rank_chain(by_first_year_uncond_comp, 'first_year_unconditional_comprehensive', 'first_year_unconditional_comprehensive')}"
        )
    if by_first_year_comp:
        fy_label = "首年实收综合价值（含条件性签字费" + ("、绩效按1.0满发）" if has_any_salary_split else "）") if has_any_sign_on else (
            f"首年综合保底价值{'（绩效按1.0满发）' if has_any_salary_split else ''}"
        )
        md_lines.append(
            f"- **{fy_label}**："
            f"{_fmt_rank_chain(by_first_year_comp, 'first_year_comprehensive_value', 'first_year_comprehensive')}"
        )
    if by_steady_comp:
        md_lines.append(
            f"- **次年稳态综合保底价值{'（绩效按1.0满发）' if has_any_salary_split else ''}**："
            f"{_fmt_rank_chain(by_steady_comp, 'steady_comprehensive_value', 'steady_comprehensive')}"
        )
    if by_steady_hourly:
        md_lines.append(
            f"- **稳态保底等效时薪{'（绩效按1.0满发）' if has_any_salary_split else ''}**："
            f"{_fmt_rank_chain(by_steady_hourly, 'steady_hourly_rate', 'steady_comprehensive', suffix=' 元/小时')}"
        )
    if excluded_offers:
        excl_parts: List[str] = []
        for c in excluded_offers:
            scen = c.get("housing_fund_estimated_scenario")
            cash_desc = (
                f"已知严格底薪稳态现金下限 {_fmt_money(c['strict_guaranteed_steady_cash'])} / 满绩效现金 {_fmt_money(c['steady_guaranteed_cash'])}"
                if (c["floating_monthly_performance"] or 0.0) > 0.0
                else f"已知稳态现金下限 {_fmt_money(c['steady_guaranteed_cash'])}"
            )
            if scen and scen.get("steady_comprehensive_ref") is not None:
                excl_parts.append(
                    f"{_clean_md_inline(c['offer_label'])}（{cash_desc}，"
                    f"公积金基数未写明暂不入正式排名；全额估算参考 {_fmt_money(scen['steady_comprehensive_ref'])}）"
                )
            else:
                excl_parts.append(
                    f"{_clean_md_inline(c['offer_label'])}（{cash_desc}，核心项待核实）"
                )
        md_lines.append(f"- **暂不参与完整综合排名（避免缺失项/估算基数导致排序颠倒）**：{'；'.join(excl_parts)}")

    has_any_followup = any(c["missing_items_to_ask_hr"] or c["warnings"] for c in computed)
    if has_any_followup:
        md_lines.extend(["", "### 待向 HR 核实追问清单（缺失字段与隐性风险）"])
        for c in computed:
            if not c["missing_items_to_ask_hr"] and not c["warnings"]:
                continue
            md_lines.append(f"- **{_clean_md_inline(c['offer_label'])}**：")
            for m in c["missing_items_to_ask_hr"]:
                md_lines.append(f"  - `[待确认项]` {_clean_md_inline(m)}")
            for w in c["warnings"]:
                md_lines.append(f"  - `[隐性风险]` {_clean_md_inline(w)}")

    return {
        "mode": "compare",
        "disclaimer": DISCLAIMER,
        "offers": computed,
        "rankings": {
            "by_strict_first_year_unconditional_comprehensive": [c["offer_label"] for c in by_strict_first_year_uncond_comp],
            "by_strict_first_year_unconditional_hourly_rate": [c["offer_label"] for c in by_strict_first_year_uncond_hourly],
            "by_strict_guaranteed_first_year_comprehensive": [c["offer_label"] for c in by_strict_first_year_comp],
            "by_strict_guaranteed_first_year_hourly_rate": [c["offer_label"] for c in by_strict_first_year_hourly],
            "by_strict_guaranteed_comprehensive": [c["offer_label"] for c in by_strict_comp],
            "by_strict_guaranteed_hourly_rate": [c["offer_label"] for c in by_strict_hourly],
            "by_first_year_unconditional_comprehensive": [c["offer_label"] for c in by_first_year_uncond_comp],
            "by_first_year_comprehensive": [c["offer_label"] for c in by_first_year_comp],
            "by_steady_comprehensive": [c["offer_label"] for c in by_steady_comp],
            "by_steady_hourly_rate": [c["offer_label"] for c in by_steady_hourly],
            "excluded_due_to_missing_core_fields": [c["offer_label"] for c in excluded_offers],
        },
        "markdown_table": "\n".join(md_lines),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="校招 Offer 交叉比对（--mode diff）与多 Offer 双口径待遇核算（--mode compare）。"
    )
    parser.add_argument(
        "--mode",
        required=True,
        choices=("diff", "compare"),
        help="diff=Offer/HR承诺与合同交叉比对；compare=多 Offer 横向真实待遇核算",
    )
    parser.add_argument("--offer", help="[diff 模式] Offer JSON 文件路径")
    parser.add_argument(
        "--promises",
        help="[diff 模式可选] HR 口头/微信承诺 JSON 文件路径（doc_type='hr_promise'）",
    )
    parser.add_argument("--contract", help="[diff 模式] 三方协议或劳动合同 JSON 文件路径")
    parser.add_argument(
        "--offers",
        nargs="+",
        help="[compare 模式] 2 份及以上 Offer JSON 文件路径列表",
    )
    parser.add_argument(
        "--expand-consistent",
        action="store_true",
        help="[diff 模式可选] 在 Markdown 表格中展开全部“一致”行（默认折叠为表尾摘要行以防长表截断）",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="输出格式：json（默认，含 markdown_table 字段）或 markdown",
    )
    parser.add_argument("--output", help="输出文件路径（省略时打印到 stdout）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        if args.mode == "diff":
            if not args.offer or not args.contract:
                raise SchemaValidationError(
                    ["--mode diff 必须同时提供 --offer 和 --contract 参数（--promises 可选）。"]
                )
            raw_offer = load_json_input(args.offer)
            raw_contract = load_json_input(args.contract)
            raw_promises = load_json_input(args.promises) if args.promises else None
            result = diff_offer_and_contract(
                raw_offer,
                raw_contract,
                raw_promises,
                expand_consistent=args.expand_consistent,
            )
        else:
            if not args.offers or len(args.offers) < 2:
                raise SchemaValidationError(
                    ["--mode compare 必须通过 --offers 提供至少 2 份 Offer JSON 文件。"]
                )
            raw_offers = [load_json_input(p) for p in args.offers]
            result = compare_multiple_offers(raw_offers)
    except SchemaValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    out_text = (
        result["markdown_table"]
        if args.format == "markdown"
        else json.dumps(result, ensure_ascii=False, indent=2)
    )
    if args.output:
        p = Path(args.output)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out_text + "\n", encoding="utf-8")
    else:
        print(out_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
