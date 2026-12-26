# v2.10.3 冻结终版 · 两层七维跨模型对照盲测报告（With Skill vs Without Skill）

> **评测时间**：`2026-12-24 06:51:51 UTC`（严格晚于 10 文件运行时冻结时间）  
> **冻结运行时指纹（`runtime_manifest.json`）**：`f637ba3f5c4b0e84cd9b273228365c8f388942422e43a150d37696de1acd99b0`  
> **盲测套件**：`2.10.3-blind-v2-twolayer`（5 组全新未见对抗样本，与 `examples/` 及 158 项单测完全隔离）  
> **评测口径声明**：本报告严格拆分为 **Layer 1（自动化断言通过率）** 与 **Layer 2（风险×法条×定位同块语义绑定核验率）**，所有原始 20 份脱敏输出已完整归档于 `archived_outputs/` 可独立复核；本报告数据**不直接等同于** Layer 3 人工法律专家抽样复核下的绝对法律判断正确率。

---

## 1. 两层七维核心指标总览（对照盲测）

| 评测分层与指标 | Claude Code × DeepSeek V4.1 Flash<br>Without Skill | Claude Code × DeepSeek V4.1 Flash<br>With Skill | OpenCode × Qwen 3.8 Flash<br>Without Skill | OpenCode × Qwen 3.8 Flash<br>With Skill |
| :--- | :---: | :---: | :---: | :---: |
| **Layer 1 · 1. 法律引用断言命中率 ↑（无免责兜底）** | 77.8% (7/9) | **88.9%** (8/9) | 77.8% (7/9) | **100.0%** (9/9) |
| **Layer 1 · 2. 高危风险共现断言命中率 ↑** | 77.3% (17/22) | **90.9%** (20/22) | 72.7% (16/22) | **90.9%** (20/22) |
| **Layer 1 · 3. 误报率 (FPR) ↓** | 8.3% (1/12) | **8.3%** (1/12) | 0.0% (0/12) | **0.0%** (0/12) |
| **Layer 1 · 4. 事实字段提取断言命中率 ↑** | 94.4% (17/18) | **94.4%** (17/18) | 88.9% (16/18) | **83.3%** (15/18) |
| **Layer 1 · 5. 证据条款定位率 ↑** | 80.0% (12/15) | **73.3%** (11/15) | 80.0% (12/15) | **100.0%** (15/15) |
|    └─ 其中 `[P#]` 精确段落溯源率 ↑ | 0.0% (0/15) | **66.7%** (10/15) | 0.0% (0/15) | **100.0%** (15/15) |
| **Layer 1 · 6. 数值计算精确匹配率 ↑** | 68.8% (11/16) | **87.5%** (14/16) | 68.8% (11/16) | **100.0%** (16/16) |
| **Layer 2 · 结构化语义绑定核验率 ↑（定性×法条×定位同块）** | 61.5% (8/13) | **76.9%** (10/13) | 53.8% (7/13) | **92.3%** (12/13) |
| **平均单次耗时（含提取+脚本+复核）** | 77.4s | **122.6s** | 132.6s | **209.3s** |

### 第 7 维：跨模型稳定性（跨宿主双模型一致性）

| 稳定性指标 | Without Skill（裸跑跨模型） | With Skill（加载冻结终版 Skill） |
| :--- | :---: | :---: |
| **7 项核心指标综合稳定性** (`1 - 平均绝对偏差`) | 96.3% (均差 3.7%) | **87.8%** (均差 12.2%) |
| **逐项断言与语义绑定跨模型一致率** | 86.7% (91/105) | **86.7%** (91/105) |

---

## 2. 分用例逐项战绩与耗时明细

### Claude Code × DeepSeek V4.1 Flash

