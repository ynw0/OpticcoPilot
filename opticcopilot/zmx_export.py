"""将当前顺序设计交给 Optiland 的 Zemax 编码器，独立导出所需材料文件。"""

import math
import re
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .apertures import native_region
from .catalogs import BUILTIN_CATALOG_PREFIX, entry
from .materials_catalog import C_LINE, D_LINE, F_LINE
from .model import Lens, glass_indices, require_coaxial, require_transmissive
from .zemax_data import coatings, film_stack, film_table
from .zmx import MM_PER_UNIT, XY_POLY_ORDER, ZmxUnit
from .zmx_configurations import export_aperture, export_configurations
from .zmx_controls import TOROIDAL_PARAMS, export_controls
from .zmx_merit import export_merit


def export_attachments(export):
    """读取本次导出随附的玻璃目录和膜系文件。"""
    if export["attachments"]:
        with ZipFile(BytesIO(b64decode(export["zip"]))) as bundle:
            for name in export["attachments"]:
                yield name, bundle.read(name)


def _text(lines):
    return b"\xff\xfe" + ("\r\n".join(lines) + "\r\n").encode("utf-16-le")


def _one_line(value):
    return " ".join(value.replace("\0", "").splitlines()).strip()


def _numbers(values):
    return " ".join(format(float(v), ".17g") for v in values)


def _glass(value, attachments):
    """输出原始色散公式。常数介质用 n² 的零阶 Schott 公式，不猜测 Vd。"""
    if isinstance(value, list):
        if len(set(value)) != 1:
            raise ValueError("逐谱线折射率没有连续材料公式，请指定实际玻璃后导出。")
        value = value[0]
    if value == 1:
        return None, None
    if not isinstance(value, str):
        name = "C" + sha256(float(value).hex().encode()).hexdigest()[:10].upper()
        vendor = "OPCINDEX"
        attachments.setdefault(vendor, {})[name.casefold()] = [
            f"NM {name} 1 0 {value:.17g} 0 0 0 0",
            f"CD {value*value:.17g} 0 0 0 0 0", "LD 0.2 100",
        ]
        return vendor, dict(name=name)
    vendor, name = value.split(":")[-2:]
    vendor = vendor.removeprefix(BUILTIN_CATALOG_PREFIX)
    # _scoped_glasses 为避免覆盖本机 AGF 加的标识不能写到目标软件的 GCAT 中。
    scoped = re.fullmatch(r"ZAR_[0-9a-f]{12}_(.+)_[0-9a-f]{8}", vendor, re.IGNORECASE)
    if scoped:
        vendor = scoped[1]
    vendor = vendor.upper()
    if not re.fullmatch(r"[\w.-]+", vendor) or vendor in (".", ".."):
        raise ValueError(f"目录 {vendor} 无法表示为单个 GCAT 名称。")
    if value.startswith("agf:"):
        g = entry(value)
        records = [f"NM {g.name} {g.formula} 0 {g.nd or 0} {g.vd or 0} 0 0 0",
                   "CD "+_numbers(g.coefficients), "LD "+_numbers(g.limits_um)]
        if g.thermal:
            records.append("TD "+_numbers(g.thermal))
        records.extend("IT "+_numbers(t) for t in g.transmission)
        if attachments.setdefault(vendor, {}).setdefault(g.name.casefold(), records) != records:
            raise ValueError(f"{vendor} 中 {name} 有多个版本，请统一材料来源。")
        glass = dict(name=g.name)
        if g.nd and g.vd:
            glass.update(n=g.nd, V=g.vd)
        return vendor, glass
    nd, nf, nc = glass_indices(value, (D_LINE, F_LINE, C_LINE))
    return vendor, dict(name=name, n=nd, V=(nd-1)/(nf-nc)) if nf != nc else dict(name=name)


def _standard_stack(layers, wave):
    # 只在材料和物理厚度都匹配时保留系统膜系名称。变更主波长后仍按真实厚度导出。
    if not all(layer.material and not layer.material.startswith("zar:") for layer in layers):
        return None
    origin = "builtin" if layers[0].material.startswith("builtin:") else None
    if any(layer.material.startswith("builtin:") != bool(origin) for layer in layers):
        return None
    names = [layer.material.removeprefix("builtin:").upper() for layer in layers]
    for name, rows in coatings(origin)[1].items():
        if not rows or [r[0].upper() for r in rows] != names:
            continue
        try:
            stack = film_stack(name, wave, archive_id=origin)
        except ValueError:
            continue
        if len(stack) == len(layers) and all(
            math.isclose(a.thickness_nm, b["thickness_nm"], rel_tol=1e-12)
            for a, b in zip(layers, stack, strict=True)
        ):
            return name
    return None


