#!/usr/bin/env python3
"""共享 Schema 校验与数据归一化模块（仅依赖 Python 标准库）。

提供强类型校验、模糊字段名纠错建议、防双算检查，以及试用期工资/比例互推能力。
任何校验失败均抛出 SchemaValidationError，由上层脚本打印清晰中文 stderr 并以退出码 2 退出。
"""

from __future__ import annotations

import difflib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "references" / "doc_schema.json"


def _load_schema_definitions() -> Dict[str, Any]:
    """以 references/doc_schema.json 作为唯一字段与枚举事实源，避免 Schema 与校验器漂移。"""
    raw = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    fields = raw["fields"]
    return {
        "allowed_top_fields": set(fields.keys()),
        "doc_types": tuple(fields["doc_type"]["values"]),
        "contract_term_types": tuple(fields["contract_term_type"]["values"]),
        "damages_reason_types": tuple(fields["damages_reason_type"]["values"]),
        "waiver_values": tuple(fields["grad_school_civil_service_waiver"]["values"]),
        "non_compete_fields": set(fields["non_compete_clause"]["properties"].keys()),
        "internship_fields": set(fields["internship_terms"]["properties"].keys()),
    }


_SCHEMA_DEFS = _load_schema_definitions()
DOC_TYPES = _SCHEMA_DEFS["doc_types"]
CONTRACT_TERM_TYPES = _SCHEMA_DEFS["contract_term_types"]
DAMAGES_REASON_TYPES = _SCHEMA_DEFS["damages_reason_types"]
WAIVER_VALUES = _SCHEMA_DEFS["waiver_values"]
ALLOWED_TOP_FIELDS = _SCHEMA_DEFS["allowed_top_fields"]
NON_COMPETE_FIELDS = _SCHEMA_DEFS["non_compete_fields"]
INTERNSHIP_FIELDS = _SCHEMA_DEFS["internship_fields"]


# 已核验的住房公积金年度缴存基数上限（单位：元/月）。
# key 为公积金年度起始年；未收录城市、年份缺失或无法唯一匹配时必须返回 None。
# 仅收录当前可追溯到当地公积金管理部门/政府官网的数值，不以媒体转载补齐空缺。
HOUSING_FUND_CAPS = {
    2026: {
        "北京": (36348, "北京市住房公积金管理中心：2026 年度住房公积金缴存基数上限通知（2026-08-24）"),
        "上海": (37731, "上海市住房公积金管理委员会：沪公积金管委会〔2026〕3号（2026-08-18）"),
        "广州": (41697, "广州住房公积金管理中心：2026 年度住房公积金缴存基数调整公告（2026-07-03）"),
    },
}


def lookup_housing_fund_cap(city: Any, policy_year: Any) -> Optional[Tuple[str, int, str]]:
    """按明确的公积金年度与城市返回 (城市, 上限, 官方来源)；未知信息不猜测。"""
    if not isinstance(city, str) or not city.strip():
        return None
    if not isinstance(policy_year, int) or isinstance(policy_year, bool):
        return None
    year_caps = HOUSING_FUND_CAPS.get(policy_year)
    if not year_caps:
        return None
    hits = [
        name
        for name in year_caps
        if name in city
        and not re.search(rf"(?:非|不含|除|并非|不是)[^\n。；，,]{{0,4}}{re.escape(name)}", city)
    ]
    if len(hits) != 1:
        return None
    name = hits[0]
    upper, source = year_caps[name]
    return name, upper, source


class SchemaValidationError(ValueError):
    """输入 JSON 不符合 doc_schema.json 规范时抛出的结构化错误。"""

    def __init__(self, errors: List[str]):
        self.errors = errors
        msg = "输入 JSON 未通过 Schema 校验（请修正以下问题后重试）：\n" + "\n".join(
            f"  - ERROR: {err}" for err in errors
        )
        super().__init__(msg)


