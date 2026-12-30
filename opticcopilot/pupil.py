"""用 Optiland 计算同轴透射系统的入瞳、工作 F/# 和渐晕边界。"""

import math
import warnings

import numpy as np
from pydantic import Field
from scipy.optimize.elementwise import find_root

from .cone import trace_directions
from .imaging import aperture_axes, normalized_field, optic, selected_field
from .jobs import progress
from .model import Model, require_coaxial, require_transmissive


def _working_field(system, lens, angle, field):
    """OpticStudio 19.4《工作 F/#》。像方为空气，主光线与四边缘的夹角分别取正弦。"""
    from optiland.utils import get_working_FNO

    wave = system.primary_wavelength
    # Optiland 0.7.0 get_working_FNO 的记录次序为主光线、+Y、−Y、+X、−X。
    reference = None
    if lens.aperture_type == "objectCone":
        alpha = np.radians(lens.aperture_value)
        trace_directions(system, lens, field, wave, np.array([0., alpha, alpha, alpha, alpha]),
                         np.radians([0., 90., -90., 0., 180.]))
    else:
        reference = float(get_working_FNO(system, field, wave))
    stop = system.surfaces[system.surfaces.stop_index]
    image = system.image_surface
    hits = np.column_stack((stop.x, stop.y))
    directions = np.column_stack((image.L, image.M, image.N))
    lengths = np.linalg.norm(directions, axis=1)
    valid = (image.intensity > 0) & np.isfinite(lengths) & (lengths > 0) & np.isfinite(hits).all(axis=1)
    valid &= np.isfinite(image.x) & np.isfinite(image.y) & np.isfinite(image.z)
    directions[valid] /= lengths[valid, None]
    records, errors = [], []
    for i, label in enumerate(("主光线", "+Y", "−Y", "+X", "−X")):
        record = dict(ray=label, stop_mm=hits[i].tolist() if np.isfinite(hits[i]).all() else None,
                      lmn=directions[i].tolist() if valid[i] else None, angle_deg=None, na=None)
        if not valid[i]:
            errors.append(f"{label} 未有效到达像面")
        elif valid[0] and i:
            sine = float(np.linalg.norm(np.cross(directions[0], directions[i])))
            cosine = float(directions[0] @ directions[i])
            record.update(angle_deg=math.degrees(math.atan2(sine, cosine)), na=sine)
        records.append(record)

    def fno(edges, label):
        if any(edge["na"] is None for edge in edges):
            return None
        na = math.sqrt(math.fsum(edge["na"]**2 for edge in edges) / len(edges))
        if na < 1 / 20000:
            errors.append(f"{label} 接近平行，工作 F/# 超过 10000")
            return None
        return 1 / (2 * na)

    # 原生算法允许忽略失效边缘。只采纳完整光束，并用叉积复核 arccos 在小角度下的精度。
    combined = fno(records[1:], "四边缘")
    if reference is not None and combined is not None:
        if not math.isclose(reference, combined, rel_tol=1e-6):
            raise ValueError("Optiland 工作 F/# 与四边缘方向余弦不一致。")
        combined = reference
    x, y = fno(records[3:], "X"), fno(records[1:3], "Y")
    return dict(field_deg=angle, x=x, y=y, working_fno=combined, rays=records, error="，".join(errors))


def working_field(system, lens, angle, field=None):
    """分析与评价行使用同一无面孔径模型，不允许实光线瞄准静默退回近轴基准。"""
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="RealReferenceStrategy failed:.*")
        try:
            return _working_field(system, lens, angle, field if field is not None else selected_field(system, lens, angle))
        except (ValueError, ArithmeticError, UserWarning) as exc:
            return dict(field_deg=angle, x=None, y=None, working_fno=None, rays=[], error=str(exc))


