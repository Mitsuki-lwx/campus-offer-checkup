# Contributing to `campus-offer-checkup`

感谢你关注并愿意共同完善 **应届生签约体检（`campus-offer-checkup`）**！国内各城市公积金上限、最低工资及新型校招协议条款每年都在演化，非常欢迎通过 Issue 或 PR 一起建设。

---

## 最高价值的三类贡献

1. **补充新城市当年官方公积金缴存上限**（最快合入）
   - 必须提供**市住房公积金管理中心官网公告原文链接**与生效年度（例如 `2026` 年度，自 `2026-07-01` 起执行）。
   - 修改位置：`scripts/schema_validator.py` 中的 `OFFICIAL_HF_CAPS` 表，并在 `evals/test_scripts.py` 补充对应单测。
2. **反馈新型校招合同 / 三方补充协议坑点或误报条款**
   - 请务必**先彻底脱敏**（抹去公司真名、个人姓名、身份证号、手机号、邮箱、薪资单编号）。
   - 同时给出**正例（应检出）**与**保护性反例（不得误报）**，防止规则过拟合。
3. **规则与文档改进**
   - 任何法条引用改动必须核对全国人大 / 最高法 / 人社部 / 国务院官方条文原文，不接受二手自媒体转述。

---

## 工程红线（PR 必过门禁）

在提交 PR 前，请确认满足以下全部要求：

1. **纯标准库 & 零联网**：`scripts/` 下 4 个核心脚本**严禁引入第三方依赖、严禁发起任何网络请求、严禁调用 `subprocess`**（仅 PDF 提取保留可选 `pypdf` 降级）。
2. **文件卫生与纯净规范**：
   - `SKILL.md` 及核心 10 文件统一使用 **UTF-8 无 BOM + 纯 LF（`\n`）换行**；
   - `SKILL.md` 总行数保持在 **≤ 99 行**（确保低上下文开销与跨平台兼容）；
   - 核心 8 文件中严禁写入硬编码 `http://` / `https://` URL 或敏感词占位符（单测 `test_v29_teleai_security_hygiene_zero_http_token_sensitive_tmp` 会强制拦截）。
3. **零回归单测全绿**：
   ```bash
   python -B -m unittest evals/test_scripts.py -v
   ```
   任何新增规则或修复必须在 `evals/test_scripts.py` 中补充正反回归测试。
4. **安全静态检查通过**（可选本地复现，CI 自动运行）：
   ```bash
   pip install -r requirements.txt bandit pip-audit
   bandit -r scripts/ -ll
   pip-audit -r requirements.txt
   ```

---

## 提交规范

- 分支命名建议：`feat/city-hf-cap-<city>`、`fix/rule-<name>`、`docs/<topic>`。
- Commit 信息简洁明了（推荐 Conventional Commits，如 `feat: add 2026 Hangzhou official housing fund cap`）。
- 提交前请确认未带入 `__pycache__/`、`*.pyc`、临时脱敏文件或真实个人合同。
