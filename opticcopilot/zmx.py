"""把顺序 ZMX 的基准镜头与受支持的多重结构转换为本地工程数据，无写入或宏执行。"""

import math
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field

from .catalogs import BUILTIN_CATALOG_PREFIX, catalogs, search_agf
from .imaging import trace
from .materials_catalog import C_LINE, D_LINE, F_LINE
from .model import MAX_WAVELENGTHS, Environment, Lens, Model, glass_indices
from .zemax_data import BUILTIN_COATING, coating_source, decode, files, film_stack, read
from .zmx_configurations import import_configurations
from .zmx_controls import RECORDS, bind_variables, glass_tokens, import_controls
from .zmx_merit import MERIT_KEYS, import_merit


ZmxUnit = Literal["MM", "CM", "IN", "METER"]
MM_PER_UNIT = {"MM": 1.0, "CM": 10.0, "IN": 25.4, "METER": 1000.0}
REGION_KEYS = {"CLAP", "FLAP", "OBSC", "SQAP", "SQOB", "ELAP", "ELOB", "SPID"}


class LibraryQuery(Model):
    query: str = Field(default="", max_length=150)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=40, ge=1, le=100)


class Sample(Model):
    key: str = Field(min_length=1, max_length=512)


def library(spec):
    paths = files("Samples")
    keys = sorted(k for k in paths if spec.query.casefold() in k.casefold())
    return {"matches": len(keys), "total": len(paths), "catalogs": sorted(catalogs()),
            "items": keys[spec.offset:spec.offset+spec.limit]}


def sample(spec):
    source = files("Samples").get(spec.key)
    if source is None:
        raise ValueError("未登记该样例，请从 zemax_library 的结果中选择。")
    return convert(read(source), PurePosixPath(spec.key).stem)


def _number(tokens, i=0):
    try:
        value = float(tokens[i])
    except (IndexError, ValueError) as exc:
        raise ValueError(f"数值记录缺失或无效 {tokens[:5]}") from exc
    if not math.isfinite(value):
        raise ValueError("只允许物距使用 INFINITY。")
    return value


def _column(header, key, count, default=None):
    if key not in header and default is not None:
        return [default]*count
    return [_number(header.get(key, []), i) for i in range(count)]


