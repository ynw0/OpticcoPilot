"""镜头数据级工程分析。以当前表面、视场、谱线和孔径重新构造光学系统。"""

from base64 import b64encode
from io import BytesIO
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .aberrations import Diffraction, _values, axial_color, diffraction, seidel_contributions, yni_contributions
from .advanced_analysis import (
    HUYGENS_SCANS, TRANSFER_KINDS, WAVE_KINDS, huygens_image, rms_vs_field, transfer_analysis, wave_distribution,
)
from .energy_analysis import ENERGY_KINDS, energy_analysis
from .cone import cone_report, trace_bundle
from .imaging import (cardinal_points, chief_intercept, coating_for, field_axis,
                      normalized_field, optic, optical_surface_indices, polychromatic, require_wavefront,
                      selected_field, shared_aperture, trace)
from .jobs import progress
from .model import Lens, Positive, require_coaxial, require_transmissive
from .pupil import PupilSampling, working_fno

NUMBERED_FIELD_KINDS = (TRANSFER_KINDS - {"huygens_field_mtf"}) | {
    "fft_sections", "huygens", "poly_mtf", "geometric_mtf",
    "object_cone", "wave_rms_spectrum", "wave_rms_focus",
}


class Engineering(Diffraction, PupilSampling):
    kind: Literal[
        "glass_dispersion", "internal_transmission", "surface", "coating_angle", "coating_spectrum", "gaussian", "scatter",
        "geometric_mtf", "poly_mtf", "fft_sections", "huygens", "spectrum", "grid_distortion",
        "pupil", "vignetting", "angle_height", "jones", "seidel", "yni", "axial_color", "yybar", "focus_spots",
        "mtf_field", "rms_field", "wave_field", "field_map", "object_cone", "cardinal_points", "working_fno",
        "wave_rms_spectrum", "wave_rms_focus", "wave_rms_map",
        "poly_focus_mtf", "geometric_focus_mtf", "mtf3d", "huygens_mtf", "huygens_focus_mtf", "huygens_field_mtf",
        "diffraction_energy", "geometric_energy",
    ]
    surface: int = Field(default=1, ge=1)
    first_surface: int = Field(default=1, ge=1, description="光学基点首面，从 1 开始")
    last_surface: int | None = Field(default=None, ge=1, description="光学基点末面，含该面，省略取最后光学面")
    rings: int = Field(default=12, ge=2, le=64)
    frequency: Positive = 50
    incidence_deg: float = Field(default=0, ge=0, lt=90)
    waist_mm: Positive = 1
    waist_position_mm: float = 0
    mode_radius_um: Positive = 5
    scatter_fraction: float = Field(default=0.05, ge=0, le=1)
    sigma_deg: float = Field(default=1, gt=0, le=15)
    seed: int = Field(default=42, ge=0)
    half_span_mm: Positive = 0.25
    map_size: int = Field(default=9, ge=3, le=33, description="二维视场图每轴点数，奇数")
    steps: int = Field(default=5, ge=1, le=50, description="离焦单侧采样间隔数")
    energy_reference: Literal["chief_ray", "centroid"] = "chief_ray"
    energy_radius_um: float = Field(default=0, ge=0, description="计算圈半径及线扩散显示半宽 μm，0 自动")
    energy_bins: int = Field(default=401, ge=21, le=2001)
    source_width_um: float = Field(default=0, ge=0, description="像面等效均匀线源宽 μm，0 点源")
    remove_tilt: bool = False
    huygens_pupil: int = Field(default=48, ge=8, le=256, description="惠更斯积分瞳面每轴采样点数")
    huygens_image: int = Field(default=96, ge=16, le=512, description="惠更斯像面每轴采样点数")
    huygens_pitch_um: float = Field(default=0, ge=0, description="惠更斯像面间距 μm，0 自动。柱面、环曲面及物方锥角按两轴较高带宽确定")
    huygens_all: bool = Field(default=True, description="惠更斯 MTF 扫描使用所有谱线，关闭时仅计算 line")
    huygens_all_fields: bool = Field(default=False, description="惠更斯 MTF 使用全部系统场点，启用时不传 field_number")
    rms_data: Literal["spot", "wavefront"] = "spot"
    rms_reference: Literal["centroid", "chief_ray"] = "centroid"
    orientation: Literal["+X", "-X", "+Y", "-Y"] = "+Y"
    all_wavelengths: bool = False
    field_points: int = Field(default=0, ge=0, le=100, description="随视场扫描，0 使用镜头场点，2 至 100 等间隔采样")
    frequency_samples: int = Field(default=51, ge=3, le=201, description="频率采样点数，三维 MTF 须为奇数")

    @model_validator(mode="after")
    def check_single_field(self):
        if self.field_number is not None:
            if self.kind not in NUMBERED_FIELD_KINDS:
                raise ValueError(f"{self.kind} 不支持按场号选择单场。")
            if self.kind == "huygens_mtf" and self.huygens_all_fields:
                raise ValueError("请选择单个场号或全部系统视场。")
        return self


