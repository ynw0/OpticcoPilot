"""像面模拟（畸变 + 相对照度 + 空变 FFT PSF 卷积）与单模光纤耦合效率（复重叠积分 + 失调扫描）。"""

from __future__ import annotations

import base64
import io
import math
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field
from scipy.ndimage import map_coordinates, rotate
from scipy.signal import fftconvolve

from .aberrations import _field, _system
from .imaging import chief_ray, field_axis, normalized_field, optic, shared_aperture
from .model import Lens, Model, propagation_signs, require_coaxial


class ImageSimulation(Model):
    target: Literal["usaf_bars", "grid", "slanted_edge", "custom"] = Field(
        default="usaf_bars",
        description="内置测试靶标（usaf_bars 分辨率条纹、grid 棋盘格畸变靶、slanted_edge 斜边靶）或 custom 自定义图片",
    )
    source_image_b64: str | None = Field(
        default=None,
        description="当 target=custom 时传入 PNG/JPEG 图片的 Base64 字符串（可带 data:image/... 前缀）",
    )
    line: int | None = Field(
        default=None,
        ge=0,
        description="指定单波长索引（从 0 开始）；留空时多波长系统自动合成 RGB 彩色像面",
    )
    image_size_px: int = Field(default=256, ge=64, le=512, description="输出像面边长像素数")
    sensor_half_height_mm: float | None = Field(
        default=None,
        gt=0,
        description="像面半高（mm）；留空时按最大视场实主光线像高自动确定",
    )
    psf_grid: Literal[32, 64, 128] = Field(default=64, description="Optiland FFT PSF 光瞳采样网格")
    psf_zones: int = Field(default=3, ge=2, le=5, description="径向空变 PSF 采样区数（中心到边缘）")
    include_distortion: bool = Field(default=True, description="是否施加真实主光线畸变与倍率色差")
    include_illumination: bool = Field(default=True, description="是否施加真实相对照度衰减")
    include_psf: bool = Field(default=True, description="是否施加空变衍射 FFT PSF 卷积")


class FiberCoupling(Model):
    line: int = Field(default=0, ge=0, description="波长索引（从 0 开始）")
    field_deg: float = Field(default=0.0, description="视场角（须在镜头视场表中）")
    mfd_um: float | None = Field(
        default=None,
        gt=0,
        description="单模光纤模场直径 MFD（μm）；留空时由 fiber_na 或工作 F/# 衍射最优值换算",
    )
    fiber_na: float | None = Field(
        default=None,
        gt=0,
        lt=1,
        description="接收光纤数值孔径 NA（仅在 mfd_um 留空时按高斯基模 w0 = λ / (π·NA) 换算）",
    )
    grid: Literal[64, 128, 256] = Field(default=128, description="Optiland 光瞳采样网格数")
    decenter_x_um: float = Field(default=0.0, description="接收光纤 X 向横向偏心（μm）")
    decenter_y_um: float = Field(default=0.0, description="接收光纤 Y 向横向偏心（μm）")
    tilt_x_deg: float = Field(default=0.0, description="接收光纤 X 向倾斜角（°）")
    tilt_y_deg: float = Field(default=0.0, description="接收光纤 Y 向倾斜角（°）")
    defocus_um: float = Field(default=0.0, description="接收光纤轴向离焦（μm）")
    scan_decenter_um: float = Field(default=10.0, gt=0, le=200.0, description="横向偏心扫描半幅（μm）")
    scan_tilt_deg: float = Field(default=5.0, gt=0, le=30.0, description="倾斜扫描半幅（°）")
    scan_defocus_um: float = Field(default=50.0, gt=0, le=2000.0, description="轴向离焦扫描半幅（μm）")
    scan_points: int = Field(default=21, ge=5, le=81, description="每条失调扫描曲线的采样点数")