def working_fno(lens, line):
    require_coaxial(lens, "入瞳与工作 F/#", allow_toroidal=True)
    require_transmissive(lens, "入瞳与工作 F/#")
    system = optic(lens, line, ignore_apertures=True)
    axes = aperture_axes(lens, line, system)
    rows = []
    for (x, y), field in zip(lens.field_points(), system.fields.get_field_coords(), strict=True):
        row = working_field(system, lens, y, field)
        rows.append(dict(row, field_x=x, field_unit=lens.field_unit))
        progress("工作 F/#", len(rows), len(lens.fields))
    return dict(kind="working_fno", wavelength_nm=lens.wavelengths[line], stop_surface=int(system.surfaces.stop_index),
                aiming=lens.aiming, aperture_type=lens.aperture_type, object_distance_mm=lens.object_distance_mm,
                fno_axis=lens.fno_axis if lens.uses_fno and lens.has_toroid else None,
                fno_target=lens.aperture_value if lens.uses_fno else None,
                aperture_reference_nm=lens.wavelengths[lens.working_fno_line] if lens.uses_fno else None,
                axes=axes, fields=rows, engine="Optiland",
                note="入瞳位置从首面沿 +Z 量起。实光线工作 F/# 忽略面孔径，按相对主光线的 NA 均方根计算。"
                     "边缘缺失或 F/# 超过 10000 时留空。")


class PupilSampling(Model):
    pupil_spokes: int = Field(default=48, ge=8, le=144, multiple_of=4, description="初始方位数")
    pupil_tolerance: float = Field(default=1e-5, ge=1e-8, le=1e-3, description="归一化瞳半径求根容差")
    pupil_refinements: int = Field(default=0, ge=0, le=5, description="方位及径向最大加密级数，0 固定采样")
    pupil_area_tolerance: float = Field(default=1e-4, ge=1e-8, le=0.1, description="通光面积比的绝对误差目标")

    def boundary(self, lens, line, angles, rings):
        return pupil_boundary(lens, line, angles, spokes=self.pupil_spokes, rings=rings,
                              tolerance=self.pupil_tolerance, depth=self.pupil_refinements,
                              area_tolerance=self.pupil_area_tolerance)


def _trace(system, hy, px, py, clear):
    """外圆使用平方半径余量，遮光区用原生 contains 括住通断边界。"""
    from optiland.physical_apertures import RadialAperture

    system.trace_generic(0.0, hy, px, py, system.primary_wavelength)
    group = system.surfaces
    x, y, intensity = map(np.asarray, (group.x, group.y, group.intensity))
    margin = clear[:, None]**2 - (x[1:-1]**2 + y[1:-1]**2)
    for i in range(1, len(clear)+1):
        aperture = group[i].aperture
        if not isinstance(aperture, RadialAperture):
            finite = np.isfinite(x[i]) & np.isfinite(y[i])
            inside = aperture.contains(x[i, finite], y[i, finite])
            margin[i-1, finite] = np.where(inside, 1., -1.)
    valid = (intensity[1:] > 0) & np.isfinite(intensity[1:]) & np.isfinite(x[1:]) & np.isfinite(y[1:])
    transmitted = valid.all(axis=0)
    first = np.argmax(~valid, axis=0)
    columns = np.arange(px.size)
    # 首次截光后即使外推交点无效也不改变已知的遮挡判定。
    signed = np.min(margin, axis=0)
    clipped = ~transmitted & (first < len(clear))
    loss = margin[np.minimum(first, len(clear)-1), columns]
    clipped &= np.isfinite(loss) & (loss < 0)
    signed[clipped] = loss[clipped]
    transmitted &= signed >= 0
    signed[~(transmitted | clipped)] = np.nan
    return signed, first+1