def curve(title, x, **series):
    return {"title": title, "x": _values(x),
            "series": [{"name": k, "y": _values(v)} for k, v in series.items()]}


def surface_data(s):
    h = np.linspace(-s.clear, s.clear, 161)
    if s.is_freeform:
        geometry = s.local_geometry()
        zero = np.zeros_like(h)
        zx = np.asarray(geometry.sag(h, zero), dtype=float)
        zy = np.asarray(geometry.sag(zero, h), dtype=float)
        if not (np.isfinite(zx).all() and np.isfinite(zy).all()):
            raise ValueError("自由曲面在净半口径内存在无效矢高（超出有效域或奇异）。")
        sx = np.gradient(zx, h)
        sy = np.gradient(zy, h)
        kx = np.gradient(sx, h) / np.hypot(1.0, sx) ** 3
        ky = np.gradient(sy, h) / np.hypot(1.0, sy) ** 3
        if s.is_zernike:
            order_name = {"noll": "Noll (Zemax Standard)", "fringe": "Fringe", "standard": "OSA/ANSI"}[s.zernike_type]
            note = f"Zernike 自由曲面（{order_name}，有效域 r ≤ {s.effective_norm_radius:g} mm，{len(s.zernike_coeffs)} 项）。XZ/YZ 截面由 Optiland 矢高求值并数值求导。"
        else:
            norm_note = f"归一化半径 {s.norm_radius:g} mm" if s.norm_radius is not None else "物理坐标"
            note = f"XY 多项式自由曲面（{norm_note}，{len(s.poly_coeffs)} 个非零项，通光口径 r ≤ {s.clear:g} mm）。XZ/YZ 截面由 Optiland 矢高求值并数值求导。"
        return dict(
            note=note,
            curves=[
                curve("矢高 mm / 坐标 mm", h, XZ=zx, YZ=zy),
                curve("斜率 / 坐标 mm", h, XZ=sx, YZ=sy),
                curve("截面曲率 1/mm / 坐标 mm", h, XZ=kx, YZ=ky),
            ],
            columns=["坐标 mm", "XZ 矢高 mm", "YZ 矢高 mm", "XZ 斜率", "YZ 斜率", "XZ 曲率 1/mm", "YZ 曲率 1/mm"],
            rows=np.column_stack((h, zx, zy, sx, sy, kx, ky))[::4].tolist(),
        )
    c = 1 / s.radius if s.radius else 0
    q = np.sqrt(1 - (1 + s.conic) * (h*c)**2)
    slope = s.sag_slope(h)
    second = c/q**3
    if s.is_q:
        _, _, numerator, alpha, beta = s.q_terms
        second += numerator(h)/((1-alpha*h*h)**1.5*(1-beta*h*h)**2.5)
    for k, a in s.meridian_terms():
        second += k*(k-1)*a*abs(h)**(k-2)
    if s.is_toroidal:
        geometry = s.toroidal_geometry()
        zero = np.zeros_like(h)
        zx, zy = geometry.sag(h, zero), geometry.sag(zero, h)
        cx = 1/s.radius_x if s.radius_x else 0.
        sx = cx*h / np.sqrt(1-(cx*h)**2)
        ky = second / np.hypot(1., slope)**3
        kx = np.full_like(h, cx)
        return dict(note="局部 XZ 为圆弧或直线，YZ 为圆锥基底加偶次项。曲率取各截面有符号平面曲率，单位 1/mm。",
                    curves=[curve("矢高 mm / 坐标 mm", h, XZ=zx, YZ=zy),
                            curve("斜率 / 坐标 mm", h, XZ=sx, YZ=slope),
                            curve("截面曲率 1/mm / 坐标 mm", h, XZ=kx, YZ=ky)],
                    columns=["坐标 mm", "XZ 矢高 mm", "YZ 矢高 mm", "XZ 斜率", "YZ 斜率", "XZ 曲率 1/mm", "YZ 曲率 1/mm"],
                    rows=np.column_stack((h, zx, zy, sx, slope, kx, ky)).tolist())
    z = [s.sag(v) for v in h]
    curvature = second / (1+slope**2)**1.5
    return {
        "note": "按镜头数据面型解析求导，曲率为有符号子午曲率。",
        "curves": [curve("矢高 mm / 高度 mm", h, z=z),
                   curve("斜率 / 高度 mm", h, slope=slope),
                   curve("曲率 1/mm / 高度 mm", h, curvature=curvature)],
        "columns": ["高度 mm", "矢高 mm", "斜率", "曲率 1/mm"],
        "rows": np.column_stack((h, z, slope, curvature))[::4].tolist(),
    }


