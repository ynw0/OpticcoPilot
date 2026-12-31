"""Browse actual configured AGF and Optiland glass data without editing vendor files."""

import hashlib
import math
import re
from datetime import UTC, datetime
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from pydantic import Field, TypeAdapter

from . import catalogs as agf
from .model import Glass, Lens, Model, Positive, glass_indices
from .zemax_data import decode, read

D_LINE = 587.5618
F_LINE = 486.1327
C_LINE = 656.2725
DEFAULT_WAVES = [F_LINE, D_LINE, C_LINE]
STATUS = {0: "standard", 1: "preferred", 2: "obsolete", 3: "special", 4: "melt"}


class GlassCatalog(Model):
    operation: Literal["catalogs", "browse", "diagram", "compare"] = "catalogs"
    catalog: str | None = None
    query: str = Field(default="", max_length=192)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)
    materials: list[Glass] = Field(default_factory=list, max_length=12)
    wavelengths: list[Positive] = Field(
        default_factory=lambda: list(DEFAULT_WAVES), min_length=1, max_length=256
    )
    thermal_wavelength_nm: Positive = D_LINE
    temperature_c: float | None = Field(default=None, gt=-273.15)
    pressure_atm: float = Field(default=1.0, ge=0)
    thickness_mm: Positive = 10.0


class GlassMatch(Model):
    surface: int = Field(ge=1, description="原处方的面号，从 1 开始，比较该面后介质")
    catalog: str | None = Field(default=None, description="glass_catalog 返回的目录 id，留空检索全部目录")
    limit: int = Field(default=10, ge=1, le=50)


def _number(value):
    try:
        x = float(str(value).split()[0])
        return x if math.isfinite(x) else None
    except (ValueError, IndexError):
        return None


@lru_cache(maxsize=128)
def agf_provenance(source):
    data = read(source)
    p = Path(source[3] or source[0])
    header = []
    for line in decode(data).splitlines():
        words = line.strip().split(maxsplit=1)
        if words and words[0].upper() == "NM":
            break
        if words and words[0].upper() == "CC" and len(words) > 1:
            header.append(words[1])
    return {
        "source": "AGF",
        "origin": "builtin" if agf.is_builtin(source) else ("imported" if source[3] is None and source[0].parent.resolve() == agf.imported_catalog_dir() else "configured"),
        "catalog": p.stem,
        "file": p.name,
        "catalog_version": "\n".join(header) or None,
        "sha256": hashlib.sha256(data).hexdigest(),
        "modified_utc": datetime.fromtimestamp(source[2] / 1e9, UTC).isoformat(),
    }


def _excluded_from_substitution(nm):
    exclude = _number(nm[5]) if len(nm) > 5 else None
    return bool(exclude) if exclude in (0, 1) else None


def _agf_meta(code):
    _, vendor, name = code.split(":")
    source = agf.catalogs([vendor]).get(vendor.casefold())
    if source is None:
        raise ValueError(f"未找到 {vendor}.AGF。")
    record = agf._records(source).get(name.casefold())
    if record is None:
        raise ValueError(f"{vendor} 不含牌号 {name}。")
    # ED and NM layout and units: OpticStudio AGF & BGF File Formats.
    # https://ansyshelp.ansys.com/public/Views/Secured/Zemax/v242/en/OpticStudio_User_Guide/OpticStudio_Help/topics/The_AGF_BGF_File_Formats.html
    nm, ed, od = record["NM"], record.get("ED", []), record.get("OD", [])
    status = _number(nm[6]) if len(nm) > 6 else None
    alpha = _number(ed[0]) if ed else None
    ignore = _number(ed[4]) if len(ed) > 4 else None
    cost = _number(od[0]) if od else None
    return {
        "provenance": agf_provenance(source),
        "nd_catalog": _number(nm[3]) if len(nm) > 3 else None,
        "vd_catalog": _number(nm[4]) if len(nm) > 4 else None,
        "status": STATUS.get(status),
        "excluded_from_substitution": _excluded_from_substitution(nm),
        "cte_ppm_k": alpha,
        "ignore_expansion": bool(ignore) if ignore in (0, 1) else None,
        "relative_cost": cost if cost is not None and cost >= 0 else None,
        "comment": " ".join(record.get("GC", [])) or None,
    }


@lru_cache(maxsize=1024)
def _yaml_meta(filename, size, modified):
    raw = Path(filename).read_bytes()
    data = yaml.safe_load(raw)
    return data, hashlib.sha256(raw).hexdigest()


