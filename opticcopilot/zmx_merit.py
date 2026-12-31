"""顺序评价操作数转换。字段顺序取自 ZMX Samples，定义见 OpticStudio 19.4
帮助「优化操作数」「操作数的权重」。本地评价值为残差平方和，保留逐行相对权重。
"""

import math

from .design import MAX_OPERANDS, Limits, Operand, Optimization
from .zos_runner import zemax_normalized_fields


_DIMENSIONS = {"CT": "GAP", "CV": "CURV", "CO": "CONIC"}
_RELATIONS = {"VA": "=", "GT": ">=", "LT": "<="}
_FACE = {prefix+suffix: (metric, relation)
         for prefix, metric in _DIMENSIONS.items() for suffix, relation in _RELATIONS.items()}
_RAYS = {"REAX": "REAX", "REAY": "REAY", "REAR": "REAR", "REAA": "REAA",
         "REAB": "REAB", "REAC": "REAC", "RAID": "AOI"}
_CODES = {**_RAYS, "YNIP": "YNIP", "EFFL": "EFL", "EFLX": "EFLX", "EFLY": "EFLY",
          "TOTR": "TTL", "ISFN": "FNO", "EPDI": "EPD", "WFNO": "WFNO"}
_PRIMARY = {"ISFN", "EPDI", "EFLX", "EFLY", "WFNO"}
MERIT_KEYS = set(_CODES) | set(_FACE) | {"DMFS", "CONF"}


def _factor(metric, scale):
    if metric in ("GAP", "TTL", "YNIP", "EFL", "EFLX", "EFLY", "EPD", "REAX", "REAY", "REAR"):
        return scale
    return 1/scale if metric == "CURV" else 1.0


def _field_selector(lens, index):
    return {"field_number": index+1} if lens.has_2d_fields else {"field_deg": lens.fields[index]}


def _axis(lens):
    if (0., 0.) not in lens.field_points():
        raise ValueError("WFNO 需要轴上场点 (0, 0)")
    return lens.field_points().index((0., 0.))


def _decode(lens, code, args, scale, primary):
    if code in {"TRAC", "TRCX", "TRCY"}:
        raise ValueError("质心参考需按原评价表整组追迹，不能逐行替代")
    if code == "REAZ":
        raise ValueError("原生 REAZ 为面局部 Z，本地 REAZ 为全局 Z")
    if code not in _CODES and code not in _FACE:
        raise ValueError("尚未映射该操作数")
    if len(args) != 10:
        raise ValueError("需要原生十列操作数记录")
    face, wave = map(int, args[:2])
    hx, hy, px, py, target, weight, flag1, flag2 = map(float, args[2:])
    if flag1 or flag2:
        raise ValueError("未映射末尾非零控制标记")
    if weight < 0:
        raise ValueError("负权重为拉格朗日约束，不能改成普通权重")
    params = {}
    if code in _FACE:
        metric, relation = _FACE[code]
        if not 1 <= face <= len(lens.surfaces):
            raise ValueError(f"S{face} 不是可用光学面")
        params.update(surface=face, relation=relation)
    else:
        metric = _CODES[code]
    if lens.has_toroid and code in ("EFFL", "ISFN", "YNIP"):
        raise ValueError(f"含环曲面的镜头不能按单轴 {code} 评价")
    if code in ("EFLX", "EFLY") and (face != 1 or wave != len(lens.surfaces) or hx or hy or px or py):
        raise ValueError(f"{code} 仅映射第 1 面到末光学面的整组焦距")
    if code == "WFNO":
        # OpticStudio Samples / sc_asphere1.zmx 的 WFNO 没有面、视场、波长或瞳坐标参数。
        if any((face, wave, hx, hy, px, py)):
            raise ValueError("WFNO 仅映射无附加参数的轴上主波长工作 F/#")
        params.update(_field_selector(lens, _axis(lens)))
    if code in _PRIMARY:
        params["wavelength_nm"] = lens.wavelengths[primary]
    if code == "YNIP":
        if not 1 <= face <= len(lens.surfaces):
            raise ValueError(f"YNIP 需要指定光学面，当前 S{face}")
        if hx or hy or px or py:
            raise ValueError("YNIP 未映射额外的非零参数")
        params["surface"] = face
    if code in _RAYS or code in ("EFFL", "YNIP"):
        if not 1 <= wave <= len(lens.wavelengths):
            raise ValueError(f"需明确指定有效谱线，当前 Wave={wave}")
        params["wavelength_nm"] = lens.wavelengths[wave-1]
    if code in _RAYS:
        image = len(lens.surfaces)+1
        if not 1 <= face <= image:
            raise ValueError(f"无法定位 S{face} 的光线")
        fields = [i for i, (x, y) in enumerate(zemax_normalized_fields(lens.field_points()))
                  if math.isclose(x, hx, abs_tol=1e-10) and math.isclose(y, hy, abs_tol=1e-10)]
        if len(fields) != 1:
            raise ValueError(f"归一化视场 ({hx:g}, {hy:g}) 不能唯一对应现有视场")
        params.update(surface=None if face == image else face, px=px, py=py, **_field_selector(lens, fields[0]))
    factor = _factor(metric, scale)
    return Operand(metric=metric, target=target*factor, weight=weight, scale=factor, **params)


