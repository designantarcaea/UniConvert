from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import re
import tomllib
import xml.etree.ElementTree as ET

import openpyxl
import tomli_w
import yaml

from .. import i18n
from ..formats import canon
from . import ConvertError, Ctx, read_text


# ---------- 读取 ----------
def _guess(text: str):
    """只在能原样还原时才转成数字，避免破坏 007、长编号这类内容。"""
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})", text) and text != "-0":
        return int(text)
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})\.\d{1,10}", text) and repr(float(text)) == text:
        return float(text)
    return {"true": True, "false": False}.get(text.lower(), text) if text.lower() in ("true", "false") else text


def _read_csv(text: str, tab: bool):
    if tab:
        dialect, delim = "excel-tab", "\t"
    else:
        dialect = "excel"
        try:
            delim = csv.Sniffer().sniff(text[:20000], ",;\t|").delimiter
        except csv.Error:
            delim = ","
    csv.field_size_limit(50_000_000)
    rows = [r for r in csv.reader(io.StringIO(text), dialect, delimiter=delim) if r]
    return _rows_to_dicts([[_guess(c) for c in r] for r in rows])


def _rows_to_dicts(rows: list[list]) -> list[dict]:
    if not rows:
        return []
    width = max(len(r) for r in rows)
    names, seen = [], {}
    for i in range(width):
        name = str(rows[0][i]) if i < len(rows[0]) and rows[0][i] not in (None, "") else i18n.ui("列") + str(i + 1)
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return [dict(zip(names, r + [None] * (width - len(r)))) for r in rows[1:]]


def _xml_value(el):
    children = list(el)
    text = (el.text or "").strip()
    if not children and not el.attrib:
        return _guess(text) if text else None
    out = {f"@{k}": _guess(v) for k, v in el.attrib.items()}
    for c in children:
        tag, val = c.tag.rsplit("}", 1)[-1], _xml_value(c)
        if tag in out:
            if not isinstance(out[tag], list) or not getattr(out[tag], "multi", False):
                out[tag] = _Multi([out[tag]])
            out[tag].append(val)
        else:
            out[tag] = val
    if text:
        out["#text"] = _guess(text)
    return out


class _Multi(list):
    multi = True


def _xlsx_grids(path) -> dict[str, list[list]]:
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        raise ConvertError("表格无法打开，可能已损坏或设有密码。") from e
    sheets = {}
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        while rows and all(c is None for c in rows[-1]):
            rows.pop()
        width = max((i + 1 for r in rows for i, c in enumerate(r) if c is not None), default=0)
        sheets[ws.title] = [r[:width] for r in rows if any(c is not None for c in r)]
    wb.close()
    return sheets


def load(ctx: Ctx, path=None, ext=None):
    path, ext = path or ctx.src, canon(ext or ctx.ext)
    if ext in ("xlsx", "xlsm"):
        return {k: _rows_to_dicts(v) for k, v in _xlsx_grids(path).items()}
    text = read_text(path)
    try:
        if ext in ("csv", "tsv"):
            return _read_csv(text, ext == "tsv")
        if ext == "json":
            return json.loads(text)
        if ext == "jsonl":
            return [json.loads(l) for l in text.splitlines() if l.strip()]
        if ext == "yaml":
            docs = list(yaml.safe_load_all(text))
            return docs[0] if len(docs) == 1 else docs
        if ext == "toml":
            return tomllib.loads(text)
        if ext == "xml":
            root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
            return {root.tag.rsplit("}", 1)[-1]: _xml_value(root)}
    except (ValueError, yaml.YAMLError, ET.ParseError) as e:
        raise ConvertError(f"文件内容不是有效的 {ext.upper()}：{str(e)[:200]}")
    raise ConvertError("不支持的数据格式。")


# ---------- 转成表格 ----------
def _cell(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, default=_plain)
    return v


def _is_table(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(r, dict) for r in v)