def coating_data(lens, spec):
    spectral = spec.kind == "coating_spectrum"
    angles = [spec.incidence_deg] if spectral else np.linspace(0, 85, 171)
    lines = np.argsort(lens.wavelengths) if spectral else [spec.line]
    axis = [lens.wavelengths[i] for i in lines] if spectral else angles
    unit = "波长 nm" if spectral else "入射角 °"
    values = {"s": [], "p": []}
    for i in lines:
        stack = coating_for(lens, i, spec.surface - 1).stack
        for pol in values:
            values[pol].append(stack.compute_rtRTA(
                lens.wavelengths[i] / 1000, np.radians(angles), pol
            ))

    def component(pol, key):
        return np.concatenate([np.asarray(v[key]).ravel() for v in values[pol]])

    curves = []
    for key, label in [("R", "反射率"), ("T", "透射率"), ("A", "吸收率")]:
        curves.append(curve(label + " / " + unit, axis,
                            s=component("s", key), p=component("p", key)))
    ts, tp = component("s", "T"), component("p", "T")
    with np.errstate(invalid="ignore", divide="ignore"):
        curves.append(curve("透射二向衰减 (Ts−Tp)/(Ts+Tp) / " + unit, axis,
                            D=(ts-tp)/(ts+tp)))
    for key, label in [("t", "透射"), ("r", "反射")]:
        a, b = component("s", key), component("p", key)

        def phase(v):
            return np.where(abs(v) > 1e-13, np.angle(v, deg=True), np.nan)

        curves.append(curve(label + "相位与相对延迟 ° / " + unit, axis,
                            s=phase(a), p=phase(b), **{"p−s": phase(b*a.conj())}))
    bare = lens.surfaces[spec.surface-1].coating == "ideal"
    return {"curves": curves, "note": (
        ("镜头数据使用理想透射，此处单独分析相同介质的裸界面。 " if bare else "")
        + "相干传输矩阵，s/p 分量，基底半无限。相位为主值，零振幅处留空。"
        + (f" 入射角 {spec.incidence_deg:g}°，仅采样镜头数据谱线。" if spectral else "")
    )}


def gaussian(o, spec):
    from optiland.analysis.gaussian_beam import GaussianBeamAnalysis
    from optiland.physical_optics.gaussian_beam import GaussianBeam

    beam = GaussianBeam.from_waist(spec.waist_mm, spec.waist_position_mm,
                                   wavelength=o.primary_wavelength)
    target = GaussianBeam.from_waist(spec.mode_radius_um/1000, wavelength=o.primary_wavelength)
    analysis = GaussianBeamAnalysis(o, beam)
    rows = []
    for i in range(1, o.surfaces.num_surfaces):
        b = analysis.beam_at(i)
        rows.append([i, float(analysis.data["z"][i-1]), float(b.beam_radius),
                     float(b.waist_position), float(b.waist_radius)])
    efficiency = float(analysis.beam_at(-1).overlap(target))
    return {
        "note": f"同轴 TEM₀₀ 理想模式重叠效率 {efficiency:.6%}。近轴 ABCD 传播，未计截光、像差及界面损耗。末行是像面。",
        "overlap": efficiency, "columns": ["面", "Z mm", "光束半径 mm", "相对束腰位置 mm", "束腰半径 mm"],
        "rows": rows, "curves": [curve("光束半径 mm / 轴向距离 mm",
                                       [r[1] for r in rows], w=[r[2] for r in rows])],
    }


class ForwardScatter:
    """在出射方向的局部切平面上按独立高斯斜率采样，能量随光线传递。"""

    def __init__(self, spec):
        self.rng = np.random.default_rng(spec.seed)
        self.fraction = spec.scatter_fraction
        self.scale = np.tan(np.deg2rad(spec.sigma_deg))
        self.count = 0

    def scatter(self, rays, nx, ny, nz):
        selected = (rays.i > 0) & (self.rng.random(rays.i.shape) < self.fraction)
        d = np.column_stack([v[selected] for v in (rays.L, rays.M, rays.N)])
        self.count += len(d)
        if not len(d):
            return rays
        reference = np.eye(3)[np.argmin(abs(d), axis=1)]
        u = np.cross(d, reference)
        u /= np.linalg.norm(u, axis=1)[:, None]
        v = np.cross(d, u)
        x, y = self.rng.normal(0, self.scale, (2, len(d), 1))
        out = d + x*u + y*v
        out /= np.linalg.norm(out, axis=1)[:, None]
        rays.L[selected], rays.M[selected], rays.N[selected] = out.T
        rays.i[rays.N <= 0] = 0
        return rays