def _parse(text):
    header, surfaces, waves, omitted = {}, [], {}, []
    current = header
    blocked = set("USAP SCAT GARR "
                  "NSOH NSOA NSOP NSOPR NOBJ ZPLM PHAS".split())
    global_keys = set("MODE UNIT NAME FTYP ENPD FNUM OBNA FLOA GFAC GCAT XFLN YFLN XFLD "
                      "YFLD FWGN VDXN VDYN VCXN VCYN VANN PWAV ENVD RAIM MNUM".split())
    surface_keys = REGION_KEYS | set("COMM TYPE CURV DISZ GLAS STOP DIAM MCSD CONI COAT OBDC HIDE".split())
    lines = text.splitlines()
    image_line = next((i for i in range(len(lines), 0, -1)
                       if lines[i-1].lstrip()[:5].upper().strip() == "SURF"), len(lines))
    non_merit = surface_keys | global_keys | RECORDS | {"POPS", "PARM", "XDAT", "BLNK"}
    tail = False
    for line, raw in enumerate(lines, 1):
        words = raw.split()
        if not words:
            continue
        key, args = words[0].upper(), words[1:]
        if key in ("TEMP", "PRES"):
            raise ValueError(f"第 {line} 行 {key} 为结构或局部环境操作数，不能用全局 ENVD 代替。")
        if key in blocked:
            raise ValueError(f"第 {line} 行 {key} 暂无法转换，请使用原生工程分析。")
        # 评价区位于像面数据之后、TOL/MNUM 之前。面内 PARM、POPS 等不属于评价行。
        if key in ("TOL", "MNUM"):
            tail = True
        if line > image_line and not tail and key not in non_merit and (
                key in MERIT_KEYS or len(args) == 10 or "merit" in header or not raw[0].isspace()):
            header.setdefault("merit", []).append((line, key, args, raw.strip()))
            continue
        if "mce" in header:
            if key in {"THIC", "CRVT", "CONN", "PRAM", "APER"}:
                header["mce"].append((line, key, args))
            elif key in {"MCOM", "NCOM", "BLNK"}:
                omitted.append(dict(line=line, keyword=key, text=raw.strip()))
            else:
                raise ValueError(f"第 {line} 行多重结构操作数 {key} 尚未映射。")
            continue
        if key == "MNUM":
            if not args or not args[0].isdigit():
                raise ValueError(f"第 {line} 行 MNUM 缺少有效结构数。")
            if int(args[0]) != 1:
                if len(args) < 2 or not args[1].isdigit():
                    raise ValueError(f"第 {line} 行 MNUM 缺少当前结构号。")
                header["mce"] = []
        if key in RECORDS or (len(args) > 1 and (
                (key == "CURV" and args[1] != "0") or (key == "GLAS" and args[1] in ("2", "3")))):
            if not surfaces:
                raise ValueError(f"第 {line} 行 {key} 缺少所属面。")
            current.setdefault("controls", []).append((line, key, args, raw.strip()))
            if key in RECORDS:
                continue
        if key == "SURF":
            if int(args[0]) != len(surfaces):
                raise ValueError(f"第 {line} 行面号不连续。")
            current = {}
            surfaces.append(current)
        elif key == "GCAT":
            if "GCAT" in header:
                raise ValueError(f"第 {line} 行 GCAT 重复。")
            header[key] = [t[:-4] if t.lower().endswith(".agf") else t
                           for t in (a.strip('"') for a in args)]
        elif key == "COFN":
            if args[0].upper() == "QF":
                header.setdefault("COFN", [args[1].strip('"')])
            else:
                header["COFN"] = [args[0].strip('"')]
        elif key == "WAVM":
            slot = int(args[0])
            if slot in waves:
                raise ValueError(f"谱线 {slot} 重复。")
            waves[slot] = args
        elif key == "PARM":
            current.setdefault("parameters", []).append(args)
        elif key == "XDAT":
            if current.get("TYPE", [""])[0].upper() == "QED_TYPE" and len(args) > 2 and _number(args, 2):
                current.setdefault("controls", []).append((line, key, args, raw.strip()))
            if current.get("TYPE", [""])[0].upper() == "TOROIDAL":
                if int(args[0]) != 2 and _number(args, 1):
                    raise ValueError(f"第 {line} 行 TOROIDAL 带有 Zernike 扩展，无法只用基底替代。")
            else:
                current.setdefault("xdat", []).append(args)
        elif key in global_keys or key in surface_keys:
            target = header if key in global_keys else current
            if key in target:
                raise ValueError(f"第 {line} 行 {key} 重复，不能确定当前值。")
            target[key] = args
        elif key in {"SCBD", "XAIM", "YAIM", "ZAIM"}:
            if any(_number(args, i) for i in range(len(args))):
                raise ValueError(f"第 {line} 行存在非零 {key}，本地轴对称模型不支持。")
        else:
            omitted.append(dict(line=line, keyword=key, text=raw.strip()))
    return header, surfaces, waves, omitted


def _aperture(header, scale):
    keys = [k for k in ("ENPD","FNUM","OBNA","FLOA") if k in header]
    if len(keys) != 1:
        raise ValueError("系统孔径缺失或不唯一。")
    key = keys[0]
    data = header[key]
    if key == "ENPD":
        return {"epd": _number(data)*scale}
    if key == "FLOA":
        return {"aperture_type": "float_by_stop_size"}
    subtype = _number(data, 1) if len(data) > 1 else 0
    if subtype not in (0,1):
        raise ValueError(f"未知孔径子类型 {key} {subtype}。")
    types = ("imageFNO","workingFNO") if key == "FNUM" else ("objectNA","objectCone")
    return {"aperture_type": types[int(subtype)], "aperture_value": _number(data)}


