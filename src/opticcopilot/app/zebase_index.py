"""ZEBASE 起始结构库的结构化索引。

两级数据来源：
- 文本解析（无依赖、即时）：ZMX 头部的 NAME/NOTE/ENPD/FTYP/XFLD/YFLD/GLAS/SURF，
  加 ``ZEMAX Index.xls`` 目录册的分类与描述（xlrd 可选）。
- Zemax 富化（一次性，``scripts/build_zebase_index.py``）：真实光线追迹得到的
  EFL 与 F/#，写入持久化索引 ``data/zebase_index.json``。

``load_index()`` 优先读持久化索引；不存在时现场文本解析并落盘（无 efl/fno 字段）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ZEBASE_DIR = REPO_ROOT / "ZEBASE"
INDEX_PATH = REPO_ROOT / "data" / "zebase_index.json"
CATALOG_XLS = ZEBASE_DIR / "ZEMAX Index.xls"

_index_cache: list[dict[str, Any]] | None = None


def _decode(path: Path) -> str:
    raw = path.read_bytes()
    return raw.decode("utf-16" if b"\x00" in raw[:4] else "latin-1", errors="ignore")


def parse_zmx_header(path: Path) -> dict[str, Any]:
    """从 ZMX 文本提取可静态解析的字段（不含需要光线追迹的 EFL/F#）。"""
    lines = [ln.strip() for ln in _decode(path).splitlines()]
    name = next((ln[5:].strip() for ln in lines if ln.startswith("NAME ")), "")
    notes = " ".join(
        ln.split(" ", 2)[2].strip()
        for ln in lines
        if ln.startswith("NOTE ") and len(ln.split(" ", 2)) > 2
    )
    if notes.replace("Notes...", "").strip() == "":
        notes = ""  # 占位符不算内容

    ftyp = next((ln.split() for ln in lines if ln.startswith("FTYP")), None)
    field_is_angle = bool(ftyp and len(ftyp) > 1 and ftyp[1] == "0")
    half_fov = None
    if field_is_angle:
        values: list[float] = []
        for ln in lines:
            if ln.startswith(("XFLD", "YFLD", "XFLN", "YFLN")):
                for token in ln.split()[1:]:
                    try:
                        values.append(abs(float(token)))
                    except ValueError:
                        pass
        if values:
            half_fov = max(values)

    enpd = None
    enpd_line = next((ln for ln in lines if ln.startswith("ENPD")), None)
    if enpd_line:
        try:
            enpd = float(enpd_line.split()[1])
        except (IndexError, ValueError):
            pass

    return {
        "file": path.name,
        "name": name,
        "notes": notes,
        "enpd": enpd,
        "half_fov_deg": half_fov,
        "elements": sum(1 for ln in lines if ln.startswith("GLAS")),
        "surfaces": sum(1 for ln in lines if ln.startswith("SURF")),
    }


def load_catalog() -> dict[str, dict[str, str]]:
    """读 ZEMAX Index.xls 目录册：{文件编号: {category, description}}。xlrd 缺失返回空。"""
    try:
        import xlrd
    except ImportError:
        return {}
    try:
        sheet = xlrd.open_workbook(str(CATALOG_XLS)).sheets()[0]
    except Exception:  # noqa: BLE001 — 目录册损坏/缺失不影响索引
        return {}
    catalog: dict[str, dict[str, str]] = {}
    category = ""
    entry_re = re.compile(r"^([A-Z]_\d+)\s+(.*)$")
    header_re = re.compile(r"^([A-Z])\s+(\S.*)$")
    for row in range(sheet.nrows):
        text = str(sheet.cell_value(row, 0)).strip()
        if not text:
            continue
        if entry := entry_re.match(text):
            catalog[entry.group(1)] = {
                "category": category,
                "description": entry.group(2).strip(),
            }
        elif header := header_re.match(text):
            category = header.group(2).strip()
    return catalog


def build_text_index() -> list[dict[str, Any]]:
    """全库文本解析 + 目录册分类，按文件名排序。"""
    catalog = load_catalog()
    entries = []
    for path in sorted(ZEBASE_DIR.glob("*.[zZ][mM][xX]")):
        entry = parse_zmx_header(path)
        meta = catalog.get(path.stem.upper(), {})
        entry["category"] = meta.get("category", "")
        entry["description"] = meta.get("description", "")
        entries.append(entry)
    return entries


def save_index(entries: list[dict[str, Any]]) -> None:
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    global _index_cache
    _index_cache = entries


def load_index() -> list[dict[str, Any]]:
    """持久化索引优先（可能含 Zemax 富化的 efl/fno）；否则现场构建并落盘。"""
    global _index_cache
    if _index_cache is not None:
        return _index_cache
    if INDEX_PATH.exists():
        try:
            _index_cache = json.loads(INDEX_PATH.read_text(encoding="utf-8"))["entries"]
            return _index_cache
        except (json.JSONDecodeError, KeyError, OSError):
            pass  # 损坏则重建
    entries = build_text_index()
    save_index(entries)
    return entries


def search_entries(
    entries: list[dict[str, Any]],
    keywords: list[str] | None = None,
    efl_min: float | None = None,
    efl_max: float | None = None,
    fno_min: float | None = None,
    fno_max: float | None = None,
    half_fov_min: float | None = None,
    half_fov_max: float | None = None,
    elements_min: int | None = None,
    elements_max: int | None = None,
    category: str | None = None,
) -> list[dict[str, Any]]:
    """按关键词 + 数值规格过滤。数值过滤要求条目有该字段（None 视为不匹配）。"""
    kws = [k.lower() for k in (keywords or []) if str(k).strip()]

    def _in_range(value: Any, lo: float | None, hi: float | None) -> bool:
        if lo is None and hi is None:
            return True
        if value is None:
            return False
        return (lo is None or value >= lo) and (hi is None or value <= hi)

    results = []
    for e in entries:
        haystack = " ".join(
            str(e.get(k, "")) for k in ("name", "notes", "category", "description")
        ).lower()
        if kws and not all(k in haystack for k in kws):
            continue
        if category:
            cat = category.strip()
            # 单字母按文件前缀匹配（A_…），否则按分类名子串匹配
            if len(cat) == 1 and cat.isalpha():
                if not e["file"].upper().startswith(cat.upper() + "_"):
                    continue
            elif cat.lower() not in str(e.get("category", "")).lower():
                continue
        if not _in_range(e.get("efl"), efl_min, efl_max):
            continue
        if not _in_range(e.get("fno"), fno_min, fno_max):
            continue
        if not _in_range(e.get("half_fov_deg"), half_fov_min, half_fov_max):
            continue
        if not _in_range(e.get("elements"), elements_min, elements_max):
            continue
        results.append(e)
    return results