def _builtin(code):
    from optiland.materials import MatchPolicy, Material

    vendor, name = code.split(":")
    m = Material(name, catalog=vendor, match_policy=MatchPolicy.STRICT, bounds="raise")
    path = Path(m.filename)
    st = path.stat()
    data, digest = _yaml_meta(str(path), st.st_size, st.st_mtime_ns)
    specs = data.get("SPECS", {})
    references = data.get("REFERENCES", data.get("REFERENCE"))
    # Keep the manufacturer's original reference text but not HTML markup.
    citation = re.sub(r"<[^>]+>", " ", str(references)).strip() if references else None
    alpha = m.thermal_expansion
    meta = {
        "provenance": {
            "source": "Optiland refractiveindex.info",
            "origin": "builtin",
            "catalog": vendor,
            "file": path.name,
            "package_version": version("optiland"),
            "catalog_version": citation,
            "sha256": digest,
        },
        "nd_catalog": _number(specs.get("nd")),
        "vd_catalog": _number(specs.get("Vd")),
        "status": specs.get("glass_status"),
        "excluded_from_substitution": None,
        "cte_ppm_k": alpha * 1e6 if alpha is not None else None,
        "ignore_expansion": None,
        "relative_cost": None,
        "comment": data.get("COMMENTS"),
    }
    return m, meta


def _spectral_interval(material, property_name):
    r = material.spectral_range(property_name)
    return [x * 1000 for x in r] if r else None


def _inside(w, interval):
    return interval is not None and interval[0] <= w <= interval[1]


def material_properties(
    code,
    wavelengths,
    temperature_c=None,
    pressure_atm=1.0,
    thickness_mm=10.0,
    thermal_wavelength_nm=D_LINE,
):
    """Return independently auditable values and explicitly missing data."""
    errors = []
    result = {
        "code": code,
        "indices": [],
        "internal_transmission": [],
        "errors": errors,
        "nd": None,
        "vd": None,
        "dn_dt_per_k": None,
        "thermal_power_ppm_k": None,
        "thermal_temperature_c": temperature_c if temperature_c is not None else 20.0,
    }
    try:
        if code.lower().startswith("agf:"):
            meta = _agf_meta(code)
            result.update(meta)
            glass = agf.entry(code)
            result["dispersion_range_nm"] = [w * 1000 for w in glass.limits_um]
            it_rows = []
            for row in glass.transmission:
                try:
                    w, t, thickness = map(float, row)
                except ValueError:
                    errors.append("IT 表含无效数据")
                    it_rows = []
                    break
                if w == 0:
                    break
                if not (w > 0 and 0 <= t <= 1 and thickness > 0) or (
                    it_rows and w * 1000 <= it_rows[-1][0]
                ):
                    errors.append("IT 表含无效或不递增的数据")
                    it_rows = []
                    break
                it_rows.append([w * 1000, t, thickness])
            result["transmission_range_nm"] = (
                [it_rows[0][0], it_rows[-1][0]] if it_rows else None
            )
            result["transmission_source"] = "AGF IT"
            have_td = len(glass.thermal) == 7

            def n(w, t=None, p=1.0):
                return agf.indices(code, [w], t, p)[0]

            def transmission(w):
                if not _inside(w, result["transmission_range_nm"]):
                    raise ValueError("超出有效 IT 数据波段或无 IT 记录")
                return float(agf.transmittance(code, [w], thickness_mm)[0])
        else:
            material, meta = _builtin(code)
            result.update(meta)
            result["dispersion_range_nm"] = _spectral_interval(material, "n")
            result["transmission_range_nm"] = _spectral_interval(material, "k")
            result["transmission_source"] = "Optiland tabulated k"
            have_td = material._t0 is not None and np.any(material.thermdispcoef)

            def n(w, t=None, p=1.0):
                if not _inside(w, result["dispersion_range_nm"]):
                    raise ValueError("超出色散公式声明波段")
                if t is not None and not have_td:
                    raise ValueError("无热色散系数")
                value = float(
                    np.asarray(material.n(w / 1000, temperature=t, pressure=p)).item()
                )
                if not math.isfinite(value) or value < 1:
                    raise ValueError("折射率无效")
                return value

            def transmission(w):
                if not _inside(w, result["transmission_range_nm"]):
                    raise ValueError("超出实测 k 数据波段或无 k 表")
                k = float(np.asarray(material.k(w / 1000)).item())
                if not math.isfinite(k) or k < 0:
                    raise ValueError("k 无效")
                return math.exp(-4 * math.pi * k * thickness_mm * 1e6 / w)
    except (OSError, ValueError, ArithmeticError) as exc:
        errors.append(str(exc))
        result["indices"] = [None] * len(wavelengths)
        result["internal_transmission"] = [None] * len(wavelengths)
        return result

    standard = []
    for w in (D_LINE, F_LINE, C_LINE):
        try:
            standard.append(n(w))
        except (ValueError, ArithmeticError) as exc:
            standard.append(None)
            errors.append(f"{w:g} nm 标准谱线：{exc}")
    nd, nf, nc = standard
    result["nd"] = nd
    if all(v is not None for v in standard):
        if nf != nc:
            result["vd"] = (nd - 1) / (nf - nc)
        else:
            errors.append("F、C 线无色散，Vd 不定义")

    for w in wavelengths:
        try:
            result["indices"].append(n(w, temperature_c, pressure_atm))
        except (ValueError, ArithmeticError) as exc:
            result["indices"].append(None)
            errors.append(f"{w:g} nm 折射率：{exc}")
        try:
            result["internal_transmission"].append(transmission(w))
        except (ValueError, ArithmeticError) as exc:
            result["internal_transmission"].append(None)
            errors.append(f"{w:g} nm 内透射率：{exc}")
    if have_td:
        try:
            # Central derivative at declared ambient pressure, then thin-lens power.
            t = result["thermal_temperature_c"]
            w = thermal_wavelength_nm
            step = 0.1
            n0 = n(w, t, pressure_atm)
            derivative = (
                n(w, t + step, pressure_atm) - n(w, t - step, pressure_atm)
            ) / (2 * step)
            result["dn_dt_per_k"] = derivative
            alpha = result["cte_ppm_k"]
            if alpha is not None and n0 != 1 and not result["ignore_expansion"]:
                result["thermal_power_ppm_k"] = derivative / (n0 - 1) * 1e6 - alpha
            else:
                errors.append("缺少适用的线膨胀数据，无法求薄透镜热光焦度系数")
        except (ValueError, ArithmeticError) as exc:
            errors.append(f"热分析：{exc}")
    else:
        errors.append("无热色散系数，不能求热光焦度系数")
    return result