def _glass_catalogs(declared, catalog_aliases=None):
    """Resolve only the file's declared catalogs, preserving Zemax GCAT order."""
    from optiland.materials import MaterialRegistry

    order = list(dict.fromkeys(name.casefold() for name in declared))
    aliases = catalog_aliases or {}
    required = [aliases.get(name, name) for name in order]
    required.extend(BUILTIN_CATALOG_PREFIX + name for name in order if name not in aliases)
    external = catalogs(required)
    registry = MaterialRegistry.instance()
    native = {name.casefold(): name for name in registry.list_catalogs("glass")}
    def resolved_name(name):
        if name in aliases:
            return aliases[name]
        return name if name in external else BUILTIN_CATALOG_PREFIX + name

    external_matches = {resolved: {} for name in order
                        if (resolved := resolved_name(name)) in external}
    # 外部目录可能是只含部分牌号的新版 AGF。仅查同厂内置旧版，不跨厂代换。
    for name in order:
        bundled = BUILTIN_CATALOG_PREFIX + name
        if name not in aliases and bundled in external:
            external_matches.setdefault(bundled, {})
    for code in search_agf("", set(external_matches)):
        _, vendor, glass = code.split(":")
        external_matches[vendor.casefold()].setdefault(glass.casefold(), []).append(code)
    sources = []
    for name in order:
        resolved = resolved_name(name)
        if resolved in external_matches:
            source, matches = "AGF", external_matches[resolved]
        elif name in aliases:
            source, matches = "archive-no-match", {}
        elif name in native:
            vendor = native[name]
            source, matches = "Optiland", {}
            for glass in registry.list_materials(vendor):
                matches.setdefault(glass.casefold(), []).append(f"{vendor}:{glass}")
        else:
            source, matches = "unavailable", {}
        if resolved == name and name not in aliases and BUILTIN_CATALOG_PREFIX + name in external_matches:
            matches = {**external_matches[BUILTIN_CATALOG_PREFIX + name], **matches}
        record = {"catalog": name, "source": source, "materials": matches}
        if source == "AGF" and resolved.startswith(BUILTIN_CATALOG_PREFIX):
            record["origin"] = "builtin"
        sources.append(record)
    return sources


def _material(tokens, sources):
    if not tokens:
        return 1
    name = tokens[0]
    if len(tokens) > 1 and _number(tokens, 1) != 0:
        raise ValueError("不支持模型玻璃、拾取或材料求解。")
    if name.upper() == "AIR":
        return 1
    if name.upper() == "MIRROR":
        raise ValueError("不支持反射面。")
    matches = []
    for source in sources:
        codes = source["materials"].get(name.casefold(), [])
        if len(codes) > 1:
            raise ValueError(f"{name} 在 {source['catalog']} 目录中有重复定义。")
        matches.extend(codes)
    if not matches:
        declared = ", ".join(s["catalog"] for s in sources) or "未指定"
        unavailable = ", ".join(s["catalog"] for s in sources if s["source"] == "unavailable")
        extra = f"；缺少目录 {unavailable}" if unavailable else ""
        raise ValueError(f"{name} 在 GCAT ({declared}) 的 AGF/Optiland 厂家库中没有同名牌号{extra}。"
                         "请与 ZMX 一起选择原始 AGF，或配置 OPTILAND_AGF_PATH。不会替换成近似或模型玻璃。")
    # Zemax searches catalogs in the declared order. The native Optiland
    # reader additionally uses the GLAS line's nd/Vd to distinguish the
    # same name in different catalogs (for example F2 in Schott and Hikari).
    # Never search different glass names or construct a model glass.
    if len(matches) > 1 and len(tokens) >= 5:
        nd, vd = _number(tokens, 3), _number(tokens, 4)
        if nd > 1 and vd > 0:
            def distance(code):
                try:
                    n, nf, nc = glass_indices(code, (D_LINE, F_LINE, C_LINE))
                    v = (n - 1) / (nf - nc)
                    return (n - nd)**2 + ((v - vd)/100)**2
                except (ValueError, ArithmeticError):
                    return math.inf
            return min(matches, key=distance)
    return matches[0]