def tables(obj) -> dict[str, list[list]]:
    """任意数据 → {表名: 行}，第一行是表头。"""
    if isinstance(obj, dict):
        found = {k: v for k, v in obj.items() if _is_table(v)}
        if found and len(found) == len([v for v in obj.values() if v != []]):
            return {str(k): _grid(v) for k, v in found.items()}
        if len(obj) == 1:
            inner = next(iter(obj.values()))
            if isinstance(inner, (dict, list)) and inner:
                return tables(inner)
        return {i18n.ui("数据"): [[i18n.ui("名称"), i18n.ui("值")]] + [[str(k), _cell(v)] for k, v in obj.items()]}
    if _is_table(obj):
        return {i18n.ui("数据"): _grid(obj)}
    if isinstance(obj, list) and obj and all(isinstance(r, list) for r in obj):
        return {i18n.ui("数据"): [[_cell(c) for c in r] for r in obj]}
    if isinstance(obj, list):
        return {i18n.ui("数据"): [["值"]] + [[_cell(v)] for v in obj]}
    return {i18n.ui("数据"): [["值"], [obj]]}


def _grid(rows: list[dict]) -> list[list]:
    cols = list(dict.fromkeys(k for r in rows for k in r))
    return [[str(c) for c in cols]] + [[_cell(r.get(c)) for c in cols] for r in rows]


# ---------- 写出 ----------
def _plain(v):
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    return str(v)


def _simple(v, drop_none=False):
    """去掉各格式不认识的类型。"""
    if isinstance(v, dict):
        return {str(k): _simple(x, drop_none) for k, x in v.items() if not (drop_none and x is None)}
    if isinstance(v, (list, tuple)):
        return [_simple(x, drop_none) for x in v if not (drop_none and x is None)]
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, (str, int, float, bool, type(None), dt.date, dt.time)):
        return v
    return str(v)


def _text_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, dt.datetime) and v.time() == dt.time():
        return v.date().isoformat()
    return _plain(v) if not isinstance(v, str) else v


def _xml_name(name: str) -> str:
    name = re.sub(r"[^\w.\-]", "_", str(name)) or "_"
    return name if re.match(r"[^\W\d]", name) else "_" + name


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _to_xml(parent, key, v):
    if isinstance(v, list):
        for x in v:
            _to_xml(parent, key, x)
        return
    el = ET.SubElement(parent, _xml_name(key))
    _fill_xml(el, v)


def _fill_xml(el, v):
    if isinstance(v, dict):
        for k, x in v.items():
            if k.startswith("@") and not isinstance(x, (dict, list)):
                el.set(_xml_name(k[1:]), _BAD_XML.sub("", _text_cell(x)))
            elif k == "#text":
                el.text = _BAD_XML.sub("", _text_cell(x))
            else:
                _to_xml(el, k, x)
    elif isinstance(v, list):
        for x in v:
            _to_xml(el, "item", x)
    elif v is not None:
        el.text = _BAD_XML.sub("", _text_cell(v))


def _write_xlsx(path, obj):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    used = set()
    for name, rows in tables(obj).items():
        base = title = re.sub(r"[\[\]:*?/\\]", "_", name)[:31].strip("'") or "数据"
        n = 2
        while title.lower() in used:
            title, n = f"{base[:27]}_{n}", n + 1
        used.add(title.lower())
        ws = wb.create_sheet(title)
        for r, row in enumerate(rows, 1):
            for c, v in enumerate(row, 1):
                if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 10 ** 15:
                    v = str(v)  # Excel 只有 15 位精度
                if isinstance(v, (dt.datetime, dt.time)) and v.tzinfo:
                    v = v.isoformat()
                cell = ws.cell(r, c)
                if isinstance(v, str):
                    cell.value = openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE.sub("", v)[:32767]
                    cell.data_type = "s"  # 以 = 开头的文字不能变成公式
                else:
                    cell.value = v
                if r == 1:
                    cell.font = openpyxl.styles.Font(bold=True)
        ws.freeze_panes = "A2"
        for c in range(1, min(len(rows[0]) if rows else 0, 200) + 1):
            longest = max((sum(2 if ord(ch) > 0x2E7F else 1 for ch in _text_cell(row[c - 1])[:60])
                           for row in rows[:200] if len(row) >= c), default=8)
            ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width = min(max(longest + 2, 9), 50)
    wb.save(path)


