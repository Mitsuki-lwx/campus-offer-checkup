# Changelog

All notable changes to `campus-offer-checkup` are documented in this file.

## [2.10.5] - 2026-12-26

### Changed & Unified
- **Unified `agentskills.io` / NVIDIA Frontmatter**: Consolidated `SKILL.md` to 95 lines (pure LF) with standard top-level fields (`name`, `description`, `license`, `compatibility`, `metadata`), clearing all non-standard top-level key warnings in NVIDIA SkillEvaluator (`87.2 / 100 Grade B`, `7/7` harnesses) while passing TeleAgent Desktop `v3.3.0` clean import with zero errors.
- **Open-Source Release Polish**: Added bilingual README (`README.md` / `README_EN.md`), visual banners/architecture diagrams, GitHub Actions CI & Tag Release automation, `CONTRIBUTING.md`, `SECURITY.md`, and community Issue templates for city housing-fund caps and campus trap clauses.

### Fixed
- Guarded non-integer `policy_year` inputs in `scripts/schema_validator.py` and `scripts/compare_offers.py` against runtime crashes.
- Eliminated false positives on statutory maternity-insurance/allowance protection clauses in `scripts/audit_rules.py`.
- Escaped literal `\|` sequences cleanly in Markdown audit/diff tables.

### Verified
- **181 / 181 unit tests PASS** across 3 Python runtimes (Host `3.12.6`, TeleAgent zero-dep `3.12.13`, WorkBuddy `3.13.14`).
- **Promptfoo `v0.126.0`**: `40 / 40 (100%)` on the 20-query trigger eval set (`qwen-plus` & `qwen-max`); `+20.5%` mean E2E lift (`63.6% → 84.1%`) on 4 adversarial + prompt-injection cases.
- **Security**: `Bandit 0`, `pip-audit 0 CVE`, `PII 0`, zero network calls, zero `subprocess`.

## [2.10.4] - 2026-12-24

- Added `--mode diff` consistent-row folding and `--format markdown` token-saving mode.
- Added 2026 official housing provident fund base caps for Beijing, Shanghai, and Guangzhou with explicit `policy_year` validation.
- Refactored `scripts/extract_text.py` DOCX parser to pure-stdlib single-pass Expat XML with streaming anti-ZIP-bomb and anti-XXE protections (`Bandit 0`).

## [2.10.0 - 2.10.3] - 2026-12-23

- Aligned references and rules with **2025 SPC Labor Dispute Judicial Interpretation II** (Arts. 12 & 13), decoupling non-compete compensation from actual confidential-information access (`has_confidential_access: null` by default).
- Aligned housing provident fund rules with **Article 17** of the current *Housing Provident Fund Management Regulations* and State Council Decree No. 844 (effective `2026-09-20`).
- Added dual-caliber multi-offer accounting (Year-1 strict written floor vs target performance + employer-side-only housing fund + conditional sign-on separation + missing-field ranking exclusion).
- Added 8 plain-language employment-risk screenings and mandatory paragraph-by-paragraph semantic review gate.

## [2.0.0] - 2026-12-21

- Initial Thin-Prompt + Thick-Python-Scripts architecture with 4 isolated document types (`offer`, `tripartite`, `labor_contract`, `internship`), 6-state Offer-vs-Contract diff, and multi-offer effective hourly wage modeling.
