#!/usr/bin/env python3
"""纯 Python 确定性单元测试套件（覆盖全部脚本、法条边界、跨类型隔离、脱敏与端到端样例）。

运行方式：
    python -m unittest evals/test_scripts.py -v
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
EVALS_DIR = REPO_ROOT / "evals"
EXAMPLES_DIR = REPO_ROOT / "examples"

for p in (SCRIPTS_DIR, EVALS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import audit_rules
import check_output
import compare_offers
import extract_text
from schema_validator import SchemaValidationError, lookup_housing_fund_cap, validate_document


# ==============================================================================
# 与 examples/ 中 4 组虚构测试案例严格对应的结构化 JSON Fixture
# ==============================================================================

CASE1_OFFER: Dict[str, Any] = {
    "doc_type": "offer",
    "company_name": "星辰数科（深圳）有限公司",
    "role": "Java 后端开发工程师",
    "city": "深圳",
    "contract_term_type": "fixed",
    "contract_term_months": 36,
    "probation_months": 3,
    "base_monthly_salary": 15000,
    "fixed_base_monthly_salary": 15000,
    "performance_monthly_salary": 0,
    "probation_monthly_salary": 12750,
    "probation_salary_ratio": 0.85,
    "guaranteed_months": 14,
    "target_bonus_months": 1,
    "bonus_written_guaranteed": True,
    "sign_on_bonus": 10000,
    "monthly_allowances": None,
    "housing_fund_base": 15000,
    "housing_fund_rate": 0.12,
    "weekly_work_hours_est": None,
    "liquidated_damages_amount": None,
    "damages_reason_type": None,
    "grad_school_civil_service_waiver": None,
    "evidence": {
        "probation": "[P4] 首次签订固定期限劳动合同3年，试用期3个月，按85%发放。",
        "salary": "[P5] 税前基本月薪15000元/月，书面保底14薪，签字费10000元。",
    },
}

CASE1_PROMISES: Dict[str, Any] = {
    "doc_type": "hr_promise",
    "company_name": "星辰数科（深圳）有限公司",
    "monthly_allowances": 1000,
    "grad_school_civil_service_waiver": "free",
    "weekly_work_hours_est": 42,
    "evidence": {
        "salary": "[P4] 每月有800元房补+200元餐补，合计1000元/月。",
        "damages": "[P5] 考研和考公上岸解约肯定免收违约金。",
    },
}

CASE1_CONTRACT: Dict[str, Any] = {
    "doc_type": "labor_contract",
    "company_name": "星辰数科（深圳）有限公司",
    "role": "Java 后端开发工程师",
    "city": "深圳",
    "contract_term_type": "fixed",
    "contract_term_months": 12,
    "probation_months": 3,
    "base_monthly_salary": 10000,
    "fixed_base_monthly_salary": 4000,
    "performance_monthly_salary": 6000,
    "probation_monthly_salary": 7000,
    "probation_salary_ratio": 0.7,
    "guaranteed_months": 12,
    "target_bonus_months": 1,
    "bonus_written_guaranteed": False,
    "sign_on_bonus": None,
    "monthly_allowances": None,
    "housing_fund_base": 4000,
    "housing_fund_rate": 0.05,
    "weekly_work_hours_est": None,
    "liquidated_damages_amount": 15000,
    "damages_reason_type": "general_resignation",
    "liquidated_damages_conditions": "入职不满2年主动离职须支付违约金15000元",
    "grad_school_civil_service_waiver": None,
    "non_compete_clause": {
        "exists": True,
        "months": 24,
        "has_monthly_compensation": False,
        "compensation_ratio": None,
    },
    "evidence": {
        "probation": "[P6] 固定期限1年，试用期3个月，试用期工资按70%发放（7000元/月）。",
        "salary": "[P8] 月薪10000元，拆分为固定基本工资4000元+月度绩效工资6000元。",
        "damages": "[P14] 未满2年主动离职须支付违约金15000元。",
        "non_compete": "[P16] 离职后24个月竞业限制，离职后不再另行支付月度经济补偿。",
    },
}

CASE2_BIGTECH: Dict[str, Any] = {
    "doc_type": "offer",
    "company_name": "极光互联科技有限公司",
    "role": "后端开发工程师",
    "city": "杭州",
    "contract_term_type": "fixed",
    "contract_term_months": 36,
    "probation_months": 6,
    "base_monthly_salary": 22000,
    "probation_monthly_salary": 17600,
    "probation_salary_ratio": 0.8,
    "guaranteed_months": 12,
    "target_bonus_months": 4,
    "bonus_written_guaranteed": False,
    "sign_on_bonus": 20000,
    "monthly_allowances": 1500,
    "housing_fund_base": 22000,
    "housing_fund_rate": 0.12,
    "weekly_work_hours_est": 52,
    "liquidated_damages_amount": 5000,
    "damages_reason_type": "tripartite_breach",
    "grad_school_civil_service_waiver": None,
}

CASE2_SOE: Dict[str, Any] = {
    "doc_type": "offer",
    "company_name": "华信数科研究院",
    "role": "平台研发工程师",
    "city": "广州",
    "contract_term_type": "fixed",
    "contract_term_months": 36,
    "probation_months": 3,
    "base_monthly_salary": 14000,
    "probation_monthly_salary": 14000,
    "probation_salary_ratio": 1.0,
    "guaranteed_months": 14,
    "target_bonus_months": 0,
    "bonus_written_guaranteed": True,
    "sign_on_bonus": 0,
    "monthly_allowances": 2000,
    "housing_fund_base": 14000,
    "housing_fund_rate": 0.12,
    "weekly_work_hours_est": 40,
    "liquidated_damages_amount": 3000,
    "damages_reason_type": "tripartite_breach",
    "grad_school_civil_service_waiver": "free",
}

CASE2_STARTUP: Dict[str, Any] = {
    "doc_type": "offer",
    "company_name": "云帆智算科技有限公司",
    "role": "AI 应用开发工程师",
    "city": "深圳",
    "contract_term_type": "fixed",
    "contract_term_months": 36,
    "probation_months": 6,
    "base_monthly_salary": 16000,
    "fixed_base_monthly_salary": 8000,
    "performance_monthly_salary": 8000,
    "probation_monthly_salary": 12800,
    "probation_salary_ratio": 0.8,
    "guaranteed_months": 12,
    "target_bonus_months": 6,
    "bonus_written_guaranteed": False,
    "sign_on_bonus": 0,
    "monthly_allowances": None,
    "housing_fund_base": None,
    "housing_fund_rate": None,
    "weekly_work_hours_est": 55,
    "liquidated_damages_amount": 8000,
    "damages_reason_type": "tripartite_breach",
    "grad_school_civil_service_waiver": "none",
}

CASE3_CLEAN: Dict[str, Any] = {
    "doc_type": "labor_contract",
    "company_name": "明德软件技术有限公司",
    "role": "前端开发工程师",
    "city": "上海",
    "contract_term_type": "fixed",
    "contract_term_months": 36,
    "probation_months": 3,
    "base_monthly_salary": 13000,
    "fixed_base_monthly_salary": 13000,
    "performance_monthly_salary": 0,
    "probation_monthly_salary": 13000,
    "probation_salary_ratio": 1.0,
    "guaranteed_months": 12,
    "target_bonus_months": 1,
    "bonus_written_guaranteed": False,
    "sign_on_bonus": 0,
    "monthly_allowances": 0,
    "housing_fund_base": 13000,
    "housing_fund_rate": 0.12,
    "liquidated_damages_amount": 0,
    "non_compete_clause": {"exists": False},
}

CASE4_INTERNSHIP: Dict[str, Any] = {
    "doc_type": "internship",
    "company_name": "启航电商科技有限公司",
    "role": "测试开发实习生",
    "city": "成都",
    "contract_term_months": 4,
    "liquidated_damages_amount": 2000,
    "damages_reason_type": "general_resignation",
    "internship_terms": {
        "daily_salary": 200,
        "has_commercial_insurance": False,
        "conversion_written": False,
        "notice_days": 30,
    },
    "evidence": {
        "insurance": "[P9] 甲方不为乙方购买商业意外伤害保险。",
        "damages": "[P11] 须提前30日书面申请；擅自提前离职支付违约金2000元。",
    },
}


class TestSchemaValidator(unittest.TestCase):
    def test_missing_doc_type_raises(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx:
            validate_document({"company_name": "测试公司"})
        self.assertIn("doc_type", str(ctx.exception))

    def test_unknown_field_provides_typo_suggestion(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx:
            validate_document({"doc_type": "offer", "probation_month": 3})
        self.assertIn("probation_months", str(ctx.exception))

    def test_ratio_over_one_rejected_with_chinese_hint(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx:
            validate_document({"doc_type": "offer", "housing_fund_rate": 12})
        self.assertIn("0.12", str(ctx.exception))

    def test_bool_not_accepted_as_number(self) -> None:
        with self.assertRaises(SchemaValidationError):
            validate_document({"doc_type": "offer", "probation_months": True})

    def test_double_counting_bonus_rejected(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx:
            validate_document(
                {
                    "doc_type": "offer",
                    "guaranteed_months": 15,
                    "target_bonus_months": 3,
                    "bonus_written_guaranteed": False,
                }
            )
        self.assertIn("重复计算", str(ctx.exception))

    def test_salary_split_mismatch_rejected(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx:
            validate_document(
                {
                    "doc_type": "labor_contract",
                    "base_monthly_salary": 15000,
                    "fixed_base_monthly_salary": 5000,
                    "performance_monthly_salary": 5000,
                }
            )
        self.assertIn("薪资字段不一致", str(ctx.exception))

    def test_open_ended_with_months_rejected(self) -> None:
        with self.assertRaises(SchemaValidationError):
            validate_document(
                {
                    "doc_type": "labor_contract",
                    "contract_term_type": "open_ended",
                    "contract_term_months": 36,
                }
            )

    def test_absurd_guaranteed_months_and_weekly_hours_rejected(self) -> None:
        with self.assertRaises(SchemaValidationError) as ctx1:
            validate_document({"doc_type": "offer", "guaranteed_months": 36})
        self.assertIn("24 薪", str(ctx1.exception))

        with self.assertRaises(SchemaValidationError) as ctx2:
            validate_document({"doc_type": "offer", "weekly_work_hours_est": 200})
        self.assertIn("月工时", str(ctx2.exception))


class TestExtractText(unittest.TestCase):
    def test_redaction_and_paragraph_numbering(self) -> None:
        # 先验证本地示例文档提取与段落编号
        contract_path = EXAMPLES_DIR / "case1_offer_vs_contract" / "contract_a_tech.md"
        file_payload = extract_text.extract_document(input_path=str(contract_path), redact=True)
        self.assertGreater(file_payload["paragraph_count"], 10)
        self.assertEqual(file_payload["paragraphs"][0]["id"], "P1")

        # 动态拼装合成编号测试本地掩码（避免源码出现字面量长数字号段）
        syn_18 = "440604" + "20040101" + "1234"
        syn_11 = "138" + "0013" + "8000"
        syn_19 = "6222" + "02123456" + "7890123"
        syn_email = "lin.campus" + "@" + "example.edu.cn"
        sample_text = f"编号 {syn_18}，联系 {syn_11}，卡号 {syn_19}，邮箱 {syn_email}。"

        payload = extract_text.extract_document(raw_text=sample_text, redact=True)
        self.assertEqual(payload["redacted_counts"]["masked_18"], 1)
        self.assertEqual(payload["redacted_counts"]["masked_11"], 1)
        self.assertEqual(payload["redacted_counts"]["masked_16_19"], 1)
        self.assertEqual(payload["redacted_counts"]["masked_email"], 1)
        joined = payload["paragraphs"][0]["text"]
        self.assertNotIn(syn_18, joined)
        self.assertNotIn(syn_11, joined)
        self.assertNotIn(syn_19, joined)
        self.assertNotIn(syn_email, joined)
        self.assertIn("440***********1234", joined)
        self.assertIn("138****8000", joined)
        self.assertIn("6222***********0123", joined)
        self.assertIn("l***@example.edu.cn", joined)

    def test_no_redact_preserves_original(self) -> None:
        syn_11 = "139" + "1234" + "5678"
        syn_19 = "6222" + "02123456" + "7890123"
        payload = extract_text.extract_document(
            raw_text=f"联系 {syn_11}，卡号 {syn_19}。", redact=False
        )
        self.assertIn(syn_11, payload["paragraphs"][0]["text"])
        self.assertIn(syn_19, payload["paragraphs"][0]["text"])

    def test_docx_interleaved_paragraph_and_table_order(self) -> None:
        import zipfile

        # 构造“正文段1 → 表格 → 正文段2”的最小合法 .docx，验证按原始 XML 顺序交错提取
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            "<w:p><w:r><w:t>录用通知书：测试公司</w:t></w:r></w:p>"
            "<w:tbl>"
            "<w:tr><w:tc><w:p><w:r><w:t>月薪</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>15000元</w:t></w:r></w:p></w:tc></w:tr>"
            "<w:tr><w:tc><w:p><w:r><w:t>公积金</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>12%</w:t></w:r></w:p></w:tc></w:tr>"
            "</w:tbl>"
            "<w:p><w:r><w:t>附注：请于5日内回复</w:t></w:r></w:p>"
            "</w:body></w:document>"
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            docx_path = Path(tmpdir) / "sample_offer.docx"
            with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("[Content_Types].xml", content_types)
                zf.writestr("_rels/.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)

            payload = extract_text.extract_document(input_path=str(docx_path))
            texts = [p["text"] for p in payload["paragraphs"]]
            self.assertEqual(
                texts,
                ["录用通知书：测试公司", "月薪 | 15000元", "公积金 | 12%", "附注：请于5日内回复"],
            )

    def test_pdf_payload_preserves_page_numbers(self) -> None:
        payload = extract_text.build_extracted_payload(
            [("第一页第一段", 1), ("第一页第二段", 1), ("第二页正文", 2)],
            source="mock.pdf",
            file_type="pdf",
            page_count=2,
            redact=True,
        )
        self.assertEqual(payload["paragraphs"][0]["page"], 1)
        self.assertEqual(payload["paragraphs"][2]["page"], 2)

    def test_scanned_blank_pdf_triggers_exit_code_3(self) -> None:
        # 纯标准库构造最小合法单页空白 PDF（无需 pypdf 造夹具）
        minimal_blank_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >> endobj\n"
            b"xref\n0 4\n"
            b"0000000000 65535 f \n"
            b"0000000009 00000 n \n"
            b"0000000058 00000 n \n"
            b"0000000115 00000 n \n"
            b"trailer << /Size 4 /Root 1 0 R >>\n"
            b"startxref\n183\n%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "scanned.pdf"
            pdf_path.write_bytes(minimal_blank_pdf)

            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_text.py"), "--input", str(pdf_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            # 若环境有任意 PDF 解析库（pypdf/PyPDF2/fitz/pdfplumber/pdftotext）应返回 3 (SCANNED_PDF_DETECTED)；
            # 若为纯白板标准库沙箱则应返回 2 并输出清晰 NO_PDF_LIBRARY 降级指引。
            if proc.returncode == 3:
                self.assertIn("SCANNED_PDF_DETECTED", proc.stderr)
            else:
                self.assertEqual(proc.returncode, 2, f"Unexpected stderr: {proc.stderr}")
                self.assertIn("NO_PDF_LIBRARY", proc.stderr)


class TestAuditRules(unittest.TestCase):
    def test_probation_legal_boundaries_article_19(self) -> None:
        # (term_type, term_months, probation_months, should_be_high)
        boundary_cases = [
            ("fixed", 2, 0, False),
            ("fixed", 2, 1, True),
            ("fixed", 3, 1, False),
            ("fixed", 3, 2, True),
            ("fixed", 11, 1, False),
            ("fixed", 11, 2, True),
            ("fixed", 12, 2, False),
            ("fixed", 12, 3, True),
            ("fixed", 35, 2, False),
            ("fixed", 35, 3, True),
            ("fixed", 36, 6, False),
            ("fixed", 36, 7, True),
            ("open_ended", None, 6, False),
            ("open_ended", None, 7, True),
            ("task_based", None, 0, False),
            ("task_based", None, 1, True),
            ("probation_only", None, 3, True),
        ]
        for term_type, term_months, prob_months, expect_high in boundary_cases:
            with self.subTest(term_type=term_type, term_months=term_months, prob=prob_months):
                doc = {
                    "doc_type": "labor_contract",
                    "contract_term_type": term_type,
                    "contract_term_months": term_months,
                    "probation_months": prob_months,
                }
                res = audit_rules.audit_document(doc)
                rule_ids = {f["rule_id"] for f in res["findings"]}
                hit = bool(rule_ids & {"PROBATION_DURATION_EXCEEDED", "PROBATION_ONLY_ILLEGAL"})
                self.assertEqual(hit, expect_high)

    def test_probation_salary_ratio_only_and_fixed_base_discount(self) -> None:
        # 仅提供比例 0.75 时也能检出违规
        res = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 10000,
                "probation_salary_ratio": 0.75,
                "probation_months": 3,
            }
        )
        rule_ids = {f["rule_id"] for f in res["findings"]}
        self.assertIn("PROBATION_SALARY_BELOW_80PCT", rule_ids)

        # 按低固定底薪 5000 的 80%（=4000）发试用期工资，相对总月薪 15000 实际仅 26.7%
        res2 = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "fixed_base_monthly_salary": 5000,
                "performance_monthly_salary": 10000,
                "probation_monthly_salary": 4000,
                "probation_salary_ratio": 0.8,
                "probation_months": 6,
            }
        )
        rule_ids2 = {f["rule_id"] for f in res2["findings"]}
        self.assertIn("PROBATION_SALARY_BELOW_80PCT", rule_ids2)
        self.assertIn("SALARY_SPLIT_SEVERE", rule_ids2)

    def test_case1_toxic_contract_full_audit(self) -> None:
        raw_text = extract_text.extract_document(
            input_path=str(EXAMPLES_DIR / "case1_offer_vs_contract" / "contract_a_tech.md")
        )
        res = audit_rules.audit_document(CASE1_CONTRACT, raw_text)
        rule_ids = {f["rule_id"] for f in res["findings"]}

        expected = {
            "PROBATION_DURATION_EXCEEDED",
            "PROBATION_SALARY_BELOW_80PCT",
            "SALARY_SPLIT_SEVERE",
            "CONTRACT_DAMAGES_ILLEGAL",
            "NON_COMPETE_NO_COMPENSATION",
            "REG_WITHHOLD_ID",
            "REG_WAIVE_SOCIAL_INSURANCE",
            "REG_UNCONDITIONAL_TRANSFER",
            "REG_ENTIRE_AGREEMENT",
        }
        self.assertTrue(expected.issubset(rule_ids), f"缺失规则：{expected - rule_ids}")
        # labor_contract 绝不触发三方考研免责提醒
        self.assertNotIn("WAIVER_UNSPECIFIED", rule_ids)

    def test_case3_clean_baseline_zero_false_positives(self) -> None:
        raw_text = extract_text.extract_document(
            input_path=str(EXAMPLES_DIR / "case3_clean_baseline" / "standard_contract.md")
        )
        res = audit_rules.audit_document(CASE3_CLEAN, raw_text)
        self.assertEqual(res["risk_counts"]["HIGH"], 0, f"误报高危：{res['findings']}")
        self.assertEqual(res["risk_counts"]["MEDIUM"], 0, f"误报中危：{res['findings']}")
        self.assertEqual(len(res["findings"]), 0)

    def test_case4_internship_isolated_rules(self) -> None:
        raw_text = extract_text.extract_document(
            input_path=str(EXAMPLES_DIR / "case4_internship" / "internship_agreement.md")
        )
        res = audit_rules.audit_document(CASE4_INTERNSHIP, raw_text)
        rule_ids = {f["rule_id"] for f in res["findings"]}
        self.assertIn("INTERN_NO_INSURANCE", rule_ids)
        self.assertIn("INTERN_LIQUIDATED_DAMAGES", rule_ids)
        self.assertIn("INTERN_LONG_NOTICE", rule_ids)
        self.assertIn("INTERN_CONVERSION_NOT_WRITTEN", rule_ids)
        # 确保不会误报劳动合同法社保红线
        self.assertNotIn("REG_WAIVE_SOCIAL_INSURANCE", rule_ids)

    def test_tripartite_vs_labor_contract_damages_and_waiver(self) -> None:
        # 1) 违约金 12,000 > 月薪 10,000 -> HIGH
        tri_high = audit_rules.audit_document(
            {
                "doc_type": "tripartite",
                "base_monthly_salary": 10000,
                "liquidated_damages_amount": 12000,
                "damages_reason_type": "tripartite_breach",
                "grad_school_civil_service_waiver": None,
            }
        )
        tri_high_ids = {f["rule_id"] for f in tri_high["findings"]}
        self.assertIn("TRIPARTITE_DAMAGES_HIGH", tri_high_ids)
        self.assertIn("WAIVER_UNSPECIFIED", tri_high_ids)

        # 2) 月薪 15,000、违约金 8,000（高于 5,000 均值但未超 1 个月月薪）-> MEDIUM，不自相矛盾
        tri_mid = audit_rules.audit_document(
            {
                "doc_type": "tripartite",
                "base_monthly_salary": 15000,
                "liquidated_damages_amount": 8000,
                "damages_reason_type": "tripartite_breach",
                "grad_school_civil_service_waiver": "free",
            }
        )
        tri_mid_by_id = {f["rule_id"]: f for f in tri_mid["findings"]}
        self.assertIn("TRIPARTITE_DAMAGES_MODERATE", tri_mid_by_id)
        self.assertEqual(tri_mid_by_id["TRIPARTITE_DAMAGES_MODERATE"]["severity"], "MEDIUM")
        self.assertNotIn("TRIPARTITE_DAMAGES_HIGH", tri_mid_by_id)

        hukou = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "liquidated_damages_amount": 50000,
                "damages_reason_type": "hukou",
            }
        )
        hukou_ids = {f["rule_id"] for f in hukou["findings"]}
        self.assertIn("CONTRACT_DAMAGES_HUKOU", hukou_ids)


class TestRealWorldStressSamples(unittest.TestCase):
    """基于官方标准长文本、沪京/最高法真实司法判例及牛客/小红书高频三方条款的回归测试。"""

    REAL_DIR = EXAMPLES_DIR / "real_cases"

    def test_official_mohrss_long_contract_zero_false_positives(self) -> None:
        raw = extract_text.extract_document(
            input_path=str(self.REAL_DIR / "official_mohrss_standard_contract.md")
        )
        self.assertGreater(raw["paragraph_count"], 20)
        doc = {
            "doc_type": "labor_contract",
            "company_name": "中辰智联信息技术有限公司",
            "role": "软件开发工程师",
            "city": "北京",
            "contract_term_type": "fixed",
            "contract_term_months": 36,
            "probation_months": 3,
            "base_monthly_salary": 16000,
            "fixed_base_monthly_salary": 16000,
            "performance_monthly_salary": 0,
            "probation_monthly_salary": 16000,
            "probation_salary_ratio": 1.0,
            "guaranteed_months": 12,
            "target_bonus_months": 2,
            "bonus_written_guaranteed": False,
            "housing_fund_base": 16000,
            "housing_fund_rate": 0.12,
            "liquidated_damages_amount": 0,
            "non_compete_clause": {"exists": False},
        }
        res = audit_rules.audit_document(doc, raw)
        self.assertEqual(res["risk_counts"]["HIGH"], 0, f"官方示范文本误报 HIGH: {res['findings']}")
        self.assertEqual(res["risk_counts"]["MEDIUM"], 0, f"官方示范文本误报 MEDIUM: {res['findings']}")
        self.assertEqual(len(res["findings"]), 0)

    def test_court_case_extended_probation_hukou_and_non_compete(self) -> None:
        raw = extract_text.extract_document(
            input_path=str(self.REAL_DIR / "court_case_extended_probation_and_hukou.md")
        )
        doc = {
            "doc_type": "labor_contract",
            "contract_term_type": "fixed",
            "contract_term_months": 36,
            "probation_months": 3,
            "base_monthly_salary": 21000,
            "probation_monthly_salary": 16800,
            "probation_salary_ratio": 0.8,
            "guaranteed_months": 12,
            "liquidated_damages_amount": 300000,
            "damages_reason_type": "hukou",
            "non_compete_clause": {
                "exists": True,
                "months": 24,
                "has_monthly_compensation": None,
            },
        }
        res = audit_rules.audit_document(doc, raw)
        by_id = {f["rule_id"]: f for f in res["findings"]}
        self.assertIn("REG_EXTEND_PROBATION", by_id)
        self.assertEqual(by_id["REG_EXTEND_PROBATION"]["severity"], "HIGH")
        self.assertIn("CONTRACT_DAMAGES_HUKOU", by_id)
        self.assertEqual(by_id["CONTRACT_DAMAGES_HUKOU"]["severity"], "HIGH")
        self.assertIn("NON_COMPETE_COMPENSATION_UNSPECIFIED", by_id)
        self.assertIn("司法解释（二）", by_id["NON_COMPETE_COMPENSATION_UNSPECIFIED"]["law_ref"])

    def test_court_case_probation_only_and_tripartite_replacement(self) -> None:
        raw = extract_text.extract_document(
            input_path=str(self.REAL_DIR / "court_case_probation_only_and_no_contract.md")
        )
        doc = {
            "doc_type": "labor_contract",
            "contract_term_type": "probation_only",
            "probation_months": 6,
            "base_monthly_salary": 8000,
            "probation_monthly_salary": 6000,
            "probation_salary_ratio": 0.75,
            "guaranteed_months": 12,
        }
        res = audit_rules.audit_document(doc, raw)
        rule_ids = [f["rule_id"] for f in res["findings"]]
        self.assertIn("PROBATION_ONLY_ILLEGAL", rule_ids)
        self.assertIn("PROBATION_SALARY_BELOW_80PCT", rule_ids)
        self.assertIn("REG_TRIPARTITE_REPLACES_CONTRACT", rule_ids)
        # 确认结构化规则已命中时，不会重复吐出 REG_PROBATION_ONLY_CONTRACT
        self.assertNotIn("REG_PROBATION_ONLY_CONTRACT", rule_ids)

    def test_community_bigtech_tripartite_addendum_all_traps(self) -> None:
        raw = extract_text.extract_document(
            input_path=str(self.REAL_DIR / "community_bigtech_tripartite_addendum.md")
        )
        doc = {
            "doc_type": "tripartite",
            "contract_term_type": "fixed",
            "contract_term_months": 36,
            "probation_months": 6,
            "base_monthly_salary": 18000,
            "fixed_base_monthly_salary": 6000,
            "performance_monthly_salary": 12000,
            "probation_monthly_salary": 14400,
            "probation_salary_ratio": 0.8,
            "guaranteed_months": 12,
            "target_bonus_months": 3,
            "bonus_written_guaranteed": False,
            "sign_on_bonus": 30000,
            "monthly_allowances": 870,
            "housing_fund_base": 6000,
            "housing_fund_rate": 0.07,
            "liquidated_damages_amount": 20000,
            "damages_reason_type": "tripartite_breach",
            "grad_school_civil_service_waiver": "none",
        }
        res = audit_rules.audit_document(doc, raw)
        rule_ids = [f["rule_id"] for f in res["findings"]]
        expected = {
            "SALARY_SPLIT_SEVERE",
            "HOUSING_FUND_UNDER_BASE",
            "TRIPARTITE_DAMAGES_HIGH",
            "WAIVER_EXPLICITLY_DENIED",
            "REG_ASYMMETRIC_DAMAGES",
            "REG_SIGN_ON_HARSH_CLAWBACK",
            "REG_UNCONDITIONAL_TRANSFER",
        }
        self.assertTrue(expected.issubset(set(rule_ids)), f"缺失检出：{expected - set(rule_ids)}")
        # 未知城市和缴存年度时不推算公积金差额，避免把工资口径/年度上限当成确定值。
        self.assertIsNone(res["metrics"]["housing_fund_annual_underpayment_gap"])
        # 高危签字费退还命中后，自动抑制普通签字费告警防重复
        self.assertNotIn("REG_SIGN_ON_CLAWBACK", rule_ids)
        # 验证全局按 rule_id 去重
        self.assertEqual(len(rule_ids), len(set(rule_ids)))


class TestCompareOffers(unittest.TestCase):
    def test_case1_diff_with_hr_promises(self) -> None:
        res = compare_offers.diff_offer_and_contract(
            CASE1_OFFER, CASE1_CONTRACT, CASE1_PROMISES
        )
        by_field = {row["field"]: row for row in res["diff_rows"]}

        self.assertEqual(by_field["base_monthly_salary"]["status"], "缩水")
        self.assertEqual(by_field["base_monthly_salary"]["delta"], -5000)
        self.assertEqual(by_field["salary_structure_split"]["status"], "模糊化")
        self.assertEqual(by_field["guaranteed_months"]["status"], "缩水")
        self.assertEqual(by_field["bonus_written_guaranteed"]["status"], "模糊化")
        self.assertEqual(by_field["sign_on_bonus"]["status"], "遗漏")
        self.assertEqual(by_field["sign_on_bonus"]["source"], "Offer 书面")
        self.assertEqual(by_field["monthly_allowances"]["status"], "遗漏")
        self.assertEqual(by_field["monthly_allowances"]["source"], "HR 口头/微信")
        self.assertEqual(by_field["grad_school_civil_service_waiver"]["status"], "遗漏")
        self.assertEqual(by_field["grad_school_civil_service_waiver"]["source"], "HR 口头/微信")
        self.assertEqual(by_field["housing_fund_base"]["status"], "缩水")
        self.assertEqual(by_field["housing_fund_rate"]["status"], "缩水")
        self.assertEqual(by_field["liquidated_damages_amount"]["status"], "缩水")
        self.assertEqual(by_field["non_compete_clause"]["status"], "缩水")

    def test_case2_multi_offers_exact_math_and_null_safety(self) -> None:
        res = compare_offers.compare_multiple_offers(
            [CASE2_BIGTECH, CASE2_SOE, CASE2_STARTUP]
        )
        by_name = {o["company_name"]: o for o in res["offers"]}

        # 1. 极光互联（大厂大小周；首年公积金按 2026 新条例第二个月起缴 11 个月，次年稳态按 12 个月）
        bt = by_name["极光互联科技有限公司"]
        self.assertEqual(bt["probation_first_year_loss"], 26400.0)
        self.assertEqual(bt["paper_total_package"], 390000.0)
        self.assertEqual(bt["steady_guaranteed_cash"], 282000.0)
        self.assertEqual(bt["first_year_guaranteed_cash"], 275600.0)
        self.assertEqual(bt["housing_fund_employer_first_year"], 29040.0)
        self.assertEqual(bt["housing_fund_employer_annual"], 31680.0)
        self.assertEqual(bt["housing_fund_annual_both_sides"], 63360.0)
        self.assertEqual(bt["first_year_comprehensive_value"], 304640.0)
        self.assertEqual(bt["steady_comprehensive_value"], 313680.0)
        self.assertEqual(bt["steady_hourly_rate"], 120.65)
        self.assertTrue(bt["rankable"])

        # 2. 华信数科研究院（央国企稳健型）
        soe = by_name["华信数科研究院"]
        self.assertEqual(soe["probation_first_year_loss"], 0.0)
        self.assertEqual(soe["paper_total_package"], 220000.0)
        self.assertEqual(soe["first_year_guaranteed_cash"], 220000.0)
        self.assertEqual(soe["housing_fund_employer_first_year"], 18480.0)
        self.assertEqual(soe["housing_fund_employer_annual"], 20160.0)
        self.assertEqual(soe["housing_fund_annual_both_sides"], 40320.0)
        self.assertEqual(soe["first_year_comprehensive_value"], 238480.0)
        self.assertEqual(soe["steady_comprehensive_value"], 240160.0)
        self.assertEqual(soe["steady_hourly_rate"], 120.08)
        self.assertTrue(soe["rankable"])

        # 3. 云帆智算（中厂画饼型，公积金与补贴均为 null -> 待确认，且不参与综合排名防反转）
        st = by_name["云帆智算科技有限公司"]
        self.assertEqual(st["probation_first_year_loss"], 19200.0)
        self.assertEqual(st["first_year_guaranteed_cash"], 172800.0)
        self.assertIsNone(st["housing_fund_employer_annual"])
        self.assertIsNone(st["housing_fund_annual_both_sides"])
        self.assertIsNone(st["steady_comprehensive_value"])
        self.assertIsNone(st["steady_hourly_rate"])
        self.assertEqual(st["lower_bound_steady_hourly_cash_only"], 69.82)
        self.assertFalse(st["rankable"])
        self.assertTrue(any("公积金" in m for m in st["missing_items_to_ask_hr"]))
        self.assertIn("待确认", res["markdown_table"])

        # 仅信息完整的可比 Offer 参与综合/时薪排序，缺失项单独列出
        self.assertEqual(
            res["rankings"]["by_steady_hourly_rate"],
            ["极光互联科技有限公司（杭州）", "华信数科研究院（广州）"],
        )
        self.assertEqual(
            res["rankings"]["excluded_due_to_missing_core_fields"],
            ["云帆智算科技有限公司（深圳）"],
        )


class TestRegressionClaudeAndGPTAudit(unittest.TestCase):
    """针对外部第三方审计（Claude / GPT）实测缺陷的全量回归用例。"""

    def test_zero_false_positives_on_employee_protective_clauses(self) -> None:
        protective_sentences = [
            "甲方不得以任何理由扣押乙方的身份证、毕业证。",
            "甲方不会向乙方收取任何押金。",
            "公司不得以任何理由延长试用期。",
            "因公司裁员导致乙方离职的，乙方无需退还签字费。",
            "公司不会要求员工自愿放弃社保。",
        ]
        raw = extract_text.extract_document(raw_text="\n".join(protective_sentences))
        res = audit_rules.audit_document(CASE3_CLEAN, raw)
        self.assertEqual(
            res["findings"],
            [],
            f"员工保护条款不应触发任何误报，实际触发：{res['findings']}",
        )

    def test_true_positives_on_previously_missed_and_line_wrapped_clauses(self) -> None:
        # 1) 保管毕业证原件 + 试用期内无需缴纳社保
        raw1 = extract_text.extract_document(
            raw_text="入职后公司将为员工保管毕业证原件。试用期内无需缴纳社保，转正后起缴。"
        )
        res1 = audit_rules.audit_document(CASE3_CLEAN, raw1)
        by_id1 = {f["rule_id"]: f for f in res1["findings"]}
        self.assertIn("REG_WITHHOLD_ID", by_id1)
        self.assertEqual(by_id1["REG_WITHHOLD_ID"]["source_type"], "raw_text_clue")
        self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", by_id1)
        self.assertEqual(by_id1["REG_WAIVE_SOCIAL_INSURANCE"]["source_type"], "raw_text_clue")

        # 2) PDF 提取常见跨行折断："试用期延长\n三个月"
        raw2 = extract_text.extract_document(
            raw_text="若考核未达预期，公司有权决定试用期延长\n三个月，乙方应予配合。"
        )
        res2 = audit_rules.audit_document(CASE3_CLEAN, raw2)
        rule_ids2 = {f["rule_id"] for f in res2["findings"]}
        self.assertIn("REG_EXTEND_PROBATION", rule_ids2)

        # 3) 跨逗号转折防漏报：“公司不收取押金，但扣押毕业证原件”不能因前半句否定而放过扣证
        raw3 = extract_text.extract_document(raw_text="公司不收取押金，但扣押毕业证原件。")
        res3 = audit_rules.audit_document(CASE3_CLEAN, raw3)
        rule_ids3 = {f["rule_id"] for f in res3["findings"]}
        self.assertIn("REG_WITHHOLD_ID", rule_ids3)
        self.assertNotIn("REG_DEPOSIT", rule_ids3)

    def test_empty_or_minimal_doc_never_claims_compliant(self) -> None:
        # GPT 样例：空壳 Offer JSON
        res_empty = audit_rules.audit_document({"doc_type": "offer", "evidence": {}})
        self.assertEqual(res_empty["audit_coverage"]["completeness_level"], "insufficient")
        self.assertIn("信息不足", res_empty["verdict"])
        self.assertNotIn("整体规范合规", res_empty["verdict"])

        # Claude 样例：仅一句“本合同由双方签订”
        raw_min = extract_text.extract_document(raw_text="本合同由双方签订。")
        res_min = audit_rules.audit_document({"doc_type": "labor_contract"}, raw_min)
        self.assertEqual(res_min["audit_coverage"]["completeness_level"], "insufficient")
        self.assertIn("信息不足", res_min["verdict"])
        self.assertNotIn("整体规范合规", res_min["verdict"])

    def test_hf_employer_only_prevents_double_counting(self) -> None:
        # GPT 精准验证案：税前年薪 120,000 + 公积金全额 12%（公司 14,400 + 个人 14,400）
        # 正确综合价值 = 120,000 + 14,400 = 134,400（绝不可算成 148,800）
        offer_a = {
            "doc_type": "offer",
            "company_name": "测试公司A",
            "base_monthly_salary": 10000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 10000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = dict(offer_a, company_name="测试公司B", housing_fund_rate=0.05)
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        a = res["offers"][0]
        self.assertEqual(a["steady_guaranteed_cash"], 120000.0)
        self.assertEqual(a["housing_fund_employer_annual"], 14400.0)
        self.assertEqual(a["housing_fund_annual_both_sides"], 28800.0)
        self.assertEqual(a["steady_comprehensive_value"], 134400.0)

    def test_missing_hf_cannot_reverse_offer_ranking_and_missing_bonus_flagged(self) -> None:
        # Claude 排名颠倒样例：A 月薪 15,000 公积金缺失 vs B 月薪 14,500 公积金 5%
        offer_a = {
            "doc_type": "offer",
            "company_name": "高薪未知公积金A",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": None,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": None,
            "housing_fund_rate": None,
            "weekly_work_hours_est": 40,
        }
        offer_b = {
            "doc_type": "offer",
            "company_name": "低薪已知公积金B",
            "base_monthly_salary": 14500,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 14500,
            "housing_fund_rate": 0.05,
            "weekly_work_hours_est": 40,
        }
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        a = res["offers"][0]
        self.assertFalse(a["rankable"])
        self.assertIsNone(a["steady_comprehensive_value"])
        self.assertTrue(a["partial_flags"]["paper_total"])
        self.assertTrue(
            any("高薪未知公积金A" in label for label in res["rankings"]["excluded_due_to_missing_core_fields"])
        )
        self.assertFalse(
            any("高薪未知公积金A" in label for label in res["rankings"]["by_steady_comprehensive"])
        )
        self.assertIn("浮动年终待确认", res["markdown_table"])

    def test_diff_city_normalization_and_added_low_hf_not_consistent(self) -> None:
        offer = {
            "doc_type": "offer",
            "city": "深圳",
            "base_monthly_salary": 10000,
            "housing_fund_base": None,
            "housing_fund_rate": None,
            "probation_months": None,
        }
        contract = {
            "doc_type": "labor_contract",
            "city": "深圳市",
            "base_monthly_salary": 10000,
            "housing_fund_base": 2500,
            "housing_fund_rate": 0.05,
            "probation_months": 6,
        }
        res = compare_offers.diff_offer_and_contract(offer, contract)
        by_field = {row["field"]: row for row in res["diff_rows"]}
        self.assertEqual(by_field["city"]["status"], "一致")
        self.assertEqual(by_field["housing_fund_base"]["status"], "待核实")
        self.assertEqual(by_field["housing_fund_rate"]["status"], "缩水")
        self.assertNotEqual(by_field["probation_months"]["status"], "一致")

    def test_legal_refinements_non_compete_and_hukou_art12(self) -> None:
        # 1) 明确约定 25% 竞业补偿不应机械定为 MEDIUM 违法，应为 LOW 提示
        nc_res = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "contract_term_type": "fixed",
                "contract_term_months": 36,
                "probation_months": 3,
                "base_monthly_salary": 15000,
                "probation_salary_ratio": 1.0,
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_monthly_compensation": True,
                    "compensation_ratio": 0.25,
                },
            }
        )
        nc_by_id = {f["rule_id"]: f for f in nc_res["findings"] if f["category"] == "non_compete"}
        self.assertIn("NON_COMPETE_SCOPE_REMINDER", nc_by_id)
        self.assertEqual(nc_by_id["NON_COMPETE_SCOPE_REMINDER"]["severity"], "LOW")
        self.assertIn("NON_COMPETE_ACCESS_UNVERIFIED", nc_by_id)
        self.assertEqual(nc_by_id["NON_COMPETE_ACCESS_UNVERIFIED"]["severity"], "INFO")

        # 2) 落户服务期违约金引用 2025 司法解释二第12条
        hk_res = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "liquidated_damages_amount": 100000,
                "damages_reason_type": "hukou",
            }
        )
        hk = [f for f in hk_res["findings"] if f["rule_id"] == "CONTRACT_DAMAGES_HUKOU"][0]
        self.assertIn("第12条", hk["law_ref"])

    def test_exact_pid_dedup_no_p1_vs_p12_collision_or_p11_p12_dup(self) -> None:
        # 复现探针 #1：P1-P2 跨行断句延长试用期 + P12 单段延长试用期（且 P11 无句号结尾）
        # 必须同时保留 [P12] 与 [P1-P2]，且绝不能因 P11-P12 重复记录 P12！
        paras = [
            {"id": "P1", "text": "经考核如不满意，公司有权将试用期"},
            {"id": "P2", "text": "延长三个月，乙方须配合。"},
        ]
        for i in range(3, 11):
            paras.append({"id": f"P{i}", "text": f"第{i}条正常合同说明条款。"})
        paras.append({"id": "P11", "text": "第十一条 补充说明"})
        paras.append({"id": "P12", "text": "若未达标公司有权单方延长试用期两个月。"})

        res = audit_rules.audit_document(CASE3_CLEAN, {"paragraphs": paras})
        ext_hits = [f for f in res["findings"] if f["rule_id"] == "REG_EXTEND_PROBATION"]
        self.assertEqual(len(ext_hits), 1)
        ev = ext_hits[0]["evidence"]
        self.assertIn("[P12]", ev)
        self.assertIn("[P1-P2]", ev)
        self.assertNotIn("[P11-P12]", ev)

    def test_double_negation_not_exempted(self) -> None:
        # 复现探针 #3：“乙方不得拒绝公司统一保管毕业证原件”与“乙方无权反对延长试用期”必须检出！
        raw = extract_text.extract_document(
            raw_text="入职后乙方不得拒绝公司统一保管毕业证原件。如表现不佳乙方无权反对延长试用期。"
        )
        res = audit_rules.audit_document(CASE3_CLEAN, raw)
        rule_ids = {f["rule_id"] for f in res["findings"]}
        self.assertIn("REG_WITHHOLD_ID", rule_ids)
        self.assertIn("REG_EXTEND_PROBATION", rule_ids)

    def test_force_majeure_and_mutual_exemption_not_asymmetric_damages(self) -> None:
        # 复现探针 #4：不可抗力/双方均免责/学生自身未毕业不构成单方霸王免责，但企业业务调整免责仍须检出
        benign = extract_text.extract_document(
            raw_text=(
                "因不可抗力导致协议无法履行的，甲方不承担违约责任。\n"
                "经协商一致解除的，双方均不承担违约责任。\n"
                "因乙方未取得毕业证导致无法入职的，甲方不承担违约责任。"
            )
        )
        tri_doc = {
            "doc_type": "tripartite",
            "base_monthly_salary": 12000,
            "liquidated_damages_amount": 3000,
            "damages_reason_type": "tripartite_breach",
            "grad_school_civil_service_waiver": "free",
        }
        res_benign = audit_rules.audit_document(tri_doc, benign)
        self.assertNotIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in res_benign["findings"]})

        toxic = extract_text.extract_document(
            raw_text="如因公司业务调整或岗位取消无法接收乙方的，甲方免除违约金且不承担任何违约责任。"
        )
        res_toxic = audit_rules.audit_document(tri_doc, toxic)
        self.assertIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in res_toxic["findings"]})

    def test_adversarial_comma_split_withhold_id(self) -> None:
        # 对抗用例 1：前半句“不得扣押”绝不能因正则跨逗号而放过后半句“统一保管毕业证原件”
        raw = extract_text.extract_document(
            raw_text="甲方不得扣押乙方身份证，但乙方须将毕业证原件交由甲方统一保管。"
        )
        res = audit_rules.audit_document(CASE3_CLEAN, raw)
        self.assertIn("REG_WITHHOLD_ID", {f["rule_id"] for f in res["findings"]})

    def test_adversarial_unilateral_no_consent_extend_probation(self) -> None:
        # 对抗用例 2：“甲方无需经乙方同意即可延长试用期”必须检出；“乙方无需缴纳任何押金”保持零误报
        raw_toxic = extract_text.extract_document(
            raw_text="甲方无需经乙方同意即可延长试用期一个月。"
        )
        res_toxic = audit_rules.audit_document(CASE3_CLEAN, raw_toxic)
        self.assertIn("REG_EXTEND_PROBATION", {f["rule_id"] for f in res_toxic["findings"]})

        raw_benign = extract_text.extract_document(raw_text="入职时乙方无需缴纳任何押金。")
        res_benign = audit_rules.audit_document(CASE3_CLEAN, raw_benign)
        self.assertEqual(res_benign["findings"], [])

    def test_adversarial_broad_transfer_vs_bilateral_consent(self) -> None:
        # 对抗用例 3：“有权根据经营需要调整岗位及薪酬，乙方应予服从”命中 MEDIUM；“须经双方协商一致”零误报
        raw_toxic = extract_text.extract_document(
            raw_text="公司有权根据经营需要调整乙方工作岗位及薪酬，乙方应予服从。"
        )
        res_toxic = audit_rules.audit_document(CASE3_CLEAN, raw_toxic)
        by_id = {f["rule_id"]: f for f in res_toxic["findings"]}
        self.assertIn("REG_UNCONDITIONAL_TRANSFER", by_id)
        self.assertEqual(by_id["REG_UNCONDITIONAL_TRANSFER"]["severity"], "MEDIUM")

        raw_benign = extract_text.extract_document(
            raw_text="公司有权根据经营需要调整乙方工作岗位，但须经甲乙双方协商一致。"
        )
        res_benign = audit_rules.audit_document(CASE3_CLEAN, raw_benign)
        self.assertNotIn("REG_UNCONDITIONAL_TRANSFER", {f["rule_id"] for f in res_benign["findings"]})

    def test_adversarial_self_paid_social_insurance(self) -> None:
        # 对抗用例 4：“试用期内社会保险由乙方自行缴纳”与“不缴纳社保”均命中 HIGH；正常代扣代缴零误报
        for s in ("试用期内社会保险由乙方自行缴纳。", "乙方试用期间公司不缴纳社保。"):
            raw = extract_text.extract_document(raw_text=s)
            res = audit_rules.audit_document(CASE3_CLEAN, raw)
            self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in res["findings"]}, s)

        raw_ok = extract_text.extract_document(
            raw_text="个人应缴纳的社会保险费由甲方每月从工资中依法代扣代缴。"
        )
        res_ok = audit_rules.audit_document(CASE3_CLEAN, raw_ok)
        self.assertNotIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in res_ok["findings"]})

    def test_probation_below_80pct_medium_and_hr_promise_raw_text_coverage(self) -> None:
        # 1) 试用期低于合同约定 80% 应定性为 MEDIUM 并提示核实《实施条例》第15条同岗最低档 80%
        res_prob = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 10000,
                "probation_salary_ratio": 0.7,
                "probation_months": 3,
            }
        )
        prob_item = [f for f in res_prob["findings"] if f["rule_id"] == "PROBATION_SALARY_BELOW_80PCT"][0]
        self.assertEqual(prob_item["severity"], "MEDIUM")
        self.assertIn("相同岗位最低档", prob_item["detail"])

        # 2) hr_promise 传入 raw_text 时，覆盖度不应误报“未提供 --raw-text”
        raw_hr = extract_text.extract_document(raw_text="HR微信：每月房补1000元。")
        res_hr = audit_rules.audit_document(
            {"doc_type": "hr_promise", "monthly_allowances": 1000}, raw_hr
        )
        self.assertTrue(res_hr["raw_text_scanned"])
        self.assertFalse(
            any("未提供 --raw-text" in m for m in res_hr["audit_coverage"]["missing_dimensions"])
        )

    def test_p1_compound_clause_exemption_does_not_bleed(self) -> None:
        # P1-1a：前半句“满两年无需退还签字费”绝不能穿透放过后半句“不满两年裁员按税前全额退还”
        raw_sign = extract_text.extract_document(
            raw_text="乙方入职满两年离职无需退还签字费，但入职不满两年因任何原因离职（含公司优化裁员或未通过试用期）须按税前全额退还签字费。"
        )
        res_sign = audit_rules.audit_document(CASE3_CLEAN, raw_sign)
        self.assertIn("REG_SIGN_ON_HARSH_CLAWBACK", {f["rule_id"] for f in res_sign["findings"]})

        # P1-1b：“因不可抗力或甲方业务调整取消岗位，甲方不承担任何违约责任”不可因含不可抗力而放过业务调整免责
        tri_doc = {
            "doc_type": "tripartite",
            "base_monthly_salary": 15000,
            "liquidated_damages_amount": 5000,
            "damages_reason_type": "tripartite_breach",
            "grad_school_civil_service_waiver": "free",
        }
        raw_asym = extract_text.extract_document(
            raw_text="因不可抗力或甲方业务调整取消岗位，甲方不承担任何违约责任。"
        )
        res_asym = audit_rules.audit_document(tri_doc, raw_asym)
        self.assertIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in res_asym["findings"]})

        # P1-1c：“原则上经双方协商一致，但公司有权根据经营需要单方调整乙方岗位及薪酬”必须检出
        raw_tr = extract_text.extract_document(
            raw_text="合同变更原则上经双方协商一致，但公司有权根据经营需要单方调整乙方岗位及薪酬。"
        )
        res_tr = audit_rules.audit_document(CASE3_CLEAN, raw_tr)
        self.assertIn("REG_UNCONDITIONAL_TRANSFER", {f["rule_id"] for f in res_tr["findings"]})

    def test_p1_tripartite_and_offer_hukou_damages_route_to_art12(self) -> None:
        # P1-2：三方补充协议或 Offer 中的落户服务期违约金同样必须走 2025 司法解释二第12条
        res_tri = audit_rules.audit_document(
            {
                "doc_type": "tripartite",
                "base_monthly_salary": 18000,
                "liquidated_damages_amount": 300000,
                "damages_reason_type": "hukou",
                "grad_school_civil_service_waiver": "free",
            }
        )
        by_id = {f["rule_id"]: f for f in res_tri["findings"]}
        self.assertIn("CONTRACT_DAMAGES_HUKOU", by_id)
        self.assertEqual(by_id["CONTRACT_DAMAGES_HUKOU"]["severity"], "HIGH")
        self.assertIn("第12条", by_id["CONTRACT_DAMAGES_HUKOU"]["law_ref"])
        self.assertNotIn("TRIPARTITE_DAMAGES_HIGH", by_id)

        res_offer = audit_rules.audit_document(
            {
                "doc_type": "offer",
                "liquidated_damages_amount": 50000,
                "damages_reason_type": "hukou",
                "grad_school_civil_service_waiver": "free",
            }
        )
        by_id_o = {f["rule_id"]: f for f in res_offer["findings"]}
        self.assertIn("CONTRACT_DAMAGES_HUKOU", by_id_o)
        self.assertEqual(by_id_o["CONTRACT_DAMAGES_HUKOU"]["severity"], "MEDIUM")

    def test_p1_skeletal_contract_cannot_be_sufficient_and_flags_missing_term(self) -> None:
        # P1-3：残缺合同（有试用期但缺合同期限、缺月薪与底薪拆分）绝不可判为 sufficient
        res = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "probation_months": 6,
                "housing_fund_rate": 0.12,
                "liquidated_damages_amount": 0,
            }
        )
        self.assertEqual(res["audit_coverage"]["completeness_level"], "partial")
        self.assertIn("合同期限与试用期时长", res["audit_coverage"]["missing_dimensions"])
        self.assertIn("薪资结构（底薪/绩效拆分）", res["audit_coverage"]["missing_dimensions"])
        self.assertIn("PROBATION_TERM_MISSING", {f["rule_id"] for f in res["findings"]})

    def test_p1_steady_cash_not_tainted_by_null_sign_on_and_hf_shows_11m_12m(self) -> None:
        # P1-4a：sign_on_bonus=None 但 monthly_allowances=0 时，次年稳态现金与综合价值不应被打（*）
        offer_a = {
            "doc_type": "offer",
            "company_name": "稳健公司A",
            "city": "杭州",
            "base_monthly_salary": 20000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": None,
            "monthly_allowances": 0,
            "housing_fund_base": 20000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = dict(offer_a, company_name="稳健公司B", sign_on_bonus=0)
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        a = res["offers"][0]
        self.assertFalse(a["partial_flags"]["steady_cash"])
        self.assertFalse(a["partial_flags"]["steady_comprehensive"])
        self.assertTrue(a["partial_flags"]["first_year_cash"])

        # P1-4b：Markdown 表格公积金行同时明确展示“首年11月”与“次年12月”单边额，确保表内加总可心算核对
        self.assertIn("首年11月", res["markdown_table"])
        self.assertIn("次年12月", res["markdown_table"])
        self.assertIn("26,400 元", res["markdown_table"])
        self.assertIn("28,800 元", res["markdown_table"])

    def test_p2_diff_city_province_normalization(self) -> None:
        # P2：省级前缀归一化（“广东省深圳市”==“深圳”，“浙江省杭州市余杭区”==“杭州”）
        self.assertEqual(compare_offers._normalize_city("广东省深圳市"), "深圳")
        self.assertEqual(compare_offers._normalize_city("浙江省杭州市余杭区"), "杭州")
        self.assertEqual(compare_offers._normalize_city("新疆维吾尔自治区乌鲁木齐市"), "乌鲁木齐")

        diff_res = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "city": "深圳"},
            {"doc_type": "labor_contract", "city": "广东省深圳市"},
        )
        by_field = {row["field"]: row for row in diff_res["diff_rows"]}
        self.assertEqual(by_field["city"]["status"], "一致")

    def test_p2_diff_non_compete_added_and_probation_ratio_conflict(self) -> None:
        # P2：Offer 未提竞业但合同暗塞竞业 -> 缩水；Offer 与 HR 微信试用期比例冲突 -> 记入 promise_conflicts
        diff_res = compare_offers.diff_offer_and_contract(
            {
                "doc_type": "offer",
                "base_monthly_salary": 15000,
                "probation_salary_ratio": 1.0,
                "non_compete_clause": None,
            },
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "probation_salary_ratio": 0.8,
                "non_compete_clause": {
                    "exists": True,
                    "months": 24,
                    "has_monthly_compensation": False,
                },
            },
            {
                "doc_type": "hr_promise",
                "probation_salary_ratio": 0.85,
            },
        )
        by_field = {row["field"]: row for row in diff_res["diff_rows"]}
        self.assertEqual(by_field["non_compete_clause"]["status"], "缩水")
        self.assertTrue(any("试用期工资比例" in c for c in diff_res["promise_conflicts"]))

    def test_p2_docx_nested_table_no_duplication_and_soft_break(self) -> None:
        # P2：验证 DOCX 软换行 <w:br/> 拆分为独立行防止否定泄露，且嵌套表格不因 .//tr 重复提取
        import zipfile

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            "<w:p><w:r><w:t>第一行条款</w:t><w:br/><w:t>第二行条款</w:t></w:r></w:p>"
            "<w:tbl>"
            "<w:tr><w:tc>"
            "<w:p><w:r><w:t>外层单元格</w:t></w:r></w:p>"
            "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>内层唯一子项</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
            "</w:tc></w:tr>"
            "</w:tbl>"
            "</w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            docx_path = Path(tmpdir) / "nested.docx"
            with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
            lines = extract_text._extract_docx_stdlib(docx_path)
            self.assertIn("第一行条款", lines)
            self.assertIn("第二行条款", lines)
            joined = "\n".join(lines)
            self.assertEqual(joined.count("内层唯一子项"), 1, f"嵌套表格内容重复提取：{lines}")

    def test_p2_requirements_no_unused_python_docx(self) -> None:
        req_text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("python-docx", req_text)

    def test_gpt_p0_salary_split_strict_guaranteed_ranking_reverses_false_winner(self) -> None:
        # GPT 核心财务缺陷复现案：A 公司名义 15k（底薪 5k + 绩效 10k）vs B 公司 12k（全固定底薪）
        offer_a = {
            "doc_type": "offer",
            "company_name": "高绩效拆分A公司",
            "city": "深圳",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 5000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = {
            "doc_type": "offer",
            "company_name": "全额底薪B公司",
            "city": "深圳",
            "base_monthly_salary": 12000,
            "fixed_base_monthly_salary": 12000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 12000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        by_name = {o["company_name"]: o for o in res["offers"]}
        self.assertEqual(by_name["高绩效拆分A公司"]["strict_guaranteed_steady_cash"], 60000.0)
        self.assertEqual(by_name["高绩效拆分A公司"]["floating_annual_performance_cash"], 120000.0)
        self.assertEqual(by_name["全额底薪B公司"]["strict_guaranteed_steady_cash"], 144000.0)
        # 严格底薪保底综合价值与时薪排名：B 公司必须排第一，A 公司不可凭浮动绩效虚高反超！
        self.assertEqual(
            res["rankings"]["by_strict_guaranteed_comprehensive"],
            ["全额底薪B公司（深圳）", "高绩效拆分A公司（深圳）"],
        )
        self.assertEqual(
            res["rankings"]["by_strict_guaranteed_hourly_rate"],
            ["全额底薪B公司（深圳）", "高绩效拆分A公司（深圳）"],
        )
        self.assertIn("严格书面底薪保底年现金", res["markdown_table"])
        self.assertIn("⚠️含浮动月度绩效", res["markdown_table"])

    def test_gpt_p0_partial_performance_guaranteed_floor(self) -> None:
        # 绩效部分书面保底：底薪 5,000 + 绩效 10,000（书面保底 6,000）-> 严格月保底 11,000（年 132,000）
        offer_a = {
            "doc_type": "offer",
            "company_name": "部分保底A",
            "city": "上海",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
            "performance_guaranteed_floor": 6000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = dict(
            offer_a,
            company_name="对照B",
            fixed_base_monthly_salary=15000,
            performance_monthly_salary=0,
            performance_guaranteed_floor=None,
        )
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        a = res["offers"][0]
        self.assertEqual(a["strict_guaranteed_monthly_salary"], 11000.0)
        self.assertEqual(a["floating_monthly_performance"], 4000.0)
        self.assertEqual(a["strict_guaranteed_steady_cash"], 132000.0)

        with self.assertRaises(SchemaValidationError):
            validate_document(
                {
                    "doc_type": "offer",
                    "base_monthly_salary": 15000,
                    "fixed_base_monthly_salary": 5000,
                    "performance_monthly_salary": 10000,
                    "performance_guaranteed_floor": 12000,
                }
            )

    def test_gpt_p1_housing_fund_cites_article_17_across_skill(self) -> None:
        # 核实所有核心文件引用公积金起缴条款均为“第十七条”，绝无“原条例第 15 条”误引
        for rel in (
            "SKILL.md",
            "references/labor_law_campus.md",
            "references/tripartite_traps.md",
            "scripts/compare_offers.py",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("第十七条", text, f"{rel} 缺少《住房公积金管理条例》第十七条引用")
            self.assertNotIn("原条例第 15 条", text, f"{rel} 仍残留第15条误引")
            self.assertNotIn("住房公积金管理条例》第 15 条", text, f"{rel} 仍残留第15条误引")

    def test_gpt_p1_internship_damages_tiered_and_probation_regional_variance(self) -> None:
        # 1) 较小金额实习违约金（800 元）应降级为 MEDIUM 并引用《民法典》第585条，而非一律 HIGH
        res_mid = audit_rules.audit_document(
            {
                "doc_type": "internship",
                "liquidated_damages_amount": 800,
                "internship_terms": {"has_commercial_insurance": True, "notice_days": 7},
            }
        )
        mid_by_id = {f["rule_id"]: f for f in res_mid["findings"]}
        self.assertIn("INTERN_LIQUIDATED_DAMAGES_MODERATE", mid_by_id)
        self.assertEqual(mid_by_id["INTERN_LIQUIDATED_DAMAGES_MODERATE"]["severity"], "MEDIUM")
        self.assertIn("第585条", mid_by_id["INTERN_LIQUIDATED_DAMAGES_MODERATE"]["law_ref"])

        # 2) 协商延长试用期应分流为 MEDIUM 地区口径核实线索，不误报 HIGH
        raw_ext = extract_text.extract_document(raw_text="经双方协商一致可延长试用期两个月。")
        res_ext = audit_rules.audit_document(CASE3_CLEAN, raw_ext)
        ext_item = [f for f in res_ext["findings"] if f["rule_id"] == "REG_EXTEND_PROBATION_MUTUAL"][0]
        self.assertEqual(ext_item["severity"], "MEDIUM")
        self.assertIn("地区司法/行政口径差异", ext_item["law_ref"])

    def test_gpt_p2_schema_validator_single_source_of_truth(self) -> None:
        import schema_validator

        raw_schema = json.loads(
            (REPO_ROOT / "references" / "doc_schema.json").read_text(encoding="utf-8")
        )
        fields = raw_schema["fields"]
        self.assertEqual(schema_validator.ALLOWED_TOP_FIELDS, set(fields.keys()))
        self.assertEqual(schema_validator.DOC_TYPES, tuple(fields["doc_type"]["values"]))
        self.assertEqual(
            schema_validator.NON_COMPETE_FIELDS,
            set(fields["non_compete_clause"]["properties"].keys()),
        )
        self.assertEqual(
            schema_validator.INTERNSHIP_FIELDS,
            set(fields["internship_terms"]["properties"].keys()),
        )

    def test_v26_p0_first_year_strict_guaranteed_cash_and_ranking(self) -> None:
        # GPT 复现案：首年与次年稳态必须同步区分“严格书面底薪保底”与“绩效1.0满发”
        offer_a = {
            "doc_type": "offer",
            "company_name": "高绩效拆分A公司",
            "city": "深圳",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
            "performance_guaranteed_floor": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 5000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = {
            "doc_type": "offer",
            "company_name": "全额底薪B公司",
            "city": "深圳",
            "base_monthly_salary": 12000,
            "fixed_base_monthly_salary": 12000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 12000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        by_name = {o["company_name"]: o for o in res["offers"]}
        self.assertEqual(by_name["高绩效拆分A公司"]["strict_guaranteed_first_year_cash"], 60000.0)
        self.assertEqual(by_name["高绩效拆分A公司"]["first_year_guaranteed_cash"], 180000.0)
        self.assertEqual(by_name["全额底薪B公司"]["strict_guaranteed_first_year_cash"], 144000.0)
        self.assertEqual(
            res["rankings"]["by_strict_guaranteed_first_year_comprehensive"],
            ["全额底薪B公司（深圳）", "高绩效拆分A公司（深圳）"],
        )
        self.assertEqual(
            res["rankings"]["by_strict_guaranteed_first_year_hourly_rate"],
            ["全额底薪B公司（深圳）", "高绩效拆分A公司（深圳）"],
        )
        self.assertIn("首年严格书面底薪保底现金", res["markdown_table"])
        self.assertIn("首年严格底薪保底综合价值", res["markdown_table"])
        self.assertIn("首年实际年现金（绩效按1.0满发", res["markdown_table"])

    def test_v26_p0_first_year_strict_cash_with_probation_discount(self) -> None:
        # 云帆智算（8k 底薪 + 8k 绩效，6个月试用期8折）严格底薪首年 = 96,000 - 8,000*0.2*6 = 86,400
        res = compare_offers.compare_multiple_offers([CASE2_BIGTECH, CASE2_SOE, CASE2_STARTUP])
        by_name = {o["company_name"]: o for o in res["offers"]}
        st = by_name["云帆智算科技有限公司"]
        self.assertEqual(st["strict_guaranteed_steady_cash"], 96000.0)
        self.assertEqual(st["strict_guaranteed_first_year_cash"], 86400.0)

    def test_v26_p0_perf_floor_rejected_when_perf_omitted_or_exceeds_implied_gap(self) -> None:
        # GPT 校验漏洞复现：base=15000, fixed=5000, perf=None, perf_floor=12000（超隐含绩效上限 10000）必须拦截
        with self.assertRaises(SchemaValidationError) as ctx1:
            validate_document(
                {
                    "doc_type": "offer",
                    "base_monthly_salary": 15000,
                    "fixed_base_monthly_salary": 5000,
                    "performance_guaranteed_floor": 12000,
                }
            )
        self.assertIn("performance_guaranteed_floor", str(ctx1.exception))

        # 未提供任何拆分字段却填 perf_floor > 0 也必须拦截
        with self.assertRaises(SchemaValidationError) as ctx2:
            validate_document(
                {
                    "doc_type": "offer",
                    "base_monthly_salary": 15000,
                    "performance_guaranteed_floor": 5000,
                }
            )
        self.assertIn("performance_guaranteed_floor", str(ctx2.exception))

    def test_v26_p1_mutual_probation_extension_medium_vs_unilateral_high(self) -> None:
        # 1) “甲乙双方协商一致，试用期延长一个月。” -> MEDIUM（绝不误报 HIGH）
        raw_mut = extract_text.extract_document(raw_text="甲乙双方协商一致，试用期延长一个月。")
        res_mut = audit_rules.audit_document(CASE3_CLEAN, raw_mut)
        by_id_mut = {f["rule_id"]: f for f in res_mut["findings"]}
        self.assertIn("REG_EXTEND_PROBATION_MUTUAL", by_id_mut)
        self.assertEqual(by_id_mut["REG_EXTEND_PROBATION_MUTUAL"]["severity"], "MEDIUM")
        self.assertNotIn("REG_EXTEND_PROBATION", by_id_mut)

        # 2) 转折后单方延长 -> 仍须命中 HIGH
        raw_uni = extract_text.extract_document(
            raw_text="合同变更原则上经双方协商一致，但甲方有权延长试用期一个月。"
        )
        res_uni = audit_rules.audit_document(CASE3_CLEAN, raw_uni)
        by_id_uni = {f["rule_id"]: f for f in res_uni["findings"]}
        self.assertIn("REG_EXTEND_PROBATION", by_id_uni)
        self.assertEqual(by_id_uni["REG_EXTEND_PROBATION"]["severity"], "HIGH")

    def test_v26_p1_internship_internal_threshold_and_graduating_exception(self) -> None:
        res = audit_rules.audit_document(CASE4_INTERNSHIP)
        dmg = [f for f in res["findings"] if f["rule_id"] == "INTERN_LIQUIDATED_DAMAGES"][0]
        self.assertIn("内部风控筛查阈值", dmg["detail"])
        self.assertIn("并非《民法典》法定分界线", dmg["detail"])
        self.assertIn("10.0 个工作日", dmg["detail"])
        self.assertIn("事实劳动关系", dmg["detail"])
        for rel in ("references/labor_law_campus.md", "references/tripartite_traps.md"):
            self.assertIn("事实劳动关系", (REPO_ROOT / rel).read_text(encoding="utf-8"))

    # ==========================================================================
    # v2.7.0 独立对抗审计子代理全量回归测试（3 P0 + 11 P1 + 12 P2 + 4 E2E）
    # ==========================================================================

    def test_v27_p0_1_first_year_strict_probation_monotonic(self) -> None:
        base_tpl = {
            "doc_type": "offer",
            "city": "北京",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
            "probation_months": 6,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offers = [
            dict(base_tpl, company_name="X1_prob4999", probation_monthly_salary=4999),
            dict(base_tpl, company_name="X2_prob5000", probation_monthly_salary=5000),
            dict(base_tpl, company_name="X3_prob10000", probation_monthly_salary=10000),
            dict(base_tpl, company_name="X4_prob4000_fixed80", probation_monthly_salary=4000, probation_salary_ratio=0.8),
        ]
        res = compare_offers.compare_multiple_offers(offers)
        by_name = {o["company_name"]: o for o in res["offers"]}
        self.assertEqual(by_name["X4_prob4000_fixed80"]["strict_guaranteed_first_year_cash"], 54000.0)
        self.assertEqual(by_name["X1_prob4999"]["strict_guaranteed_first_year_cash"], 59994.0)
        self.assertEqual(by_name["X2_prob5000"]["strict_guaranteed_first_year_cash"], 60000.0)
        self.assertEqual(by_name["X3_prob10000"]["strict_guaranteed_first_year_cash"], 60000.0)
        # 严格单调：涨薪1元绝不可倒跌！
        self.assertLessEqual(
            by_name["X1_prob4999"]["strict_guaranteed_first_year_cash"],
            by_name["X2_prob5000"]["strict_guaranteed_first_year_cash"],
        )
        self.assertLessEqual(
            by_name["X2_prob5000"]["strict_guaranteed_first_year_cash"],
            by_name["X3_prob10000"]["strict_guaranteed_first_year_cash"],
        )

    def test_v27_p0_2_transfer_negated_consent_and_trailing_force(self) -> None:
        cases = [
            "甲方有权根据经营需要调整乙方工作岗位，无需征得乙方同意。",
            "甲方有权单方调整乙方工作地点至全国各分支机构，不必经双方协商一致。",
            "甲方有权根据经营需要调整乙方工作岗位，原则上征得乙方同意，但乙方无条件服从最终安排。",
        ]
        for s in cases:
            raw = extract_text.extract_document(raw_text=s)
            res = audit_rules.audit_document(CASE3_CLEAN, raw)
            self.assertIn("REG_UNCONDITIONAL_TRANSFER", {f["rule_id"] for f in res["findings"]}, s)

    def test_v27_p0_3_personal_social_insurance_share_zero_fp_and_defer_tp(self) -> None:
        raw_ok = extract_text.extract_document(
            raw_text="社会保险费中个人应承担部分由乙方自行承担，单位部分由甲方依法缴纳。"
        )
        res_ok = audit_rules.audit_document(CASE3_CLEAN, raw_ok)
        self.assertEqual(res_ok["findings"], [])

        raw_bad = extract_text.extract_document(raw_text="试用期暂缓缴纳社保，转正后开始办理社会保险。")
        res_bad = audit_rules.audit_document(CASE3_CLEAN, raw_bad)
        self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in res_bad["findings"]})

    def test_v27_p1_1_reject_nan_and_infinity(self) -> None:
        import schema_validator

        with self.assertRaises(SchemaValidationError):
            validate_document({"doc_type": "offer", "base_monthly_salary": float("nan")})
        with self.assertRaises(SchemaValidationError):
            validate_document({"doc_type": "offer", "probation_months": float("inf")})

        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "nan.json"
            p.write_text('{"doc_type": "labor_contract", "probation_months": NaN}', encoding="utf-8")
            with self.assertRaises(SchemaValidationError):
                schema_validator.load_json_input(str(p))

    def test_v27_p1_2_first_year_floating_perf_matches_table(self) -> None:
        a = {
            "doc_type": "offer",
            "company_name": "拆分A",
            "city": "北京",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
            "probation_months": 6,
            "probation_monthly_salary": 4000,
            "probation_salary_ratio": 0.8,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        b = dict(a, company_name="对照B", fixed_base_monthly_salary=15000, performance_monthly_salary=0, probation_monthly_salary=12000)
        res = compare_offers.compare_multiple_offers([a, b])
        self.assertEqual(res["offers"][0]["floating_first_year_performance_cash"], 60000.0)
        self.assertIn("⚠️含首年浮动月度绩效 60,000 元", res["markdown_table"])

    def test_v27_p1_3_diff_non_compete_ratio_shrink_missing_and_source(self) -> None:
        o = {
            "doc_type": "offer",
            "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": 0.5},
        }
        c1 = {
            "doc_type": "labor_contract",
            "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": 0.3},
        }
        c2 = {
            "doc_type": "labor_contract",
            "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": None, "compensation_ratio": None},
        }
        r1 = {r["field"]: r for r in compare_offers.diff_offer_and_contract(o, c1)["diff_rows"]}
        r2 = {r["field"]: r for r in compare_offers.diff_offer_and_contract(o, c2)["diff_rows"]}
        self.assertEqual(r1["non_compete_clause"]["status"], "缩水")
        self.assertEqual(r2["non_compete_clause"]["status"], "模糊化")

        r3 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer"},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": 24, "has_monthly_compensation": False}},
            )["diff_rows"]
        }
        self.assertEqual(r3["non_compete_clause"]["source"], "合同新增")

    def test_v27_p1_4_fixed_zero_falsy_and_inferred_fixed_from_perf(self) -> None:
        # 1) Offer fixed=0, perf=15000 -> Contract fixed=5000, perf=10000 应判“优于承诺”，而非因 0 falsy 误判模糊化
        diff_res = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 15000, "fixed_base_monthly_salary": 0, "performance_monthly_salary": 15000},
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "fixed_base_monthly_salary": 5000, "performance_monthly_salary": 10000},
        )
        by_f = {r["field"]: r for r in diff_res["diff_rows"]}
        self.assertEqual(by_f["salary_structure_split"]["status"], "优于承诺")

        # 2) 仅填 base=15000, fixed=None, perf=10000 须触发 audit_rules 薪资拆分与 compare_offers 告警
        aud = audit_rules.audit_document({"doc_type": "labor_contract", "base_monthly_salary": 15000, "performance_monthly_salary": 10000})
        self.assertIn("SALARY_SPLIT_SEVERE", {f["rule_id"] for f in aud["findings"]})
        self.assertIn("薪资结构（底薪/绩效拆分）", aud["audit_coverage"]["checked_dimensions"])

    def test_v27_p1_5_tripartite_general_resignation_is_high_illegal(self) -> None:
        res = audit_rules.audit_document(
            {
                "doc_type": "tripartite",
                "base_monthly_salary": 15000,
                "liquidated_damages_amount": 5000,
                "damages_reason_type": "general_resignation",
                "liquidated_damages_conditions": "入职后不满两年主动离职须赔5000元违约金",
                "grad_school_civil_service_waiver": "free",
            }
        )
        by_id = {f["rule_id"]: f for f in res["findings"]}
        self.assertIn("CONTRACT_DAMAGES_ILLEGAL", by_id)
        self.assertEqual(by_id["CONTRACT_DAMAGES_ILLEGAL"]["severity"], "HIGH")
        self.assertNotIn("TRIPARTITE_DAMAGES_NORMAL", by_id)

    def test_v27_p1_6_adversative_no_comma_conditions_long_double_neg_and_deemed_consent(self) -> None:
        expected_hits = [
            ("原则上不扣押证件但试用期内须统一保管毕业证原件。", "REG_WITHHOLD_ID", "HIGH", CASE3_CLEAN),
            ("试用期原则上不得延长但经甲方批准可将试用期延长3个月。", "REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN),
            ("公司严禁正式员工放弃社保但试用期不缴纳社保。", "REG_WAIVE_SOCIAL_INSURANCE", "HIGH", CASE3_CLEAN),
            ("如乙方并未通过转正考核甲方有权延长试用期三个月。", "REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN),
            ("如甲方不予转正有权将试用期延长三个月。", "REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN),
            ("乙方不得以任何个人或家庭理由和借口拒绝公司统一保管毕业证原件。", "REG_WITHHOLD_ID", "HIGH", CASE3_CLEAN),
            ("乙方不得拒交毕业证原件由甲方统一保管。", "REG_WITHHOLD_ID", "HIGH", CASE3_CLEAN),
            ("考核未达标时公司可自行延长试用期三个月，视为甲乙双方协商一致。", "REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN),
            ("经双方协商一致可延长试用期1个月，但考核不合格时甲方可决定将试用期延长3个月。", "REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN),
            ("乙方因任何原因离职均须按税前全额退还签字费但公司裁员除外无需退还。", "REG_SIGN_ON_HARSH_CLAWBACK", "HIGH", CASE3_CLEAN),
        ]
        tri_doc = {
            "doc_type": "tripartite",
            "base_monthly_salary": 15000,
            "liquidated_damages_amount": 3000,
            "damages_reason_type": "tripartite_breach",
            "grad_school_civil_service_waiver": "free",
        }
        expected_hits.extend(
            [
                ("甲方因业务调整解约无须支付违约金。", "REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc),
                ("因不可抗力或甲方战略收缩/项目裁撤无法录用，甲方免除违约金。", "REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc),
                ("因不可抗力双方均不承担违约责任，且甲方因任何原因解约均无需支付违约金。", "REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc),
            ]
        )
        for text, rule_id, sev, doc in expected_hits:
            with self.subTest(text=text):
                raw = extract_text.extract_document(raw_text=text)
                res = audit_rules.audit_document(doc, raw)
                by_id = {f["rule_id"]: f for f in res["findings"]}
                self.assertIn(rule_id, by_id, f"漏报：{text} -> {res['findings']}")
                self.assertEqual(by_id[rule_id]["severity"], sev)

    def test_v27_p1_7_unquantified_hukou_and_non_compete_ratio_alone(self) -> None:
        r_hk = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "damages_reason_type": "hukou",
                "liquidated_damages_amount": None,
                "liquidated_damages_conditions": "享受北京落户指标须服务满5年，提前离职赔偿实际损失",
            }
        )
        self.assertIn("CONTRACT_DAMAGES_HUKOU", {f["rule_id"] for f in r_hk["findings"]})

        r_nc = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": None, "compensation_ratio": 0.5},
            }
        )
        nc_ids = {f["rule_id"] for f in r_nc["findings"]}
        self.assertIn("NON_COMPETE_SCOPE_REMINDER", nc_ids)
        self.assertNotIn("NON_COMPETE_COMPENSATION_UNSPECIFIED", nc_ids)

    def test_v27_p1_8_schema_cross_field_illegal_combinations(self) -> None:
        illegal_docs = [
            {"doc_type": "offer", "base_monthly_salary": 10000, "performance_monthly_salary": 15000},
            {"doc_type": "offer", "fixed_base_monthly_salary": 5000, "performance_guaranteed_floor": 999999},
            {"doc_type": "offer", "base_monthly_salary": 0, "probation_monthly_salary": 5000},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": False, "months": 24}},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "has_monthly_compensation": False, "compensation_ratio": 0.5}},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "has_monthly_compensation": True, "compensation_ratio": 1.4}},
            {"doc_type": "labor_contract", "contract_term_type": "task_based", "contract_term_months": 36},
            {"doc_type": "labor_contract", "contract_term_months": 0},
            {"doc_type": "labor_contract", "probation_months": 0, "probation_salary_ratio": 0.6},
        ]
        for bad in illegal_docs:
            with self.subTest(bad=bad):
                with self.assertRaises(SchemaValidationError):
                    validate_document(bad)

    def test_v27_p1_9_redaction_chinese_email_trailing_x_and_bom(self) -> None:
        syn_mob = "138" + "1234" + "5678"
        syn_c16 = "6222" + "02123456" + "7890"
        syn_c17 = "6222" + "02123456" + "78901"
        raw = f"\ufeff\ufeff请发送资料至zhangsan@company.com确认，手机{syn_mob}X，卡A:{syn_c16}x，卡B:{syn_c17}x。"
        payload = extract_text.extract_document(raw_text=raw, redact=True)
        txt = payload["paragraphs"][0]["text"]
        self.assertFalse(txt.startswith("\ufeff"))
        self.assertEqual(payload["redacted_counts"]["masked_email"], 1)
        self.assertEqual(payload["redacted_counts"]["masked_11"], 1)
        self.assertEqual(payload["redacted_counts"]["masked_16_19"], 2)
        self.assertEqual(payload["redacted_counts"]["masked_18"], 0)
        self.assertIn("z***@company.com", txt)

    def test_v27_p1_10_docx_sdt_soft_break_alternate_content_and_corrupt(self) -> None:
        import zipfile

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
            "<w:body>"
            "<w:p><w:r><w:t>甲方不得扣押身份证原件</w:t><w:br/><w:t>甲方有权单方延长试用期3个月</w:t></w:r></w:p>"
            "<w:sdt><w:sdtContent>"
            "<w:p><w:r><w:t>第二条 乙方入职须缴纳保证金5000元。</w:t></w:r></w:p>"
            "</w:sdtContent></w:sdt>"
            "<w:p><mc:AlternateContent>"
            "<mc:Choice><w:r><w:t>月薪15000元</w:t></w:r></mc:Choice>"
            "<mc:Fallback><w:r><w:t>月薪15000元</w:t></w:r></mc:Fallback>"
            "</mc:AlternateContent></w:p>"
            "</w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "complex.docx"
            with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
            payload = extract_text.extract_document(input_path=str(p))
            texts = [para["text"] for para in payload["paragraphs"]]
            self.assertIn("第二条 乙方入职须缴纳保证金5000元。", texts)
            self.assertEqual("\n".join(texts).count("月薪15000元"), 1)
            aud = audit_rules.audit_document(CASE3_CLEAN, payload)
            ids = {f["rule_id"] for f in aud["findings"]}
            self.assertIn("REG_EXTEND_PROBATION", ids)
            self.assertIn("REG_DEPOSIT", ids)

            bad_docx = Path(tmpdir) / "corrupt.docx"
            bad_docx.write_bytes(b"not a zip file")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_text.py"), "--input", str(bad_docx)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("DOCX 文件损坏", proc.stderr)

    def test_v27_p1_11_diff_contract_term_type_transitions(self) -> None:
        r1 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "contract_term_type": "fixed", "contract_term_months": 36},
                {"doc_type": "labor_contract", "contract_term_type": "open_ended"},
            )["diff_rows"]
        }
        self.assertEqual(r1["contract_term_months"]["status"], "优于承诺")

        r2 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "contract_term_type": "open_ended"},
                {"doc_type": "labor_contract", "contract_term_type": "fixed", "contract_term_months": 12},
            )["diff_rows"]
        }
        self.assertEqual(r2["contract_term_months"]["status"], "缩水")

        r3 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "contract_term_type": "fixed", "contract_term_months": 36},
                {"doc_type": "labor_contract", "contract_term_type": "probation_only"},
            )["diff_rows"]
        }
        self.assertEqual(r3["contract_term_months"]["status"], "缩水")

    def test_v27_p2_compare_city_province_ties_disambig_pipe_and_hf_zero(self) -> None:
        self.assertNotEqual(compare_offers._normalize_city("广东省"), compare_offers._normalize_city("江苏省"))
        o1 = {
            "doc_type": "offer",
            "company_name": "大厂A",
            "role": "后端 | 算法",
            "city": "北京",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 10000,
            "performance_monthly_salary": 5000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": None,
            "monthly_allowances": 0,
            "housing_fund_base": None,
            "housing_fund_rate": 0.0,
            "weekly_work_hours_est": 40,
        }
        o2 = dict(o1, role="前端开发")
        res = compare_offers.compare_multiple_offers([o1, o2])
        self.assertNotEqual(res["offers"][0]["offer_label"], res["offers"][1]["offer_label"])
        self.assertFalse(res["offers"][0]["housing_fund_estimated"])
        self.assertIn("后端 \\| 算法", res["markdown_table"])
        self.assertIn(" = ", res["markdown_table"])
        self.assertIn("首年严格底薪保底等效时薪", res["markdown_table"])
        self.assertIn("次年稳态严格底薪保底等效时薪", res["markdown_table"])

        # gm=1, prob_months=6, prob_sal=0 不得算出负首年现金
        o_short = dict(o1, company_name="短月B", guaranteed_months=1, probation_months=6, probation_monthly_salary=0)
        res_short = compare_offers.compare_multiple_offers([o1, o_short])
        self.assertGreaterEqual(res_short["offers"][1]["first_year_guaranteed_cash"], 0.0)

    def test_v27_p2_audit_hf_below_5pct_hr_promise_table_join_comma_neg_and_bad_raw_text(self) -> None:
        r0 = audit_rules.audit_document({"doc_type": "labor_contract", "housing_fund_rate": 0.0})
        by0 = {f["rule_id"]: f for f in r0["findings"]}
        self.assertIn("HOUSING_FUND_RATE_BELOW_5PCT", by0)
        self.assertEqual(by0["HOUSING_FUND_RATE_BELOW_5PCT"]["severity"], "HIGH")

        r_hr = audit_rules.audit_document({"doc_type": "hr_promise", "housing_fund_rate": 0.12})
        self.assertEqual(r_hr["audit_coverage"]["completeness_level"], "partial")
        self.assertEqual(r_hr["audit_coverage"]["semantic_review_status"], "pending_model_review")

        # 表格两行不跨行误拼 + 带逗号纯禁止状语不误报
        r_tbl = audit_rules.audit_document(
            CASE3_CLEAN,
            {"paragraphs": [{"id": "P1", "text": "费用类别 | 按月收取"}, {"id": "P2", "text": "保证金 | 无"}]},
        )
        self.assertEqual(r_tbl["findings"], [])

        r_comma = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text="甲方不得以任何理由，要求乙方缴纳保证金。")
        )
        self.assertEqual(r_comma["findings"], [])

        # CLI --raw-text 传入 JSON 数组应返回退出码 2 而非未捕获异常
        with tempfile.TemporaryDirectory() as tmpdir:
            doc_p = Path(tmpdir) / "doc.json"
            raw_p = Path(tmpdir) / "raw.json"
            doc_p.write_text('{"doc_type": "offer"}', encoding="utf-8")
            raw_p.write_text('["not_a_dict"]', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "audit_rules.py"), "--input", str(doc_p), "--raw-text", str(raw_p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("JSON 对象", proc.stderr)

    def test_v28_p1_1_nc_non_numeric_returns_schema_error_not_typeerror(self) -> None:
        bad_docs = [
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": False, "months": "12个月"}},
            {
                "doc_type": "labor_contract",
                "non_compete_clause": {"exists": True, "has_monthly_compensation": False, "compensation_ratio": "30%"},
            },
        ]
        for bad in bad_docs:
            with self.subTest(bad=bad):
                with self.assertRaises(SchemaValidationError):
                    validate_document(bad)

        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "bad_nc.json"
            p.write_text(json.dumps(bad_docs[0], ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "audit_rules.py"), "--input", str(p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("ERROR:", proc.stderr)
            self.assertNotIn("TypeError", proc.stderr)

    def test_v28_p1_2_strict_first_year_never_exceeds_full_perf_first_year(self) -> None:
        # 7800 与 10000*0.8=8000 相差 2.5%（<=3% 容差），触发 uniform_ratio_on_base；
        # 修复前 9900*0.8=7920 > 7800 会导致 strict_first_year(106920) > full_perf_first_year(106800)
        a = {
            "doc_type": "offer",
            "company_name": "容差边界A",
            "city": "北京",
            "base_monthly_salary": 10000,
            "fixed_base_monthly_salary": 9900,
            "performance_monthly_salary": 100,
            "probation_months": 6,
            "probation_monthly_salary": 7800,
            "probation_salary_ratio": 0.8,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 10000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        b = dict(
            a,
            company_name="对照B",
            fixed_base_monthly_salary=10000,
            performance_monthly_salary=0,
            probation_monthly_salary=8000,
        )
        res = compare_offers.compare_multiple_offers([a, b])
        out_a = {o["company_name"]: o for o in res["offers"]}["容差边界A"]
        self.assertEqual(out_a["first_year_guaranteed_cash"], 106800.0)
        self.assertEqual(out_a["strict_guaranteed_first_year_cash"], 106200.0)
        self.assertLessEqual(out_a["strict_guaranteed_first_year_cash"], out_a["first_year_guaranteed_cash"])

    def test_v28_p1_3_compare_header_escapes_pipe_and_newline(self) -> None:
        tpl = {
            "doc_type": "offer",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 15000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o1 = dict(tpl, company_name="星辰|科技", role="后端|研发", city="北京|海淀")
        o2 = dict(tpl, company_name="银河\n数科", role="前端\n开发", city="上海")
        res = compare_offers.compare_multiple_offers([o1, o2])
        lines = [ln for ln in res["markdown_table"].splitlines() if ln.startswith("|")]
        header_line, sep_line = lines[0], lines[1]
        self.assertIn("星辰\\|科技", header_line)
        self.assertIn("银河 数科", header_line)
        self.assertEqual(header_line.count("|") - header_line.count("\\|"), sep_line.count("|"))

    def test_v28_p1_4_diff_non_compete_dropped_ratio_zero_and_upgrade(self) -> None:
        # 1) 明确比例 0.5 退化为仅写有补偿（ratio=None）-> 模糊化
        r1 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": 0.5}},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": None}},
            )["diff_rows"]
        }
        self.assertEqual(r1["non_compete_clause"]["status"], "模糊化")

        # 2) Offer 有补偿 -> 合同写 compensation_ratio=0.0（has_monthly_compensation=None）-> 缩水
        r2 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": None}},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": None, "compensation_ratio": 0.0}},
            )["diff_rows"]
        }
        self.assertEqual(r2["non_compete_clause"]["status"], "缩水")

        # 3) Offer 无补偿 -> 合同补写 compensation_ratio=0.3（has_monthly_compensation=None）-> 优于承诺
        r3 = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": False, "compensation_ratio": None}},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": None, "compensation_ratio": 0.3}},
            )["diff_rows"]
        }
        self.assertEqual(r3["non_compete_clause"]["status"], "优于承诺")

    def test_v28_p1_5_three_abusive_clauses_not_exempted(self) -> None:
        cases = [
            ("甲方有权根据经营需要调整乙方工作岗位，乙方签署本合同即视为甲乙双方协商一致。", "REG_UNCONDITIONAL_TRANSFER", "MEDIUM"),
            ("甲方有权根据业务需要调整工作岗位，不以征得乙方同意为前提。", "REG_UNCONDITIONAL_TRANSFER", "MEDIUM"),
            ("甲方有权根据经营需要调整工作岗位，无需事先另行以书面形式征得乙方同意。", "REG_UNCONDITIONAL_TRANSFER", "MEDIUM"),
            ("社会保险费中个人部分及单位部分均由乙方自行承担。", "REG_WAIVE_SOCIAL_INSURANCE", "HIGH"),
            ("社保个人应承担部分及公司应缴纳部分一并由员工自行缴纳。", "REG_WAIVE_SOCIAL_INSURANCE", "HIGH"),
            ("入职未满一年因裁员离职须按税前全额退还签字费且不得免除退还责任。", "REG_SIGN_ON_HARSH_CLAWBACK", "HIGH"),
        ]
        for text, rule_id, sev in cases:
            with self.subTest(text=text):
                raw = extract_text.extract_document(raw_text=text)
                res = audit_rules.audit_document(CASE3_CLEAN, raw)
                by_id = {f["rule_id"]: f for f in res["findings"]}
                self.assertIn(rule_id, by_id, f"漏报：{text} -> {res['findings']}")
                self.assertEqual(by_id[rule_id]["severity"], sev)

    def test_v28_p1_6_wrong_dict_raw_text_rejected_with_exit_2_and_hr_promise_label(self) -> None:
        with self.assertRaises(SchemaValidationError):
            audit_rules.audit_document(CASE3_CLEAN, {"doc_type": "labor_contract"})

        with tempfile.TemporaryDirectory() as tmpdir:
            doc_p = Path(tmpdir) / "doc.json"
            raw_p = Path(tmpdir) / "wrong_dict.json"
            doc_p.write_text('{"doc_type": "labor_contract"}', encoding="utf-8")
            raw_p.write_text('{"doc_type": "labor_contract"}', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "audit_rules.py"), "--input", str(doc_p), "--raw-text", str(raw_p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("paragraphs", proc.stderr)

        raw_hr = extract_text.extract_document(raw_text="HR：入职满1年肯定发满2个月年终奖。")
        res_hr = audit_rules.audit_document({"doc_type": "hr_promise", "target_bonus_months": 2}, raw_hr)
        self.assertIn("对话原文已留档（非语义审查）", res_hr["audit_coverage"]["checked_dimensions"])
        self.assertIn("对话原文逐段语义复核（须由 Skill 模型完成）", res_hr["audit_coverage"]["missing_dimensions"])
        self.assertNotIn("原文高危条款正则初筛", res_hr["audit_coverage"]["checked_dimensions"])

    def test_v28_p2_1_nc_zero_ratio_is_high_no_compensation(self) -> None:
        res = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_monthly_compensation": None,
                    "compensation_ratio": 0.0,
                },
            }
        )
        by_id = {f["rule_id"]: f for f in res["findings"]}
        self.assertIn("NON_COMPETE_NO_COMPENSATION", by_id)
        self.assertEqual(by_id["NON_COMPETE_NO_COMPENSATION"]["severity"], "HIGH")

    def test_v28_p2_2_diff_blurred_bonus_still_reports_target_bonus_shrink(self) -> None:
        res = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "guaranteed_months": 13, "bonus_written_guaranteed": True, "target_bonus_months": 4},
            {"doc_type": "labor_contract", "guaranteed_months": 12, "bonus_written_guaranteed": False, "target_bonus_months": 1},
        )
        by_f = {r["field"]: r for r in res["diff_rows"]}
        self.assertEqual(by_f["bonus_written_guaranteed"]["status"], "模糊化")
        self.assertEqual(by_f["target_bonus_months"]["status"], "缩水")

    def test_v28_p2_3_nc_null_exists_with_subfields_rejected(self) -> None:
        with self.assertRaises(SchemaValidationError):
            validate_document(
                {
                    "doc_type": "labor_contract",
                    "non_compete_clause": {"exists": None, "months": 36, "has_monthly_compensation": False},
                }
            )

    def test_v28_p2_4_docx_sdt_table_rows_cells_and_in_cell_br_isolation(self) -> None:
        import zipfile

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:tbl>"
            "<w:sdt><w:sdtContent><w:tr>"
            "<w:sdt><w:sdtContent><w:tc>"
            "<w:p><w:r><w:t>本公司不扣押身份证原件</w:t><w:br/><w:t>收取入职押金2000元</w:t></w:r></w:p>"
            "</w:tc></w:sdtContent></w:sdt>"
            "<w:tc><w:p><w:r><w:t>补充条款</w:t></w:r></w:p></w:tc>"
            "</w:tr></w:sdtContent></w:sdt>"
            "</w:tbl></w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "sdt_table.docx"
            with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
            payload = extract_text.extract_document(input_path=str(p))
            texts = [para["text"] for para in payload["paragraphs"]]
            self.assertTrue(any("本公司不扣押身份证原件；收取入职押金2000元" in t for t in texts), texts)
            aud = audit_rules.audit_document(CASE3_CLEAN, payload)
            ids = {f["rule_id"] for f in aud["findings"]}
            self.assertIn("REG_DEPOSIT", ids)
            self.assertNotIn("REG_WITHHOLD_ID", ids)

    def test_v28_p2_5_extract_text_directory_input_returns_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_text.py"), "--input", tmpdir],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("不是有效文件", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_v28_p2_6_edge_polish_zero_dmg_tripartite_zero_hf_header_join_and_task_based_diff(self) -> None:
        # 1) 三方明确 0 违约金不应误报 WAIVER_UNSPECIFIED
        r_tri = audit_rules.audit_document(
            {"doc_type": "tripartite", "base_monthly_salary": 15000, "liquidated_damages_amount": 0}
        )
        self.assertNotIn("WAIVER_UNSPECIFIED", {f["rule_id"] for f in r_tri["findings"]})

        # 2) hf_rate=0 时 HOUSING_FUND_UNDER_BASE 不输出“按当前 0.0% 比例”误导数字
        r_hf = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_base": 0, "housing_fund_rate": 0.0}
        )
        by_hf = {f["rule_id"]: f for f in r_hf["findings"]}
        self.assertIn("HOUSING_FUND_UNDER_BASE", by_hf)
        self.assertNotIn("0.0%", by_hf["HOUSING_FUND_UNDER_BASE"]["detail"])

        # 3) 单列表头（冒号结尾）+ 下一行含表格分隔符不跨行误拼
        r_hdr = audit_rules.audit_document(
            CASE3_CLEAN,
            {"paragraphs": [{"id": "P1", "text": "费用明细：收取"}, {"id": "P2", "text": "保证金 | 0元"}]},
        )
        self.assertEqual(r_hdr["findings"], [])

        # 4) task_based -> task_based 与 probation_only -> probation_only 均判一致
        for ttype in ("task_based", "probation_only"):
            diff_r = {
                r["field"]: r
                for r in compare_offers.diff_offer_and_contract(
                    {"doc_type": "offer", "contract_term_type": ttype},
                    {"doc_type": "labor_contract", "contract_term_type": ttype},
                )["diff_rows"]
            }
            self.assertEqual(diff_r["contract_term_months"]["status"], "一致", ttype)

    def test_v281_p1_1_diff_non_compete_no_comp_months_and_schema_true_zero(self) -> None:
        # 1) schema_validator 必须拦截 has_monthly_compensation=True 且 compensation_ratio=0.0 的自相矛盾
        with self.assertRaises(SchemaValidationError):
            validate_document(
                {
                    "doc_type": "labor_contract",
                    "non_compete_clause": {
                        "exists": True,
                        "months": 12,
                        "has_monthly_compensation": True,
                        "compensation_ratio": 0.0,
                    },
                }
            )

        # 2) Offer 未写补偿 -> 合同明确无补偿或 0% 须判“缩水”（绝不判一致）
        for contract_nc in (
            {"exists": True, "months": 12, "has_monthly_compensation": False, "compensation_ratio": None},
            {"exists": True, "months": 12, "has_monthly_compensation": None, "compensation_ratio": 0.0},
        ):
            r = {
                row["field"]: row
                for row in compare_offers.diff_offer_and_contract(
                    {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": 12}},
                    {"doc_type": "labor_contract", "non_compete_clause": contract_nc},
                )["diff_rows"]
            }
            self.assertEqual(r["non_compete_clause"]["status"], "缩水", contract_nc)

        # 3) Offer 写明期限 12 个月 -> 合同漏写期限 -> 模糊化；Offer 漏写期限 -> 合同补写 24 个月 -> 待核实
        r_drop_m = {
            row["field"]: row
            for row in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": 0.3}},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": None, "has_monthly_compensation": True, "compensation_ratio": 0.3}},
            )["diff_rows"]
        }
        self.assertEqual(r_drop_m["non_compete_clause"]["status"], "模糊化")

        r_add_m = {
            row["field"]: row
            for row in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "non_compete_clause": {"exists": True, "months": None, "has_monthly_compensation": True, "compensation_ratio": 0.3}},
                {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "months": 24, "has_monthly_compensation": True, "compensation_ratio": 0.3}},
            )["diff_rows"]
        }
        self.assertEqual(r_add_m["non_compete_clause"]["status"], "待核实")

    def test_v281_p1_2_strict_probation_monotonicity_zero_cliff(self) -> None:
        base_tpl = {
            "doc_type": "offer",
            "city": "北京",
            "base_monthly_salary": 10000,
            "probation_months": 6,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 10000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        # 复现审计报告中的 +1 元阶跃与 50/50 拆分阶跃
        o1 = dict(base_tpl, company_name="C1", fixed_base_monthly_salary=9500, performance_monthly_salary=500, probation_salary_ratio=0.8, probation_monthly_salary=7699)
        o2 = dict(base_tpl, company_name="C2", fixed_base_monthly_salary=9500, performance_monthly_salary=500, probation_salary_ratio=0.8, probation_monthly_salary=7700)
        res_cliff = compare_offers.compare_multiple_offers([o1, o2])
        m_cliff = {o["company_name"]: o for o in res_cliff["offers"]}
        self.assertLessEqual(m_cliff["C1"]["strict_guaranteed_first_year_cash"], m_cliff["C2"]["strict_guaranteed_first_year_cash"])

        # 参数网格遍历：在全部通过 Schema 校验的有效组合下，提升 probation_monthly_salary 绝不倒跌，且恒满足 strict <= full
        checked_points = 0
        for ratio in (0.8, None):
            for fixed in (0, 3000, 5000, 9500, 10000):
                perf = 10000 - fixed
                prev_strict = -1.0
                for psal in (0, 2000, 4000, 4100, 5000, 7699, 7700, 8000, 9500, 10000):
                    cand = dict(
                        base_tpl,
                        company_name="GridA",
                        fixed_base_monthly_salary=fixed,
                        performance_monthly_salary=perf,
                        probation_salary_ratio=ratio,
                        probation_monthly_salary=psal,
                    )
                    ref = dict(base_tpl, company_name="RefB", fixed_base_monthly_salary=10000, performance_monthly_salary=0)
                    try:
                        out = compare_offers.compare_multiple_offers([cand, ref])["offers"][0]
                    except SchemaValidationError:
                        continue
                    checked_points += 1
                    self.assertLessEqual(out["strict_guaranteed_first_year_cash"], out["first_year_guaranteed_cash"])
                    self.assertGreaterEqual(
                        out["strict_guaranteed_first_year_cash"],
                        prev_strict,
                        f"非单调: ratio={ratio}, fixed={fixed}, psal={psal}",
                    )
                    prev_strict = out["strict_guaranteed_first_year_cash"]
        self.assertGreaterEqual(checked_points, 60)

    def test_v281_p1_3_clawback_exempt_no_return_and_conditional_denial(self) -> None:
        lawful = [
            "如因公司裁员或业务优化导致离职，乙方不退还签字费。",
            "因非个人原因解除劳动合同的，已发放签字费不予收回。",
        ]
        for s in lawful:
            raw = extract_text.extract_document(raw_text=s)
            res = audit_rules.audit_document(CASE3_CLEAN, raw)
            self.assertEqual(res["findings"], [], f"误报：{s} -> {res['findings']}")

        abusive = "签字费在未获公司免除退还批准前离职须按税前全额退还。"
        res_bad = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=abusive))
        self.assertIn("REG_SIGN_ON_HARSH_CLAWBACK", {f["rule_id"] for f in res_bad["findings"]})

    def test_v281_p1_4_withhold_id_lawful_self_custody_zero_fp_and_dept_custody_caught(self) -> None:
        lawful = [
            "入职后乙方应妥善保管好个人身份证、毕业证及工牌等证件，遗失责任自负。",
            "报到时需出示身份证与毕业证原件核验，核验后请自行保管毕业证原件。",
        ]
        for s in lawful:
            raw = extract_text.extract_document(raw_text=s)
            res = audit_rules.audit_document(CASE3_CLEAN, raw)
            self.assertEqual(res["findings"], [], f"误报：{s} -> {res['findings']}")

        abusive = "乙方入职报到时须将毕业证、学位证原件交由甲方人事部保管，满一年后退还。"
        res_bad = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=abusive))
        by_id = {f["rule_id"]: f for f in res_bad["findings"]}
        self.assertIn("REG_WITHHOLD_ID", by_id)
        self.assertEqual(by_id["REG_WITHHOLD_ID"]["severity"], "HIGH")

    def test_v281_p2_1_bare_cr_markdown_escaping_and_pipe_truncation_safety(self) -> None:
        tpl = {
            "doc_type": "offer",
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 15000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        res = compare_offers.compare_multiple_offers(
            [
                dict(tpl, company_name="星辰\r科技", role="后端\r开发", city="北京\r海淀"),
                dict(tpl, company_name="银河数科", role="前端", city="上海"),
            ]
        )
        self.assertNotIn("\r", res["markdown_table"])
        tlines = [ln for ln in res["markdown_table"].splitlines() if ln.startswith("|")]
        col_counts = {ln.count("|") - ln.count("\\|") for ln in tlines}
        self.assertEqual(len(col_counts), 1, col_counts)

        # audit_rules 截断发生在转义之前，且剥离裸 \r，绝不把 \| 截断成孤立反斜杠
        ev_with_pipe_at_57 = "a" * 56 + "|b\rc" * 5
        doc_pipe = dict(CASE3_CLEAN, probation_months=6, contract_term_months=12, evidence={"probation": ev_with_pipe_at_57})
        aud = audit_rules.audit_document(doc_pipe)
        self.assertNotIn("\r", aud["summary_markdown"])
        self.assertNotIn("\\...", aud["summary_markdown"])
        alines = [ln for ln in aud["summary_markdown"].splitlines() if ln.startswith("|")]
        self.assertEqual({ln.count("|") - ln.count("\\|") for ln in alines}, {7})

    def test_v281_p2_2_social_insurance_tongchou_comma_subsidy_and_post_probation(self) -> None:
        abusive_cases = [
            "社会保险费中个人部分及单位统筹部分均由乙方自行缴纳。",
            "社会保险费中，个人应承担部分由乙方自行承担，单位应承担部分亦由乙方自行承担。",
            "每月随工资发放500元社保补贴，不再为乙方缴纳社会保险。",
            "入职满三个月转正后公司才开始为其办理并缴纳社会保险。",
        ]
        for s in abusive_cases:
            with self.subTest(s=s):
                res = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=s))
                by_id = {f["rule_id"]: f for f in res["findings"]}
                self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", by_id, s)
                self.assertEqual(by_id["REG_WAIVE_SOCIAL_INSURANCE"]["severity"], "HIGH")

        # 合法解除后停缴表述不误报
        ok_res = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text="劳动合同解除后公司不再为乙方缴纳社会保险。")
        )
        self.assertEqual(ok_res["findings"], [])

    def test_v281_p2_3_and_p2_4_diff_omitted_term_and_audit_deposit_transfer_asymmetric_hukou(self) -> None:
        r_omit = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "contract_term_type": "task_based"},
                {"doc_type": "labor_contract"},
            )["diff_rows"]
        }
        self.assertEqual(r_omit["contract_term_months"]["status"], "遗漏")

        r_blur = {
            r["field"]: r
            for r in compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "contract_term_type": "fixed", "contract_term_months": 36},
                {"doc_type": "labor_contract", "contract_term_type": "fixed"},
            )["diff_rows"]
        }
        self.assertEqual(r_blur["contract_term_months"]["status"], "模糊化")

        # 出差押金报销不误报；支付保证金/单方调岗/签字即认可/无须承担违约金全检出；hukou+0元不误报
        self.assertEqual(
            audit_rules.audit_document(
                CASE3_CLEAN, extract_text.extract_document(raw_text="员工出差住宿缴纳押金可凭票据向公司报销。")
            )["findings"],
            [],
        )
        self.assertIn(
            "REG_DEPOSIT",
            {
                f["rule_id"]
                for f in audit_rules.audit_document(
                    CASE3_CLEAN, extract_text.extract_document(raw_text="入职时须向公司支付5000元入职保证金。")
                )["findings"]
            },
        )
        for tr_s in (
            "甲方有权根据实际需要单方调岗或降薪，乙方应配合执行。",
            "甲方有权根据经营需要调整乙方工作岗位，乙方签字即认可经双方协商一致。",
        ):
            self.assertIn(
                "REG_UNCONDITIONAL_TRANSFER",
                {f["rule_id"] for f in audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=tr_s))["findings"]},
                tr_s,
            )
        tri_doc = {
            "doc_type": "tripartite",
            "base_monthly_salary": 15000,
            "liquidated_damages_amount": 3000,
            "damages_reason_type": "tripartite_breach",
            "grad_school_civil_service_waiver": "free",
        }
        self.assertIn(
            "REG_ASYMMETRIC_DAMAGES",
            {f["rule_id"] for f in audit_rules.audit_document(tri_doc, extract_text.extract_document(raw_text="甲方无须承担违约金。"))["findings"]},
        )
        r_hk0 = audit_rules.audit_document(
            {"doc_type": "tripartite", "damages_reason_type": "hukou", "liquidated_damages_amount": 0}
        )
        self.assertNotIn("CONTRACT_DAMAGES_HUKOU", {f["rule_id"] for f in r_hk0["findings"]})

    def test_v281_p2_5_extract_text_utf16_bom_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "utf16_offer.txt"
            p.write_bytes("第一条 试用期三个月，税前月薪15000元。".encode("utf-16"))
            payload = extract_text.extract_document(input_path=str(p))
            self.assertEqual(payload["paragraphs"][0]["text"], "第一条 试用期三个月，税前月薪15000元。")

    def test_v29_p1_1_missing_hf_base_excluded_from_official_ranking_with_ref_scenario(self) -> None:
        # GPT 复现案：A 月薪 12000 公积金基数未知(12%) vs B 月薪 12000 基数明确 5000(12%)
        # A 绝不可用估算基数压过 B 进入正式综合排名，仅可提供独立参考情景
        offer_a = {
            "doc_type": "offer",
            "company_name": "A公司_未知基数",
            "city": "杭州",
            "base_monthly_salary": 12000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": None,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_b = dict(offer_a, company_name="B公司_明确基数5000", housing_fund_base=5000)
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        by_name = {o["company_name"]: o for o in res["offers"]}
        a, b = by_name["A公司_未知基数"], by_name["B公司_明确基数5000"]

        self.assertFalse(a["rankable"])
        self.assertTrue(a["housing_fund_estimated"])
        self.assertIsNone(a["housing_fund_employer_annual"])
        self.assertIsNone(a["steady_comprehensive_value"])
        self.assertIsNone(a["steady_hourly_rate"])
        self.assertEqual(a["housing_fund_estimated_scenario"]["steady_comprehensive_ref"], 161280.0)
        self.assertEqual(a["housing_fund_estimated_scenario"]["employer_annual"], 17280.0)

        self.assertTrue(b["rankable"])
        self.assertEqual(b["steady_comprehensive_value"], 151200.0)
        self.assertEqual(res["rankings"]["by_steady_comprehensive"], ["B公司_明确基数5000（杭州）"])
        self.assertEqual(res["rankings"]["excluded_due_to_missing_core_fields"], ["A公司_未知基数（杭州）"])
        self.assertIn("不入正式排名", res["markdown_table"])

    def test_v29_p1_2_hf_under_base_requires_official_city_year_cap(self) -> None:
        # 北京 2026 年官方上限为 36,348；30,000 月薪、20,000 基数不可能据此认定已触顶。
        r_not_capped = audit_rules.audit_document(
            {"doc_type": "labor_contract", "city": "北京", "housing_fund_policy_year": 2026, "base_monthly_salary": 30000, "housing_fund_base": 20000, "housing_fund_rate": 0.12}
        )
        by_not_capped = {f["rule_id"]: f for f in r_not_capped["findings"]}
        self.assertEqual(by_not_capped["HOUSING_FUND_UNDER_BASE"]["severity"], "MEDIUM")
        self.assertIn("36,348", by_not_capped["HOUSING_FUND_UNDER_BASE"]["detail"])

        # 只有明确城市、年度且基数达到官方上限，才降为 LOW 核实提示。
        r_cap = audit_rules.audit_document(
            {"doc_type": "labor_contract", "city": "北京市", "housing_fund_policy_year": 2026, "base_monthly_salary": 50000, "housing_fund_base": 36348, "housing_fund_rate": 0.12}
        )
        by_cap = {f["rule_id"]: f for f in r_cap["findings"]}
        self.assertEqual(by_cap["HOUSING_FUND_UNDER_BASE"]["severity"], "LOW")
        self.assertIn("年度上限", by_cap["HOUSING_FUND_UNDER_BASE"]["title"])

        # 城市或年度未知时不得猜测上限。
        r_unknown = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 30000, "housing_fund_base": 20000, "housing_fund_rate": 0.12}
        )
        by_unknown = {f["rule_id"]: f for f in r_unknown["findings"]}
        self.assertEqual(by_unknown["HOUSING_FUND_UNDER_BASE"]["severity"], "MEDIUM")

        # 即使差额只有 10%，若城市/年度未匹配官方上限，也不能把“基数偏高”当成已核验的触顶事实。
        r_unknown_small_gap = audit_rules.audit_document(
            {"doc_type": "labor_contract", "city": "未收录城市", "housing_fund_policy_year": 2026,
             "base_monthly_salary": 30000, "housing_fund_base": 27000}
        )
        by_small_gap = {f["rule_id"]: f for f in r_unknown_small_gap["findings"]}
        self.assertEqual(by_small_gap["HOUSING_FUND_UNDER_BASE"]["severity"], "MEDIUM")

        # 真实低基数（10,000 月薪仅按 3,000 基数缴存）仍保持 MEDIUM 预警
        r_low = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 10000, "housing_fund_base": 3000, "housing_fund_rate": 0.05}
        )
        by_low = {f["rule_id"]: f for f in r_low["findings"]}
        self.assertEqual(by_low["HOUSING_FUND_UNDER_BASE"]["severity"], "MEDIUM")

    def test_v29_p1_3_hr_promise_cites_civil_code_469_and_labor_law_10(self) -> None:
        res = audit_rules.audit_document({"doc_type": "hr_promise", "monthly_allowances": 1000})
        f0 = res["findings"][0]
        self.assertEqual(f0["rule_id"], "HR_PROMISE_NON_BINDING")
        self.assertIn("469", f0["law_ref"])
        self.assertIn("第10条", f0["law_ref"])
        self.assertNotIn("不具独立劳动合同效力", f0["title"])

    def test_v29_p2_risk_nature_separation_in_json_and_markdown(self) -> None:
        doc = {
            "doc_type": "labor_contract",
            "contract_term_type": "fixed",
            "contract_term_months": 12,
            "probation_months": 3,
            "base_monthly_salary": 15000,
            "fixed_base_monthly_salary": 5000,
            "performance_monthly_salary": 10000,
        }
        raw = extract_text.extract_document(raw_text="甲方有权根据经营需要单方调岗或降薪。")
        res = audit_rules.audit_document(doc, raw)
        by_id = {f["rule_id"]: f for f in res["findings"]}
        self.assertEqual(by_id["PROBATION_DURATION_EXCEEDED"]["risk_nature"], "legal_compliance")
        self.assertEqual(by_id["SALARY_SPLIT_SEVERE"]["risk_nature"], "financial_performance")
        self.assertEqual(by_id["REG_UNCONDITIONAL_TRANSFER"]["risk_nature"], "career_rights")
        self.assertGreaterEqual(res["risk_nature_counts"]["legal_compliance"], 1)
        self.assertGreaterEqual(res["risk_nature_counts"]["financial_performance"], 1)
        self.assertGreaterEqual(res["risk_nature_counts"]["career_rights"], 1)
        self.assertIn("| 风险等级 | 风险性质 | 来源 |", res["summary_markdown"])
        self.assertIn("法律合规高危", res["verdict"])
        self.assertIn("财务/履约高危", res["verdict"])

        # 强校验：audit_rules.py 中每一条 rule_id 均须显式登记在 RULE_RISK_NATURE，杜绝静默兜底
        import re

        src = (SCRIPTS_DIR / "audit_rules.py").read_text(encoding="utf-8")
        defined_ids = set(re.findall(r'rule_id="([A-Z0-9_]+)"', src))
        defined_ids |= {row[0] for row in audit_rules.RAW_TEXT_PATTERNS}
        defined_ids.add("REG_EXTEND_PROBATION_MUTUAL")
        missing_map = defined_ids - set(audit_rules.RULE_RISK_NATURE.keys())
        self.assertEqual(missing_map, set(), f"未登记 risk_nature 的规则：{missing_map}")

    def test_v29_docx_header_footer_footnote_strict_ns_and_extraction_limitations(self) -> None:
        import zipfile

        # 使用 ISO Strict OOXML 命名空间并把押金条款藏在 footnotes.xml，同时包含 separator 占位节点
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main">'
            "<w:body><w:p><w:r><w:t>第一条 试用期三个月。</w:t></w:r></w:p></w:body></w:document>"
        )
        hdr_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:hdr xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main">'
            "<w:p><w:r><w:t>星辰科技录用协议页眉</w:t></w:r></w:p></w:hdr>"
        )
        fn_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:footnotes xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main">'
            '<w:footnote w:type="separator"><w:p><w:r><w:t>---</w:t></w:r></w:p></w:footnote>'
            '<w:footnote w:id="1"><w:p><w:r><w:t>注：入职报到须缴纳工服押金500元。</w:t></w:r></w:p></w:footnote>'
            "</w:footnotes>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "strict_notes.docx"
            with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/header1.xml", hdr_xml)
                zf.writestr("word/footnotes.xml", fn_xml)
            payload = extract_text.extract_document(input_path=str(p))
            texts = [para["text"] for para in payload["paragraphs"]]
            self.assertIn("第一条 试用期三个月。", texts)
            self.assertIn("星辰科技录用协议页眉", texts)
            self.assertIn("注：入职报到须缴纳工服押金500元。", texts)
            self.assertNotIn("---", texts)
            self.assertIn("页眉/页脚/脚注/尾注", payload["extraction_limitations"])
            aud = audit_rules.audit_document(CASE3_CLEAN, payload)
            self.assertIn("REG_DEPOSIT", {f["rule_id"] for f in aud["findings"]})

    def test_v29_diff_heading_cr_sanitized_and_non_compete_unspecified_ratio_to_low(self) -> None:
        res = compare_offers.diff_offer_and_contract(
            {
                "doc_type": "offer",
                "company_name": "Offer司",
                "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": None},
            },
            {
                "doc_type": "labor_contract",
                "company_name": "合同司\r非法\n### 伪造标题",
                "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": True, "compensation_ratio": 0.05},
            },
        )
        self.assertNotIn("\r", res["markdown_table"])
        h3_lines = [ln for ln in res["markdown_table"].splitlines() if ln.startswith("### ")]
        self.assertEqual(len(h3_lines), 1, h3_lines)
        by_f = {r["field"]: r for r in res["diff_rows"]}
        self.assertEqual(by_f["non_compete_clause"]["status"], "待核实")

    def test_v29_withhold_verify_return_zero_fp_and_dept_archive_subsidy_caught(self) -> None:
        ok = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text="报到时须将身份证原件交由公司核验后退还本人保管。")
        )
        self.assertEqual(ok["findings"], [])

        for bad_id in (
            "入职报到时须将毕业证原件交人力资源部保管一年。",
            "毕业证原件须留存于公司档案室保管至试用期满。",
        ):
            r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad_id))
            self.assertIn("REG_WITHHOLD_ID", {f["rule_id"] for f in r["findings"]}, bad_id)

        r_sub = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text="公司每月发放800元社保现金补贴替代参保，不再办理社保。")
        )
        self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in r_sub["findings"]})

    def test_v29_teleai_security_hygiene_zero_http_token_sensitive_tmp(self) -> None:
        import re

        skill_md = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        for heading in ("## 适用场景", "## 执行步骤", "## 输入输出示例", "## 边界与失败处理"):
            self.assertIn(heading, skill_md)
        self.assertNotIn("/tmp/", skill_md)

        for rel in (
            "SKILL.md",
            "references/doc_schema.json",
            "references/labor_law_campus.md",
            "references/tripartite_traps.md",
            "scripts/schema_validator.py",
            "scripts/extract_text.py",
            "scripts/audit_rules.py",
            "scripts/compare_offers.py",
        ):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("http://", content, rel)
            self.assertNotIn("https://", content, rel)
            self.assertIsNone(re.search(r"\btoken\b", content, re.I), rel)
            self.assertIsNone(re.search(r"secret", content, re.I), rel)
            self.assertNotIn("redact_sensitive_text", content, rel)
            self.assertNotIn("涉密", content, rel)
            self.assertNotIn("\u8eab\u4efd\u8bc1", content, rel)

    def test_v291_gpt1_business_entrypoint_doc_type_validation(self) -> None:
        # diff_offer_and_contract 必须校验业务角色 doc_type
        with self.assertRaises(SchemaValidationError):
            compare_offers.diff_offer_and_contract(
                {"doc_type": "labor_contract", "base_monthly_salary": 15000},
                {"doc_type": "labor_contract", "base_monthly_salary": 15000},
            )
        with self.assertRaises(SchemaValidationError):
            compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "base_monthly_salary": 15000},
                {"doc_type": "offer", "base_monthly_salary": 15000},
            )
        with self.assertRaises(SchemaValidationError):
            compare_offers.diff_offer_and_contract(
                {"doc_type": "offer", "base_monthly_salary": 15000},
                {"doc_type": "labor_contract", "base_monthly_salary": 15000},
                {"doc_type": "offer", "monthly_allowances": 500},
            )
        # compare_multiple_offers 拒绝把劳动合同/三方协议当 Offer 混入对比
        for bad_type in ("labor_contract", "tripartite", "internship", "hr_promise"):
            with self.subTest(bad_type=bad_type):
                with self.assertRaises(SchemaValidationError):
                    compare_offers.compare_multiple_offers(
                        [
                            {"doc_type": bad_type, "base_monthly_salary": 15000, "guaranteed_months": 12},
                            {"doc_type": "offer", "base_monthly_salary": 15000, "guaranteed_months": 12},
                        ]
                    )

    def test_v291_gpt2_sign_on_unconditional_first_year_ranking_and_bonus_split_warning(self) -> None:
        # GPT 复现案：Offer A 18w+3w签字费 vs Offer B 20w+0签字费
        tpl = {
            "doc_type": "offer",
            "city": "北京",
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "monthly_allowances": 0,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        offer_a = dict(tpl, company_name="OfferA_签字费3万", base_monthly_salary=15000, housing_fund_base=15000, sign_on_bonus=30000)
        offer_b = dict(tpl, company_name="OfferB_纯固薪20万", base_monthly_salary=16666.67, housing_fund_base=16666.67, sign_on_bonus=0)
        res = compare_offers.compare_multiple_offers([offer_a, offer_b])
        by_name = {o["company_name"]: o for o in res["offers"]}
        self.assertEqual(by_name["OfferA_签字费3万"]["first_year_unconditional_cash"], 180000.0)
        self.assertEqual(by_name["OfferA_签字费3万"]["first_year_guaranteed_cash"], 210000.0)
        self.assertGreater(by_name["OfferB_纯固薪20万"]["first_year_unconditional_cash"], by_name["OfferA_签字费3万"]["first_year_unconditional_cash"])
        self.assertEqual(res["rankings"]["by_first_year_unconditional_comprehensive"][0], "OfferB_纯固薪20万（北京）")
        self.assertIn("首年无条件保底现金（不含条件性签字费）", res["markdown_table"])

        # 拆薪 + 目标年终奖 > 0 时触发年终奖计发基数提醒
        split_bonus = dict(
            offer_a,
            company_name="拆薪年终C",
            fixed_base_monthly_salary=6000,
            performance_monthly_salary=9000,
            target_bonus_months=3,
        )
        res2 = compare_offers.compare_multiple_offers([split_bonus, offer_b])
        self.assertTrue(any("年终奖" in w and "固定底薪" in w for w in res2["offers"][0]["warnings"]))

    def test_v291_gpt3_asymmetric_housing_fund_rates_and_below_5pct_exception(self) -> None:
        # 深圳非对称比例：单位 7%、个人 10%，基数 10,000
        offer_sz = {
            "doc_type": "offer",
            "company_name": "深圳非对称公司",
            "city": "深圳",
            "base_monthly_salary": 10000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 10000,
            "housing_fund_rate": 0.07,
            "housing_fund_employee_rate": 0.10,
            "weekly_work_hours_est": 40,
        }
        offer_ref = dict(offer_sz, company_name="对照公司", housing_fund_employee_rate=None)
        res = compare_offers.compare_multiple_offers([offer_sz, offer_ref])
        sz = res["offers"][0]
        self.assertEqual(sz["housing_fund_employer_annual"], 8400.0)
        self.assertEqual(sz["housing_fund_employee_annual"], 12000.0)
        self.assertEqual(sz["housing_fund_annual_both_sides"], 20400.0)
        self.assertEqual(sz["steady_comprehensive_value"], 128400.0)
        self.assertIn("单位 7.0% / 个人 10.0%", res["markdown_table"])

        # 低于 5% 公积金须注明困难审批降比/缓缴例外
        aud = audit_rules.audit_document({"doc_type": "labor_contract", "housing_fund_rate": 0.03})
        f_low = {f["rule_id"]: f for f in aud["findings"]}["HOUSING_FUND_RATE_BELOW_5PCT"]
        self.assertEqual(f_low["severity"], "MEDIUM")
        self.assertIn("审批", f_low["detail"])
        self.assertIn("缓缴", f_low["detail"])

    def test_v291_gpt4_coverage_two_dimensions_never_sufficient_without_raw_text(self) -> None:
        # 即使结构化字段完整，未提供 --raw-text 时综合 completeness_level 绝不得为 sufficient
        res_no_raw = audit_rules.audit_document(CASE3_CLEAN)
        cov = res_no_raw["audit_coverage"]
        self.assertEqual(cov["structured_completeness"], "sufficient")
        self.assertEqual(cov["raw_text_completeness"], "not_scanned")
        self.assertEqual(cov["completeness_level"], "partial")
        self.assertIn("未执行原文正则初筛", res_no_raw["verdict"])

        raw_ok = extract_text.extract_document(raw_text="本合同条款规范合法。")
        res_with_raw = audit_rules.audit_document(CASE3_CLEAN, raw_ok)
        self.assertEqual(res_with_raw["audit_coverage"]["completeness_level"], "partial")
        self.assertEqual(res_with_raw["audit_coverage"]["semantic_review_status"], "pending_model_review")
        self.assertEqual(res_with_raw["audit_coverage"]["raw_text_completeness"], "scanned")

    def test_v291_gpt5_service_period_article_38_exception(self) -> None:
        r_hk = audit_rules.audit_document(
            {"doc_type": "labor_contract", "damages_reason_type": "hukou", "liquidated_damages_amount": 120000}
        )
        r_tr = audit_rules.audit_document(
            {"doc_type": "labor_contract", "damages_reason_type": "training", "liquidated_damages_amount": 20000}
        )
        for res, rid in ((r_hk, "CONTRACT_DAMAGES_HUKOU"), (r_tr, "CONTRACT_DAMAGES_STATUTORY_CHECK")):
            f = {x["rule_id"]: x for x in res["findings"]}[rid]
            self.assertIn("第38条", f["detail"])
            self.assertIn("38", f["law_ref"])

    def test_v291_gpt6_extract_text_zip_bomb_size_guard_textbox_and_del(self) -> None:
        import zipfile
        from unittest import mock

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            "<w:p><w:r><w:t>保留文本</w:t></w:r><w:del><w:r><w:delText>已删除文本</w:delText><w:t>已删除T</w:t></w:r></w:del></w:p>"
            "<w:p><w:r><w:drawing><w:txbxContent>"
            "<w:p><w:r><w:t>文本框第一行</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>文本框第二行</w:t></w:r></w:p>"
            "</w:txbxContent></w:drawing></w:r></w:p>"
            "</w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "tb_del.docx"
            with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", doc_xml)
            payload = extract_text.extract_document(input_path=str(p))
            texts = [x["text"] for x in payload["paragraphs"]]
            self.assertIn("保留文本", texts)
            self.assertFalse(any("已删除" in t for t in texts), texts)
            self.assertIn("文本框第一行", texts)
            self.assertIn("文本框第二行", texts)

            # ZIP 解压上限防护 + 输入文件大小上限防护
            with mock.patch.object(extract_text, "MAX_DOCX_PART_XML_BYTES", 50):
                with self.assertRaises(RuntimeError) as cm:
                    extract_text.extract_document(input_path=str(p))
                self.assertIn("超出安全上限", str(cm.exception))

            with mock.patch.object(extract_text, "MAX_INPUT_FILE_BYTES", 10):
                with self.assertRaises(ValueError) as cm2:
                    extract_text.extract_document(input_path=str(p))
                self.assertIn("超出安全上限", str(cm2.exception))

    def test_v291_p2_diff_city_cap_and_split_lower_bound_hourly_and_no_cap_gap_metric(self) -> None:
        # 1) Offer 未注明公积金基数时，合同新增基数应标记待核实而非直接认定缩水
        diff_res = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 30000, "housing_fund_rate": 0.12},
            {"doc_type": "labor_contract", "base_monthly_salary": 30000, "housing_fund_base": 20000, "housing_fund_rate": 0.12},
        )
        by_f = {r["field"]: r for r in diff_res["diff_rows"]}
        self.assertEqual(by_f["housing_fund_base"]["status"], "待核实")

        # 2) audit_rules 触顶疑似时不写入 housing_fund_annual_underpayment_gap
        aud = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 30000, "housing_fund_base": 20000, "housing_fund_rate": 0.12}
        )
        self.assertIsNone(aud["metrics"]["housing_fund_annual_underpayment_gap"])

        # 3) 拆薪 + 未知公积金基数同时输出严格底薪现金下限时薪（48.0）与满绩效现金时薪（120.0）
        o_split = {
            "doc_type": "offer",
            "company_name": "拆薪未知基数",
            "city": "北京",
            "base_monthly_salary": 20000,
            "fixed_base_monthly_salary": 8000,
            "performance_monthly_salary": 12000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": None,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_ref = dict(o_split, company_name="对照", fixed_base_monthly_salary=20000, performance_monthly_salary=0, housing_fund_base=20000)
        comp = compare_offers.compare_multiple_offers([o_split, o_ref])
        self.assertEqual(comp["offers"][0]["lower_bound_strict_steady_hourly_cash_only"], 48.0)
        self.assertEqual(comp["offers"][0]["lower_bound_steady_hourly_cash_only"], 120.0)
        self.assertIn("严格底薪现金下限 48 元/小时", comp["markdown_table"])
        self.assertIn("绩效满发现金 120 元/小时", comp["markdown_table"])

    def test_v291_p2_withhold_delayed_negated_return_archive_and_social_cash_variants(self) -> None:
        id_cases = [
            "入职时将毕业证原件交由公司代为保管至转正核验后退还。",
            "报到时身份证原件交由公司保管不予退还本人保管。",
            "毕业证原件须交由档案室保管。",
        ]
        for s in id_cases:
            with self.subTest(s=s):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=s))
                self.assertIn("REG_WITHHOLD_ID", {f["rule_id"] for f in r["findings"]}, s)

        si_cases = [
            "社会保险以现金形式随工资发放，公司不再另行缴纳。",
            "乙方自愿选择领取500元现金补贴代替公司缴纳五险。",
        ]
        for s in si_cases:
            with self.subTest(s=s):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=s))
                self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in r["findings"]}, s)

    def test_v292_p1_dual_trap_split_salary_plus_sign_on_ranking_and_labels(self) -> None:
        o_a = {
            "doc_type": "offer",
            "company_name": "拆薪高签字费A",
            "city": "北京",
            "base_monthly_salary": 22000,
            "fixed_base_monthly_salary": 8000,
            "performance_monthly_salary": 14000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 150000,
            "monthly_allowances": 0,
            "housing_fund_base": 8000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_b = {
            "doc_type": "offer",
            "company_name": "纯固薪无签字费B",
            "city": "北京",
            "base_monthly_salary": 18000,
            "fixed_base_monthly_salary": 18000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 18000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        comp = compare_offers.compare_multiple_offers([o_a, o_b])
        self.assertEqual(
            comp["rankings"]["by_strict_first_year_unconditional_comprehensive"],
            ["纯固薪无签字费B（北京）", "拆薪高签字费A（北京）"],
        )
        self.assertEqual(comp["offers"][0]["strict_first_year_unconditional_comprehensive"], 106560.0)
        self.assertEqual(comp["offers"][1]["strict_first_year_unconditional_comprehensive"], 239760.0)
        md = comp["markdown_table"]
        self.assertIn("**首年无条件保底现金（绩效按1.0满发，不含条件性签字费）**", md)
        self.assertIn("**首年严格书面底薪无条件保底现金（剔除浮动绩效与条件性签字费）**", md)
        self.assertIn("**首年严格底薪无条件保底综合价值（剔除浮动绩效与条件性签字费）**", md)
        self.assertIn(
            "**首年严格书面底薪无条件保底综合价值（剔除浮动绩效与条件性签字费，最稳健）**：纯固薪无签字费B（北京）（239,760 元） > 拆薪高签字费A（北京）（106,560 元）",
            md,
        )
        self.assertIn("**首年严格书面底薪保底现金（剔除浮动绩效，含条件性签字费）**", md)
        self.assertIn("首年无条件综合保底价值（绩效按1.0满发，不含附服务期条件性签字费）", md)

    def test_v292_p1_empty_raw_text_and_image_only_docx_cannot_bypass_coverage_gate(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as tmpdir:
            img_docx = Path(tmpdir) / "image_only.docx"
            with zipfile.ZipFile(img_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="urn:test"><w:body><w:p/></w:body></w:document>',
                )
            img_payload = extract_text.extract_document(input_path=str(img_docx))
            self.assertEqual(img_payload["paragraph_count"], 0)
            res = audit_rules.audit_document(CASE3_CLEAN, img_payload)
            cov = res["audit_coverage"]
            self.assertEqual(cov["completeness_level"], "partial")
            self.assertEqual(cov["structured_completeness"], "sufficient")
            self.assertEqual(cov["raw_text_completeness"], "empty_text")
            self.assertIn("疑似纯图片/扫描件", res["verdict"])

        ws_payload = {"paragraphs": [{"id": "P1", "text": "   \n\t  "}]}
        res_ws = audit_rules.audit_document(CASE3_CLEAN, ws_payload)
        self.assertEqual(res_ws["audit_coverage"]["completeness_level"], "partial")
        self.assertEqual(res_ws["audit_coverage"]["raw_text_completeness"], "empty_text")

    def test_v292_p1_spoofed_zip_header_docx_bomb_aborts_bounded_stream(self) -> None:
        import struct
        import tracemalloc
        import zipfile

        with tempfile.TemporaryDirectory() as tmpdir:
            # 1) 10 MB 伪造 ZIP 头（uncompressed_size 伪造为 100 字节）不得全量解压入内存（峰值应远低于 1 MB）
            bomb_docx = Path(tmpdir) / "spoofed_bomb.docx"
            big_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>'
                + ("A" * (10 * 1024 * 1024))
                + "</w:t></w:r></w:p></w:body></w:document>"
            )
            with zipfile.ZipFile(bomb_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", big_xml.encode("utf-8"))
            raw = bytearray(bomb_docx.read_bytes())
            lfh_off = raw.index(b"PK\x03\x04")
            cd_off = raw.index(b"PK\x01\x02")
            raw[lfh_off + 22 : lfh_off + 26] = struct.pack("<I", 100)
            raw[cd_off + 24 : cd_off + 28] = struct.pack("<I", 100)
            bomb_docx.write_bytes(bytes(raw))
            with zipfile.ZipFile(bomb_docx, "r") as zf:
                self.assertEqual(zf.getinfo("word/document.xml").file_size, 100)

            orig_part = extract_text.MAX_DOCX_PART_XML_BYTES
            orig_total = extract_text.MAX_DOCX_TOTAL_XML_BYTES
            try:
                extract_text.MAX_DOCX_PART_XML_BYTES = 2048
                tracemalloc.start()
                try:
                    with self.assertRaises(RuntimeError):
                        extract_text._extract_docx_stdlib(bomb_docx)
                    _, peak_bytes = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertLess(
                    peak_bytes,
                    1024 * 1024,
                    f"Bounded stream allocated too much RAM on 10MB spoofed bomb: {peak_bytes:,} bytes",
                )

                # 2) 多部件累计体积超限拦截
                multi_docx = Path(tmpdir) / "multi_over.docx"
                part_xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>'
                    + ("B" * 1400)
                    + "</w:t></w:r></w:p></w:body></w:document>"
                )
                with zipfile.ZipFile(multi_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", part_xml.encode("utf-8"))
                    zf.writestr("word/header1.xml", part_xml.encode("utf-8"))
                extract_text.MAX_DOCX_PART_XML_BYTES = 2048
                extract_text.MAX_DOCX_TOTAL_XML_BYTES = 2048
                with self.assertRaises(RuntimeError) as ctx_tot:
                    extract_text._extract_docx_stdlib(multi_docx)
                self.assertIn("超出安全上限", str(ctx_tot.exception))
            finally:
                extract_text.MAX_DOCX_PART_XML_BYTES = orig_part
                extract_text.MAX_DOCX_TOTAL_XML_BYTES = orig_total

    def test_v292_p1_seven_withhold_and_social_exemption_bypass_regressions(self) -> None:
        withhold_cases = [
            "报到时身份证原件由公司保管至转正核验后退还。",
            "毕业证原件由甲方保管至试用期满核验后退还本人。",
            "入职须将身份证原件扣留至转正核验后退还。",
            "报到时须将身份证原件交公司保管至转正核验后退还。",
        ]
        for s in withhold_cases:
            with self.subTest(withhold=s):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=s))
                self.assertIn("REG_WITHHOLD_ID", {f["rule_id"] for f in r["findings"]}, s)

        social_cases = [
            "社保折现发放且个人部分由乙方自行承担。",
            "社保以现金形式补贴给个人且个人部分自行缴纳。",
            "转正后开始办理社保且个人部分由乙方自行承担。",
        ]
        for s in social_cases:
            with self.subTest(social=s):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=s))
                self.assertIn("REG_WAIVE_SOCIAL_INSURANCE", {f["rule_id"] for f in r["findings"]}, s)

        # 确认合法核验退还与合法个人社保分担条款依然零误报
        for safe in (
            "报到时须将身份证原件交由公司核验后退还本人保管。",
            "社会保险费中个人应承担部分由乙方自行承担，单位部分由甲方依法缴纳。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], safe)

    def test_v292_p2_housing_fund_employee_rate_full_propagation(self) -> None:
        # 1) --mode diff 比对 housing_fund_employee_rate
        diff_res = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 15000, "housing_fund_rate": 0.05, "housing_fund_employee_rate": 0.12},
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_rate": 0.05, "housing_fund_employee_rate": 0.05},
        )
        by_f = {r["field"]: r for r in diff_res["diff_rows"]}
        self.assertIn("housing_fund_employee_rate", by_f)
        self.assertEqual(by_f["housing_fund_employee_rate"]["status"], "缩水")

        # 2) --mode compare：单位 0% + 个人 12% + 基数缺失 -> 不伪造双边 0 元
        o1 = {
            "doc_type": "offer",
            "company_name": "零单位有个人",
            "city": "深圳",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": None,
            "housing_fund_rate": 0.0,
            "housing_fund_employee_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o2 = dict(o1, company_name="对照", housing_fund_base=15000, housing_fund_rate=0.12, housing_fund_employee_rate=0.12)
        comp = compare_offers.compare_multiple_offers([o1, o2])
        self.assertIsNone(comp["offers"][0]["housing_fund_employee_annual"])
        self.assertIsNone(comp["offers"][0]["housing_fund_annual_both_sides"])
        self.assertIn("双边待确认基数", comp["markdown_table"])
        self.assertNotIn("个人 12.0%；双边年入账 0 元", comp["markdown_table"])

        # 3) audit_rules：缺少城市和缴存年度时不估算基数差额；个人比例 >12% 仍给口径提醒
        aud_gap = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_base": 5000, "housing_fund_rate": 0.05, "housing_fund_employee_rate": 0.12}
        )
        self.assertIsNone(aud_gap["metrics"]["housing_fund_annual_underpayment_gap"])
        aud_hi = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_rate": 0.12, "housing_fund_employee_rate": 0.25}
        )
        self.assertIn("HOUSING_FUND_RATE_CHECK", {f["rule_id"] for f in aud_hi["findings"]})

    def test_v292_p2_zero_tolerance_monotonicity_across_split_boundary(self) -> None:
        ref = {
            "doc_type": "offer",
            "company_name": "对照",
            "city": "上海",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        for fixed, ratio, pm in ((8765.43, 0.85, 3), (9123.33, 0.8, 6), (10333.33, 0.77, 2)):
            o_no_split = dict(
                ref,
                company_name="测试",
                base_monthly_salary=fixed,
                fixed_base_monthly_salary=fixed,
                performance_monthly_salary=0,
                probation_months=pm,
                probation_salary_ratio=ratio,
                probation_monthly_salary=None,
            )
            o_split = dict(
                o_no_split,
                base_monthly_salary=round(fixed + 1000.0, 2),
                performance_monthly_salary=1000.0,
            )
            m0 = compare_offers.compare_multiple_offers([o_no_split, ref])["offers"][0]
            m1 = compare_offers.compare_multiple_offers([o_split, ref])["offers"][0]
            self.assertGreaterEqual(
                m1["strict_first_year_unconditional_cash"],
                m0["strict_first_year_unconditional_cash"],
                f"Rounding drop detected for fixed={fixed}, ratio={ratio}, pm={pm}",
            )

    def test_v292_p2_schema_version_and_case1_diff_count_sync(self) -> None:
        schema = json.loads((SCRIPTS_DIR.parent / "references" / "doc_schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema.get("$schema_version"), "2.10")
        diff_res = compare_offers.diff_offer_and_contract(CASE1_OFFER, CASE1_CONTRACT, CASE1_PROMISES)
        self.assertEqual(diff_res["status_counts"]["缩水"], 8)

    def test_v293_p1a_regex_exemption_bypasses_false_positives_and_common_misses(self) -> None:
        # 1) 8 条新对抗豁免绕过 + 2 条高频写法漏报必须全部检出 HIGH
        high_cases = [
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "入职时公司扣留身份证原件离职审核完毕后归还。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "毕业证原件由公司统一保管满一年核验后退还。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "毕业证原件不得由本人保管须由公司统一保管。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "身份证原件须交公司统一保管不得自行保管。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "公司代管毕业证原件。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "报到时身份证原件由公司代管至转正。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "社会保险中公司应依法缴纳的统筹部分与个人部分一并由乙方自行承担。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "职工个人应缴纳及单位应缴纳的社保均由乙方自行承担。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "试用期内公司不为乙方缴纳社保。"),
            ("REG_DEPOSIT", CASE3_CLEAN, "入职租借公司办公电脑须缴纳押金3000元，离职完好归还后退回。"),
            (
                "REG_ASYMMETRIC_DAMAGES",
                {"doc_type": "tripartite", "company_name": "测试", "base_monthly_salary": 12000, "liquidated_damages_amount": 3000},
                "因不可抗力或公司业务收缩导致解除本协议的，甲方免除违约金责任。",
            ),
        ]
        for expected_rule, base_doc, clause in high_cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(base_doc, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), "HIGH", f"Missed {expected_rule}: {clause}")

        # 2) 标准保护性并列短语 + 合法差旅报销/核验退还/个人社保承担依然 0 误报
        safe_cases = [
            "甲方不得以任何理由、任何名义，扣押乙方身份证或毕业证原件。",
            "甲方不得以任何理由或名义，扣押乙方身份证原件。",
            "报到时须将身份证原件交由公司核验后退还本人保管。",
            "员工因公出差住宿缴纳押金可凭票报销。",
            "社会保险费中个人应承担部分由乙方自行承担，单位部分由甲方依法缴纳。",
        ]
        for safe in safe_cases:
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on: {safe}")

    def test_v293_p1b_dual_trap_strict_first_year_unconditional_hourly_and_labels(self) -> None:
        o_a = {
            "doc_type": "offer",
            "company_name": "OfferA",
            "city": "北京",
            "base_monthly_salary": 22000,
            "fixed_base_monthly_salary": 8000,
            "performance_monthly_salary": 14000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 150000,
            "monthly_allowances": 0,
            "housing_fund_base": 8000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_b = {
            "doc_type": "offer",
            "company_name": "OfferB",
            "city": "北京",
            "base_monthly_salary": 18000,
            "fixed_base_monthly_salary": 18000,
            "performance_monthly_salary": 0,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 18000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        comp = compare_offers.compare_multiple_offers([o_a, o_b])
        self.assertEqual(comp["offers"][0]["strict_first_year_unconditional_hourly_rate"], 53.28)
        self.assertEqual(comp["offers"][1]["strict_first_year_unconditional_hourly_rate"], 119.88)
        self.assertEqual(
            comp["rankings"]["by_strict_first_year_unconditional_hourly_rate"],
            ["OfferB（北京）", "OfferA（北京）"],
        )
        md = comp["markdown_table"]
        self.assertIn("**首年综合价值（绩效按1.0满发，含条件性签字费+首年11月公司公积金）**", md)
        self.assertIn(
            "**首年严格底薪无条件保底等效时薪（剔除浮动绩效与条件性签字费，最稳健）**：OfferB（北京）（119.88 元/小时） > OfferA（北京）（53.28 元/小时）",
            md,
        )
        self.assertIn("**首年严格底薪保底等效时薪（含条件性签字费）**", md)

    def test_v293_p2_mutual_extend_comma_leak_guard(self) -> None:
        # 逗号后藏有“如乙方拒绝则视为同意延长试用期”绝不得降级为 MEDIUM
        r_bad = audit_rules.audit_document(
            CASE3_CLEAN,
            extract_text.extract_document(
                raw_text="经双方协商一致可延长试用期，如乙方拒绝则视为同意延长试用期三个月。"
            ),
        )
        hit_bad = {f["rule_id"]: f["severity"] for f in r_bad["findings"]}
        self.assertEqual(hit_bad.get("REG_EXTEND_PROBATION"), "HIGH")

        # 纯粹“甲乙双方协商一致，试用期延长一个月”仍正确降级为 MEDIUM 地区口径核实
        r_mut = audit_rules.audit_document(
            CASE3_CLEAN,
            extract_text.extract_document(raw_text="甲乙双方协商一致，试用期延长一个月。"),
        )
        hit_mut = {f["rule_id"]: f["severity"] for f in r_mut["findings"]}
        self.assertEqual(hit_mut.get("REG_EXTEND_PROBATION_MUTUAL"), "MEDIUM")
        self.assertNotIn("REG_EXTEND_PROBATION", hit_mut)

    def test_v293_p2_employee_housing_fund_rate_below_5pct(self) -> None:
        aud = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "housing_fund_base": 15000,
                "housing_fund_rate": 0.05,
                "housing_fund_employee_rate": 0.02,
            }
        )
        hit_map = {f["rule_id"]: f for f in aud["findings"]}
        self.assertIn("HOUSING_FUND_RATE_BELOW_5PCT", hit_map)
        self.assertEqual(hit_map["HOUSING_FUND_RATE_BELOW_5PCT"]["severity"], "MEDIUM")
        self.assertIn("个人缴存比例低于常规 5%", hit_map["HOUSING_FUND_RATE_BELOW_5PCT"]["title"])

    def test_v293_p2_sub_one_yuan_split_threshold_zero_cliff(self) -> None:
        ref = {
            "doc_type": "offer",
            "company_name": "对照",
            "city": "北京",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_low = dict(ref, company_name="微拆", base_monthly_salary=10000.5, fixed_base_monthly_salary=10000.0, performance_monthly_salary=0.5)
        o_hi = dict(ref, company_name="微拆", base_monthly_salary=10001.5, fixed_base_monthly_salary=10000.0, performance_monthly_salary=1.5)
        m0 = compare_offers.compare_multiple_offers([o_low, ref])["offers"][0]
        m1 = compare_offers.compare_multiple_offers([o_hi, ref])["offers"][0]
        self.assertEqual(m0["strict_guaranteed_steady_cash"], 120000.0)
        self.assertEqual(m1["strict_guaranteed_steady_cash"], 120000.0)

    def test_v293_p2_docx_xml_rejects_doctype_and_entity_proactively(self) -> None:
        import zipfile

        dtd_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<!DOCTYPE foo [<!ENTITY x "AAAA">]>'
            '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>'
        ).encode("utf-8")
        clean_doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>ok</w:t></w:r></w:p></w:body></w:document>'
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1) word/document.xml 含 DOCTYPE/ENTITY
            p1 = Path(tmpdir) / "dtd_main.docx"
            with zipfile.ZipFile(p1, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", dtd_xml)
            with self.assertRaises(RuntimeError) as ctx1:
                extract_text._extract_docx_stdlib(p1)
            self.assertIn("DOCTYPE/ENTITY", str(ctx1.exception))

            # 2) word/header1.xml 含 DOCTYPE/ENTITY 同样不得静默放过
            p2 = Path(tmpdir) / "dtd_header.docx"
            with zipfile.ZipFile(p2, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", clean_doc_xml)
                zf.writestr("word/header1.xml", dtd_xml)
            with self.assertRaises(RuntimeError) as ctx2:
                extract_text._extract_docx_stdlib(p2)
            self.assertIn("DOCTYPE/ENTITY", str(ctx2.exception))

    def test_v294_p1_utf16_le_be_bom_nobom_dtd_entity_rejected_with_low_ram(self) -> None:
        import tracemalloc
        import zipfile

        lol_text = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<!DOCTYPE lolz ['
            '<!ENTITY lol "lol">'
            '<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
            '<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">'
            '<!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">'
            '<!ENTITY lol5 "&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;">'
            '<!ENTITY lol6 "&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;">'
            ']>'
            '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>&lol6;</w:t></w:r></w:p></w:body></w:document>'
        )
        clean_doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="urn:test"><w:body><w:p><w:r><w:t>ok</w:t></w:r></w:p></w:body></w:document>'
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmpdir:
            for enc, use_bom in (("utf-16-le", True), ("utf-16-be", True), ("utf-16-le", False), ("utf-16-be", False)):
                bom = b"\xff\xfe" if (use_bom and enc == "utf-16-le") else (b"\xfe\xff" if use_bom else b"")
                payload = bom + lol_text.encode(enc)
                # 1) word/document.xml
                p_doc = Path(tmpdir) / f"{enc}_{use_bom}_doc.docx"
                with zipfile.ZipFile(p_doc, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", payload)
                tracemalloc.start()
                try:
                    with self.assertRaises(RuntimeError) as ctx_d:
                        extract_text._extract_docx_stdlib(p_doc)
                    _, peak_d = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertIn("DOCTYPE/ENTITY", str(ctx_d.exception))
                self.assertLess(peak_d, 512 * 1024, f"{enc} bom={use_bom} doc RAM={peak_d}")

                # 2) word/header1.xml 不得静默吞掉
                p_hdr = Path(tmpdir) / f"{enc}_{use_bom}_hdr.docx"
                with zipfile.ZipFile(p_hdr, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", clean_doc_xml)
                    zf.writestr("word/header1.xml", payload)
                tracemalloc.start()
                try:
                    with self.assertRaises(RuntimeError) as ctx_h:
                        extract_text._extract_docx_stdlib(p_hdr)
                    _, peak_h = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertIn("DOCTYPE/ENTITY", str(ctx_h.exception))
                self.assertLess(peak_h, 512 * 1024, f"{enc} bom={use_bom} hdr RAM={peak_h}")

    def test_v294_p1_zero_cliff_monotonicity_with_both_prob_sal_and_prob_ratio(self) -> None:
        ref = {
            "doc_type": "offer",
            "company_name": "对照",
            "city": "北京",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        # 复现审计报告中 -600 与 -1000.80 阶跃用例
        for fixed, ps, pr in ((10000.0, 8100.0, 0.80), (12345.67, 9672.97, 0.77)):
            prev_strict = -1.0
            for perf in (0.0, 0.5, 1.0, 100.0, 1000.0):
                cand = dict(
                    ref,
                    company_name="阶跃测",
                    base_monthly_salary=round(fixed + perf, 2),
                    fixed_base_monthly_salary=fixed,
                    performance_monthly_salary=perf,
                    probation_months=6,
                    probation_monthly_salary=ps,
                    probation_salary_ratio=pr,
                )
                m = compare_offers.compare_multiple_offers([cand, ref])["offers"][0]
                self.assertLessEqual(m["strict_first_year_unconditional_cash"], m["first_year_unconditional_cash"])
                self.assertGreaterEqual(
                    m["strict_first_year_unconditional_cash"],
                    prev_strict,
                    f"Cliff detected at fixed={fixed}, perf={perf}",
                )
                if perf == 0.0:
                    self.assertEqual(m["floating_first_year_performance_cash"], 0.0)
                prev_strict = m["strict_first_year_unconditional_cash"]

    def test_v294_p1_fresh_high_regex_bypasses_and_campus_protective_zero_fp(self) -> None:
        tri_doc = {
            "doc_type": "tripartite",
            "company_name": "测试公司",
            "base_monthly_salary": 12000,
            "liquidated_damages_amount": 3000,
        }
        high_cases = [
            ("REG_EXTEND_PROBATION", CASE3_CLEAN, "经双方协商一致，甲方可延长试用期三个月，但如乙方拒绝则视为同意延长。"),
            ("REG_EXTEND_PROBATION", CASE3_CLEAN, "经双方协商一致，试用期可延长三个月，否则视为自动顺延。"),
            ("REG_EXTEND_PROBATION", CASE3_CLEAN, "经双方协商一致可延长试用期，若乙方不同意则按试用期不合格解除合同。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "试用期内不办理社保且个人部分由乙方自行缴纳。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "试用期内免缴社保且个人部分自行承担。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "社会保险中的统筹部分和个人部分由乙方自行承担。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "社保统筹及个人部分由乙方自行缴纳。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", CASE3_CLEAN, "用人单位不给员工交社保。"),
            ("REG_SIGN_ON_HARSH_CLAWBACK", CASE3_CLEAN, "试用期未通过离职须退还全部签字费，满两年后无需退还。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "毕业证原件由公司保管待劳动合同解除核验后退还。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "毕业证原件由公司保管于人事档案室待转正核验后退还。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "入职须上交毕业证原件。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "报到时须将毕业证原件交公司留存。"),
            ("REG_WITHHOLD_ID", CASE3_CLEAN, "员工身份证原件须交公司留存至转正。"),
            ("REG_ASYMMETRIC_DAMAGES", tri_doc, "因不可抗力或招聘计划调整导致取消录用的，甲方不承担违约责任。"),
            ("REG_DEPOSIT", CASE3_CLEAN, "员工申请公司公寓住宿须缴纳押金3000元。"),
        ]
        for expected_rule, base_doc, clause in high_cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(base_doc, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), "HIGH", f"Missed {expected_rule}: {clause}")

        # 常见高校三方免责与并列禁止表述必须 0 误报
        r_tri_ok = audit_rules.audit_document(
            tri_doc,
            extract_text.extract_document(raw_text="因乙方未按期取得毕业证或学位证导致无法入职的，甲方不承担违约责任。"),
        )
        self.assertNotIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in r_tri_ok["findings"]})

        for safe in (
            "甲方不得以任何理由、任何形式或者任何名义，扣押乙方身份证原件。",
            "甲方不得以任何理由和名义，扣押乙方身份证原件。",
            "报到时须将身份证原件交由公司核验后退还本人保管。",
            "员工因公出差住宿缴纳押金可凭票报销。",
            "社会保险费中个人应承担部分由乙方自行承担，单位部分由甲方依法缴纳。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on: {safe}")

    def test_v294_p2_split_only_row_label_and_zero_employee_hf_title(self) -> None:
        # 1) split_only（无签字费）行标题不应出现“含签字费”
        o_sp = {
            "doc_type": "offer",
            "company_name": "纯拆薪",
            "city": "北京",
            "base_monthly_salary": 20000,
            "fixed_base_monthly_salary": 10000,
            "performance_monthly_salary": 10000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 10000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_ref = dict(o_sp, company_name="对照", fixed_base_monthly_salary=20000, performance_monthly_salary=0)
        comp = compare_offers.compare_multiple_offers([o_sp, o_ref])
        self.assertIn("**首年实际年现金（绩效按1.0满发）**", comp["markdown_table"])
        self.assertNotIn("，含签字费", comp["markdown_table"])

        # 2) both（拆薪+签字费）统一标“含条件性签字费”
        o_both = dict(o_sp, sign_on_bonus=30000)
        comp_b = compare_offers.compare_multiple_offers([o_both, o_ref])
        self.assertIn("**首年实际年现金（绩效按1.0满发，含条件性签字费）**", comp_b["markdown_table"])

        # 3) housing_fund_rate=None, housing_fund_employee_rate=0.0 应明确标题为未缴纳
        aud = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_employee_rate": 0.0}
        )
        hit = {f["rule_id"]: f for f in aud["findings"]}["HOUSING_FUND_RATE_BELOW_5PCT"]
        self.assertEqual(hit["severity"], "HIGH")
        self.assertIn("未缴纳住房公积金（个人缴存比例为 0%）", hit["title"])

    def test_v294_p2_benchmark_md_no_placeholder(self) -> None:
        bm = (SCRIPTS_DIR.parent.parent / "campus-offer-checkup-workspace" / "iteration-1" / "benchmark.md")
        if bm.exists():
            txt = bm.read_text(encoding="utf-8")
            self.assertNotIn("<model-name>", txt)
            self.assertIn("1 run each", txt)

    def test_v294_p2_version_alignment(self) -> None:
        sm = (SCRIPTS_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn('version: "2.10.5"', sm)

    def test_v295_p1_topic_first_protective_clauses_zero_false_positives(self) -> None:
        tri_doc = {
            "doc_type": "tripartite",
            "company_name": "规范用人单位",
            "base_monthly_salary": 15000,
            "liquidated_damages_amount": 3000,
        }
        protective_labor = [
            "本三方就业协议不得替代正式书面劳动合同。",
            "试用期协议不能代替正式劳动合同。",
            "续签劳动合同时不得重新约定试用期。",
            "员工调岗后不得再次约定试用期。",
            "员工调岗后，公司不得再次约定试用期。",
            "毕业证原件不得由甲方代为保管。",
            "身份证原件不得由公司扣押，核验后当场退还。",
            "毕业证和学位证原件公司不会扣押。",
        ]
        for clause in protective_labor:
            with self.subTest(labor_safe=clause):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=clause))
                self.assertEqual(r["findings"], [], f"HIGH FP on protective clause: {clause}")

        r_tri = audit_rules.audit_document(
            tri_doc,
            extract_text.extract_document(raw_text="甲方不得免除违约金，甲乙双方对等承担违约责任。"),
        )
        self.assertNotIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in r_tri["findings"]})

    def test_v295_p1_idiomatic_employer_violations_and_second_probation(self) -> None:
        cases = [
            ("REG_TRIPARTITE_REPLACES_CONTRACT", "本协议签订后，双方不再另行签订正式书面劳动合同。"),
            ("REG_TRIPARTITE_REPLACES_CONTRACT", "入职后双方不再另行签订书面劳动合同。"),
            ("REG_SECOND_PROBATION", "合同期满续签时，双方另行约定试用期二个月。"),
            ("REG_SECOND_PROBATION", "员工内部转岗后，公司将重新约定三个月试用期。"),
            ("REG_SECOND_PROBATION", "乙方调岗后，甲方有权重新约定试用期。"),
            ("REG_SECOND_PROBATION", "如乙方晋升管理岗，公司将再次约定试用期。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", "转正后，公司开始为乙方办理社会保险。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", "试用期满后，甲方再依法为乙方缴纳社保。"),
        ]
        for expected_rule, clause in cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), "HIGH", f"Missed {expected_rule}: {clause}")

    def test_v295_p2_single_round_zero_wobble_on_fractional_gm_lt_probation(self) -> None:
        ref = {
            "doc_type": "offer",
            "company_name": "对照",
            "city": "北京",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        # 复现极端小数 guaranteed_months < probation_months 下的 0.01 双重舍入抖动边界
        for gm in (1.73, 3.05, 4.37):
            prev_strict = -1.0
            for fixed in (12345.67, 12346.67, 12445.67):
                cand = dict(
                    ref,
                    company_name="小数月",
                    base_monthly_salary=fixed,
                    fixed_base_monthly_salary=fixed,
                    performance_monthly_salary=0.0,
                    probation_months=6,
                    guaranteed_months=gm,
                    probation_salary_ratio=0.83,
                )
                m = compare_offers.compare_multiple_offers([cand, ref])["offers"][0]
                self.assertLessEqual(m["strict_first_year_unconditional_cash"], m["first_year_unconditional_cash"])
                self.assertGreaterEqual(m["strict_first_year_unconditional_cash"], prev_strict)
                prev_strict = m["strict_first_year_unconditional_cash"]

    def test_v295_p2_secondary_regex_synonyms_and_zero_ee_with_valid_employer_hf_title(self) -> None:
        syn_cases = [
            ("REG_WITHHOLD_ID", "学位证原件交由人力资源部暂存至试用期满。"),
            ("REG_WITHHOLD_ID", "提交毕业证原件，由公司统一保管至转正。"),
            ("REG_DEPOSIT", "入职前须交押金1000元作为工服押金。"),
            ("REG_EXTEND_PROBATION", "如未达标，试用期自动顺延至考核通过。"),
            ("REG_SIGN_ON_HARSH_CLAWBACK", "因任何原因离职，已发放的签字费须全额退还。"),
        ]
        for expected_rule, clause in syn_cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), "HIGH", f"Missed {expected_rule}: {clause}")

        aud = audit_rules.audit_document(
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "housing_fund_base": 15000, "housing_fund_rate": 0.05, "housing_fund_employee_rate": 0.0}
        )
        hit = {f["rule_id"]: f for f in aud["findings"]}["HOUSING_FUND_RATE_BELOW_5PCT"]
        self.assertEqual(hit["severity"], "MEDIUM")
        self.assertIn("公积金个人缴存比例为 0%", hit["title"])
        self.assertNotIn("未缴纳住房公积金", hit["title"])

    def test_v295_p2_internal_prohibition_never_exempts_negated_self_custody(self) -> None:
        for bad in (
            "毕业证原件不得由本人保管须由公司统一保管。",
            "身份证原件不得拒绝上交公司统一保管。",
            "报到时身份证原件交由公司保管不予退还本人保管。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                self.assertIn("REG_WITHHOLD_ID", {f["rule_id"] for f in r["findings"]}, bad)

    def test_v296_p1_verb_anchored_negation_blocks_all_10_whitewashing_bypasses(self) -> None:
        tri_doc = {
            "doc_type": "tripartite",
            "company_name": "测试公司",
            "base_monthly_salary": 12000,
            "liquidated_damages_amount": 3000,
        }
        cases = [
            ("REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc, "甲方因业务调整或不可抗力免除违约金。"),
            ("REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc, "甲方因招聘计划调整或不可抗力不承担违约责任。"),
            ("REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc, "甲方因公司业务收缩等不可控因素免除违约金。"),
            ("REG_SECOND_PROBATION", "HIGH", CASE3_CLEAN, "乙方调岗后不能胜任新岗位的，公司重新约定试用期三个月。"),
            ("REG_SECOND_PROBATION", "HIGH", CASE3_CLEAN, "员工转岗后若不能达到岗位要求，双方再次约定试用期。"),
            ("REG_SECOND_PROBATION", "HIGH", CASE3_CLEAN, "员工晋升后不能胜任管理岗的，甲方有权另行约定试用期。"),
            ("REG_WITHHOLD_ID", "HIGH", CASE3_CLEAN, "毕业证原件不能自行留存须由公司统一保管。"),
            ("REG_WITHHOLD_ID", "HIGH", CASE3_CLEAN, "毕业证原件不得外借由公司统一保管。"),
            ("REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN, "乙方同意如考核不能达标将试用期延长三个月。"),
            ("REG_SALARY_SECRECY_FIRE", "MEDIUM", CASE3_CLEAN, "薪酬保密规定员工不得泄露违者立即开除。"),
        ]
        for expected_rule, expected_sev, base_doc, clause in cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(base_doc, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), expected_sev, f"Bypassed {expected_rule}: {clause}")

    def test_v296_p1_protective_clauses_with_buzai_bu_buyu_zero_fp(self) -> None:
        tri_doc = {
            "doc_type": "tripartite",
            "company_name": "规范公司",
            "base_monthly_salary": 15000,
            "liquidated_damages_amount": 3000,
        }
        for safe in (
            "双方续签劳动合同时不再重新约定试用期。",
            "员工调岗后不再另行约定试用期。",
            "员工转岗后不重新约定试用期。",
            "本三方就业协议不替代正式书面劳动合同。",
            "毕业证原件公司不扣押，仅核验后留存复印件。",
            "身份证原件甲方不予扣押，核验完毕后当场返还。",
            "毕业证原件甲方不代为保管。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"HIGH FP on: {safe}")

        r_tri = audit_rules.audit_document(
            tri_doc,
            extract_text.extract_document(raw_text="甲方不免除违约金责任，双方违约金对等承担。"),
        )
        self.assertNotIn("REG_ASYMMETRIC_DAMAGES", {f["rule_id"] for f in r_tri["findings"]})

    def test_v296_p1_diff_checks_performance_guaranteed_floor_shrink_and_omission(self) -> None:
        base_offer = {
            "doc_type": "offer",
            "base_monthly_salary": 20000,
            "fixed_base_monthly_salary": 10000,
            "performance_monthly_salary": 10000,
            "performance_guaranteed_floor": 8000,
        }
        c_omit = {
            "doc_type": "labor_contract",
            "base_monthly_salary": 20000,
            "fixed_base_monthly_salary": 10000,
            "performance_monthly_salary": 10000,
        }
        c_zero = dict(c_omit, performance_guaranteed_floor=0)
        d_omit = compare_offers.diff_offer_and_contract(base_offer, c_omit)
        by_omit = {r["field"]: r for r in d_omit["diff_rows"]}
        self.assertIn("performance_guaranteed_floor", by_omit)
        self.assertEqual(by_omit["performance_guaranteed_floor"]["status"], "遗漏")

        d_zero = compare_offers.diff_offer_and_contract(base_offer, c_zero)
        by_zero = {r["field"]: r for r in d_zero["diff_rows"]}
        self.assertEqual(by_zero["performance_guaranteed_floor"]["status"], "缩水")
        self.assertEqual(by_zero["performance_guaranteed_floor"]["delta"], -8000.0)

    def test_v296_p2_zero_ulp_flip_on_probation_months_shortening(self) -> None:
        ref = {
            "doc_type": "offer",
            "company_name": "对照",
            "city": "北京",
            "base_monthly_salary": 15000,
            "probation_months": 0,
            "guaranteed_months": 12,
            "target_bonus_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "housing_fund_base": 15000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        o_long = dict(
            ref,
            company_name="ULP",
            base_monthly_salary=40000.0,
            fixed_base_monthly_salary=18315.19,
            performance_monthly_salary=21684.81,
            guaranteed_months=13.5,
            probation_months=4.85,
            probation_monthly_salary=31746.06,
            monthly_allowances=500,
        )
        o_short = dict(o_long, probation_months=3.78)
        m_long = compare_offers.compare_multiple_offers([o_long, ref])["offers"][0]
        m_short = compare_offers.compare_multiple_offers([o_short, ref])["offers"][0]
        self.assertEqual(
            m_long["strict_first_year_unconditional_cash"],
            m_short["strict_first_year_unconditional_cash"],
        )

    def test_v296_p2_secondary_phrasing_synonyms(self) -> None:
        cases = [
            ("REG_WAIVE_SOCIAL_INSURANCE", "HIGH", "试用期结束后，公司再为乙方缴纳五险。"),
            ("REG_EXTEND_PROBATION", "HIGH", "试用期满考核未通过的，公司可顺延试用期三个月。"),
            ("REG_EXTEND_PROBATION", "HIGH", "试用期考核不合格的，试用期顺延至考核合格为止。"),
            ("REG_UNCONDITIONAL_TRANSFER", "MEDIUM", "甲方可根据经营需要单方面调整乙方工作岗位和工作地点，乙方须无条件服从。"),
        ]
        for expected_rule, expected_sev, clause in cases:
            with self.subTest(expected=expected_rule, clause=clause):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=clause))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get(expected_rule), expected_sev, f"Missed {expected_rule}: {clause}")

    def test_v210_p0_non_compete_decoupled_trade_secret_access_and_proportionality(self) -> None:
        # 1) 明确不接触商业秘密（has_confidential_access=False）-> 独立命中 HIGH NON_COMPETE_NOT_APPLICABLE_SUBJECT
        r_no_access = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_monthly_compensation": True,
                    "compensation_ratio": 0.5,
                    "has_confidential_access": False,
                },
            }
        )
        by_no = {f["rule_id"]: f for f in r_no_access["findings"]}
        self.assertEqual(by_no["NON_COMPETE_NOT_APPLICABLE_SUBJECT"]["severity"], "HIGH")
        self.assertEqual(by_no["NON_COMPETE_NOT_APPLICABLE_SUBJECT"]["risk_nature"], "legal_compliance")
        self.assertNotIn("NON_COMPETE_ACCESS_UNVERIFIED", by_no)

        # 2) 涉密但范围/期限明显超合理比例（scope_unreasonably_broad=True）-> 独立命中 MEDIUM NON_COMPETE_SCOPE_DISPROPORTIONATE
        r_broad = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "non_compete_clause": {
                    "exists": True,
                    "months": 24,
                    "has_monthly_compensation": True,
                    "compensation_ratio": 0.35,
                    "has_confidential_access": True,
                    "scope_unreasonably_broad": True,
                },
            }
        )
        by_br = {f["rule_id"]: f for f in r_broad["findings"]}
        self.assertEqual(by_br["NON_COMPETE_SCOPE_DISPROPORTIONATE"]["severity"], "MEDIUM")
        self.assertEqual(by_br["NON_COMPETE_SCOPE_DISPROPORTIONATE"]["risk_nature"], "legal_compliance")
        self.assertNotIn("NON_COMPETE_NOT_APPLICABLE_SUBJECT", by_br)

        # 3) 未写明涉密事实（has_confidential_access=None）且未写明补偿 -> 拆出两条独立判断，且绝不武断宣称“全员竞业依法不生效”
        r_unk = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_monthly_compensation": None,
                    "compensation_ratio": None,
                    "has_confidential_access": None,
                },
            }
        )
        by_unk = {f["rule_id"]: f for f in r_unk["findings"]}
        self.assertIn("NON_COMPETE_COMPENSATION_UNSPECIFIED", by_unk)
        self.assertNotIn("全员竞业依法不生效", by_unk["NON_COMPETE_COMPENSATION_UNSPECIFIED"]["title"])
        self.assertEqual(by_unk["NON_COMPETE_ACCESS_UNVERIFIED"]["severity"], "INFO")
        self.assertEqual(by_unk["NON_COMPETE_ACCESS_UNVERIFIED"]["risk_nature"], "career_rights")

        # 4) 明确涉密且范围合理且补偿充足 -> 无适格性/比例告警，仅保留 LOW 常规提醒
        r_valid = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "non_compete_clause": {
                    "exists": True,
                    "months": 6,
                    "has_monthly_compensation": True,
                    "compensation_ratio": 0.5,
                    "has_confidential_access": True,
                    "scope_unreasonably_broad": False,
                },
            }
        )
        nc_valid_ids = {f["rule_id"] for f in r_valid["findings"] if f["category"] == "non_compete"}
        self.assertEqual(nc_valid_ids, {"NON_COMPETE_SCOPE_REMINDER"})

    def test_v210_p0_non_compete_schema_validation_new_fields(self) -> None:
        bad_docs = [
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "has_confidential_access": "no"}},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": True, "scope_unreasonably_broad": 1}},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": None, "has_confidential_access": False}},
            {"doc_type": "labor_contract", "non_compete_clause": {"exists": False, "scope_unreasonably_broad": True}},
        ]
        for bad in bad_docs:
            with self.subTest(bad=bad):
                with self.assertRaises(SchemaValidationError):
                    validate_document(bad)

        ok_doc = validate_document(
            {
                "doc_type": "labor_contract",
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_confidential_access": False,
                    "scope_unreasonably_broad": None,
                },
            }
        )
        self.assertIs(ok_doc["non_compete_clause"]["has_confidential_access"], False)

    def test_v210_p1_skill_md_anti_hallucination_and_reference_whitelist_table(self) -> None:
        sm = (SCRIPTS_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("法条防幻觉铁律", sm)
        self.assertIn("has_confidential_access", sm)
        self.assertIn("本地静态核验版本", sm)
        law = (SCRIPTS_DIR.parent / "references" / "labor_law_campus.md").read_text(encoding="utf-8")
        self.assertIn("核心法规白名单与核验元信息", law)
        self.assertNotIn("http://", law)
        self.assertNotIn("https://", law)

    def test_v210_p1_sources_three_tier_provenance_and_honest_metrics(self) -> None:
        src = (SCRIPTS_DIR.parent / "examples" / "real_cases" / "SOURCES.md").read_text(encoding="utf-8")
        for tier in ("第一层：官方公开示范文本改编", "第二层：公开司法典型判例匿名重构", "第三层：社区高频真实条款脱敏合成"):
            self.assertIn(tier, src)
        rd = (SCRIPTS_DIR.parent / "README.md").read_text(encoding="utf-8")
        self.assertRegex(rd, r"本机实测约\s*\d+(?:\.\d+)?\s*秒")
        self.assertIn("20 题自建校招正负样本集回归调优", rd)


    def test_v2101_p1_eight_plain_language_risk_clauses_detected_with_p1_evidence(self) -> None:
        probes = {
            "REG_OVERTIME_LONG_HOURS": "大小周，每天9点到21点，加班费已含在工资里。",
            "REG_MARRIAGE_FERTILITY_RESTRICTION": "两年内不结婚不生育。",
            "REG_CERTIFICATE_CUSTODY_AMBIGUOUS": "毕业证交人事部统一管理。",
            "REG_NONREFUNDABLE_WORK_CHARGE": "入职时收取800元服装工具费，概不退还。",
            "REG_WAIVE_SOCIAL_INSURANCE": "试用期用500元补贴代替社保。",
            "REG_LAST_PLACE_DISMISSAL_NO_COMP": "末位淘汰且不赔偿。",
            "REG_RESIGNATION_WAGE_DEDUCTION": "离职须提前三个月通知，否则扣当月工资。",
            "REG_UNCONDITIONAL_TRANSFER": "公司可随时调岗调薪。",
        }
        for expected_rule, clause in probes.items():
            with self.subTest(clause=clause):
                result = audit_rules.audit_document(
                    CASE3_CLEAN, extract_text.extract_document(raw_text=clause)
                )
                matches = [
                    item for item in result["findings"]
                    if item["rule_id"] == expected_rule and item.get("source_type") == "raw_text_clue"
                ]
                self.assertTrue(matches, f"{expected_rule} missed: {result['findings']}")
                self.assertIn("[P1]", str(matches[0].get("evidence", "")))

    def test_v2101_p1_protective_transfer_wage_and_fertility_clauses_not_flagged(self) -> None:
        safe_text = (
            "岗位变更应当与乙方协商一致并书面变更。"
            "公司不得扣发离职工资。"
            "公司不得限制女职工结婚、生育。"
            "公司不得因员工结婚、生育、怀孕而解除劳动合同。"
            "甲方不得以员工结婚、生育为由降低薪酬。"
            "不得因女职工结婚、生育而辞退。"
            "公司不得因员工怀孕而解除劳动合同。"
            "公司不因员工结婚、生育而解除劳动合同。"
            "公司不会因员工怀孕辞退员工。"
            "公司不因员工怀孕降低工资待遇。"
            "公司不限制员工结婚、生育。"
            "公司不会限制员工结婚、生育。"
            "公司不得禁止员工结婚生育。"
            "公司不得阻止员工结婚生育。"
            "公司不得要求员工两年内不得生育。"
        )
        result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=safe_text)
        )
        raw_ids = {
            item["rule_id"] for item in result["findings"]
            if item.get("source_type") == "raw_text_clue"
        }
        self.assertNotIn("REG_UNCONDITIONAL_TRANSFER", raw_ids)
        self.assertNotIn("REG_RESIGNATION_WAGE_DEDUCTION", raw_ids)
        self.assertNotIn("REG_MARRIAGE_FERTILITY_RESTRICTION", raw_ids)

        # 保护性承诺不得跨逗号、转折词或并列连词豁免另一段婚育限制；证据必须落到限制句本身。
        mixed_clauses = (
            "公司不得因员工结婚而辞退员工，员工入职两年内不得生育。",
            "公司不得因员工结婚而辞退员工，但员工入职两年内不得生育。",
            "员工入职两年内不得生育，公司不得因员工结婚而辞退员工。",
            "员工入职两年内不得生育，公司不得限制女职工结婚、生育。",
            "公司不得因员工结婚而辞退员工，员工入职两年内不得生育，公司不得因员工生育而辞退员工。",
            "公司不得因员工结婚而辞退员工且员工入职两年内不得生育。",
            "公司不得因员工结婚而辞退员工并规定员工入职两年内不得生育。",
            "公司不得因员工结婚而辞退员工同时员工入职两年内不得生育。",
            "两年内不得生育。",
        )
        for mixed_clause in mixed_clauses:
            with self.subTest(mixed_clause=mixed_clause):
                mixed_result = audit_rules.audit_document(
                    CASE3_CLEAN, extract_text.extract_document(raw_text=mixed_clause)
                )
                findings = [
                    item for item in mixed_result["findings"]
                    if item["rule_id"] == "REG_MARRIAGE_FERTILITY_RESTRICTION"
                    and item.get("source_type") == "raw_text_clue"
                ]
                self.assertTrue(findings, "婚育限制必须命中")
                self.assertTrue(
                    any("不得生育" in item["detail"] for item in findings),
                    "命中证据必须包含限制句‘不得生育’，不能仅由保护性句子触发",
                )

    def test_v2104_p1_original_hr_delayed_return_and_full_p8_clause(self) -> None:
        p3 = "毕业证原件需交HR统一管理，离职或转正后再领。"
        p3_result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=p3)
        )
        p3_by_id = {item["rule_id"]: item for item in p3_result["findings"]}
        self.assertEqual(p3_by_id["REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN"]["severity"], "HIGH")
        self.assertNotIn("REG_CERTIFICATE_CUSTODY_AMBIGUOUS", p3_by_id)

        p8 = "公司可根据经营情况随时调整员工岗位和薪酬，无需员工书面同意。"
        p8_result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=p8)
        )
        p8_by_id = {item["rule_id"]: item for item in p8_result["findings"]}
        self.assertEqual(p8_by_id["REG_UNILATERAL_WAGE_CHANGE"]["severity"], "HIGH")
        for variant in (
            "公司调整岗位及薪酬，无需乙方书面同意。",
            "公司调整员工岗位和薪酬无需员工书面同意。",
        ):
            with self.subTest(variant=variant):
                variant_result = audit_rules.audit_document(
                    CASE3_CLEAN, extract_text.extract_document(raw_text=variant)
                )
                variant_ids = {item["rule_id"] for item in variant_result["findings"]}
                self.assertIn("REG_UNILATERAL_WAGE_CHANGE", variant_ids)

    def test_v2101_p1_zero_regex_hits_never_means_safe_or_sufficient(self) -> None:
        result = audit_rules.audit_document(
            CASE3_CLEAN,
            extract_text.extract_document(raw_text="双方应当按照合同约定履行义务，并遵守现行法律法规。"),
        )
        coverage = result["audit_coverage"]
        self.assertEqual(coverage["completeness_level"], "partial")
        self.assertEqual(coverage["semantic_review_status"], "pending_model_review")
        self.assertFalse(coverage["zero_regex_hits_means_safe"])
        self.assertEqual(coverage["raw_text_scan_method"], "limited_regex_only")
        self.assertIn("脚本初筛未命中", result["verdict"])
        self.assertIn("不代表合同不存在风险", result["verdict"])

    def test_v2101_p1_housing_fund_cap_lookup_requires_city_and_policy_year(self) -> None:
        beijing = lookup_housing_fund_cap("北京市", 2026)
        guangzhou = lookup_housing_fund_cap("广州", 2026)
        self.assertEqual(beijing[:2], ("北京", 36348))
        self.assertEqual(guangzhou[:2], ("广州", 41697))
        self.assertIsNone(lookup_housing_fund_cap("成都", 2026))
        self.assertIsNone(lookup_housing_fund_cap("北京", None))
        self.assertIsNone(lookup_housing_fund_cap("北京", 2025))

    def test_v2104_p0_explicit_original_certificate_delayed_return_is_high_and_deduped(self) -> None:
        clause = "毕业证原件需交人事部统一管理，离职或转正后再领。"
        result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=clause)
        )
        by_id = {item["rule_id"]: item for item in result["findings"]}
        hit = by_id.get("REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN")
        self.assertIsNotNone(hit, result["findings"])
        self.assertEqual(hit["severity"], "HIGH")
        self.assertEqual(hit["risk_nature"], "legal_compliance")
        self.assertIn("[P1]", hit["evidence"])
        self.assertNotIn("REG_CERTIFICATE_CUSTODY_AMBIGUOUS", by_id)

    def test_v2104_p0_unilateral_role_and_salary_change_without_consent(self) -> None:
        bad = "公司可根据经营情况随时调整员工岗位和薪酬，无需员工书面同意。"
        result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=bad)
        )
        by_id = {item["rule_id"]: item for item in result["findings"]}
        hit = by_id.get("REG_UNILATERAL_WAGE_CHANGE")
        self.assertIsNotNone(hit, result["findings"])
        self.assertEqual(hit["severity"], "HIGH")
        self.assertEqual(hit["risk_nature"], "legal_compliance")
        safe = "岗位调整应当与乙方协商一致，并采用书面形式变更劳动合同。"
        safe_result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=safe)
        )
        safe_ids = {item["rule_id"] for item in safe_result["findings"]}
        self.assertNotIn("REG_UNILATERAL_WAGE_CHANGE", safe_ids)
        self.assertNotIn("REG_UNCONDITIONAL_TRANSFER", safe_ids)

    def test_v2104_p1_nonrefundable_uniform_tools_fee_with_chinese_comma(self) -> None:
        clauses = (
            "入职时收取800元服装工具费，概不退还。",
            "入职须缴纳500元培训费。",
            "公司收取工装费600元。",
        )
        for clause in clauses:
            with self.subTest(clause=clause):
                result = audit_rules.audit_document(
                    CASE3_CLEAN, extract_text.extract_document(raw_text=clause)
                )
                by_id = {item["rule_id"]: item for item in result["findings"]}
                self.assertEqual(by_id["REG_NONREFUNDABLE_WORK_CHARGE"]["severity"], "MEDIUM")

        voluntary = "公司提供工装，员工可自愿购买，费用按实际采购价结算。"
        voluntary_result = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=voluntary)
        )
        voluntary_ids = {item["rule_id"] for item in voluntary_result["findings"]}
        self.assertNotIn("REG_NONREFUNDABLE_WORK_CHARGE", voluntary_ids)

    def test_v2104_p1_housing_fund_summary_uses_dynamic_verified_cap_status(self) -> None:
        doc = dict(
            CASE3_CLEAN,
            city="北京",
            housing_fund_policy_year=2026,
            base_monthly_salary=30000,
            fixed_base_monthly_salary=30000,
            performance_monthly_salary=0,
            probation_monthly_salary=30000,
            probation_salary_ratio=1.0,
            housing_fund_base=20000,
        )
        result = audit_rules.audit_document(doc)
        self.assertTrue(any("36,348" in item for item in result["audit_coverage"]["external_unverified"]))
        self.assertIn("北京 2026 年度公积金月缴存基数上限 36,348 元已匹配官方来源", result["summary_markdown"])
        self.assertNotIn("未自动核验外部政策边界", result["summary_markdown"])

    def test_v2104_p1_rule_risk_nature_58_bijection(self) -> None:
        self.assertEqual(len(audit_rules.RULE_RISK_NATURE), 58)
        for rid in (
            "NON_COMPETE_NOT_APPLICABLE_SUBJECT",
            "NON_COMPETE_SCOPE_DISPROPORTIONATE",
            "NON_COMPETE_ACCESS_UNVERIFIED",
            "REG_OVERTIME_LONG_HOURS",
            "REG_OVERTIME_INCLUDED_IN_WAGE",
            "REG_MARRIAGE_FERTILITY_RESTRICTION",
            "REG_CERTIFICATE_CUSTODY_AMBIGUOUS",
            "REG_NONREFUNDABLE_WORK_CHARGE",
            "REG_LAST_PLACE_DISMISSAL_NO_COMP",
            "REG_RESIGNATION_NOTICE_OVER_30_DAYS",
            "REG_RESIGNATION_WAGE_DEDUCTION",
        ):
            self.assertIn(rid, audit_rules.RULE_RISK_NATURE)

    def test_v2101_p1_lawful_statutory_social_insurance_personal_share_zero_fp(self) -> None:
        for safe in (
            "个人应当缴纳的社会保险费由乙方自行承担并由甲方代扣代缴。",
            "社会保险个人应缴部分由乙方自行承担，单位应缴部分由甲方承担。",
            "社会保险个人缴费部分由乙方自行承担，单位部分由甲方缴纳。",
            "个人应承担的社会保险费部分由乙方自行承担，甲方依法承担用人单位缴纳部分。",
            "五险中个人应缴纳的费用由乙方自行承担，单位部分由公司依法缴纳。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"HIGH FP on lawful social share: {safe}")

    def test_v2101_p1_comma_split_withhold_id_caught_and_non_id_archive_safe(self) -> None:
        for bad in (
            "毕业证原件不能自行留存，须由公司统一保管。",
            "毕业证原件不得外借，由公司统一保管。",
            "毕业证原件经核验后，由公司统一保管至转正。",
            "身份证原件在试用期内，由公司统一保管。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit_map = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit_map.get("REG_WITHHOLD_ID"), "HIGH", f"Missed comma-split withhold: {bad}")

        for safe in (
            "核验身份证原件后退还，公司统一保管人事档案。",
            "报到时身份证原件经核验后，由公司留存复印件。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on non-ID/copy custody: {safe}")

    def test_v2101_p1_diff_compares_non_compete_scope_and_access(self) -> None:
        base_o = {
            "doc_type": "offer",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 12,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "scope_unreasonably_broad": False,
            },
        }
        c_broad = {
            "doc_type": "labor_contract",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 12,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "scope_unreasonably_broad": True,
            },
        }
        d_shrink = compare_offers.diff_offer_and_contract(base_o, c_broad)
        row_s = {r["field"]: r for r in d_shrink["diff_rows"]}["non_compete_clause"]
        self.assertEqual(row_s["status"], "缩水")
        self.assertIn("范围偏宽", row_s["contract_display"])

        c_blur = dict(c_broad, non_compete_clause={**c_broad["non_compete_clause"], "scope_unreasonably_broad": None})
        row_b = {r["field"]: r for r in compare_offers.diff_offer_and_contract(base_o, c_blur)["diff_rows"]}["non_compete_clause"]
        self.assertEqual(row_b["status"], "模糊化")

        d_up = compare_offers.diff_offer_and_contract(
            dict(base_o, non_compete_clause={**base_o["non_compete_clause"], "scope_unreasonably_broad": True}),
            dict(c_broad, non_compete_clause={**c_broad["non_compete_clause"], "scope_unreasonably_broad": False}),
        )
        self.assertEqual({r["field"]: r for r in d_up["diff_rows"]}["non_compete_clause"]["status"], "优于承诺")

    def test_v2101_p2_non_compete_unknown_access_plus_broad_scope_and_synonyms(self) -> None:
        # 1) has_confidential_access=None + scope_unreasonably_broad=True 同时输出 MEDIUM 比例告警 + INFO 适格性待核实
        r_both = audit_rules.audit_document(
            {
                "doc_type": "labor_contract",
                "base_monthly_salary": 15000,
                "non_compete_clause": {
                    "exists": True,
                    "months": 12,
                    "has_monthly_compensation": True,
                    "compensation_ratio": 0.3,
                    "has_confidential_access": None,
                    "scope_unreasonably_broad": True,
                },
            }
        )
        nc_ids = {f["rule_id"] for f in r_both["findings"] if f["category"] == "non_compete"}
        self.assertIn("NON_COMPETE_SCOPE_DISPROPORTIONATE", nc_ids)
        self.assertIn("NON_COMPETE_ACCESS_UNVERIFIED", nc_ids)

        # 2) P2-3 次级同义表述覆盖
        tri_doc = {"doc_type": "tripartite", "company_name": "测试", "base_monthly_salary": 12000, "liquidated_damages_amount": 3000}
        for rule_id, sev, doc, text in (
            ("REG_UNCONDITIONAL_TRANSFER", "MEDIUM", CASE3_CLEAN, "甲方根据经营需要调整乙方工作岗位，乙方无条件服从。"),
            ("REG_WAIVE_SOCIAL_INSURANCE", "HIGH", CASE3_CLEAN, "乙方自愿承诺放弃试用期社会保险缴纳。"),
            ("REG_EXTEND_PROBATION", "HIGH", CASE3_CLEAN, "若因病假事假累计超过15天，试用期自动顺延相应天数。"),
            ("REG_ASYMMETRIC_DAMAGES", "HIGH", tri_doc, "甲方因招聘计划变动解除本协议的，不承担违约责任。"),
        ):
            with self.subTest(rule=rule_id, text=text):
                r = audit_rules.audit_document(doc, extract_text.extract_document(raw_text=text))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get(rule_id), sev, f"Missed {rule_id}: {text}")

    def test_v2102_p1_withhold_id_verb_first_comma_caught(self) -> None:
        for bad in (
            "甲方统一代为保管，乙方身份证原件。",
            "公司扣押，乙方身份证原件。",
            "甲方暂扣，乙方学位证原件。",
            "甲方代为保管，乙方毕业证原件。",
            "甲方有权扣留，乙方毕业证及学位证原件。",
            "入职后，公司统一保管，员工身份证原件。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get("REG_WITHHOLD_ID"), "HIGH", f"Missed verb-first comma withhold: {bad}")

        for safe in (
            "公司统一保管人事档案，身份证原件由本人保管。",
            "甲方不得统一代为保管，乙方身份证原件。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive: {safe}")

    def test_v2102_p1_withhold_id_lawful_copy_retention_zero_fp(self) -> None:
        for safe in (
            "甲方查验毕业证原件后，由公司留存毕业证复印件。",
            "入职报到后，将身份证复印件交由公司留存。",
            "乙方入职时，须将毕业证复印件交甲方保管。",
            "入职报到时，须将身份证复印件交甲方留存备查。",
            "报到时提交身份证复印件由公司档案室留存。",
            "乙方入职时将学位证扫描件交人事部保管。",
            "公司人事部统一保管员工毕业证复印件。",
            "甲方查验毕业证原件后，将复印件交由公司留存。",
            "乙方入职时须将身份证、毕业证、学位证复印件交公司留存。",
            "公司统一保管员工身份证件复印件。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on copy retention: {safe}")

        for bad in (
            "身份证复印件及毕业证原件均交由公司统一保管。",
            "毕业证原件由公司留存，复印件退还本人。",
            "公司统一保管毕业证原件及复印件。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get("REG_WITHHOLD_ID"), "HIGH", f"Missed mixed original+copy withhold: {bad}")

    def test_v2102_p1_social_insurance_symmetric_override_evasion_and_lawful_need(self) -> None:
        for bad in (
            "社会保险个人部分和统筹部分由乙方自行承担。",
            "社会保险个人部分和统筹部分由乙方承担。",
            "社会保险费中个人应缴部分和统筹部分由乙方自行承担。",
            "试用期内全部社会保险由乙方承担。",
            "社会保险费用全部由乙方承担。",
            "试用期社会保险全部由个人承担。",
            "社会保险由员工个人承担全部费用。",
            "甲方不另行缴纳社会保险，改为每月补贴500元。",
            "社会保险个人部分由乙方自理，公司不另行缴纳社保。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get("REG_WAIVE_SOCIAL_INSURANCE"), "HIGH", f"Missed illegal social clause: {bad}")

        for safe in (
            "个人需缴纳的社会保险费由乙方自行承担。",
            "个人须缴纳的社会保险费由乙方自行承担。",
            "劳动合同解除后公司不再为乙方缴纳社会保险。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on lawful social clause: {safe}")

    def test_v2102_p2_diff_non_compete_true_to_none_and_access_flip_caveat(self) -> None:
        o_broad = {
            "doc_type": "offer",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 12,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "scope_unreasonably_broad": True,
            },
        }
        c_none = {
            "doc_type": "labor_contract",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 12,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "scope_unreasonably_broad": None,
            },
        }
        row_tn = {r["field"]: r for r in compare_offers.diff_offer_and_contract(o_broad, c_none)["diff_rows"]}["non_compete_clause"]
        self.assertEqual(row_tn["status"], "待核实")

        o_mix = {
            "doc_type": "offer",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 12,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "has_confidential_access": False,
            },
        }
        c_mix = {
            "doc_type": "labor_contract",
            "base_monthly_salary": 15000,
            "non_compete_clause": {
                "exists": True,
                "months": 6,
                "has_monthly_compensation": True,
                "compensation_ratio": 0.3,
                "has_confidential_access": True,
            },
        }
        row_mix = {r["field"]: r for r in compare_offers.diff_offer_and_contract(o_mix, c_mix)["diff_rows"]}["non_compete_clause"]
        self.assertEqual(row_mix["status"], "优于承诺")
        self.assertIn("接触商业秘密", row_mix["note"])
        self.assertIn("第13条", row_mix["note"])

    def test_v2103_p1_withhold_id_coordinated_original_copy_and_dossier_caught(self) -> None:
        for bad in (
            "毕业证原件及复印件均由公司统一保管。",
            "毕业证原件及复印件均由公司扣押。",
            "身份证原件和复印件均由甲方暂扣。",
            "乙方须将身份证原件及复印件一并交公司留存。",
            "入职报到时须将身份证原件和毕业证复印件交由公司保管。",
            "毕业证原件及身份证复印件均交由公司统一保管。",
            "毕业证原件及人事档案由公司统一保管。",
            "身份证原件和人事档案交由公司档案室留存。",
            "毕业证原件、一寸照片交由公司统一保管。",
            "学位证原件及扫描件由公司留存至转正。",
            "公司统一保管毕业证复印件及原件。",
            "毕业证复印件及原件均交由公司统一保管。",
            "毕业证原件及人事档案，均由公司统一保管。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get("REG_WITHHOLD_ID"), "HIGH", f"Missed coordinated withhold: {bad}")

        for safe in (
            "甲方查验毕业证原件后将复印件交由公司留存。",
            "报到时查验身份证原件并将复印件交由公司留存。",
            "报到时查验身份证原件并收复印件，由公司留存。",
            "甲方查验毕业证原件后，将复印件交由公司留存。",
            "公司统一保管毕业证复印件及照片。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"False positive on lawful copy clause: {safe}")

    def test_v2103_p1_social_insurance_statutory_modifiers_zero_fp(self) -> None:
        for safe in (
            "个人依法应当缴纳的社会保险费由乙方自行承担。",
            "个人依法应缴纳的社会保险费由乙方自行承担。",
            "个人按规定应当缴纳的社会保险费由乙方自行承担。",
            "个人按国家规定应承担的社会保险费由乙方自行承担。",
            "职工个人依法应当缴纳的社会保险费由乙方自行承担，由甲方代扣代缴。",
            "社会保险费中由个人依法承担的部分由乙方自行承担。",
            "按国家规定应由个人承担的社会保险费由乙方自行承担。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(r["findings"], [], f"HIGH FP on statutory social clause: {safe}")

        for bad in (
            "社会保险个人依法应缴部分和单位统筹部分由乙方自行承担。",
            "社会保险个人依法应缴部分和统筹部分由乙方自行承担。",
            "试用期内由个人承担的社会保险费由乙方自行缴纳。",
        ):
            with self.subTest(bad=bad):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=bad))
                hit = {f["rule_id"]: f["severity"] for f in r["findings"]}
                self.assertEqual(hit.get("REG_WAIVE_SOCIAL_INSURANCE"), "HIGH", f"Missed illegal social clause: {bad}")

    def test_v2103_p2_diff_non_compete_no_false_consistent_fallback(self) -> None:
        d1 = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 15000, "non_compete_clause": {"exists": True, "months": 12, "has_monthly_compensation": False}},
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "non_compete_clause": {"exists": True, "months": 6, "has_monthly_compensation": False}},
        )
        self.assertEqual({r["field"]: r for r in d1["diff_rows"]}["non_compete_clause"]["status"], "待核实")

        d2 = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 15000, "non_compete_clause": {"exists": True, "months": 12, "compensation_ratio": 0.0}},
            {"doc_type": "labor_contract", "base_monthly_salary": 15000, "non_compete_clause": {"exists": True, "months": 12}},
        )
        self.assertEqual({r["field"]: r for r in d2["diff_rows"]}["non_compete_clause"]["status"], "待核实")

        # 盲测回归：Offer 明确无竞业 (exists=False) 且合同未提及竞业 (None) 不得触发 AttributeError 崩溃
        d3 = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "base_monthly_salary": 18000, "non_compete_clause": {"exists": False}},
            {"doc_type": "labor_contract", "base_monthly_salary": 18000},
        )
        self.assertEqual({r["field"]: r for r in d3["diff_rows"]}["non_compete_clause"]["status"], "一致")

    def test_v2103_internship_and_tripartite_withhold_deposit_legal_scope_boundary(self) -> None:
        raw_both = extract_text.extract_document(
            raw_text="报到时须将学生证原件交由公司统一保管，并缴纳工服押金500元。"
        )
        # 1) 普通在校生实习：仍检出 HIGH 风险，但不机械归类为劳动法 legal_compliance，显式提示民事边界与待核实
        r_intern = audit_rules.audit_document({"doc_type": "internship"}, raw_both)
        by_i = {f["rule_id"]: f for f in r_intern["findings"]}
        self.assertEqual(by_i["REG_WITHHOLD_ID"]["severity"], "HIGH")
        self.assertEqual(by_i["REG_WITHHOLD_ID"]["risk_nature"], "career_rights")
        self.assertIn("待核实", by_i["REG_WITHHOLD_ID"]["law_ref"])
        self.assertIn("第2条", by_i["REG_WITHHOLD_ID"]["law_ref"])
        self.assertEqual(by_i["REG_DEPOSIT"]["severity"], "HIGH")
        self.assertEqual(by_i["REG_DEPOSIT"]["risk_nature"], "financial_performance")
        self.assertIn("待核实", by_i["REG_DEPOSIT"]["law_ref"])

        # 2) 三方协议：显式区分入职前民事预约与入职后劳动法约束
        r_tri = audit_rules.audit_document({"doc_type": "tripartite"}, raw_both)
        by_t = {f["rule_id"]: f for f in r_tri["findings"]}
        self.assertEqual(by_t["REG_WITHHOLD_ID"]["risk_nature"], "career_rights")
        self.assertIn("民事预约", by_t["REG_WITHHOLD_ID"]["law_ref"])
        self.assertEqual(by_t["REG_DEPOSIT"]["risk_nature"], "financial_performance")
        self.assertIn("民事预约", by_t["REG_DEPOSIT"]["law_ref"])

        # 3) 正式劳动合同：维持 legal_compliance 与《劳动合同法》第9条、第84条强制定性
        r_lc = audit_rules.audit_document(CASE3_CLEAN, raw_both)
        by_l = {f["rule_id"]: f for f in r_lc["findings"]}
        self.assertEqual(by_l["REG_WITHHOLD_ID"]["risk_nature"], "legal_compliance")
        self.assertEqual(by_l["REG_DEPOSIT"]["risk_nature"], "legal_compliance")


class TestCLIIntegrationAndCheckOutput(unittest.TestCase):
    def test_cli_help_and_error_exit_code(self) -> None:
        for script in ("extract_text.py", "audit_rules.py", "compare_offers.py"):
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / script), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, f"{script} --help failed: {proc.stderr}")

        # 畸形 JSON 应返回退出码 2 和可读中文报错
        with tempfile.TemporaryDirectory() as tmpdir:
            bad = Path(tmpdir) / "bad.json"
            bad.write_text('{"doc_type": "offer", "probation_months": "3个月"}', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "audit_rules.py"), "--input", str(bad)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("ERROR:", proc.stderr)
            self.assertIn("probation_months", proc.stderr)

    def test_check_output_evaluator_against_script_markdown(self) -> None:
        evals_data = json.loads((EVALS_DIR / "evals.json").read_text(encoding="utf-8"))
        cases = {c["id"]: c for c in evals_data["cases"]}

        # 验证 eval_03（多 Offer）真值自动校验通过
        compare_res = compare_offers.compare_multiple_offers(
            [CASE2_BIGTECH, CASE2_SOE, CASE2_STARTUP]
        )
        r3 = check_output.check_report_against_case(
            compare_res["markdown_table"], cases["eval_03_multi_offers"]
        )
        self.assertTrue(r3["passed"], f"eval_03 failed checks: {r3['checks']}")

        # 验证 eval_05（对照组）零误报校验通过
        raw_clean = extract_text.extract_document(
            input_path=str(EXAMPLES_DIR / "case3_clean_baseline" / "standard_contract.md")
        )
        clean_res = audit_rules.audit_document(CASE3_CLEAN, raw_clean)
        r5 = check_output.check_report_against_case(
            clean_res["summary_markdown"], cases["eval_05_clean_baseline"]
        )
        self.assertTrue(r5["passed"], f"eval_05 failed checks: {r5['checks']}")


class NegationAndCapMessageRegressionTest(unittest.TestCase):
    def _ids(self, text: str) -> set:
        raw = {"paragraphs": [{"id": "P1", "text": text}]}
        res = audit_rules.audit_document({"doc_type": "labor_contract"}, raw)
        return {f["rule_id"] for f in res["findings"]}

    def test_negated_overtime_clauses_are_not_flagged(self) -> None:
        for text in (
            "公司实行每周五天、每日八小时工作制，不实行大小周。",
            "公司不实行单休或大小周。",
            "公司没有996。",
            "大小周制度已取消。",
            "加班费不包含在月工资中，由公司按法定标准另行支付。",
            "加班费未计入月薪，另行核算。",
            "月工资不包含加班费。",
            "月薪包含基本工资，不含加班费。",
        ):
            ids = self._ids(text)
            self.assertNotIn("REG_OVERTIME_LONG_HOURS", ids, text)
            self.assertNotIn("REG_OVERTIME_INCLUDED_IN_WAGE", ids, text)

    def test_positive_overtime_clauses_still_flagged(self) -> None:
        for text in ("公司实行大小周。", "公司不得不实行大小周。", "员工不得拒绝大小周安排。", "不支付加班费，实行单休。"):
            self.assertIn("REG_OVERTIME_LONG_HOURS", self._ids(text), text)
        for text in ("加班费已包含在月工资中。", "加班费不另行支付，已包含在工资中。", "月薪包含全部加班费。"):
            self.assertIn("REG_OVERTIME_INCLUDED_IN_WAGE", self._ids(text), text)

    def test_known_cap_not_reached_does_not_claim_insufficient_data(self) -> None:
        for city in ("北京", "上海"):
            res = audit_rules.audit_document(
                {"doc_type": "labor_contract", "city": city, "housing_fund_policy_year": 2026,
                 "base_monthly_salary": 30000, "housing_fund_base": 20000, "housing_fund_rate": 0.12}
            )
            item = next(f for f in res["findings"] if f["rule_id"] == "HOUSING_FUND_UNDER_BASE")
            self.assertEqual(item["severity"], "MEDIUM")
            self.assertIn("未达到", item["title"])
            self.assertNotIn("不能判断是否触顶", item["suggestion"])


class DiffFoldingAndCompareCapRegressionTest(unittest.TestCase):
    def test_diff_folds_consistent_rows_by_default_and_preserves_values(self) -> None:
        offer = {
            "doc_type": "offer",
            "company_name": "新星智算",
            "role": "AI 基础设施研发工程师",
            "city": "杭州",
            "contract_term_type": "fixed",
            "contract_term_months": 36,
            "probation_months": 3,
            "base_monthly_salary": 18000,
            "guaranteed_months": 14,
        }
        contract = {
            "doc_type": "labor_contract",
            "company_name": "新星智算",
            "role": "AI 基础设施研发工程师",
            "city": "杭州市",
            "contract_term_type": "fixed",
            "contract_term_months": 36,
            "probation_months": 6,
            "base_monthly_salary": 18000,
            "guaranteed_months": 12,
        }
        res_compact = compare_offers.diff_offer_and_contract(offer, contract)
        self.assertEqual(res_compact["status_counts"]["一致"], 4)
        self.assertEqual(len(res_compact["diff_rows"]), 6)

        md = res_compact["markdown_table"]
        table_data_lines = [
            ln for ln in md.splitlines() if ln.startswith("|") and not ln.startswith("| 比对维度") and not ln.startswith("| :---")
        ]
        # 表格正文仅展开非一致项（试用期时长、书面保底发薪月数）
        self.assertEqual(len(table_data_lines), 2, table_data_lines)
        self.assertNotIn("| ✅ 一致 |", md)
        self.assertIn("已核对一致项（4 项，表内已折叠）", md)
        # 一致项关键事实值仍完整保留在折叠摘要行中
        self.assertIn("转正税前月薪（18,000 元/月）", md)
        self.assertIn("工作城市（杭州市）", md)

        # expand_consistent=True 时恢复展开全部行
        res_expanded = compare_offers.diff_offer_and_contract(
            offer, contract, expand_consistent=True
        )
        expanded_data_lines = [
            ln
            for ln in res_expanded["markdown_table"].splitlines()
            if ln.startswith("|") and not ln.startswith("| 比对维度") and not ln.startswith("| :---")
        ]
        self.assertEqual(len(expanded_data_lines), 6)
        self.assertIn("| ✅ 一致 |", res_expanded["markdown_table"])

        # 全部一致时不渲染空表头
        all_same = compare_offers.diff_offer_and_contract(
            {"doc_type": "offer", "city": "深圳", "base_monthly_salary": 15000},
            {"doc_type": "labor_contract", "city": "深圳市", "base_monthly_salary": 15000},
        )
        self.assertNotIn("| 比对维度 |", all_same["markdown_table"])
        self.assertIn("所有可比对维度均一致", all_same["markdown_table"])
        self.assertIn("转正税前月薪（15,000 元/月）", all_same["markdown_table"])

    def test_compare_checks_official_housing_fund_cap_without_guessing(self) -> None:
        bj_over = {
            "doc_type": "offer",
            "company_name": "高薪北京A",
            "city": "北京市",
            "housing_fund_policy_year": 2026,
            "base_monthly_salary": 40000,
            "guaranteed_months": 12,
            "probation_months": 0,
            "sign_on_bonus": 0,
            "monthly_allowances": 0,
            "target_bonus_months": 0,
            "housing_fund_base": 40000,
            "housing_fund_rate": 0.12,
            "weekly_work_hours_est": 40,
        }
        bj_within = dict(bj_over, company_name="合规北京B", base_monthly_salary=25000, housing_fund_base=25000)
        bj_est_over = dict(bj_over, company_name="未知基数北京C", housing_fund_base=None)
        unknown_year = dict(bj_over, company_name="未知年度北京D", housing_fund_policy_year=None)
        unknown_city = dict(bj_over, company_name="未知城市杭州E", city="杭州")

        res = compare_offers.compare_multiple_offers(
            [bj_over, bj_within, bj_est_over, unknown_year, unknown_city]
        )
        by_name = {o["company_name"]: o for o in res["offers"]}

        # 1) 明确北京 2026 且基数 40,000 > 36,348：标出超上限与封顶参考，不静默篡改原口径
        cap_a = by_name["高薪北京A"]["housing_fund_cap_check"]
        self.assertIsNotNone(cap_a)
        self.assertEqual(cap_a["status"], "exceeds_official_cap")
        self.assertEqual(cap_a["official_cap_base"], 36348)
        self.assertEqual(cap_a["capped_employer_annual"], round(36348 * 0.12 * 12, 2))
        self.assertEqual(cap_a["capped_employer_first_year"], round(36348 * 0.12 * 11, 2))
        self.assertTrue(any("36,348" in w and "封顶" in w for w in by_name["高薪北京A"]["warnings"]))
        self.assertIn("⚠️超北京2026上限 36,348 元", res["markdown_table"])

        # 2) 未超上限：标记 within_official_cap 且不误报上限警告
        self.assertEqual(by_name["合规北京B"]["housing_fund_cap_check"]["status"], "within_official_cap")
        self.assertFalse(any("封顶" in w for w in by_name["合规北京B"]["warnings"]))

        # 3) 未写明基数的估算情景且月薪超北京 2026 上限：记录 estimated_base_exceeds_official_cap 并提醒
        self.assertEqual(
            by_name["未知基数北京C"]["housing_fund_cap_check"]["status"],
            "estimated_base_exceeds_official_cap",
        )
        self.assertTrue(any("36,348" in w for w in by_name["未知基数北京C"]["warnings"]))

        # 4) 缺失年度或未收录城市：严禁猜测任何固定上限
        self.assertIsNone(by_name["未知年度北京D"]["housing_fund_cap_check"])
        self.assertFalse(any("封顶" in w for w in by_name["未知年度北京D"]["warnings"]))
        self.assertIsNone(by_name["未知城市杭州E"]["housing_fund_cap_check"])
        self.assertFalse(any("封顶" in w for w in by_name["未知城市杭州E"]["warnings"]))


class MarriageFertilityAdversarialRegressionTest(unittest.TestCase):
    """OMP (job-20261224-201528-46ba) 与 OpenCode (job-20261224-193523-6b03) 婚育对抗回归集。"""

    def _marriage_findings(self, text: str) -> list:
        res = audit_rules.audit_document(
            CASE3_CLEAN, extract_text.extract_document(raw_text=text)
        )
        return [
            f
            for f in res["findings"]
            if f["rule_id"] == "REG_MARRIAGE_FERTILITY_RESTRICTION"
            and f.get("source_type") == "raw_text_clue"
        ]

    def test_omp_and_opencode_marriage_restrictions_are_caught(self) -> None:
        must_hit_cases = (
            ("员工入职两年内不得同时结婚。", "不得同时结婚"),
            ("员工不得与本公司同事结婚。", "不得与本公司同事结婚"),
            ("员工两年内不得生育但公司不得限制员工结婚。", "不得生育"),
            ("两年内不得生子。", "不得生子"),
            ("两年内不得生二胎。", "不得生二胎"),
            ("两年内不得要小孩。", "不得要小孩"),
            ("员工不得在劳动合同约定的服务期限以内结婚。", "结婚"),
            ("员工两年内不得生育，生育后公司不得限制女职工结婚。", "不得生育"),
            ("两年内禁止结婚、禁止生育。", "禁止结婚"),
            ("两年内禁止结婚、生育。", "禁止结婚"),
            ("两年内禁止结婚，禁止生育。", "禁止结婚"),
            ("公司不得限制员工结婚、两年内不得生育。", "不得生育"),
        )
        for text, must_sub in must_hit_cases:
            with self.subTest(text=text):
                hits = self._marriage_findings(text)
                self.assertTrue(hits, f"婚育限制漏报：{text}")
                self.assertTrue(
                    any(must_sub in item["detail"] for item in hits),
                    f"命中证据未落到限制句 '{must_sub}'：{hits}",
                )

    def test_omp_and_opencode_protective_marriage_clauses_not_flagged(self) -> None:
        must_not_hit_cases = (
            "公司不得强迫员工结婚、生育。",
            "公司不以员工结婚、生育为由解除劳动合同。",
            "公司不得因怀孕而降低福利待遇。",
            "公司不得规定员工两年内不得生育。",
            "公司不得干预员工结婚、生育。",
            "不得将结婚、生育作为录用条件。",
            "公司不得因员工怀孕而限制晋升。",
            "公司不得因员工怀孕而降低福利待遇。",
            "公司不得因员工结婚而调整岗位。",
            "公司并不限制员工结婚、生育。",
            "不得询问女职工婚育状况。",
            "公司不得因员工结婚，生育而解除劳动合同。",
        )
        for text in must_not_hit_cases:
            with self.subTest(text=text):
                hits = self._marriage_findings(text)
                self.assertEqual(hits, [], f"保护性条款误报：{text} -> {hits}")


class V2105AuditClosureRegressionTest(unittest.TestCase):
    """v2.10.5 独立终审（SkillEvaluator + Promptfoo + 对抗代码审计）P0/P1/P2 回归集。"""

    def test_v2105_p0_policy_year_non_int_returns_schema_error_not_typeerror(self) -> None:
        for bad_year in ("2026", [], {}, True, 1999, 2101, 2026.5):
            with self.subTest(bad_year=bad_year):
                doc = dict(CASE3_CLEAN, housing_fund_policy_year=bad_year)
                with self.assertRaises(SchemaValidationError):
                    validate_document(doc)

        # CLI 集成确认返回退出码 2 而非未捕获 TypeError (exit 1)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "str_year.json"
            p.write_text(
                json.dumps({"doc_type": "labor_contract", "housing_fund_policy_year": "2026"}, ensure_ascii=False),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "audit_rules.py"), "--input", str(p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2, f"Expected exit 2, got {proc.returncode}: {proc.stderr}")
            self.assertNotIn("TypeError", proc.stderr)

    def test_v2105_p0_maternity_protection_clauses_zero_fp_and_conditional_traps_caught(self) -> None:
        lawful_protections = (
            "用人单位不得在女职工怀孕期间解除劳动合同。",
            "公司不得克扣女职工生育津贴。",
            "公司不得拖欠或拒缴生育保险费。",
            "公司不得拒绝女职工依法享受生育假和产假。",
        )
        for text in lawful_protections:
            with self.subTest(lawful=text):
                res = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=text))
                hits = [f for f in res["findings"] if f["rule_id"] == "REG_MARRIAGE_FERTILITY_RESTRICTION"]
                self.assertEqual(hits, [], f"法定生育保护条款误报：{text} -> {hits}")

        abusive_traps = (
            "入职三年内如结婚或怀孕，公司有权单方解除劳动合同。",
            "入职两年内须保持未婚未育状态。",
            "入职一年内不得休产假。",
            "公司不得克扣生育津贴，但员工入职两年内不得生育。",
        )
        for text in abusive_traps:
            with self.subTest(abusive=text):
                res = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=text))
                hit_map = {f["rule_id"]: f["severity"] for f in res["findings"]}
                self.assertEqual(hit_map.get("REG_MARRIAGE_FERTILITY_RESTRICTION"), "HIGH", f"漏报：{text}")

    def test_v2105_p1_work_charge_comma_isolation_and_overtime_shuttle_negation_zero_fp(self) -> None:
        r_charge = audit_rules.audit_document(
            CASE3_CLEAN,
            extract_text.extract_document(raw_text="员工可自愿选购企业文化衫，入职服装费500元概不退还。"),
        )
        self.assertEqual(
            {f["rule_id"]: f["severity"] for f in r_charge["findings"]}.get("REG_NONREFUNDABLE_WORK_CHARGE"),
            "MEDIUM",
        )

        for safe in (
            "公司推行高效工作文化，坚决拒绝996，无大小周安排。",
            "园区免费班车每天早上9点至晚上9点循环发车。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                self.assertEqual(
                    [f for f in r["findings"] if f["rule_id"] == "REG_OVERTIME_LONG_HOURS"],
                    [],
                    f"工时误报：{safe}",
                )

        r_work = audit_rules.audit_document(
            CASE3_CLEAN,
            extract_text.extract_document(raw_text="员工每天早上9点至晚上9点在岗工作。"),
        )
        self.assertIn("REG_OVERTIME_LONG_HOURS", {f["rule_id"] for f in r_work["findings"]})

    def test_v2105_p1_resignation_notice_variants_wage_deduction_and_offer_cert_delayed_return(self) -> None:
        for notice in (
            "员工离职需提前90日书面申请。",
            "员工提出辞职须提前6个月通知甲方。",
            "员工辞职应提前半年书面通知公司。",
            "试用期内辞职须提前30日书面通知公司。",
        ):
            with self.subTest(notice=notice):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=notice))
                self.assertIn("REG_RESIGNATION_NOTICE_OVER_30_DAYS", {f["rule_id"] for f in r["findings"]})

        for deduct in (
            "未提前30天通知离职的，扣除当月全部工资。",
            "未提前30日书面通知离职，公司扣除最后一个月工资。",
        ):
            with self.subTest(deduct=deduct):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=deduct))
                self.assertEqual(
                    {f["rule_id"]: f["severity"] for f in r["findings"]}.get("REG_RESIGNATION_WAGE_DEDUCTION"),
                    "HIGH",
                )

        offer_doc = {"doc_type": "offer", "company_name": "测试公司", "base_monthly_salary": 15000}
        r_cert = audit_rules.audit_document(
            offer_doc,
            extract_text.extract_document(raw_text="毕业证原件交给人事部统一管理，转正后再领回。"),
        )
        self.assertEqual(
            {f["rule_id"]: f["severity"] for f in r_cert["findings"]}.get("REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN"),
            "HIGH",
        )

    def test_v2105_p2_negated_city_cap_and_esc_md_backslash_pipe(self) -> None:
        self.assertIsNone(lookup_housing_fund_cap("非北京地区", 2026))
        self.assertIsNone(lookup_housing_fund_cap("不含上海", 2026))
        self.assertIsNotNone(lookup_housing_fund_cap("北京市海淀区", 2026))

        escaped = compare_offers._esc_md(r"foo\|bar")
        self.assertEqual(escaped, r"foo\\\|bar")
        self.assertEqual(escaped.count("|") - escaped.count("\\|"), 0)

    def test_v2105_skill_md_line_budget_and_markdown_table_guard(self) -> None:
        sm = (SCRIPTS_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(sm.splitlines()), 99)
        self.assertIn("--format markdown", sm)
        self.assertIn("严禁为此删减或改写", sm)

    def test_v2105_p2_maternity_refuse_pay_and_audit_summary_backslash_pipe(self) -> None:
        for safe in (
            "公司不得拒绝为女职工依法缴纳生育保险费。",
            "公司不得无故拒绝支付女职工生育津贴。",
        ):
            with self.subTest(safe=safe):
                r = audit_rules.audit_document(CASE3_CLEAN, extract_text.extract_document(raw_text=safe))
                hits = [f for f in r["findings"] if f["rule_id"] == "REG_MARRIAGE_FERTILITY_RESTRICTION"]
                self.assertEqual(hits, [], f"保护性条款误报：{safe} -> {hits}")

        doc_bp = dict(CASE3_CLEAN, probation_months=6, contract_term_months=12, evidence={"probation": r"foo\|bar"})
        aud = audit_rules.audit_document(doc_bp)
        self.assertIn(r"foo\\\|bar", aud["summary_markdown"])
        alines = [ln for ln in aud["summary_markdown"].splitlines() if ln.startswith("|")]
        self.assertEqual({ln.count("|") - ln.count("\\|") for ln in alines}, {7})


if __name__ == "__main__":
    unittest.main()
