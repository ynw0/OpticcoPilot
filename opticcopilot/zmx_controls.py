"""顺序 ZMX 参数关系。拾取字段与曲率倍率参照 Optiland 0.7 的 Zemax reader。

MAZH、EDGE 依据 OpticStudio 19.4 手册 312–313 页。数值由 Lens 的求解器重算。
"""


from .design import Optimization, initial


RECORDS = {"PZUP", "PKUP", "PPAR", "VDSZ", "VCON", "VPAR", "MAZH", "EDGE"}
TOROIDAL_PARAMS = ("radius_x", "a2", "a4", "a6", "a8", "a10", "a12", "a14")


def _asphere(row, number):
    kind = row["TYPE"][0].upper()
    power = number * (2 if kind == "EVENASPH" else 1)
    if kind not in ("EVENASPH", "ODDASPHE") or not 3 <= power <= 10:
        raise ValueError(f"{kind} 的参数 {number} 不能映射到 A3–A10。")
    return f"a{power}"


def _decode(key, args, i, rows, scale, primary):
    """返回本地参数、求解类型和参数。无法联动的求解明确标记为固定值。"""
    if key == "XDAT":
        n = int(args[0])-4
        count = next((float(v) for k, v, *_ in rows[i]["xdat"] if int(k) == 2), 0)
        if float(args[2]) != 1 or not 0 <= n < min(count, 8):
            raise ValueError(f"QED_TYPE 的 XDAT {args[0]} 只支持有效 Q0–Q7 的变量标记。")
        return f"q{n}", "variable", {}
    if key == "CURV":
        if int(args[1]) == 1:
            if float(args[0]) == 0:
                return "radius", "fixed", "平面曲率不能作为有限半径变量"
            return "radius", "variable", {}
        if int(args[1]) in (2, 11):
            mode = "slope" if int(args[1]) == 2 else "f_number"
            return "radius", "marginal_slope", dict(mode=mode, target=float(args[2]), wavelength_nm=primary)
        if int(args[1]) != 4:
            return "radius", "fixed", f"未支持曲率求解类型 {args[1]}"
        source, factor, column = int(args[2]), float(args[3]), int(args[4])
        if factor == 0:
            return "radius", "fixed", "零曲率倍率对应固定平面"
        parameter, factor, offset = "radius", 1/factor, 0
    elif key == "GLAS":
        if int(args[1]) == 3:
            return "n", "fixed", "玻璃替换只保留当前准确牌号"
        return "n", "material", {"source": int(args[2])}
    elif key == "PZUP":
        parameter = "gap"
        source, factor, offset, column = int(args[0]), float(args[1]), float(args[2])*scale, int(args[3])
    elif key == "PKUP":
        parameter, offset = "conic", 0
        source, factor, column = int(args[0]), float(args[1]), int(args[2])
    elif key == "PPAR":
        number, source = int(args[0]), int(args[1])
        parameter = _asphere(rows[i], number)
        if not 1 <= source < len(rows)-1 or _asphere(rows[source], number) != parameter:
            raise ValueError("非球面系数拾取要求源面与目标面的参数阶次相同。")
        factor, offset, column = float(args[2]), float(args[3])*scale**(1-int(parameter[1:])), int(args[4])
    elif key == "EDGE":
        target, height = float(args[0])*scale, float(args[1])*scale
        if height == 0:
            return "gap", "fixed", "零高度引用机械半径，不能用通光半径代替"
        return "gap", "edge", dict(target_mm=target, height_mm=height)
    elif key == "MAZH":
        height, zone = float(args[0])*scale, float(args[1])
        if i != len(rows)-2 or (zone == 0 and height != 0):
            return "gap", "fixed", "仅支持末面近轴零像高或指定瞳带的实光线像高"
        if zone == 0:
            return "gap", "paraxial_focus", dict(wavelength_nm=primary)
        return "gap", "ray_height", dict(wavelength_nm=primary, py=zone, target_mm=height)
    elif key == "VPAR":
        if rows[i]["TYPE"][0].upper() == "TOROIDAL":
            column = int(args[0])
            if not 1 <= column <= len(TOROIDAL_PARAMS):
                raise ValueError(f"无法映射环曲面第 {column} 列变量。")
            if column == 1 and not any(int(p[0]) == 1 and float(p[1]) for p in rows[i].get("parameters", [])):
                return "radius_x", "fixed", "X 方向平直，无法作为有限半径变量"
            return TOROIDAL_PARAMS[column-1], "variable", {}
        return _asphere(rows[i], int(args[0])), "variable", {}
    else:
        return {"VCON": "conic", "VDSZ": "gap"}[key], "variable", {}
    if column != 0:
        raise ValueError(f"暂不支持从第 {column} 列跨列拾取。")
    return parameter, "pickup", dict(source=source, factor=factor, offset=offset)