def ray_distribution(lens, spec, detail):
    scatter = spec.kind == "scatter"
    if scatter and (lens.polarization != "ignore" or lens.aiming != "paraxial"):
        raise ValueError("前向散射只支持近轴入瞳瞄准、忽略偏振的理想透射系统。")
    kernel = ForwardScatter(spec) if scatter else None
    o = optic(lens, spec.line, scatter=(spec.surface, kernel) if scatter else None)
    bundle = trace_bundle(o, lens, selected_field(o, lens, spec.field_deg, spec.field_number), spec.rings)
    group = o.surfaces
    x, y, w = np.asarray(group.x[-1]).ravel(), np.asarray(group.y[-1]).ravel(), bundle.power
    ok = (w > 0) & np.isfinite(x+y+w)
    if not ok.any():
        raise ValueError("没有有效光线到达像面。")
    weights = w[ok] / w[ok].sum()
    xy = np.column_stack((x[ok], y[ok]))
    center = weights @ xy
    xy -= center
    radius = np.linalg.norm(xy, axis=1)*1000
    result = dict(launched=len(w), arrived=int(ok.sum()), center_mm=center.tolist(),
                  rms_um=float(np.sqrt(weights @ (radius**2))), flux=float(w[ok].sum()))
    if scatter:
        order = radius.argsort()
        result.update(seed=spec.seed, scattered=kernel.count,
                      note=f"第 {spec.surface} 面前向高斯斜率散射，抽中 {kernel.count} 条。后向光线舍弃。种子 {spec.seed}。",
                      curves=[curve("累积能量 / 质心半径 μm", radius[order],
                                    EE=np.cumsum(weights[order]))])
        if detail:
            result["spots_um"] = (1000*xy).tolist()
    else:
        frequency = np.linspace(0, spec.frequency, 101)
        response = {}
        for k, label in enumerate(("S", "T")):
            response[label] = [abs(weights @ np.exp(-2j*np.pi*f*xy[:, k])) for f in frequency]
        result.update(curves=[curve("几何 MTF / lp/mm", frequency, **response)],
                      note="按像面落点的剩余光强求归一化傅里叶模，不含衍射。高频端受光线数量限制。")
    return result


def psf_metrics(lens, spec, detail):
    if spec.kind == "huygens":
        o = optic(lens, spec.line)
        field = selected_field(o, lens, spec.field_deg, spec.field_number)
        if chief_intercept(o, field) is None:
            raise ValueError("主光线未到达像面。")
        image, sampling = huygens_image(o, field, spec, lens)
        pitch = sampling["pixel_um"]
        note = (f"惠更斯积分 · 瞳面 {spec.huygens_pupil} × {spec.huygens_pupil}，"
                f"像面 {spec.huygens_image} × {spec.huygens_image}，"
                f"奈奎斯特频率 {sampling['nyquist_lp_mm']:.5g} lp/mm")
        if sampling.get("pupil_undersampled"):
            note += "。瞳面相位采样不足，请加密瞳面网格后复核"
        if sampling["nyquist_lp_mm"] < sampling["reference_cutoff_lp_mm"]:
            note += "。参考截止频率高于采样上限，存在混叠风险"
    else:
        data = diffraction(lens, spec, True)
        image = np.asarray(data["intensity"])
        pitch = data["pixel_um"]
        note = f"FFT 衍射 · 引擎采样参数 {spec.grid}"
        if not np.isfinite(image).all() or image.max() <= 0 or min(pitch) <= 0:
            raise ValueError("PSF 或像面采样间距无效。")
    image = image / image.sum()
    ny, nx = image.shape
    iy, ix = np.unravel_index(image.argmax(), image.shape)
    curves = []
    for axis, label, pos, step, section in [
        (0, "像面 X", ix, pitch[0], image[iy, :]),
        (1, "像面 Y", iy, pitch[1], image[:, ix]),
    ]:
        line = image.sum(axis=axis)
        coords = (np.arange(len(line))-pos)*step
        curves.append(curve(label + " · 峰值截面与线/边缘扩散 / μm", coords,
                            PSF=section/section.max(), LSF=line/line.max(), ESF=line.cumsum()))
        freq = np.fft.rfftfreq(len(line), d=step/1000)
        curves.append(curve(label + " · 衍射 MTF / lp/mm", freq,
                            MTF=abs(np.fft.rfft(line))))
    r = np.hypot((np.arange(nx)-ix)*pitch[0], (np.arange(ny)[:, None]-iy)*pitch[1])
    counts, edges = np.histogram(r, bins=128, range=(0, float(r.max())), weights=image)
    curves.append(curve("衍射包围能量 / 距峰值半径 μm", edges[1:], EE=counts.cumsum()))
    result = dict(note=note+" · 按有限像面窗口内能量归一。MTF 由同一 PSF 积分并变换。",
                  curves=curves, pixel_um=pitch)
    if spec.kind == "huygens":
        result["sampling"] = sampling
    if detail:
        result["image"] = (image/image.max()).tolist()
        result["frequency_pitch"] = [1000/(nx*pitch[0]), 1000/(ny*pitch[1])]
        result["mtf2d"] = np.fft.fftshift(abs(np.fft.fft2(image))).tolist()
    return result