def configure_utf8_stdio() -> None:
    """确保 Windows/Linux 下标准输出与错误流均使用 UTF-8，避免 GBK 乱码或编码异常。"""
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def load_json_input(path_or_dash: str) -> Any:
    """从文件路径或 '-' (stdin) 读取 JSON 数据。"""
    try:
        if path_or_dash == "-":
            raw = sys.stdin.read()
        else:
            p = Path(path_or_dash)
            if not p.exists():
                raise SchemaValidationError([f"找不到输入文件：{path_or_dash}"])
            raw = p.read_text(encoding="utf-8-sig")
    except SchemaValidationError:
        raise
    except Exception as exc:
        raise SchemaValidationError([f"读取文件 '{path_or_dash}' 失败：{exc}"]) from exc

    def _reject_constant(const_str: str) -> Any:
        raise ValueError(f"JSON 包含非法非有限数值常量 '{const_str}'（禁止使用 NaN / Infinity）")

    try:
        return json.loads(raw, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise SchemaValidationError([f"JSON 解析失败：{exc}"]) from exc


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _check_str_or_null(data: Dict[str, Any], field: str, errors: List[str]) -> None:
    val = data.get(field)
    if val is not None and not isinstance(val, str):
        errors.append(f"{field} 必须为字符串或 null，当前收到 {type(val).__name__}: {val!r}")


def _check_bool_or_null(
    data: Dict[str, Any], field: str, errors: List[str], prefix: str = ""
) -> None:
    val = data.get(field)
    if val is not None and not isinstance(val, bool):
        errors.append(
            f"{prefix}{field} 必须为布尔值 (true/false) 或 null，当前收到 {type(val).__name__}: {val!r}"
        )


def _check_non_negative_num(
    data: Dict[str, Any],
    field: str,
    errors: List[str],
    *,
    prefix: str = "",
    integer_only: bool = False,
) -> None:
    val = data.get(field)
    if val is None:
        return
    if integer_only:
        if not _is_int(val):
            errors.append(f"{prefix}{field} 必须为整数或 null，当前收到 {val!r}")
            return
    else:
        if not _is_number(val):
            errors.append(
                f"{prefix}{field} 必须为数值（不带单位）或 null，当前收到 {val!r}"
            )
            return
    if val < 0:
        errors.append(f"{prefix}{field} 不能为负数，当前收到 {val!r}")


def _check_ratio(
    data: Dict[str, Any],
    field: str,
    errors: List[str],
    *,
    prefix: str = "",
    max_val: float = 1.0,
) -> None:
    val = data.get(field)
    if val is None:
        return
    if not _is_number(val):
        errors.append(
            f"{prefix}{field} 必须为 0~{max_val} 之间的小数或 null（如 80% 填 0.8，12% 填 0.12），当前收到 {val!r}"
        )
        return
    if val < 0 or val > max_val:
        hint = "如 80% 请填 0.8，12% 请填 0.12" if val > 1 else "不能为负数"
        errors.append(
            f"{prefix}{field} 应为 0~{max_val} 的小数（{hint}），当前收到 {val!r}"
        )


def _check_enum(
    data: Dict[str, Any],
    field: str,
    allowed: Tuple[str, ...],
    errors: List[str],
    *,
    required: bool = False,
) -> None:
    val = data.get(field)
    if val is None:
        if required:
            errors.append(f"缺少必填字段 {field}，合法值为：{', '.join(allowed)}")
        return
    if not isinstance(val, str) or val not in allowed:
        errors.append(
            f"{field} 值无效（当前收到 {val!r}），必须为以下之一：{', '.join(allowed)}"
        )


def validate_document(raw_doc: Any, *, label: str = "") -> Dict[str, Any]:
    """校验并归一化单份签约文档 JSON，返回补齐默认 null 键的干净字典。"""
    prefix_label = f"[{label}] " if label else ""
    if not isinstance(raw_doc, dict):
        raise SchemaValidationError(
            [f"{prefix_label}顶层必须为 JSON 对象（dict），当前收到 {type(raw_doc).__name__}"]
        )

    errors: List[str] = []

    # 1. 未知字段检测与拼写建议
    unknown_keys = sorted(set(raw_doc.keys()) - ALLOWED_TOP_FIELDS)
    for key in unknown_keys:
        matches = difflib.get_close_matches(key, sorted(ALLOWED_TOP_FIELDS), n=2, cutoff=0.6)
        suggestion = f"（你是否想写：{', '.join(matches)}？）" if matches else ""
        errors.append(
            f"{prefix_label}包含未在 doc_schema.json 中定义的字段 '{key}'{suggestion}"
        )

    # 2. 枚举与基础字段校验
    _check_enum(raw_doc, "doc_type", DOC_TYPES, errors, required=True)
    for f in ("company_name", "role", "city", "liquidated_damages_conditions"):
        _check_str_or_null(raw_doc, f, errors)

    _check_enum(raw_doc, "contract_term_type", CONTRACT_TERM_TYPES, errors)
    _check_enum(raw_doc, "damages_reason_type", DAMAGES_REASON_TYPES, errors)
    _check_enum(raw_doc, "grad_school_civil_service_waiver", WAIVER_VALUES, errors)
    _check_non_negative_num(raw_doc, "housing_fund_policy_year", errors, integer_only=True)
    policy_year = raw_doc.get("housing_fund_policy_year")
    if (
        policy_year is not None
        and isinstance(policy_year, int)
        and not isinstance(policy_year, bool)
        and (policy_year < 2000 or policy_year > 2100)
    ):
        errors.append(f"housing_fund_policy_year 应为 2000~2100 之间的公积金年度起始年份，当前收到 {policy_year!r}")

    for f in (
        "contract_term_months",
        "probation_months",
        "base_monthly_salary",
        "fixed_base_monthly_salary",
        "performance_monthly_salary",
        "performance_guaranteed_floor",
        "probation_monthly_salary",
        "guaranteed_months",
        "target_bonus_months",
        "sign_on_bonus",
        "monthly_allowances",
        "housing_fund_base",
        "weekly_work_hours_est",
        "liquidated_damages_amount",
    ):
        _check_non_negative_num(raw_doc, f, errors)

    _check_ratio(raw_doc, "probation_salary_ratio", errors, max_val=1.0)
    _check_ratio(raw_doc, "housing_fund_rate", errors, max_val=1.0)
    _check_ratio(raw_doc, "housing_fund_employee_rate", errors, max_val=1.0)
    _check_bool_or_null(raw_doc, "bonus_written_guaranteed", errors)

    # 3. 嵌套对象校验：non_compete_clause
    nc = raw_doc.get("non_compete_clause")
    if nc is not None:
        if not isinstance(nc, dict):
            errors.append(
                f"{prefix_label}non_compete_clause 必须为对象或 null，当前收到 {type(nc).__name__}"
            )
        else:
            for k in sorted(set(nc.keys()) - NON_COMPETE_FIELDS):
                errors.append(f"{prefix_label}non_compete_clause 包含未知字段 '{k}'")
            _check_bool_or_null(nc, "exists", errors, prefix="non_compete_clause.")
            _check_non_negative_num(nc, "months", errors, prefix="non_compete_clause.")
            _check_bool_or_null(
                nc, "has_monthly_compensation", errors, prefix="non_compete_clause."
            )
            _check_ratio(
                nc,
                "compensation_ratio",
                errors,
                prefix="non_compete_clause.",
                max_val=1.0,
            )
            _check_bool_or_null(
                nc, "has_confidential_access", errors, prefix="non_compete_clause."
            )
            _check_bool_or_null(
                nc, "scope_unreasonably_broad", errors, prefix="non_compete_clause."
            )
            nc_exists = nc.get("exists")
            nc_months = nc.get("months")
            nc_has_comp = nc.get("has_monthly_compensation")
            nc_ratio = nc.get("compensation_ratio")
            nc_has_access = nc.get("has_confidential_access")
            nc_overbroad = nc.get("scope_unreasonably_broad")
            nc_months_pos = _is_number(nc_months) and nc_months > 0
            nc_ratio_pos = _is_number(nc_ratio) and nc_ratio > 0
            if nc_exists is False and (
                nc_months_pos or nc_has_comp is True or nc_ratio_pos or nc_overbroad is True
            ):
                errors.append(
                    f"{prefix_label}non_compete_clause 内部冲突：exists=false（无竞业限制），但同时填写了竞业期限、补偿比例或范围过宽标记。"
                )
            if nc_exists is None and (
                nc_months is not None
                or nc_has_comp is not None
                or nc_ratio is not None
                or nc_has_access is not None
                or nc_overbroad is not None
            ):
                errors.append(
                    f"{prefix_label}non_compete_clause 缺少 exists=true：已填写竞业期限、补偿或保密接触/范围字段，请明确将 exists 设为 true（若无竞业则清空子字段并设 exists=false）。"
                )
            nc_ratio_zero = _is_number(nc_ratio) and nc_ratio <= 1e-6
            if nc_has_comp is False and nc_ratio_pos:
                errors.append(
                    f"{prefix_label}non_compete_clause 内部冲突：has_monthly_compensation=false（无月度补偿），但 compensation_ratio={nc_ratio} (>0)。"
                )
            if nc_has_comp is True and nc_ratio_zero:
                errors.append(
                    f"{prefix_label}non_compete_clause 内部冲突：has_monthly_compensation=true（有月度补偿），但 compensation_ratio={nc_ratio} (0%)。"
                )

    # 4. 嵌套对象校验：internship_terms
    it = raw_doc.get("internship_terms")
    if it is not None:
        if not isinstance(it, dict):
            errors.append(
                f"{prefix_label}internship_terms 必须为对象或 null，当前收到 {type(it).__name__}"
            )
        else:
            for k in sorted(set(it.keys()) - INTERNSHIP_FIELDS):
                errors.append(f"{prefix_label}internship_terms 包含未知字段 '{k}'")
            _check_non_negative_num(it, "daily_salary", errors, prefix="internship_terms.")
            _check_bool_or_null(
                it, "has_commercial_insurance", errors, prefix="internship_terms."
            )
            _check_bool_or_null(
                it, "conversion_written", errors, prefix="internship_terms."
            )
            _check_non_negative_num(
                it, "notice_days", errors, prefix="internship_terms.", integer_only=True
            )

    # 5. evidence 校验
    ev = raw_doc.get("evidence")
    if ev is not None:
        if not isinstance(ev, dict):
            errors.append(
                f"{prefix_label}evidence 必须为键值均为字符串的对象或 null，当前收到 {type(ev).__name__}"
            )
        else:
            for k, v in ev.items():
                if not isinstance(k, str) or (v is not None and not isinstance(v, str)):
                    errors.append(
                        f"{prefix_label}evidence['{k}'] 的值必须为字符串，当前收到 {type(v).__name__}"
                    )

    if errors:
        raise SchemaValidationError(errors)

    # 6. 跨字段业务逻辑一致性校验
    doc: Dict[str, Any] = {k: raw_doc.get(k) for k in ALLOWED_TOP_FIELDS}
    if doc["evidence"] is None:
        doc["evidence"] = {}

    # 6a. 若填了 fixed + performance 但漏填 base_monthly_salary，自动推算；三者全填时校验加和一致
    base = doc["base_monthly_salary"]
    fixed = doc["fixed_base_monthly_salary"]
    perf = doc["performance_monthly_salary"]
    if fixed is not None and perf is not None:
        if base is None:
            doc["base_monthly_salary"] = round(fixed + perf, 2)
        elif abs((fixed + perf) - base) > 1.0:
            errors.append(
                f"{prefix_label}薪资字段不一致：fixed_base_monthly_salary({fixed}) + "
                f"performance_monthly_salary({perf}) = {fixed + perf}，"
                f"与 base_monthly_salary({base}) 不相等，请核对原文后修正。"
            )
    elif fixed is not None and base is not None and fixed > base + 1.0:
        errors.append(
            f"{prefix_label}fixed_base_monthly_salary({fixed}) 不能大于总月薪 base_monthly_salary({base})。"
        )
    if perf is not None and base is not None and perf > base + 1.0:
        errors.append(
            f"{prefix_label}performance_monthly_salary({perf}) 不能大于总月薪 base_monthly_salary({base})。"
        )
    perf_floor = doc["performance_guaranteed_floor"]
    if perf_floor is not None:
        max_perf: Optional[float] = None
        if perf is not None:
            max_perf = float(perf)
        elif base is not None and fixed is not None:
            max_perf = max(0.0, float(base) - float(fixed))

        if max_perf is not None and perf_floor > max_perf + 1.0:
            errors.append(
                f"{prefix_label}performance_guaranteed_floor({perf_floor}) 超过可推导的月度绩效上限({max_perf:g})，"
                "请核对 base_monthly_salary / fixed_base_monthly_salary / performance_monthly_salary。"
            )
        elif perf_floor > 0 and max_perf is None:
            errors.append(
                f"{prefix_label}填写了 performance_guaranteed_floor({perf_floor}) 但无法推导月度绩效上限，"
                "请同时提供 performance_monthly_salary（或 base_monthly_salary + fixed_base_monthly_salary）。"
            )

    # 6b. 防双算校验：guaranteed_months > 12 且 bonus_written_guaranteed is False
    gm = doc["guaranteed_months"]
    bwg = doc["bonus_written_guaranteed"]
    if gm is not None and gm > 12 and bwg is False:
        errors.append(
            f"{prefix_label}疑似重复计算或布尔口径冲突：guaranteed_months={gm} (>12) 且 bonus_written_guaranteed=false。"
            "若确有书面保底固定 13/14 薪（即使另有额外浮动年终），请将 bonus_written_guaranteed 改为 true；"
            "若超 12 薪部分全部为浮动不保底年终奖，请将 guaranteed_months 改为 12 并把浮动月数填入 target_bonus_months。"
        )

    # 6c. 合同期限类型与月数一致性
    ct_type = doc["contract_term_type"]
    ct_months = doc["contract_term_months"]
    if ct_type in ("fixed", None) and ct_months is not None and ct_months == 0:
        errors.append(f"{prefix_label}固定期限合同的 contract_term_months 必须大于 0。")
    if ct_type in ("open_ended", "task_based") and ct_months is not None:
        errors.append(
            f"{prefix_label}非固定期限合同 (contract_term_type='{ct_type}') 的 contract_term_months 应填 null。"
        )

    # 6d. 试用期月薪、比例与无试用期一致性检查（允许按固定底薪打折的特殊陷阱情况通过并交由 audit_rules 检出）
    base = doc["base_monthly_salary"]
    prob_months = doc["probation_months"]
    prob_sal = doc["probation_monthly_salary"]
    prob_ratio = doc["probation_salary_ratio"]
    if prob_months == 0:
        if prob_ratio is not None and prob_ratio < 1.0 - 1e-6:
            errors.append(
                f"{prefix_label}probation_months=0（无试用期），但填写了打折的 probation_salary_ratio={prob_ratio}，请核对原文。"
            )
        if prob_sal is not None and base is not None and prob_sal < base - 1.0:
            errors.append(
                f"{prefix_label}probation_months=0（无试用期），但填写了低于转正月薪的 probation_monthly_salary={prob_sal}，请核对原文。"
            )
    if base is not None and prob_sal is not None:
        if base == 0 and prob_sal > 0:
            errors.append(
                f"{prefix_label}base_monthly_salary=0，但 probation_monthly_salary={prob_sal} (>0)，请核对抽取是否有误。"
            )
        elif base > 0 and prob_sal > base * 1.05:
            errors.append(
                f"{prefix_label}probation_monthly_salary({prob_sal}) 明显高于转正总月薪({base})，请核对抽取是否有误。"
            )
        elif base > 0 and prob_ratio is not None:
            expected_by_base = base * prob_ratio
            matches_base = abs(prob_sal - expected_by_base) <= max(50.0, base * 0.03)
            matches_fixed = (
                fixed is not None
                and abs(prob_sal - fixed * prob_ratio) <= max(50.0, fixed * 0.03)
            )
            if not matches_base and not matches_fixed:
                errors.append(
                    f"{prefix_label}试用期工资字段冲突：probation_monthly_salary={prob_sal}，"
                    f"但 base_monthly_salary({base}) × probation_salary_ratio({prob_ratio}) = {expected_by_base:.2f}，请核对原文。"
                )

    # 6e. 防抽取误填：保底月数超过 24（误填合同期限月数）或周工时超过 120（误填月工时）
    if gm is not None and gm > 24:
        errors.append(
            f"{prefix_label}guaranteed_months={gm} 异常偏大（超过 24 薪），请核对是否误将合同总期限月数（如 36 个月）填入了年发薪月数。"
        )
    wh = doc["weekly_work_hours_est"]
    if wh is not None and wh > 120:
        errors.append(
            f"{prefix_label}weekly_work_hours_est={wh} 异常偏大（超过 120 小时/周），请核对是否误填了月工时而非周工时。"
        )

    # 6f. 推断固定期限默认类型（如果填了 contract_term_months 但漏了 contract_term_type）
    if ct_type is None and ct_months is not None and ct_months > 0:
        doc["contract_term_type"] = "fixed"

    if errors:
        raise SchemaValidationError(errors)

    return doc


def resolve_probation_pay(doc: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], bool]:
    """双向推算试用期月薪与实际占转正总月薪比例。

    Returns:
        (effective_probation_salary, effective_ratio_of_base, discounted_on_fixed_base_only)
    """
    base = doc.get("base_monthly_salary")
    fixed = doc.get("fixed_base_monthly_salary")
    prob_sal = doc.get("probation_monthly_salary")
    prob_ratio = doc.get("probation_salary_ratio")
    discounted_on_fixed = False

    if prob_sal is not None and base is not None and base > 0:
        eff_ratio = prob_sal / base
        if (
            fixed is not None
            and fixed < base - 1.0
            and prob_ratio is not None
            and abs(prob_sal - fixed * prob_ratio) <= max(50.0, fixed * 0.03)
            and abs(prob_sal - base * prob_ratio) > max(50.0, base * 0.03)
        ):
            discounted_on_fixed = True
        return float(prob_sal), round(eff_ratio, 4), discounted_on_fixed

    if prob_sal is None and prob_ratio is not None and base is not None and base > 0:
        return round(base * prob_ratio, 2), float(prob_ratio), False

    return (
        float(prob_sal) if prob_sal is not None else None,
        float(prob_ratio) if prob_ratio is not None else None,
        False,
    )