def import_merit(header, lens, plan, scale, primary, omitted, notes):
    """整表可转换才自动采用。部分映射仅供用户逐行复核，不改变原有候选方案。"""
    rows, mapped = [], []
    for line, code, args, text in header.get("merit", []):
        row = dict(line=line, record=text, code=code)
        try:
            if "mce" in header or code == "CONF":
                raise ValueError("结构专属评价行不能直接应用于所有结构")
            if code == "DMFS" and len(args) == 10 and not any(map(float, args)):
                continue  # 默认评价区分隔行，保留其后操作数的顺序。
            if code in _RAYS and lens.has_2d_fields and any(map(float, header["FTYP"][4:])):
                raise ValueError("二维光线操作数仅映射默认径向归一化的视场表")
            op = _decode(lens, code, args, scale, primary)
            row["operand"] = op.model_dump()
            mapped.append(op)
        except ValueError as exc:
            row["reason"] = str(exc)
            omitted.append(dict(line=line, keyword=code, text=text))
        rows.append(row)
    if not rows:
        return plan, None
    omitted.sort(key=lambda item: item["line"])
    active = len(rows) == len(mapped) and len(mapped) <= MAX_OPERANDS
    if active:
        plan = plan or Optimization()
        plan.limits.operands = mapped
        notes.append(f"已采用 {len(mapped)} 行评价操作数。按本地残差平方和计算，零权重仅监视。")
    else:
        reason = f"超过 {MAX_OPERANDS} 行" if len(mapped) > MAX_OPERANDS else "含未映射操作数"
        notes.append(f"评价表{reason}，未自动采用。可独立换算 {len(mapped)}/{len(rows)} 行。")
    return plan, dict(rows=rows, active=active, mapped=len(mapped), limit=MAX_OPERANDS)


def _encode(lens, op, scale, primary, field_coords):
    if op.hard:
        raise ValueError("本地硬约束不能改写成软目标")
    if op.metric in _DIMENSIONS.values():
        code = next(k for k, pair in _FACE.items() if pair == (op.metric, op.relation))
    else:
        code = next((k for k, metric in _CODES.items() if metric == op.metric), None)
        if code is None or op.relation != "=":
            raise ValueError("没有等价的独立原生操作数")
    if code == "WFNO":
        if tuple(op.field_indices(lens)) != (_axis(lens),):
            raise ValueError("WFNO 需要限定为轴上视场，不能把离轴或多场约束改为轴上目标")
    if code in _PRIMARY and len(lens.wavelengths) > 1 and op.wavelength_nm != lens.wavelengths[primary]:
        raise ValueError("该操作数需要限定为当前主波长")
    factor = _factor(op.metric, scale)
    target = op.target/factor
    # w_local * ((v_mm - t_mm)/s)^2 = w_native * (v_native - t_native)^2
    weight = op.weight * (factor/op.scale)**2
    if not math.isfinite(target) or not math.isfinite(weight) or (op.weight and not weight):
        raise ValueError("目标值或权重超出输出单位可表示范围")
    waves, fields = [0], [(0., 0.)]
    face = op.surface or 0
    if code in ("EFLX", "EFLY"):
        # 此处两整数列是 Surf1、Surf2，波长固定为主波长。
        face, waves = 1, [len(lens.surfaces)]
    if code in _RAYS or code in ("EFFL", "YNIP"):
        waves = [i for i, w in enumerate(lens.wavelengths, 1) if op.wavelength_nm in (None, w)]
    if code in _RAYS:
        face = op.surface or len(lens.surfaces)+1
        fields = [field_coords[i] for i in op.field_indices(lens)]
    return [f"{code} {face} {w} {hx:.17g} {hy:.17g} {op.px:.17g} {op.py:.17g} {target:.17g} {weight:.17g} 0 0"
            for w in waves for hx, hy in fields]


def export_merit(lens, operands, scale, primary, configurations, notes, *, field_points=None):
    if not operands:
        return [], []
    if configurations:
        notes.append("多重结构评价表未写出。可选择仅导出基准镜头及其评价行。")
        return [], []
    field_coords = zemax_normalized_fields(field_points if field_points is not None else lens.field_points())
    records, rows = [], []
    for i, op in enumerate(operands, 1):
        row = dict(number=i, metric=op.metric)
        try:
            if op.configuration is not None or op.row_a is not None:
                raise ValueError("结构专属评价行和行间运算仅保存在本地工程中")
            Limits(operands=[op]).check_fields(lens)
            lines = _encode(lens, op, scale, primary, field_coords)
            records.extend(lines)
            row["records"] = lines
        except (ValueError, OverflowError) as exc:
            row["reason"] = str(exc)
        rows.append(row)
    if any("reason" in row for row in rows):
        notes.append("有评价行不能等价写出，本次未写出整张评价表。请查看逐行原因。")
        return [], rows
    if len(records) > MAX_OPERANDS:
        notes.append(f"展开后共 {len(records)} 行，超过本地回读上限 {MAX_OPERANDS}，未写出评价表。")
        return [], rows
    notes.append(f"已输出 {len(records)} 行评价操作数，单位与尺度已计入权重。优化限值仍留在本地工程。")
    return records, rows