def diagrams(o, spec, detail, lens):
    from optiland.analysis.angle_vs_height import PupilIncidentAngleVsHeight
    from optiland.analysis.grid_distortion import GridDistortion
    from optiland.analysis.jones_pupil import JonesPupil
    from optiland.analysis.rms_vs_field import RmsWavefrontErrorVsField
    from optiland.analysis.seidel_diagram import SeidelDiagram
    from optiland.analysis.through_focus_spot_diagram import ThroughFocusSpotDiagram
    from optiland.analysis.y_ybar import YYbar

    field = (0, normalized_field(o, spec.field_deg))
    if spec.kind in {"grid_distortion", "mtf_field", "rms_field", "wave_field"} and not o.fields.max_field:
        raise ValueError("请先设置非零视场。")
    factories = {
        "seidel": lambda: SeidelDiagram(o),
        "yybar": lambda: YYbar(o),
        "angle_height": lambda: PupilIncidentAngleVsHeight(o, surface_idx=spec.surface, field=field),
        "grid_distortion": lambda: GridDistortion(o, num_points=15),
        "jones": lambda: JonesPupil(o, field=field),
        "focus_spots": lambda: ThroughFocusSpotDiagram(
            o, delta_focus=spec.half_span_mm/2, num_steps=5, num_rings=spec.rings),
        "wave_field": lambda: RmsWavefrontErrorVsField(o, num_rays=spec.rings),
    }
    result = {"note": {"seidel":"三级像差系数", "yybar":"近轴边缘光线与主光线高度",
                       "jones":"出瞳 Jones 矩阵，独立探测两正交输入态"}.get(spec.kind, "")}
    if spec.kind == "pupil":
        from .pupil import pupil_aberrations

        instance, peaks = pupil_aberrations(o)
        result.update(section_points=instance.num_points, pupil_peaks=peaks,
                      note="光阑处相对近轴基准的光瞳像差 · 截面缺点时不报告该轴峰值。")
    else:
        if spec.kind == "seidel" and not np.ravel(o.paraxial.marginal_ray()[1])[-1]:
            raise ValueError("像方近轴边缘光线平行于轴，三级像差系数无定义。")
        instance = factories[spec.kind]()
        if spec.kind == "seidel":
            result["seidel"] = seidel_contributions(lens, instance.data["per_surface"])
            result["note"] = result["seidel"]["note"]
    if spec.kind == "wave_field":
        result["rms_waves"] = _values(np.ravel(instance._series))
    if spec.kind == "focus_spots":
        result["focus"] = []
        for position, fields in zip(instance.positions, instance.results, strict=True):
            sizes = []
            for spots in fields:
                spot = spots[0]
                passed = (spot.intensity > 0) & np.isfinite(spot.x) & np.isfinite(spot.y)
                if not passed.any():
                    sizes.append(None)
                else:
                    sizes.append(float(np.sqrt(spot.x[passed].var()+spot.y[passed].var())*1000))
            result["focus"].append({
                "dz_mm": float(np.asarray(position-instance.nominal_focus).item()), "rms_um": sizes,
            })
    else:
        result["samples"] = {}

        def collect(name, values):
            if isinstance(values, dict):
                for key, item in values.items():
                    collect(f"{name}/{key}", item)
                return
            if isinstance(values, (tuple, list)) and values and isinstance(values[0], dict):
                for j, item in enumerate(values):
                    collect(f"{name}/{j}", item)
                return
            try:
                array = np.asarray(values)
            except (ValueError, TypeError):
                return
            if array.dtype.kind == "c":
                collect(name + "/real", array.real)
                collect(name + "/imag", array.imag)
                return
            if array.dtype.kind not in "fiu" or not array.size:
                return
            a = array[np.isfinite(array)]
            if a.size:
                result["samples"][name] = {
                    "range": [float(a.min()), float(a.max())], "count": int(a.size)}
                if array.size < 250 or detail and array.size <= 20000:
                    result["samples"][name]["values"] = np.where(
                        np.isfinite(array), array, None).tolist()

        collect(spec.kind, getattr(instance, "data", None))
        if spec.kind == "yybar" and not result["samples"]:
            raise ValueError("近轴追迹未生成可用的 Y–Ybar 数据。")
    if detail:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        figure = Figure(figsize=(12, 7), dpi=110)
        FigureCanvasAgg(figure)
        instance.view(fig_to_plot_on=figure, show=False)
        stream = BytesIO()
        figure.savefig(stream, format="png", bbox_inches="tight")
        result["png"] = b64encode(stream.getvalue()).decode("ascii")
        figure.clear()
    elif not result.get("samples") and "rms_waves" not in result and "focus" not in result:
        raise ValueError("该分析由 Optiland 输出图形，请在工作台查看，不提供数值摘要。")
    return result


def _field_mtf(lens, system, field, spec):
    from .imaging import _otf_from_psf, fft_psf

    if chief_intercept(system, field) is None:
        raise ValueError("主光线未通过，无法计算 FFT MTF")
    psf = fft_psf(system, field, spec.grid, lens)
    transfer = _otf_from_psf(psf["image"], psf["pixel_um"], [spec.frequency])
    limits = psf["cutoff_lp_mm"]
    values = [float(abs(c[0])) if spec.frequency <= limit else None
              for c, limit in zip(transfer, limits, strict=True)]
    return values, limits


