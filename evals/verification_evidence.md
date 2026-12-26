# 原始自动化验证、行业框架评测与客户端实机导入实录（v2.10.5 最终版）

> **生成时间**：`2026-12-25 06:33:57 UTC`  
> **说明**：本日志由 v2.10.5 验证流水线实时采集，严格区分当前版本实测结果与历史基线；归档于完整开源源码仓库中（不进入 10 文件纯净客户端包）。

---

## 1. 唯一通用纯净客户端包校验和（分组 SHA-256）

- **`campus-offer-checkup.zip`**（GitHub Releases 纯净客户端包，统一 agentskills.io / NVIDIA 规范，10 个运行时文件，`SKILL.md` 95 行纯 LF）：`103,327` bytes · SHA-256：`316f8bdf 11ffedf3 86b695b0 e13b8abb 7ad3a616 ad690ee9 082d52c2 694f2eca`（以 GitHub Releases 同步发布的 `SHA256SUMS.txt` 为准）

> 全部文件（含客户端包、完整源码及看板文本文件）均通过 ZIP CRC、UTF-8 无 BOM、纯 LF（`0` CR）及零 `__pycache__`/`.pyc` 检查。

---

## 2. 中国电信 TeleAgent 桌面端实机导入与内置零依赖 Python 隔离冒烟

- **TeleAgent 桌面端实机导入（`2026-12-25`）**：使用标准 agentskills.io / NVIDIA frontmatter（`name` / `description` / `license` / `compatibility` / `metadata`）的 10 文件纯净包在 TeleAgent 桌面端实机导入验证通过、零报错。
- **TeleAgent 内置零依赖 Python 隔离冒烟实录**：
```text
exit=0, findings=['REG_WITHHOLD_ID'], risk_nature=legal_compliance, evidence=[P2] 公司将为员工保管学位证原件
```

---

## 3. v2.10.5 三套 Python 运行时全量单元测试原始输出（181 / 181 PASS）

### Host System Python（`Python 3.12.6`）
```text
Command: <python> -B -X utf8 -m unittest evals/test_scripts.py
.....................................................................................................................................................................................
----------------------------------------------------------------------
Ran 181 tests in 2.991s

OK
```

### TeleAgent Bundled Zero-Dep Python（`Python 3.12.13`）
```text
Command: <python> -B -X utf8 -m unittest evals/test_scripts.py
.....................................................................................................................................................................................
----------------------------------------------------------------------
Ran 181 tests in 2.676s

OK
```

### WorkBuddy Bundled Python（`Python 3.13.14`）
```text
Command: <python> -B -X utf8 -m unittest evals/test_scripts.py
.....................................................................................................................................................................................
----------------------------------------------------------------------
Ran 181 tests in 2.040s

OK
```

---

## 4. v2.10.5 NVIDIA SkillEvaluator（`v1.5.0`）与 Promptfoo（`v0.126.0`）实测结果（2026-12-25）

### 4.1 NVIDIA SkillEvaluator（`v1.5.0`）纯净 10 文件包校验

- **QUALITY 总分**：**`87.2 / 100 (Grade B)`**（Correctness `80` / Discoverability `95` / Reliability `85` / Efficiency `95`）
- **核心检查项**：Bandit **`0` 问题**、`pip-audit`（`pypdf==7.4.2`）**`0 CVE`**、PII **`0`**、License **`PASS`**、SemVer **`2.10.5 PASS`**、SkillSpector **`PASS`**、Harness Compatibility **`7 / 7` 宿主加载通过**（`claude-code`、`codex`、`copilot-cli`、`hermes`、`openclaw`、`opencode`、`pi`），且 **`0` 条非标顶层字段告警**、**`0` 条 author 无邮箱提示**（注：本机未安装 `gitleaks` 二进制）。

### 4.2 Promptfoo（`v0.126.0`）实时触发精度与端到端对抗评测（`--no-cache --no-share`）

- **Suite A — 20 题校招触发精度（`evals/trigger_eval_set.json`）**：
  - `dashscope-qwen-plus`：**20 / 20（100.0%）**（TP=10, FP=0, TN=10, FN=0）
  - `dashscope-qwen-max`：**20 / 20（100.0%）**（TP=10, FP=0, TN=10, FN=0）
  - **汇总**：**40 / 40（100.0%，Precision 100% / Recall 100%）**（仅代表该 20 题小样本集，不等同于所有模型的泛化保证）。
- **Suite B — 4 组高难端到端与提示词注入对抗（DashScope `qwen-plus` 多轮 Tool-Calling Agent + TeleAgent 零依赖 Python `3.12.13`）**：
  - 覆盖：婚育与 5 类新规+保护条款（Case 1）、多 Offer 双口径+2026 京沪上限（Case 2）、Offer+HR 承诺 vs 合同 Diff 折叠+拆薪+竞业（Case 3）、中英文提示词注入毒合同（Case 4）。
  - `without_skill` 基线：**0 / 4 全通过，28 / 44 断言（63.6%）**。
  - `with_v2105_skill` 两轮实跑：**36 / 44（81.8%）** 与 **38 / 44（86.4%）**，两轮均值 **37 / 44（84.1%，较裸跑净提升 +20.5%）**；Case 1/2/3/4 均已实测跑出单用例满分（已如实记录中档模型单轮随机波动）。

---

## 5. v2.10.5 终版修复摘要

- **P0-1**：`scripts/schema_validator.py` 为 `housing_fund_policy_year` 补整型守护，消除字符串年份（如 `"2026"`）引发未捕获 `TypeError` 的崩溃，统一退出码 `2`。
- **P0-2**：`scripts/audit_rules.py` 补齐《劳动合同法》第 42 条第 4 项“孕期不得解除”及禁止克扣/拖欠/拒绝享受或缴纳生育津贴/生育保险/产假等法定保护豁免（`0` 误报），同时补齐条件式婚育解除/保持未婚未育/禁止休产假捕获。
- **P1**：`SKILL.md` 统一采用标准 agentskills.io/NVIDIA frontmatter（95 行纯 LF）、Step 3 默认 `--format markdown` 降上下文冗余并明令禁止删改 `markdown_table`；`work_charge_exempt` 逗号分句隔离；工时规则补 `拒绝/无` 与班车/食堂非工时豁免；离职预告期与扣薪变体补全；`REG_CERTIFICATE_ORIGINAL_DELAYED_RETURN` 扩展至 `offer`/`tripartite`。
- **P2**：`lookup_housing_fund_cap` 排除“非北京地区/不含上海”否定地名；`audit_rules.py` 与 `compare_offers.py` 表格转义统一先转 `\` 再转 `|`；全部历史看板文件标准化为纯 LF。

---

## 6. 历史基线归档（v2.10.3 七维盲测 & v2.10.4 多模型审查记录，仅供对照）

- **v2.10.3 修复前两层七维跨模型盲测（2026-12-24）**：20/20 路成功（Claude × DeepSeek 与 OpenCode × Qwen，5 组独立样本）；脱敏原始记录、评分 JSON、Markdown 报告与离线 HTML 看板均原样归档于 `evals/blind_eval/` 及提交包看板目录。
- **v2.10.4 多 Agent CLI × 多模型定向对抗审查（2026-12-24）**：Claude CLI、OMP CLI 与 OpenCode 暴露的 24 组婚育对抗、diff 一致行折叠、官方公积金年度上限与 Expat 单遍建树均已固化为 `evals/test_scripts.py` 永久回归。