def _ray_records(system, px, py, pupil_z, stop_scale):
    """从最近一次追迹的发射状态投影到近轴入瞳平面，保留光阑实际交点。"""
    group = system.surfaces
    stop = group.stop_index
    x, y, z = map(np.asarray, (group.x, group.y, group.z))
    directions = np.column_stack((group.L[0], group.M[0], group.N[0]))
    if not np.isfinite(directions).all() or np.any(directions[:, 2] == 0):
        raise ValueError("入射方向无效或平行于入瞳参考面。")
    t = (pupil_z-z[0]) / directions[:, 2]
    pupil = np.column_stack((x[0], y[0])) + directions[:, :2]*t[:, None]
    actual = np.column_stack((x[stop], y[stop]))
    target = np.column_stack((px, py)) * stop_scale
    residual = actual-target
    if not np.isfinite(pupil).all() or not np.isfinite(residual).all():
        raise ValueError("入瞳投影或光阑交点无效。")
    return [dict(px=float(px[i]), py=float(py[i]), pupil_mm=pupil[i].tolist(),
                 incoming_lmn=directions[i].tolist(), stop_mm=actual[i].tolist(),
                 target_mm=target[i].tolist(), residual_mm=residual[i].tolist(),
                 aim_error_um=float(np.linalg.norm(residual[i])*1000),
                 image_mm=[float(x[-1, i]), float(y[-1, i])])
            for i in range(len(px))]


def _radial_crossings(values, surfaces, depth, trace):
    """加密可能藏有双边界的径向区间，返回经实光线确认的异号括区。"""
    n, rings = len(values), values.shape[1]-1
    sector = np.repeat(np.arange(n), rings)
    radii = np.arange(rings+1)/rings
    lo, hi = np.tile(radii[:-1], n), np.tile(radii[1:], n)
    left, right = values[:, :-1].ravel(), values[:, 1:].ravel()
    first, last = surfaces[:, :-1].ravel(), surfaces[:, 1:].ravel()
    initial = np.count_nonzero((left >= 0) != (right >= 0))
    for level in range(depth):
        if not sector.size:
            break
        mid = (lo+hi)/2
        center, clip = trace(sector, mid)
        # 局部三点拟合只决定去哪里补追。平面限光的平方余量沿半径正好是二次式。
        bend = left-2*center+right
        offset = np.divide(left-right, 2*bend, out=np.zeros_like(bend), where=bend != 0)
        turn = (np.abs(offset) < 1) & (bend != 0) & ((bend > 0) == (center >= 0))
        change = ((left >= 0) != (center >= 0)) | ((right >= 0) != (center >= 0))
        if level == depth-1:
            # 若三点同号，直接复追预测极值，能发现宽度小于最后一级网格的孤立通光带。
            extra = turn & ~change & (offset != 0)
            if extra.any():
                mid[extra] += offset[extra]*(hi[extra]-lo[extra])/2
                center[extra], _ = trace(sector[extra], mid[extra])
            keep = ((left >= 0) != (center >= 0)) | ((right >= 0) != (center >= 0))
        else:
            keep = change | turn | (first != clip) | (clip != last)
        sector = np.tile(sector[keep], 2)
        lo, hi = np.r_[lo[keep], mid[keep]], np.r_[mid[keep], hi[keep]]
        left, right = np.r_[left[keep], center[keep]], np.r_[center[keep], right[keep]]
        first, last = np.r_[first[keep], clip[keep]], np.r_[clip[keep], last[keep]]
    cross = (left >= 0) != (right >= 0)
    pairs = (np.count_nonzero(cross)-initial)//2
    return sector[cross], lo[cross], hi[cross], right[cross] >= 0, pairs


def _find_edges(probe, dx, dy, angles, tolerance, crossings):
    """批量求边缘半径，并从截光侧复追首截光面。"""
    sectors, lo, hi, entering = crossings
    if not len(sectors):
        return []
    ux, uy = dx[sectors], dy[sectors]

    def margin(radius, x, y):
        return probe(radius, x, y)[0]

    roots = find_root(margin, (lo, hi), args=(ux, uy), maxiter=64,
                      tolerances=dict(xatol=tolerance, xrtol=0, fatol=0, frtol=0))
    if not roots.success.all():
        j = int(np.flatnonzero(~roots.success)[0])
        raise ValueError(f"方位 {angles[sectors[j]]:g}° 边界未收敛，SciPy 状态 {roots.status[j]}。")
    low, high = roots.bracket
    inside = np.where(roots.f_x == 0, roots.x, np.where(entering, high, low))
    outside = np.where(entering, low, high)
    near = np.clip(inside + np.where(entering, -0.5, 0.5)*tolerance, lo, hi)
    outside = np.where(roots.f_x == 0, near, outside)
    blocked, blockers = probe(outside, ux, uy)
    if np.any(blocked >= 0):
        raise ValueError("边界遮挡侧复追仍通光，无法确认截光面。")
    return [(int(k), float(inside[j]), "inner" if entering[j] else "outer", int(blockers[j]),
             float(abs(inside[j]-outside[j]))) for j, k in enumerate(sectors)]


