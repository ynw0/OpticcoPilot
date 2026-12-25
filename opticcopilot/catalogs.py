"""只访问服务端配置的 OpticStudio 玻璃目录，不接受客户端文件路径。"""

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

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


def catalogs():
    from optiland.materials.agf import agf_search_dirs

    result = {}
    for name, source in files("Glasscat").items():
        key = Path(name).stem.casefold()
        if key in result:
            raise ValueError(f"AGF 目录 {key} 重复。")
        result[key] = source
    for folder in agf_search_dirs():
        directory = Path(folder)
        if not directory.is_dir():
            raise ValueError(f"未找到配置的 AGF 目录 {directory.name}。")
        for file in sorted(directory.iterdir()):
            if file.suffix.lower() != ".agf" or not file.is_file():
                continue
            key = file.stem.casefold()
            if key in result and result[key][0].resolve() != file.resolve():
                raise ValueError(f"存在同名 AGF 目录 {file.stem}，请保留一个来源。")
            st = file.stat()
            result[key] = (file, st.st_size, st.st_mtime_ns, None)
    return result


@lru_cache(maxsize=128)
def _records(source):
    # 逐个牌号报告错误，避免把无法解析的色散系数当作零。
    path = Path(source[3] or source[0])
    content = decode(read(source))
    records = {}
    name = None
    for number, line in enumerate(content.splitlines(), 1):
        parts = line.split()
        if not parts:
            continue
        tag = parts[0].upper()
        if tag == "NM":
            if len(parts) < 3:
                raise ValueError(f"{path.name} 第 {number} 行 NM 记录不完整。")
            name = parts[1].casefold()
            if name in records:
                records[name]["problem"] = "同一目录内牌号重复"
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
        raise ValueError(f"{path.name} 没有可读取的 NM 记录。")
    return records


def search_agf(query, allowed=None):
    for key, source in catalogs().items():
        if allowed is not None and key not in allowed:
            continue
        path = Path(source[3] or source[0])
        for record in _records(source).values():
            code = f"agf:{path.stem}:{record['NM'][0]}"
            if query in code.casefold():
                yield code


def entry(code):
    _, catalog, glass = code.split(":")
    path = catalogs().get(catalog.casefold())
    if path is None:
        raise ValueError(f"未找到 {catalog}.AGF，请配置 OPTILAND_AGF_PATH。")
    record = _records(path).get(glass.casefold())
    if record is None:
        raise ValueError(f"{catalog} 不含牌号 {glass}。")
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
    from optiland.materials.agf import evaluate_agf_formula

    record = entry(code)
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