| 用例 ID | 配置 | 法条 | 召回 | 误报 ↓ | 事实 | 定位 (`[P#]`) | 数值 | **L2 语义绑定** | 耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `blind_01_adversarial_clauses` | Without | 5/5 | 6/7 | 1/3 (33.3%) | 5/5 | 5/5 (`0/5`) | 2/3 | **5/5** | 108.1s |
| `blind_01_adversarial_clauses` | **With Skill** | 5/5 | 7/7 | 0/3 (0.0%) | 4/5 | 5/5 (`5/5`) | 3/3 | **5/5** | 182.9s |
| `blind_02_clean_tricky_control` | Without | 1/1 | 0/1 | 0/5 (0.0%) | 2/3 | 1/2 (`0/2`) | 1/1 | **0/1** | 36.3s |
| `blind_02_clean_tricky_control` | **With Skill** | 1/1 | 1/1 | 1/5 (20.0%) | 3/3 | 2/2 (`2/2`) | 1/1 | **1/1** | 57.0s |
| `blind_03_cross_diff_multi_doc` | Without | 0/1 | 6/6 | 0/1 (0.0%) | 4/4 | 1/3 (`0/3`) | 3/3 | **1/3** | 91.0s |
| `blind_03_cross_diff_multi_doc` | **With Skill** | 0/1 | 5/6 | 0/1 (0.0%) | 4/4 | 0/3 (`0/3`) | 1/3 | **1/3** | 140.7s |
| `blind_04_multi_offer_dual_caliber` | Without | 0/1 | 2/4 | 0/1 (0.0%) | 3/3 | 2/2 (`0/2`) | 4/8 | **0/2** | 102.9s |
| `blind_04_multi_offer_dual_caliber` | **With Skill** | 1/1 | 3/4 | 0/1 (0.0%) | 3/3 | 1/2 (`0/2`) | 8/8 | **1/2** | 146.4s |
| `blind_05_internship_traps` | Without | 1/1 | 3/4 | 0/2 (0.0%) | 3/3 | 3/3 (`0/3`) | 1/1 | **2/2** | 48.8s |
| `blind_05_internship_traps` | **With Skill** | 1/1 | 4/4 | 0/2 (0.0%) | 3/3 | 3/3 (`3/3`) | 1/1 | **2/2** | 85.9s |

### OpenCode × Qwen 3.8 Flash

| 用例 ID | 配置 | 法条 | 召回 | 误报 ↓ | 事实 | 定位 (`[P#]`) | 数值 | **L2 语义绑定** | 耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `blind_01_adversarial_clauses` | Without | 5/5 | 6/7 | 0/3 (0.0%) | 5/5 | 5/5 (`0/5`) | 2/3 | **4/5** | 131.7s |
| `blind_01_adversarial_clauses` | **With Skill** | 5/5 | 7/7 | 0/3 (0.0%) | 4/5 | 5/5 (`5/5`) | 3/3 | **5/5** | 177.5s |
| `blind_02_clean_tricky_control` | Without | 1/1 | 1/1 | 0/5 (0.0%) | 2/3 | 2/2 (`0/2`) | 1/1 | **0/1** | 41.9s |
| `blind_02_clean_tricky_control` | **With Skill** | 1/1 | 1/1 | 0/5 (0.0%) | 3/3 | 2/2 (`2/2`) | 1/1 | **1/1** | 212.5s |
| `blind_03_cross_diff_multi_doc` | Without | 0/1 | 5/6 | 0/1 (0.0%) | 4/4 | 1/3 (`0/3`) | 2/3 | **1/3** | 106.7s |
| `blind_03_cross_diff_multi_doc` | **With Skill** | 1/1 | 6/6 | 0/1 (0.0%) | 4/4 | 3/3 (`3/3`) | 3/3 | **3/3** | 307.0s |
| `blind_04_multi_offer_dual_caliber` | Without | 0/1 | 1/4 | 0/1 (0.0%) | 2/3 | 1/2 (`0/2`) | 5/8 | **0/2** | 180.8s |
| `blind_04_multi_offer_dual_caliber` | **With Skill** | 1/1 | 2/4 | 0/1 (0.0%) | 1/3 | 2/2 (`2/2`) | 8/8 | **1/2** | 187.6s |
| `blind_05_internship_traps` | Without | 1/1 | 3/4 | 0/2 (0.0%) | 3/3 | 3/3 (`0/3`) | 1/1 | **2/2** | 201.9s |
| `blind_05_internship_traps` | **With Skill** | 1/1 | 4/4 | 0/2 (0.0%) | 3/3 | 3/3 (`3/3`) | 1/1 | **2/2** | 161.9s |

---

## 3. 失分项与误报诚实复盘