def _integrate_spokes(spokes, depth, area_tolerance, evaluate):
    """周期复合梯形。每个扇区比较一段和两半段，逐区取绝对差，防止对称误差相消。"""
    step, size = 2**depth, spokes*2**depth
    density = np.zeros(size)
    uncertainty = np.zeros(size)
    # 权重以最细网格的半格为单位，完整单位瞳的面积比恰为 1。
    weights = np.zeros(size, dtype=int)
    total = 2*size
    history = []
    active = np.arange(0, size, step)
    density[active], uncertainty[active], stats = evaluate(active)
    weights[active] = 2*step
    area = float(weights @ density)/total
    history.append(dict(level=0, spokes=spokes, area_fraction=area,
                        bracket_error=float(weights @ uncertainty)/total, **stats))
    # 尚未细分的扇区保留上一轮误差和权重。新方位只需追迹一次。
    errors = np.zeros(size)
    for level in range(1, depth+1):
        mid, end = active+step//2, (active+step) % size
        density[mid], uncertainty[mid], stats = evaluate(mid)
        width = step/size
        weights[active] -= step//2
        weights[end] -= step//2
        weights[mid] = step
        local = np.abs(2*density[mid]-density[active]-density[end])/4
        errors[active] = local*width
        previous, area = area, float(weights @ density)/total
        angular = float(errors.sum())
        radial = float(weights @ uncertainty)/total
        estimate = angular+radial
        history.append(dict(level=level, spokes=int(np.count_nonzero(weights)), area_fraction=area,
                            area_change=area-previous, angular_error=angular, bracket_error=radial,
                            estimated_error=estimate, **stats))
        if estimate <= area_tolerance and area > 0:
            break
        # 若尚无光线通过，继续搜索所有方位，不能用连续两轮零值宣布收敛。
        split = local > area_tolerance/2 if area > 0 else np.ones(len(mid), dtype=bool)
        if not split.any() or level == depth:
            break
        active = np.r_[active[split], mid[split]]
        step //= 2
    return weights/total, history