def _catalog_records(conflicts):
    """Resolve each AGF source once, including for full-catalog dispersion scans."""
    from optiland.materials import MaterialRegistry

    registry = MaterialRegistry.instance()
    for vendor in registry.list_catalogs("glass"):
        yield {
            "id": f"optiland:{vendor}",
            "catalog": vendor,
            "source": "Optiland",
            "origin": "builtin",
            "package_version": version("optiland"),
        }, dict.fromkeys(f"{vendor}:{name}" for name in registry.list_materials(vendor))
    for source in agf.catalogs(conflicts=conflicts).values():
        prefix = f"agf:{agf.catalog_code(source)}"
        yield {
            "id": prefix,
            **agf_provenance(source),
            **agf.catalog_validation(source),
        }, {f"{prefix}:{r['NM'][0]}": r for r in agf._records(source).values()}


def _inventory(include_codes=False, *, conflicts=None):
    items = []
    for meta, records in _catalog_records(conflicts):
        item = dict(meta, count=len(records))
        if include_codes:
            item["codes"] = list(records)
        items.append(item)
    return items


def match_glasses(lens: Lens, spec: GlassMatch, *, reference=None):
    """Rank working-line index differences. Only substitute evaluates the lens."""
    if spec.surface > len(lens.surfaces):
        raise ValueError(f"S{spec.surface} 超出当前镜头的面号范围。")
    surface = lens.surfaces[spec.surface - 1]
    if surface.is_mirror or surface.is_coordinate_break:
        raise ValueError(f"S{spec.surface} 不是透射面，请选择玻璃所在的入射面。")
    waves = tuple(lens.wavelengths)
    target = [surface.index(i) for i in range(len(waves))]
    if all(n == 1 for n in target):
        raise ValueError(f"S{spec.surface} 面后为空气，请选择有玻璃或数值折射率的面。")
    weights = list(lens.wavelength_weights or [1.0] * len(waves))
    if reference is not None:
        extra_weight = sum(weights) / len(weights)
        for wave, index in zip(*reference, strict=True):
            if wave not in waves:
                waves += (wave,)
                target.append(index)
                weights.append(extra_weight)
    weight_sum = sum(weights)
    env = lens.environment
    temperature = env.temperature_c if env else None
    pressure = env.pressure_atm if env else 1.0
    selected = spec.catalog.casefold() if spec.catalog else None
    original = surface.n.casefold() if isinstance(surface.n, str) else None
    conflicts, failures, ranked = {}, [], []
    excluded = unavailable = 0
    glass_code = TypeAdapter(Glass)
    found = False
    for meta, records in _catalog_records(conflicts):
        if selected and meta["id"].casefold() != selected:
            continue
        found = True
        for code, raw in records.items():
            if code.casefold() == original:
                continue
            if raw is not None and _excluded_from_substitution(raw["NM"]):
                excluded += 1
                continue
            try:
                glass_code.validate_python(code)
                if raw is None:
                    indices = glass_indices(code, waves, temperature, pressure)
                else:
                    entry = agf._entry(raw, code)
                    indices = agf._indices(entry, code, waves, temperature, pressure)
            except (ValueError, ArithmeticError) as exc:
                unavailable += 1
                if len(failures) < 10:
                    failures.append({"code": code, "reason": str(exc)})
                continue
            delta = [n - ref for n, ref in zip(indices, target, strict=True)]
            rms = math.sqrt(
                sum(w * d * d for w, d in zip(weights, delta, strict=True)) / weight_sum
            )
            ranked.append({
                "code": code,
                "indices": list(indices),
                "delta_n": delta,
                "delta_n_rms": rms,
                "max_abs_delta_n": max(map(abs, delta)),
            })
    if selected and not found:
        raise ValueError(conflicts.get(selected.removeprefix("agf:"), "未找到指定目录。"))
    ranked.sort(key=lambda row: (row["delta_n_rms"], row["max_abs_delta_n"], row["code"]))
    return {
        "surface": spec.surface,
        "catalog": spec.catalog,
        "original": surface.n,
        "wavelengths_nm": list(waves),
        "weights": weights,
        "environment": env.model_dump() if env else None,
        "reference_indices": target,
        "matches": len(ranked),
        "rows": ranked[:spec.limit],
        "excluded": excluded,
        "unavailable": unavailable,
        "failure_examples": failures,
        "conflicts": conflicts,
        "note": "按工作谱线加权 Δn RMS 排序。仅比较折射率，须另行复核整镜像质与约束。",
    }


