"""Extract fields with their original values and locations."""

import csv
import io
import re
import zipfile
from itertools import islice
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from openpyxl import load_workbook
from pypdf import PdfReader
from pypdf.errors import PyPdfError


FIELDS = {
    "更正原公告": "更正原公告",
    "岗位名称": "岗位名称", "招聘岗位": "岗位名称", "岗位": "岗位名称",
    "岗位代码": "岗位编号", "岗位编号": "岗位编号",
    "招聘批次": "招聘批次", "招聘计划": "招聘批次", "批次": "招聘批次",
    "单位名称": "单位名称", "招聘单位": "单位名称",
    "单位类型": "单位类型", "单位性质": "单位类型",
    "工作地点": "工作地点", "工作地区": "工作地点",
    "学历": "学历", "学历要求": "学历", "最低学历": "学历", "专业": "专业", "专业要求": "专业",
    "年龄": "年龄", "年龄要求": "年龄", "工作经验": "工作经验",
    "资格证书": "资格证书", "报名条件": "报名条件",
    "薪资": "薪资待遇", "薪资待遇": "薪资待遇", "用工形式": "用工形式",
    "报名截止时间": "报名截止时间", "报名截止日期": "报名截止时间",
    "截止时间": "报名截止时间", "报名邮箱": "报名邮箱",
    "报名入口": "报名入口", "报名材料": "报名材料", "申请步骤": "申请步骤",
}


def item(field, value, url, locator, kind):
    return {"field": field, "value": value, "url": url, "locator": locator, "kind": kind}


def text_fields(text, url, kind="正文", section=""):
    result = []
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^\s*([^:：]{1,20})[:：]\s*(.+)\s*$", line)
        if match and match[1].strip() in FIELDS:
            locator = f"{section}第 {number} 行"
            result.append(item(FIELDS[match[1].strip()], match[2].strip(), url, locator, kind))
    return result


def table_fields(rows, url, sheet):
    result = []
    headings = None
    for number, row in enumerate(rows, 1):
        values = ["" if cell is None else str(cell).strip() for cell in row]
        if "岗位名称" in [FIELDS.get(value) for value in values]:
            headings = [FIELDS.get(value) for value in values]
            continue
        if headings and number <= 1000:
            for index, (field, value) in enumerate(zip(headings, values), 1):
                if field and value:
                    result.append(item(field, value, url, f"{sheet}第 {number} 行，第 {index} 列", "附件"))
        if number >= 1000:
            break
    return result


def attachment_fields(url, data, suffix_hint=""):
    if data.lstrip()[:32].lower().startswith((b"<!doctype html", b"<html")):
        raise ValueError("站点返回了网页而非附件文件，请打开原公告核实")
    suffix = PurePosixPath(urlsplit(url).path).suffix.lower()
    suffix = suffix_hint.lower() or suffix
    if data.startswith(b"%PDF-") or suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        return [
            entry
            for number, page in enumerate(islice(reader.pages, 30), 1)
            for entry in text_fields(page.extract_text() or "", url, "附件", f"第 {number} 页，")
        ]
    if suffix == ".xlsx" or data.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if (len(archive.infolist()) > 300
                    or sum(entry.file_size for entry in archive.infolist()) > 20_000_000):
                raise ValueError("工作簿解压后超过大小限制")
            if "xl/workbook.xml" not in archive.namelist():
                raise ValueError("仅支持 XLSX 工作簿")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            return [
                entry for sheet in book.worksheets[:10]
                for entry in table_fields(sheet.iter_rows(max_row=1000, max_col=64, values_only=True),
                                          url, f"{sheet.title}，")
            ]
        finally:
            book.close()
    if suffix == ".csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
        return table_fields(csv.reader(io.StringIO(text)), url, "")
    raise ValueError("附件格式待核实")


ATTACHMENT_ERRORS = (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile, PyPdfError, csv.Error)