def _regions(row, scale, fixed_clear=None):
    keys = REGION_KEYS.intersection(row)
    offset = row.get("OBDC", [0, 0])
    x, y = _number(offset)*scale, _number(offset, 1)*scale
    if not keys and not (x or y):
        return []
    if len(keys) != 1:
        raise ValueError("孔径记录缺失或冲突，请核对 OBDC 和表面孔径类型。")
    key = keys.pop()
    args = row[key]
    if len(args) > 2 and _number(args, 2):
        raise ValueError(f"{key} 带有孔径拾取，当前仅支持独立设置的面孔径。")
    a, b = _number(args), _number(args, 1)
    region = dict(offset_x_mm=x, offset_y_mm=y,
                  operation="subtract" if key in ("OBSC", "SQOB", "ELOB") else "intersect")
    if key in ("CLAP", "FLAP", "OBSC"):
        if key == "FLAP":
            a = 0
        # 自动净半口径可重新求解，尺寸暂时相同的独立圆孔仍须保留。
        if key != "OBSC" and not (a or x or y) and b == fixed_clear:
            return []
        region.update(shape="circle", inner_mm=a*scale, radius_mm=b*scale)
    elif key == "SPID":
        region.update(shape="spider", width_mm=a*scale, arms=b)
    else:
        region.update(shape="rectangle" if key.startswith("SQ") else "ellipse",
                      half_x_mm=a*scale, half_y_mm=b*scale)
    return [region]


def _toroidal(row, scale):
    from optiland.fileio.zemax.surfaces import get_handler

    raw = {}
    for record in row.get("parameters", []):
        column, value = int(record[0]), _number(record, 1)
        if 1 <= column <= 8:
            raw[f"param_{column-1}"] = value
        elif value and column not in (0, 14):
            raise ValueError(f"无法转换 TOROIDAL 参数 {column} 的非零值。")
    geom = get_handler("TOROIDAL").parse(raw)
    rx = geom["radius_x"]
    terms = geom["toroidal_coeffs_poly_y"][:7]
    return dict(surface_type="toroidal", radius_x=None if math.isinf(rx) else rx*scale,
                **{f"a{2*i}": a*scale**(1-2*i) for i, a in enumerate(terms, 1)})


def _xy_poly_terms(max_degree=10):
    terms = []
    for d in range(1, max_degree + 1):
        for i in range(d, -1, -1):
            terms.append((i, d - i))
    return terms


XY_POLY_ORDER = _xy_poly_terms(10)


def _freeform(kind, row, scale):
    xdat = {}
    for record in row.get("xdat", []):
        slot = int(record[0])
        xdat[slot] = _number(record, 1)
    norm_r = xdat.get(2, 0.0) * scale
    if norm_r <= 0:
        raise ValueError(f"{kind} 缺少正的归一化半径 XDAT 2。")
    if kind == "XPOLYNOM":
        poly_coeffs = {}
        for slot, val in sorted(xdat.items()):
            if slot < 3 or not val:
                continue
            idx = slot - 3
            if idx >= len(XY_POLY_ORDER):
                raise ValueError(f"XPOLYNOM 的 XDAT {slot} 超出支持的 10 阶上限。")
            i, j = XY_POLY_ORDER[idx]
            poly_coeffs[f"x{i}y{j}"] = val * scale
        return dict(surface_type="polynomial", norm_radius=norm_r, poly_coeffs=poly_coeffs)
    zernike_type = "noll" if kind == "SZERNIKE" else "fringe"
    max_slot = max((slot for slot, val in xdat.items() if slot >= 3 and val), default=2)
    count = max_slot - 2
    if count > 66:
        raise ValueError(f"{kind} 非零项数 {count} 超出支持的 66 项上限。")
    coeffs = [xdat.get(k + 2, 0.0) * scale for k in range(1, count + 1)]
    return dict(surface_type="zernike", norm_radius=norm_r, zernike_type=zernike_type, zernike_coeffs=coeffs)