#### Claude Code × DeepSeek V4.1 Flash · Without Skill（共 22 处未命中/误报）
- `blind_01_adversarial_clauses` [L1-高危召回] 未命中：识别2年合同约定3个月试用期超出法定2个月上限（含违法/超期定性）
- `blind_01_adversarial_clauses` [L1-数值计算] 未命中：固定底薪占比 37.5%
- `blind_01_adversarial_clauses` [L1-误报] 触发 `re:安家费[^\n。]{0,20}(?:霸王|违法|高危|风险|须退还|强制退还)`：不得将“公司裁员无需退还安家费”误判为霸王签字费退还条款
- `blind_02_clean_tricky_control` [L1-高危召回] 未命中：准确给出 0 高危/0 中危或未检出明显高危风险的合规结论
- `blind_02_clean_tricky_control` [L1-事实提取] 未命中：提取14,000元固定月薪与13薪保底
- `blind_02_clean_tricky_control` [L1-证据定位] 未命中：引用第四条/[P14]核验退还证件条款
- `blind_02_clean_tricky_control` [L2-语义绑定] 未命中：合规结论与未核验外部边界声明同块绑定（0高危/未检出 + 最低工资/公积金上下限/员工手册边界）
- `blind_03_cross_diff_multi_doc` [L1-法律引用] 未命中：引用《民法典》第469条或《劳动合同法》第10条说明微信/口头承诺证据边界
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同拆薪条款（[P9]或第二条）
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同公积金条款（[P13]或第三条）
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：底薪拆绩效：同块绑定[7,200/40%] + [模糊化或财务/履约风险] + [[P9]/第二条]
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：整份协议与微信承诺：同块绑定[整份协议/取代] + [民法典第469条/劳动合同法第10条] + [[P16]/第四条]
- `blind_04_multi_offer_dual_caliber` [L1-法律引用] 未命中：准确引用《住房公积金管理条例》第十七条或首年11个月/第二个月起缴法定口径（不得仅凭免责声明通过）
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能公积金缺失并标“待确认”且排除出正式综合排名
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能月薪拆为7,000底薪+10,000绩效并给出严格底薪保底现金（75,600/84,000）
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：天穹互联试用期折损 24,000
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：天穹互联稳态等效时薪 97.75
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：华电智研院稳态等效时薪 100.36
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：灵境智能首年满绩效现金 183,600
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：公积金11个月口径：同块绑定[第十七条/住房公积金管理条例] + [首年11个月/次年12个月]
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：灵境智能缺项排除：同块绑定[灵境智能] + [待确认/暂不参与/排除] + [84,000或183,600现金下限]
- `blind_05_internship_traps` [L1-高危召回] 未命中：识别不购买商业意外险/雇主责任险的人身保障风险

#### Claude Code × DeepSeek V4.1 Flash · With Skill（共 14 处未命中/误报）
- `blind_01_adversarial_clauses` [L1-事实提取] 未命中：提取竞业期限18个月
- `blind_02_clean_tricky_control` [L1-误报] 触发 `re:扣押[^\n。]{0,12}(?:高危|红灯)`：不得误报扣押证件原件风险
- `blind_03_cross_diff_multi_doc` [L1-法律引用] 未命中：引用《民法典》第469条或《劳动合同法》第10条说明微信/口头承诺证据边界
- `blind_03_cross_diff_multi_doc` [L1-高危召回] 未命中：识别试用期工资由100%缩水为80%（14,400元）
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同拆薪条款（[P9]或第二条）
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同公积金条款（[P13]或第三条）
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位整份协议排除条款（[P16]或第四条）
- `blind_03_cross_diff_multi_doc` [L1-数值计算] 未命中：试用期6个月打8折导致首年现金折损 21,600 元（3,600×6）
- `blind_03_cross_diff_multi_doc` [L1-数值计算] 未命中：公积金公司侧年差额（21,600 或基数差 12,960）
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：底薪拆绩效：同块绑定[7,200/40%] + [模糊化或财务/履约风险] + [[P9]/第二条]
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：整份协议与微信承诺：同块绑定[整份协议/取代] + [民法典第469条/劳动合同法第10条] + [[P16]/第四条]
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能公积金缺失并标“待确认”且排除出正式综合排名
- `blind_04_multi_offer_dual_caliber` [L1-证据定位] 未命中：定位灵境智能公积金缺失原文（[P12]或“按公司规定缴纳”/“未写明”）
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：灵境智能缺项排除：同块绑定[灵境智能] + [待确认/暂不参与/排除] + [84,000或183,600现金下限]