def field_map(lens, spec):
    """按当前系统的二维归一化场坐标独立追迹。坐标轴固定在像面。"""
    system = optic(lens, spec.line)
    extent = float(system.fields.max_field)
    if not extent:
        raise ValueError("二维视场图至少需要一个离轴视场。")
    if spec.map_size % 2 == 0:
        raise ValueError("二维视场图的每轴点数须为奇数，确保包含轴上场点。")
    half = spec.map_size // 2
    coordinates = [(i, j) for j in range(-half, half+1) for i in range(-half, half+1)
                   if i*i + j*j <= half*half]
    distance = lens.object_distance_mm
    points = []
    for i, j in coordinates:
        progress("二维视场追迹", len(points), len(coordinates))
        hx, hy = i/half, j/half
        point = dict(ix=i+half, iy=j+half, x=float(hx*extent), y=float(hy*extent))
        points.append(point)
        try:
            bundle = trace_bundle(system, lens, (hx, hy), spec.rings)
            g = system.surfaces
            x, y, power = np.asarray(g.x[-1]).ravel(), np.asarray(g.y[-1]).ravel(), bundle.power
            valid = (power > 0) & np.isfinite(x+y+power)
            point.update(arrived=int(valid.sum()), launched=len(x))
            if not valid.any():
                point["error"] = "无有效光线到达像面"
                continue
            point.update(pass_fraction=float(valid.mean()), flux=float(power[valid].sum()))
            xy = np.column_stack((x[valid], y[valid]))
            geometric = bundle.weight[valid]
            center = np.average(xy, axis=0, weights=geometric)
            xy -= center
            point.update(image_x_mm=float(center[0]), image_y_mm=float(center[1]),
                         rms_um=float(np.sqrt(np.average(np.sum(xy**2, axis=1), weights=geometric))*1000))
            weights = power[valid] / power[valid].sum()
            gx, gy = np.abs(weights @ np.exp(-2j*np.pi*spec.frequency*xy))
            point.update(geo_x=float(gx), geo_y=float(gy))
            values, limits = _field_mtf(lens, system, (hx, hy), spec)
            point.update(fft_y=values[0], fft_x=values[1], limit_y=limits[0], limit_x=limits[1])
            if None in values:
                point["error"] = "目标频率超出采样范围"
        except (ArithmeticError, ValueError) as exc:
            point["error"] = str(exc)[:300]
    return dict(points=points, size=spec.map_size, extent=float(extent), unit="mm" if distance else "°",
                frequency=spec.frequency, rings=spec.rings, grid=spec.grid,
                note="圆形视场内逐点追迹。RMS 取几何质心半径，几何 MTF 按到达功率加权。X、Y 为固定像面方向。")


