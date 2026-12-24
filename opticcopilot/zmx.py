"""把单配置顺序 ZMX 的当前几何值转换为本地镜头数据，无写入或宏执行。"""

import math
from pathlib import PurePosixPath

from pydantic import Field

from .catalogs import catalogs, search_agf
from .imaging import trace
from .model import Lens, Model
from .zemax_data import decode, files, film_stack, read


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
    header, surfaces, waves, omitted = {}, [], {}, set()
    current = header
    blocked = set("PZUP PKUP PPAR OBDC OBSC SQAP SQOB ELAP ELOB SPID USAP SCAT GARR "
                  "NSOH NSOA NSOP NSOPR NOBJ ZPLM PHAS".split())
    global_keys = set("MODE UNIT NAME FTYP ENPD FNUM OBNA FLOA GFAC GCAT XFLN YFLN XFLD "
                      "YFLD FWGN VDXN VDYN VCXN VCYN VANN PWAV ENVD RAIM MNUM".split())
    surface_keys = set("TYPE CURV DISZ GLAS STOP DIAM CONI COAT CLAP FLAP HIDE".split())
    for line, raw in enumerate(text.splitlines(), 1):
        words = raw.split()
        if not words:
            continue
        key, args = words[0].upper(), words[1:]
        if key in blocked:
            raise ValueError(f"第 {line} 行 {key} 暂无法转换，请使用原生工程分析。")
        if key == "SURF":
            if int(args[0]) != len(surfaces):
                raise ValueError(f"第 {line} 行面号不连续。")
            current = {}
            surfaces.append(current)
        elif key == "COFN":
            if args[0] != "QF":
                header["COFN"] = args
        elif key == "WAVM":
            slot = int(args[0])
            if slot in waves:
                raise ValueError(f"谱线 {slot} 重复。")
            waves[slot] = args
        elif key == "PARM":
            current.setdefault("parameters", []).append(args)
        elif key in global_keys or key in surface_keys:
            target = header if key in global_keys else current
            if key in target:
                raise ValueError(f"第 {line} 行 {key} 重复，不能确定当前值。")
            target[key] = args
        elif key in {"SCBD", "XAIM", "YAIM", "ZAIM"}:
            if any(_number(args, i) for i in range(len(args))):
                raise ValueError(f"第 {line} 行存在非零 {key}，本地轴对称模型不支持。")
        else:
            omitted.add(key)
    return header, surfaces, waves, sorted(omitted)


def _aperture(header):
    keys = [k for k in ("ENPD","FNUM","OBNA","FLOA") if k in header]
    if len(keys) != 1:
        raise ValueError("系统孔径缺失或不唯一。")
    key = keys[0]
    data = header[key]
    if key == "ENPD":
        return {"epd": _number(data)}
    if key == "FLOA":
        return {"aperture_type": "float_by_stop_size"}
    subtype = _number(data, 1) if len(data) > 1 else 0
    if subtype not in (0,1):
        raise ValueError(f"未知孔径子类型 {key} {subtype}。")
    types = ("imageFNO","workingFNO") if key == "FNUM" else ("objectNA","objectCone")
    return {"aperture_type": types[int(subtype)], "aperture_value": _number(data)}


def _material(tokens, allowed):
    if not tokens:
        return 1
    name = tokens[0]
    if len(tokens) > 1 and _number(tokens, 1) != 0:
        raise ValueError("不支持模型玻璃、拾取或材料求解。")
    if name.upper() == "AIR":
        return 1
    if name.upper() == "MIRROR":
        raise ValueError("不支持反射面。")
    matches = [code for code in search_agf(":"+name.casefold(), allowed)
               if code.rsplit(":",1)[1].casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f"{name} 在 GCAT 指定的 AGF 中匹配到 {len(matches)} 项，需唯一匹配。")
    return matches[0]


def _surface(row, allowed, primary, previous):
    kind = row["TYPE"][0].upper()
    if kind not in ("STANDARD", "EVENASPH", "ODDASPHE"):
        raise ValueError(f"不支持面型 {kind}。")
    if len(row.get("HIDE", [])) >= 6 and _number(row["HIDE"], 5):
        raise ValueError("文件包含被忽略的面。")
    curvature = _number(row["CURV"])
    clear = _number(row["DIAM"])
    for key in ("CLAP","FLAP"):
        if key in row:
            if _number(row[key]) != 0:
                raise ValueError("不支持环形遮拦。")
            clear = _number(row[key], 1)
    medium = _material(row.get("GLAS"), allowed)
    surface = dict(radius=1/curvature if curvature else None, gap=_number(row["DISZ"]),
                   stop="STOP" in row, clear=clear, n=medium, conic=_number(row.get("CONI", [0])))
    for record in row.get("parameters", []):
        v = _number(record, 1)
        if not v:
            continue
        power = int(record[0]) * (2 if kind == "EVENASPH" else 1)
        if kind == "STANDARD" or not 3 <= power <= 10:
            raise ValueError(f"不支持 {kind} 的第 {record[0]} 项非零系数。")
        surface["a"+str(power)] = v
    if row.get("COAT"):
        name = row["COAT"][0]
        if len(row["COAT"]) > 1:
            raise ValueError("无法转换自定义膜层参数。")
        surface.update(coating="film", layers=film_stack(name, primary, previous != 1 and medium == 1))
    else:
        surface["coating"] = "fresnel" if previous != medium else "ideal"
    return surface