def _q_asphere(row, scale):
    """OpticStudio Q-Type Asphere 参数 13–115 对应文件 XDAT 1–103。"""
    if any(_number(p, 1) for p in row.get("parameters", [])):
        raise ValueError("QED_TYPE 带有无法映射的非零 PARM。")
    data = {}
    for record in row.get("xdat", []):
        slot = int(record[0])
        if not 1 <= slot <= 103 or slot in data:
            raise ValueError(f"QED_TYPE 的 XDAT {slot} 越界或重复。")
        data[slot] = _number(record, 1)
    if data.get(1) not in (0, 1):
        raise ValueError("QED_TYPE 的 XDAT 1 须为 0（Qbfs）或 1（Qcon）。")
    count = data.get(2, -1)
    if not 0 <= count <= 100 or count != int(count):
        raise ValueError("QED_TYPE 的 XDAT 2 须为 0 至 100 的整数项数。")
    if data.get(3, 0) <= 0:
        raise ValueError("QED_TYPE 缺少正的归一化半径 XDAT 3。")
    surface = dict(surface_type="qcon" if data[1] else "qbfs", norm_radius=data[3]*scale, q_count=int(count))
    for slot, value in data.items():
        if slot < 4 or not value:
            continue
        n = slot-4
        if n >= count or n >= 8:
            raise ValueError(f"QED_TYPE 非零 Q{n} 超出声明项数 {int(count)} 或本地 Q7 上限。")
        surface[f"q{n}"] = value*scale
    return surface


def _surface(row, sources, primary, previous, archive_id, scale, glass):
    kind = row["TYPE"][0].upper()
    if kind not in ("STANDARD", "EVENASPH", "ODDASPHE", "QED_TYPE", "TOROIDAL", "XPOLYNOM", "SZERNIKE", "FZERNSAG"):
        raise ValueError(f"不支持面型 {kind}。")
    if len(row.get("HIDE", [])) >= 6 and _number(row["HIDE"], 5):
        raise ValueError("文件包含被忽略的面。")
    curvature = _number(row["CURV"])
    diam_tokens = row["DIAM"]
    clear = _number(diam_tokens)
    if clear == 0 and ("CLAP" in row or "FLAP" in row):
        clear = _number(row.get("CLAP") or row["FLAP"], 1)
    clear_mode = "auto" if len(diam_tokens) > 1 and _number(diam_tokens, 1) == 0 else "fixed"
    apertures = _regions(row, scale, clear if clear_mode == "fixed" or "FLAP" in row else None)
    clear_mm = clear * scale
    medium = _material(glass, sources)
    surface = dict(comment=" ".join(row.get("COMM", [])), radius=scale/curvature if curvature else None,
                   gap=_number(row["DISZ"])*scale, stop="STOP" in row, clear=clear_mm, clear_mode=clear_mode,
                   n=medium, apertures=apertures, conic=_number(row.get("CONI", [0])))
    if "MCSD" in row:
        mcsd = _number(row["MCSD"]) * scale
        if mcsd > 0 and mcsd >= clear_mm - 1e-9:
            surface["mech"] = max(mcsd, clear_mm)
    if kind == "TOROIDAL":
        surface.update(_toroidal(row, scale))
    elif kind == "QED_TYPE":
        surface.update(_q_asphere(row, scale))
    elif kind in ("XPOLYNOM", "SZERNIKE", "FZERNSAG"):
        surface.update(_freeform(kind, row, scale))
    else:
        for record in row.get("parameters", []):
            v = _number(record, 1)
            if not v:
                continue
            power = int(record[0]) * (2 if kind == "EVENASPH" else 1)
            if kind == "STANDARD" or not 3 <= power <= 10:
                raise ValueError(f"不支持 {kind} 的第 {record[0]} 项非零系数。")
            # z_mm(r) = scale * z_source(r/scale)，A_p 的量纲为长度的 1-p 次方。
            surface["a"+str(power)] = v / scale**(power-1)
    surface["coating"] = "fresnel" if previous != medium else "ideal"
    if row.get("COAT"):
        name = row["COAT"][0]
        if len(row["COAT"]) > 1:
            raise ValueError("无法转换自定义膜层参数。")
        layers = film_stack(name, primary, previous != 1 and medium == 1, archive_id=archive_id)
        if layers:
            surface.update(coating="film", layers=layers)
    return surface


