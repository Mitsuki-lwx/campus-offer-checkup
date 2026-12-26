#!/usr/bin/env python3
"""签约文件结构化段落提取脚本（跨平台、零依赖 DOCX 兜底、PDF 多引擎降级）。

支持输入格式：PDF (.pdf，保留页码)、Word (.docx，严格保持正文与表格原始顺序)、纯文本 (.txt / .md)、--stdin 标准输入。
核心特性：
  1. 为每个非空自然段分配编号 [P1], [P2]...（PDF 同步记录原始 page 页码）。
  2. 默认对长串个人数字编号与邮箱做本地星号掩码（可通过 --no-redact 关闭）。
  3. 自动检测无文字层的扫描版 PDF，返回退出码 3 与清晰中文指引。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from xml.parsers import expat as _xml_expat
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from schema_validator import configure_utf8_stdio

# 本地展示掩码模式：将超长数字串与邮箱局部替换为星号，降低中间临时文件暴露风险
# 18 位规则与 11/16-19 位纯数字规则分离，防止非 18 位号段贪婪吞入尾随 x/X；邮箱用 ASCII 边界兼容中文紧邻场景
_ID18_SEQ = re.compile(r"(?<!\d)(\d{17}[\dXx])(?![\dA-Za-z])")
_NUM_SEQ = re.compile(r"(?<!\d)(\d{11,19})(?!\d)")
_EMAIL_SEQ = re.compile(
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]+\.[A-Za-z]{2,})"
)

MIN_PDF_CHARS = 50
MAX_INPUT_FILE_BYTES = 50 * 1024 * 1024        # 50 MB 单文件大小上限（防超大文件资源耗尽）
MAX_DOCX_PART_XML_BYTES = 20 * 1024 * 1024     # 20 MB 单个 DOCX XML 解压上限（防 ZIP 炸弹）
MAX_DOCX_TOTAL_XML_BYTES = 50 * 1024 * 1024    # 50 MB DOCX 总 XML 解压上限


def mask_long_identifiers(text: str) -> Tuple[str, Dict[str, int]]:
    """对常见长串编号与邮箱地址进行本地星号掩码，返回掩码后文本及计数。"""
    counts = {
        "masked_18": 0,
        "masked_16_19": 0,
        "masked_11": 0,
        "masked_email": 0,
    }

    def _mask_18(match: re.Match[str]) -> str:
        s = match.group(1)
        # 校验出生年月基本形态，避免 17 位纯数字号段尾随 x 被误吞为 18 位证件号
        if (
            s[6:8] in ("19", "20")
            and "01" <= s[10:12] <= "12"
            and "01" <= s[12:14] <= "31"
        ):
            counts["masked_18"] += 1
            return f"{s[:3]}{'*' * 11}{s[-4:]}"
        return s

    def _mask_num(match: re.Match[str]) -> str:
        s = match.group(1)
        if 16 <= len(s) <= 19:
            counts["masked_16_19"] += 1
            return f"{s[:4]}{'*' * (len(s) - 8)}{s[-4:]}"
        if len(s) == 11 and s[0] == "1" and s[1] in "3456789":
            counts["masked_11"] += 1
            return f"{s[:3]}****{s[-4:]}"
        return s

    def _mask_email(match: re.Match[str]) -> str:
        local, domain = match.group(1), match.group(2)
        counts["masked_email"] += 1
        return f"{local[0]}***@{domain}"

    result = _ID18_SEQ.sub(_mask_18, text)
    result = _NUM_SEQ.sub(_mask_num, result)
    result = _EMAIL_SEQ.sub(_mask_email, result)
    return result, counts


def split_to_paragraphs(raw_text: str) -> List[str]:
    """清洗 BOM 与多余空白并将文本切分为有意义的非空自然段。"""
    normalized = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: List[str] = []
    for line in normalized.split("\n"):
        cleaned = re.sub(r"[ \t]+", " ", line.lstrip("\ufeff")).strip()
        if cleaned:
            paragraphs.append(cleaned)
    return paragraphs


def _extract_pdf_pages_multi_backend(path: Path) -> Tuple[List[str], Optional[int]]:
    """按优先级自动尝试纯 Python PDF 后端，单后端解析异常时自动降级重试其余可用后端。"""
    backend_errors: List[str] = []

    def _try_pypdf() -> Tuple[List[str], int]:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [(p.extract_text() or "") for p in reader.pages], len(reader.pages)

    def _try_pypdf2() -> Tuple[List[str], int]:
        from PyPDF2 import PdfReader as LegacyPdfReader  # type: ignore

        reader = LegacyPdfReader(str(path))
        return [(p.extract_text() or "") for p in reader.pages], len(reader.pages)

    def _try_fitz() -> Tuple[List[str], int]:
        import fitz  # type: ignore

        with fitz.open(str(path)) as doc:
            pages = [page.get_text("text") or "" for page in doc]
            return pages, len(pages)

    def _try_pdfplumber() -> Tuple[List[str], int]:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            pages = [(p.extract_text() or "") for p in pdf.pages]
            return pages, len(pages)

    any_installed = False
    for name, loader in (
        ("pypdf", _try_pypdf),
        ("PyPDF2", _try_pypdf2),
        ("PyMuPDF", _try_fitz),
        ("pdfplumber", _try_pdfplumber),
    ):
        try:
            return loader()
        except ImportError:
            continue
        except Exception as exc:
            any_installed = True
            backend_errors.append(f"{name}: {exc}")

    if any_installed:
        raise RuntimeError(
            f"PDF 解析失败（已依次尝试全部可用后端均报错）：{'; '.join(backend_errors)}。"
            "文件可能损坏、加密或格式异常，请另存为可复制文本的 PDF/TXT 后重试，或通过宿主视觉能力读取后经 `--stdin` 传入。"
        )

    raise RuntimeError(
        "NO_PDF_LIBRARY: 当前沙箱环境未预装 PDF 解析库（已依次尝试 pypdf / PyPDF2 / PyMuPDF / pdfplumber）。"
        "请勿卡住，可任选以下方式继续：\n"
        "  1) 若宿主具备原生 PDF 读取/多模态视觉/OCR 能力，先用宿主能力读出原文，再通过 `extract_text.py --stdin` 做段落编号与本地掩码；\n"
        "  2) 若允许联网安装依赖，可执行 `pip install pypdf` 后重试；\n"
        "  3) 请用户直接粘贴合同文字。"
    )


def extract_from_pdf(path: Path) -> Tuple[List[Tuple[str, Optional[int]]], Optional[int]]:
    page_texts, page_count = _extract_pdf_pages_multi_backend(path)
    full_text = "\n".join(page_texts)
    effective_chars = len(re.sub(r"\s+", "", full_text))
    if (page_count is None or page_count > 0) and effective_chars < MIN_PDF_CHARS:
        pages_desc = f"共 {page_count} 页" if page_count is not None else "文档"
        raise ScannedPdfError(
            f"SCANNED_PDF_DETECTED: 检测到 '{path.name}' {pages_desc}，但可提取有效字符仅 {effective_chars} 个，"
            "疑似扫描件或纯图片 PDF。请改用以下任一方式：\n"
            "  1) 将文字保存为临时文本或通过 `--stdin` 管道解析；\n"
            "  2) 先通过 OCR 工具转换为可复制文本的 PDF/TXT；\n"
            "  3) 使用支持视觉理解的多模态模型直接读取页面内容。"
        )
    items: List[Tuple[str, Optional[int]]] = []
    for page_idx, ptext in enumerate(page_texts, start=1):
        for para in split_to_paragraphs(ptext):
            items.append((para, page_idx))
    return items, page_count


def _read_zip_member_bounded(
    zf: zipfile.ZipFile,
    part_name: str,
    max_part_bytes: int,
    remaining_total_bytes: int,
) -> bytes:
    """流式分块读取 ZIP 成员并按真实解压字节数硬限流，防止恶意伪造 ZIP 头 file_size 绕过解压炸弹防护。"""
    info = zf.getinfo(part_name)
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise RuntimeError(
            f"DOCX 内部文件 {part_name} 使用了不受支持的压缩算法（{info.compress_type}），已拒绝解压。"
        )
    if info.file_size > max_part_bytes:
        raise RuntimeError(
            f"DOCX 内部文件 {part_name} 声明解压体积超出安全上限（{info.file_size} > {max_part_bytes} 字节），已拒绝解压。"
        )
    if info.file_size > remaining_total_bytes:
        raise RuntimeError(
            f"DOCX 累计 XML 声明解压体积超出安全上限（超出剩余预算 {remaining_total_bytes} 字节），已拒绝解压。"
        )
    limit = min(max_part_bytes, remaining_total_bytes)
    chunks: List[bytes] = []
    total_read = 0
    chunk_size = 65536
    with zf.open(part_name, "r") as fp:
        while True:
            to_read = min(chunk_size, limit - total_read + 1)
            chunk = fp.read(to_read)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_part_bytes:
                raise RuntimeError(
                    f"DOCX 内部文件 {part_name} 实际解压体积超出安全上限（>{max_part_bytes} 字节），已中止解压。"
                )
            if total_read > remaining_total_bytes:
                raise RuntimeError(
                    f"DOCX 累计 XML 实际解压体积超出安全上限（>{MAX_DOCX_TOTAL_XML_BYTES} 字节），已中止解压。"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _parse_xml_safe(xml_bytes: bytes, source_label: str) -> ET.Element:
    """按 ECMA-376 §11.3 使用标准库 Expat 单遍安全建树，主动拒绝任意编码的 DOCTYPE/ENTITY 声明，零实体膨胀且不调用 ET.fromstring。"""

    def _reject_dtd(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError(
            f"DOCX 内部 XML（{source_label}）包含禁止的 DTD/实体声明（DOCTYPE/ENTITY），已出于安全原因拒绝解析。"
        )

    def _clark_name(raw_name: str) -> str:
        return f"{{{raw_name}" if "}" in raw_name else raw_name

    stack: List[ET.Element] = []
    roots: List[ET.Element] = []

    def _on_start(name: str, attrs: Dict[str, str]) -> None:
        norm_attrs = {_clark_name(k): v for k, v in attrs.items()} if attrs else {}
        elem = ET.Element(_clark_name(name), norm_attrs)
        if stack:
            stack[-1].append(elem)
        else:
            roots.append(elem)
        stack.append(elem)

    def _on_end(_name: str) -> None:
        if stack:
            stack.pop()

    def _on_data(data: str) -> None:
        if not stack:
            return
        cur = stack[-1]
        if len(cur) == 0:
            cur.text = (cur.text + data) if cur.text else data
        else:
            last = cur[-1]
            last.tail = (last.tail + data) if last.tail else data

    parser = _xml_expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = _reject_dtd
    parser.EntityDeclHandler = _reject_dtd
    parser.UnparsedEntityDeclHandler = _reject_dtd
    parser.ExternalEntityRefHandler = _reject_dtd
    parser.NotationDeclHandler = _reject_dtd
    parser.StartElementHandler = _on_start
    parser.EndElementHandler = _on_end
    parser.CharacterDataHandler = _on_data
    try:
        parser.Parse(xml_bytes, True)
    except _xml_expat.ExpatError as exc:
        msg = str(exc).lower()
        if "entity" in msg or "amplification" in msg or "doctype" in msg:
            raise RuntimeError(
                f"DOCX 内部 XML（{source_label}）触发实体/DTD 安全限制（{exc}），已拒绝解析。"
            ) from exc
        raise ET.ParseError(str(exc)) from exc
    if not roots:
        raise ET.ParseError(f"DOCX 内部 XML（{source_label}）为空文档。")
    return roots[0]


def _extract_docx_stdlib(path: Path) -> List[str]:
    """纯 Python 标准库零依赖解析 .docx（同时兼容 Transitional 与 Strict OOXML），按原始顺序提取正文、表格、内容控件(<w:sdt>)、软换行及页眉/页脚/脚注/尾注。"""
    extra_parts: List[Tuple[str, bytes]] = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            if "word/document.xml" not in names:
                raise RuntimeError(f"无效的 DOCX 文件（缺少 word/document.xml）：{path}")
            target_parts = ["word/document.xml"] + [
                part_name
                for part_name in sorted(names)
                if re.fullmatch(
                    r"word/(?:header\d+|footer\d+|footnotes|endnotes)\.xml", part_name
                )
            ]
            remaining_total = MAX_DOCX_TOTAL_XML_BYTES
            xml_bytes = _read_zip_member_bounded(
                zf, "word/document.xml", MAX_DOCX_PART_XML_BYTES, remaining_total
            )
            remaining_total -= len(xml_bytes)
            for part_name in target_parts[1:]:
                part_bytes = _read_zip_member_bounded(
                    zf, part_name, MAX_DOCX_PART_XML_BYTES, remaining_total
                )
                remaining_total -= len(part_bytes)
                extra_parts.append((part_name, part_bytes))
        root = _parse_xml_safe(xml_bytes, "word/document.xml")
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise RuntimeError(f"DOCX 文件损坏或 XML 格式无效（{path.name}）：{exc}") from exc

    def _local_tag(tag: str) -> str:
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    def _find_child(parent: ET.Element, name: str) -> Optional[ET.Element]:
        for sub in parent:
            if _local_tag(sub.tag) == name:
                return sub
        return None

    def _attr_local(elem: ET.Element, name: str) -> Optional[str]:
        for ak, av in elem.attrib.items():
            if _local_tag(ak) == name:
                return av
        return None

    body = _find_child(root, "body")
    if body is None:
        return []

    def _collect_inline(elem: ET.Element, buf: List[str], *, is_root_p: bool = False) -> None:
        lname = _local_tag(elem.tag)
        if lname in ("del", "moveFrom"):
            return
        if lname == "AlternateContent":
            choice = _find_child(elem, "Choice")
            target = choice if choice is not None else _find_child(elem, "Fallback")
            if target is not None:
                for sub in target:
                    _collect_inline(sub, buf)
            return
        if lname == "t" and elem.text:
            buf.append(elem.text)
            return
        if lname in ("br", "cr"):
            buf.append("\n")
            return
        if lname == "tab":
            buf.append(" ")
            return
        if lname == "p" and not is_root_p:
            if buf and buf[-1] != "\n":
                buf.append("\n")
            for sub in elem:
                _collect_inline(sub, buf)
            if buf and buf[-1] != "\n":
                buf.append("\n")
            return
        for sub in elem:
            _collect_inline(sub, buf)

    def _para_lines(p_elem: ET.Element) -> List[str]:
        buf: List[str] = []
        _collect_inline(p_elem, buf, is_root_p=True)
        raw = "".join(buf)
        result: List[str] = []
        for seg in raw.split("\n"):
            cleaned = re.sub(r"[ \t]+", " ", seg).strip()
            if cleaned:
                result.append(cleaned)
        return result

    def _extract_cell_blocks(container: ET.Element, cell_parts: List[str], nested_tables: List[ET.Element]) -> None:
        for ch in container:
            lname = _local_tag(ch.tag)
            if lname == "p":
                cell_parts.extend(_para_lines(ch))
            elif lname == "tbl":
                nested_tables.append(ch)
            elif lname == "sdt":
                sdt_content = _find_child(ch, "sdtContent")
                if sdt_content is not None:
                    _extract_cell_blocks(sdt_content, cell_parts, nested_tables)
            elif lname == "AlternateContent":
                choice = _find_child(ch, "Choice")
                target = choice if choice is not None else _find_child(ch, "Fallback")
                if target is not None:
                    _extract_cell_blocks(target, cell_parts, nested_tables)

    def _iter_table_rows(container: ET.Element) -> List[ET.Element]:
        rows: List[ET.Element] = []
        for ch in container:
            lname = _local_tag(ch.tag)
            if lname == "tr":
                rows.append(ch)
            elif lname == "sdt":
                sdt_content = _find_child(ch, "sdtContent")
                if sdt_content is not None:
                    rows.extend(_iter_table_rows(sdt_content))
            elif lname == "AlternateContent":
                choice = _find_child(ch, "Choice")
                target = choice if choice is not None else _find_child(ch, "Fallback")
                if target is not None:
                    rows.extend(_iter_table_rows(target))
        return rows

    def _iter_row_cells(container: ET.Element) -> List[ET.Element]:
        cells: List[ET.Element] = []
        for ch in container:
            lname = _local_tag(ch.tag)
            if lname == "tc":
                cells.append(ch)
            elif lname == "sdt":
                sdt_content = _find_child(ch, "sdtContent")
                if sdt_content is not None:
                    cells.extend(_iter_row_cells(sdt_content))
            elif lname == "AlternateContent":
                choice = _find_child(ch, "Choice")
                target = choice if choice is not None else _find_child(ch, "Fallback")
                if target is not None:
                    cells.extend(_iter_row_cells(target))
        return cells

    def _extract_table(tbl_elem: ET.Element, out: List[str]) -> None:
        # 递归展开表格行/单元格级 <w:sdt> 内容控件，单元格内多段以中文分号“；”隔断防止否定词跨段泄露
        for tr in _iter_table_rows(tbl_elem):
            row_cells: List[str] = []
            nested_tables: List[ET.Element] = []
            for tc in _iter_row_cells(tr):
                cell_parts: List[str] = []
                _extract_cell_blocks(tc, cell_parts, nested_tables)
                cell_text = "；".join(cell_parts).strip()
                if cell_text:
                    row_cells.append(cell_text)
            if row_cells:
                out.append(" | ".join(row_cells))
            for nt in nested_tables:
                _extract_table(nt, out)

    def _extract_blocks(container: ET.Element, out: List[str]) -> None:
        for child in container:
            lname = _local_tag(child.tag)
            if lname == "p":
                out.extend(_para_lines(child))
            elif lname == "tbl":
                _extract_table(child, out)
            elif lname == "sdt":
                sdt_content = _find_child(child, "sdtContent")
                if sdt_content is not None:
                    _extract_blocks(sdt_content, out)
            elif lname == "AlternateContent":
                choice = _find_child(child, "Choice")
                target = choice if choice is not None else _find_child(child, "Fallback")
                if target is not None:
                    _extract_blocks(target, out)

    lines: List[str] = []
    _extract_blocks(body, lines)

    # 补充提取页眉/页脚/脚注/尾注文本（跳过 Word 内置分隔线占位节点，避免漏掉脚注中的补充约束）
    for part_name, part_bytes in extra_parts:
        try:
            part_root = _parse_xml_safe(part_bytes, part_name)
        except ET.ParseError:
            continue
        if part_name.endswith(("footnotes.xml", "endnotes.xml")):
            note_name = "footnote" if part_name.endswith("footnotes.xml") else "endnote"
            for note_el in part_root:
                if _local_tag(note_el.tag) != note_name:
                    continue
                if _attr_local(note_el, "type") in (
                    "separator",
                    "continuationSeparator",
                    "continuationNotice",
                ):
                    continue
                _extract_blocks(note_el, lines)
        else:
            _extract_blocks(part_root, lines)
    return lines


def extract_from_docx(path: Path) -> Tuple[List[Tuple[str, Optional[int]]], Optional[int]]:
    # 统一使用按 XML 原顺序交错读取正文与表格的纯标准库实现，避免破坏段落与表格相对顺序且零第三方依赖
    paras = split_to_paragraphs("\n".join(_extract_docx_stdlib(path)))
    return [(p, None) for p in paras], None


def extract_from_text_file(path: Path) -> Tuple[List[Tuple[str, Optional[int]]], Optional[int]]:
    raw_bytes = path.read_bytes()
    raw: Optional[str] = None
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            raw = raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            raw = None
    if raw is None:
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                raw = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    if raw is None:
        raise RuntimeError(f"无法以 UTF-8、UTF-16 或 GB18030 解码文本文件：{path}")
    return [(p, None) for p in split_to_paragraphs(raw)], None


class ScannedPdfError(RuntimeError):
    """检测到无文字层的扫描版 PDF。"""


def build_extracted_payload(
    raw_items: List[Tuple[str, Optional[int]]],
    *,
    source: str,
    file_type: str,
    page_count: Optional[int],
    redact: bool,
) -> Dict[str, Any]:
    total_counts = {
        "masked_18": 0,
        "masked_16_19": 0,
        "masked_11": 0,
        "masked_email": 0,
    }
    structured_paragraphs: List[Dict[str, Any]] = []

    for idx, (text, page_num) in enumerate(raw_items, start=1):
        if redact:
            text, c = mask_long_identifiers(text)
            for k in total_counts:
                total_counts[k] += c[k]
        entry: Dict[str, Any] = {"id": f"P{idx}", "text": text}
        if page_num is not None:
            entry["page"] = page_num
        structured_paragraphs.append(entry)

    if file_type == "docx":
        extraction_limitations = (
            "已提取正文、表格、内容控件及页眉/页脚/脚注/尾注文本，不含嵌入图片内文字、手写批注或独立嵌套附件，请结合原件人工核对。"
        )
    elif file_type == "pdf":
        extraction_limitations = (
            "仅提取 PDF 文本层，不含扫描图片、印章或手写批注中的文字，请结合原件核对。"
        )
    else:
        extraction_limitations = "仅覆盖本次传入的纯文本内容，不含未粘贴的附件或图片截图。"

    return {
        "source": source,
        "file_type": file_type,
        "page_count": page_count,
        "paragraph_count": len(structured_paragraphs),
        "redacted": redact,
        "redacted_counts": total_counts,
        "extraction_limitations": extraction_limitations,
        "paragraphs": structured_paragraphs,
    }


def extract_document(
    *,
    input_path: Optional[str] = None,
    raw_text: Optional[str] = None,
    from_stdin: bool = False,
    redact: bool = True,
) -> Dict[str, Any]:
    provided = sum(bool(x) for x in (input_path is not None, raw_text is not None, from_stdin))
    if provided != 1:
        raise ValueError("必须且仅能指定 --input、--stdin 或 raw_text 三者之一。")

    if input_path is not None:
        p = Path(input_path)
        if not p.exists():
            raise FileNotFoundError(f"找不到输入文件：{input_path}")
        if not p.is_file():
            raise ValueError(f"输入路径不是有效文件（疑似传入了目录）：{input_path}")
        file_size = p.stat().st_size
        if file_size > MAX_INPUT_FILE_BYTES:
            raise ValueError(
                f"输入文件体积超出安全上限（{file_size:,} > {MAX_INPUT_FILE_BYTES:,} 字节 / 50MB）：{input_path}"
            )
        suffix = p.suffix.lower()
        if suffix == ".pdf":
            items, pages = extract_from_pdf(p)
            ftype = "pdf"
        elif suffix == ".docx":
            items, pages = extract_from_docx(p)
            ftype = "docx"
        else:
            items, pages = extract_from_text_file(p)
            ftype = suffix.lstrip(".") or "txt"
        return build_extracted_payload(
            items, source=str(p), file_type=ftype, page_count=pages, redact=redact
        )

    if from_stdin:
        text = sys.stdin.read()
        source = "<stdin>"
    else:
        text = raw_text or ""
        source = "<inline_text>"

    items = [(p, None) for p in split_to_paragraphs(text)]
    return build_extracted_payload(
        items, source=source, file_type="text", page_count=None, redact=redact
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="提取 PDF/DOCX/TXT/MD 或标准输入文本，输出带 [P#] 段落编号的结构化 JSON（默认开启本地长数字与邮箱掩码）。"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", help="输入文件路径（支持 .pdf/.docx/.txt/.md）")
    group.add_argument("--stdin", action="store_true", help="从标准输入读取原始文本（推荐用于粘贴文本，避免命令行特殊字符问题）")
    parser.add_argument("--output", help="输出 JSON 文件路径（省略时直接输出到 stdout）")
    parser.add_argument(
        "--no-redact",
        action="store_true",
        help="关闭默认本地长数字与邮箱掩码",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        payload = extract_document(
            input_path=args.input,
            from_stdin=args.stdin,
            redact=not args.no_redact,
        )
    except ScannedPdfError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)
    return 0


if __name__ == "__main__":
    sys.exit(main())