def _encode_png_b64(img_float: np.ndarray) -> str:
    arr = np.clip(np.round(img_float * 255.0), 0, 255).astype(np.uint8)
    mode = "RGB" if arr.ndim == 3 else "L"
    pil = Image.fromarray(arr, mode=mode)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _build_target_image(spec: ImageSimulation, color: bool) -> np.ndarray:
    n = spec.image_size_px
    if spec.target == "custom":
        if not spec.source_image_b64:
            raise ValueError("target=custom 时必须提供 source_image_b64。")
        raw = spec.source_image_b64.split(",", 1)[-1]
        pil = Image.open(io.BytesIO(base64.b64decode(raw)))
        pil = pil.convert("RGB" if color else "L").resize((n, n), Image.Resampling.BILINEAR)
        return np.asarray(pil, dtype=float) / 255.0

    yy, xx = np.mgrid[0:n, 0:n]
    u = (xx - (n - 1) / 2.0) / (n / 2.0)
    v = (yy - (n - 1) / 2.0) / (n / 2.0)
    img = np.full((n, n), 0.12, dtype=float)

    if spec.target == "grid":
        step = max(8, n // 16)
        chk = (((xx // step) + (yy // step)) % 2) == 0
        img = np.where(chk, 0.90, 0.12)
        # 叠加细网格线方便观察畸变
        line_mask = ((xx % step) == 0) | ((yy % step) == 0)
        img = np.where(line_mask, 0.55, img)
    elif spec.target == "slanted_edge":
        img[:] = 0.85
        # 中心与四象限斜边方块（倾斜 ~5.7°）
        for cx, cy, sz in [(0.0, 0.0, 0.28), (-0.55, -0.55, 0.22), (0.55, -0.55, 0.22), (-0.55, 0.55, 0.22), (0.55, 0.55, 0.22)]:
            dx = u - cx
            dy = v - cy
            ang = math.radians(6.0)
            rx = dx * math.cos(ang) + dy * math.sin(ang)
            ry = -dx * math.sin(ang) + dy * math.cos(ang)
            mask = (np.abs(rx) <= sz) & (np.abs(ry) <= sz)
            img = np.where(mask, 0.10, img)
    else:
        # usaf_bars：中心与四象限三线分辨率条纹组 + 边框参考线
        img[:] = 0.92
        centers = [(0.0, 0.0), (-0.58, -0.58), (0.58, -0.58), (-0.58, 0.58), (0.58, 0.58)]
        for cx, cy in centers:
            for g_idx, (period_px, ox, oy) in enumerate([(max(4, n // 36), -0.14, -0.10), (max(2, n // 64), 0.08, 0.06)]):
                bar_w = max(1, period_px // 2)
                bar_len = max(6, period_px * 3)
                px0 = int(round((cx + ox + 1.0) * 0.5 * n))
                py0 = int(round((cy + oy + 1.0) * 0.5 * n))
                # 3 条竖条
                for k in range(3):
                    x0 = px0 + k * period_px
                    y0 = py0
                    img[max(0, y0):min(n, y0 + bar_len), max(0, x0):min(n, x0 + bar_w)] = 0.08
                # 3 条横条
                for k in range(3):
                    x0 = px0
                    y0 = py0 + bar_len + max(2, period_px) + k * period_px
                    img[max(0, y0):min(n, y0 + bar_w), max(0, x0):min(n, x0 + bar_len)] = 0.08
        # 外框参考线
        b = max(2, n // 64)
        img[b:b + 2, b:n - b] = 0.12
        img[n - b - 2:n - b, b:n - b] = 0.12
        img[b:n - b, b:b + 2] = 0.12
        img[b:n - b, n - b - 2:n - b] = 0.12

    if color:
        return np.stack([img, img, img], axis=-1)
    return img


def _resample_psf_to_sensor(psf_2d: np.ndarray, psf_pitch_um: tuple[float, float], sensor_pitch_um: float, max_radius_px: int = 19) -> np.ndarray:
    """将 Optiland FFT PSF 精确重采样到像面传感器像素间距，保持能量守恒（sum = 1）。"""
    h, w = psf_2d.shape
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    dx_um, dy_um = psf_pitch_um
    # 估算 PSF 有效包络半径，限制核大小在奇数 [3, 2*max_radius_px+1]
    half_extent_um = min(cx * dx_um, cy * dy_um)
    k_rad = int(min(max_radius_px, max(2, math.ceil(half_extent_um / max(sensor_pitch_um, 1e-6)))))
    k_size = 2 * k_rad + 1
    offs = np.arange(-k_rad, k_rad + 1, dtype=float) * sensor_pitch_um
    oy, ox = np.meshgrid(offs, offs, indexing="ij")
    sy = cy + oy / max(dy_um, 1e-9)
    sx = cx + ox / max(dx_um, 1e-9)
    kernel = map_coordinates(psf_2d, [sy, sx], order=1, mode="constant", cval=0.0)
    kernel = np.maximum(kernel, 0.0)
    total = float(kernel.sum())
    if total <= 1e-15:
        kernel = np.zeros((k_size, k_size), dtype=float)
        kernel[k_rad, k_rad] = 1.0
    else:
        kernel /= total
    return kernel


def _psf_fwhm_um(psf_2d: np.ndarray, pitch_um: float) -> float:
    mid = psf_2d[psf_2d.shape[0] // 2, :]
    peak = float(mid.max())
    if peak <= 0:
        return 0.0
    above = np.flatnonzero(mid >= 0.5 * peak)
    if len(above) < 2:
        return float(pitch_um)
    return float((above[-1] - above[0]) * pitch_um)


def _convolve_spatially_varying(channel: np.ndarray, kernels: list[np.ndarray], zone_r_norm: list[float], rr_norm: np.ndarray, phi: np.ndarray) -> np.ndarray:
    """按径向分区 + 方位旋转（4 个主方向平滑混合）执行空变 PSF 卷积。"""
    nz = len(kernels)
    if nz == 1:
        return fftconvolve(channel, kernels[0], mode="same")

    # 中心区（r=0）旋转对称，直接 1 次卷积；离轴区按 8 个方位角旋转 PSF 并平滑插值
    n_az = 8
    az_angles = np.linspace(0.0, 2.0 * math.pi, n_az, endpoint=False)
    zone_imgs = []
    for zi, kern in enumerate(kernels):
        if zi == 0 or zone_r_norm[zi] <= 1e-6:
            zone_imgs.append(fftconvolve(channel, kern, mode="same"))
        else:
            acc = np.zeros_like(channel)
            w_sum = np.zeros_like(channel)
            dphi = 2.0 * math.pi / n_az
            for ang in az_angles:
                # 像面主光线沿 +Y（φ=π/2），将核旋转 (φ - π/2) 对齐局部子午/弧矢方向
                rot_deg = math.degrees(ang - math.pi / 2.0)
                rk = rotate(kern, angle=rot_deg, reshape=False, order=1, mode="constant", cval=0.0)
                rk = np.maximum(rk, 0.0)
                s = float(rk.sum())
                if s > 1e-15:
                    rk /= s
                diff = np.abs(np.arctan2(np.sin(phi - ang), np.cos(phi - ang)))
                w = np.maximum(0.0, 1.0 - diff / dphi)
                if np.any(w > 0):
                    conv = fftconvolve(channel, rk, mode="same")
                    acc += w * conv
                    w_sum += w
            zone_imgs.append(np.where(w_sum > 1e-12, acc / np.maximum(w_sum, 1e-12), zone_imgs[0]))

    # 沿径向线性混合相邻分区
    out = np.zeros_like(channel)
    r_clamped = np.clip(rr_norm, zone_r_norm[0], zone_r_norm[-1])
    for zi in range(nz - 1):
        r0, r1 = zone_r_norm[zi], zone_r_norm[zi + 1]
        if r1 <= r0:
            continue
        mask = (r_clamped >= r0) & (r_clamped <= r1 if zi == nz - 2 else r_clamped < r1)
        t = np.clip((r_clamped - r0) / (r1 - r0), 0.0, 1.0)
        out = np.where(mask, (1.0 - t) * zone_imgs[zi] + t * zone_imgs[zi + 1], out)
    return out


def image_simulation(lens: Lens, spec: ImageSimulation) -> dict:
    """像面模拟：基于 Optiland 真实主光线畸变、相对照度与多区空变 FFT PSF 卷积生成模拟成像图。"""
    from optiland.analysis.relative_illumination import RelativeIllumination
    from optiland.psf.fft import FFTPSF

    require_coaxial(lens, "同轴像面模拟")
    if spec.line is not None and spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")

    lens_eff = shared_aperture(lens)
    final_sign = propagation_signs(lens_eff)[-1]

    # 选择模拟通道：单色（指定 line 或仅 1 个波长）或 RGB 三通道
    if spec.line is not None or len(lens_eff.wavelengths) == 1:
        ch_lines = [spec.line if spec.line is not None else 0]
        is_color = False
    else:
        # 按波长从长到短映射 R / G / B
        order = sorted(range(len(lens_eff.wavelengths)), key=lambda i: lens_eff.wavelengths[i], reverse=True)
        if len(order) == 2:
            ch_lines = [order[0], order[0], order[1]]
        else:
            ch_lines = [order[0], order[len(order) // 2], order[-1]]
        is_color = True

    ref_line = ch_lines[1] if is_color else ch_lines[0]
    ref_sys = optic(lens_eff, ref_line)
    angles = field_axis(lens_eff, 17)
    max_field = float(angles[-1]) if len(angles) else 0.0
    if max_field <= 0.0:
        raise ValueError("像面模拟需要至少一个非零视场。")

    # 参考主光线像高曲线，确定像面半高
    ref_rays = [chief_ray(ref_sys, float(a), propagation_sign=final_sign) for a in angles]
    valid_heights = [abs(r["height_mm"]) for r in ref_rays if r is not None]
    if not valid_heights or max(valid_heights) <= 0:
        raise ValueError("无法追迹主光线确定像面尺寸。")
    full_height_mm = max(valid_heights)
    half_h_mm = float(spec.sensor_half_height_mm) if spec.sensor_half_height_mm is not None else full_height_mm
    n = spec.image_size_px
    sensor_pitch_um = (2.0 * half_h_mm * 1000.0) / n

    source_img = _build_target_image(spec, color=is_color)

    # 归一化像面网格坐标（单位 mm 与相对像高）
    yy, xx = np.mgrid[0:n, 0:n]
    x_mm = (xx - (n - 1) / 2.0) * (2.0 * half_h_mm / n)
    y_mm = ((n - 1) / 2.0 - yy) * (2.0 * half_h_mm / n)
    rr_mm = np.hypot(x_mm, y_mm)
    rr_norm = rr_mm / max(full_height_mm, 1e-9)
    phi = np.arctan2(y_mm, x_mm)

    zone_fracs = np.linspace(0.0, 1.0, spec.psf_zones).tolist()
    zone_angles = [f * max_field for f in zone_fracs]

    # 逐通道（去重计算相同波长）完成畸变、相对照度与空变 PSF 卷积
    unique_lines = list(dict.fromkeys(ch_lines))
    channel_cache: dict[int, tuple[np.ndarray, list[dict], float, float]] = {}

    for li in unique_lines:
        sys_i = ref_sys if li == ref_line else optic(lens_eff, li)
        rays_i = ref_rays if li == ref_line else [chief_ray(sys_i, float(a), propagation_sign=final_sign) for a in angles]

        # 1) 真实主光线高度与近轴参考高度（用于畸变映射）
        real_h = np.array([abs(r["height_mm"]) if r is not None else np.nan for r in rays_i], dtype=float)
        ok_h = np.isfinite(real_h)
        if not ok_h.any():
            raise ValueError(f"波长 {lens_eff.wavelengths[li]:g} nm 主光线追迹失败。")
        # 近轴线性斜率由最小非零视场确定
        nonzero_idx = np.flatnonzero(ok_h & (angles > 0))
        slope = float(real_h[nonzero_idx[0]] / math.tan(math.radians(angles[nonzero_idx[0]]))) if len(nonzero_idx) else float(full_height_mm / max(max_field, 1e-6))
        ideal_h = np.array([slope * math.tan(math.radians(a)) for a in angles], dtype=float)
        dist_pct = np.where(ideal_h > 1e-9, (real_h - ideal_h) / ideal_h * 100.0, 0.0)
        max_dist_pct = float(np.nanmax(np.abs(dist_pct))) if np.isfinite(dist_pct).any() else 0.0

        # 2) 相对照度曲线
        ri_data = RelativeIllumination(sys_i, num_fields=len(angles), num_pupil=24).data
        ri_raw = np.asarray(ri_data["relative_illumination"][0], dtype=float)
        ri_ok = np.asarray(ri_data["reliable"][0], dtype=bool) & np.isfinite(ri_raw)
        if ri_ok.any():
            ri_curve = np.interp(angles, angles[ri_ok], np.clip(ri_raw[ri_ok], 0.0, 1.0))
        else:
            ri_curve = np.ones_like(angles)
        corner_ri_pct = float(ri_curve[-1] * 100.0)

        # 3) 空变 FFT PSF 核
        kernels = []
        zone_meta = []
        valid_zone_r = []
        for z_frac, z_ang in zip(zone_fracs, zone_angles, strict=True):
            hy = float(normalized_field(sys_i, z_ang)) if max_field > 0 else 0.0
            try:
                psf_obj = FFTPSF(sys_i, (0.0, hy), "primary", num_rays=spec.psf_grid, grid_size=spec.psf_grid * 2)
                psf_2d = np.asarray(psf_obj.psf, dtype=float)
                px_axis, _ = psf_obj.cross_section(axis="x", through="center")
                py_axis, _ = psf_obj.cross_section(axis="y", through="center")
                pitch_x = abs(float(px_axis[1] - px_axis[0]))
                pitch_y = abs(float(py_axis[1] - py_axis[0]))
                strehl = float(np.asarray(psf_obj.strehl_ratio()).item())
                kern = _resample_psf_to_sensor(psf_2d, (pitch_x, pitch_y), sensor_pitch_um)
                fwhm = _psf_fwhm_um(psf_2d, pitch_x)
                kernels.append(kern)
                valid_zone_r.append(z_frac)
                zone_meta.append({
                    "field_deg": float(z_ang),
                    "relative_field": float(z_frac),
                    "strehl": strehl,
                    "fwhm_um": fwhm,
                    "distortion_pct": float(np.interp(z_ang, angles[ok_h], dist_pct[ok_h])),
                    "relative_illumination_pct": float(np.interp(z_ang, angles, ri_curve * 100.0)),
                })
            except Exception:
                continue
        if not kernels:
            raise ValueError(f"波长 {lens_eff.wavelengths[li]:g} nm 无法计算有效 FFT PSF。")

        # 取对应源图像通道
        src_ch = source_img[:, :, 0] if is_color else source_img
        if is_color:
            ch_idx = ch_lines.index(li)
            src_ch = source_img[:, :, ch_idx]

        # Step A: 真实畸变反向映射（将输出像面 r_real 映射回理想像面 r_ideal）
        if spec.include_distortion and ok_h.sum() >= 2:
            r_real_valid = real_h[ok_h]
            r_ideal_valid = ideal_h[ok_h]
            order_r = np.argsort(r_real_valid)
            r_src_mm = np.interp(rr_mm, r_real_valid[order_r], r_ideal_valid[order_r])
            scale = np.where(rr_mm > 1e-12, r_src_mm / np.maximum(rr_mm, 1e-12), 1.0)
            src_x_px = (n - 1) / 2.0 + (x_mm * scale) / (2.0 * half_h_mm / n)
            src_y_px = (n - 1) / 2.0 - (y_mm * scale) / (2.0 * half_h_mm / n)
            warped = map_coordinates(src_ch, [src_y_px, src_x_px], order=1, mode="nearest")
        else:
            warped = src_ch.copy()

        # Step B: 相对照度衰减
        if spec.include_illumination:
            r_real_valid = real_h[ok_h]
            ri_valid = ri_curve[ok_h]
            order_r = np.argsort(r_real_valid)
            ri_map = np.interp(rr_mm, r_real_valid[order_r], ri_valid[order_r])
            warped = warped * ri_map

        # Step C: 空变 FFT PSF 卷积
        if spec.include_psf:
            sim_ch = _convolve_spatially_varying(warped, kernels, valid_zone_r, rr_norm, phi)
        else:
            sim_ch = warped

        channel_cache[li] = (np.clip(sim_ch, 0.0, 1.0), zone_meta, max_dist_pct, corner_ri_pct)

    if is_color:
        sim_img = np.stack([channel_cache[li][0] for li in ch_lines], axis=-1)
    else:
        sim_img = channel_cache[ch_lines[0]][0]

    ref_zones = channel_cache[ref_line][1]
    max_dist_pct = channel_cache[ref_line][2]
    corner_ri_pct = channel_cache[ref_line][3]

    src_std = float(np.std(source_img))
    sim_std = float(np.std(sim_img))
    contrast_retention = sim_std / src_std if src_std > 1e-9 else 1.0

    return {
        "target": spec.target,
        "color": is_color,
        "wavelengths_nm": [lens_eff.wavelengths[li] for li in ch_lines],
        "reference_wavelength_nm": lens_eff.wavelengths[ref_line],
        "image_size_px": n,
        "sensor_width_mm": float(2.0 * half_h_mm),
        "sensor_height_mm": float(2.0 * half_h_mm),
        "pixel_pitch_um": float(sensor_pitch_um),
        "max_field_deg": max_field,
        "include_distortion": spec.include_distortion,
        "include_illumination": spec.include_illumination,
        "include_psf": spec.include_psf,
        "summary": {
            "max_distortion_pct": max_dist_pct,
            "corner_illumination_pct": corner_ri_pct,
            "center_strehl": ref_zones[0]["strehl"] if ref_zones else None,
            "edge_strehl": ref_zones[-1]["strehl"] if ref_zones else None,
            "contrast_retention": float(contrast_retention),
        },
        "psf_zones": ref_zones,
        "source_png_b64": _encode_png_b64(source_img),
        "simulated_png_b64": _encode_png_b64(sim_img),
    }


def _fiber_overlap(
    e_img: np.ndarray,
    x_um: np.ndarray,
    y_um: np.ndarray,
    w0_um: float,
    wave_um: float,
    dx_um: float = 0.0,
    dy_um: float = 0.0,
    tilt_x_deg: float = 0.0,
    tilt_y_deg: float = 0.0,
    defocus_um: float = 0.0,
    img_energy: float | None = None,
) -> float:
    """计算像面复振幅 E_img 与单模高斯光纤基模 E_f 的精确二维复重叠积分 η_recv。"""
    k = 2.0 * math.pi / wave_um
    z_r = math.pi * w0_um * w0_um / wave_um
    if abs(defocus_um) > 1e-12:
        wz = w0_um * math.sqrt(1.0 + (defocus_um / z_r) ** 2)
        rz = defocus_um * (1.0 + (z_r / defocus_um) ** 2)
    else:
        wz = w0_um
        rz = math.inf

    rx = x_um - dx_um
    ry = y_um - dy_um
    r2 = rx * rx + ry * ry
    amp_f = np.exp(-r2 / (wz * wz))
    phase = np.zeros_like(r2)
    if math.isfinite(rz):
        phase = phase - k * r2 / (2.0 * rz)
    if abs(tilt_x_deg) > 1e-12:
        phase = phase + k * math.sin(math.radians(tilt_x_deg)) * rx
    if abs(tilt_y_deg) > 1e-12:
        phase = phase + k * math.sin(math.radians(tilt_y_deg)) * ry

    e_f = amp_f * np.exp(1j * phase)
    e_f_energy = float(np.sum(np.abs(e_f) ** 2))
    if e_f_energy <= 1e-30:
        return 0.0
    if img_energy is None:
        img_energy = float(np.sum(np.abs(e_img) ** 2))
    if img_energy <= 1e-30:
        return 0.0
    overlap = np.sum(e_img * np.conj(e_f))
    eta = float((abs(overlap) ** 2) / (img_energy * e_f_energy))
    return float(min(1.0, max(0.0, eta)))


def fiber_coupling(lens: Lens, spec: FiberCoupling) -> dict:
    """单模光纤耦合效率（对标 Zemax Single Mode Fiber Coupling）：复重叠积分 + 偏心/倾斜/离焦失调扫描。"""
    from optiland.psf.fft import FFTPSF

    require_coaxial(lens, "同轴单模光纤耦合效率分析")
    system = _system(lens, spec.line)
    field = _field(system, lens, spec.field_deg)
    if chief_ray(system, spec.field_deg) is None:
        raise ValueError(f"{spec.field_deg:g}° 主光线未通过，无法计算光纤耦合。")

    wave_um = lens.wavelengths[spec.line] / 1000.0
    psf = FFTPSF(system, field, "primary", num_rays=spec.grid, grid_size=spec.grid * 2)

    # 复用 Optiland FFTPSF 生成的复瞳函数，计算精确复振幅像面场 E_img(x, y)
    padded_pupils = psf._pad_pupils()
    e_img = np.asarray(np.fft.fftshift(np.fft.fft2(np.fft.ifftshift(padded_pupils[0]))), dtype=complex)
    if not np.isfinite(e_img).all() or float(np.sum(np.abs(e_img) ** 2)) <= 0:
        raise ValueError("当前视场没有有效的衍射复振幅场。")

    # 坐标网格（单位 μm），以像面复振幅峰值/中心对齐
    x_axis, _ = psf.cross_section(axis="x", through="center")
    y_axis, _ = psf.cross_section(axis="y", through="center")
    x_1d = np.asarray(x_axis, dtype=float)
    y_1d = np.asarray(y_axis, dtype=float)
    x_1d = x_1d - x_1d[len(x_1d) // 2]
    y_1d = y_1d - y_1d[len(y_1d) // 2]
    yy_um, xx_um = np.meshgrid(y_1d, x_1d, indexing="ij")

    # 估算工作 F/# 与圆瞳平均透过率
    pupil_data = psf.get_data(field, system.primary_wavelength)
    pupil_int = np.asarray(pupil_data.intensity, dtype=float).ravel()
    pupil_trans = float(np.mean(pupil_int)) if pupil_int.size else 1.0
    pupil_trans = float(min(1.0, max(0.0, pupil_trans)))

    efl_mm = abs(float(system.paraxial.f2()))
    epd_mm = float(lens.epd) if lens.epd else float(system.paraxial.EPD())
    fno = efl_mm / max(epd_mm, 1e-9)

    # 确定单模光纤模场半径 w0（μm）
    if spec.mfd_um is not None:
        w0_um = 0.5 * float(spec.mfd_um)
        mode_source = "mfd_um"
    elif spec.fiber_na is not None:
        w0_um = wave_um / (math.pi * float(spec.fiber_na))
        mode_source = "fiber_na"
    else:
        # 衍射极限最优匹配：β = π·w0 / (2·λ·F/#) ≈ 1.121 => w0 ≈ 0.7136 * λ * F/#
        w0_um = 0.7136 * wave_um * fno
        mode_source = "optimal_match"
    mfd_um = 2.0 * w0_um
    fiber_na = wave_um / (math.pi * w0_um)

    img_energy = float(np.sum(np.abs(e_img) ** 2))
    eta_recv = _fiber_overlap(
        e_img, xx_um, yy_um, w0_um, wave_um,
        dx_um=spec.decenter_x_um, dy_um=spec.decenter_y_um,
        tilt_x_deg=spec.tilt_x_deg, tilt_y_deg=spec.tilt_y_deg,
        defocus_um=spec.defocus_um, img_energy=img_energy,
    )
    eta_sys = eta_recv * pupil_trans
    loss_db = -10.0 * math.log10(eta_sys) if eta_sys > 1e-12 else None

    # 1D 失调扫描（横向偏心 X/Y、倾斜 X/Y、轴向离焦 Z）
    dec_vals = np.linspace(-spec.scan_decenter_um, spec.scan_decenter_um, spec.scan_points)
    tilt_vals = np.linspace(-spec.scan_tilt_deg, spec.scan_tilt_deg, spec.scan_points)
    def_vals = np.linspace(-spec.scan_defocus_um, spec.scan_defocus_um, spec.scan_points)

    scan_dx = [
        {
            "offset": float(v),
            "receiver_efficiency": _fiber_overlap(
                e_img, xx_um, yy_um, w0_um, wave_um,
                dx_um=spec.decenter_x_um + float(v), dy_um=spec.decenter_y_um,
                tilt_x_deg=spec.tilt_x_deg, tilt_y_deg=spec.tilt_y_deg,
                defocus_um=spec.defocus_um, img_energy=img_energy,
            ),
        }
        for v in dec_vals
    ]
    scan_dy = [
        {
            "offset": float(v),
            "receiver_efficiency": _fiber_overlap(
                e_img, xx_um, yy_um, w0_um, wave_um,
                dx_um=spec.decenter_x_um, dy_um=spec.decenter_y_um + float(v),
                tilt_x_deg=spec.tilt_x_deg, tilt_y_deg=spec.tilt_y_deg,
                defocus_um=spec.defocus_um, img_energy=img_energy,
            ),
        }
        for v in dec_vals
    ]
    scan_tx = [
        {
            "offset": float(v),
            "receiver_efficiency": _fiber_overlap(
                e_img, xx_um, yy_um, w0_um, wave_um,
                dx_um=spec.decenter_x_um, dy_um=spec.decenter_y_um,
                tilt_x_deg=spec.tilt_x_deg + float(v), tilt_y_deg=spec.tilt_y_deg,
                defocus_um=spec.defocus_um, img_energy=img_energy,
            ),
        }
        for v in tilt_vals
    ]
    scan_dz = [
        {
            "offset": float(v),
            "receiver_efficiency": _fiber_overlap(
                e_img, xx_um, yy_um, w0_um, wave_um,
                dx_um=spec.decenter_x_um, dy_um=spec.decenter_y_um,
                tilt_x_deg=spec.tilt_x_deg, tilt_y_deg=spec.tilt_y_deg,
                defocus_um=spec.defocus_um + float(v), img_energy=img_energy,
            ),
        }
        for v in def_vals
    ]
    for curve in (scan_dx, scan_dy, scan_tx, scan_dz):
        for pt in curve:
            pt["system_efficiency"] = pt["receiver_efficiency"] * pupil_trans

    # 计算 1 dB 失调容差（半宽）
    def _tol_1db(curve: list[dict]) -> float | None:
        peak = max((p["receiver_efficiency"] for p in curve), default=0.0)
        if peak <= 1e-12:
            return None
        thresh = peak * (10.0 ** (-0.1))  # -1 dB ≈ 79.43% of peak
        above = [p["offset"] for p in curve if p["receiver_efficiency"] >= thresh]
        if len(above) < 2:
            return None
        return float(0.5 * (max(above) - min(above)))

    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "line": spec.line,
        "field_deg": spec.field_deg,
        "grid": spec.grid,
        "mfd_um": float(mfd_um),
        "waist_um": float(w0_um),
        "fiber_na": float(fiber_na),
        "mode_source": mode_source,
        "working_fno": float(fno),
        "strehl": float(np.asarray(psf.strehl_ratio()).item()),
        "summary": {
            "receiver_efficiency": eta_recv,
            "pupil_transmission": pupil_trans,
            "system_efficiency": eta_sys,
            "insertion_loss_db": loss_db,
            "tolerance_1db_decenter_x_um": _tol_1db(scan_dx),
            "tolerance_1db_decenter_y_um": _tol_1db(scan_dy),
            "tolerance_1db_tilt_x_deg": _tol_1db(scan_tx),
            "tolerance_1db_defocus_um": _tol_1db(scan_dz),
        },
        "alignment": {
            "decenter_x_um": spec.decenter_x_um,
            "decenter_y_um": spec.decenter_y_um,
            "tilt_x_deg": spec.tilt_x_deg,
            "tilt_y_deg": spec.tilt_y_deg,
            "defocus_um": spec.defocus_um,
        },
        "scans": {
            "decenter_x_um": scan_dx,
            "decenter_y_um": scan_dy,
            "tilt_x_deg": scan_tx,
            "defocus_um": scan_dz,
        },
    }
