"""ZMX 多重结构表与本地 Configuration 之间的固定光学值转换。"""

import math

from .design import Limits, Optimization, resolved_configurations
from .zmx_controls import TOROIDAL_PARAMS, column_parameter, parameter_scale


def _aperture(lens, scale):
    return lens.epd / scale if lens.aperture_type == "EPD" else lens.aperture_value


def export_aperture(lens, scale):
    if lens.uses_fno and lens.has_toroid:
        from .imaging import reference_epd

        return "EPD", reference_epd(lens) / scale
    kind = {"workingFNO": "imageFNO", "objectCone": "objectNA"}.get(lens.aperture_type, lens.aperture_type)
    return kind, _aperture(lens, scale)


def import_configurations(header, rows, lens, scale):
    """MNUM 的当前结构已经体现在 SURF 中。先核对，再把其他列转为相对增量。"""
    count, active = map(int, header["MNUM"][:2])
    if not 2 <= count <= 31 or not 1 <= active <= count:
        raise ValueError("MNUM 需要 2–31 个结构及有效的当前结构号。")
    columns = {j: dict(name=f"ZMX {j}", offsets=[]) for j in range(1, count+1) if j != active}
    operands = {}
    for line, key, args in header.get("mce", []):
        try:
            face, column = map(int, args[:2])
            value = float(args[2])
            param = int(args[4]) if key == "PRAM" else 0
        except (IndexError, ValueError) as exc:
            raise ValueError(f"第 {line} 行 {key} 面号、结构号或参数格式有误。") from exc
        if not math.isfinite(value) or not 1 <= column <= count:
            raise ValueError(f"第 {line} 行 {key} 结构号或参数值无效。")
        values = operands.setdefault((key, face, param), {})
        if column in values:
            raise ValueError(f"第 {line} 行 {key} 重复定义结构 {column}。")
        values[column] = value
    if not operands:
        raise ValueError("MNUM 未提供可转换的多重结构操作数。")
    for (key, face, param), values in operands.items():
        target = f"{key} S{face}"
        if len(values) != count:
            raise ValueError(f"{target} 未给出全部 {count} 个结构的值。")
        if key == "APER":
            reference = _aperture(lens, scale)
            if reference is None:
                raise ValueError("光阑浮动不能同时指定 APER。")
            factor = scale if lens.aperture_type == "EPD" else 1
            for j, cfg in columns.items():
                cfg["aperture"] = values[j] * factor
        else:
            if not 1 <= face <= len(lens.surfaces):
                raise ValueError(f"{target} 不属于可编辑的光学面。")
            base = lens.surfaces[face-1]
            if key == "CRVT":
                if base.radius is None or any(v == 0 for v in values.values()):
                    raise ValueError(f"{target} 涉及平面，无法表示为有限半径增量。")
                name, reference = "radius", scale / base.radius
                physical = {j: scale/v for j, v in values.items()}
            else:
                if key == "PRAM":
                    name = column_parameter(rows[face]["TYPE"][0].upper(), param)
                    factor = parameter_scale(name, scale)
                elif key == "THIC":
                    name, factor = "gap", scale
                else:  # CONN
                    name, factor = "conic", 1
                reference = base.parameter_value(name) / factor
                physical = {j: v*factor for j, v in values.items()}
            for j, cfg in columns.items():
                delta = physical[j] - base.parameter_value(name)
                cfg["offsets"].append(dict(surface=face, parameter=name, delta=delta))
        if not math.isclose(reference, values[active], rel_tol=1e-9):
            raise ValueError(f"{target} 在结构 {active} 中为 {values[active]:g}，与镜头记录 {reference:g} 不一致。")
    # 校验增量、各项边界和实际装配，保留固定结构，不虚构优化变量。
    limits = Limits(configurations=list(columns.values()))
    limits.check_configurations(lens)
    return Optimization(limits=limits)


def export_configurations(lens, configurations, scale, surfaces, controls):
    """解析拾取、镜组移动及求解，输出各结构实际参数。"""
    if not configurations:
        return []
    states = [lens]
    for cfg in resolved_configurations(configurations):
        design = cfg.build(lens)
        if design.environment != lens.environment or design.object_distance_mm != lens.object_distance_mm:
            raise ValueError(f"结构 {cfg.name} 改变了温压或物距，不能写入当前支持的结构表。")
        states.append(design)
    records = [f"MNUM {len(states)} 1"]
    row = 0

    def emit(key, face, values, param=0):
        nonlocal row
        if all(v == values[0] for v in values):
            return
        if face:
            field = (column_parameter(surfaces[face]["TYPE"], param) if key == "PRAM"
                     else {"THIC": "gap", "CRVT": "radius", "CONN": "conic"}[key])
            if field in controls[face]:
                if lens.is_solved(face, field):
                    return  # 已由镜头数据表中的求解联动，不能再由结构表重复控制。
                raise ValueError(f"S{face}.{field} 同时是共享变量和变化的结构参数，请分开导出。")
        row += 1
        for j, value in enumerate(values, 1):
            records.append(f'{key} {face} {j} {value:.16E} 0 {param} 0 {j} {row} 1 0 0 "" 0')

    emit("APER", 0, [export_aperture(state, scale)[1] for state in states])
    for i, group in enumerate(zip(*(state.surfaces for state in states), strict=True), 1):
        if any(s.apertures != group[0].apertures for s in group):
            raise ValueError(f"S{i} 的孔径或遮光随结构改变，当前 ZMX 导出不能保留。")
        if any(s.clear != group[0].clear for s in group):
            raise ValueError(f"S{i} 通光半径随结构改变，当前 ZMX 结构表不支持该变化。")
        emit("THIC", i, [s.gap/scale for s in group])
        emit("CRVT", i, [scale/s.radius if s.radius else 0 for s in group])
        emit("CONN", i, [s.conic for s in group])
        if group[0].is_toroidal:
            for column, name in enumerate(TOROIDAL_PARAMS, 1):
                factor = parameter_scale(name, scale)
                emit("PRAM", i, [s.parameter_value(name)/factor for s in group], column)
        elif any(s.asphere != group[0].asphere for s in group):
            surface = surfaces[i]
            step = 1 if surface["TYPE"] == "ODDASPHE" or any(any(s.asphere[::2]) for s in group) else 2
            if step == 1 and any(s.a9 or s.a10 for s in group):
                raise ValueError(f"S{i} 的 ODDASPHE 仅支持 A1–A8，不能写入含 A9 或 A10 的结构。")
            surface["TYPE"] = "ODDASPHE" if step == 1 else "EVENASPH"
            for power in range(step, min(8*step, 10)+1, step):
                values = [getattr(s, f"a{power}", 0) * scale**(power-1) for s in group]
                surface[f"PARM_{power//step}"] = values[0]
                emit("PRAM", i, values, power//step)
    if not row:
        raise ValueError("所有结构的可导出光学参数完全相同，请单独导出基准镜头。")
    return records