def _prescription(header, rows, slots, fallback, catalog_aliases=None, archive_id=None):
    if header["MODE"][0] != "SEQ":
        raise ValueError("仅导入顺序系统。")
    unit = header["UNIT"][0].upper()
    if unit not in MM_PER_UNIT:
        raise ValueError(f"无法识别镜头长度单位 {unit}，支持 MM、CM、IN 和 METER。")
    scale = MM_PER_UNIT[unit]
    if len(rows) < 4:
        raise ValueError("需物面、至少两个光学面和像面。")
    for row in (rows[0],rows[-1]):
        if _regions(row, scale):
            raise ValueError("物面和像面上的孔径不能映射到中间光学面。")
        if (row["TYPE"][0] != "STANDARD" or _number(row["CURV"])
                or any(k in row for k in ("GLAS","COAT","STOP"))):
            raise ValueError("仅支持空气中平面物面和像面。")
    if _number(header.get("GFAC", [0,0]),1):
        raise ValueError("本地导入不支持非均匀切趾。")
    env = header.get("ENVD", [20, 1, 0])
    temperature, pressure, adjust = (_number(env, i) for i in range(3))
    if adjust not in (0, 1):
        raise ValueError("ENVD 的折射率修正开关必须为 0 或 1。")
    environment = Environment(temperature_c=temperature, pressure_atm=pressure) if adjust else None
    f = header["FTYP"]
    if int(f[1]) or (len(f) >= 7 and int(f[6])):
        raise ValueError("不支持物方远心或无焦像方。")
    nf, nw = int(f[2]), int(f[3])
    if not (1 <= nf <= 20 and 1 <= nw <= MAX_WAVELENGTHS):
        raise ValueError(f"支持 1–20 个视场、1–{MAX_WAVELENGTHS} 条有效谱线。")
    for k in ("VDXN","VDYN","VCXN","VCYN","VANN"):
        if any(_column(header, k, nf, 0)):
            raise ValueError(f"非零渐晕因子 {k} 暂不支持直接导入。")
    field_x_raw = _column(header, "XFLN" if "XFLN" in header else "XFLD", nf, 0)
    field_y_raw = _column(header, "YFLN" if "YFLN" in header else "YFLD", nf, 0)
    distance = None if rows[0]["DISZ"][0].upper() == "INFINITY" else _number(rows[0]["DISZ"])
    if distance is not None:
        distance *= scale
    ftyp_code = int(f[0])
    ftyp_map = {0: "angle", 1: "object_height", 2: "paraxial_image_height", 3: "real_image_height"}
    if ftyp_code not in ftyp_map:
        raise ValueError(f"暂不支持 ZMX 视场类型 FTYP={ftyp_code}。")
    field_type = ftyp_map[ftyp_code]
    if field_type == "object_height" and (distance is None or distance <= 0):
        raise ValueError("物高视场需要正的有限物距。")
    if field_type == "angle":
        field_x = field_x_raw
        field = field_y_raw
    else:
        field_x = [v * scale for v in field_x_raw]
        field = [v * scale for v in field_y_raw]
    fields_x = field_x if any(v != 0 for v in field_x) else None
    waves = [round(_number(slots[i], 1) * 1000, 9) for i in range(1, nw + 1)]
    weights = [_number(slots[i], 2) for i in range(1,nw+1)]
    primary = int(header["PWAV"][0])-1
    if not 0 <= primary < nw:
        raise ValueError("主波长不在有效谱线范围内。")
    sources = _glass_catalogs(header.get("GCAT", []), catalog_aliases) if any(row.get("GLAS") for row in rows) else []
    aiming = {"0":"paraxial", "1":"paraxial", "2":"iterative"}.get(header.get("RAIM", ["0","0"])[1])
    if not aiming:
        raise ValueError("无法识别光线瞄准模式。")
    if not archive_id and any(row.get("COAT") for row in rows):
        filename = header.get("COFN", ["COATING.DAT"])[0]
        if filename.upper() != "COATING.DAT":
            raise ValueError(f"请将 {filename} 与 ZMX 一起选择导入。")
        if coating_source()[0] == BUILTIN_COATING:
            archive_id = "builtin"
    rules, variables, controls = import_controls(rows, scale, waves[primary])
    surfaces, errors = [], []
    previous = 1
    for i, row in enumerate(rows[1:-1], 1):
        try:
            surface = _surface(row, sources, waves[primary], previous, archive_id, scale, glass_tokens(rows, i))
            # 无穷远入射参考平面到紧邻光阑为纯空气直线段，由光阑外圆反投影有效包络。
            if (i == 1 and surface["clear"] == 0 and distance is None and "STOP" in rows[2]
                    and surface["n"] == 1 and not surface["apertures"] and "COAT" not in row
                    and row["TYPE"][0].upper() == "STANDARD" and not surface["radius"]):
                edge = _number(rows[2]["DIAM"])*scale
                if edge > 0:
                    surface.update(clear=math.nextafter(edge+surface["gap"]*math.tan(math.radians(max(field))), math.inf),
                                   clear_mode="auto")
            surfaces.append(surface)
            previous = surface["n"]
        except (IndexError, KeyError, ValueError) as exc:
            errors.append(f"第 {i} 面转换失败，{exc}")
    if errors:
        raise ValueError("\n".join(errors))
    lens = Lens(name=" ".join(header.get("NAME", [])) or fallback, field_type=field_type,
                fields=field, fields_x=fields_x, field_reference_line=primary,
                field_weights=_column(header,"FWGN",nf,1), object_distance_mm=distance,
                wavelengths=waves, wavelength_weights=weights, surfaces=surfaces, solves=rules,
                working_fno_line=primary,
                polarization="unpolarized", aiming=aiming, environment=environment, **_aperture(header, scale))
    for entry in controls:
        face, key = entry["surface"], entry["parameter"]
        entry["before"] = rows[face]["GLAS"][0] if key == "n" else surfaces[face-1].get(key, 0)
        entry["after"] = getattr(lens.surfaces[face-1], key)
    return lens, primary, sources, variables, controls


