"""由同一实光线波前生成干涉条纹、傅科阴影和剪切瞳对比度损失。"""

from base64 import b64decode
from typing import Literal

import numpy as np
from pydantic import Field
from scipy.fft import fft, fftfreq, ifft
from scipy.ndimage import map_coordinates

from .aberrations import _field, wavefront_pupil
from .design import Configuration, WaveSettings, resolved_configurations
from .imaging import chief_intercept, optic
from .jobs import progress
from .model import Lens, Positive


class WaveOptics(WaveSettings):
    line: int = Field(default=0, ge=0)
    field_deg: float = Field(default=0, ge=0, lt=90)
    kind: Literal["interferogram", "foucault", "contrast_loss"]
    configurations: list[Configuration] = Field(default_factory=list)
    beam_a: str = Field(default="基准", description="干涉图测量臂，填基准或结构名")
    beam_b: str | None = Field(default=None, description="干涉图参考臂，留空使用理想球面波")
    fringe_scale: Positive = 1
    tilt_x: float = Field(default=0, description="全瞳直径上的 X 载频条纹数")
    tilt_y: float = Field(default=0, description="全瞳直径上的 Y 载频条纹数")
    phase_waves: float = Field(default=0, description="附加相移 λ，零相差时为暗纹")
    direction: Literal["sagittal", "tangential"] = "tangential"
    frequency: float = Field(default=50, ge=0, description="对比度损失图的像面空间频率 lp/mm")


def _grid(values, valid):
    """图像行从负 Py 到正 Py。缺失点在 JSON 和 CSV 中留空。"""
    return np.where(valid, values, None).tolist()


def _phase_step(waves, valid):
    steps = []
    for axis in (0, 1):
        mask = np.moveaxis(valid, axis, 0)
        adjacent = np.diff(np.moveaxis(waves, axis, 0), axis=0)[mask[:-1] & mask[1:]]
        if adjacent.size:
            steps.append(np.max(np.abs(adjacent)))
    return float(max(steps)) if steps else None


def _wave(lens, line, angle, n, remove_tilt):
    if lens.polarization != "ignore":
        raise ValueError("该分析使用标量复瞳，不能表示偏振分量的相对相位。请先选择忽略偏振。")
    system = optic(lens, line)
    field = _field(system, lens, angle)
    if chief_intercept(system, field) is None:
        raise ValueError(f"{angle:g}° 主光线未通过，无法建立波前参考球。")
    opd, data, values, passed, _ = wavefront_pupil(system, field, n, remove_tilt, "uniform")
    # 由 Optiland 实际发射的坐标回填网格，保留光阑、镜片和机械口径截光。
    x, y = (np.rint((np.asarray(a)[passed]+1)*(n-1)/2).astype(int)
            for a in (opd.distribution.x, opd.distribution.y))
    w, intensity = np.zeros((2, n, n))
    w[y, x] = values[passed]
    intensity[y, x] = np.asarray(data.intensity)[passed]
    stats = dict(epd_mm=float(np.asarray(system.paraxial.EPD()).item()),
                 arrived=len(x), launched=len(passed), rms_waves=float(np.sqrt(np.mean(values[passed]**2))),
                 pv_waves=float(np.ptp(values[passed])), max_step_waves=_phase_step(w, intensity > 0))
    return system, field, w, intensity, stats


