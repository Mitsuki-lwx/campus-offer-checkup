<div align="center">

<img src="assets/social-preview.png" alt="campus-offer-checkup banner" width="100%" />

# `campus-offer-checkup` — China Campus Offer & Contract Checkup Skill

**An open-source, zero-network Agent Skill for Chinese university graduates signing campus recruitment offers, tripartite agreements (三方协议), internships, and labor contracts.**

[![CI](https://github.com/Mitsuki-lwx/campus-offer-checkup/actions/workflows/ci.yml/badge.svg)](https://github.com/Mitsuki-lwx/campus-offer-checkup/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/tests-181%2F181%20passing-10b981.svg)](evals/test_scripts.py)
[![Python](https://img.shields.io/badge/python-3.9%2B%20%28zero--dep%20core%29-3b82f6.svg)](requirements.txt)
[![SkillEvaluator](https://img.shields.io/badge/NVIDIA%20SkillEvaluator-87.2%20%28Grade%20B%29-76b900.svg)](evals/verification_evidence.md)
[![Security](https://img.shields.io/badge/security-Bandit%200%20%7C%200%20CVE%20%7C%20Offline-0f766e.svg)](SECURITY.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b.svg)](LICENSE)

[简体中文](README.md) · **English** · [Demo Showcase (CN)](examples/DEMO_SHOWCASE.md) · [Verification Evidence](evals/verification_evidence.md) · [Changelog](CHANGELOG.md)

</div>

> **Disclaimer**: All outputs are for risk alerting and compensation analysis reference only and **do not constitute formal legal advice**.

---

## Architecture Highlights

Instead of stuffing thousands of words into an unreliable mega-prompt, `campus-offer-checkup` follows **Thin Prompt (`SKILL.md`, 95 lines) + Thick Deterministic Python Scripts + 3-Layer Progressive Disclosure**:

1. **Document Extraction (`scripts/extract_text.py`)**: Pure Python stdlib single-pass Expat XML parser for `.docx` (anti-XXE, streaming anti-ZIP-bomb, preserves body/nested-table/header/footer/footnote order), optional `pypdf==7.4.2` for PDF with scanned-PDF detection (exit code `3`), `[P#]` paragraph provenance tags, and local numeric/email masking.
2. **Strict Schema Gate (`scripts/schema_validator.py`)**: Single-source-of-truth validation loaded dynamically from `references/doc_schema.json` with typo suggestions, `null` vs `0` discipline, and Chinese `stderr` self-healing (exit code `2`).
3. **Deterministic Compliance Audit (`scripts/audit_rules.py`)**: Strict isolation across 4 document types (`offer`, `tripartite`, `labor_contract`, `internship`), separates **legal compliance** vs **financial fulfillment** vs **career rights**, aligns with 2025 SPC Labor Dispute Judicial Interpretation II (Arts. 12–13) and 2026 Housing Provident Fund Regulations (State Council Decree No. 844), and enforces a mandatory semantic-review gate.
4. **Dual-Caliber Offer Comparison & Diff (`scripts/compare_offers.py`)**:
   - `--mode diff`: 6-state comparison across Offer + HR chat promises vs final contract (`shrunk / omitted / vague / unverified / consistent / improved`).
   - `--mode compare`: Separates **Year-1 guaranteed cash** (deducting probation discount & isolating conditional sign-on bonuses) vs **Steady-state annual value & effective hourly wage**, counting **employer-side housing fund only** (preventing double-counting with pre-tax salary) and excluding offers with missing core fields from rankings.

---

## Quick Install

```bash
# Install via skills.sh (Claude Code, Cursor, Codex, Antigravity, OpenCode, etc.)
npx skills add Mitsuki-lwx/campus-offer-checkup
```

Or download the clean 10-file `campus-offer-checkup.zip` from [GitHub Releases](https://github.com/Mitsuki-lwx/campus-offer-checkup/releases) to import into **TeleAgent Desktop**, **WorkBuddy**, or any AgentSkills-compatible host.

---

## Security & Benchmarks

- **Zero Network & Zero Subprocess**: All 4 core scripts run 100% offline using Python 3.9+ stdlib (`Bandit 0`, `pip-audit 0 CVE`, `PII 0`).
- **Unit Tests**: **`181 / 181 PASS`** across 3 Python runtimes (`3.12.6`, zero-dep `3.12.13`, `3.13.14`).
- **NVIDIA SkillEvaluator (`v1.5.0`)**: **`87.2 / 100` (Grade B)**, **`7 / 7`** harnesses compatible (`claude-code`, `codex`, `copilot-cli`, `hermes`, `openclaw`, `opencode`, `pi`), `0` non-standard frontmatter warnings.
- **Promptfoo (`v0.126.0`)**: `40 / 40 (100%)` on the 20-query trigger eval set (`qwen-plus` & `qwen-max`); `+20.5%` mean E2E accuracy lift (`63.6% → 84.1%`) on 4 adversarial + prompt-injection cases.

```bash
# Verify locally in ~2 seconds with zero pip dependencies
python -B -m unittest evals/test_scripts.py -v
```

---

## License

Released under the [MIT License](LICENSE). Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
