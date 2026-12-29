"""配置的与用户导入的真实 AGF 目录；不接受客户端文件路径。"""

import hashlib
import math
import os
import re
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock
from zipfile import ZipFile

import numpy as np

from .zemax_data import decode, files, read


@dataclass(frozen=True)
class Entry:
    name: str
    formula: int
    coefficients: tuple[float, ...]
    limits_um: tuple[float, float]
    nd: float | None
    vd: float | None
    thermal: tuple[str, ...]
    transmission: tuple[tuple[str, ...], ...]


def imported_catalog_dir():
    """Persistent, server-owned directory for uploaded original AGF files."""
    configured = os.environ.get("OPTICCOPILOT_GLASSCAT_DIR")
    return (Path(configured).expanduser() if configured else
            Path.home() / ".opticcopilot" / "Glasscat").resolve()


BUILTIN_CATALOG_PREFIX = "builtin-"
BUILTIN_ARCHIVE = Path(__file__).with_name("builtin_glasscat.zip")


def is_builtin(source):
    return source[3] is not None and source[0] == BUILTIN_ARCHIVE


def catalog_code(source):
    """Stable, separate built-in code; local AGF references keep their identity."""
    stem = Path(source[3] or source[0]).stem
    return BUILTIN_CATALOG_PREFIX + stem if is_builtin(source) else stem


@lru_cache(maxsize=1)
def builtin_catalogs():
    """Original AGF members only, without extracting or modifying vendor files."""
    st = BUILTIN_ARCHIVE.stat()
    with ZipFile(BUILTIN_ARCHIVE) as archive:
        return {
            (BUILTIN_CATALOG_PREFIX + Path(name).stem).casefold():
                (BUILTIN_ARCHIVE, st.st_size, st.st_mtime_ns, name)
            for name in archive.namelist()
        }


@lru_cache(maxsize=128)
def _catalog_digest(source):
    return hashlib.sha256(read(source)).digest()


def catalogs(required=(), *, conflicts=None):
    """Only a conflicting catalog actually requested by the caller blocks lookup."""
    from optiland.materials.agf import agf_search_dirs

    required = {key.casefold() for key in required}
    result, issues = {}, {}

    def add(key, source):
        if key in issues:
            return
        previous = result.get(key)
        if previous is None:
            result[key] = source
        elif previous != source and _catalog_digest(previous) != _catalog_digest(source):
            del result[key]
            issues[key] = f"同名 AGF 目录 {key} 内容不同，请为不同版本使用独立目录名。"

    for name, source in files("Glasscat").items():
        add(Path(name).stem.casefold(), source)
    managed = imported_catalog_dir()
    directories = [Path(folder) for folder in agf_search_dirs()]
    if managed.exists():
        directories.append(managed)
    for directory in directories:
        if not directory.is_dir():
            raise ValueError(f"未找到配置的 AGF 目录 {directory.name}。")
        for file in sorted(directory.iterdir()):
            if file.suffix.lower() != ".agf" or not file.is_file():
                continue
            st = file.stat()
            add(file.stem.casefold(), (file, st.st_size, st.st_mtime_ns, None))
    for key, source in builtin_catalogs().items():
        if key in result or key in issues:
            result.pop(key, None)
            issues[key] = f"AGF 目录 {key} 与保留的内置目录代码冲突。"
        else:
            result[key] = source
    if conflicts is not None:
        conflicts.update(issues)
    for key in sorted(required & issues.keys()):
        raise ValueError(issues[key])
    return result


@lru_cache(maxsize=128)
def _records(source):
    # 逐个牌号报告错误，避免把无法解析的色散系数当作零。
    path = Path(source[3] or source[0])
    return _parse_records(read(source), path.name)


def _parse_records(raw, filename):
    content = decode(raw)
    records = {}
    name = None
    for number, line in enumerate(content.splitlines(), 1):
        parts = line.split()
        if not parts:
            continue
        tag = parts[0].upper()
        if tag == "NM":
            if len(parts) < 3:
                raise ValueError(f"{filename} 第 {number} 行 NM 记录不完整。")
            name = parts[1].casefold()
            if name in records:
                records[name]["problem"] = "同一目录内牌号重复"
                name = None  # Do not merge the duplicate record into the first entry.
            else:
                records[name] = {"NM": parts[1:]}
        elif name and tag == "IT":
            records[name].setdefault("IT", []).append(tuple(parts[1:4]))
        elif name and tag in ("CD", "LD", "TD"):
            if tag in records[name]:
                records[name]["problem"] = f"{tag} 重复"
            records[name][tag] = parts[1:]
        elif name and tag in ("ED", "OD", "GC"):
            # Optional manufacturer metadata is not needed to evaluate dispersion.
            records[name][tag] = parts[1:]
    if not records:
        raise ValueError(f"{filename} 没有可读取的 NM 记录。")
    return records