def _interferogram(lens, spec):
    configs = {c.name.strip(): c for c in resolved_configurations(spec.configurations)}
    names = [spec.beam_a.strip(), spec.beam_b.strip() if spec.beam_b is not None else None]
    beams = {}
    for name in dict.fromkeys(names):
        if name is None:
            continue
        if name != "基准" and name not in configs:
            raise ValueError(f"找不到干涉臂对应的结构「{name}」。")
        progress(f"追迹干涉臂 · {name}", len(beams), len(names))
        try:
            base = lens if name == "基准" else configs[name].build(lens)
            _, _, w, intensity, stats = _wave(base, spec.line, spec.field_deg, spec.grid, spec.remove_tilt)
        except ValueError as exc:
            raise ValueError(f"干涉臂「{name}」 · {exc}") from exc
        beams[name] = w, intensity > 0, stats

    a, valid, _ = beams[names[0]]
    diff = a
    if names[1] is not None:
        b, mask, _ = beams[names[1]]
        valid = valid & mask
        diff = a-b
    if not valid.any():
        raise ValueError("两臂没有共同通光的瞳点。")
    p = np.linspace(-1, 1, spec.grid)
    phase = spec.fringe_scale*diff + (spec.tilt_x*p[None, :]+spec.tilt_y*p[:, None])/2 + spec.phase_waves
    fringe = np.sin(np.pi*phase)**2
    stats = dict(beam_a=names[0], beam_b=names[1], beams={k: v[2] for k, v in beams.items()},
                 common_points=int(valid.sum()), fringe_scale=spec.fringe_scale, tilt_x=spec.tilt_x,
                 tilt_y=spec.tilt_y, phase_waves=spec.phase_waves,
                 difference_rms_waves=float(np.sqrt(np.mean(diff[valid]**2))),
                 difference_pv_waves=float(np.ptp(diff[valid])), max_step_waves=_phase_step(phase, valid))
    return dict(**stats, maps=dict(fringe=_grid(fringe, valid), phase=_grid(phase, valid),
                                   difference=_grid(diff, valid)),
                note="两臂在归一化入瞳上完全重合、等强，仅取共同通光区。各自以主光线为相位基准，未加入绝对光程差。")


def _frequency_step(system, field, axis, n):
    # 与 Optiland 0.7 的标量 FFT 相同，在平面像面上用像方方向余弦差标定。
    # 保留符号以识别刀口的物理左右。边缘截光时取最大可用的对称弦。
    radius = np.linspace(1, 1/64, 64)
    p = np.r_[radius, -radius]
    zero = np.zeros_like(p)
    ray = system.trace_generic(*field, p if axis == 1 else zero, p if axis == 0 else zero,
                               system.primary_wavelength)
    cosine = np.asarray(ray.L if axis == 1 else ray.M)
    plus, minus = np.split(cosine, 2)
    valid = (np.asarray(ray.i) > 0) & np.isfinite(cosine)
    pos, neg = np.split(valid, 2)
    pairs = np.flatnonzero(pos & neg)
    if not len(pairs):
        raise ValueError("沿所选瞳轴没有双侧通光的对称光线，无法标定像面尺度。")
    i = pairs[0]
    index = float(np.abs(system.image_surface.material_post.n(system.primary_wavelength)).item())
    step = index*(plus[i]-minus[i])/(radius[i]*(n-1)*system.primary_wavelength*1e-3)
    if not np.isfinite(step) or step == 0:
        raise ValueError("像方方向余弦差无效，无法标定像面尺度。")
    return float(step), float(radius[i])


def _measured(spec, shadow, passed, detail):
    source = spec.shadow_image
    raw = b64decode(source.gray_u8, validate=True)
    if len(raw) != source.width*source.height:
        raise ValueError("实测阴影图的灰度字节数与宽高不符。")
    image = np.frombuffer(raw, dtype=np.uint8).reshape(source.height, source.width)/255
    p = np.linspace(-0.5, 0.5, spec.grid)
    x = ((p-spec.shift_x)/spec.scale_x+0.5)*(source.width-1)
    y = (0.5-(p-spec.shift_y)/spec.scale_y)*(source.height-1)
    ref = map_coordinates(image, np.meshgrid(y, x, indexing="ij"), order=1, cval=np.nan)
    common = passed & np.isfinite(ref)
    if not common.any():
        raise ValueError("实测图与通光区没有重合样点，请检查缩放与偏心。")
    error = shadow-ref
    stats = dict(reference_name=source.name, width=source.width, height=source.height,
                 shift_x=spec.shift_x, shift_y=spec.shift_y, scale_x=spec.scale_x, scale_y=spec.scale_y,
                 overlap=int(common.sum()), rms=float(np.sqrt(np.mean(error[common]**2))),
                 bias=float(np.mean(error[common])))
    if not detail:
        return stats, {}
    return stats, dict(measured=_grid(ref, np.isfinite(ref)), error=_grid(error, common))