def _boundary(system, angle, clear, pupil_z, stop_scale, spokes, rings, tolerance, depth, area_tolerance):
    hy = float(normalized_field(system, angle))
    size = spokes*2**depth
    angles = np.arange(size)*360/size
    dx, dy = np.cos(np.radians(angles)), np.sin(np.radians(angles))
    dx[::size//4], dy[::size//4] = [1, 0, -1, 0], [0, 1, 0, -1]
    launched = 0

    def probe(radius, ux, uy):
        nonlocal launched
        progress(f"有效瞳 · {angle:g}° · 已追迹", launched)
        launched += radius.size
        signed, surface = _trace(system, hy, radius*ux, radius*uy, clear)
        if not np.isfinite(signed).all():
            i = int(np.flatnonzero(~np.isfinite(signed))[0])
            raise ValueError(f"P({radius[i]*ux[i]:.6g}, {radius[i]*uy[i]:.6g}) 在面 {surface[i]} "
                             "追迹或瞄准无效，无法确认实体口径裁切。")
        return signed, surface

    origin, first = probe(np.zeros(1), dx[:1], dy[:1])
    central = bool(origin[0] >= 0)
    counts = np.zeros(len(clear)+1, dtype=int)
    if not central:
        counts[first[0]] += 1
    edge_specs = []
    added_pairs = radial_probes = 0

    def evaluate(ids):
        nonlocal added_pairs, radial_probes
        initial = ids[0] == 0  # 0° 只在初始网格中出现
        # 限制每批追迹的面 × 光线矩阵大小。局部方位索引只在本批使用。
        density, uncertainty = np.zeros(len(ids)), np.zeros(len(ids))
        for start in range(0, len(ids), 8192//rings):
            keys = ids[start:start+8192//rings]
            x, y = dx[keys], dy[keys]

            def trace(k, r):
                return probe(r, x[k], y[k])

            s = np.repeat(np.arange(len(keys)), rings)
            sampled, clipped = trace(s, np.tile(np.arange(1, rings+1)/rings, len(keys)))
            if initial:
                counts[:] += np.bincount(clipped[sampled < 0], minlength=len(counts))
            values = np.column_stack((np.full(len(keys), origin[0]), sampled.reshape(len(keys), rings)))
            surfaces = np.column_stack((np.full(len(keys), first[0]), clipped.reshape(len(keys), rings)))
            before = launched
            sectors, lo, hi, entering, pairs = _radial_crossings(values, surfaces, depth, trace)
            radial_probes += launched-before
            added_pairs += pairs
            edges = _find_edges(probe, x, y, angles[keys], tolerance, (sectors, lo, hi, entering))
            edges.extend((int(k), 1., "nominal", None, 0.) for k in np.flatnonzero(values[:, -1] >= 0))
            for k, r, kind, blocker, width in edges:
                sign = -1 if kind == "inner" else 1
                density[start+k] += sign*r*r
                uncertainty[start+k] += abs((r+sign*width)**2-r*r)
                edge_specs.append((int(keys[k]), r, kind, blocker, width))
        return density, uncertainty, dict(launched=launched, radial_probes=radial_probes,
                                          added_edge_pairs=added_pairs)

    weights, history = _integrate_spokes(spokes, depth, area_tolerance, evaluate)
    edge_specs.sort()
    edges, chief = [], None
    if central or edge_specs:
        k = np.array(([0] if central else []) + [e[0] for e in edge_specs])
        r = np.array(([0.] if central else []) + [e[1] for e in edge_specs])
        if np.any(probe(r, dx[k], dy[k])[0] < 0):
            raise ValueError("边界光线复追未到达像面，请核对瞄准模式与采样。")
        records = _ray_records(system, r*dx[k], r*dy[k], pupil_z, stop_scale)
        if central:
            chief = records.pop(0)
        for ray, (sector, radius, kind, blocker, uncertainty) in zip(records, edge_specs, strict=True):
            edges.append(dict(ray, azimuth_deg=float(angles[sector]), radius=radius, kind=kind,
                              blocking_surface=blocker, bracket_width=uncertainty))

    final = history[-1]
    simple = central and len(edges) == final["spokes"] and all(e["kind"] != "inner" for e in edges)
    factors = None
    if simple:
        axes = {k: r for k, r, *_ in edge_specs if k % (size//4) == 0}
        xp, yp, xm, ym = [axes[k] for k in range(0, size, size//4)]
        factors = dict(vcx=1-(xp+xm)/2, vcy=1-(yp+ym)/2, vdx=(xp-xm)/2, vdy=(yp-ym)/2)
    bands = []
    inner, entrance = 0., None
    for k, r, kind, blocker, _ in edge_specs:
        if kind == "inner":
            inner, entrance = r, blocker
        else:
            bands.append(dict(azimuth_deg=float(angles[k]), inner=inner, outer=r, width=r-inner,
                              inner_surface=entrance, outer_surface=blocker, narrow=r-inner < 1/rings,
                              weight=float(weights[k]), area_fraction=float(weights[k])*(r*r-inner*inner)))
            inner, entrance = 0., None
    area = final["area_fraction"]
    return dict(field_deg=angle, launched=launched, center=chief, edges=edges, bands=bands,
                sampled=spokes*rings+1, first_clips={str(i): int(counts[i]) for i in np.flatnonzero(counts)},
                factors=factors, area_fraction=area, simple=simple, history=history,
                actual_spokes=final["spokes"], estimated_error=final.get("estimated_error"),
                converged=(area > 0 and final["estimated_error"] <= area_tolerance) if depth else None,
                narrow_count=sum(b["narrow"] for b in bands),
                max_edge_error_um=max((e["aim_error_um"] for e in edges), default=None))


def pupil_boundary(lens, line, angles, *, spokes=48, rings=12, tolerance=1e-5, depth=0, area_tolerance=1e-4):
    """每次仅用所选谱线，沿用镜头的孔径、物距、实体通光半径与瞄准模式。"""
    from optiland.rays.ray_aiming.initialization import get_stop_radius_strategy

    require_coaxial(lens, "同轴有效入瞳边界追迹")
    require_transmissive(lens, "有效入瞳边界追迹")
    system = optic(lens, line)
    stop = int(system.surfaces.stop_index)
    clear = np.asarray([s.clear for s in lens.surfaces])
    pupil_z = float(np.asarray(system.paraxial.entrance_pupil_axial_position()).item())
    epd = float(np.asarray(system.paraxial.EPD()).item())
    if not math.isfinite(pupil_z):
        raise ValueError("入瞳位于无穷远，不能在有限参考面上报告入瞳边界。")
    rows = []
    with warnings.catch_warnings():
        # 不允许实光线基准自动退回近轴，避免残差基准发生隐式变化。
        warnings.filterwarnings("error", message="RealReferenceStrategy failed:.*")
        try:
            if lens.aiming == "paraxial":
                stop_scale = float(np.asarray(system.paraxial.marginal_ray()[0][stop]).item())
            else:
                stop_scale = float(get_stop_radius_strategy(system, lens.aiming).calculate_stop_radius())
        except UserWarning as exc:
            raise ValueError(f"光阑基准求解失败，{exc}") from exc
        if not math.isfinite(stop_scale) or stop_scale == 0:
            raise ValueError("光阑瞄准基准无效。")
        for angle in angles:
            try:
                # Optiland 的稳健瞄准会沿用邻场的初值。逐场独立起算，和单场评价复核一致。
                if rows and lens.aiming == "robust":
                    system = optic(lens, line)
                rows.append(_boundary(system, angle, clear, pupil_z, stop_scale, spokes, rings, tolerance,
                                      depth, area_tolerance))
            except (ValueError, ArithmeticError, UserWarning) as exc:
                rows.append(dict(field_deg=angle, error=str(exc), edges=[], factors=None, area_fraction=None))
    note = "Optiland 实光线 · 入瞳坐标投影至近轴入瞳平面。面积为归一化单位瞳内的通光面积估计，不含透过率权重。"
    if any(s.apertures for s in lens.surfaces):
        note += "组合孔径按实际通断分段。窄缝与支架可能落在采样间，请同时加密方位和径向采样。"
    if depth:
        note += "误差估计为扇区两级面积绝对差之和加径向括区面积，不涵盖采样间未发现的窄带。"
    return dict(fields=rows, aiming=lens.aiming, stop=stop, stop_scale_mm=stop_scale,
                epd_mm=epd, pupil_z_mm=pupil_z, spokes=spokes, rings=rings, tolerance=tolerance,
                pupil_refinements=depth, pupil_area_tolerance=area_tolerance, note=note)


def pupil_aberrations(system, fields="all"):
    """图和评价函数读取同一组 Optiland 截面。缺任一点的方向不参与峰值评价。"""
    from optiland.analysis.pupil_aberration import PupilAberration

    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="RealReferenceStrategy failed:.*")
        try:
            analysis = PupilAberration(system, fields=fields, num_points=257)
        except UserWarning as exc:
            raise ValueError(f"光阑基准求解失败，{exc}") from exc
    peaks = []
    for field in analysis.fields:
        curves = analysis.data[str(field.coord)][str(analysis.wavelengths[0].value)]
        row = {}
        for axis in ("x", "y"):
            values = np.asarray(curves[axis])
            count = int(np.isfinite(values).sum())
            row[axis+"_valid"] = count
            row["PUP"+axis.upper()] = float(np.max(np.abs(values))) if count == analysis.num_points else None
        peaks.append(row)
    return analysis, peaks