def convert(ctx: Ctx, path=None, ext=None) -> list:
    t, out = ctx.target, ctx.out()
    if canon(ext or ctx.ext) in ("xlsx", "xlsm") and t in ("csv", "tsv", "md", "html"):
        grids = _xlsx_grids(path or ctx.src)  # 表格到表格不经过字典，表头和空表都原样保留
        grids = {k: v for k, v in grids.items() if v}
        if not grids:
            raise ConvertError("这个表格是空的。")
        return _write_text_tables(ctx, grids, t)
    obj = load(ctx, path, ext)
    ctx.progress(0.5)
    if isinstance(obj, dict) and canon(ext or ctx.ext) in ("xlsx", "xlsm") and len(obj) == 1:
        obj = next(iter(obj.values()))  # 只有一个工作表时不多套一层

    if t in ("csv", "tsv", "md", "html"):
        return _write_text_tables(ctx, tables(obj), t)
    if t == "xlsx":
        _write_xlsx(out, obj)
    elif t == "json":
        out.write_text(json.dumps(_simple(obj), ensure_ascii=False, indent=2, default=_plain) + "\n", encoding="utf-8")
    elif t == "jsonl":
        rows = obj if isinstance(obj, list) else (
            next(iter(obj.values())) if isinstance(obj, dict) and len(obj) == 1
            and isinstance(next(iter(obj.values())), list) else [obj])
        out.write_text("".join(json.dumps(_simple(r), ensure_ascii=False, default=_plain) + "\n" for r in rows),
                       encoding="utf-8")
    elif t == "yaml":
        out.write_text(yaml.safe_dump(_simple(obj), allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    elif t == "toml":
        val = _simple(obj, drop_none=True)
        out.write_text(tomli_w.dumps(val if isinstance(val, dict) else {"items": val}, multiline_strings=True),
                       encoding="utf-8")
    elif t == "xml":
        val = _simple(obj)
        if isinstance(val, dict) and len(val) == 1 and not isinstance(next(iter(val.values())), list):
            key, inner = next(iter(val.items()))
            root = ET.Element(_xml_name(key))
        else:
            root, inner = ET.Element("root"), val
        _fill_xml(root, inner)
        ET.indent(root)
        ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    return [out]


def _write_text_tables(ctx: Ctx, tabs: dict, t: str) -> list:
    if t in ("csv", "tsv"):
        made = []
        for name, rows in tabs.items():
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ") or "数据"
            path = ctx.out() if len(tabs) == 1 else ctx.out(f"_{safe}")
            with open(path, "w", encoding="utf-8-sig" if t == "csv" else "utf-8", newline="") as f:
                w = csv.writer(f, delimiter="," if t == "csv" else "\t")
                w.writerows([[_text_cell(c) for c in r] for r in rows])
            made.append(path)
        return made
    parts = []
    for name, rows in tabs.items():
        head, body = (rows[0], rows[1:]) if rows else ([], [])
        if t == "md":
            esc = lambda c: _text_cell(c).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")
            lines = [f"## {name}\n"] if len(tabs) > 1 else []
            lines += ["| " + " | ".join(map(esc, head)) + " |", "|" + " --- |" * len(head)]
            lines += ["| " + " | ".join(map(esc, r)) + " |" for r in body]
            parts.append("\n".join(lines))
        else:
            row = lambda r, tag: "<tr>" + "".join(f"<{tag}>{html.escape(_text_cell(c))}</{tag}>" for c in r) + "</tr>"
            title = f"<h2>{html.escape(name)}</h2>" if len(tabs) > 1 else ""
            parts.append(f"{title}<table><thead>{row(head, 'th')}</thead><tbody>\n" +
                         "\n".join(row(r, "td") for r in body) + "\n</tbody></table>")
    if t == "md":
        text = "\n\n".join(parts) + "\n"
    else:
        from .docs import CSS
        text = (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(ctx.stem)}</title>"
                f"<style>{CSS}body{{max-width:none}}</style></head><body>{''.join(parts)}</body></html>")
    ctx.out().write_text(text, encoding="utf-8")
    return [ctx.out()]


def sheet(ctx: Ctx) -> list:
    """xls / ods 先用 LibreOffice 转成 xlsx，再走统一流程。"""
    from . import docs
    if ctx.target in ("pdf", "ods"):
        return [docs.office(ctx, ctx.src, ctx.target)]
    path, ext = ctx.src, ctx.ext
    if ext in ("xls", "ods"):
        path, ext = docs.office(ctx, ctx.src, "xlsx", ctx.work / "step"), "xlsx"
        if ctx.target == "xlsx":
            return [path]
    return convert(ctx, path, ext)