def _film(layers, wave, index, materials, stacks):
    if not layers:
        raise ValueError("膜层为空。")
    name = _standard_stack(layers, wave) or f"OPCF{index}"
    rows = []
    for layer in layers:
        if layer.material:
            table = film_table(layer.material)
        else:
            table = [(wave/1000, layer.n, layer.k)]
        data = tuple(_numbers((w, n, -abs(k))) for w, n, k in table)
        key = materials.setdefault(data, f"OPCM{len(materials)+1}")
        rows.append(f"{key} {layer.thickness_nm/1000:.17g} 1")
    if name in stacks and stacks[name] != rows:
        name = f"OPCF{index}"
    stacks[name] = rows
    return name


def export_zmx(lens: Lens, line: int, unit: ZmxUnit = "MM", configurations=(), variables=(), operands=()):
    from optiland.fileio.zemax.model import ZemaxDataModel
    from optiland.fileio.zemax.writer.encoder import ZemaxFileEncoder
    from optiland.physical_apertures.radial import RadialAperture

    require_coaxial(lens, "当前 ZMX 导出", allow_toroidal=True, allow_freeform=True)
    require_transmissive(lens, "当前 ZMX 导出")
    if not 0 <= line < len(lens.wavelengths):
        raise ValueError("工作谱线超出镜头范围。")
    requested_line = line
    if lens.uses_fno:
        line = lens.working_fno_line
    if lens.field_type in ("paraxial_image_height", "real_image_height"):
        if lens.uses_fno and not lens.has_toroid and line != lens.field_reference_line:
            raise ValueError("ZMX 只有一个主波长。请统一像高与 F/# 参考波长，或先把视场换算到物方。")
        line = lens.field_reference_line
    scale = MM_PER_UNIT[unit]
    env = lens.environment
    distance = lens.object_distance_mm / scale if lens.object_distance_mm else None
    pts = lens.field_points()
    if lens.field_type == "angle":
        if distance:
            x_exp = [distance * math.tan(math.radians(vx)) for vx, _ in pts]
            y_exp = [distance * math.tan(math.radians(vy)) for _, vy in pts]
            ftyp_export_code = "1"
            opt_ftype = "object_height"
        else:
            x_exp = [vx for vx, _ in pts]
            y_exp = [vy for _, vy in pts]
            ftyp_export_code = "0"
            opt_ftype = "angle"
    else:
        x_exp = [vx / scale for vx, _ in pts]
        y_exp = [vy / scale for _, vy in pts]
        ftyp_export_code = {"object_height": "1", "paraxial_image_height": "2", "real_image_height": "3"}[lens.field_type]
        opt_ftype = "object_height" if distance else "angle"
    y = y_exp
    aperture, aperture_value = export_aperture(lens, scale)
    model = ZemaxDataModel(
        name=_one_line(lens.name),
        aperture={aperture: aperture_value},
        fields=dict(num_fields=len(y), type=opt_ftype, y=y,
                    weights=lens.field_weights or [1]*len(y)),
        wavelengths=dict(data=[w/1000 for w in lens.wavelengths], primary_index=line),
        surfaces={0: {"DISZ": distance or "INFINITY"}}, glass_catalogs=[],
    )
    notes = ["保留可映射的参数关系。优化边界、公差和会话仅保留在本地工程。"]
    if any(s.is_q for s in lens.surfaces):
        notes.append("Qbfs 和 Qcon 均按原生 QED_TYPE 写入 Q0–Q7，零值变量也保留。")
    if line != requested_line:
        reason = "视场像高" if lens.field_type.endswith("image_height") else "F/#"
        notes.append(f"为保留{reason}，主波长采用参考谱线 {lens.wavelengths[line]:g} nm。")
    if lens.uses_fno and lens.has_toroid:
        notes.append(f"FNUM 无方向字段。按 {lens.fno_axis.upper()}Z、{lens.wavelengths[lens.working_fno_line]:g} nm "
                     f"逐结构换算为固定入瞳直径，基准 {aperture_value * scale:.10g} mm。修改结构后不会联动 F/#。")
    if lens.aperture_type == "objectCone" and lens.cone_sampling == "angle":
        notes.append("OBNA 保留物方半锥角。等角度采样仅保存在本地工程，重新导入 ZMX 时采用等立体角。")
    if env:
        notes.append(f"全系统环境修正 {env.temperature_c:g} °C、{env.pressure_atm:g} atm。请核对目标目录的 TD 热色散数据。")
    if lens.aiming == "robust":
        notes.append("稳健瞄准映射为 Zemax 实光线瞄准，两者求解器不同。")
    if lens.polarization != "unpolarized" or lens.agf_absorption or any(s.coating == "ideal" for s in lens.surfaces):
        notes.append("本地偏振态、体吸收开关及理想界面透射设置未写入，需在目标软件复核能量。")
    catalogs, materials, stacks, film_names = {}, {}, {}, {}
    controls, steps = export_controls(lens, variables, line, scale, notes, configurations)
    previous = 1
    native_glasses = set()
    for i, s in enumerate(lens.surfaces, 1):
        # Optiland 编码器没有 QED_TYPE，用标准基底写公共字段，随后补入原生 XDAT。
        geom = {"surface_type": "standard"} if s.is_q else s.geometry()
        if i in steps:
            if s.is_q:
                raise ValueError(f"S{i} 的 A 系数拾取与 Q 型基函数不兼容。")
            geom = (dict(surface_type="odd_asphere", coefficients=[0, 0, *s.asphere]) if steps[i] == 1
                    else dict(surface_type="even_asphere", coefficients=[0, *s.asphere[1::2]]))
        if s.is_freeform:
            if s.is_zernike and s.zernike_type == "standard":
                raise ValueError(f"第 {i} 面采用 OSA/ANSI 排序的 Zernike，ZMX 原生仅支持 Noll (SZERNIKE) 与 Fringe (FZERNSAG)。")
            if s.is_polynomial and s.poly_coeffs.get("x0y0", 0.0):
                raise ValueError(f"第 {i} 面 XY 多项式包含常数项 x0y0，ZMX XPOLYNOM 仅支持 1 阶及以上项。")
            kind = "STANDARD"
        else:
            kind = {"standard":"STANDARD", "even_asphere":"EVENASPH", "odd_asphere":"ODDASPHE",
                    "toroidal":"TOROIDAL"}[geom["surface_type"]]
        row = dict(TYPE=kind, STOP=s.stop, CURV=scale/s.radius if s.radius else 0, DISZ=s.gap/scale,
                   DIAM=s.clear/scale, CONI=s.conic)
        if s.is_toroidal:
            from optiland.fileio.zemax.surfaces import get_handler

            raw = get_handler("TOROIDAL").format(SimpleNamespace(geometry=s.toroidal_geometry()))
            row["PARM_1"] = raw["PARM_1"]/scale
            for j in range(2, 9):
                row[f"PARM_{j}"] = raw[f"PARM_{j}"]*scale**(2*(j-1)-1)
        if s.apertures:
            region = s.apertures[0]
            if len(s.apertures) > 1 or region.shape == "polygon" or (region.rotation_deg and region.shape != "circle"):
                raise ValueError(f"第 {i} 面的组合、多边形或旋转孔径不能用单条原生 ZMX 孔径记录表达，请保存本地工程。")
            row["CLAP"] = native_region(region, scale)
        elif s.clear_mode == "fixed":
            row["CLAP"] = RadialAperture(s.clear/scale)
        if not s.is_freeform:
            for j, coefficient in enumerate(geom.get("coefficients", []), 1):
                power = 2*j if kind == "EVENASPH" else j
                row[f"PARM_{j}"] = coefficient * scale**(power-1)
        try:
            if env and not isinstance(s.n, str) and any(s.index(k) != 1 for k in range(len(lens.wavelengths))):
                raise ValueError("固定折射率介质没有 TD 热色散，不能导出启用温压修正的等价材料。")
            vendor, glass = _glass(s.n, catalogs)
            if vendor:
                if vendor not in model.glass_catalogs:
                    model.glass_catalogs.append(vendor)
                if isinstance(s.n, str) and not s.n.startswith("agf:"):
                    native_glasses.add((vendor, glass["name"]))
                row["GLAS"] = glass
            if s.coating == "film":
                layers = s.layers[::-1] if previous != 1 and s.n == 1 else s.layers
                film_names[i] = _film(layers, lens.wavelengths[line], i, materials, stacks)
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"第 {i} 面导出失败，{exc}") from exc
        previous = s.n
        model.surfaces[i] = row
    config_records = export_configurations(lens, configurations, scale, model.surfaces, controls)
    if config_records:
        notes.append("按基准及结构表顺序导出。镜组位移和跨结构拾取已展开，结构名称、权重和约束仅保存在本地工程。")
    model.surfaces[len(lens.surfaces)+1] = {}
    for vendor, name in native_glasses:
        if vendor in catalogs:
            raise ValueError(f"{vendor} 同时引用 Optiland 的 {name} 和外部 AGF，子集会遮蔽同名目录。请统一材料来源。")

    if any(s.apertures for s in lens.surfaces):
        notes.append("已写入面孔径和 DIAM。本地取孔径与净半口径外圆的交集，请在目标软件核对边界裁切。")
    # 0.7.0 原生编码器不写备注、膜系、瞄准和谱线权重，仅在对应记录补充。
    custom = any(name.startswith("OPCF") for name in stacks)
    dat = "OPCFILM.DAT" if custom else "COATING.DAT"
    lines = []
    face = {}
    for record in ZemaxFileEncoder(model).encode():
        key, *args = record.split()
        if key == "UNIT":
            record = " ".join(["UNIT", unit, *args[1:]])
        elif key == "FTYP" and args:
            record = "FTYP " + " ".join([ftyp_export_code, *args[1:]])
        elif key == "XFLN":
            record = "XFLN " + _numbers(x_exp)
        elif key == "YFLN":
            record = "YFLN " + _numbers(y_exp)
        elif key == "WAVM" and lens.wavelength_weights:
            weight = lens.wavelength_weights[int(args[0])-1]
            record = f"WAVM {args[0]} {args[1]} {weight:.17g}"
        elif key in ("FNUM", "OBNA") and lens.aperture_type in ("workingFNO", "objectCone"):
            record = f"{key} {args[0]} 1"
        elif key == "SURF":
            index = int(args[0])
            face = controls.get(index, {})
        elif key == "CURV" and "radius" in face:
            record = f'  CURV {args[0]} {face["radius"]} ""'
        elif key == "GLAS" and "n" in face:
            record = "  GLAS "+" ".join([args[0], face["n"], *args[3:]])
        elif key == "TYPE" and 1 <= index <= len(lens.surfaces) and lens.surfaces[index-1].is_q:
            record = "  TYPE QED_TYPE"
        elif key == "TYPE" and 1 <= index <= len(lens.surfaces) and lens.surfaces[index-1].is_freeform:
            s = lens.surfaces[index-1]
            zmx_type = "XPOLYNOM" if s.is_polynomial else ("SZERNIKE" if s.zernike_type == "noll" else "FZERNSAG")
            record = f"  TYPE {zmx_type}"
        elif key == "DIAM" and 1 <= index <= len(lens.surfaces):
            s = lens.surfaces[index-1]
            flag = "0" if s.clear_mode == "auto" else "1"
            record = f"  DIAM {args[0]} {flag}"
        lines.append(record)
        if key == "DIAM" and 1 <= index <= len(lens.surfaces):
            s = lens.surfaces[index-1]
            if s.mech is not None:
                lines.append(f"  MCSD {s.mech/scale:.16E} 1")
        if key == "DISZ" and "gap" in face:
            lines.append("  "+face["gap"])
        if key == "CONI" and "conic" in face:
            lines.append("  "+face["conic"])
        if key == "PARM" and face and (index in steps or lens.surfaces[index-1].is_toroidal):
            column = int(args[0])
            parameter = TOROIDAL_PARAMS[column-1] if lens.surfaces[index-1].is_toroidal else f"a{column*steps[index]}"
            if parameter in face:
                lines.append("  "+face[parameter])
        if key == "UNIT":
            lines.append("ENVD "+_numbers([env.temperature_c, env.pressure_atm, 1]) if env else "ENVD 20 1 0")
            lines.append(f"RAIM 0 {1 if lens.aiming == 'paraxial' else 2} 1 1 0 0 0 0 0 1")
            if stacks:
                lines.append("COFN "+dat+" SCATTER_PROFILE.DAT ABG_DATA.DAT PROFILE.GRD")
        elif key == "TYPE" and 1 <= index <= len(lens.surfaces):
            s = lens.surfaces[index-1]
            if s.comment:
                lines.append("  COMM "+_one_line(s.comment))
            if index in film_names:
                lines.append("  COAT "+film_names[index])
            # Optiland 省略零值，但有求解或变量的参数仍需要原始列。
            if abs(s.conic) <= 1e-16 and (s.conic or "conic" in face):
                lines.append(f"  CONI {s.conic:.16E}")
                if "conic" in face:
                    lines.append("  "+face["conic"])
            if s.is_q:
                terms = s.native_q(face)
                values = [int(s.surface_type == "qcon"), len(terms), s.norm_radius/scale, *(c/scale for c in terms)]
                for slot, value in enumerate(values, 1):
                    variable = int(f"q{slot-4}" in face)
                    lines.append(f'  XDAT {slot} {value:.16E} {variable} 0 1 0 0 ""')
            elif s.is_polynomial:
                norm_r_mm = s.norm_radius if s.norm_radius is not None else s.clear
                terms = {}
                for term_idx, (pi, pj) in enumerate(XY_POLY_ORDER, 1):
                    val = s.poly_coeffs.get(f"x{pi}y{pj}", 0.0)
                    if val:
                        c_zmx = (val / scale) if s.norm_radius is not None else (val * (norm_r_mm ** (pi + pj)) / scale)
                        terms[term_idx] = c_zmx
                max_term = max(terms, default=1)
                lines.append(f"  XDAT 1 {max_term} 0 0 0")
                lines.append(f"  XDAT 2 {norm_r_mm / scale:.16E} 0 0 0")
                for slot in range(1, max_term + 1):
                    lines.append(f"  XDAT {slot + 2} {terms.get(slot, 0.0):.16E} 0 0 0")
            elif s.is_zernike:
                norm_r_mm = s.effective_norm_radius
                max_term = max(len(s.zernike_coeffs), 1)
                lines.append(f"  XDAT 1 {max_term} 0 0 0")
                lines.append(f"  XDAT 2 {norm_r_mm / scale:.16E} 0 0 0")
                for slot, val in enumerate(s.zernike_coeffs, 1):
                    lines.append(f"  XDAT {slot + 2} {val / scale:.16E} 0 0 0")
            for parameter, code in face.items():
                if parameter.startswith("a") and not getattr(s, parameter):
                    column = TOROIDAL_PARAMS.index(parameter)+1 if s.is_toroidal else int(parameter[1:])//steps[index]
                    lines.extend([f"  PARM {column} 0", "  "+code])
    merit_records, merit_rows = export_merit(
        lens, operands, scale, line, configurations, notes, field_points=list(zip(x_exp, y_exp, strict=True))
    )
    raw = _text(lines + merit_records + config_records)
    if model.glass_catalogs:
        notes.append("请在目标软件确认 GCAT 目录版本与牌号。未附 AGF 的目录需由目标软件提供。")
    files = {vendor+".AGF": _text([line for rows in glasses.values() for line in rows])
             for vendor, glasses in catalogs.items()}
    if stacks:
        records = []
        for table, name in materials.items():
            records.extend(["MATE "+name, *table])
        for name, rows in stacks.items():
            records.extend(["COAT "+name, *rows])
        files[dat] = _text(records)
    result = dict(zmx=b64encode(raw).decode(), catalogs=model.glass_catalogs, attachments=list(files),
                  merit_rows=merit_rows, merit_count=len(merit_records),
                  configuration_count=1+len(configurations), controls={i: v for i, v in controls.items() if v},
                  unit=unit, primary_line=line, notes=notes, surfaces=len(lens.surfaces))
    if files:
        notes.append("附件只含本设计使用的材料与膜层。请在独立目录使用，勿覆盖原厂完整目录。")
        if custom or "OPCINDEX" in catalogs:
            notes.append("自定义膜系或常折射率介质依赖随附文件，单独的 ZMX 不含这些定义。")
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            for name, data in {"design.zmx": raw, **files}.items():
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
        result["zip"] = b64encode(stream.getvalue()).decode()
    return result