def search_agf(query, allowed=None):
    for key, source in catalogs(allowed or ()).items():
        if allowed is not None and key not in allowed:
            continue
        for record in _records(source).values():
            code = f"agf:{catalog_code(source)}:{record['NM'][0]}"
            if query in code.casefold():
                yield code


def entry(code):
    _, catalog, glass = code.split(":")
    path = catalogs([catalog]).get(catalog.casefold())
    if path is None:
        raise ValueError(f"未找到 {catalog}.AGF，请配置 OPTILAND_AGF_PATH。")
    record = _records(path).get(glass.casefold())
    if record is None:
        raise ValueError(f"{catalog} 不含牌号 {glass}。")
    return _entry(record, code)


def _entry(record, code):
    if "problem" in record:
        raise ValueError(f"{code} {record['problem']}。")
    nm = record["NM"]
    try:
        formula = float(nm[1])
        coefficients = tuple(float(v) for v in record["CD"])
        lo, hi = map(float, record["LD"][:2])
        nd = float(nm[3]) if len(nm) > 3 else None
        vd = float(nm[4]) if len(nm) > 4 else None
        numbers = [formula, *coefficients, lo, hi, nd, vd]
        if not formula.is_integer() or not 0 < lo < hi or not all(
            math.isfinite(v) for v in numbers if v is not None
        ):
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise ValueError(f"{code} 的 NM、CD 或 LD 记录缺失或无效。") from exc
    return Entry(nm[0], int(formula), coefficients, (lo, hi), nd, vd,
                 tuple(record.get("TD", [])), tuple(record.get("IT", [])))


def _air(wave_um, temperature, pressure):
    w2 = wave_um**2
    d = (6432.8 + 2949810*w2/(146*w2-1) + 25540*w2/(41*w2-1))*1e-8
    return 1 + d*pressure/(1 + 0.0034785*(temperature-15))


def indices(code, wavelengths, temperature=None, pressure=1.0):
    return _indices(entry(code), code, wavelengths, temperature, pressure)


def _indices(record, code, wavelengths, temperature=None, pressure=1.0):
    from optiland.materials.agf import evaluate_agf_formula

    lo, hi = record.limits_um
    if temperature is not None:
        if len(record.thermal) != 7:
            raise ValueError(f"{code} 缺少完整 TD 热色散记录。")
        d0, d1, d2, e0, e1, pole, t0 = map(float, record.thermal)
        if not any((d0,d1,d2,e0,e1)):
            raise ValueError(f"{code} 的 TD 热色散系数全为零。")
        dt = temperature - t0
    values = []
    for wave in wavelengths:
        w = wave/1000
        try:
            reference = ambient = 1
            if temperature is not None:
                reference = _air(w,t0,1)
                ambient = _air(w,temperature,pressure)
            relative = w*ambient/reference
            if not lo <= relative <= hi:
                raise ValueError(f"参考波长超出 {lo*1000:g}–{hi*1000:g} nm 范围。")
            with np.errstate(all="raise"):
                n = float(np.asarray(evaluate_agf_formula(
                    record.formula, record.coefficients, relative
                )).item())
            if temperature is not None:
                # 手册 89–90 页。热色散极点的平方保留原参数的符号。
                delta = dt*(d0 + dt*(d1 + d2*dt) + (e0 + e1*dt)/(w*w - pole*abs(pole)))
                n = (n*reference + (n*n-1)/(2*n)*delta)/ambient
        except (ArithmeticError, ValueError) as exc:
            raise ValueError(f"{code} 在 {wave:g} nm 色散计算失败，{exc}") from exc
        if not math.isfinite(n) or n < 1:
            raise ValueError(f"{code} 在 {wave:g} nm 的折射率不适用于当前系统。")
        values.append(n)
    return tuple(values)




def _validation_issues(records, stem):
    issues = []
    for record in records.values():
        name = record["NM"][0]
        code = f"agf:{stem}:{name}"
        try:
            if len(code) > 192 or re.search(r'[:/\\,，\s]', name):
                raise ValueError("牌号不符合可引用的玻璃代码格式。")
            material = _entry(record, code)
            lo, hi = material.limits_um
            wave = 587.5618 if lo*1000 <= 587.5618 <= hi*1000 else (lo+hi)*500
            _indices(material, code, (wave,))
        except (ValueError, ArithmeticError) as exc:
            issues.append({"glass": name, "error": str(exc)})
    return issues