def _prescription(header, rows, slots, fallback):
    if header["MODE"][0] != "SEQ" or header["UNIT"][0].upper() != "MM":
        raise ValueError("仅导入以 mm 为单位的顺序系统。")
    if int(header.get("MNUM", ["1"])[0]) != 1:
        raise ValueError("多配置工程须使用 OpticStudio 原生工具。")
    if len(rows) < 4:
        raise ValueError("需物面、至少两个光学面和像面。")
    for row in (rows[0],rows[-1]):
        if (row["TYPE"][0] != "STANDARD" or _number(row["CURV"])
                or any(k in row for k in ("GLAS","COAT","STOP"))):
            raise ValueError("仅支持空气中平面物面和像面。")
    if _number(header.get("GFAC", [0,0]),1):
        raise ValueError("本地导入不支持非均匀切趾。")
    env = header.get("ENVD")
    if env and (_number(env) != 20 or _number(env,1) != 1 or _number(env,2)):
        raise ValueError("AGF 导入只支持 20 ℃、1 atm、未启用环境折射率修正。")
    f = header["FTYP"]
    if int(f[1]) or (len(f) >= 7 and int(f[6])):
        raise ValueError("不支持物方远心或无焦像方。")
    nf, nw = int(f[2]), int(f[3])
    if not (1 <= nf <= 20 and 1 <= nw <= 12):
        raise ValueError("支持 1–20 个视场、1–12 条有效谱线。")
    for k in ("XFLN","XFLD","VDXN","VDYN","VCXN","VCYN","VANN"):
        if any(_column(header, k, nf, 0)):
            raise ValueError(f"非零 {k} 无法映射到当前轴对称视场。")
    field = _column(header, "YFLN" if "YFLN" in header else "YFLD", nf)
    distance = None if rows[0]["DISZ"][0] == "INFINITY" else _number(rows[0]["DISZ"])
    if int(f[0]) == 1 and distance and distance > 0:
        field = [math.degrees(math.atan(y/distance)) for y in field]
    elif int(f[0]) != 0 or distance is not None:
        raise ValueError("支持无穷远角度视场或有限共轭物高视场。")
    waves = [_number(slots[i], 1)*1000 for i in range(1,nw+1)]
    weights = [_number(slots[i], 2) for i in range(1,nw+1)]
    primary = int(header["PWAV"][0])-1
    if not 0 <= primary < nw:
        raise ValueError("主波长不在有效谱线范围内。")
    allowed = {v.casefold() for v in header.get("GCAT", [])}
    aiming = {"0":"paraxial", "1":"paraxial", "2":"iterative"}.get(header.get("RAIM", ["0","0"])[1])
    if not aiming:
        raise ValueError("无法识别光线瞄准模式。")
    surfaces = []
    for i, row in enumerate(rows[1:-1], 1):
        try:
            surfaces.append(_surface(row, allowed, waves[primary], surfaces[-1]["n"] if surfaces else 1))
        except (IndexError, KeyError, ValueError) as exc:
            raise ValueError(f"第 {i} 面转换失败，{exc}") from exc
    if any(row.get("COAT") for row in rows) and "COFN" in header:
        if header["COFN"][0].upper() != "COATING.DAT":
            raise ValueError("工程使用自定义膜系文件，仅能解析默认 COATING.DAT。")
    lens = Lens(name=" ".join(header.get("NAME", [])) or fallback, fields=field,
                field_weights=_column(header,"FWGN",nf,1), object_distance_mm=distance,
                wavelengths=waves, wavelength_weights=weights, surfaces=surfaces,
                polarization="unpolarized", aiming=aiming, **_aperture(header))
    return lens, primary


def convert(raw, fallback="ZMX"):
    if len(raw) > 16*1024*1024:
        raise ValueError("只接受不超过 16 MiB 的 ZMX 镜头数据。")
    try:
        header, rows, slots, omitted = _parse(decode(raw))
        lens, primary = _prescription(header, rows, slots, fallback)
    except (KeyError, IndexError, OverflowError) as exc:
        raise ValueError(f"ZMX 记录缺失或格式错误，{exc}") from exc
    return {
        "candidate": lens.model_dump(), "primary_line": primary,
        "lines": trace(lens, rings=8), "rings": 8,
        "source_coatings": [r.get("COAT", [None])[0] for r in rows[1:-1]],
        "omitted_records": omitted,
        "notes": [
            "仅转入当前几何值，固定半口径与膜层物理厚度。求解、变量、评价函数、公差与宏均不迁移。",
            "使用无偏振光。裸界面采用 Fresnel，未计玻璃体吸收。光线瞄准按本地引擎重建。",
            "玻璃使用 AGF 参考条件，膜材按 COATING.DAT 查表。转换结果需与原工程核对。"
        ],
    }