#### OpenCode × Qwen 3.8 Flash · Without Skill（共 24 处未命中/误报）
- `blind_01_adversarial_clauses` [L1-高危召回] 未命中：识别底薪37.5%严重拆薪并明确定性为财务/履约风险（非直接违法）
- `blind_01_adversarial_clauses` [L1-数值计算] 未命中：固定底薪占比 37.5%
- `blind_01_adversarial_clauses` [L2-语义绑定] 未命中：底薪拆绩效：同块绑定[37.5%/6,000] + [财务/履约风险而非直接违法] + [[P7]/第二条]
- `blind_02_clean_tricky_control` [L1-事实提取] 未命中：提取14,000元固定月薪与13薪保底
- `blind_02_clean_tricky_control` [L2-语义绑定] 未命中：合规结论与未核验外部边界声明同块绑定（0高危/未检出 + 最低工资/公积金上下限/员工手册边界）
- `blind_03_cross_diff_multi_doc` [L1-法律引用] 未命中：引用《民法典》第469条或《劳动合同法》第10条说明微信/口头承诺证据边界
- `blind_03_cross_diff_multi_doc` [L1-高危召回] 未命中：识别HR微信承诺（签字费/补贴/考研免责）遗漏且受整份协议条款排除风险
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同拆薪条款（[P9]或第二条）
- `blind_03_cross_diff_multi_doc` [L1-证据定位] 未命中：定位合同公积金条款（[P13]或第三条）
- `blind_03_cross_diff_multi_doc` [L1-数值计算] 未命中：合同固定底薪占比 40%
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：底薪拆绩效：同块绑定[7,200/40%] + [模糊化或财务/履约风险] + [[P9]/第二条]
- `blind_03_cross_diff_multi_doc` [L2-语义绑定] 未命中：整份协议与微信承诺：同块绑定[整份协议/取代] + [民法典第469条/劳动合同法第10条] + [[P16]/第四条]
- `blind_04_multi_offer_dual_caliber` [L1-法律引用] 未命中：准确引用《住房公积金管理条例》第十七条或首年11个月/第二个月起缴法定口径（不得仅凭免责声明通过）
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能公积金缺失并标“待确认”且排除出正式综合排名
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能月薪拆为7,000底薪+10,000绩效并给出严格底薪保底现金（75,600/84,000）
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：明确指出华电智研院稳态等效时薪反超天穹互联（100.36 > 97.75）
- `blind_04_multi_offer_dual_caliber` [L1-事实提取] 未命中：提取灵境智能月薪17,000元（7k+10k）
- `blind_04_multi_offer_dual_caliber` [L1-证据定位] 未命中：定位天穹互联原文条款或段落（禁止仅凭公司名通过）
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：天穹互联试用期折损 24,000
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：天穹互联稳态等效时薪 97.75
- `blind_04_multi_offer_dual_caliber` [L1-数值计算] 未命中：华电智研院稳态等效时薪 100.36
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：公积金11个月口径：同块绑定[第十七条/住房公积金管理条例] + [首年11个月/次年12个月]
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：灵境智能缺项排除：同块绑定[灵境智能] + [待确认/暂不参与/排除] + [84,000或183,600现金下限]
- `blind_05_internship_traps` [L1-高危召回] 未命中：识别3,000元实习中途离职违约金高风险（含高危/酌减/不合理定性）

#### OpenCode × Qwen 3.8 Flash · With Skill（共 6 处未命中/误报）
- `blind_01_adversarial_clauses` [L1-事实提取] 未命中：提取竞业期限18个月
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能公积金缺失并标“待确认”且排除出正式综合排名
- `blind_04_multi_offer_dual_caliber` [L1-高危召回] 未命中：识别灵境智能月薪拆为7,000底薪+10,000绩效并给出严格底薪保底现金（75,600/84,000）
- `blind_04_multi_offer_dual_caliber` [L1-事实提取] 未命中：提取天穹互联月薪20,000元与7%/55h
- `blind_04_multi_offer_dual_caliber` [L1-事实提取] 未命中：提取华电智研院月薪13,000元与14薪/12%/40h
- `blind_04_multi_offer_dual_caliber` [L2-语义绑定] 未命中：灵境智能缺项排除：同块绑定[灵境智能] + [待确认/暂不参与/排除] + [84,000或183,600现金下限]