def _foucault(spec, pupil, intensity, axis, step, *, detail=True):
    # 直刀口沿刃线平移不变，平行方向的 FFT 和逆 FFT 抵消，只变换法向。
    # 沿法向补零至四倍。移动频率采样原点，使刀口正好位于相邻两个频点之间。
    n = spec.grid
    length = 4*n
    pitch = 1000/(length*abs(step))
    if abs(spec.knife_um) >= length*pitch/2:
        raise ValueError(f"刀口超出像面采样范围 ±{length*pitch/2:g} μm，请提高瞳面采样。")
    offset = (spec.knife_um/pitch % 1 - 0.5)*pitch
    position = -fftfreq(length)*1000/step + offset
    # 统一折返到以主光线为中心的一个周期，保留方向余弦的符号。
    position = (position+length*pitch/2) % (length*pitch) - length*pitch/2
    keep = position > spec.knife_um if spec.block_side in ("left", "below") else position < spec.knife_um
    shape = (-1, 1) if axis == 0 else (1, -1)
    ramp = np.exp(2j*np.pi*step*offset*1e-3*np.arange(n)).reshape(shape)
    image = fft(pupil*ramp, n=length, axis=axis, norm="ortho")
    image *= keep.reshape(shape)
    transmitted = float(np.sum(np.abs(image)**2)/intensity.sum())
    near = ifft(image, axis=axis, norm="ortho").take(np.arange(n), axis=axis)
    shadow = np.abs(near)**2/intensity.max()
    maps = dict(shadow=shadow.tolist()) if detail else {}
    result = dict(knife_um=spec.knife_um, block_side=spec.block_side, pitch_um=pitch,
                  transmitted=transmitted, shadow_peak=float(shadow.max()), fft_length=length)
    if spec.shadow_image is not None:
        result["comparison"], measured = _measured(spec, shadow, intensity > 0, detail)
        maps.update(measured)
    return dict(**result, maps=maps, note="标量衍射。阴影以无遮挡瞳面峰值强度为 1，含边缘衍射。透过能量由整个像面频谱积分。")


def _contrast(frequency, pupil, intensity, axis, step, *, detail=True):
    # 非整数剪切在两相邻复自相关值间插值，不对包裹相位或 MTF 模值插值。
    n = len(pupil)
    delta = abs(step)
    shift = frequency/delta
    if shift > n-1:
        raise ValueError(f"{frequency:g} lp/mm 超出瞳面标定带宽 {(n-1)*delta:g} lp/mm。")
    g = np.moveaxis(pupil, axis, 0)
    total = intensity.sum()
    resultant = 0j
    if detail:
        otf = np.zeros_like(g)
        limit = np.zeros_like(intensity)
    samples = []
    low = int(shift)
    fraction = shift-low
    for lag, weight in ((low, 1-fraction), (low+1, fraction)):
        if not weight:
            continue
        a, b = slice(0, n-lag), slice(lag, n)
        pairs = g[b] * g[a].conj()
        if step < 0:
            pairs = pairs.conj()
        samples.append(dict(shear=lag, frequency_lp_mm=lag*delta, weight=weight, pairs=int(np.count_nonzero(pairs))))
        resultant += pairs.sum()*(weight/total)
        if not detail:
            continue
        # 每对瞳点各分一半贡献。零剪切时两端重合，合并后贡献为该点的功率分数。
        for end in (a, b):
            otf[end] += pairs*(weight/(2*total))
            limit[end] += np.abs(pairs)*(weight/(2*total))
    if not any(item["pairs"] for item in samples):
        raise ValueError("该频率下没有共同通光的光线对，请检查频率、口径和采样。")
    mtf = abs(resultant)
    if not detail:
        return dict(mtf=float(mtf))
    valid = limit > 0
    rotation = resultant.conjugate()/mtf if mtf else 1
    projected = (otf*rotation).real
    loss = np.maximum(limit-projected, 0)
    maps = {key: _grid(np.moveaxis(values, 0, axis), np.moveaxis(valid, 0, axis))
            for key, values in (("loss", loss), ("in_phase", projected), ("limit", limit))}
    return dict(maps=maps, direction="sagittal" if axis else "tangential", frequency_lp_mm=frequency, shears=samples,
                mtf=float(mtf), zero_phase_mtf=float(limit.sum()), contrast_loss=float(loss.sum()),
                otf_phase_rad=float(np.angle(resultant)) if mtf else None, paired_points=int(valid.sum()),
                note="复瞳自相关按合成 OTF 方向投影。每对贡献由两端平分，损失总和为同振幅零相位 MTF 减实际 MTF。空白处无有效光线对。")


def _complex_pupil(waves, intensity):
    # Optiland 的波前符号为参考光程减光线光程，与 ScalarFFTPSF 采用相同负号。
    return np.sqrt(intensity)*np.exp(-2j*np.pi*waves)


