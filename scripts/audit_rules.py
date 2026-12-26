#!/usr/bin/env python3
"""校招签约合规确定性校验引擎（仅依赖 Python 标准库）。

核心设计升级：
  1. 严格按 doc_type 隔离规则（offer / tripartite / labor_contract / internship / hr_promise），杜绝跨类型误报。
  2. 新增审查完整度（audit_coverage）判定：信息严重不足时绝不输出“整体合规”，而是明确提示“信息不足，无法完成完整体检”并列出未核验维度。
  3. 升级分句级否定语义防误报 + 跨行断句拼接扫描（解决 PDF 断行漏报），并明确区分结构化确定性判定（structured_rule）与原文待核对线索（raw_text_clue）。
  4. 精准对齐《劳动合同法实施条例》第15条、最高法《劳动争议司法解释（二）》（法释〔2025〕12号）第12–13条及 2026 年新修订《住房公积金管理条例》。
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
    "【合规声明】本报告基于输入文本与公开劳动法规规则自动生成，仅作为校招签约风险提示与待遇核算参考，"
    "不构成正式法律意见；如涉及复杂争议，请咨询学校就业指导中心或专业劳动法律师。"
)

# 分句切分器
CLAUSE_SPLIT_RE = re.compile(r"[。；！？\n]+")

# 通用动作前否定词（移除泛化的“无需/免除/并未/不予”，防止条件句“如乙方并未通过考核”或“无需经乙方同意”误豁免）
GENERAL_NEGATION_RE = re.compile(
    r"(?:不得|禁止|严禁|不会|无权|绝不|决不|不向|不扣押|不收取|不延长|不予扣押|不予收取|不予延长|不可|不应|不要求|并非)"
)
# 紧贴动作前的单字/短语否定（如“不扣押”“无需缴纳押金”，仅限紧邻匹配起始位置，不跨长定语）
DIRECT_PREFIX_NEGATION_RE = re.compile(r"(?:不|无需|无须|不必|免予|免于)\s*$")
# 跨逗号纯禁止状语延续（仅限前分句末尾是纯粹的“不得以任何理由/名义/形式”及其并列短语且后分句无转折词）
TRAILING_PROHIBITION_ADV_RE = re.compile(
    r"(?:不得|严禁|禁止|绝不|决不|不会)以任何(?:理由|名义|形式|方式)(?:(?:[、或及和]|或者)(?:任何)?(?:理由|名义|形式|方式))*\s*$"
)
# 动词紧邻锚定否定（彻底杜绝跨句误伤“不能胜任/不得外借/不得泄露/不可抗力”，同时精准豁免“不再重新约定/不替代/不扣押/不予扣押/不代为保管”等标准保护性条款）
VERB_ANCHORED_NEGATION_RE = re.compile(
    r"(?:不得|禁止|严禁|不会|无权|绝不|决不|不可(?!抗力|控)|不应|不能|不再|不予|不)"
    r"(?:以任何(?:理由|名义|形式|方式))?"
    r"(?:(?:由|向|对|为|替|在)?(?:甲方|公司|用人单位|单位|双方|甲乙双方|人事部|人力资源部|行政部|财务部|档案室))?"
    r"(?:单方|任意|统一)?"
    r"(?:重新约定|再次约定|另行约定|替代|代替|视同"
    r"|扣押|扣留|暂扣|收缴|代为保管|统一保管|统一代为保管|上交保管|代管|暂存|保管|留存"
    r"|延长|顺延)"
)
WITHHOLD_NEGATED_SELF_OR_RETURN_RE = re.compile(
    r"(?:(?:不得|禁止|不可|不能|严禁|非)[^\n。；，,]{0,4}(?:由)?(?:本人|自行|个人)(?:保管|留存)"
    r"|(?:不予|不得|不可|拒绝|暂不|不)[^\n。；，,]{0,4}(?:退还|归还|返还))"
)
ASYMMETRIC_INTERNAL_PROHIBITION_RE = re.compile(
    r"(?:不得|禁止|严禁|不会|无权|绝不|决不|不可(?!抗力|控)|不应|不能|不再|不予|不)"
    r"(?:以任何(?:理由|名义|形式|方式))?"
    r"(?:单方|任意)?免除"
    r"|(?:不得|禁止|严禁|不会|无权|绝不|决不|不可(?!抗力|控)|不应|不能)"
    r"(?:以任何(?:理由|名义|形式|方式))?"
    r"(?:单方|任意)?(?:不承担|无需|无须)"
)
# 调岗协商一致豁免词（如“根据经营需要调整岗位，但须经双方协商一致”）
TRANSFER_CONSENT_RE = re.compile(
    r"(?:经(?:甲乙)?双方协商一致|双方协商一致|(?:与|和|同)乙方协商一致|协商一致并书面变更|征得乙方(?:书面)?同意|经乙方(?:书面)?同意)"
)
# 否定协商一致的反豁免词（覆盖“无需事先另行书面征得乙方同意”“不以征得乙方同意为前提”“视为甲乙双方协商一致”）
NEGATED_CONSENT_RE = re.compile(
    r"(?:无需|无须|不必|不需|不需要|免于|免予|不经|未经|不用|不以)[^\n。；，,]{0,14}"
    r"(?:经(?:甲乙)?双方协商一致|双方协商一致|(?:与|和|同)乙方协商一致|协商一致并书面变更|征得乙方(?:书面)?同意|经乙方(?:书面)?同意|乙方同意)"
    r"|(?:无需|无须|不必|不需|不需要|免于|免予|不经|未经|不用|不以)[^\n。；，,]{0,12}(?:员工|乙方)?[^\n。；，,]{0,4}(?:书面)?同意"
    r"|(?:视为|视同|即视为|自动视为|即认可|即视为认可|即同意)[^\n。；，,]{0,10}(?:经)?(?:甲乙双方|双方)?协商一致"
)
TRAILING_FORCE_OVERRIDE_RE = re.compile(
    r"(?:但是|但|然而|不过)[^\n。；]{0,18}(?:无条件服从|单方|必须服从|应予服从|最终安排)"
)
# 双重否定反豁免词（放宽至 24 字窗口并覆盖“拒交”等近义词）
DOUBLE_NEGATION_RE = re.compile(
    r"(?:不得|禁止|严禁|无权|不可|不应|不能|决不|绝不|不会)[^\n。；，,]{0,24}"
    r"(?:拒绝|拒交|拒绝上交|拒绝提交|反对|提出异议|有异议|异议|推辞|推诿|抗拒|违抗|不服从|不配合)"
)
# 元否定词（专用于自身含“不/无需”字样的社保弃缴条款，如“公司不会要求员工自愿放弃社保”）
META_NEGATION_RE = re.compile(
    r"(?:不会要求|不得要求|禁止要求|严禁要求|不会强制|不得强制|严禁|禁止|不得引导|不会让)"
)
# 合法个人社保承担部分豁免（覆盖《社会保险法》标准法定表述，含“个人依法/按规定应当/需/须缴纳的社会保险费由乙方自行承担”“社会保险个人应缴/缴费部分由乙方自行承担”）
SOCIAL_PERSONAL_SHARE_RE = re.compile(
    r"(?:(?:职工)?个人(?:依法|按(?:照)?(?:国家|法律|法定|政策|有关)?规定|按(?:照)?(?:法定)?比例)?(?:应|应当|需|须|需要)(?:承担|缴纳|负担|支付|缴|缴费)(?:的)?(?:社会保险费?|社保费?|五险)?(?:部分|费用|费)?"
    r"|(?:职工)?个人(?:依法|按(?:照)?(?:国家|法律|法定|政策|有关)?规定|按(?:照)?(?:法定)?比例)?(?:承担|缴纳|负担|支付|缴|缴费)(?:的)?(?:社会保险费?|社保费?|五险)?部分"
    r"|(?:依法|按(?:照)?(?:国家|法律|法定|政策|有关)?规定|按(?:照)?(?:法定)?比例)(?:应|应当|需|须)?由(?:职工)?个人(?:承担|缴纳|负担|支付|缴|缴费)的(?:社会保险费?|社保费?|五险)?(?:部分|费用|费)?"
    r"|个人部分)"
)
SOCIAL_ILLEGAL_OVERRIDE_RE = re.compile(
    r"(?:自愿(?:承诺|声明)?放弃|放弃缴纳|不缴纳|不另行缴纳|不另行办理|免除缴纳|不予办理|不办理|免缴|不交|不缴|无需缴纳|无须缴纳|不必缴纳|不需缴纳|不购买|不参保|暂缓缴纳|暂不缴纳|暂停缴纳"
    r"|不(?:为|替|给)[^\n。；，,]{0,6}(?:交|缴|缴纳|办理|参保|购买)"
    r"|折现|折算为现金"
    r"|(?:以现金|现金形式)[^\n。；，,]{0,12}(?:发放|补贴|补助)"
    r"|(?:代替|替代)[^\n。；，,]{0,10}(?:缴纳|办理|参保)"
    r"|(?:转正后|试用期满后|试用期结束后)[，,]?[^\n。；，,]{0,14}(?:开始|才开始|方开始|再|才)[^\n。；，,]{0,12}(?:办理|缴纳|参保)"
    r"|统筹(?:部分)?[^\n。；，,]{0,14}(?:和|及|与)[^\n。；，,]{0,12}个人(?:部分)?[^\n。；，,]{0,12}(?:由乙方|由员工|由个人|自行|一并|均由)"
    r"|个人(?:部分)?[^\n。；，,]{0,14}(?:和|及|与)[^\n。；，,]{0,12}(?:单位|公司|企业|甲方)?(?:统筹|应缴|应承担)(?:部分)?[^\n。；，,]{0,12}(?:由乙方|由员工|由个人|自行|一并|均由)"
    r"|(?:单位|公司|企业|甲方)[^\n。；，,]{0,14}(?:部分|应缴|应承担|统筹|社保|社会保险|五险)[^\n。；，,]{0,18}(?:由乙方|由员工|由个人|自行|一并由|均由)"
    r"|(?:全部|全额)(?:社会保险|社保|五险)[^\n。；，,]{0,12}(?:由乙方|由员工|由个人|自行)"
    r"|由(?:乙方|员工|个人)(?:个人|自行)?(?:承担|缴纳|负担|支付)[^\n。；，,]{0,4}(?:全部|全额)"
    r"|(?:一并|均|全部|全额)由(?:乙方|员工|个人))"
)
# 三方不对等免责的合法豁免语境（不可抗力、双方均免责、或因学生自身不符合录用前提）
ASYMMETRIC_EXEMPT_RE = re.compile(
    r"(?:不可抗力|双方均不|甲乙双方均|互不承担|互相免除|彼此不承担|均不承担违约责任|均无需支付违约金|均无须支付违约金"
    r"|因乙方(?:原因|过错|未[^\n。；，,]{0,6}取得(?:毕业证|学位证|学历|学位)|体检不合格|提供虚假))"
)
# 若同一免责条款混入了企业单方经营/岗位取消/裁撤/业务收缩/招聘计划调整/任意解约事由，绝不放行
ASYMMETRIC_ABUSIVE_OVERRIDE_RE = re.compile(
    r"(?:业务调整|业务收缩|业务缩减|业务变更|岗位取消|取消岗位|岗位裁撤|岗位缩减|组织架构|经营调整|经营困难|经营需要|编制调整|部门撤销|单方取消|单方解除|公司调整"
    r"|战略收缩|项目裁撤|项目取消|裁撤|人员优化|公司优化|裁员|招聘计划调整|招聘计划变动|招聘调整|取消录用|录用取消|[Hh][Cc](?:缩减|取消)|甲方单方原因|公司单方原因|任何原因解约|任意解约)"
)
# 转折/并列边界（防止保护性分句跨“但/且/并/同时”等边界豁免相邻限制条款；保留“并不/并非”不被单字“并”切断）
ADVERSATIVE_SPLIT_RE = re.compile(r"(?:但是|但|然而|不过|除外|否则)")
_MARRIAGE_TARGET_RE_STR = (
    r"(?:登记结婚|结婚|婚育|生育|怀孕|妊娠|生子|生孩子|要孩子|要小孩|生小孩|生娃|生二胎|生三胎|产子|休产假|休婚假|休生育假)"
)
_MARRIAGE_PROHIBIT_LEAD_RE_STR = r"(?:不得|不许|禁止|严禁|不能|不准|不允许|不会|不)"
_MARRIAGE_STRICT_PROHIBIT_RE_STR = r"(?:不得|不许|禁止|严禁|不能|不准|不允许)"
MARRIAGE_SCOPE_SPLIT_RE = re.compile(
    r"(?:但是|然而|不过|但|而且|且|并且|并(?!不|非)|同时|另外|此外)"
)
# 逗号后仅当紧接纯枚举婚育词（后接标点、连词、而/为由或句尾，而非“生育后公司...”新分句）时才视为枚举延续
MARRIAGE_TARGET_ENUM_CONT_RE = re.compile(
    rf"^\s*{_MARRIAGE_TARGET_RE_STR}(?=[、，,及和或等而]|为由|$)"
)
# 保护性条款 1：禁止限制/阻止/干涉/干预/阻碍/反对/强迫/强制员工结婚、生育（禁跨顿号与内层强禁止词，杜绝“禁止结婚、禁止生育”和“不得限制结婚、两年内不得生育”洗白）
MARRIAGE_PROTECTIVE_RESTRICTION_RE = re.compile(
    rf"(?:不得|禁止|严禁|不应|不会|并不|不予|不)(?:(?!{_MARRIAGE_TARGET_RE_STR})[^\n。；，,、]){{0,8}}"
    rf"(?:限制|阻止|干涉|干预|阻碍|反对|强迫|强制|禁止)"
    rf"(?:(?!{_MARRIAGE_TARGET_RE_STR}|{_MARRIAGE_STRICT_PROHIBIT_RE_STR})[^\n。；，,、]){{0,14}}{_MARRIAGE_TARGET_RE_STR}"
    rf"(?:[、，,及和或]{_MARRIAGE_TARGET_RE_STR}){{0,4}}"
)
# 保护性条款 2：禁止要求/规定/约定/强迫/强制员工不得结婚、生育（支持中间含服务期/年限，禁止跨顿号与前置婚育词防并列洗白）
MARRIAGE_PROTECTIVE_REQUIREMENT_RE = re.compile(
    rf"(?:不得|禁止|严禁|不应|不会|并不|不)(?:(?!{_MARRIAGE_TARGET_RE_STR})[^\n。；，,、]){{0,8}}"
    rf"(?:要求|规定|约定|强迫|强制)"
    rf"(?:(?!{_MARRIAGE_TARGET_RE_STR})[^\n。；，,、]){{0,24}}{_MARRIAGE_PROHIBIT_LEAD_RE_STR}"
    rf"(?:(?!{_MARRIAGE_TARGET_RE_STR}|{_MARRIAGE_STRICT_PROHIBIT_RE_STR})[^\n。；，,、]){{0,12}}{_MARRIAGE_TARGET_RE_STR}"
    rf"(?:[、，,及和或]{_MARRIAGE_TARGET_RE_STR}){{0,4}}"
)
# 保护性条款 3：禁止询问/调查婚育状况或将结婚、生育作为录用/聘用/晋升条件（《妇女权益保障法》第43条）
MARRIAGE_PROTECTIVE_RECRUIT_RE = re.compile(
    rf"(?:不得|禁止|严禁|不应|不会|并不|不)(?:(?!{_MARRIAGE_TARGET_RE_STR})[^\n。；，,、]){{0,8}}"
    rf"(?:(?:询问|调查|了解|核查|打听|歧视)[^\n。；，,]{{0,12}}{_MARRIAGE_TARGET_RE_STR}(?:[、，,及和或]{_MARRIAGE_TARGET_RE_STR}){{0,4}}"
    rf"|(?:将|把)[^\n。；，,]{{0,10}}{_MARRIAGE_TARGET_RE_STR}(?:[、，,及和或]{_MARRIAGE_TARGET_RE_STR}){{0,4}}"
    rf"[^\n。；，,]{{0,12}}(?:作为|列为|视作|当作)[^\n。；，,]{{0,8}}(?:录用|聘用|招聘|入职|晋升|考核|留用|续签)条件)"
)
# 保护性条款 4：禁止因/以结婚、生育、怀孕或在孕期/产期/哺乳期而辞退/降薪/降低福利待遇/限制晋升/调岗等（《劳动合同法》第42条第4项、《妇女权益保障法》第48条）
MARRIAGE_PROTECTIVE_ADVERSE_RE = re.compile(
    rf"(?:(?:不得|禁止|严禁|不应|不会|并不)[^\n。；，,]{{0,10}}(?:因|以|在)|不因|不会因|并不因|不以|不会以|并不以)"
    rf"[^\n。；，,]{{0,28}}{_MARRIAGE_TARGET_RE_STR}(?:[、，,及和或]{_MARRIAGE_TARGET_RE_STR}){{0,4}}"
    rf"[^\n。；，,]{{0,28}}(?:期间|期内|而|为由|就)?"
    rf"[^\n。；，,]{{0,12}}(?:解除|辞退|开除|降薪|降低(?:其)?(?:工资|薪酬|福利待遇|工资福利|薪酬福利|福利|待遇)"
    rf"|限制(?:其)?晋升|影响(?:其)?晋升|取消(?:其)?晋升|调岗|调整(?:其)?(?:工作)?岗位|变更(?:其)?(?:工作)?岗位"
    rf"|处罚|歧视|拒绝录用|拒绝续签|不予续签|终止|扣发|停发|停薪)"
)
# 保护性条款 5：禁止克扣/拖欠/拒缴/剥夺/拒绝享受或缴纳法定婚假、产假、生育假、生育津贴或生育保险费
MARRIAGE_PROTECTIVE_BENEFIT_RE = re.compile(
    r"(?:不得|禁止|严禁|不应|不会|并不|不予)"
    r"[^\n。；，,]{0,8}(?:克扣|拖欠|拒缴|少缴|漏缴|停缴|剥夺|取消|削减|扣减|拒绝[^\n。；，,]{0,12}(?:依法)?(?:享受|休|给予|批准|发放|缴纳|办理|参保|支付))"
    r"[^\n。；，,]{0,16}(?:生育津贴|生育保险(?:费)?|生育假|产假|婚假|陪产假|育儿假|哺乳假|产检假)"
)
# 协商延长试用期识别器（用于将“双方协商一致延长试用期”降级为 MEDIUM 地区口径核实线索，不与单方延长混同为 HIGH）
MUTUAL_EXTEND_RE = re.compile(
    r"(?:甲乙双方|双方|经双方|经与乙方|经双方书面)[^\n。；，,]{0,8}协商一致"
)
UNILATERAL_EXTEND_RE = re.compile(
    r"(?:单方|甲方有权|公司有权|可自行|自行延长|甲方可决定|公司可决定|无需经|无须经|自动顺延|自动延长"
    r"|(?:视为|视同|即视为|自动视为)[^\n。；，,]{0,8}(?:(?:甲乙双方|双方)?协商一致|(?:同意|认可|接受)?(?:延长|顺延))"
    r"|(?:如|若)[^\n。；，,]{0,12}(?:拒绝|不同意|不予同意|不接受)[^\n。；，,]{0,16}(?:视为|视同|则|即|按|解除|辞退|不合格))"
)
# 签字费豁免退还词（如“因公司裁员导致离职的，乙方无需退还/不退还/不予收回签字费”）
CLAWBACK_EXEMPT_RE = re.compile(
    r"(?<!不得)(?<!不可)(?<!不能)(?<!不予)(?<!无权)(?<!禁止)"
    r"(?:(?:无需|无须|不需|不需要|不必|免于|免予|免除|不再)[^\n。；]{0,12}(?:退还|返还|收回|退回|赔付|支付)"
    r"|(?:不退还|不返还|不予退还|不予返还|不予追回|不予收回|不收回|不再追回|不再收回))"
)
# 条件性/反向否认豁免（如“未获公司免除退还批准前须退还”“不得免除退还责任”）绝不视为豁免
CLAWBACK_CONDITIONAL_DENIAL_RE = re.compile(
    r"(?:未获|未经|非经|除经|未取得|不得|不可|不能|不予|无权|禁止)[^\n。；，,]{0,8}"
    r"(?:免除|免予|免于|豁免|不予追回|不予收回|不退还|不返还|不收回)"
)
# 押金报销类合法语境（如“出差住宿缴纳押金可凭票报销”）不误判为入职收押金；入职/公司公寓宿舍/办公设备/工服/风险押金绝不豁免
DEPOSIT_REIMBURSE_EXEMPT_RE = re.compile(r"(?:出差|差旅|报销|凭票|酒店|外部租房)")
DEPOSIT_ILLEGAL_OVERRIDE_RE = re.compile(
    r"(?:入职|报到|试用期|办公电脑|办公设备|电脑|工牌|工服|工作服|制服|培训|风险押金|风险抵押金|公寓|宿舍|离职(?:完好)?归还)"
)
# 核验后退还本人保管的合法语境（如“报到时须将个人证件原件交由公司核验后退还本人保管”）不误判为扣证
WITHHOLD_VERIFY_RETURN_EXEMPT_RE = re.compile(
    r"(?:(?:核验|查验|审核|验证)(?:后|完毕后)?(?:即|立即|当场)?(?:退还|归还|返还)|(?:本人|自行|个人)保管)"
)
# 反豁免：显式扣押/扣留/统一保管/代管动词、延迟至转正/满期/离职/解除归还、或禁止本人保管/不予退还，绝不放行
WITHHOLD_DELAYED_OR_NEGATED_RETURN_RE = re.compile(
    r"(?:(?:扣押|扣留|暂扣|收缴|代为保管|统一保管|统一代为保管|上交保管|代管|暂存)"
    r"|(?:保管|留存|存放|暂存)[^\n。；，,]{0,16}(?:至|满|待|[一二三四五六七八九十两\d]+(?:个?月|年|日|天|周)|转正|离职|解除|试用期|考核通过)"
    r"|(?:不得|禁止|不可|不能|严禁|非)[^\n。；，,]{0,4}(?:由)?(?:本人|自行|个人)保管"
    r"|(?:不予|不得|不可|拒绝|暂不|不)[^\n。；，,]{0,4}(?:退还|归还|返还))"
)


# 风险性质分类：显式拆分“法律合规风险”与“财务/履约风险”“职业发展/权益风险”，避免商业风险与违法行为混淆
RISK_NATURE_LABELS: Dict[str, str] = {
    "legal_compliance": "法律合规风险",
    "financial_performance": "财务/履约风险",
    "career_rights": "职业发展/权益风险",
}
RULE_RISK_NATURE: Dict[str, str] = {
    # 法律合规风险（触及强制性法条或高概率无效条款）
    "PROBATION_ONLY_ILLEGAL": "legal_compliance",
    "PROBATION_DURATION_EXCEEDED": "legal_compliance",
    "PROBATION_SALARY_BELOW_80PCT": "legal_compliance",
    "HOUSING_FUND_RATE_BELOW_5PCT": "legal_compliance",
    "CONTRACT_DAMAGES_ILLEGAL": "legal_compliance",
    "NON_COMPETE_DURATION_EXCEEDED": "legal_compliance",
    "NON_COMPETE_NO_COMPENSATION": "legal_compliance",
    "NON_COMPETE_NOT_APPLICABLE_SUBJECT": "legal_compliance",
    "NON_COMPETE_SCOPE_DISPROPORTIONATE": "legal_compliance",
    "REG_WITHHOLD_ID": "legal_compliance",
    "REG_DEPOSIT": "legal_compliance",
    "REG_WAIVE_SOCIAL_INSURANCE": "legal_compliance",
    "REG_EXTEND_PROBATION": "legal_compliance",
    "REG_EXTEND_PROBATION_MUTUAL": "legal_compliance",
    "REG_SECOND_PROBATION": "legal_compliance",
    "REG_TRIPARTITE_REPLACES_CONTRACT": "legal_compliance",
    "REG_PROBATION_ONLY_CONTRACT": "legal_compliance",
    "REG_INTERNSHIP_TO_PROBATION_NOTE": "legal_compliance",
    # 财务/履约风险（非直接违法，但显著影响实际到手收入、赔付成本或举证履约）
    "PROBATION_CASH_DISCOUNT_INFO": "financial_performance",
    "SALARY_SPLIT_SEVERE": "financial_performance",
    "SALARY_SPLIT_MODERATE": "financial_performance",
    "HOUSING_FUND_UNDER_BASE": "financial_performance",
    "HOUSING_FUND_RATE_CHECK": "financial_performance",
    "CONTRACT_DAMAGES_HUKOU": "financial_performance",
    "CONTRACT_DAMAGES_STATUTORY_CHECK": "financial_performance",
    "TRIPARTITE_DAMAGES_HIGH": "financial_performance",
    "TRIPARTITE_DAMAGES_MODERATE": "financial_performance",
    "TRIPARTITE_DAMAGES_NORMAL": "financial_performance",
    "WAIVER_EXPLICITLY_DENIED": "financial_performance",
    "WAIVER_UNSPECIFIED": "financial_performance",
    "WAIVER_CONDITIONAL": "financial_performance",
    "INTERN_LIQUIDATED_DAMAGES": "financial_performance",
    "INTERN_LIQUIDATED_DAMAGES_MODERATE": "financial_performance",
    "HR_PROMISE_NON_BINDING": "financial_performance",
    "REG_ASYMMETRIC_DAMAGES": "financial_performance",
    "REG_SIGN_ON_HARSH_CLAWBACK": "financial_performance",
    "REG_SIGN_ON_CLAWBACK": "financial_performance",
    "REG_ENTIRE_AGREEMENT": "financial_performance",
    # 职业发展/权益风险（影响跳槽空间、岗位地点稳定、人身保障或转正预期）
    "PROBATION_TERM_MISSING": "career_rights",
    "NON_COMPETE_COMPENSATION_UNSPECIFIED": "career_rights",
    "NON_COMPETE_SCOPE_REMINDER": "career_rights",
    "NON_COMPETE_ACCESS_UNVERIFIED": "career_rights",
    "INTERN_NO_INSURANCE": "career_rights",
    "INTERN_INSURANCE_UNSPECIFIED": "career_rights",
    "INTERN_LONG_NOTICE": "career_rights",
    "INTERN_CONVERSION_NOT_WRITTEN": "career_rights",
    "REG_UNCONDITIONAL_TRANSFER": "career_rights",
    "REG_UNILATERAL_WAGE_CHANGE": "legal_compliance",
    "REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN": "legal_compliance",
    "REG_SALARY_SECRECY_FIRE": "legal_compliance",
    "REG_CERTIFICATE_CUSTODY_AMBIGUOUS": "career_rights",
    "REG_NONREFUNDABLE_WORK_CHARGE": "legal_compliance",
    "REG_OVERTIME_LONG_HOURS": "career_rights",
    "REG_OVERTIME_INCLUDED_IN_WAGE": "financial_performance",
    "REG_MARRIAGE_FERTILITY_RESTRICTION": "legal_compliance",
    "REG_LAST_PLACE_DISMISSAL_NO_COMP": "legal_compliance",
    "REG_RESIGNATION_NOTICE_OVER_30_DAYS": "legal_compliance",
    "REG_RESIGNATION_WAGE_DEDUCTION": "legal_compliance",
}


# 原文高危线索扫描规则：
# (rule_id, severity, title, pattern, applicable_doc_types, negation_mode, law_ref, advice)
# negation_mode: "general" | "withhold_exempt" | "deposit_exempt" | "transfer_exempt" | "social_insurance_exempt" | "asymmetric_exempt" | "clawback_exempt" | "meta_only"
RAW_TEXT_PATTERNS: List[
    Tuple[str, str, str, re.Pattern[str], Tuple[str, ...], str, str, str]
] = [
    (
        "REG_WITHHOLD_ID",
        "HIGH",
        "疑似要求扣押或保管证件原件",
        re.compile(
            r"(?:扣押|扣留|暂扣|收缴|代为保管|统一保管|统一代为保管|上交保管|上交|代管"
            r"|(?:为员工|替员工|由甲方|由公司|由用人单位|交由甲方|交由公司|交由用人单位|交甲方|交公司|交(?:由)?(?:人事部|人力资源部|行政部|财务部|档案室)|留存于(?:甲方|公司|用人单位|档案室)|存放(?:于|在)(?:甲方|公司|用人单位|档案室))[^\n。；，,但]{0,8}(?:保管|代管|留存|存放|暂存))"
            r"[，,]?[^\n。；，,但]{0,20}"
            r"(?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|证件原件)"
            r"(?![件书]?(?:[、及和与/或](?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|学历证书?|证件)){0,4}(?:原件)?(?:的)?(?:复印件|扫描件|影印件|电子版|电子件|照片|彩色扫描件|黑白复印件)(?![、及和与/]原件))"
            r"|(?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|证件)(?:原件)?"
            r"(?![件书]?(?:[、及和与/或](?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|学历证书?|证件)){0,4}(?:原件)?(?:的)?(?:复印件|扫描件|影印件|电子版|电子件|照片|彩色扫描件|黑白复印件)(?![、及和与/]原件))"
            r"(?:(?![^\n。；，,但]{0,12}(?:后|将|把|收|留|交)[^\n。；，,但]{0,8}(?:复印件|扫描件|影印件|电子版|电子件|照片|档案(?!室)))[^\n。；，,但]{0,14}[，,](?![^\n。；，,但]{0,16}(?:复印件|扫描件|影印件|电子版|电子件|照片|档案(?!室)))[^\n。；，,但]{0,16}"
            r"|(?![^\n。；，,但]{0,12}(?:后|将|把)[^\n。；，,但]{0,8}(?:复印件|扫描件|影印件|电子版|电子件|照片|档案(?!室)))[^\n。；，,但]{0,16})"
            r"(?:扣押|扣留|暂扣|收缴|代为保管|统一保管|统一代为保管|代管|(?:交由|由|交|留存于|存放于|存放在)(?:甲方|公司|用人单位|人事部|人力资源部|行政部|财务部|档案室)[^\n。；，,但]{0,8}(?:保管|代管|留存|存放|暂存))"
            r"(?!(?:(?:乙方|员工|个人|其|该|上述|有关|相关)?(?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|学历证书?|证件)?(?:[、及和与/或](?:" "\u8eab\u4efd\u8bc1" r"件?|毕业证书?|学位证书?|报到证|学生证|学历证书?|证件)){0,3}(?:原件)?(?:的)?(?:复印件|扫描件|影印件|电子版|电子件|照片|彩色扫描件|黑白复印件)(?![、及和与/]原件)|(?:人事|电子|员工|个人)?档案(?!室)|印章|公章|合同|协议|设备|资料|物品))"
        ),
        ("offer", "tripartite", "labor_contract", "internship"),
        "withhold_exempt",
        "《劳动合同法》第9条、第84条",
        "用人单位不得以任何名义扣押或代为保管毕业证、学位证、个人证件原件，仅可查验后留存复印件；请核实原文语境并要求删除该条款。",
    ),
    (
        "REG_DEPOSIT",
        "HIGH",
        "疑似要求收取押金、保证金或担保财物",
        re.compile(
            r"(?:收取|缴纳|交纳|预交|扣除|支付|交)[^\n。；，,但]{0,16}(?:押金|保证金|培训保证金|工服押金|担保金|风险抵押金)"
        ),
        ("offer", "tripartite", "labor_contract", "internship"),
        "deposit_exempt",
        "《劳动合同法》第9条、第84条",
        "法律严禁用人单位向应届生/实习生收取任何形式的押金或担保财物，属绝对红线。",
    ),
    (
        "REG_WAIVE_SOCIAL_INSURANCE",
        "HIGH",
        "疑似约定自愿放弃社保或试用期不缴/暂缓/转嫁社保",
        re.compile(
            r"(?:自愿(?:承诺|声明)?放弃|放弃缴纳|不缴纳|不另行缴纳|不另行办理|免除缴纳|不予办理|不购买|不参保|暂缓缴纳|暂不缴纳|暂停缴纳)[^\n。；，,但]{0,12}(?:社会保险|社保|五险)"
            r"|不(?:为|替|给)[^\n。；，,但]{0,6}(?:交|缴|缴纳|办理|参保|购买)[^\n。；，,但]{0,10}(?:社会保险|社保|五险)"
            r"|试用期(?:内|间)?[，,]?[^\n。；，,但]{0,12}(?:无需|无须|不必|不需|不交|不缴|不办理|免缴|不缴纳|不另行缴纳|不参保|暂缓缴纳|暂不缴纳|暂停缴纳)[^\n。；，,但]{0,10}(?:社会保险|社保|五险)"
            r"|(?:全部|全额)(?:社会保险|社保|五险)[^\n。；，,但]{0,12}由(?:乙方|员工|个人)[^\n。；，,但]{0,6}(?:承担|缴纳|负担|支付)"
            r"|(?:社会保险|社保|五险)[^\n。；，,但]{0,28}(?:由乙方自行|由员工自行|乙方自行|个人自行|由乙方自理|(?:全部|全额)由(?:乙方|员工|个人)(?:自行)?(?:承担|缴纳|负担|支付)|由(?:乙方|员工|个人)(?:个人|自行)?(?:承担|缴纳|负担|支付)(?:全部|全额)|自行缴纳|自行承担|折现发放|折算为现金)"
            r"|(?:社会保险|社保|五险)[^\n。；，,但]{0,14}(?:以现金|现金形式|折现)[^\n。；但]{0,18}(?:发放|补贴|补助)"
            r"|(?:现金补贴|现金补助|社保现金|补贴|\d+(?:\.\d+)?元补贴)[^\n。；，,但]{0,12}(?:代替|替代)[^\n。；，,但]{0,12}(?:(?:缴纳|办理|参保)[^\n。；，,但]{0,8})?(?:社会保险|社保|五险)"
            r"|(?:(?:单位|公司|企业|甲方)[^\n。；，,但]{0,14}(?:部分|应缴|应承担|统筹)|统筹(?:部分|费用|费))[^\n。；，,但]{0,16}(?:由乙方|由员工|由个人|自行|一并由|均由)[^\n。；，,但]{0,8}(?:承担|缴纳|负担)"
            r"|(?:社保|社会保险)[^\n。；，,]{0,4}(?:补贴|补助)[^\n。；但]{0,18}(?:不再|不予|不另行|替代)[^\n。；，,但]{0,12}(?:缴纳|办理|参保)"
            r"|(?:转正后|试用期满后|试用期结束后)[，,]?[^\n。；，,但]{0,14}(?:开始|才开始|方开始|再|才)[^\n。；，,但]{0,12}(?:办理|缴纳|参保)[^\n。；，,但]{0,12}(?:社会保险|社保|五险)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "social_insurance_exempt",
        "《社会保险法》第58条",
        "用人单位自用工之日起30日内必须依法办理社保，试用期同样须缴纳社保；任何‘自愿放弃社保’‘试用期暂缓/无需缴纳社保’或‘由员工自行缴纳全部社保’条款均违反强制性规定。",
    ),
    (
        "REG_UNCONDITIONAL_TRANSFER",
        "MEDIUM",
        "疑似存在单方任意/宽泛调岗、调地点或降薪条款",
        re.compile(
            r"(?:无条件服从|单方面?无条件|单方面?任意|有权随时单方面?)[^\n。；，,但]{0,20}(?:调岗|调整[^\n。；，,但]{0,8}岗位|调整[^\n。；，,但]{0,8}薪酬|降薪|调整工作地点)"
            r"|(?:调整[^\n。；，,但]{0,8}岗位|调整[^\n。；，,但]{0,8}薪酬)[，,]?[^\n。；，,但]{0,15}无条件服从"
            r"|单方面?调整[^\n。；，,但]{0,16}(?:工作地点|工作岗位)[^\n。；，,但]{0,24}(?:全国|各分支机构|关联公司|服从安排|无条件服从)"
            r"|(?:有权|可)[^\n。；，,但]{0,20}(?:单方面?调岗|单方面?降薪|单方面?调整[^\n。；，,但]{0,16}(?:工作地点|工作岗位|岗位|薪酬))"
            r"|(?:有权|可|甲方|公司|用人单位)根据[^\n。；，,但]{0,12}(?:经营|业务|生产|公司|工作)(?:发展)?需要[^\n。；，,但]{0,12}调整[^\n。；，,但]{0,14}(?:工作岗位|岗位|工作地点|薪酬)"
            r"|(?:公司|甲方|用人单位)?[^\n。；，,但]{0,6}(?:可|有权|可以|能够)[^\n。；，,但]{0,8}(?:随时|任意|自行)?(?:调岗|调整岗位|调薪|调整薪酬|调整岗位和薪酬|调整岗位及薪酬)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "transfer_exempt",
        "《劳动合同法》第35条（变更劳动合同须协商一致）",
        "宽泛的‘单方调岗/根据经营需要任意调整岗位及薪酬/全国任意调动地点’易成为变相逼退工具，建议沟通改为‘经双方协商一致，明确主工作城市且不降低原薪酬标准’。",
    ),
    (
        "REG_EXTEND_PROBATION",
        "HIGH",
        "疑似约定延长试用期（须区分单方延长与协商延长地区口径）",
        re.compile(
            r"(?:有权|可以|须|同意|将)[^\n。；，,但]{0,12}(?:将)?试用期(?:延长|顺延)"
            r"|(?:延长|顺延)(?:乙方)?试用期"
            r"|试用期(?:可|将|有权|自动)?(?:顺延|延长)[^\n。；，,但]{0,10}(?:(?:\d+|一|二|两|三|四|五|六)[^\n。；，,但]{0,4}(?:个月|月|天|日)|相应(?:天数|时长|期限|时间)|至(?:考核通过|考核合格|转正|合格|满))"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第19条第2款、第83条（单方延长/超法定上限属高危违法；法定上限内协商变更存在地区司法差异）",
        "1）用人单位单方延长试用期或延长后超过法定上限，原则上属违法二次约定，请坚决要求删除；2）若属法定上限内经双方协商一致变更，各地裁判口径存在差异（如上海/深圳多认定违法二次约定，重庆部分行政口径允许协商变更），签约前务必结合工作地实务核实。",
    ),
    (
        "REG_SECOND_PROBATION",
        "HIGH",
        "疑似同一单位续签/调岗二次约定试用期",
        re.compile(
            r"(?:续签|续订|调岗|转岗|晋升)[^\n。；，,]{0,12}[，,]?[^\n。；，,]{0,16}(?:重新约定|再次约定|另行约定)[^\n。；，,]{0,8}试用期"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第19条第2款",
        "同一用人单位与同一劳动者只能约定一次试用期，续签或调岗均不得再次约定试用期。",
    ),
    (
        "REG_TRIPARTITE_REPLACES_CONTRACT",
        "HIGH",
        "疑似以三方/试用期协议替代正式书面劳动合同",
        re.compile(
            r"(?:三方(?:就业)?协议|就业协议|试用期协议)[^\n。；，,]{0,24}(?:替代|代替|视同)[^\n。；，,]{0,12}(?:正式)?(?:书面)?劳动合同"
            r"|(?:不再|不)(?:另行)?签订[^\n。；，,]{0,12}(?:正式)?(?:书面)?劳动合同"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第10条、第82条（入职用工满1个月未签书面劳动合同须付二倍工资差额）",
        "用人单位自用工之日起一个月内必须订立正式书面劳动合同，制式三方协议或试用期协议无法替代劳动合同。",
    ),
    (
        "REG_ASYMMETRIC_DAMAGES",
        "HIGH",
        "疑似三方违约金条款不对等（免除企业单方毁约责任）",
        re.compile(
            r"(?:甲方|公司|用人单位)(?:[^\n。；，,]{0,20}[，,])?[^\n。；，,]{0,20}(?:免除违约金|不承担(?:任何)?违约责任|(?:无需|无须)[^\n。；，,]{0,12}(?:支付|承担)(?:任何)?违约金)"
        ),
        ("offer", "tripartite"),
        "asymmetric_exempt",
        "《民法典》公平原则及校招三方违约对等实务",
        "学生解约须赔高额违约金而企业单方取消岗位却免责，属明显不对等条款；签约前强烈建议要求改为‘双方违约金对等承担’。",
    ),
    (
        "REG_SIGN_ON_HARSH_CLAWBACK",
        "HIGH",
        "疑似签字费苛刻退还条款（含被动裁员/未过试用期或按税前全额退还）",
        re.compile(
            r"(?:因任何原因离职|裁员|业务优化|未通过试用期|试用期未通过|未过试用期|试用期考核不合格|试用期不合格)[，,]?[^\n。；但]{0,35}(?:(?:退还|返还)[^\n。；，,但]{0,16}(?:签字费|签约奖|安家费)|(?:签字费|签约奖|安家费)[^\n。；，,但]{0,16}(?:退还|返还))"
            r"|(?:签字费|签约奖|安家费)[^\n。；，,]{0,40}(?:按税前全额|税前全额)[^\n。；，,]{0,12}(?:退还|返还)"
            r"|(?:按税前全额|税前全额)[^\n。；，,]{0,12}(?:退还|返还)[^\n。；，,]{0,16}(?:签字费|签约奖|安家费)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "clawback_exempt",
        "校招签字费实务（避免公司裁员反追索及倒贴个税陷阱）",
        "务必向 HR 书面沟通修改两点：1）仅限员工‘个人主动离职’时才退还，因公司裁员/业务调整/非严重违纪解除不应退还；2）须按‘未满服务期比例’且按‘税后实发金额’退还。",
    ),
    (
        "REG_INTERNSHIP_TO_PROBATION_NOTE",
        "INFO",
        "涉及实习转正后再次约定试用期（实务边界提醒）",
        re.compile(
            r"实习[^\n。；]{0,16}(?:转正|留用)[^\n。；]{0,16}(?:重新约定|另行约定|约定)[^\n。；]{0,8}试用期"
        ),
        ("offer", "tripartite", "labor_contract", "internship"),
        "general",
        "《劳动合同法》第19条第2款（实务边界及毕业年级事实劳动关系例外）",
        "普通在校实习通常属民事关系，毕业签正式劳动合同时约定试用期在司法实践中一般合法（可凭实习表现协商减免）；但若系即将毕业学生以就业留用为目的持续受劳动管理并领薪，存在被认定为事实劳动关系的例外，可进一步结合个案核实。",
    ),
    (
        "REG_PROBATION_ONLY_CONTRACT",
        "HIGH",
        "疑似先签单独试用期合同，通过后再签正式合同",
        re.compile(
            r"(?:先签|仅签|单独签订)[^\n。；]{0,10}试用期(?:合同|协议)"
            r"|试用期(?:满|考核通过)后(?:再|另行)签订正式劳动合同"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第19条第4款",
        "试用期必须包含在正式劳动合同期限内；仅约定试用期的，试用期不成立，该期限即为正式劳动合同期限。",
    ),
    (
        "REG_SALARY_SECRECY_FIRE",
        "MEDIUM",
        "疑似薪酬保密挂钩无条件开除/无偿辞退",
        re.compile(
            r"(?:薪资保密|薪酬保密|泄露薪酬|打听薪资)[^\n。；]{0,20}(?:立即开除|无条件辞退|解除劳动合同且不支付|无偿辞退)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第39条（严重违纪须经民主程序且具合理性）",
        "职场应尊重薪酬保密文化，但若条款过于宽泛且动辄无偿解除，签约时需留意其界定边界。",
    ),
    (
        "REG_SIGN_ON_CLAWBACK",
        "MEDIUM",
        "签字费/安家费存在离职退还绑定条款",
        re.compile(
            r"(?:签字费|签约奖|安家费)[^\n。；，,]{0,30}(?:退还|返还|收回)"
            r"|(?:未满|不满)[^\n。；但]{0,10}(?:主动)?离职[^\n。；但]{0,20}(?:退还|返还)[^\n。；，,]{0,12}(?:签字费|安家费)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "clawback_exempt",
        "校招签约实务（最高法《司法解释（二）》第12条服务期特殊待遇边界）",
        "务必向 HR 确认：1）是否仅限个人主动离职才退还；2）是否按未满服务期‘按比例’且按‘税后实发金额’退还，避免倒贴个税。",
    ),
    (
        "REG_ENTIRE_AGREEMENT",
        "LOW",
        "存在“整份协议”覆盖条款（前期沟通/意向书承诺在争议中存在举证或适用受限风险）",
        re.compile(
            r"取代[^\n。；]{0,16}(?:一切|此前|先前)[^\n。；]{0,16}(?:口头|书面|承诺|沟通|意向书)"
            r"|未写入本(?:合同|协议)[^\n。；]{0,16}(?:不具|无效|不作为)"
        ),
        ("tripartite", "labor_contract"),
        "general",
        "《民法典》第469条（数据电文书面形式）与合同编实务",
        "该条款在争议中可能被企业主张用以排除前期 Offer 邮件或 HR 微信沟通记录（具体效力仍须结合承诺明确性、作出主体权限及证据真实性综合判断）；为避免举证纠纷，签约前务必核对核心承诺（签字费、补贴、保底月数、公积金、考研免责）是否已写入本文件或书面补充协议。",
    ),
]


# 补充原文线索：覆盖自然语言常见改写。命中仅为线索，不替代模型逐段语义审查。
EXTRA_RAW_TEXT_PATTERNS: List[
    Tuple[str, str, str, re.Pattern[str], Tuple[str, ...], str, str, str]
] = [
    (
        "REG_CERTIFICATE_CUSTODY_AMBIGUOUS",
        "MEDIUM",
        "疑似要求将毕业/学历证件交由人事或公司统一管理（须核实原件还是复印件）",
        re.compile(
            r"(?:毕业证|学位证|学历证书?)[^\n。；]{0,16}(?:交给|交至|交到|交(?!涉)|提交给|上交给|上交|交由)[^\n。；]{0,10}(?:人事(?:部)?|人力资源部|HR|公司|行政部)[^\n。；]{0,8}(?:统一管理|管理|保管|留存)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "certificate_copy_retention_exempt",
        "《劳动合同法》第9条、第84条（原件不得扣押；复印件留存需区分）",
        "先核实所交的是原件、复印件还是电子材料。若要求交出毕业证原件并由公司持续保管，应要求删除；仅查验原件后留存复印件与扣押原件不是一回事。",
    ),
    (
        "REG_NONREFUNDABLE_WORK_CHARGE",
        "MEDIUM",
        "疑似以服装/工具/培训等名义收取入职费用（须核实是否强制及费用实质）",
        re.compile(
            r"(?:收取|缴纳|交纳|支付|扣取|扣除|收)[^\n。；]{0,16}(?:服装工具费|服装费|工服费|工装费|工具费|工具押金|装备费|入职费|培训费)[^\n。；]{0,16}(?:不退|不予退还|概不退还|不可退|不返还)"
            r"|(?:收取|缴纳|交纳|支付|扣取|扣除|收)[^\n。；]{0,16}(?:服装工具费|服装费|工服费|工装费|工具费|工具押金|装备费|入职费|培训费)[^\n。；]{0,16}\d+(?:\.\d+)?\s*元"
            r"|(?:收取|缴纳|交纳|支付|扣取|扣除|收)[^\n。；]{0,12}\d+(?:\.\d+)?\s*元[^\n。；]{0,8}(?:服装工具费|服装费|工服费|工装费|工具费|工具押金|装备费|入职费|培训费)"
            r"|(?:入职|报到|员工)[^\n。；，,]{0,6}(?:服装工具费|服装费|工服费|工装费|工具费|工具押金|装备费|入职费|培训费)[^\n。；，,]{0,16}(?:不退|不予退还|概不退还|不可退|不返还)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "work_charge_exempt",
        "《劳动合同法》第9条、第84条（若实质为用工担保/变相收取财物）；具体收费性质需核实",
        "要求 HR 说明费用用途、是否自愿购买、是否有实物交付和票据、离职是否退还。若属于入职担保、押金或以其他名义收取财物，应要求取消；不能仅凭‘服装/工具费’名称直接断言违法。",
    ),
    (
        "REG_OVERTIME_LONG_HOURS",
        "MEDIUM",
        "疑似存在超出标准工时的排班或长工时安排",
        re.compile(
            r"(?:大小周|大小星期|单双休|单休|每周工作六天|每周六天上班|做六休一|996|每天?[^。\n]{0,10}(?:早上)?\s*9\s*(?:点|:00)[^。\n]{0,18}(?:晚上)?\s*(?:9\s*点|21\s*点|21:00)|每日[^。\n]{0,10}9\s*(?:点|:00)[^。\n]{0,18}21\s*(?:点|:00))"
        ),
        ("offer", "tripartite", "labor_contract"),
        "overtime_exempt",
        "《国务院关于职工工作时间的规定》第3、5、6条；《劳动法》第36、38、39、41、43条",
        "将约定排班、实际打卡、休息时间和是否依法获批特殊工时制度结合核实。出现大小周、单休或长时间在岗只是风险线索，不能脱离实际工作时长、休息间隔及特殊工时审批直接定性违法。",
    ),
    (
        "REG_OVERTIME_INCLUDED_IN_WAGE",
        "MEDIUM",
        "疑似将加班费笼统包含在固定工资中",
        re.compile(
            # 填充字符不得跨过“不包含/未计入/不含”等否定搭配
            r"(?:加班费|加班工资|延时工资)(?:(?!(?:不|未|没有|并非)(?:应当?|得|再|予|会)?(?:包含|含|计入|包在|包干))[^\n。；]){0,14}"
            r"(?:已|均|全部|一并)?(?:包含|含在|计入|包在)[^\n。；]{0,12}(?:工资|薪酬|月薪|薪资)"
            r"|(?:工资|月薪|薪酬)(?:(?!(?:不|未|没有|并非)(?:应当?|得|再|予|会)?(?:包含|含|计入|包在|包干))[^\n。；]){0,14}"
            r"(?:包含|含有|包干)(?:(?!(?:不|未)含)[^\n。；]){0,10}(?:全部)?加班(?:费|工资)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动法》第44条；《劳动合同法》第31条",
        "要求明确正常工作时间工资、加班时长、加班工资计算基数和支付方式。不能仅凭‘工资含加班费’就直接计算违法，但笼统包干且无法区分正常工资与法定加班报酬时，存在少付加班工资风险。",
    ),
    (
        "REG_MARRIAGE_FERTILITY_RESTRICTION",
        "HIGH",
        "疑似限制员工结婚、生育或怀孕",
        re.compile(
            rf"(?:(?:一年|两年|二年|三年|四年|五年|\d+年)(?:(?!{_MARRIAGE_PROHIBIT_LEAD_RE_STR})[^\n。；，,、]){{0,8}}?)?"
            rf"{_MARRIAGE_PROHIBIT_LEAD_RE_STR}"
            rf"(?:(?!(?:但是|然而|不过|但|而且|并且|此外|另外)|{_MARRIAGE_STRICT_PROHIBIT_RE_STR}|{_MARRIAGE_TARGET_RE_STR})[^\n。；，,、]){{0,24}}?"
            rf"{_MARRIAGE_TARGET_RE_STR}"
            r"|(?:入职|服务期|合同期|聘用期|试用期)[^\n。；，,]{0,12}(?:保持|须保持|应保持|暂缓)[^\n。；，,]{0,8}(?:未婚(?:未育)?|结婚|生育|怀孕)"
            r"|(?:入职|服务期|合同期|聘用期)[^\n。；，,]{0,10}(?:如|若|一旦)[^\n。；，,]{0,8}(?:结婚|生育|怀孕|妊娠)[^\n。；]{0,20}(?:有权|可|将|即|视为|视同)[^\n。；，,]{0,12}(?:解除|辞退|解雇|违约|自动离职)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "marriage_fertility_exempt",
        "《妇女权益保障法》第43条、第44条；涉及女职工婚育后降薪、限制晋升或解除时结合第48条（按主体与用工阶段适用）",
        "若该条款作为女性招录条件或写入女职工劳动/聘用合同、服务协议，直接涉及《妇女权益保障法》禁止的婚育限制；若还因结婚、怀孕、产假或哺乳降低女职工待遇、限制晋升或辞退/单方解除，进一步核对第48条。应删除并核实是否影响录用、考核、待遇或解除；不能脱离适用主体和阶段泛化结论。",
    ),
    (
        "REG_LAST_PLACE_DISMISSAL_NO_COMP",
        "HIGH",
        "疑似以末位排名直接辞退且排除经济补偿",
        re.compile(
            r"(?:末位淘汰|排名末位|考核排名最后|绩效排名最后|绩效考核处于末位|绩效考核排名靠后|绩效排名靠后|考核结果处于末位)[^\n。；]{0,24}(?:(?:辞退|开除|解除劳动合同|淘汰)[^\n。；]{0,16})?(?:且|并且|同时|并)?[^\n。；]{0,8}(?:不支付|无需支付|无须支付|不予支付|不补偿|不赔偿|无补偿|无赔偿|不给补偿)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第40条第2项、第46条、第47条；仅在解除被认定违法时再适用第48条、第87条",
        "单纯排名末位不当然等于法定解除条件。若按‘不能胜任工作’解除，应核实培训或调岗后仍不能胜任、通知/代通知金及经济补偿等法定程序；只有具体解除被认定违法时，才根据劳动者请求适用第48条继续履行或第87条按经济补偿标准二倍支付赔偿金。不要将绩效排名直接等同于当然违法解除或固定赔偿金额。",
    ),
    (
        "REG_RESIGNATION_NOTICE_OVER_30_DAYS",
        "MEDIUM",
        "疑似约定劳动者离职需提前超过法定一般预告期通知",
        re.compile(
            r"(?:离职|辞职|解除劳动合同|提出辞职)[^\n。；]{0,18}(?:提前|预先)[^\n。；]{0,8}(?:半年|六个月|6个月|180[天日]|一百八十[天日]|三个月|3个月|九十[天日]|90[天日]|两个半月|两个月|2个月|六十[天日]|60[天日]|四十五[天日]|45[天日])"
            r"|试用期(?:内|间)?[^\n。；，,]{0,8}(?:离职|辞职|提出辞职)[^\n。；，,]{0,10}(?:提前|预先)[^\n。；，,]{0,6}(?:三十[天日]|30[天日]|十五[天日]|15[天日]|十[天日]|10[天日]|七[天日]|7[天日]|一个月|1个月)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "general",
        "《劳动合同法》第37条（一般情形提前30日书面通知；试用期提前3日通知）",
        "正式劳动合同下一般员工辞职预告期为提前30日书面通知，试用期为3日。若属于竞业、专项培训服务期或其他不同法律关系，需另行分析；建议要求将普通辞职预告条款改为法定表述。",
    ),
    (
        "REG_RESIGNATION_WAGE_DEDUCTION",
        "HIGH",
        "疑似以未满足离职通知期为由扣发整月工资",
        re.compile(
            r"(?:离职|辞职|未提前通知|未按期通知)[^\n。；]{0,28}(?:否则|不然|如未|未满|不足|违反)[^\n。；]{0,20}(?:扣除|扣发|扣掉|克扣|扣|不发|没收)[^\n。；]{0,10}(?:当月|本月|最后一个月|一个月|整月)?(?:全部)?(?:工资|薪酬)"
            r"|未提前[^\n。；，,]{0,10}(?:书面)?通知[^\n。；，,]{0,8}(?:离职|辞职)[^\n。；]{0,16}(?:扣除|扣发|扣掉|克扣|不发|没收)[^\n。；]{0,12}(?:当月|本月|最后一个月|一个月|整月)?(?:全部)?(?:工资|薪酬)"
            r"|(?:扣除|扣发|扣掉|克扣|扣)[^\n。；]{0,10}(?:当月|本月|最后一个月|整月)(?:全部)?工资[^\n。；]{0,12}(?:离职|辞职|通知)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "wage_deduction_exempt",
        "《劳动合同法》第37条；《工资支付暂行规定》第16条、第18条",
        "劳动者未提前足额通知可能引发损失赔偿争议，但不能当然约定没收整月工资。工资扣除须有法定/约定依据并受每月扣除比例和最低工资底线约束；要求删除自动扣整月工资条款。",
    ),

    (
        "REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN",
        "HIGH",
        "明确要求将毕业/学位证原件交公司统一管理并延迟归还",
        re.compile(
            r"(?:毕业证|学位证|学历证书?)(?:原件)?[^\n。；]{0,12}(?:需|须|应|必须|要)?(?:交给|交由|交|提交|上交|交至|交到)[^\n。；]{0,10}(?:人事(?:部)?|人力资源部|HR|公司|行政部)[^\n。；]{0,10}(?:统一管理|统一保管|保管|代管)[^\n。；]{0,24}(?:离职|转正|试用期满|考核通过)[^\n。；]{0,8}(?:再领|领回|归还|退还)"
        ),
        ("offer", "tripartite", "labor_contract"),
        "certificate_copy_retention_exempt",
        "《劳动合同法》第9条、第84条",
        "原文已明确是毕业/学位证原件，且要求公司持续管理至转正或离职后才返还，不属于核验原件后留存复印件。正式劳动关系下不得以试用期或转正为由扣押有效证件；应删除该约定。",
    ),
    (
        "REG_UNILATERAL_WAGE_CHANGE",
        "HIGH",
        "疑似授权公司未经员工协商或书面同意单方调整岗位/薪酬",
        re.compile(
            r"(?:公司|甲方|用人单位)[^\n。；]{0,16}(?:可|有权|可以|能够)[^\n。；]{0,16}(?:调整|调岗|调薪)[^\n。；]{0,24}(?:岗位|工作岗位|薪酬|工资)[^\n。；]{0,24}(?:无需|无须|不需要|不用|不必)[^\n。；]{0,10}(?:员工|乙方)?(?:书面)?同意"
            r"|(?:公司|甲方|用人单位)[^\n。；]{0,16}(?:可|有权|可以|能够)[^\n。；]{0,16}(?:根据[^。\n]{0,16})?(?:随时|任意|自行)?调整[^。\n]{0,24}(?:岗位和薪酬|岗位及薪酬|工作岗位和工资|工作岗位及工资)[^。\n]{0,16}(?:无需|无须|不需要|不用|不必)[^。\n]{0,10}(?:员工|乙方)?(?:书面)?同意"
            r"|(?:公司|甲方|用人单位)[^\n。；]{0,12}(?:无需|无须|不需要|不用|不必)[^\n。；]{0,10}(?:员工|乙方)?(?:书面)?同意[^。；]{0,20}(?:调岗|调薪|调整岗位|调整薪酬)"
            r"|(?:公司|甲方|用人单位)[^\n。；]{0,12}(?:调整|调岗|调薪)[^\n。；]{0,12}(?:员工|乙方)?[^\n。；]{0,12}(?:岗位|薪酬|工资)[^\n。；]{0,20}(?:无需|无须|不需要|不用|不必)[^\n。；]{0,10}(?:员工|乙方)?(?:书面)?同意"
        ),
        ("labor_contract",),
        "transfer_exempt",
        "《劳动合同法》第35条（劳动合同变更须协商一致并采用书面形式）",
        "该条款同时授权单方调整岗位和薪酬，并明确排除员工书面同意，属于高风险单方变更授权。应要求删除“无需同意”部分，任何劳动合同约定内容变更均应依法协商并书面确认；合理用工管理与单方降薪/变更合同内容需区分。",
    ),
]


def _add_finding(
    findings: List[Dict[str, Any]],
    *,
    rule_id: str,
    severity: str,
    category: str,
    title: str,
    detail: str,
    law_ref: str,
    evidence: Optional[str],
    suggestion: str,
    source_type: str = "structured_rule",
    risk_nature: Optional[str] = None,
) -> None:
    resolved_nature = risk_nature or RULE_RISK_NATURE.get(rule_id, "financial_performance")
    findings.append(
        {
            "rule_id": rule_id,
            "source_type": source_type,
            "severity": severity,
            "risk_nature": resolved_nature,
            "risk_nature_label": RISK_NATURE_LABELS.get(resolved_nature, resolved_nature),
            "category": category,
            "title": title,
            "detail": detail,
            "law_ref": law_ref,
            "evidence": evidence or "（请在原文中核对对应条款）",
            "suggestion": suggestion,
        }
    )


# 工时排班的否定语境：否定词必须紧邻匹配点（可带“要求员工/实行/安排”等动词及并列排班词）
OVERTIME_NEGATED_PREFIX_RE = re.compile(
    r"(?:不实行|不采用|不安排|不存在|不执行|不推行|没有|并无|绝无|无|取消|杜绝|拒绝|反对|抵制|禁止|不得|严禁|绝不|不搞|不设|并非|不是|无需|不会)"
    r"(?:任何)?(?:要求(?:员工|乙方|劳动者)?)?(?:实行|安排|执行|采用|推行|进行|以)?(?:任何)?"
    r"(?:(?:单休|单双休|大小周|大小星期|996|做六休一)(?:工作制|制度|制)?(?:[、或和及]|或者))*\s*$"
)
OVERTIME_FORCED_RE = re.compile(r"(?:不得不|不能不|无法不)")
OVERTIME_REVOKED_SUFFIX_RE = re.compile(r"(?:工作制|制度|制)?(?:现?已经?)?(?:取消|废止)")
OVERTIME_NON_WORK_CONTEXT_RE = re.compile(
    r"(?:班车|通勤车|接驳车|食堂|餐厅|咖啡厅|健身房|活动室|门禁|电梯|物业|快递|发车|营业时间|开放时间|供应时间)"
)


def _max_legal_probation_months(
    term_type: Optional[str], term_months: Optional[float]
) -> Optional[int]:
    """依据《劳动合同法》第19条返回法定试用期上限月数。"""
    if term_type == "task_based":
        return 0
    if term_type == "open_ended":
        return 6
    if term_type == "fixed" and term_months is not None:
        if term_months < 3:
            return 0
        if term_months < 12:
            return 1
        if term_months < 36:
            return 2
        return 6
    return None


def _match_comma_bounded_span(clause: str, match: re.Match[str]) -> str:
    """截取覆盖当前匹配的首尾逗号分句区间，避免前半句豁免表述穿透到后半句违规条款。"""
    left_sep = max(clause.rfind("，", 0, match.start()), clause.rfind(",", 0, match.start()))
    start = left_sep + 1 if left_sep != -1 else 0
    right_candidates = [pos for pos in (clause.find("，", match.end()), clause.find(",", match.end())) if pos != -1]
    end = min(right_candidates) if right_candidates else len(clause)
    return clause[start:end]


def _is_clause_exempt(clause: str, match: re.Match[str], negation_mode: str) -> bool:
    """分句级语义防误报判定：严格限定在当前分句/转折后有效区段内检查豁免，防止复合句豁免穿透漏报。"""
    match_start = match.start()
    prefix = clause[:match_start]
    comma_parts = re.split(r"[，,]", prefix)
    raw_sub_prefix = comma_parts[-1]
    prev_comma_part = comma_parts[-2].strip() if len(comma_parts) >= 2 else ""
    # 无逗号转折（如“原则上不扣押证件但试用期内须统一保管”）同样切断前置否定
    subclause_prefix = ADVERSATIVE_SPLIT_RE.split(raw_sub_prefix)[-1]
    # 剔除匹配点之前已出现的转折词之前的旧语境（如“原则上协商一致，但公司有权单方调岗”）
    active_after_adversative = ADVERSATIVE_SPLIT_RE.split(prefix)[-1] + clause[match_start:]
    has_prev_prohibition_adv = (
        bool(TRAILING_PROHIBITION_ADV_RE.search(prev_comma_part))
        and not ADVERSATIVE_SPLIT_RE.search(raw_sub_prefix)
    )

    match_text = match.group(0)
    m_int = VERB_ANCHORED_NEGATION_RE.search(match_text)
    has_clean_internal_prohibition = bool(
        m_int
        and not DOUBLE_NEGATION_RE.search(match_text)
        and not ADVERSATIVE_SPLIT_RE.search(match_text[m_int.end() :])
    )

    if negation_mode == "overtime_exempt":
        if ("点" in match_text or ":00" in match_text) and OVERTIME_NON_WORK_CONTEXT_RE.search(
            _match_comma_bounded_span(clause, match)
        ):
            return True
        if DOUBLE_NEGATION_RE.search(subclause_prefix) or OVERTIME_FORCED_RE.search(subclause_prefix):
            return False
        return bool(
            OVERTIME_NEGATED_PREFIX_RE.search(subclause_prefix)
            or OVERTIME_REVOKED_SUFFIX_RE.match(clause[match.end() :])
            or has_prev_prohibition_adv
        )

    if negation_mode == "general":
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        if has_clean_internal_prohibition:
            return True
        return bool(
            GENERAL_NEGATION_RE.search(subclause_prefix)
            or DIRECT_PREFIX_NEGATION_RE.search(subclause_prefix)
            or has_prev_prohibition_adv
        )
    if negation_mode == "withhold_exempt":
        local_span = _match_comma_bounded_span(clause, match)
        if WITHHOLD_VERIFY_RETURN_EXEMPT_RE.search(local_span) and not WITHHOLD_DELAYED_OR_NEGATED_RETURN_RE.search(
            local_span
        ):
            return True
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        if has_clean_internal_prohibition and not WITHHOLD_NEGATED_SELF_OR_RETURN_RE.search(match_text):
            return True
        return bool(
            GENERAL_NEGATION_RE.search(subclause_prefix)
            or DIRECT_PREFIX_NEGATION_RE.search(subclause_prefix)
            or has_prev_prohibition_adv
        )
    if negation_mode == "deposit_exempt":
        local_span = _match_comma_bounded_span(clause, match)
        if DEPOSIT_REIMBURSE_EXEMPT_RE.search(local_span) and not DEPOSIT_ILLEGAL_OVERRIDE_RE.search(
            local_span
        ):
            return True
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        return bool(
            GENERAL_NEGATION_RE.search(subclause_prefix)
            or DIRECT_PREFIX_NEGATION_RE.search(subclause_prefix)
            or has_prev_prohibition_adv
        )
    if negation_mode == "transfer_exempt":
        if NEGATED_CONSENT_RE.search(active_after_adversative):
            return False
        if TRAILING_FORCE_OVERRIDE_RE.search(clause[match.end() :]):
            return False
        if TRANSFER_CONSENT_RE.search(active_after_adversative):
            return True
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        return bool(
            GENERAL_NEGATION_RE.search(subclause_prefix)
            or DIRECT_PREFIX_NEGATION_RE.search(subclause_prefix)
            or has_prev_prohibition_adv
        )
    if negation_mode == "social_insurance_exempt":
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        if META_NEGATION_RE.search(subclause_prefix):
            return True
        # 合法条款：“社会保险费中个人应承担部分由乙方自行承担”绝不误报
        local_span = _match_comma_bounded_span(clause, match)
        if SOCIAL_PERSONAL_SHARE_RE.search(local_span) and not SOCIAL_ILLEGAL_OVERRIDE_RE.search(
            local_span
        ):
            return True
        return False
    if negation_mode == "meta_only":
        if DOUBLE_NEGATION_RE.search(subclause_prefix):
            return False
        return bool(META_NEGATION_RE.search(subclause_prefix))
    if negation_mode == "marriage_fertility_exempt":
        # 取当前匹配点所在分句；只有逗号后紧接纯枚举婚育词（如“结婚，生育而...”而非“生育后公司...”）才视为枚举延续。
        left_sep = max(clause.rfind("，", 0, match.start()), clause.rfind(",", 0, match.start()))
        local_start = left_sep + 1 if left_sep != -1 else 0
        cursor = match.end()
        local_end = len(clause)
        while True:
            next_seps = [
                pos for pos in (clause.find("，", cursor), clause.find(",", cursor))
                if pos != -1
            ]
            if not next_seps:
                break
            sep = min(next_seps)
            target_after_sep = MARRIAGE_TARGET_ENUM_CONT_RE.match(clause[sep + 1 :])
            if not target_after_sep:
                local_end = sep
                break
            cursor = sep + 1 + target_after_sep.end()

        scoped_prefix = clause[local_start : match.start()]
        scoped_suffix = clause[match.end() : local_end]
        current_prefix = MARRIAGE_SCOPE_SPLIT_RE.split(scoped_prefix)[-1]
        current_suffix = MARRIAGE_SCOPE_SPLIT_RE.split(scoped_suffix)[0]
        match_rel_start = len(current_prefix)
        match_rel_end = match_rel_start + len(match.group(0))
        current_context = current_prefix + match.group(0) + current_suffix

        # 保护性模式必须真正覆盖当前匹配区间（start <= match_rel_start 且 end >= match_rel_end），
        # 杜绝同句相邻或顿号并列的保护语句把另一条真正的婚育限制洗白。
        for prot_re in (
            MARRIAGE_PROTECTIVE_RESTRICTION_RE,
            MARRIAGE_PROTECTIVE_REQUIREMENT_RE,
            MARRIAGE_PROTECTIVE_RECRUIT_RE,
            MARRIAGE_PROTECTIVE_ADVERSE_RE,
            MARRIAGE_PROTECTIVE_BENEFIT_RE,
        ):
            for m_prot in prot_re.finditer(current_context):
                if m_prot.start() <= match_rel_start and m_prot.end() >= match_rel_end:
                    return True
        return False
    if negation_mode == "certificate_copy_retention_exempt":
        local_span = _match_comma_bounded_span(clause, match)
        keeps_copy = bool(re.search(r"(?:复印件|扫描件)", local_span))
        explicitly_withholds_original = bool(
            re.search(r"原件(?:(?!复印件|扫描件)[^\n。；，,]){0,18}(?:扣押|扣留|暂扣|统一保管|统一管理|交由(?:人事|公司|行政)|(?:需|须|必须)?交(?:给|由|至)?(?:人事|公司)|保管至|不予退还|不得退还)", local_span)
        )
        return keeps_copy and not explicitly_withholds_original
    if negation_mode == "wage_deduction_exempt":
        local_span = _match_comma_bounded_span(clause, match)
        return bool(re.search(r"(?:不得|禁止|严禁|不应|不能|不可|不予|无权)[^\n。；，,]{0,10}(?:扣发|扣除|克扣|没收)", local_span))
    if negation_mode == "work_charge_exempt":
        local_span = _match_comma_bounded_span(clause, match)
        voluntary_purchase = bool(re.search(r"(?:自愿|自主|可选择|可以选择|员工可自行|按需)[^\n。；，,]{0,24}(?:购买|选购|采购)", local_span))
        mandatory_entry_fee = bool(re.search(r"(?:必须|强制|作为入职条件|不交(?:费|钱)?不予?录用|不交(?:费|钱)?不能入职|概不退还|不予退还|入职[^\n。；，,]{0,12}(?:须|必须|需|应当)[^\n。；，,]{0,8}(?:缴纳|交纳|支付|交|缴))", local_span))
        return voluntary_purchase and not mandatory_entry_fee
    if negation_mode == "asymmetric_exempt":
        # 按逗号并列连词（且/并/同时）及转折词切分，防止前半句“不可抗力”穿透到后半句“且甲方任意解约免责”
        conj_split_active = re.split(r"[，,]\s*(?:且|并且|同时|另外)", prefix)[-1] + clause[match_start:]
        scoped = (
            conj_split_active
            if len(conj_split_active) < len(active_after_adversative)
            else active_after_adversative
        )
        # 优先执行企业单方毁约反豁免，绝不允许被前置句内禁止词或不可抗力顺带洗白
        if ASYMMETRIC_ABUSIVE_OVERRIDE_RE.search(scoped):
            return False
        if ASYMMETRIC_INTERNAL_PROHIBITION_RE.search(match_text) and not DOUBLE_NEGATION_RE.search(
            match_text
        ):
            return True
        if ASYMMETRIC_EXEMPT_RE.search(scoped):
            return True
        return bool(META_NEGATION_RE.search(subclause_prefix))
    if negation_mode == "clawback_exempt":
        # 仅在当前匹配所在的逗号分句区间内判定豁免，同时截断匹配前后的转折与并列连词（防后置“且不得免除退还”或“但裁员除外无需退还”穿透）
        local_span = _match_comma_bounded_span(clause, match)
        left_sep = max(clause.rfind("，", 0, match_start), clause.rfind(",", 0, match_start))
        span_start = left_sep + 1 if left_sep != -1 else 0
        rel_start = match_start - span_start
        rel_end = match.end() - span_start
        before_part = ADVERSATIVE_SPLIT_RE.split(local_span[:rel_start])[-1]
        after_part = re.split(r"(?:但是|但|然而|不过|除外|否则|并且|且)", local_span[rel_end:])[0]
        tight_span = before_part + local_span[rel_start:rel_end] + after_part
        if CLAWBACK_CONDITIONAL_DENIAL_RE.search(tight_span):
            return False
        return bool(CLAWBACK_EXEMPT_RE.search(tight_span))
    return False


def scan_raw_text(
    raw_text_payload: Dict[str, Any], doc_type: str, findings: List[Dict[str, Any]]
) -> None:
    """对段落 JSON 执行分句级 + 跨行边界拼接高危线索扫描（精确段落 ID 集合去重，杜绝子串冲突）。"""
    if not isinstance(raw_text_payload, dict):
        return
    paragraphs = raw_text_payload.get("paragraphs", [])
    if not isinstance(paragraphs, list):
        return

    existing_rule_ids = {f["rule_id"] for f in findings}
    hits_by_rule: Dict[str, Dict[str, Any]] = {}

    # 构造扫描单元：(unit_pid, unit_pid_set, clauses, page_num)
    # 1）每个自然段按句末标点切分；
    # 2）若前段未以句末标点结尾且非表格相邻行，仅拼接“前段末分句 + 后段首分句”以捕捉 PDF 断行
    scan_units: List[Tuple[str, Tuple[str, ...], List[str], Optional[int]]] = []
    for para in paragraphs:
        if not isinstance(para, dict):
            continue
        pid = str(para.get("id", "P?"))
        text = para.get("text", "")
        page = para.get("page")
        if isinstance(text, str) and text.strip():
            clauses = [c.strip() for c in CLAUSE_SPLIT_RE.split(text) if c.strip()]
            if clauses:
                scan_units.append((pid, (pid,), clauses, page))

    for i in range(len(paragraphs) - 1):
        p1, p2 = paragraphs[i], paragraphs[i + 1]
        if not isinstance(p1, dict) or not isinstance(p2, dict):
            continue
        t1, t2 = p1.get("text", ""), p2.get("text", "")
        if isinstance(t1, str) and isinstance(t2, str) and t1.strip() and t2.strip():
            # 任一行属于表格行（含 " | " 分隔）或前段以冒号结尾的标题行时，不跨行拼接避免表格/标题假阳性
            if " | " in t1 or " | " in t2 or re.search(r"[：:]$", t1.strip()):
                continue
            if not re.search(r"[。；！？]$", t1.strip()):
                c1_list = [c.strip() for c in CLAUSE_SPLIT_RE.split(t1) if c.strip()]
                c2_list = [c.strip() for c in CLAUSE_SPLIT_RE.split(t2) if c.strip()]
                if c1_list and c2_list:
                    pid1 = str(p1.get("id", "P?"))
                    pid2 = str(p2.get("id", "P?"))
                    joined_clause = c1_list[-1] + c2_list[0]
                    scan_units.append(
                        (f"{pid1}-{pid2}", (pid1, pid2), [joined_clause], p1.get("page"))
                    )

    for unit_pid, unit_pids, clauses, page_num in scan_units:
        unit_pid_set = set(unit_pids)
        loc_tag = f"[{unit_pid} / 第{page_num}页]" if page_num is not None else f"[{unit_pid}]"
        for clause in clauses:
            for (
                rule_id,
                severity,
                title,
                pattern,
                doc_types,
                neg_mode,
                law_ref,
                advice,
            ) in (RAW_TEXT_PATTERNS + EXTRA_RAW_TEXT_PATTERNS):
                if doc_type not in doc_types:
                    continue
                for match in pattern.finditer(clause):
                    if _is_clause_exempt(clause, match, neg_mode):
                        continue
                    eff_rule_id = rule_id
                    eff_severity = severity
                    eff_title = title
                    eff_law_ref = law_ref
                    eff_advice = advice
                    eff_risk_nature: Optional[str] = None
                    # 严格区分劳动关系与普通民事实习/三方入职前民事预约的《劳动合同法》第2条、第9条适用边界
                    if rule_id == "REG_WITHHOLD_ID":
                        if doc_type == "internship":
                            eff_risk_nature = "career_rights"
                            eff_title = "疑似要求扣押或代管证件原件（普通民事实习属高危权益风险，劳动关系性质待核实）"
                            eff_law_ref = (
                                "个人证件保护与民事合同公平原则（依据《劳动合同法》第2条，普通在校生实习通常属民事关系，"
                                "不机械直接套用第9条；若系毕业年级构成事实劳动关系则受《劳动合同法》第9条、第84条强制约束，劳动关系性质待核实）"
                            )
                            eff_advice = (
                                "无论是否构成劳动关系，实习单位均不应扣押或代为保管学生证、毕业证等个人有效证件原件，"
                                "仅可核验后留存复印件；请先核实实习是否构成事实劳动关系并要求删除该条款。"
                            )
                        elif doc_type == "tripartite":
                            eff_risk_nature = "career_rights"
                            eff_title = "疑似要求扣押或代管证件原件（三方预约阶段属高危权益风险，入职建立用工后违法）"
                            eff_law_ref = (
                                "民事预约公平原则及《劳动合同法》第2条、第9条、第84条（三方协议入职前通常属民事预约，"
                                "入职建立劳动关系后严禁扣押证件原件，具体适用须结合是否已实际用工核实）"
                            )
                            eff_advice = (
                                "入职报到前及入职后企业均不应扣押或代为保管个人证件原件，仅可查验后留存复印件；请要求删除该条款。"
                            )
                    elif rule_id == "REG_DEPOSIT":
                        if doc_type == "internship":
                            eff_risk_nature = "financial_performance"
                            eff_title = "疑似要求收取押金、保证金或担保财物（普通民事实习属高危财物担保/履约风险，劳动关系性质待核实）"
                            eff_law_ref = (
                                "《民法典》公平原则及财物担保/履约风险实务（依据《劳动合同法》第2条，普通在校生实习通常属民事关系，"
                                "不机械直接套用第9条；若系毕业年级构成事实劳动关系则适用《劳动合同法》第9条、第84条，劳动关系性质待核实）"
                            )
                            eff_advice = (
                                "切勿向实习单位缴纳任何形式的入职押金、培训保证金或担保财物；请先核实实习关系性质并坚决要求删除收费条款。"
                            )
                        elif doc_type == "tripartite":
                            eff_risk_nature = "financial_performance"
                            eff_title = "疑似要求收取押金、保证金或担保财物（三方阶段属高危财物担保风险，入职建立用工后违法）"
                            eff_law_ref = (
                                "民事预约公平原则及《劳动合同法》第2条、第9条、第84条（三方协议入职前通常属民事预约，"
                                "入职招用建立劳动关系后严禁以任何名义收取财物或要求担保，具体适用须结合用工状态核实）"
                            )
                            eff_advice = (
                                "切勿在三方签约或入职报到阶段缴纳任何形式的押金、保证金或担保财物，请要求删除该条款。"
                            )
                    elif rule_id == "REG_INTERNSHIP_TO_PROBATION_NOTE" and doc_type == "internship":
                        eff_risk_nature = "career_rights"
                    # 区分“单方延长试用期（HIGH）”与“双方协商一致延长试用期（MEDIUM 地区口径差异核实）”
                    if rule_id == "REG_EXTEND_PROBATION":
                        # 仅允许当前逗号分句内出现“协商一致”或紧邻前逗号分句是纯“经双方协商一致”前缀（不含前一条延长动作）时降级；
                        # 同时只要当前逗号分句或转折后上下文含任何单方/“视为同意延长”表述，绝不降级为 MEDIUM！
                        local_span = _match_comma_bounded_span(clause, match)
                        prefix_before_m = clause[: match.start()]
                        comma_parts_m = re.split(r"[，,]", prefix_before_m)
                        prev_comma_m = comma_parts_m[-2].strip() if len(comma_parts_m) >= 2 else ""
                        pure_mutual_lead = bool(
                            MUTUAL_EXTEND_RE.search(prev_comma_m)
                            and prev_comma_m.endswith("协商一致")
                            and not re.search(r"(?:延长|顺延)", prev_comma_m)
                            and not ADVERSATIVE_SPLIT_RE.search(comma_parts_m[-1])
                        )
                        scoped_ctx = ADVERSATIVE_SPLIT_RE.split(prefix_before_m)[-1] + clause[match.start() :]
                        has_mutual = bool(MUTUAL_EXTEND_RE.search(local_span) or pure_mutual_lead)
                        has_unilateral = bool(
                            UNILATERAL_EXTEND_RE.search(local_span)
                            or UNILATERAL_EXTEND_RE.search(scoped_ctx)
                        )
                        if has_mutual and not has_unilateral:
                            eff_rule_id = "REG_EXTEND_PROBATION_MUTUAL"
                            eff_severity = "MEDIUM"
                            eff_title = "疑似约定协商延长试用期（须核实是否超法定上限及工作地司法口径）"
                            eff_law_ref = "《劳动合同法》第19条第2款（法定上限内协商延长存在地区司法/行政口径差异）"
                            eff_advice = (
                                "1）若延长后总时长超过第19条第1款法定上限，超期部分明确违法无效；"
                                "2）若在法定上限内经双方协商变更，各地口径存在差异（如上海、深圳宝安法院多认定违法二次约定，重庆人社部分口径允许协商变更），"
                                "签约前请结合工作地裁判口径审慎评估，建议明确不延长试用期。"
                            )
                    bucket = hits_by_rule.setdefault(
                        eff_rule_id,
                        {
                            "severity": eff_severity,
                            "title": eff_title,
                            "law_ref": eff_law_ref,
                            "advice": eff_advice,
                            "risk_nature": eff_risk_nature,
                            "covered_pids": set(),
                            "loc_tags": [],
                            "matches": [],
                            "evidences": [],
                        },
                    )
                    # 精确集合交集去重：若单段 P12 已命中，不因 P11-P12 重复记录，也不因 "P1" in "[P12]" 误吞 P1-P2
                    if not (unit_pid_set & bucket["covered_pids"]):
                        bucket["covered_pids"].update(unit_pid_set)
                        bucket["loc_tags"].append(loc_tag)
                        bucket["matches"].append(match.group(0))
                        bucket["evidences"].append(f"{loc_tag} {clause}")
                    # 若当前命中仅是协商延长，继续扫描该句后续是否存在“但甲方有权单方延长”
                    if eff_rule_id != "REG_EXTEND_PROBATION_MUTUAL":
                        break

    if "REG_SIGN_ON_HARSH_CLAWBACK" in hits_by_rule:
        hits_by_rule.pop("REG_SIGN_ON_CLAWBACK", None)
    if "REG_EXTEND_PROBATION" in hits_by_rule:
        hits_by_rule.pop("REG_EXTEND_PROBATION_MUTUAL", None)
    if "REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN" in hits_by_rule:
        hits_by_rule.pop("REG_CERTIFICATE_CUSTODY_AMBIGUOUS", None)
    if "PROBATION_ONLY_ILLEGAL" in existing_rule_ids:
        hits_by_rule.pop("REG_PROBATION_ONLY_CONTRACT", None)

    for rule_id, info in hits_by_rule.items():
        loc_str = "、".join(info["loc_tags"][:2])
        matched_str = " / ".join(f"“{m}”" for m in info["matches"][:2])
        _add_finding(
            findings,
            rule_id=rule_id,
            severity=info["severity"],
            category="raw_text_clause",
            title=info["title"],
            detail=f"【原文线索，请结合上下文复核】在 {loc_str} 命中高危表述：{matched_str}。",
            law_ref=info["law_ref"],
            evidence=" | ".join(info["evidences"][:2]),
            suggestion=info["advice"],
            source_type="raw_text_clue",
            risk_nature=info.get("risk_nature"),
        )


def _evaluate_coverage(
    doc: Dict[str, Any], raw_text_scanned: bool, *, raw_text_empty: bool = False
) -> Dict[str, Any]:
    """评估本次审查的信息完整度，杜绝信息缺失/空壳文件误判为“整体合规”。"""
    doc_type = doc["doc_type"]
    checked: List[str] = []
    missing: List[str] = []

    if doc_type == "internship":
        it = doc.get("internship_terms") or {}
        dim_map = [
            ("商业意外险保障", it.get("has_commercial_insurance") is not None),
            ("实习违约金条款", doc.get("liquidated_damages_amount") is not None),
            ("提前离职通知天数", it.get("notice_days") is not None),
            ("实习转正书面口径", it.get("conversion_written") is not None),
            ("日薪/津贴标准", it.get("daily_salary") is not None or doc.get("base_monthly_salary") is not None),
        ]
        min_sufficient = 3
    elif doc_type == "hr_promise":
        meta_keys = {"doc_type", "company_name", "role", "city", "evidence"}
        has_any_promise = any(
            doc.get(k) is not None for k in doc.keys() if k not in meta_keys
        )
        dim_map = [("口头/微信承诺项", has_any_promise)]
        min_sufficient = 1
    else:
        nc = doc.get("non_compete_clause")
        has_nc_info = isinstance(nc, dict) and nc.get("exists") is not None
        term_type = doc.get("contract_term_type")
        term_months = doc.get("contract_term_months")
        prob_months = doc.get("probation_months")
        has_term = (term_type in ("open_ended", "task_based")) or (term_months is not None)
        has_probation_verifiable = (
            (has_term and prob_months is not None)
            or (prob_months == 0)
            or (term_type == "probation_only")
        )
        has_salary_split_info = doc.get("base_monthly_salary") is not None and (
            doc.get("fixed_base_monthly_salary") is not None
            or doc.get("performance_monthly_salary") is not None
        )
        dim_map = [
            ("合同期限与试用期时长", has_probation_verifiable),
            (
                "转正月薪与试用期薪资",
                doc.get("base_monthly_salary") is not None
                and (
                    doc.get("probation_monthly_salary") is not None
                    or doc.get("probation_salary_ratio") is not None
                    or prob_months == 0
                ),
            ),
            ("薪资结构（底薪/绩效拆分）", has_salary_split_info),
            (
                "住房公积金缴存标准",
                doc.get("housing_fund_rate") is not None
                or doc.get("housing_fund_employee_rate") is not None
                or doc.get("housing_fund_base") is not None,
            ),
            ("离职/解约违约金条款", doc.get("liquidated_damages_amount") is not None),
            ("竞业限制条款", has_nc_info),
        ]
        if doc_type == "tripartite":
            dim_map.append(
                ("考研/考公解约免责条款", doc.get("grad_school_civil_service_waiver") is not None)
            )
        min_sufficient = 4

    for label, ok in dim_map:
        (checked if ok else missing).append(label)
    if doc_type == "hr_promise":
        if raw_text_scanned:
            checked.append("对话原文已留档（非语义审查）")
        elif raw_text_empty:
            missing.append("对话原文内容为空（已传 --raw-text 但未提取到非空段落）")
        missing.append("对话原文逐段语义复核（须由 Skill 模型完成）")
    elif raw_text_scanned:
        checked.append("原文有限规则正则初筛（非完整语义审查）")
        missing.append("原文逐段语义复核（须由 Skill 模型完成；正则零命中不代表无风险）")
    elif raw_text_empty:
        missing.append("原文全文高危条款扫描（已传 --raw-text 但未提取到非空文本，疑似纯图片/扫描件）")
    else:
        missing.append("原文全文高危条款扫描（未提供 --raw-text）")

    # 统计结构化业务维度（不含 raw_text_scan）覆盖数，并强制拆分结构化完整度与原文扫描完整度
    structured_checked_cnt = sum(1 for _, ok in dim_map if ok)
    if structured_checked_cnt >= min_sufficient:
        structured_level = "sufficient"
    elif structured_checked_cnt >= 1:
        structured_level = "partial"
    else:
        structured_level = "insufficient"

    if doc_type == "hr_promise":
        raw_text_level = (
            "archived_dialogue"
            if raw_text_scanned
            else ("empty_text" if raw_text_empty else "not_applicable")
        )
        level = "insufficient" if structured_level == "insufficient" else "partial"
    else:
        raw_text_level = (
            "scanned"
            if raw_text_scanned
            else ("empty_text" if raw_text_empty else "not_scanned")
        )
        # 脚本只做有限规则初筛，不具备逐段语义审查能力；未经模型逐段复核，综合完整度不得为 sufficient。
        if structured_level == "insufficient":
            level = "insufficient"
        else:
            level = "partial"

    cap_lookup = lookup_housing_fund_cap(doc.get("city"), doc.get("housing_fund_policy_year"))
    external_unverified = [
        "用人单位所在地现行法定最低工资标准（需结合当地人社部门最新公告人工核对）",
        (
            f"{cap_lookup[0]} {doc.get('housing_fund_policy_year')} 年度公积金月缴存基数上限 {cap_lookup[1]:,.0f} 元已匹配官方来源；仍需核实上一自然年度工资总额、适用缴存期间和实际缴存记录"
            if cap_lookup
            else "当地住房公积金缴存基数上下限（城市或缴存年度缺失/未收录，需人工核对当地公积金中心最新公告）"
        ),
        "企业内部《员工手册》、试用期录用条件公示文件及月度绩效考核细则",
    ]
    return {
        "completeness_level": level,
        "structured_completeness": structured_level,
        "raw_text_completeness": raw_text_level,
        "structured_checked_count": structured_checked_cnt,
        "structured_total_count": len(dim_map),
        "checked_dimensions": checked,
        "missing_dimensions": missing,
        "external_unverified": external_unverified,
        "raw_text_scan_method": (
            "archived_only" if doc_type == "hr_promise" else ("limited_regex_only" if raw_text_scanned else "not_run")
        ),
        "semantic_review_required": True,
        "semantic_review_status": "pending_model_review",
        "zero_regex_hits_means_safe": False,
    }


def audit_document(
    raw_doc: Any, raw_text_payload: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """执行完整确定性合规校验，返回结构化审计结果、审查完整度及 Markdown 摘要。"""
    doc = validate_document(raw_doc)
    has_nonempty_raw_text = False
    raw_text_empty = False
    if raw_text_payload is not None:
        if not isinstance(raw_text_payload, dict) or not isinstance(
            raw_text_payload.get("paragraphs"), list
        ):
            raise SchemaValidationError(
                [
                    "--raw-text 必须为 extract_text.py 输出的含 paragraphs 列表的 JSON 对象"
                    "（请检查是否误传了结构化合同 JSON）"
                ]
            )
        has_nonempty_raw_text = any(
            isinstance(p, dict) and isinstance(p.get("text"), str) and bool(p["text"].strip())
            for p in raw_text_payload["paragraphs"]
        )
        raw_text_empty = not has_nonempty_raw_text
    doc_type: str = doc["doc_type"]
    ev: Dict[str, str] = doc.get("evidence") or {}
    findings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {
        "probation_legal_max_months": None,
        "probation_effective_salary": None,
        "probation_effective_ratio": None,
        "probation_first_year_loss": None,
        "fixed_base_ratio": None,
        "housing_fund_annual_underpayment_gap": None,
    }

    if doc_type == "hr_promise":
        _add_finding(
            findings,
            rule_id="HR_PROMISE_NON_BINDING",
            severity="INFO",
            category="promise",
            title="HR 微信/口头承诺效力须综合判断，不能当然替代正式书面劳动合同",
            detail=(
                "依据《民法典》第469条与《劳动合同法》第10条，HR 微信、邮件及口头承诺的效力应结合承诺内容是否明确、"
                "作出主体是否具有相应权限、双方是否达成合意及证据真实性综合判断：相关记录可能构成合同内容或重要证据，"
                "但不当然替代依法应订立的正式书面劳动合同；建议配合 compare_offers.py --mode diff --promises 逐项核对关键待遇是否已落入正式协议。"
            ),
            law_ref="《民法典》第469条（数据电文书面形式）、《劳动合同法》第10条（书面劳动合同）",
            evidence=ev.get("other") or ev.get("salary"),
            suggestion="请留存完整微信/邮件原始记录，并要求企业将关键承诺写入 Offer 正式附件、企业官方邮箱确认函或三方补充协议。",
        )
        return _finalize_report(
            doc,
            findings,
            metrics,
            raw_text_scanned=has_nonempty_raw_text,
            raw_text_empty=raw_text_empty,
        )

    if doc_type == "internship":
        it = doc.get("internship_terms") or {}
        if it.get("has_commercial_insurance") is False:
            _add_finding(
                findings,
                rule_id="INTERN_NO_INSURANCE",
                severity="MEDIUM",
                category="internship",
                title="明确不购买商业意外险，实习生人身风险自担",
                detail=(
                    "普通在校生教学/社会实践实习一般属民事关系，商业意外险无法定全国强制购买要求（但注意：若系即将毕业学生以就业留用为目的持续受劳动管理并领薪，司法实践中存在被认定为事实劳动关系的例外）。"
                    "因常规实习无工伤保险，协议明确不购置商业意外险且要求意外由实习生自担，人身保障风险较高。"
                ),
                law_ref="实习协议民事关系实务与毕业年级事实劳动关系例外提示",
                evidence=ev.get("insurance") or ev.get("other"),
                suggestion="礼貌询问 HR 是否提供团体商业意外险/雇主责任险，拒绝‘一切意外概由实习生自负’的绝对免责，必要时自行配置短期意外险。",
            )
        elif it.get("has_commercial_insurance") is None and it:
            _add_finding(
                findings,
                rule_id="INTERN_INSURANCE_UNSPECIFIED",
                severity="LOW",
                category="internship",
                title="未注明是否提供商业意外险",
                detail="协议未提及公司是否为实习生购买商业意外险或雇主责任险。",
                law_ref="实习协议实务",
                evidence=ev.get("insurance") or ev.get("other"),
                suggestion="入职前向 HR 确认是否覆盖意外险，或自行配置短期意外险兜底。",
            )

        damages_amt = doc.get("liquidated_damages_amount")
        if damages_amt is not None and damages_amt > 0:
            daily_sal = it.get("daily_salary")
            days_note = (
                f"（约相当于 {damages_amt / daily_sal:.1f} 个工作日的实习报酬）"
                if (daily_sal is not None and daily_sal > 0)
                else ""
            )
            if damages_amt >= 2000:
                _add_finding(
                    findings,
                    rule_id="INTERN_LIQUIDATED_DAMAGES",
                    severity="HIGH",
                    category="internship",
                    title=f"实习协议约定较高离职违约金（{damages_amt:,.0f} 元，触发内部高危筛查阈值）",
                    detail=(
                        f"协议对提前结束实习约定 {damages_amt:,.0f} 元违约金{days_note}。"
                        "说明：2,000 元系本工具内部风控筛查阈值，并非《民法典》法定分界线；普通在校实习一般属民事关系，《民法典》第585条允许约定违约金但过分高于实际损失可请求法院适当减少。"
                        "结合实习报酬水平、协议期限及常见单方责任不对等情况，该金额风险较高，请结合实际损失依据与双方对等性综合核查（若系即将毕业以就业留用为目的持续受劳动管理，还需留意事实劳动关系认定例外）。"
                    ),
                    law_ref="《民法典》第585条（违约金酌减原则）及内部实习风控筛查标准",
                    evidence=ev.get("damages"),
                    suggestion="建议沟通删除或大幅下调离职违约金，改为提前 7–15 天书面通知交接；如保留违约责任须对应真实损失且双方对等。",
                )
            else:
                _add_finding(
                    findings,
                    rule_id="INTERN_LIQUIDATED_DAMAGES_MODERATE",
                    severity="MEDIUM",
                    category="internship",
                    title=f"实习协议含离职/违约金约定（{damages_amt:,.0f} 元，须结合报酬与对等性核实）",
                    detail=(
                        f"协议约定 {damages_amt:,.0f} 元违约金{days_note}（未达本工具 2,000 元内部高危筛查阈值，该阈值非法定分界线）。"
                        "普通在校生实习通常属民事关系，《民法典》第585条并不一概禁止约定违约金，但须结合实习报酬、协议期限、实际损失依据及双方是否对等综合判断。"
                    ),
                    law_ref="《民法典》第585条及实习协议实务",
                    evidence=ev.get("damages"),
                    suggestion="建议与 HR 确认触发条件，尽量改为提前 7–15 天书面通知交接免除违约金。",
                )

        notice_days = it.get("notice_days")
        if notice_days is not None and notice_days > 15:
            _add_finding(
                findings,
                rule_id="INTERN_LONG_NOTICE",
                severity="MEDIUM",
                category="internship",
                title=f"实习提前离职通知期偏长（{notice_days} 天）",
                detail=f"协议要求实习生提前 {notice_days} 天申请离职（行业合理区间一般为 3–15 天），可能影响返校答辩或秋招安排。",
                law_ref="实习协议实务",
                evidence=ev.get("damages") or ev.get("other"),
                suggestion="建议与 HR 协商将提前通知期缩短至 7–15 天，并删除‘须经审批否则扣发全部津贴’类表述。",
            )

        if it.get("conversion_written") is False or (it and it.get("conversion_written") is None):
            _add_finding(
                findings,
                rule_id="INTERN_CONVERSION_NOT_WRITTEN",
                severity="LOW",
                category="internship",
                title="实习转正条件未书面保障",
                detail="协议未书面承诺转正资格、答辩时间或转正薪资，若冲着留用去实习需重点核实转正率。",
                law_ref="校招实习留用实务",
                evidence=ev.get("other"),
                suggestion="向用人部门或 HR 了解往届同岗位转正率、考核答辩时间节点及是否有 HC（正式编制）。",
            )

        if has_nonempty_raw_text and raw_text_payload is not None:
            scan_raw_text(raw_text_payload, doc_type, findings)
        return _finalize_report(
            doc,
            findings,
            metrics,
            raw_text_scanned=has_nonempty_raw_text,
            raw_text_empty=raw_text_empty,
        )

    # --- 常规三类文件：offer / tripartite / labor_contract ---
    # 1. 试用期合规校验（《劳动合同法》第19条）
    term_type = doc.get("contract_term_type")
    term_months = doc.get("contract_term_months")
    prob_months = doc.get("probation_months")

    if term_type == "probation_only":
        _add_finding(
            findings,
            rule_id="PROBATION_ONLY_ILLEGAL",
            severity="HIGH",
            category="probation",
            title="涉嫌仅约定试用期的“单独试用期合同”",
            detail="文件仅约定试用期而未纳入正式劳动合同期限，违反法定强制性规定。",
            law_ref="《劳动合同法》第19条第4款",
            evidence=ev.get("probation"),
            suggestion="要求直接签订包含完整期限的正式劳动合同；依法仅约定试用期的，试用期不成立，该期限即为合同期。",
        )
    elif prob_months is not None:
        legal_max = _max_legal_probation_months(term_type, term_months)
        metrics["probation_legal_max_months"] = legal_max
        if legal_max is not None and prob_months > legal_max:
            term_desc = (
                "以完成一定工作任务为期限"
                if term_type == "task_based"
                else ("无固定期限" if term_type == "open_ended" else f"{term_months:g} 个月固定期限")
            )
            _add_finding(
                findings,
                rule_id="PROBATION_DURATION_EXCEEDED",
                severity="HIGH",
                category="probation",
                title=f"试用期时长违法超限（约定 {prob_months:g} 个月，法定上限 {legal_max} 个月）",
                detail=f"合同为{term_desc}，依法试用期不得超过 {legal_max} 个月，当前约定 {prob_months:g} 个月已违反强制性规定。",
                law_ref="《劳动合同法》第19条第1、3款",
                evidence=ev.get("probation"),
                suggestion=f"请礼貌提醒 HR：依据《劳动合同法》第19条，{term_desc}合同的试用期上限为 {legal_max} 个月，请调整为不超过 {legal_max} 个月。",
            )
        elif legal_max is None and prob_months > 0:
            _add_finding(
                findings,
                rule_id="PROBATION_TERM_MISSING",
                severity="LOW",
                category="probation",
                title=f"约定了 {prob_months:g} 个月试用期但缺少合同期限，无法核验法定上限",
                detail=(
                    f"文件仅写明试用期为 {prob_months:g} 个月，未明确劳动合同总期限。"
                    "依据《劳动合同法》第19条，试用期上限取决于合同总期限（<3月无试用期，3月–1年≤1月，1–3年≤2月，≥3年或无固定期限≤6月），请核实合同期限。"
                ),
                law_ref="《劳动合同法》第19条第1款",
                evidence=ev.get("probation"),
                suggestion="向 HR 核实正式劳动合同总期限（如 1 年或 3 年），确认试用期未超过对应法定上限。",
            )

    # 2. 试用期工资底线与首年折损核算（《劳动合同法》第20条 + 《劳动合同法实施条例》第15条）
    base = doc.get("base_monthly_salary")
    eff_prob_sal, eff_ratio, discounted_on_fixed = resolve_probation_pay(doc)
    metrics["probation_effective_salary"] = eff_prob_sal
    metrics["probation_effective_ratio"] = eff_ratio

    if prob_months != 0 and eff_ratio is not None and eff_ratio < 0.8 - 1e-6:
        extra_note = (
            "（特别注意：该合同疑似按拆分后的低固定底薪打折，而非按总月薪打折！）"
            if discounted_on_fixed
            else ""
        )
        _add_finding(
            findings,
            rule_id="PROBATION_SALARY_BELOW_80PCT",
            severity="MEDIUM",
            category="probation",
            title=f"试用期工资低于合同约定工资的 80%（实际比例 {eff_ratio * 100:.1f}%，须核实同岗最低档标准）",
            detail=(
                f"试用期月薪（{eff_prob_sal:,.0f} 元）" if eff_prob_sal is not None else "试用期工资比例"
            )
            + f"仅占转正约定工资的 {eff_ratio * 100:.1f}%。依据《劳动合同法实施条例》第15条，试用期工资不得低于‘本单位相同岗位最低档工资的 80%’"
            + f"**或者**‘劳动合同约定工资的 80%’（实务中多数地区认定满足其一即可），并不得低于当地最低工资标准。"
            + f"因脚本无法获知本单位同岗最低档工资，当前存在显著合规与缩水风险，须向 HR 核实确认。{extra_note}",
            law_ref="《劳动合同法》第20条、《劳动合同法实施条例》第15条",
            evidence=ev.get("probation") or ev.get("salary"),
            suggestion="请向 HR 核实该试用期工资是否达到本单位同岗位最低档工资的 80% 且不低于当地最低工资标准，并尽量争取按转正约定总月薪的 80% 以上发放。",
        )

    if base is not None and eff_prob_sal is not None and prob_months is not None and prob_months > 0:
        capped_months = min(float(prob_months), 12.0)
        loss = round(max(0.0, (base - eff_prob_sal) * capped_months), 2)
        metrics["probation_first_year_loss"] = loss
        if loss > 0 and (eff_ratio is None or eff_ratio >= 0.8 - 1e-6):
            _add_finding(
                findings,
                rule_id="PROBATION_CASH_DISCOUNT_INFO",
                severity="INFO",
                category="salary",
                title=f"试用期打折导致首年少拿税前现金 {loss:,.0f} 元",
                detail=(
                    f"试用期 {prob_months:g} 个月按 {eff_prob_sal:,.0f} 元/月发放（转正 {base:,.0f} 元/月），"
                    f"虽符合约定工资 80% 底线（仍需自行核对不低于当地最低工资标准），但首年实际落袋税前现金直接减少 {loss:,.0f} 元（折合 {loss / base:.2f} 个月月薪）。"
                ),
                law_ref="《劳动合同法》第20条、《劳动合同法实施条例》第15条",
                evidence=ev.get("probation") or ev.get("salary"),
                suggestion="多 Offer 对比时务必从首年总包中扣除此笔折损；若有实习转正或高匹配背景，可礼貌争取试用期不打折。",
            )

    # 3. 薪资结构拆分风险（兼容仅填 base+perf 自动反推固定底薪；精准定性为实务经营/基数风险指标）
    fixed_base = doc.get("fixed_base_monthly_salary")
    perf_salary = doc.get("performance_monthly_salary")
    if fixed_base is None and base is not None and perf_salary is not None:
        fixed_base = round(max(0.0, float(base) - float(perf_salary)), 2)
    if base is not None and base > 0 and fixed_base is not None:
        fixed_ratio = round(fixed_base / base, 4)
        metrics["fixed_base_ratio"] = fixed_ratio
        if fixed_ratio < 0.5:
            _add_finding(
                findings,
                rule_id="SALARY_SPLIT_SEVERE",
                severity="HIGH",
                category="salary",
                title=f"高危财务/履约风险（非直接违法）：固定底薪仅占总月薪 {fixed_ratio * 100:.1f}%",
                detail=(
                    f"名义月薪 {base:,.0f} 元被拆分为固定基本工资 {fixed_base:,.0f} 元 + "
                    f"月度绩效工资 {base - fixed_base:,.0f} 元（固定底薪占比不足 50%）。"
                    "该拆分本身不当然违法，但属重大财务与履约经营风险：会直接压低加班费基数、病假工资基数及部分企业的年终奖/公积金基数；"
                    "且虽离职经济补偿（N+1）原则上按前 12 个月平均应发工资计算，但高比例绩效易被考核扣减从而间接拉低实发均薪。"
                ),
                law_ref="校招薪酬结构实务风险评估（非直接违法认定）",
                evidence=ev.get("salary"),
                suggestion="务必向 HR 书面确认：1）月度绩效是否常态按 1.0 发放及书面考核标准；2）加班费、社保公积金、年终奖按全额月薪还是基本工资核算；尽量争取提高固定底薪占比。",
            )
        elif fixed_ratio < 0.7:
            _add_finding(
                findings,
                rule_id="SALARY_SPLIT_MODERATE",
                severity="MEDIUM",
                category="salary",
                title=f"薪资拆分财务/履约提醒（非直接违法）：固定底薪占总月薪 {fixed_ratio * 100:.1f}%（低于 70%）",
                detail=(
                    f"月薪 {base:,.0f} 元中固定底薪为 {fixed_base:,.0f} 元，绩效部分占 {(1 - fixed_ratio) * 100:.1f}%，"
                    "存在月度考核扣薪及加班费/福利基数偏低的实务风险。"
                ),
                law_ref="校招薪酬结构实务风险评估",
                evidence=ev.get("salary"),
                suggestion="签约前确认绩效考核口径及五险一金/加班费/年终奖的核算基数是否为全额月薪。",
            )

    # 4. 公积金基数偏低核实：必须同时有明确城市、政策年度和可追溯官方上限，禁止用固定金额猜测是否触顶。
    hf_rate = doc.get("housing_fund_rate")
    hf_emp_rate = doc.get("housing_fund_employee_rate")
    hf_base = doc.get("housing_fund_base")
    hf_city = doc.get("city")
    hf_policy_year = doc.get("housing_fund_policy_year")
    hf_cap_info = lookup_housing_fund_cap(hf_city, hf_policy_year)
    if base is not None and base > 0 and hf_base is not None and hf_base < base * 0.98:
        cap_city, cap_amount, cap_source = hf_cap_info if hf_cap_info else (None, None, None)
        verified_city_cap = bool(
            cap_amount is not None
            and base > cap_amount
            and hf_base >= cap_amount - 0.01
        )
        cap_context = (
            f"{cap_city} {hf_policy_year} 公积金年度官方上限为 {cap_amount:,.0f} 元/月（{cap_source}）"
            if cap_amount is not None
            else f"未能用当前官方数据确认城市“{hf_city or '未提供'}”及政策年度“{hf_policy_year or '未提供'}”的缴存上限"
        )
        below_cap = cap_amount is not None and not verified_city_cap and hf_base < cap_amount - 0.01
        _add_finding(
            findings,
            rule_id="HOUSING_FUND_UNDER_BASE",
            severity="LOW" if verified_city_cap else "MEDIUM",
            category="salary",
            title=(
                f"公积金基数与月薪存在差额，但已达到可核验的城市年度上限（{hf_base:,.0f} 元/月）"
                if verified_city_cap
                else f"公积金缴存基数（{hf_base:,.0f} 元）低于名义月薪，且未达到{cap_city} {hf_policy_year} 年度上限（{cap_amount:,.0f} 元），需核实基数口径"
                if below_cap
                else f"公积金缴存基数低于名义月薪（{hf_base:,.0f} 元，占 {hf_base / base * 100:.0f}%），需核实计算口径和当地年度上下限"
            ),
            detail=(
                f"合同约定基数 {hf_base:,.0f} 元/月，名义月薪 {base:,.0f} 元/月；{cap_context}。"
                "仅在城市、年度、上限均匹配且当前基数达到该上限时，才将其解释为可能触顶；"
                "否则不得把某个固定金额当作法定上限。公积金基数还应结合当地缴存年度的工资口径、实际工资构成及上下限核实，不能仅以名义月薪差额直接认定违法或确定少缴金额。"
            ),
            law_ref="《住房公积金管理条例》及当地住房公积金管理中心发布的年度缴存基数上下限通知",
            evidence=(
                ev.get("housing_fund")
                or ev.get("salary")
                or (
                    f"结构化字段：城市={hf_city or '未注明'}；政策年度={hf_policy_year or '未注明'}；"
                    f"转正名义月薪={base:,.0f}元/月；公积金基数={hf_base:,.0f}元/月"
                )
            ),
            suggestion=(
                "已匹配官方城市年度上限；请保留当地官方通知与缴存记录，核实工资口径和年度期间后再确认。"
                if verified_city_cap
                else f"基数未达到{cap_city}该年度上限 {cap_amount:,.0f} 元，差额不能用“已顶格”解释。请向 HR 索取基数核定依据（上年度月均工资；新入职按入职当月或第二个月工资），要求按实际工资缴存并书面确认。"
                if below_cap
                else "请向 HR 索取缴存年度、基数核算期间和当地住房公积金管理中心的年度上限通知；目前数据不足，不能判断是否触顶。"
            ),
        )

    emp_below_5 = hf_rate is not None and hf_rate < 0.05 - 1e-6
    ee_below_5 = hf_emp_rate is not None and hf_emp_rate < 0.05 - 1e-6
    if emp_below_5 or ee_below_5:
        is_emp_zero = hf_rate is not None and hf_rate <= 1e-6
        is_ee_zero = hf_emp_rate is not None and hf_emp_rate <= 1e-6
        is_zero = is_emp_zero or (is_ee_zero and hf_rate is None)
        if emp_below_5 and not ee_below_5:
            below_title = (
                "未缴纳住房公积金（单位缴存比例为 0%）"
                if is_emp_zero
                else f"公积金单位缴存比例低于常规 5% 下限（{hf_rate * 100:.1f}%，须核实是否经依法困难降比审批）"
            )
        elif ee_below_5 and not emp_below_5:
            below_title = (
                "未缴纳住房公积金（个人缴存比例为 0%）"
                if (is_ee_zero and hf_rate is None)
                else "公积金个人缴存比例为 0%（低于常规 5% 下限，须核实口径或依法困难降比审批）"
                if is_ee_zero
                else f"公积金个人缴存比例低于常规 5% 下限（{hf_emp_rate * 100:.1f}%，须核实是否经依法困难降比审批）"
            )
        else:
            below_title = (
                f"未缴纳住房公积金（单位 {hf_rate * 100:.1f}% / 个人 {hf_emp_rate * 100:.1f}%）"
                if is_emp_zero
                else f"公积金缴存比例低于常规 5% 下限（单位 {hf_rate * 100:.1f}% / 个人 {hf_emp_rate * 100:.1f}%，须核实是否经依法困难降比审批）"
            )
        _add_finding(
            findings,
            rule_id="HOUSING_FUND_RATE_BELOW_5PCT",
            severity="HIGH" if is_zero else "MEDIUM",
            category="salary",
            title=below_title,
            detail=(
                "依据现行《住房公积金管理条例》（含 2026 年修订版），正常情况下单位和职工住房公积金缴存比例均不得低于 5%（且最高一般不超过 12%）；"
                "但法定例外为：单位确因生产经营困难，经本单位职工代表大会或者工会讨论通过并经住房公积金管理中心审核、住房公积金管理委员会批准，方可依法降低比例或缓缴。"
                + (
                    "无审批不缴纳住房公积金明显损害应届生免税福利权益。"
                    if is_zero
                    else "不能单凭比例低于 5% 一概断定违法，但应核实企业是否已取得合法降比审批手续（未获审批则违规）。"
                )
            ),
            law_ref="《住房公积金管理条例》（常规不低于5%下限及困难企业依法审批降比/缓缴例外）",
            evidence=ev.get("housing_fund") or ev.get("salary"),
            suggestion="签约前向 HR 核实为何未缴或低于 5%（以及是否具备困难降比审批），正常经营企业应依法按不低于 5%（争取 12%）缴存。",
        )

    if (hf_rate is not None and hf_rate > 0.12 + 1e-6) or (
        hf_emp_rate is not None and hf_emp_rate > 0.12 + 1e-6
    ):
        rate_parts = []
        if hf_rate is not None and hf_rate > 0.12 + 1e-6:
            rate_parts.append(f"单位比例 {hf_rate * 100:.1f}%")
        if hf_emp_rate is not None and hf_emp_rate > 0.12 + 1e-6:
            rate_parts.append(f"个人比例 {hf_emp_rate * 100:.1f}%")
        _add_finding(
            findings,
            rule_id="HOUSING_FUND_RATE_CHECK",
            severity="INFO",
            category="salary",
            title=f"公积金单边比例（{'、'.join(rate_parts)}）高于常规上限 12%，请核对口径",
            detail="国内住房公积金常规最高单边缴存比例一般为 12%（双边合计 24%），请确认原文是否写的是双边合计比例或含补充公积金。",
            law_ref="《住房公积金管理条例》（2026年修订）实务",
            evidence=ev.get("housing_fund") or ev.get("salary"),
            suggestion="请向 HR 核实个人与公司各自缴存比例以及当地缴存基数上下限。",
        )

    # 5. 违约金排雷（结合《劳动合同法》第25条与 2025 司法解释二第12条特殊待遇服务期）
    damages_amt = doc.get("liquidated_damages_amount")
    damages_reason = doc.get("damages_reason_type")
    damages_cond = doc.get("liquidated_damages_conditions")
    if (damages_amt is not None and damages_amt > 0) or (
        damages_reason == "hukou" and damages_amt is None
    ):
        if damages_reason == "hukou":
            hukou_sev = "HIGH" if (damages_amt is not None and damages_amt >= 100000) else "MEDIUM"
            amt_label = f"{damages_amt:,.0f} 元" if (damages_amt is not None and damages_amt > 0) else "未写明固定金额/按实际损失赔付"
            doc_ctx = (
                "即便该落户服务期条款写在三方补充协议或 Offer 附件中，入职建立劳动关系后仍受"
                if doc_type in ("tripartite", "offer")
                else "依据"
            )
            _add_finding(
                findings,
                rule_id="CONTRACT_DAMAGES_HUKOU",
                severity=hukou_sev,
                category="damages",
                title=f"涉及落户指标等特殊待遇服务期绑定赔偿/违约金（{amt_label}）",
                detail=(
                    f"{doc_ctx}《劳动合同法》第25条及 2025 年 9 月 1 日施行的《最高法劳动争议司法解释（二）》（法释〔2025〕12号）第12条约束："
                    "直接以‘违约金’名义约定通常无效，但用人单位除正常报酬外提供特殊待遇（如稀缺落户指标、大额安家房补）并约定服务期的，"
                    "劳动者无正当法定理由提前辞职造成实际损失的，法院可综合实际损失、过错程度与已履行年限酌定赔偿责任（常见判赔数万至十余万元），切勿轻信‘绝对不用赔’！"
                    "【法定例外】若因用人单位存在未及时足额支付劳动报酬、未依法缴纳社保等《劳动合同法》第38条过错情形致使劳动者依法解除合同的，不构成违反服务期约定，依法无需承担服务期赔偿责任。"
                    + (f" 原文条件：{damages_cond}" if damages_cond else "")
                ),
                law_ref="《劳动合同法》第25条、第38条；《劳动合同法实施条例》第26条；最高法《司法解释（二）》（法释〔2025〕12号）第12条",
                evidence=ev.get("damages"),
                suggestion="如确需办理户口，请争取：1）明确按已服务年限逐年等比例递减；2）将赔偿上限谈至合理区间；3）明确企业过错解除/第38条被迫离职不赔；如不打算落户，务必书面声明放弃落户指标并删除该条款。",
            )
        elif damages_reason in ("training", "non_compete"):
            _add_finding(
                findings,
                rule_id="CONTRACT_DAMAGES_STATUTORY_CHECK",
                severity="LOW",
                category="damages",
                title=f"含法定允许类服务期/竞业违约金（{damages_amt:,.0f} 元，类型：{damages_reason}）",
                detail=(
                    "《劳动合同法》第22、23条仅允许对‘真实出资的专项技术培训服务期’和‘竞业限制’约定违约金。"
                    "普通入职培训/岗前带教不属于专项技术培训，且违约金不得超过分摊后未履行部分的实际培训费；"
                    "同时依据《劳动合同法》第38条与《实施条例》第26条，若因企业欠薪/不缴社保等法定过错导致劳动者被迫解除合同，不构成违反服务期，无需支付服务期违约金。"
                ),
                law_ref="《劳动合同法》第22、23、25、38条；《实施条例》第26条",
                evidence=ev.get("damages"),
                suggestion="核实是否存在真实第三方专项培训支出或合法竞业补偿，警惕以‘培训费’名义变相收取普通离职违约金。",
            )
        elif doc_type == "labor_contract" or damages_reason == "general_resignation":
            ctx_prefix = (
                "三方补充协议/Offer 约定了入职后的普通离职违约金"
                if doc_type in ("tripartite", "offer")
                else "合同约定了普通离职违约金"
            )
            _add_finding(
                findings,
                rule_id="CONTRACT_DAMAGES_ILLEGAL",
                severity="HIGH",
                category="damages",
                title=f"涉嫌违法约定入职后普通离职违约金（{damages_amt:,.0f} 元）",
                detail=(
                    f"{ctx_prefix} {damages_amt:,.0f} 元（事由：{damages_reason or '普通离职/未注明'}）。"
                    "入职建立劳动关系后，除专项技术培训服务期、竞业限制外用人单位不得约定劳动者离职违约金"
                    "（即便写在三方补充协议或 Offer 中，针对入职后离职的违约金同样违反第25条；若有落户/大额安家费等特殊待遇服务期，亦仅能依《司法解释（二）》第12条主张实际损失赔偿）。"
                ),
                law_ref="《劳动合同法》第25条、第37条；最高法《司法解释（二）》第12条边界",
                evidence=ev.get("damages"),
                suggestion="请明确向 HR 指出：依据《劳动合同法》第25条，入职后未提供法定专项培训或合法竞业情形不得约定普通离职违约金，请删除该条款后再签署。",
            )
        else:
            # tripartite 或 offer 的常规解约违约金（分级统一以 high_threshold 为红线，彻底消除阈值与评级自相矛盾）
            high_threshold = max(5000.0, float(base)) if base is not None else 5000.0
            if damages_amt > high_threshold:
                _add_finding(
                    findings,
                    rule_id="TRIPARTITE_DAMAGES_HIGH",
                    severity="HIGH",
                    category="damages",
                    title=f"三方/签约违约金明显偏高（{damages_amt:,.0f} 元）",
                    detail=(
                        f"约定解约违约金为 {damages_amt:,.0f} 元，已超过当前参考高危阈值 {high_threshold:,.0f} 元（5,000 元与 1 个月基本月薪之较高者）。"
                        "注：制式三方协议在入职前一般按民事预约合同处理，违约金签字即具约束力（过高可请求法院酌减）；但若协议内容完备具备劳动合同核心要素，性质需结合具体条款与实际用工综合判断。"
                    ),
                    law_ref="《民法典》合同编及三方协议性质司法实务",
                    evidence=ev.get("damages"),
                    suggestion="签约前建议礼貌争取下调至 3,000–5,000 元以内（或不超过 1 个月工资），并确认双方违约金是否对等。",
                )
            elif damages_amt > 5000.0:
                _add_finding(
                    findings,
                    rule_id="TRIPARTITE_DAMAGES_MODERATE",
                    severity="MEDIUM",
                    category="damages",
                    title=f"三方/签约违约金略高于常见区间（{damages_amt:,.0f} 元）",
                    detail=(
                        f"约定违约金 {damages_amt:,.0f} 元虽未超过 1 个月基本月薪高危阈值（{high_threshold:,.0f} 元），但高于校招常见的 3,000–5,000 元水平。"
                        "注：入职前制式三方协议一般按民事预约合同处理，签约后解约须依约支付（若协议完备具备劳动合同要素且已实际用工，性质需结合实务个案判断）。"
                    ),
                    law_ref="《民法典》合同编及校招三方实务",
                    evidence=ev.get("damages"),
                    suggestion="如有继续春招/考研/考公计划，建议争取协商下调至 5,000 元以内，并明确升学/公考免责及双方违约金对等。",
                )
            else:
                _add_finding(
                    findings,
                    rule_id="TRIPARTITE_DAMAGES_NORMAL",
                    severity="LOW",
                    category="damages",
                    title=f"三方/签约违约金为 {damages_amt:,.0f} 元（属常见区间）",
                    detail="入职前制式三方协议一般按民事预约合同处理，当前违约金处于校招常见范围，但仍须留意解约触发条件与办理周期。",
                    law_ref="《民法典》合同编及三方实务",
                    evidence=ev.get("damages"),
                    suggestion="确认如公司单方毁约是否同样承担对等违约金，以及解约函开具时限。",
                )

    # 6. 考研/考公解约免责（仅对未明确无违约金的 tripartite，或含违约金的 offer 生效）
    should_check_waiver = (
        doc_type == "tripartite" and not (damages_amt is not None and damages_amt == 0)
    ) or (doc_type == "offer" and damages_amt is not None and damages_amt > 0)
    if should_check_waiver:
        waiver = doc.get("grad_school_civil_service_waiver")
        if waiver == "none":
            _add_finding(
                findings,
                rule_id="WAIVER_EXPLICITLY_DENIED",
                severity="MEDIUM",
                category="damages",
                title="明确不免除考研/考公解约违约金",
                detail="协议明确约定即使因考研、保研或考公上岸解约，仍须支付违约金。",
                law_ref="校招三方协议实务",
                evidence=ev.get("damages"),
                suggestion="如果你正在准备考研/考公/考编，务必在签三方前与 HR 沟通增加升学/公考免责补充条款，或综合评估违约成本。",
            )
        elif waiver is None:
            _add_finding(
                findings,
                rule_id="WAIVER_UNSPECIFIED",
                severity="MEDIUM",
                category="damages",
                title="未明确升学（考研/保研）或考公解约免责条款",
                detail="三方/签约文件中未写明若考研或考公录用是否免收违约金，存在解约争议风险。",
                law_ref="校招三方协议实务",
                evidence=ev.get("damages"),
                suggestion="签约前建议通过邮件或三方补充协议书面确认‘凭研究生录取通知或公务员录用公示解约可免除违约金’。",
            )
        elif waiver == "conditional":
            _add_finding(
                findings,
                rule_id="WAIVER_CONDITIONAL",
                severity="LOW",
                category="damages",
                title="升学/考公免责附带前置条件，请核对时间节点",
                detail="协议虽约定可免责或减免，但附带限制条件（常见坑点：要求次年 3 月前交录取通知，而复试/公考公示多在 4–6 月）。",
                law_ref="校招三方协议实务",
                evidence=ev.get("damages"),
                suggestion="核对提交证明的截止时间与材料形式（如能否先凭拟录取截图/官网公示办理）。",
            )

    # 7. 竞业限制审查（彻底解耦两大独立维度：A. 期限与经济补偿；B. 2025《司法解释（二）》第13条主体适格性与合理比例，绝不默认普通应届生未接触商业秘密）
    nc = doc.get("non_compete_clause")
    if isinstance(nc, dict) and nc.get("exists") is True:
        nc_months = nc.get("months")
        has_comp = nc.get("has_monthly_compensation")
        comp_ratio = nc.get("compensation_ratio")
        has_access = nc.get("has_confidential_access")
        scope_overbroad = nc.get("scope_unreasonably_broad")

        # 维度 A1：法定期限上限（《劳动合同法》第24条第2款）
        if nc_months is not None and nc_months > 24:
            _add_finding(
                findings,
                rule_id="NON_COMPETE_DURATION_EXCEEDED",
                severity="HIGH",
                category="non_compete",
                title=f"竞业限制期限违法超过 24 个月（约定 {nc_months:g} 个月）",
                detail=f"协议约定离职后竞业期限为 {nc_months:g} 个月，超过法定最长 2 年（24 个月）上限，超出部分无效。",
                law_ref="《劳动合同法》第24条第2款",
                evidence=ev.get("non_compete"),
                suggestion="要求将竞业期限缩短至不超过 24 个月（校招通常建议不超过 6–12 个月或直接取消）。",
            )

        # 维度 A2：离职后月度经济补偿（独立于主体适格性判断）
        if has_comp is False or (comp_ratio is not None and comp_ratio <= 1e-6):
            _add_finding(
                findings,
                rule_id="NON_COMPETE_NO_COMPENSATION",
                severity="HIGH",
                category="non_compete",
                title="霸王竞业补偿条款：明确不支付离职后月度经济补偿（或补偿比例为 0% / 称已含在工资内）",
                detail=(
                    "协议要求离职后履行竞业限制却明确不另行按月支付经济补偿，违反《劳动合同法》第23条按月给予经济补偿的基本要求，严重损害劳动者自主择业权。"
                    "（关于岗位是否属于竞业限制适格主体，请结合下方《司法解释（二）》第13条独立核实。）"
                ),
                law_ref="《劳动合同法》第23条；最高法《司法解释（一）》第36条",
                evidence=ev.get("non_compete"),
                suggestion="强烈建议拒绝签署无离职月度补偿的竞业协议；若岗位确需接触核心保密事项，须书面约定明确的离职后按月补偿比例与解除机制。",
            )
        elif has_comp is None and not (comp_ratio is not None and comp_ratio > 0):
            _add_finding(
                findings,
                rule_id="NON_COMPETE_COMPENSATION_UNSPECIFIED",
                severity="MEDIUM",
                category="non_compete",
                title="竞业限制未写明离职后月度经济补偿标准（须书面明确）",
                detail=(
                    "协议设定了竞业限制义务但未写明离职后按月经济补偿金额或比例。"
                    "依据最高法《司法解释（一）》第36条，仅在双方未约定标准且劳动者已实际履行竞业义务时，可请求按离职前12个月平均工资的30%（且不低于当地最低工资标准）支付，实务维权成本较高。"
                    "（岗位是否属于竞业限制适格主体与范围是否合理，请结合《司法解释（二）》第13条独立核实，切勿默认应届生竞业一律自动无效。）"
                ),
                law_ref="《劳动合同法》第23、24条；司法解释（一）第36条；司法解释（二）〔2025〕第13条",
                evidence=ev.get("non_compete"),
                suggestion="签约前务必向 HR 书面确认：1）若须签署竞业，明确月度补偿比例、精确竞争对手名单及离职是否启动的书面通知机制；2）同步核实岗位是否实际接触商业秘密。",
            )
        else:
            ratio_note = (
                f"（约定月补偿比例 {comp_ratio * 100:.0f}%）" if comp_ratio is not None else ""
            )
            low_comp_hint = (
                "需注意：全国法律未统一强制设定竞业补偿必须达到 30%（30% 系司法解释一第36条在‘未约定标准’时的补充规则），"
                "但当前约定比例低于 30% 实务参照线（部分地方如深圳/江苏等另有更高地方标准，且须不低于当地最低工资），签约前建议核算跳槽机会成本。"
                if (comp_ratio is not None and comp_ratio < 0.3)
                else "虽约定了按月经济补偿，但应届生职业生涯刚开始，若竞业名单覆盖全行业大厂，跳槽受限极大。"
            )
            _add_finding(
                findings,
                rule_id="NON_COMPETE_SCOPE_REMINDER",
                severity="LOW",
                category="non_compete",
                title=f"含竞业限制条款{ratio_note}，请核实竞争对手名单与地方补偿标准",
                detail=low_comp_hint,
                law_ref="《劳动合同法》第23、24条；《司法解释（一）》第36条；《司法解释（二）》第13条",
                evidence=ev.get("non_compete"),
                suggestion="签约前确认竞业启动/解除机制、具体限制名单、所在城市地方补偿标准以及违约金是否过高。",
            )

        # 维度 B：主体适格性与合理比例独立审查（最高法《司法解释（二）》〔2025〕第13条第1款与第2款相互独立）
        if has_access is False:
            _add_finding(
                findings,
                rule_id="NON_COMPETE_NOT_APPLICABLE_SUBJECT",
                severity="HIGH",
                category="non_compete",
                title="劳动者未知悉/接触商业秘密或知识产权保密事项，竞业限制条款依法可主张不生效",
                detail=(
                    "依据《最高人民法院关于审理劳动争议案件适用法律问题的解释（二）》（法释〔2025〕12号）第13条第1款，"
                    "劳动者未知悉、接触用人单位商业秘密和与知识产权相关的保密事项，劳动者请求确认竞业限制条款不生效的，人民法院依法予以支持。"
                ),
                law_ref="《劳动合同法》第24条第1款；最高法《司法解释（二）》〔2025〕第13条第1款",
                evidence=ev.get("non_compete"),
                suggestion="鉴于该岗位不接触企业商业秘密或核心知识产权保密事项，建议直接礼貌要求 HR 豁免或删除竞业限制条款，避免日后离职纠纷与诉讼成本。",
            )
        else:
            if scope_overbroad is True:
                _add_finding(
                    findings,
                    rule_id="NON_COMPETE_SCOPE_DISPROPORTIONATE",
                    severity="MEDIUM",
                    category="non_compete",
                    title="竞业限制范围/地域/期限与岗位接触保密事项程度不相适应，超合理比例部分可主张无效",
                    detail=(
                        "依据《最高人民法院关于审理劳动争议案件适用法律问题的解释（二）》（法释〔2025〕12号）第13条第2款，"
                        "即便劳动者接触一定保密事项，竞业限制条款约定的范围、地域、期限等内容与其知悉、接触的商业秘密和知识产权保密事项不相适应的，超过合理比例的部分人民法院依法支持认定无效。"
                    ),
                    law_ref="最高法《司法解释（二）》〔2025〕第13条第2款",
                    evidence=ev.get("non_compete"),
                    suggestion="要求 HR 将竞业范围收缩至与本岗位直接相关的核心业务与具体竞品名单，并合理缩短竞业期限。",
                )
            if has_access is None:
                _add_finding(
                    findings,
                    rule_id="NON_COMPETE_ACCESS_UNVERIFIED",
                    severity="INFO",
                    category="non_compete",
                    title="竞业限制适格主体待核实：文件未明确岗位是否实际知悉/接触商业秘密",
                    detail=(
                        "最高法《司法解释（二）》（法释〔2025〕12号）第13条并未规定“应届生签署的竞业限制一律不生效”，"
                        "而是以劳动者是否实际知悉、接触商业秘密及与知识产权相关的保密事项（第1款），以及竞业范围、地域、期限是否与接触的保密内容相适应（第2款）作为裁判要件。"
                        "当前输入未核实岗位保密接触事实（has_confidential_access=null），不可推定该条款当然无效。"
                    ),
                    law_ref="《劳动合同法》第24条；最高法《司法解释（二）》〔2025〕第13条",
                    evidence=ev.get("non_compete"),
                    suggestion="签约前向用人部门与 HR 核实：1）该校招岗位是否实际接触核心商业秘密/技术源代码/客户底价；2）若属通用岗位，可援引《司法解释（二）》第13条争取豁免签署或缩小竞业名单。",
                )

    # 8. 原文高危线索扫描
    if has_nonempty_raw_text and raw_text_payload is not None:
        scan_raw_text(raw_text_payload, doc_type, findings)

    return _finalize_report(
        doc,
        findings,
        metrics,
        raw_text_scanned=has_nonempty_raw_text,
        raw_text_empty=raw_text_empty,
    )


def _finalize_report(
    doc: Dict[str, Any],
    findings: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    *,
    raw_text_scanned: bool,
    raw_text_empty: bool = False,
) -> Dict[str, Any]:
    severity_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "INFO": 3}
    findings.sort(key=lambda item: (severity_order.get(item["severity"], 9), item["rule_id"]))

    counts = {
        "HIGH": sum(1 for f in findings if f["severity"] == "HIGH"),
        "MEDIUM": sum(1 for f in findings if f["severity"] == "MEDIUM"),
        "LOW": sum(1 for f in findings if f["severity"] == "LOW"),
        "INFO": sum(1 for f in findings if f["severity"] == "INFO"),
    }
    nature_counts = {
        "legal_compliance": sum(1 for f in findings if f.get("risk_nature") == "legal_compliance"),
        "financial_performance": sum(1 for f in findings if f.get("risk_nature") == "financial_performance"),
        "career_rights": sum(1 for f in findings if f.get("risk_nature") == "career_rights"),
    }
    legal_high = sum(
        1 for f in findings if f["severity"] == "HIGH" and f.get("risk_nature") == "legal_compliance"
    )
    fin_high = sum(
        1 for f in findings if f["severity"] == "HIGH" and f.get("risk_nature") == "financial_performance"
    )

    coverage = _evaluate_coverage(doc, raw_text_scanned, raw_text_empty=raw_text_empty)
    completeness = coverage["completeness_level"]

    if counts["HIGH"] > 0:
        high_breakdown = []
        if legal_high:
            high_breakdown.append(f"法律合规高危 {legal_high} 项")
        if fin_high:
            high_breakdown.append(f"财务/履约高危 {fin_high} 项")
        other_high = counts["HIGH"] - legal_high - fin_high
        if other_high:
            high_breakdown.append(f"职业权益高危 {other_high} 项")
        verdict = (
            f"脚本初筛检出 {counts['HIGH']} 项红灯高危[{'、'.join(high_breakdown)}]、{counts['MEDIUM']} 项黄灯中危："
            "强烈建议先逐项书面修改或澄清；同时仍须完成原文逐段语义复核，当前脚本结果不是完整法律审查。"
        )
    elif counts["MEDIUM"] > 0:
        verdict = (
            f"脚本初筛检出 {counts['MEDIUM']} 项黄灯中危、未命中红灯高危："
            "这不代表未发现的风险不存在；须由模型逐段复核原文，并就关键项与 HR 书面确认。"
        )
    elif completeness == "insufficient":
        verdict = (
            "信息不足，无法完成完整合规体检（0 项检出不代表合同安全！）："
            "输入文件缺少核心签约条款（如期限/试用期/薪酬结构/违约金/竞业等），请补充完整协议原文后再复检。"
        )
    else:
        if coverage.get("raw_text_completeness") == "empty_text":
            partial_note = "（--raw-text 未提取到任何非空正文，疑似纯图片/扫描件）"
        elif coverage.get("raw_text_completeness") == "not_scanned":
            partial_note = "（未执行原文正则初筛）"
        elif completeness == "partial":
            partial_note = "（当前仅完成有限规则正则初筛，模型逐段语义复核尚未完成）"
        else:
            partial_note = ""
        verdict = (
            f"脚本初筛未命中高/中危规则（0 项红灯高危，0 项黄灯中危）{partial_note}："
            "这只表示现有规则未命中，不代表合同不存在风险，也不能据此出具‘安全/可签’结论；须完成逐段语义复核并核对地方动态政策。"
        )

    comp_head = str(doc.get("company_name") or "未注明公司").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    role_head = str(doc.get("role") or "未注明岗位").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    md_lines = [
        f"> {DISCLAIMER}",
        "",
        f"### 体检摘要：{comp_head} · {role_head}（`{doc['doc_type']}`）",
        f"- **风险统计**：红灯高危 `{counts['HIGH']}` 项 | 黄灯中危 `{counts['MEDIUM']}` 项 | 轻度提醒 `{counts['LOW']}` 项 | 参考提示 `{counts['INFO']}` 项",
        f"- **风险性质拆分**：法律合规风险 `{nature_counts['legal_compliance']}` 项（高危 `{legal_high}` 项） | 财务/履约风险 `{nature_counts['financial_performance']}` 项（高危 `{fin_high}` 项） | 职业发展/权益风险 `{nature_counts['career_rights']}` 项",
        f"- **审查完整度**：`{completeness}`（结构化完整度：`{coverage['structured_completeness']}` {coverage['structured_checked_count']}/{coverage['structured_total_count']} 项；原文扫描：`{coverage['raw_text_completeness']}`，方式：`{coverage['raw_text_scan_method']}`）",
        f"- **语义复核状态**：`{coverage['semantic_review_status']}`（正则零命中不代表无风险）",
        f"- **综合结论**：{verdict}",
    ]
    if metrics.get("probation_first_year_loss"):
        md_lines.append(
            f"- **试用期首年现金折损**：`{metrics['probation_first_year_loss']:,.0f}` 元（税前）"
        )
    if findings:
        md_lines.extend(
            [
                "",
                "| 风险等级 | 风险性质 | 来源 | 风险项 | 依据 | 原文定位 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        badge = {"HIGH": "🔴 HIGH", "MEDIUM": "🟡 MEDIUM", "LOW": "🟢 LOW", "INFO": "ℹ️ INFO"}
        src_badge = {"structured_rule": "确定性规则", "raw_text_clue": "原文线索(须复核)"}
        nature_short = {
            "legal_compliance": "法律合规",
            "financial_performance": "财务/履约",
            "career_rights": "权益/发展",
        }
        for f in findings:
            ev_raw = str(f["evidence"]).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
            if len(ev_raw) > 60:
                ev_raw = ev_raw[:57] + "..."
            ev_short = ev_raw.replace("\\", "\\\\").replace("|", "\\|")
            title_md = str(f["title"]).replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\\", "\\\\").replace("|", "\\|")
            law_md = str(f["law_ref"]).replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\\", "\\\\").replace("|", "\\|")
            nat_md = nature_short.get(f.get("risk_nature", ""), f.get("risk_nature_label", "财务/履约"))
            md_lines.append(
                f"| {badge.get(f['severity'], f['severity'])} | {nat_md} | {src_badge.get(f['source_type'], f['source_type'])} | {title_md} | {law_md} | {ev_short} |"
            )

    md_lines.extend(["", "**审查覆盖度说明**："])
    if coverage["checked_dimensions"]:
        md_lines.append(f"- 已核验维度：{'、'.join(coverage['checked_dimensions'])}")
    if coverage["missing_dimensions"]:
        md_lines.append(f"- 信息缺失/未核验维度：{'、'.join(coverage['missing_dimensions'])}")
    for policy_note in coverage.get("external_unverified", []):
        md_lines.append(f"- 外部政策核验状态：{policy_note}")

    return {
        "disclaimer": DISCLAIMER,
        "doc_type": doc["doc_type"],
        "company_name": doc.get("company_name"),
        "role": doc.get("role"),
        "raw_text_scanned": raw_text_scanned,
        "audit_coverage": coverage,
        "risk_counts": counts,
        "risk_nature_counts": nature_counts,
        "verdict": verdict,
        "metrics": metrics,
        "findings": findings,
        "summary_markdown": "\n".join(md_lines),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="校招签约文件确定性合规体检脚本（含审查完整度评估与分句级防误报线索扫描）。"
    )
    parser.add_argument(
        "--input",
        required=True,
        help="符合 doc_schema.json 的抽取结果 JSON 文件路径（传 '-' 可从 stdin 读取）",
    )
    parser.add_argument(
        "--raw-text",
        help="可选：extract_text.py 输出的带段落编号 JSON 文件路径，用于高危条款线索扫描",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="输出格式：json（默认，含 summary_markdown 字段）或 markdown",
    )
    parser.add_argument("--output", help="输出文件路径（省略时打印到 stdout）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        raw_doc = load_json_input(args.input)
        raw_text_payload = load_json_input(args.raw_text) if args.raw_text else None
        result = audit_document(raw_doc, raw_text_payload)
    except SchemaValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    out_text = (
        result["summary_markdown"]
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