def glass_catalog(spec: GlassCatalog):
    settings = spec.model_dump()
    conflicts = {}
    if spec.operation == "catalogs":
        return {
            "operation": spec.operation,
            "settings": settings,
            "catalogs": _inventory(conflicts=conflicts),
            "conflicts": conflicts,
        }
    inventory = _inventory(True, conflicts=conflicts) if spec.operation != "compare" else []
    if spec.operation == "compare":
        codes = spec.materials
        if not codes:
            raise ValueError("请指定至少一种材料；第一项用作替代材料对比基准。")
    else:
        if spec.catalog:
            inventory = [
                x for x in inventory if x["id"].casefold() == spec.catalog.casefold()
            ]
            if not inventory:
                raise ValueError(conflicts.get(spec.catalog.casefold().removeprefix("agf:"), "未找到指定目录。"))
        if spec.operation == "diagram" and not spec.catalog:
            raise ValueError("请先选择需要绘制玻璃图的目录。")
        q = spec.query.casefold().strip()
        codes = sorted(
            (
                code
                for item in inventory
                for code in item["codes"]
                if q in code.casefold()
            ),
            key=lambda code: (code.rsplit(":", 1)[-1].casefold() != q, code),
        )
    total = len(codes)
    if spec.operation == "browse":
        codes = codes[spec.offset : spec.offset + spec.limit]
    wavelengths = spec.wavelengths if spec.operation != "diagram" else []
    rows = [
        material_properties(
            code,
            wavelengths,
            spec.temperature_c,
            spec.pressure_atm,
            spec.thickness_mm,
            spec.thermal_wavelength_nm,
        )
        for code in codes
    ]
    if spec.operation == "compare":
        base = rows[0]
        for row in rows:
            delta = [
                a - b if a is not None and b is not None else None
                for a, b in zip(row["indices"], base["indices"], strict=True)
            ]
            row["delta_n"] = delta
            valid = [x for x in delta if x is not None]
            row["delta_n_rms"] = (
                math.sqrt(sum(x * x for x in valid) / len(valid))
                if len(valid) == len(delta) and valid
                else None
            )
            row["delta_vd"] = (
                row["vd"] - base["vd"]
                if row["vd"] is not None and base["vd"] is not None
                else None
            )
    return {
        "operation": spec.operation,
        "settings": settings,
        "matches": total,
        "rows": rows,
        "notes": [
            "nd、Vd 为目录基准条件 d/F/C 谱线的真实色散计算；目录参考数值另列。",
            "热光焦度系数为指定波长与恒压下均匀膨胀薄透镜 dln(Φ)/dT = (dn/dT)/(n−1) − CTE；不是整个系统的无热化保证。",
            "温度留空时折射率采用目录参考条件；热导数默认 20°C，差分 ±0.1°C。",
            "内透射率仅计算数据实际覆盖波段内指定厚度的材料吸收，不含界面反射；缺失数据为 null。",
            "材料状态、相对成本为目录记录而非采购保证；对比结果不自动判定整镜替代合格。",
        ],
    }