def engineering(lens: Lens, spec: Engineering, detail=False):
    wave_curve = spec.kind == "wave_field" and (lens.has_toroid or lens.aperture_type == "objectCone")
    if wave_curve:
        # 原生 RMS 曲线按点等权，光锥须与波前窗口共用立体角权重。
        spec = spec.model_copy(update=dict(kind="rms_field", rms_data="wavefront", all_wavelengths=False))
    if spec.kind in ("cardinal_points", "working_fno"):
        if spec.line >= len(lens.wavelengths):
            raise ValueError("所选谱线超出镜头波长表。")
        if spec.kind == "working_fno":
            return working_fno(lens, spec.line)
        points = cardinal_points(lens, spec.line, spec.first_surface, spec.last_surface or len(lens.surfaces))
        return dict(points, kind=spec.kind, wavelength_nm=lens.wavelengths[spec.line])
    wave = spec.kind in WAVE_KINDS | HUYGENS_SCANS | {
        "huygens", "fft_sections", "poly_mtf", "mtf_field", "poly_focus_mtf", "mtf3d", "spectrum", "diffraction_energy"
    } or (spec.kind == "rms_field" and spec.rms_data == "wavefront")
    if spec.kind not in ("object_cone", "surface"):
        if wave:
            require_wavefront(lens, "波前与衍射分析")
        else:
            require_coaxial(lens, "同轴工程分析", allow_toroidal=spec.kind in {
                "rms_field", "geometric_mtf", "geometric_focus_mtf", "geometric_energy", "field_map"})
        require_transmissive(lens, "工程分析")
    all_fields = (spec.kind in ("huygens_field_mtf", "rms_field", "mtf_field", "spectrum", "wave_rms_map", "field_map", "vignetting", "working_fno")
                  or (spec.kind == "huygens_mtf" and spec.huygens_all_fields))
    field_info = {}
    if spec.kind in NUMBERED_FIELD_KINDS and not all_fields:
        index = lens.field_index(spec.field_deg, spec.field_number)
        field_info = lens.field_info(index)
        spec = spec.model_copy(update={"field_deg": lens.fields[index], "field_number": index + 1})
    if spec.line >= len(lens.wavelengths) or (not all_fields and spec.field_deg not in lens.fields):
        raise ValueError("谱线或视场不在镜头数据中。")
    if spec.kind in ("rms_field", "mtf_field", "huygens_field_mtf") and (lens.has_2d_fields or lens.field_type != "angle"):
        raise ValueError("连续视场扫描需要一维角度。二维或高度场点请用惠更斯 MTF 的全部系统视场。")
    if spec.surface > len(lens.surfaces):
        raise ValueError("面号超出镜头数据。")
    if spec.kind in ("rms_field", "mtf_field") and "field_points" not in spec.model_fields_set:
        spec = spec.model_copy(update={"field_points": 17})
    if spec.kind in ("huygens_field_mtf", "rms_field", "mtf_field") and spec.field_points == 1:
        raise ValueError("视场采样点数应为 0（镜头场点）或 2 至 100。")
    if spec.kind == "mtf3d" and spec.frequency_samples % 2 != 1:
        raise ValueError("三维 MTF 频率采样点数须为奇数。")
    if spec.kind == "focus_spots" and spec.half_span_mm >= lens.surfaces[-1].gap:
        raise ValueError("离焦范围不得超过像距。")
    progress("工程分析 · " + spec.kind, 0, 1)
    if spec.kind in ("yni", "axial_color"):
        if spec.kind == "yni":
            result = dict(yni=yni_contributions(lens, spec.line, optic(lens, spec.line)),
                          note="近轴边缘光线 · YNI = y × n入 × (u入 + y/R)。用于冷反射的一阶分析，不能直接给出杂散光功率。")
        else:
            result = axial_color(lens, spec.line, spec.rings)
        progress("完成", 1, 1)
        return dict(result, kind=spec.kind, wavelength_nm=lens.wavelengths[spec.line])
    if spec.kind == "vignetting":
        result = spec.boundary(lens, spec.line, range(len(lens.fields)), spec.rings)
        progress("完成", 1, 1)
        return dict(result, kind=spec.kind, wavelength_nm=lens.wavelengths[spec.line])
    if spec.kind in WAVE_KINDS | ENERGY_KINDS | TRANSFER_KINDS | {"poly_mtf", "spectrum", "rms_field", "mtf_field"}:
        lens = shared_aperture(lens)
    if spec.kind == "object_cone":
        system = optic(lens, spec.line)
        field = selected_field(system, lens, spec.field_deg, spec.field_number)
        result = cone_report(system, lens, field, spec.rings, [0, *optical_surface_indices(lens)])
    elif spec.kind in WAVE_KINDS:
        result = wave_distribution(lens, spec)
    elif spec.kind in ENERGY_KINDS:
        result = energy_analysis(lens, spec)
    elif spec.kind in TRANSFER_KINDS:
        result = transfer_analysis(lens, spec, detail)
    elif spec.kind in ("glass_dispersion", "internal_transmission"):
        result = glass_report(lens, spec)
    elif spec.kind == "field_map":
        result = field_map(lens, spec)
    elif spec.kind == "surface":
        if lens.surfaces[spec.surface-1].is_coordinate_break:
            raise ValueError(f"第 {spec.surface} 面为坐标断点，没有实体面型。")
        result = surface_data(lens.surfaces[spec.surface-1])
    elif spec.kind.startswith("coating_"):
        result = coating_data(lens, spec)
    elif spec.kind == "gaussian":
        result = gaussian(optic(lens, spec.line), spec)
    elif spec.kind in ("scatter", "geometric_mtf"):
        result = ray_distribution(lens, spec, detail)
    elif spec.kind in ("fft_sections", "huygens"):
        result = psf_metrics(lens, spec, detail)
    elif spec.kind == "poly_mtf":
        axis = np.linspace(0, spec.frequency, 101)
        data = polychromatic(lens, spec.field_deg, axis, spec.rings, spec.grid, field_number=spec.field_number)
        result = {"note": "多色非相干成像 · 各谱线按设定权重与透过通量的乘积加权。以首条谱线的主光线为参考。超过任一谱线采样上限的位置留空。",
                  "columns": ["波长 nm", "主光线 X 偏移 μm", "主光线 Y 偏移 μm", "通量", "合成权重", "入瞳直径 mm"],
                  "rows": [[s["wavelength_nm"], s["dx_um"], s["dy_um"], s["flux"], s["weight"], s["epd_mm"]]
                           for s in data["sources"]],
                  "curves": [{"title": "多色 MTF / lp/mm", "x": axis.tolist(),
                              "series": [{"name": k, "y": v} for k,v in data["mtf"].items()]}]}
    elif spec.kind == "rms_field":
        result = rms_vs_field(lens, spec)
    elif spec.kind == "mtf_field":
        if not lens.fields[-1]:
            raise ValueError("请增加非零视场。")
        axis = field_axis(lens, spec.field_points) if spec.field_points else np.asarray(lens.fields)
        system = optic(lens, spec.line)
        rows = []
        for i, angle in enumerate(axis):
            progress("FFT MTF 随视场", i, len(axis))
            try:
                field = (0., float(normalized_field(system, angle)))
                values, limits = _field_mtf(lens, system, field, spec)
                rows.append([float(angle), *values, *limits, "目标频率超出截止" if None in values else ""])
            except (ArithmeticError, ValueError) as exc:
                rows.append([float(angle), None, None, None, None, str(exc)])
        chart = {"title": f"FFT MTF · {spec.frequency:g} lp/mm / 半视场 °", "x": axis.tolist(),
                 "series": [{"name": k, "y": [r[j] for r in rows]} for j, k in enumerate("TS", 1)]}
        result = dict(curves=[chart], columns=["半视场 °", "T", "S", "T 截止 lp/mm", "S 截止 lp/mm", "说明"],
                      rows=rows, frequency=spec.frequency, grid=spec.grid)
    elif spec.kind == "spectrum":
        lines = sorted(trace(lens, spec.rings, frequency=spec.frequency, grid=spec.grid),
                       key=lambda line: line["wavelength_nm"])
        axis = [v["wavelength_nm"] for v in lines]
        result = {"curves": [], "note": "按镜头数据谱线逐色复算，MTF 频率为 %g lp/mm。" % spec.frequency}
        for key in ("rms_um", "T", "S", "mean_intensity"):
            series = {}
            for j, angle in enumerate(lens.fields):
                rows = [line["fields"][j] for line in lines]
                label = f"({lens.fields_x[j]:g}, {angle:g})" if lens.has_2d_fields else f"{angle:g}"
                series[label + lens.field_unit] = [
                    (v["mtf"][key]["value"] if v["mtf"][key]["value"] is not None else np.nan)
                    if key in ("T", "S") else v[key] for v in rows]
            result["curves"].append(curve(key+" / 波长 nm", axis, **series))
    else:
        result = diagrams(optic(lens, spec.line), spec, detail, lens)
        if spec.kind == "seidel":
            progress("完成", 1, 1)
            return dict(result, kind=spec.kind, wavelength_nm=lens.wavelengths[spec.line],
                        field_deg=lens.fields[-1])
        if spec.kind == "pupil":
            for angle, row in zip(lens.fields, result["pupil_peaks"], strict=True):
                row["field_deg"] = angle
    progress("完成", 1, 1)
    if wave and lens.has_toroid:
        result["note"] = "同一主光线参考球，半径按 YZ 近轴出瞳确定。" + result.get("note", "")
    result.update(field_info)
    if wave and lens.aperture_type == "objectCone":
        result.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value)
    if wave_curve:
        return dict(result, kind="wave_field", rms_waves=result["curves"][0]["series"][0]["y"],
                    wavelength_nm=lens.wavelengths[spec.line])
    if spec.kind in HUYGENS_SCANS or spec.kind == "rms_field":
        return dict(result, kind=spec.kind,
                    wavelength_nm=result["wavelengths_nm"][0] if len(result["wavelengths_nm"]) == 1 else None,
                    field_deg=None if all_fields else spec.field_deg)
    if not field_info and not all_fields and lens.fields.count(spec.field_deg) == 1:
        result.update(field_x=lens.field_points()[lens.fields.index(spec.field_deg)][0], field_unit=lens.field_unit)
    return dict(result, kind=spec.kind, wavelength_nm=lens.wavelengths[spec.line],
                field_deg=spec.field_deg, surface=spec.surface)


