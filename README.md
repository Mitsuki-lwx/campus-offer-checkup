<div align="center">

<img src="assets/social-preview.png" alt="campus-offer-checkup banner" width="100%" />

# 应届生签约体检 · `campus-offer-checkup`

**聚焦中国应届生校招签约“最后一公里”的开源 Agent Skill**  
*Thin Prompt (95 lines) + Thick Deterministic Python Scripts · 零联网纯标准库核验 · 防幻觉校招风控与 Offer 决策引擎*

[![CI](https://github.com/Mitsuki-lwx/campus-offer-checkup/actions/workflows/ci.yml/badge.svg)](https://github.com/Mitsuki-lwx/campus-offer-checkup/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/tests-181%2F181%20passing-10b981.svg)](evals/test_scripts.py)
[![Python](https://img.shields.io/badge/python-3.9%2B%20%28zero--dep%20core%29-3b82f6.svg)](requirements.txt)
[![SkillEvaluator](https://img.shields.io/badge/NVIDIA%20SkillEvaluator-87.2%20%28Grade%20B%29-76b900.svg)](evals/verification_evidence.md)
[![Security](https://img.shields.io/badge/security-Bandit%200%20%7C%200%20CVE%20%7C%20Offline-0f766e.svg)](SECURITY.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b.svg)](LICENSE)

**简体中文** · [English](README_EN.md) · [效果演示集](examples/DEMO_SHOWCASE.md) · [评测实录](evals/verification_evidence.md) · [更新日志](CHANGELOG.md)

</div>

> **合规声明**：本 Skill 所有输出仅作为校招签约风险提示与待遇核算参考，**不构成正式法律意见**；复杂劳动争议请咨询学校就业指导中心或专业律师。

---

## 为什么做这个 Skill？（不是“5000 字 Prompt 套壳”）

通用大模型审校招合同时有三大硬伤：**算钱靠心算容易漂移、把未写明的字段静默当 0 或自行脑补、用社招/企业法务模板乱套实习协议和三方协议**。

`campus-offer-checkup` 采用 **Thin Prompt, Thick Scripts（薄提示词 + 厚确定性脚本）** 与 **Progressive Disclosure（三层渐进式披露）** 架构：大模型专注理解语义与抽取结构化 JSON，所有合规规则计算、多文件六态比对与双口径薪资核算全部由 **100% 纯 Python 标准库脚本** 确定性完成。

<p align="center">
  <img src="assets/architecture.png" alt="campus-offer-checkup architecture" width="100%" />
</p>

### 四大工作模式

| 模式 | 适用场景 | 核心价值 |
| :--- | :--- | :--- |
| **`QUICK_QA`** | 单纯问法条或校招规则（如“3 年合同试用期 6 个月合法吗”） | 免跑脚本，按需查白名单法条直答，省 Token |
| **`SINGLE_AUDIT`** | 体检单份 Offer、三方及补充协议、正式劳动合同或实习协议 | **四类文件严格隔离规则**（绝不用劳动法误伤实习协议）；拆分「法律合规 / 财务履约 / 职业权益」三类风险，附 `[P#]` 原文定位与发给 HR 的礼貌话术 |
| **`CROSS_DIFF`** | 拿 Offer + HR 微信/口头承诺，核对最终发来的三方/劳动合同 | **六态防缩水比对**（`缩水 / 遗漏 / 模糊化 / 待核实 / 一致 / 优于承诺`），自动揪出“月薪总额不变但暗拆成低底薪 + 高绩效”、签字费/考研免责未入合同等暗坑 |
| **`MULTI_COMPARE`** | 2 份及以上校招 Offer 纠结怎么选 | **双口径防画饼算账**：同时给出「首年实际保底（扣试用期折损 + 区分条件性签字费）」与「次年稳态可持续收入 & 等效时薪」；公积金**只叠公司侧单边净增值**（不与税前工资重复计算）；缺核心项自动标 `待确认` 且排除出综合排名防排序反转 |

---

## 30 秒快速安装

遵循开放的 `agentskills.io` 规范（`SKILL.md` 仅 95 行纯 LF，零厂商锁定），已实测兼容 **Claude Code / Cursor / Codex / Antigravity / OpenCode / OpenClaw / 腾讯 WorkBuddy / 中国电信 TeleAgent**：

### 方式 1：一行 CLI 安装（推荐 · 支持 Claude Code / Cursor / Codex / Antigravity / OpenCode）

```bash
npx skills add Mitsuki-lwx/campus-offer-checkup
```

### 方式 2：客户端图形化导入（TeleAgent 桌面端 / WorkBuddy 等）

1. 前往本仓库 [Releases](https://github.com/Mitsuki-lwx/campus-offer-checkup/releases) 下载纯净 10 文件安装包 **`campus-offer-checkup.zip`**（仅含运行时必需文件，不含测试集与缓存）。
2. 在 **中国电信 TeleAgent 桌面端（v3.0+）** 或其他支持 `.zip` 导入的智能体客户端中直接导入即可生效（已在 TeleAgent `v3.3.0` 实机导入验证零报错）。

### 方式 3：手动挂载到任意宿主技能目录

```bash
git clone https://github.com/Mitsuki-lwx/campus-offer-checkup.git
# 按所用宿主复制到对应技能目录即可（示例）：
# Claude Code : cp -r campus-offer-checkup ~/.claude/skills/
# WorkBuddy   : cp -r campus-offer-checkup ~/.codebuddy/skills/
# Cursor      : cp -r campus-offer-checkup .cursor/skills/
```

> **零依赖运行说明**：核心文档解析（Word `.docx` / `.txt` / `.md` / `--stdin`）与全部合规审查、比对、核算脚本均为 **100% Python 3.9+ 纯标准库零依赖**。仅解析本地 PDF 时可选安装 `pip install -r requirements.txt`（单包 `pypdf==7.4.2`，0 CVE）。

---

## 真实效果演示：为什么纸面 39 万不一定比 22 万香？

以下是内置 [Case 2 样本](examples/case2_multi_offers/) 经 `scripts/compare_offers.py` 确定性核算的真实结果——剥离“画大饼浮动年终”与“试用期 6 个月打 8 折折损”后，结论一目了然：

<p align="center">
  <img src="assets/demo-offer-compare.png" alt="Multi-Offer Comparison Showcase" width="100%" />
</p>

| 核算维度 | 极光互联（大厂·杭州） | 华信数科研究院（央国企·广州） | 云帆智算（中厂·深圳） |
| :--- | :---: | :---: | :---: |
| 纸面预期总包（税前，含浮动与签字费） | 390,000 元 | 220,000 元 | 288,000 元（*） |
| 试用期首年现金折损 | -26,400 元 | 0 元（无折损） | -19,200 元 |
| 一次性签字费（仅首年） | 20,000 元 | 0 元 | 0 元 |
| **首年实际保底现金（税前）** | **275,600 元** | **220,000 元** | **172,800 元**（*） |
| **次年稳态保底年现金（不含签字费）** | **282,000 元** | **220,000 元** | **192,000 元**（*） |
| 公积金公司侧年净增值（免税） | 31,680 元（12.0%） | 20,160 元（12.0%） | **待确认** |
| 公积金双边年入账参考（个人+公司） | 63,360 元 | 40,320 元 | **待确认** |
| **次年稳态综合保底价值（现金+公司侧公积金）** | **313,680 元** | **240,160 元** | 待确认（仅现金下限 192,000 元） |
| 估算周工时 | 52 小时/周 | 40 小时/周 | 55 小时/周 |
| **稳态保底等效时薪** | **120.65 元/小时** | **120.08 元/小时** | 待确认（仅现金下限 69.82 元/小时） |

> **口径透明**：税前保底现金仅叠加**公司侧公积金单边净增值**（不重复计入已含在税前工资里的个人侧份额，未折算个税与五险个人扣款）；含底薪拆绩效时同步单列**严格书面底薪保底**（如云帆首年严格底薪保底仅 `86,400` 元、次年稳态 `96,000` 元）；依现行《住房公积金管理条例》第十七条首年按 11 个月、次年稳态按 12 个月核算；等效时薪按 50 周/年折算；核心字段缺失的 Offer 排除出综合排名防排序反转。
>
> 更多演示（Offer + HR 微信 vs 正式合同六态比对、沪京真实司法判例、牛客/小红书三方补充协议、人社部千字标准文本零误报对照）见 [examples/DEMO_SHOWCASE.md](examples/DEMO_SHOWCASE.md)。

---

## 安全与隐私自证（为什么可以放心安装）

面对近期开源 Agent Skill 社区对恶意脚本和供应链投毒的担忧，本项目从设计第一天就坚持**最小权限 + 可审计透明**：

- **零网络请求 & 零外部进程**：4 个核心脚本中**没有任何 `http://`/`https://` URL、网络库调用或 `subprocess` 调用**（由单测强制门禁校验）。
- **静态安全与漏洞双零**：**Bandit `0` 安全告警**、**`pip-audit` `0` CVE**、**PII `0` 泄露**；`.docx` 解析采用纯标准库 Expat 单遍安全建树，内置防伪造头 ZIP 炸弹与防 XXE/DTD 实体扩展防护。
- **如实告知本地掩码边界**：通过 `scripts/extract_text.py --input <本地文件>` 提取文件时，脚本会在文本进入大模型前自动对 18 位/16–19 位/11 位长数字编号与邮箱做本地星号掩码（**不自动掩码姓名、住址或手写签名**）；若直接在对话框粘贴合同全文，文本已先进入对话上下文，建议粘贴前手动抹去个人敏感标识。详见 [SECURITY.md](SECURITY.md)。

---

## 权威评测与跨宿主实测数据

本项目坚持**区分当前版本实测与历史基线、如实保留失分项**，不把小样本指标夸大为通用准确率：

| 评测框架 / 宿主运行时 | 版本 | 关键实测结果 | 详细实录 |
| :--- | :---: | :--- | :--- |
| **三套 Python 运行时全量单测** | `v2.10.5` | Host `3.12.6` / TeleAgent 零依赖 `3.12.13` / WorkBuddy `3.13.14` 全量 **`181 / 181 PASS`**（本机实测约 2.2 秒） | [verification_evidence.md](evals/verification_evidence.md) |
| **NVIDIA SkillEvaluator `v1.5.0`** | `v2.10.5` | **`87.2 / 100` (Grade B)** · `Correctness 80 / Discoverability 95 / Reliability 85 / Efficiency 95` · **`7 / 7`** 宿主加载通过 · `0` 非标字段告警 | [verification_evidence.md](evals/verification_evidence.md) |
| **Promptfoo `v0.126.0` (DashScope)** | `v2.10.5` | **触发集**（20 题自建校招正负样本集回归调优）：`qwen-plus` & `qwen-max` **`40 / 40 (100%)`**；**4 组端到端对抗 + 提示词注入**：裸跑 `28/44 (63.6%)` → 加载 Skill 两轮 `36/44 (81.8%)` & `38/44 (86.4%)`（**均值 `+20.5%`**） | [verification_evidence.md](evals/verification_evidence.md) |
| **中国电信 TeleAgent 桌面端 `v3.3.0`** | `v2.10.5` | 统一标准 10 文件 `.zip` **实机导入零报错** + 内置白板 Python `3.12.13` **`181/181 PASS`** | [verification_evidence.md](evals/verification_evidence.md) |
| **跨模型两层七维盲测（历史基线）** | `v2.10.3` | Claude Code × DeepSeek & OpenCode × Qwen 5 组盲测（法律引用/高危召回/数值精确匹配显著提升，亦完整披露耗时与稳定性权衡） | [baseline_report.md](evals/baseline_report.md) |

> **最新法条与政策时效（核验日期 `2026-12-25`）**：覆盖《劳动合同法》及《实施条例》第 15 条“或者”口径、**2025 年《最高法劳动争议司法解释（二）》第 12 条**（特殊待遇/落户服务期酌定赔偿与第 38 条过错例外）与 **第 13 条**（严格解耦竞业补偿与岗位实际保密接触要件）、《民法典》第 469/585 条，以及现行 **《住房公积金管理条例》第十七条**（含 2026 年 9 月 20 日施行的国务院令第 844 号修订要点与 2026 年度京/沪/穗官方公积金上限）。

---

## 本地一键复现与 CLI 体验

```bash
# 1. 运行全量确定性单元测试（无需 pip 安装任何第三方包，本机实测约 2.2 秒）
python -B -m unittest evals/test_scripts.py -v

# 2. 体验文档提取 + 本地长数字/邮箱掩码 + [P#] 段落定位
python -B scripts/extract_text.py --input examples/case1_offer_vs_contract/contract_a_tech.md

# 3. 查看三大核心脚本完整参数帮助
python -B scripts/extract_text.py --help
python -B scripts/audit_rules.py --help
python -B scripts/compare_offers.py --help
```

---

## 仓库目录结构

```text
campus-offer-checkup/
├── SKILL.md                    # [Layer 1+2] 95 行精简触发元数据 + 跨平台主控工作流
├── LICENSE                     # MIT 开源许可证
├── requirements.txt            # 仅 PDF 解析可选依赖 pypdf==7.4.2；DOCX 与审计/核算零依赖
├── references/                 # [Layer 3] 按需加载的白名单法条库与统一抽取 Schema
│   ├── doc_schema.json         # 单一事实源结构化 Schema（含防双算与枚举约束）
│   ├── labor_law_campus.md     # 校招劳动法与 2025 司法解释（二）/ 2026 公积金条例速查
│   └── tripartite_traps.md     # 三方补充协议、拆薪、签字费、实习协议坑点与 HR 话术
├── scripts/                    # [Layer 3] 100% 纯标准库确定性引擎（零网络、零 subprocess）
│   ├── schema_validator.py     # 动态强类型校验 + 2026 京/沪/穗官方公积金上限查询
│   ├── extract_text.py         # PDF/DOCX(Expat单遍防炸弹)/TXT/MD/--stdin 提取与本地掩码
│   ├── audit_rules.py          # 四类文件隔离合规初筛 + 三层覆盖度门禁 + 语义复核待办
│   └── compare_offers.py       # --mode diff 六态防缩水比对 / --mode compare 双口径核算
├── examples/                   # 虚构核心样例 + 官方示范文本/判例/社区压测集 + 效果演示
├── evals/                      # 181 项单元测试、20 题触发集、Promptfoo/SkillEvaluator 实录
├── assets/                     # README 视觉图与 GitHub Social Preview
└── .github/                    # 跨平台 CI、Tag 自动发版构建 10 文件纯净包、社区 Issue 模板
```

---

## 参与贡献（欢迎应届生与开发者一起完善！）

校招政策与各地公积金上限每年动态更新，非常欢迎提交 Issue 或 PR（详见 [CONTRIBUTING.md](CONTRIBUTING.md)）：

- 🏙️ **[提交新城市官方公积金缴存上限](https://github.com/Mitsuki-lwx/campus-offer-checkup/issues/new?template=new_city_cap.yml)**（附市公积金中心官网公告链接即可合入）
- 🚩 **[反馈新型校招合同 / 三方补充协议坑点](https://github.com/Mitsuki-lwx/campus-offer-checkup/issues/new?template=new_trap_clause.yml)**（脱敏后沉淀为回归用例）
- 🐛 **[报告 Bug 或误报/漏报条款](https://github.com/Mitsuki-lwx/campus-offer-checkup/issues/new?template=bug_report.yml)**

---

## 致谢与起源

本项目起源于中国电信 AI 智能体创意竞赛的校招签约风控实践，现已完整重构为开放、零厂商绑定的 MIT 开源项目。如果这个 Skill 帮你避过了一次签约坑、或者帮你在两个 Offer 间算清了账，欢迎点一个 **Star ⭐** 支持并分享给正在秋招/春招的同学！