def import_controls(rows, scale, primary):
    rules, variables, entries = [], [], []
    for i, row in enumerate(rows):
        for line, key, args, raw in row.get("controls", []):
            if i == 0 or i == len(rows)-1:
                raise ValueError(f"第 {line} 行 {key} 不能控制物面或像面。")
            try:
                parameter, kind, data = _decode(key, args, i, rows, scale, primary)
            except (ValueError, IndexError, OverflowError) as exc:
                raise ValueError(f"第 {line} 行 S{i} {key} 参数无效，{exc}") from exc
            target = dict(surface=i, parameter=parameter)
            if kind == "variable":
                variables.append(target)
            elif kind != "fixed":
                rules.append(dict(target, kind=kind, **data))
            entries.append(dict(target, line=line, record=raw, kind=kind,
                                reason=data if kind == "fixed" else ""))
    return rules, variables, entries


def glass_tokens(rows, i):
    """膜层方向和裸面损耗也必须按拾取源的实际介质计算。"""
    seen = set()
    tokens = rows[i].get("GLAS")
    while tokens and len(tokens) > 1 and tokens[1] == "2":
        if i in seen:
            raise ValueError(f"材料拾取循环依赖 S{i}。")
        seen.add(i)
        i = int(tokens[2])
        if not 1 <= i < len(rows)-1:
            raise ValueError(f"材料拾取源 S{i} 不是光学面。")
        tokens = rows[i].get("GLAS")
    if tokens and len(tokens) > 1 and tokens[1] == "3":
        return [tokens[0], "0", *tokens[2:]]
    return tokens


def bind_variables(lens, plan, variables):
    if not variables:
        return plan
    result = Optimization(variables=variables, limits=plan.limits) if plan else Optimization(variables=variables)
    result.check_variables(lens)
    return result


def export_controls(lens, variables, line, scale, notes, configurations):
    """只保留在当前主波长和单位下有原生等价表达的关系。"""
    controls = {i: {} for i in range(1, len(lens.surfaces)+1)}
    primary = lens.wavelengths[line]
    initial(lens, variables)
    # 拾取两端须使用相同列号。联动面只有偶次项时沿用 EVENASPH，零值变量也保留列。
    terms = [r for r in lens.solves if r.parameter.startswith("a")]
    terms.extend(v for v in variables if v.parameter.startswith("a") and not lens.surfaces[v.surface-1].is_toroidal)
    faces = {r.surface for r in terms}
    faces.update(r.source for r in terms if getattr(r, "kind", None) == "pickup")
    for i in faces:
        if lens.surfaces[i-1].is_toroidal:
            raise ValueError(f"S{i} 的环曲面系数拾取暂不能写入 ZMX。")
    odd = (any(int(r.parameter[1:]) % 2 for r in terms)
           or any(any(lens.surfaces[i-1].asphere[::2]) for i in faces)
           or any(o.surface in faces and o.parameter in ("a3", "a5", "a7", "a9")
                  for cfg in configurations for o in cfg.offsets))
    step = 1 if odd else 2
    for rule in lens.solves:
        i, key = rule.surface, rule.parameter
        code = None
        if rule.kind == "material" and lens.surfaces[i-1].index(line) != 1:
            code = f"2 {rule.source}"
        elif rule.kind == "pickup" and rule.source_parameter in (None, key):
            src, factor, offset = rule.source, rule.factor, rule.offset
            if key == "radius" and not offset and factor:
                code = f"4 {src} {1/factor:.17g} 0"
            elif key == "conic" and not offset:
                code = f"PKUP {src} {factor:.17g} 0"
            elif key == "gap":
                code = f"PZUP {src} {factor:.17g} {offset/scale:.17g} 0"
            elif key.startswith("a"):
                power = int(key[1:])
                code = f"PPAR {power//step} {src} {factor:.17g} {offset*scale**(power-1):.17g} 0"
        elif rule.kind == "edge" and rule.height_mm is not None:
            code = f"EDGE {rule.target_mm/scale:.17g} {rule.height_mm/scale:.17g}"
        elif rule.kind == "marginal_slope" and rule.wavelength_nm == primary:
            code = f"{2 if rule.mode == 'slope' else 11} {rule.target:.17g} 0 0"
        elif rule.kind == "paraxial_focus" and rule.wavelength_nm == primary:
            code = "MAZH 0 0"
        elif (rule.kind == "ray_height" and rule.wavelength_nm == primary
              and not rule.field_deg and not rule.px and rule.py):
            code = f"MAZH {rule.target_mm/scale:.17g} {rule.py:.17g}"
        if code:
            controls[i][key] = code
        else:
            notes.append(f"S{i}.{key} 的 {rule.kind} 求解无法等价写出，已保留当前值。")
    if variables:
        for variable in variables:
            i, key = variable.surface, variable.parameter
            if lens.surfaces[i-1].is_toroidal and key in TOROIDAL_PARAMS:
                controls[i][key] = f"VPAR {TOROIDAL_PARAMS.index(key)+1}"
            elif key.startswith("q"):
                controls[i][key] = f"XDAT {int(key[1:])+4}"
            elif key.startswith("a"):
                controls[i][key] = f"VPAR {int(key[1:])//step}"
            elif key == "clear":
                notes.append(f"S{i} 通光半径变量仅导出当前口径。")
            else:
                controls[i][key] = {"radius": "1 0 0 0", "gap": "VDSZ 0 0", "conic": "VCON"}[key]
        notes.append("ZMX 只保存共享变量标记，优化上下限留在本地工程。")
    return controls, {i: step for i in faces}