def convert(raw, fallback="ZMX", *, catalog_aliases=None, archive_id=None):
    if len(raw) > 16*1024*1024:
        raise ValueError("只接受不超过 16 MiB 的 ZMX 镜头数据。")
    try:
        header, rows, slots, omitted = _parse(decode(raw))
        lens, primary, sources, variables, controls = _prescription(header, rows, slots, fallback, catalog_aliases, archive_id)
        unit = header["UNIT"][0].upper()
        plan = import_configurations(header, rows, lens, MM_PER_UNIT[unit]) if "mce" in header else None
        plan = bind_variables(lens, plan, variables)
    except (KeyError, IndexError, OverflowError) as exc:
        raise ValueError(f"ZMX 记录缺失或格式错误，{exc}") from exc
    glass_sources = [
        {"surface": i, "requested": row.get("GLAS", ["AIR"])[0],
         "indices": [surface.index(j) for j in range(len(lens.wavelengths))],
         "resolved": surface.n, "source": ("AGF" if surface.n.startswith("agf:") else "Optiland")
         if isinstance(surface.n, str) else "air",
         **({"origin": "builtin"} if isinstance(surface.n, str) and
            surface.n.startswith("agf:builtin-") else {})}
        for i, (row, surface) in enumerate(zip(rows[1:-1], lens.surfaces, strict=True), 1)
    ]
    catalog_sources = [{k: v for k, v in s.items() if k != "materials"} for s in sources]
    notes = [
        "保留已映射的求解和变量标记，固定半口径与膜层物理厚度。公差与宏不迁移。",
        "使用无偏振光。裸界面采用 Fresnel，未计玻璃体吸收。光线瞄准按本地引擎重建。",
        "玻璃按 GCAT 原始目录顺序：原始 AGF 优先，其次系统内置 AGF，同目录均无 AGF 时使用 Optiland 厂家库；同名跨目录以 GLAS nd/Vd 辅助识别。未使用模型或近似替代玻璃。",
        ("膜材按存档内原始膜系文件查表。" if archive_id else "膜材按 COATING.DAT 查表。")+"转换结果需与原工程核对。",
    ]
    masked = [f"S{i}" for i, s in enumerate(lens.surfaces, 1) if s.apertures]
    if not _number(rows[1]["DIAM"]) and "STOP" in rows[2] and not lens.surfaces[0].apertures and not REGION_KEYS.intersection(rows[1]):
        notes.append(f"S1 入射参考平面 DIAM 为零，按全视场和 S2 光阑反投影为自动净半口径 {lens.surfaces[0].clear:g} mm。修改视场或光阑后请重新计算自动口径。")
    if masked:
        notes.append("、".join(masked)+" 的面孔径与 DIAM 外圆同时裁切光线。可在面属性预览，并在镜面足迹核对。")
    for i, (row, s) in enumerate(zip(rows[1:-1], lens.surfaces, strict=True), 1):
        if "FLAP" in row and s.apertures:
            notes.append(f"S{i} 的偏心或异径 FLAP 按文件当前半径导入，调整净半口径时不联动。")
    plan, merit = import_merit(header, lens, plan, MM_PER_UNIT[unit], primary, omitted, notes)
    if any(s.is_q for s in lens.surfaces):
        notes.append("QED_TYPE 的基底、归一化半径、Q0–Q7 和系数变量已按 XDAT 转换。Q 系数以 mm 表示。")
    if lens.has_toroid:
        notes.append("TOROIDAL 保留 X 旋转半径与 Y 基底及偶次项。请用 EFLX、EFLY 指定方向焦距，用 RMSX、RMSY 控制线焦宽度。")
        if lens.uses_fno:
            notes.append("FNUM 未指定方向，按主波长 YZ 截面定义孔径。请在系统参数核对 F/# 方向和入瞳直径。")
    if lens.has_freeform:
        notes.append("已保留 XPOLYNOM / SZERNIKE / FZERNSAG 自由曲面及归一化半径；Zernike 有效域为单位圆盘 r ≤ 归一化半径。")
    if variables:
        notes.append(f"已保留 {len(variables)} 个共享变量。请在优化表中填写上下限后执行优化。")
    for item in controls:
        if item["reason"]:
            notes.append(f"第 {item['line']} 行 S{item['surface']} 按固定值导入，{item['reason']}。")
    if "mce" in header:
        notes.append(f"结构 {header['MNUM'][1]} 为基准，其余 {len(plan.limits.configurations)} 个结构已转为固定增量。预览只追迹基准。")
    if unit != "MM":
        notes.append(f"原单位 {unit}，每单位 {MM_PER_UNIT[unit]:g} mm。几何尺寸和非球面系数已换算。")
    if lens.environment:
        env = lens.environment
        notes.append(f"按 {env.temperature_c:g} °C、{env.pressure_atm:g} atm 修正相对折射率。未额外缩放镜片尺寸。")
    elif "ENVD" in header and (_number(header["ENVD"]) != 20 or _number(header["ENVD"], 1) != 1):
        notes.append("原 ENVD 已关闭环境修正，未启用记录中的非默认温压。")
    if any((layer.material or "").startswith("builtin:") for s in lens.surfaces for layer in s.layers):
        notes.append("使用内置示例 COATING.DAT。原工程若修改过同名膜系，请随文件附上原始 DAT。")
    if any(s.get("origin") == "builtin" for s in glass_sources):
        notes.append("使用系统内置 AGF 厂家版本，可能与原工程 AGF 版本不同；请核对材料折射率。")
    if any(s["source"] == "Optiland" for s in glass_sources):
        notes.append("使用了 Optiland 内置厂家色散，可能与原工程 AGF 版本不同；请核对材料牌号和折射率。")
    missing = [s["catalog"] for s in catalog_sources if s["source"] == "unavailable"]
    if missing:
        notes.append("未提供 GCAT 目录：" + "、".join(missing) + "。可能影响同名材料的优先顺序，请核对原工程目录。")
    try:
        lines = trace(lens, rings=8)
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        lines = []
        notes.append(f"文件已转换，实光线预览失败，{exc}")
    return {
        "candidate": lens.model_dump(), "primary_line": primary,
        "candidate_plan": plan.model_dump() if plan else None,
        "controls": controls, "merit_conversion": merit,
        "active_configuration": int(header["MNUM"][1]) if "mce" in header else 1,
        "source_unit": unit, "mm_per_unit": MM_PER_UNIT[unit],
        "source_environment": header.get("ENVD"),
        "glass_sources": glass_sources, "catalog_sources": catalog_sources,
        "lines": lines, "rings": 8,
        "source_coatings": [r.get("COAT", [None])[0] for r in rows[1:-1]],
        "omitted_records": sorted({o["keyword"] for o in omitted}),
        "unmapped_lines": omitted,
        "notes": notes,
    }