@lru_cache(maxsize=128)
def catalog_validation(source):
    records = _records(source)
    issues = _validation_issues(records, catalog_code(source))
    return {"usable_count": len(records) - len(issues), "unavailable_count": len(issues)}

_import_lock = Lock()


def agf_import_stem(filename: str):
    if (not re.fullmatch(r'[^/\\:*?"<>|,，\x00-\x1f]+[.]agf', filename, re.IGNORECASE)
            or not Path(filename).stem.strip() or filename.startswith(".")):
        raise ValueError("请选择有效的 .agf 文件名，不能含路径或非法字符。")
    stem = Path(filename).stem
    if stem.casefold().startswith(BUILTIN_CATALOG_PREFIX):
        raise ValueError("builtin- 为系统内置目录保留前缀；请选择其他目录名称。")
    if len(stem) > 150:
        raise ValueError("AGF 目录名太长。")
    return stem


def import_agf(filename: str, raw: bytes):
    """Validate actual dispersion via the existing evaluator and preserve the original bytes.

    An uploaded catalog may contain records that the current optical model cannot
    evaluate. Preserve them with explicit diagnostics only when at least one
    record is usable; all further calculations still validate the selected glass.
    Existing AGF names are never overwritten.
    """
    stem = agf_import_stem(filename)
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("单个 AGF 文件不能超过 64 MiB。")
    records = _parse_records(raw, filename)
    issues = _validation_issues(records, stem)
    usable = len(records) - len(issues)
    if not usable:
        sample = "；".join(f"{r['glass']}：{r['error']}" for r in issues[:3])
        raise ValueError(f"{filename} 没有可用于当前色散引擎的玻璃记录。{sample}")

    digest = hashlib.sha256(raw).hexdigest()
    with _import_lock:
        existing = catalogs([stem]).get(stem.casefold())
        if existing is not None:
            if read(existing) != raw:
                raise ValueError(f"已存在不同内容的 {stem}.AGF；拒绝覆盖现有镜头使用的目录。"
                                 "请改为明确的新目录名称，或在原始数据源中管理其版本。")
            saved_name = Path(existing[3] or existing[0]).name
            status = "already_present"
        else:
            directory = imported_catalog_dir()
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / filename
            # Write to a non-AGF temporary file so catalog scans never see
            # a partially uploaded record. The lock covers same-server uploads.
            temp = None
            try:
                with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as handle:
                    temp = Path(handle.name)
                    handle.write(raw)
                if target.exists():
                    raise ValueError("目标 AGF 已存在，拒绝覆盖。")
                try:
                    os.link(temp, target)
                except FileExistsError as exc:
                    raise ValueError("目标 AGF 已存在，拒绝覆盖。") from exc
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
            saved_name = filename
            status = "imported"
    if status == "imported":
        from . import compute_pool

        compute_pool.bump_catalog_revision()
    return {
        "status": status, "catalog": Path(saved_name).stem,
        "id": f"agf:{Path(saved_name).stem}", "filename": saved_name,
        "sha256": digest, "size_bytes": len(raw), "count": len(records),
        "usable_count": usable, "unavailable_count": len(issues), "issues": issues,
        "note": "保留原始 AGF；可用数为目录范围内代表波长的实际色散校验，不代表任意波长、热参数或透射率均可用。",
    }


def transmittance(code, waves_nm, thickness_mm):
    """将各试片的 IT 强度透射率归一到 1 mm，再按波长线性插值。"""
    data = entry(code)
    axis, per_mm = [], []
    for row in data.transmission:
        if row and float(row[0]) == 0:
            break
        w, t, d = map(float, row)
        if not (w > 0 and 0 <= t <= 1 and d > 0) or axis and w*1000 <= axis[-1]:
            raise ValueError(f"{code} 的 IT 表包含无效波长、透射率或厚度。")
        axis.append(w*1000)
        per_mm.append(t**(1/d))
    if not axis:
        raise ValueError(f"{code} 缺少有效内部透射率 IT 数据。")
    return np.interp(waves_nm, axis, per_mm)**thickness_mm


def extinction(code, wave_nm):
    t = float(transmittance(code, wave_nm, 1))
    if t <= 0:
        raise ValueError(f"{code} 在 {wave_nm:g} nm 的内透射率为零，无法计算有限消光系数。")
    return -math.log(t)*wave_nm*1e-6/(4*math.pi)