def glass_report(lens, spec):
    from optiland.materials.agf import FORMULA_NAMES
    from .catalogs import entry, indices, transmittance

    s = lens.surfaces[spec.surface-1]
    if not isinstance(s.n, str) or not s.n.startswith("agf:"):
        raise ValueError("请先选择使用 agf: 目录玻璃的镜面。")
    glass = entry(s.n)
    lo, hi = min(lens.wavelengths), max(lens.wavelengths)
    waves = np.unique(np.r_[np.linspace(lo, hi, 101), lens.wavelengths])
    if spec.kind == "internal_transmission":
        values = transmittance(s.n, waves, s.gap)
        return dict(note=f"{s.n} · 厚度 {s.gap:g} mm，按法向路径计算，不含界面损耗。IT 表外取最近端点。",
                    curves=[curve("内部透射率 / 波长 nm", waves, T=values)],
                    columns=["波长 nm", "内透射率"], rows=np.column_stack([waves,values]).tolist())
    e = lens.environment
    values = indices(s.n, waves, e.temperature_c if e else None, e.pressure_atm if e else 1)
    return dict(note=f"{s.n} · {FORMULA_NAMES[glass.formula]} · 目录 nd {glass.nd} · Vd {glass.vd}",
                curves=[curve("相对折射率 / 波长 nm", waves, n=values)],
                columns=["波长 nm", "相对折射率"], rows=np.column_stack([waves,values]).tolist())
