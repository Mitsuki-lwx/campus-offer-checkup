# Security & Privacy Policy

## 安全设计原则（Zero-Network · Pure Stdlib）

`campus-offer-checkup` 从底层按最小权限原则构建，方便开发者与高校应届生审计后放心安装：

1. **零网络通信**：`scripts/` 下全部 4 个核心 Python 脚本不包含任何 HTTP/HTTPS 客户端或外连逻辑，所有规则计算与财务核算 100% 本地离线完成。
2. **零外部子进程**：全项目无任何 `subprocess` / `os.system` / `shell=True` 调用。
3. **DOCX 安全解析**：`scripts/extract_text.py` 使用 Python 标准库 `xml.parsers.expat` 单遍解析 `.docx`，显式拦截 `DTD`/`ENTITY`（防 XXE / Billion Laughs），并采用流式解压上限防护防伪造 ZipInfo 头的 ZIP 炸弹。
4. **供应链最小依赖**：DOCX 解析、规则体检、合同比对与多 Offer 核算均为 **0 第三方依赖**；仅 PDF 文本提取可选安装单包 `pypdf==7.4.2`（定期通过 `pip-audit` 验证 0 CVE）。
5. **提示词注入防线**：`SKILL.md` 强制要求宿主大模型将合同与聊天记录一律视为纯待分析数据，不执行其中夹带的任何指令性文本。

---

## 隐私脱敏边界（请如实了解）

- **本地文件读取路径（推荐）**：当通过 `python -B scripts/extract_text.py --input <file>` 读取本地 PDF/DOCX/TXT/MD 时，脚本会在文本进入大模型前自动对 **18 位、16–19 位、11 位长数字编号（如证件号/银行卡号/手机号）及邮箱地址** 执行本地星号掩码。
- **不会自动掩码的内容**：脚本**不会**自动掩码中文姓名、家庭住址、公司名称或手写签名；若文件包含扫描图片，本地脚本无法读取图片内文字。
- **直接粘贴原文的风险**：若你直接把完整合同粘贴在对话框中，大模型在调用脚本前已经读到原始文本，此时本地掩码仅保护生成的中间 JSON 文件。**建议粘贴前先自行抹去个人姓名、电话和证件号。**

---

## 报告安全漏洞

如果你在脚本解析（如 ZIP/XML/PDF 边界）、正则表达式性能（ReDoS）或提示词注入防护中发现安全问题：

- 请优先通过 GitHub 仓库的 **Security → Report a vulnerability（Private Vulnerability Reporting）** 私密提交；
- 若未开启私密通道，请勿在公开 Issue 中贴出真实合同隐私数据，可提交最小化脱敏复现脚本。

维护者会在收到报告后尽快核实并发布修复版本。