def wave_optics(lens: Lens, spec: WaveOptics):
    if spec.line >= len(lens.wavelengths) or spec.field_deg not in lens.fields:
        raise ValueError("谱线或视场不在当前镜头中。")
    common = dict(kind=spec.kind, grid=spec.grid, field_deg=spec.field_deg,
                  wavelength_nm=lens.wavelengths[spec.line], reference="chief_ray_sphere", remove_tilt=spec.remove_tilt)
    if spec.kind == "interferogram":
        result = _interferogram(lens, spec)
    else:
        progress("追迹实光线波前", 0, 2)
        system, field, waves, intensity, stats = _wave(lens, spec.line, spec.field_deg, spec.grid, spec.remove_tilt)
        knife = spec.kind == "foucault"
        along_x = spec.block_side in ("left", "right") if knife else spec.direction == "sagittal"
        axis = 1 if along_x else 0
        step, radius = _frequency_step(system, field, axis, spec.grid)
        pupil = _complex_pupil(waves, intensity)
        progress("刀口衍射" if knife else "复瞳自相关", 1, 2)
        result = (_foucault(spec, pupil, intensity, axis, step) if knife else
                  _contrast(spec.frequency, pupil, intensity, axis, step))
        result.update(**stats, axis="X" if along_x else "Y", calibration_radius=radius, step_lp_mm=abs(step))
        result["maps"]["opd"] = _grid(waves, intensity > 0)
    progress("完成", 2, 2)
    return dict(**common, **result)


def wave_operand_values(lens, operands):
    """同一结构按工况只追迹一次。只保留标量，不在后续迭代或其他结构中复用波前。"""
    groups = {}
    results = {number: [] for number in operands}
    for number, op in operands.items():
        settings = op.wave_settings or WaveSettings()
        for line, wave in enumerate(lens.wavelengths):
            if op.wavelength_nm not in (None, wave):
                continue
            for angle in lens.fields:
                if op.field_deg in (None, angle):
                    key = (line, angle, settings.grid, settings.remove_tilt)
                    groups.setdefault(key, []).append((number, op, settings))

    for (line, angle, grid, remove_tilt), group in groups.items():
        scope = f"{lens.wavelengths[line]} nm / {angle}° / {grid} × {grid}"
        scope += " / 去活塞和倾斜" if remove_tilt else " / 保留活塞和倾斜"
        try:
            system, field, waves, intensity, stats = _wave(lens, line, angle, grid, remove_tilt)
        except ValueError as exc:
            raise ValueError(f"{scope} · 波前追迹失败，{exc}") from exc
        pupil = _complex_pupil(waves, intensity)
        if (stats["max_step_waves"] or 0) > 0.5:
            scope += " / 相邻相差超过半波，需加密复核"
        calibration, mtf = {}, {}
        for number, op, settings in group:
            label = scope
            knife = op.metric == "FOUC"
            if knife:
                axes = (int(settings.block_side in ("left", "right")),)
            else:
                axes = {"MECS": (1,), "MECT": (0,), "MECA": (1, 0)}[op.metric]
                label += f" / {op.frequency_lp_mm} lp/mm"
            try:
                for axis in axes:
                    if axis not in calibration:
                        calibration[axis] = _frequency_step(system, field, axis, grid)
                    step, radius = calibration[axis]
                    if radius < 1:
                        label += f" / {'X' if axis else 'Y'} 标定半径 {radius:g}"
                    if knife:
                        fit = _foucault(settings, pupil, intensity, axis, step, detail=False)["comparison"]
                        value = fit["rms"]
                        label += (f" / {settings.block_side} {settings.knife_um} μm / {fit['reference_name']}"
                                  f" / 偏心 ({settings.shift_x}, {settings.shift_y})"
                                  f" / 缩放 ({settings.scale_x}, {settings.scale_y}) / 重合 {fit['overlap']} 点")
                    elif (axis, op.frequency_lp_mm) not in mtf:
                        result = _contrast(op.frequency_lp_mm, pupil, intensity, axis, step, detail=False)
                        mtf[axis, op.frequency_lp_mm] = result["mtf"]
                if not knife:
                    value = sum(mtf[axis, op.frequency_lp_mm] for axis in axes)/len(axes)
            except ValueError as exc:
                raise ValueError(f"第 {number} 行 {op.metric} · {label}，{exc}") from exc
            results[number].append((label, value))
    return results
