"""像面模拟（畸变 + 相对照度 + 空变 FFT PSF 卷积）与单模光纤耦合效率（复重叠积分 + 失调扫描）。"""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field
from scipy.ndimage import map_coordinates, rotate
from scipy.signal import fftconvolve

from .aberrations import _system
from .imaging import chief_intercept, chief_ray, fft_psf, field_axis, normalized_field, optic, selected_field as _field, shared_aperture
from .model import Lens, Model, propagation_signs, require_coaxial, require_transmissive


_SCENE_TARGETS = frozenset({
    "scene_person", "scene_car", "scene_drone", "scene_aircraft",
    "scene_landscape", "scene_forest", "scene_crowd",
    "scene_armored_vehicle", "scene_night_street",
    "scene_ship", "scene_ground_person", "scene_forest_person",
    "scene_camo_person", "scene_road_traffic", "scene_harbor_boats",
})
_SIM_TARGETS_DIR = Path(__file__).resolve().parent / "static" / "sim_targets"

# 各内置靶标与真实场景的默认物理宽度（m）；用户填写 target_size_m 时优先使用用户值。
_DEFAULT_TARGET_SIZE_M: dict[str, float] = {
    "usaf_bars": 1.0,
    "grid": 1.0,
    "slanted_edge": 1.0,
    "siemens_star": 1.0,
    "color_checker": 0.3,
    "dot_array": 1.0,
    "resolution_chart": 1.0,
    "scene_person": 1.8,
    "scene_car": 4.5,
    "scene_drone": 0.6,
    "scene_aircraft": 35.0,
    "scene_armored_vehicle": 7.0,
    "scene_crowd": 12.0,
    "scene_night_street": 18.0,
    "scene_forest": 40.0,
    "scene_landscape": 150.0,
    "scene_ship": 45.0,
    "scene_ground_person": 1.8,
    "scene_forest_person": 1.8,
    "scene_camo_person": 1.8,
    "scene_road_traffic": 16.0,
    "scene_harbor_boats": 25.0,
    "custom": 2.0,
}


class ImageSimulation(Model):
    target: Literal[
        "usaf_bars", "grid", "slanted_edge", "siemens_star", "color_checker",
        "dot_array", "resolution_chart",
        "scene_person", "scene_car", "scene_drone", "scene_aircraft",
        "scene_landscape", "scene_forest", "scene_crowd",
        "scene_armored_vehicle", "scene_night_street",
        "scene_ship", "scene_ground_person", "scene_forest_person",
        "scene_camo_person", "scene_road_traffic", "scene_harbor_boats",
        "custom",
    ] = Field(
        default="usaf_bars",
        description="内置光学靶标（usaf_bars、grid、slanted_edge、siemens_star、color_checker、dot_array、resolution_chart）、真实场景（scene_person/car/drone/aircraft/landscape/forest/crowd/armored_vehicle/night_street）或 custom 自定义图片",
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
    object_distance_m: float | None = Field(
        default=None,
        gt=0,
        description="目标物距（m）；留空沿用镜头默认物距/无穷远，填写后按有限物距实光线追迹模拟离焦/景深与视场覆盖",
    )
    target_size_m: float | None = Field(
        default=None,
        gt=0,
        description="目标物理宽度（m）；填写 object_distance_m 时生效，留空则自动采用当前靶标/场景的真实默认物理尺寸",
    )
    refocus_for_distance: bool = Field(
        default=False,
        description="填写物距时是否自动近轴对焦到该物距（关闭则保持当前像面位置以观察真实离焦模糊）",
    )
    preprojected_fov: bool = Field(
        default=False,
        description="源图是否已由 3D 白模导演台按当前镜头视场角完成透视投影（为真时跳过二次缩放，仅按物距追迹离焦与像差）",
    )
    illumination_preset: Literal[
        "daylight", "overcast", "twilight", "urban_night",
        "full_moon", "quarter_moon", "starlight", "overcast_starlight", "custom_lux",
    ] = Field(
        default="daylight",
        description="场景照度预设：daylight(默认无噪声)、overcast(1000 lx)、twilight(10 lx)、urban_night(1 lx)、full_moon(0.1 lx)、quarter_moon(0.01 lx)、starlight(0.001 lx 星光)、overcast_starlight(0.0001 lx 极暗星光)、custom_lux",
    )
    scene_lux: float | None = Field(
        default=None,
        gt=0,
        description="自定义场景照度（lux）；填写后优先于预设照度",
    )
    exposure_ms: float = Field(default=33.3, gt=0, le=10000.0, description="传感器曝光时间（ms，默认 33.3 ms ≈ 30 fps）")
    quantum_efficiency: float = Field(default=0.65, gt=0, le=1.0, description="传感器量子效率 QE")
    read_noise_e: float = Field(default=2.0, ge=0, le=100.0, description="传感器读出噪声（e- RMS）")
    auto_gain: bool = Field(default=True, description="低照度时是否启用自动增益（AGC）提亮显示噪声与信噪比")
    psf_grid: Literal[32, 64, 128] = Field(default=64, description="Optiland FFT PSF 光瞳采样网格")
    psf_zones: int = Field(default=3, ge=2, le=5, description="径向空变 PSF 采样区数（中心到边缘）")
    include_distortion: bool = Field(default=True, description="是否施加真实主光线畸变与倍率色差")
    include_illumination: bool = Field(default=True, description="是否施加真实相对照度衰减")
    include_psf: bool = Field(default=True, description="是否施加空变衍射 FFT PSF 卷积")
    spectral_mode: Literal[
        "visible", "lltv", "lwir_white_hot", "lwir_black_hot", "lwir_ironbow",
    ] = Field(
        default="visible",
        description="成像波段模式：visible(可见光)、lltv(微光夜视)、lwir_white_hot(长波红外白热)、lwir_black_hot(长波红外黑热)、lwir_ironbow(长波红外铁红伪彩)",
    )
    thermal_netd_mk: float = Field(default=50.0, ge=0.0, le=500.0, description="红外热像仪噪声等效温差 NETD（mK）")
    motion_speed_mps: float = Field(default=0.0, ge=0.0, le=500.0, description="目标相对横向运动速度（m/s）")
    motion_angle_deg: float = Field(default=0.0, ge=-180.0, le=180.0, description="目标运动模糊方向角（°）")
    jitter_urad: float = Field(default=0.0, ge=0.0, le=5000.0, description="平台/吊舱残余角抖动 RMS（μrad）")
    target_critical_dim_m: float | None = Field(
        default=None, gt=0,
        description="目标特征尺寸（m，用于 Johnson 准则探测/识别/辨认判读）",
    )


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


def _apply_motion_and_jitter(
    img: np.ndarray,
    *,
    efl_mm: float,
    object_distance_m: float | None,
    pixel_pitch_um: float,
    exposure_ms: float,
    motion_speed_mps: float,
    motion_angle_deg: float,
    jitter_urad: float,
) -> tuple[np.ndarray, dict]:
    """Apply linear target motion blur and high-frequency platform/gimbal jitter PSF."""
    dist_m = float(object_distance_m) if (object_distance_m and object_distance_m > 0) else 50.0
    exp_s = max(0.0, float(exposure_ms)) * 1e-3
    pitch_um = max(0.1, float(pixel_pitch_um))
    efl = max(0.5, abs(float(efl_mm)))

    motion_blur_px = (efl * (float(motion_speed_mps) * exp_s / dist_m) * 1000.0) / pitch_um if motion_speed_mps > 0 else 0.0
    jitter_blur_px = (efl * (float(jitter_urad) * 1e-6) * 1000.0) / pitch_um if jitter_urad > 0 else 0.0

    out = img
    if motion_blur_px > 0.35 or jitter_blur_px > 0.2:
        # Build combined 2D kernel
        half_m = int(math.ceil(motion_blur_px * 0.5))
        half_j = int(math.ceil(jitter_blur_px * 3.0))
        rad = max(2, min(48, half_m + half_j + 1))
        ksize = 2 * rad + 1
        kernel = np.zeros((ksize, ksize), dtype=float)
        if motion_blur_px > 0.35:
            steps = max(3, int(math.ceil(motion_blur_px * 3.0)))
            ang = math.radians(float(motion_angle_deg))
            ca, sa = math.cos(ang), math.sin(ang)
            ts = np.linspace(-0.5 * motion_blur_px, 0.5 * motion_blur_px, steps)
            for t in ts:
                kx = rad + t * ca
                ky = rad - t * sa
                ix, iy = int(math.floor(kx)), int(math.floor(ky))
                fx, fy = kx - ix, ky - iy
                for dx, wx in ((0, 1.0 - fx), (1, fx)):
                    for dy, wy in ((0, 1.0 - fy), (1, fy)):
                        xx, yy = ix + dx, iy + dy
                        if 0 <= xx < ksize and 0 <= yy < ksize:
                            kernel[yy, xx] += wx * wy
        else:
            kernel[rad, rad] = 1.0
        ksum = float(kernel.sum())
        if ksum > 0:
            kernel /= ksum
        if jitter_blur_px > 0.2:
            yy, xx = np.mgrid[-rad:rad + 1, -rad:rad + 1]
            g = np.exp(-0.5 * (xx * xx + yy * yy) / (jitter_blur_px * jitter_blur_px))
            g /= float(g.sum())
            kernel = fftconvolve(kernel, g, mode="same")
            ksum = float(kernel.sum())
            if ksum > 0:
                kernel /= ksum

        if out.ndim == 3:
            out = np.stack([fftconvolve(out[:, :, c], kernel, mode="same") for c in range(out.shape[2])], axis=-1)
        else:
            out = fftconvolve(out, kernel, mode="same")
        out = np.clip(out, 0.0, 1.0)

    return out, {
        "efl_mm": float(efl),
        "exposure_ms": float(exposure_ms),
        "motion_speed_mps": float(motion_speed_mps),
        "motion_angle_deg": float(motion_angle_deg),
        "jitter_urad": float(jitter_urad),
        "motion_blur_px": float(motion_blur_px),
        "jitter_blur_px": float(jitter_blur_px),
    }


def _ironbow_lut(v: np.ndarray) -> np.ndarray:
    """Map scalar [0,1] thermal intensity to Ironbow RGB palette."""
    stops = np.array([0.0, 0.18, 0.38, 0.60, 0.80, 1.0], dtype=float)
    r = np.interp(v, stops, [0.02, 0.18, 0.58, 0.90, 0.99, 1.00])
    g = np.interp(v, stops, [0.01, 0.04, 0.10, 0.34, 0.78, 0.99])
    b = np.interp(v, stops, [0.08, 0.42, 0.52, 0.16, 0.06, 0.88])
    return np.stack([r, g, b], axis=-1)


def _apply_spectral_mode(
    img: np.ndarray,
    inside: np.ndarray,
    *,
    spectral_mode: str,
    thermal_netd_mk: float,
) -> tuple[np.ndarray, dict | None]:
    if spectral_mode == "visible":
        return img, None
    gray = (0.299 * img[:, :, 0] + 0.587 * img[:, :, 1] + 0.114 * img[:, :, 2]) if img.ndim == 3 else img.copy()
    rng = np.random.default_rng(2026)

    if spectral_mode == "lltv":
        # Low-light image intensifier (P43 green phosphor + slight shot noise)
        noise = rng.normal(0.0, 0.032, size=gray.shape)
        val = np.clip(np.power(np.clip(gray, 0.0, 1.0), 0.78) * 1.15 + noise, 0.0, 1.0)
        rgb = np.stack([val * 0.16, val * 0.96, val * 0.32], axis=-1)
        rgb = np.where(inside[:, :, None], rgb, 0.0)
        return np.clip(rgb, 0.0, 1.0), {"mode": "lltv", "label": "微光夜视 (P43)"}

    # LWIR thermal modes (8-14 um): add NETD noise assuming 40 K display dynamic span
    netd_k = max(0.0, float(thermal_netd_mk)) * 1e-3
    sigma = netd_k / 40.0
    if sigma > 0:
        gray = np.clip(gray + rng.normal(0.0, sigma, size=gray.shape), 0.0, 1.0)
    if spectral_mode == "lwir_black_hot":
        inv = 1.0 - gray
        rgb = np.stack([inv, inv, inv], axis=-1)
        label = f"LWIR 黑热 (NETD {thermal_netd_mk:g} mK)"
    elif spectral_mode == "lwir_ironbow":
        rgb = _ironbow_lut(gray)
        label = f"LWIR 铁红伪彩 (NETD {thermal_netd_mk:g} mK)"
    else:
        rgb = np.stack([gray, gray, gray], axis=-1)
        label = f"LWIR 白热 (NETD {thermal_netd_mk:g} mK)"
    rgb = np.where(inside[:, :, None], rgb, 0.0)
    return np.clip(rgb, 0.0, 1.0), {
        "mode": spectral_mode,
        "label": label,
        "thermal_netd_mk": float(thermal_netd_mk),
    }


def _compute_johnson_criteria(
    *,
    efl_mm: float,
    object_distance_m: float | None,
    target_critical_dim_m: float | None,
    pixel_pitch_um: float,
    motion_blur_px: float,
    jitter_blur_px: float,
    center_strehl: float | None,
) -> dict | None:
    if not object_distance_m or object_distance_m <= 0 or not target_critical_dim_m or target_critical_dim_m <= 0:
        return None
    efl = max(0.5, abs(float(efl_mm)))
    pitch_um = max(0.1, float(pixel_pitch_um))
    target_px = (float(target_critical_dim_m) * efl * 1000.0) / (float(object_distance_m) * pitch_um)
    blur_sigma_px = math.sqrt((motion_blur_px ** 2) / 12.0 + jitter_blur_px ** 2)
    # Optical resolution factor from Strehl (soft degradation)
    opt_factor = math.sqrt(max(0.15, min(1.0, float(center_strehl)))) if center_strehl is not None else 1.0
    resolved_cycles = (target_px * opt_factor) / (2.0 * math.sqrt(1.0 + blur_sigma_px ** 2))
    det = resolved_cycles >= 1.0
    rec = resolved_cycles >= 4.0
    ident = resolved_cycles >= 6.4
    if ident:
        status_label, level = "可辨认 (ID)", "identification"
    elif rec:
        status_label, level = "可识别 (REC)", "recognition"
    elif det:
        status_label, level = "仅可探测 (DET)", "detection"
    else:
        status_label, level = "低于探测阈值", "none"
    return {
        "efl_mm": float(efl),
        "critical_dim_m": float(target_critical_dim_m),
        "object_distance_m": float(object_distance_m),
        "target_pixels": float(target_px),
        "resolved_cycles": float(resolved_cycles),
        "detection": det,
        "recognition": rec,
        "identification": ident,
        "level": level,
        "status_label": status_label,
    }


def _encode_png_b64(img_float: np.ndarray) -> str:
    arr = np.clip(np.round(img_float * 255.0), 0, 255).astype(np.uint8)
    mode = "RGB" if arr.ndim == 3 else "L"
    pil = Image.fromarray(arr, mode=mode)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


_MACBETH_24 = [
    (115, 82, 68), (194, 150, 130), (98, 122, 157), (87, 108, 67), (133, 128, 177), (103, 189, 170),
    (214, 126, 44), (80, 91, 166), (193, 90, 99), (94, 60, 108), (157, 188, 64), (224, 163, 46),
    (56, 61, 150), (70, 148, 73), (175, 54, 60), (231, 199, 31), (187, 86, 149), (8, 133, 161),
    (243, 243, 242), (200, 200, 200), (160, 160, 160), (122, 122, 121), (85, 85, 85), (52, 52, 52),
]


def _build_space_backdrop(
    n: int,
    *,
    is_rgb: bool,
    is_scene: bool,
    illumination_preset: str,
    scene_lux: float | None,
) -> tuple[np.ndarray, np.ndarray | float]:
    """构造与环境照度匹配的物空间背景（户外天空-地平线-地面或光学暗室背景）及大气雾光基准色。"""
    lux = float(scene_lux) if scene_lux is not None else _ILLUMINATION_LUX.get(illumination_preset, 10000.0)
    y = np.linspace(0.0, 1.0, n)[:, None]
    horizon = 0.52

    if is_scene:
        if lux >= 500.0:  # 日光 / 阴天
            sky_top = np.array([0.46, 0.64, 0.84]) if lux >= 3000.0 else np.array([0.62, 0.67, 0.72])
            sky_hor = np.array([0.78, 0.85, 0.91]) if lux >= 3000.0 else np.array([0.75, 0.78, 0.80])
            gnd_hor = np.array([0.44, 0.47, 0.40])
            gnd_bot = np.array([0.26, 0.29, 0.23])
            airlight = sky_hor
        elif lux >= 3.0:  # 黄昏 / 黎明
            sky_top = np.array([0.14, 0.20, 0.36])
            sky_hor = np.array([0.55, 0.40, 0.34])
            gnd_hor = np.array([0.22, 0.20, 0.19])
            gnd_bot = np.array([0.11, 0.11, 0.12])
            airlight = np.array([0.36, 0.31, 0.34])
        else:  # 城市夜景 / 月光 / 星光
            sky_top = np.array([0.05, 0.08, 0.16])
            sky_hor = np.array([0.12, 0.17, 0.26])
            gnd_hor = np.array([0.10, 0.12, 0.14])
            gnd_bot = np.array([0.05, 0.06, 0.07])
            airlight = sky_hor
    else:
        # 光学实验室/暗室靶场背景
        if lux >= 500.0:
            sky_top = np.array([0.24, 0.27, 0.31])
            sky_hor = np.array([0.32, 0.35, 0.39])
            gnd_hor = np.array([0.20, 0.22, 0.25])
            gnd_bot = np.array([0.13, 0.15, 0.18])
        else:
            sky_top = np.array([0.07, 0.09, 0.12])
            sky_hor = np.array([0.11, 0.13, 0.17])
            gnd_hor = np.array([0.08, 0.09, 0.11])
            gnd_bot = np.array([0.05, 0.06, 0.07])
        airlight = sky_hor

    t_sky = np.clip(y / horizon, 0.0, 1.0)
    t_gnd = np.clip((y - horizon) / (1.0 - horizon), 0.0, 1.0)
    sky_grad = (1.0 - t_sky[:, :, None]) * sky_top + t_sky[:, :, None] * sky_hor
    gnd_grad = (1.0 - t_gnd[:, :, None]) * gnd_hor + t_gnd[:, :, None] * gnd_bot
    bg_rgb = np.where((y < horizon)[:, :, None], sky_grad, gnd_grad)
    bg_rgb = np.broadcast_to(bg_rgb, (n, n, 3)).copy()

    # 夜景/星光户外天空叠加微弱星点，增强空间感
    if is_scene and lux <= 0.2:
        rng = np.random.default_rng(1337)
        star_count = max(12, n // 8)
        sy = rng.integers(2, max(3, int(n * (horizon - 0.04))), size=star_count)
        sx = rng.integers(2, n - 2, size=star_count)
        sb = rng.uniform(0.35, 0.85, size=star_count)
        for yy, xx, bb in zip(sy, sx, sb):
            bg_rgb[yy, xx] = np.clip(bg_rgb[yy, xx] + bb * np.array([0.85, 0.90, 1.0]), 0.0, 1.0)

    if is_rgb:
        return bg_rgb, airlight
    luma_bg = 0.299 * bg_rgb[:, :, 0] + 0.587 * bg_rgb[:, :, 1] + 0.114 * bg_rgb[:, :, 2]
    luma_air = float(0.299 * airlight[0] + 0.587 * airlight[1] + 0.114 * airlight[2])
    return luma_bg, luma_air


def _scale_target_for_distance(
    img: np.ndarray,
    fill_ratio: float,
    *,
    is_scene: bool = False,
    illumination_preset: str = "daylight",
    scene_lux: float | None = None,
    object_distance_m: float | None = None,
) -> np.ndarray:
    """将目标按真实视场占空比置于物空间背景中，并在远距时施加轻度大气路径雾化。"""
    n = img.shape[0]
    is_rgb = img.ndim == 3
    mode = "RGB" if is_rgb else "L"
    pil = Image.fromarray(np.clip(np.round(img * 255.0), 0, 255).astype(np.uint8), mode=mode)
    bg, airlight = _build_space_backdrop(
        n, is_rgb=is_rgb, is_scene=is_scene,
        illumination_preset=illumination_preset, scene_lux=scene_lux,
    )

    if fill_ratio < 0.999:
        sub = max(2, min(n, int(round(n * fill_ratio))))
        resized = np.asarray(pil.resize((sub, sub), Image.Resampling.LANCZOS), dtype=float) / 255.0
        out = bg
        off = (n - sub) // 2
        # 目标边缘做极细微 1~2px 柔和过渡，避免硬切块感
        out[off:off + sub, off:off + sub] = resized
    elif fill_ratio > 1.001:
        crop = max(2, min(n, int(round(n / fill_ratio))))
        off = (n - crop) // 2
        cropped = pil.crop((off, off, off + crop, off + crop)).resize((n, n), Image.Resampling.LANCZOS)
        out = np.asarray(cropped, dtype=float) / 255.0
    else:
        out = img.copy()

    # 户外远距离大气衰减（Koschmieder 模型，能见度约 15 km，百米以内几乎无感，千米级自然起雾）
    if is_scene and object_distance_m is not None and object_distance_m > 30.0:
        beta = 3.912 / 15000.0
        trans = math.exp(-beta * float(object_distance_m))
        out = np.clip(out * trans + airlight * (1.0 - trans), 0.0, 1.0)
    return out



_ILLUMINATION_LUX = {
    "daylight": 10000.0,
    "overcast": 1000.0,
    "twilight": 10.0,
    "urban_night": 1.0,
    "full_moon": 0.1,
    "quarter_moon": 0.01,
    "starlight": 0.001,
    "overcast_starlight": 0.0001,
}


def _apply_low_light_radiometry(
    sim_img: np.ndarray,
    inside_mask: np.ndarray,
    *,
    scene_lux: float,
    working_fno: float,
    pixel_pitch_um: float,
    exposure_ms: float,
    qe: float,
    read_noise_e: float,
    auto_gain: bool,
    preset: str,
) -> tuple[np.ndarray, dict]:
    """按 E_sensor = E_scene * rho * T / (4 * F#^2) 计算像元光电子数，叠加泊松散粒噪声与高斯读出噪声。"""
    # 555 nm 视见函数：1 lux = 1 lm/m^2 ≈ 4.09e15 photons / (s * m^2)
    photons_per_lux_s_m2 = 4.09e15
    transmittance = 0.85
    max_reflectance = 0.90
    pixel_area_m2 = (pixel_pitch_um * 1e-6) ** 2
    t_s = exposure_ms * 1e-3
    fno = max(0.5, float(working_fno))

    # 满白 (sim_img = 1.0) 对应的光电子数
    full_white_e = (
        scene_lux * max_reflectance * transmittance / (4.0 * fno * fno)
        * photons_per_lux_s_m2 * pixel_area_m2 * t_s * qe
    )
    signal_e = np.clip(sim_img, 0.0, 1.0) * full_white_e
    dark_e = 0.5 * t_s  # 典型室温暗电流 ~0.5 e-/s

    rng = np.random.default_rng(20261230)
    lam = np.clip(signal_e + dark_e, 0.0, 1e12)
    noisy_e = rng.poisson(lam).astype(float) - dark_e
    if read_noise_e > 0:
        noisy_e = noisy_e + rng.normal(0.0, read_noise_e, size=noisy_e.shape)

    # 仅在有效圆形视场内统计平均信号与信噪比
    valid_sig = signal_e[inside_mask] if inside_mask.any() else signal_e.ravel()
    mean_sig_e = float(np.mean(valid_sig)) if valid_sig.size else 0.0
    peak_sig_e = float(np.percentile(valid_sig, 99.0)) if valid_sig.size else 0.0
    noise_rms = math.sqrt(max(mean_sig_e, 0.0) + dark_e + read_noise_e * read_noise_e)
    mean_snr_db = float(20.0 * math.log10(mean_sig_e / noise_rms)) if mean_sig_e > 1e-6 and noise_rms > 0 else -99.0

    # 标称白电平满阱参考（约 2500 e- 对应 1.0）
    nominal_full_e = 2500.0
    if auto_gain:
        ref_e = max(peak_sig_e, full_white_e * 0.65, 1e-6)
        gain = min(4096.0, nominal_full_e / ref_e)
    else:
        gain = 1.0

    out = np.clip((noisy_e * gain) / nominal_full_e, 0.0, 1.0)
    # 极暗星光下彩色通道做轻度暗视觉去饱和（接近人眼/星光夜视微光色彩响应）
    if out.ndim == 3 and scene_lux <= 0.05:
        sat = max(0.25, min(1.0, (math.log10(max(scene_lux, 1e-5)) + 5.0) / 3.7))
        luma = 0.299 * out[:, :, 0] + 0.587 * out[:, :, 1] + 0.114 * out[:, :, 2]
        out = np.clip(luma[:, :, None] + sat * (out - luma[:, :, None]), 0.0, 1.0)

    if inside_mask.any():
        if out.ndim == 3:
            out = np.where(inside_mask[:, :, None], out, 0.0)
        else:
            out = np.where(inside_mask, out, 0.0)

    return out, {
        "preset": preset,
        "scene_lux": float(scene_lux),
        "working_fno": float(fno),
        "exposure_ms": float(exposure_ms),
        "quantum_efficiency": float(qe),
        "read_noise_e": float(read_noise_e),
        "auto_gain": bool(auto_gain),
        "full_white_e": float(full_white_e),
        "mean_signal_e": mean_sig_e,
        "peak_signal_e": peak_sig_e,
        "mean_snr_db": mean_snr_db,
        "gain_applied": float(gain),
    }


def _build_target_image(spec: ImageSimulation, color: bool) -> np.ndarray:
    n = spec.image_size_px
    if spec.target == "custom":
        if not spec.source_image_b64:
            raise ValueError("target=custom 时必须提供 source_image_b64。")
        raw = spec.source_image_b64.split(",", 1)[-1]
        pil = Image.open(io.BytesIO(base64.b64decode(raw)))
        pil = pil.convert("RGB" if color else "L").resize((n, n), Image.Resampling.LANCZOS)
        return np.asarray(pil, dtype=float) / 255.0
    if spec.target in _SCENE_TARGETS:
        path = _SIM_TARGETS_DIR / f"{spec.target}.jpg"
        if not path.is_file():
            raise ValueError(f"内置场景图缺失：{path.name}")
        pil = Image.open(path).convert("RGB" if color else "L").resize((n, n), Image.Resampling.LANCZOS)
        return np.asarray(pil, dtype=float) / 255.0

    yy, xx = np.mgrid[0:n, 0:n]
    u = (xx - (n - 1) / 2.0) / (n / 2.0)
    v = (yy - (n - 1) / 2.0) / (n / 2.0)
    img = np.full((n, n), 0.12, dtype=float)

    if spec.target == "color_checker":
        rgb = np.full((n, n, 3), 0.14, dtype=float)
        pad = max(6, n // 24)
        cell_w = (n - 2 * pad) / 6.0
        cell_h = (n - 2 * pad) / 4.0
        gap = max(2, int(round(min(cell_w, cell_h) * 0.12)))
        for idx, (r, g, b) in enumerate(_MACBETH_24):
            row, col = divmod(idx, 6)
            x0 = int(round(pad + col * cell_w + gap / 2))
            x1 = int(round(pad + (col + 1) * cell_w - gap / 2))
            y0 = int(round(pad + row * cell_h + gap / 2))
            y1 = int(round(pad + (row + 1) * cell_h - gap / 2))
            rgb[y0:y1, x0:x1] = (r / 255.0, g / 255.0, b / 255.0)
        if color:
            return rgb
        return 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    if spec.target == "siemens_star":
        img[:] = 0.92
        r = np.hypot(u, v)
        theta = np.arctan2(v, u)
        spokes = 0.5 + 0.5 * np.cos(36.0 * theta)
        star = 0.08 + 0.84 * np.clip((spokes - 0.35) / 0.30, 0.0, 1.0)
        img = np.where((r <= 0.88) & (r >= 0.03), star, img)
        img = np.where(r < 0.03, 0.50, img)
    elif spec.target == "dot_array":
        img[:] = 0.94
        count = 11
        coords = np.linspace(-0.82, 0.82, count)
        rad = 0.028
        for cy in coords:
            for cx in coords:
                mask = (u - cx) ** 2 + (v - cy) ** 2 <= rad * rad
                img = np.where(mask, 0.08, img)
        # 中心十字基准
        img = np.where((np.abs(u) <= 0.008) & (np.abs(v) <= 0.12), 0.08, img)
        img = np.where((np.abs(v) <= 0.008) & (np.abs(u) <= 0.12), 0.08, img)
    elif spec.target == "resolution_chart":
        img[:] = 0.92
        r = np.hypot(u, v)
        theta = np.arctan2(v, u)
        # 中心小西门子星 + 四角斜边 + 十字基准圆
        spokes = 0.5 + 0.5 * np.cos(24.0 * theta)
        img = np.where((r <= 0.30) & (r >= 0.03), np.where(spokes > 0.5, 0.92, 0.08), img)
        ring = np.abs(r - 0.65) <= 0.009
        img = np.where(ring, 0.15, img)
        for cx, cy in [(-0.62, -0.62), (0.62, -0.62), (-0.62, 0.62), (0.62, 0.62)]:
            dx, dy = u - cx, v - cy
            ang = math.radians(5.5)
            rx = dx * math.cos(ang) + dy * math.sin(ang)
            ry = -dx * math.sin(ang) + dy * math.cos(ang)
            img = np.where((np.abs(rx) <= 0.18) & (np.abs(ry) <= 0.18), 0.10, img)
        b = max(2, n // 64)
        img[b:b + 2, b:n - b] = 0.12
        img[n - b - 2:n - b, b:n - b] = 0.12
        img[b:n - b, b:b + 2] = 0.12
        img[b:n - b, n - b - 2:n - b] = 0.12
    elif spec.target == "grid":
        step = max(8, n // 16)
        chk = (((xx // step) + (yy // step)) % 2) == 0
        img = np.where(chk, 0.90, 0.12)
        line_mask = ((xx % step) == 0) | ((yy % step) == 0)
        img = np.where(line_mask, 0.55, img)
    elif spec.target == "slanted_edge":
        img[:] = 0.85
        for cx, cy, sz in [(0.0, 0.0, 0.28), (-0.55, -0.55, 0.22), (0.55, -0.55, 0.22), (-0.55, 0.55, 0.22), (0.55, 0.55, 0.22)]:
            dx = u - cx
            dy = v - cy
            ang = math.radians(6.0)
            rx = dx * math.cos(ang) + dy * math.sin(ang)
            ry = -dx * math.sin(ang) + dy * math.cos(ang)
            mask = (np.abs(rx) <= sz) & (np.abs(ry) <= sz)
            img = np.where(mask, 0.10, img)
    else:
        img[:] = 0.92
        centers = [(0.0, 0.0), (-0.58, -0.58), (0.58, -0.58), (-0.58, 0.58), (0.58, 0.58)]
        for cx, cy in centers:
            for g_idx, (period_px, ox, oy) in enumerate([(max(4, n // 36), -0.14, -0.10), (max(2, n // 64), 0.08, 0.06)]):
                bar_w = max(1, period_px // 2)
                bar_len = max(6, period_px * 3)
                px0 = int(round((cx + ox + 1.0) * 0.5 * n))
                py0 = int(round((cy + oy + 1.0) * 0.5 * n))
                for k in range(3):
                    x0 = px0 + k * period_px
                    y0 = py0
                    img[max(0, y0):min(n, y0 + bar_len), max(0, x0):min(n, x0 + bar_w)] = 0.08
                for k in range(3):
                    x0 = px0
                    y0 = py0 + bar_len + max(2, period_px) + k * period_px
                    img[max(0, y0):min(n, y0 + bar_w), max(0, x0):min(n, x0 + bar_len)] = 0.08
        b = max(2, n // 64)
        img[b:b + 2, b:n - b] = 0.12
        img[n - b - 2:n - b, b:n - b] = 0.12
        img[b:n - b, b:b + 2] = 0.12
        img[b:n - b, n - b - 2:n - b] = 0.12

    if color:
        return np.stack([img, img, img], axis=-1)
    return img


def _resample_psf_to_sensor(image, pitch_um, sensor_pitch_um, size):
    """按源像素与传感器像素的重叠面积分配能量，FFT 零点在 N//2。"""
    ny, nx = image.shape
    dx, dy = pitch_um
    # 只舍弃不可能传入图内的光，保留截断损失。
    radius = min(size - 1, math.ceil(max((nx+1)*dx, (ny+1)*dy) / (2*sensor_pitch_um)))
    edges = (np.arange(-radius, radius+2) - .5) * sensor_pitch_um

    def overlaps(n, pitch):
        left = (np.arange(n) - n//2 - .5) * pitch
        return np.diff(np.clip((edges[:, None] - left) / pitch, 0., 1.), axis=0)

    kernel = overlaps(ny, dy) @ (image / image.sum()) @ overlaps(nx, dx).T
    # 图像行号向下增长，光学坐标 +Y 向上。
    return kernel[::-1]


def _psf_fwhm_um(image, pitch_um):
    """峰值所在行的主瓣半高全宽，线性内插左右交点。"""
    y, x = np.unravel_index(image.argmax(), image.shape)
    row = image[y]
    half = row[x] / 2
    left = np.flatnonzero(row[:x] < half)
    right = np.flatnonzero(row[x+1:] < half)
    if not left.size or not right.size:
        return None
    a, b = left[-1], x+1+right[0]
    xl = a + (half-row[a]) / (row[a+1]-row[a])
    xr = b - (half-row[b]) / (row[b-1]-row[b])
    return float((xr-xl) * pitch_um)


def _convolve_spatially_varying(channel, kernels, radii, radius_mm, phi):
    """每个源像素按像高和方位分配到相邻 PSF，再累加各自的像面贡献。"""
    result = np.zeros_like(channel)
    azimuth = np.mod(phi, 2*math.pi) * (4/math.pi)
    for j, kernel in enumerate(kernels):
        weight = np.interp(radius_mm, radii, np.arange(len(radii)) == j)
        source = channel * weight
        if j == 0 or kernel.shape == (1, 1):
            result += fftconvolve(source, kernel, mode="same")
            continue
        # 旋转前扩展到能容纳对角线的奇数方阵，中心保持在整像素。
        padded = np.pad(kernel, math.ceil((math.sqrt(2)-1)*(kernel.shape[0]//2)))
        for i in range(8):
            delta = np.abs(azimuth - i)
            part = source * np.maximum(0., 1. - np.minimum(delta, 8. - delta))
            if not np.any(part):
                continue
            rotated = rotate(padded, i*45 - 90, reshape=False, order=1, mode="constant")
            if rotated.sum() <= 0:
                raise ValueError("旋转后的 PSF 没有有效能量。")
            result += fftconvolve(part, rotated * (kernel.sum()/rotated.sum()), mode="same")
    return result


def image_simulation(lens: Lens, spec: ImageSimulation) -> dict:
    """像面模拟：基于 Optiland 真实主光线畸变、相对照度与多区空变 FFT PSF 卷积生成模拟成像图。"""
    from optiland.analysis.relative_illumination import RelativeIllumination
    from .fields import _paraxial_chief_scale

    require_coaxial(lens, "同轴像面模拟")
    require_transmissive(lens, "同轴像面模拟")
    if lens.field_type != "angle" or lens.has_2d_fields:
        raise ValueError("径向像面模拟使用一维角度视场。请先在视场表换算到角度。")
    if spec.line is not None and spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")

    sim_lens = lens
    refocus_shift_mm = 0.0
    if spec.object_distance_m is not None:
        dist_mm = float(spec.object_distance_m) * 1000.0
        sim_lens = lens.model_copy(update={"object_distance_mm": dist_mm})
        if spec.refocus_for_distance and sim_lens.surfaces:
            # 用参考波长近轴边光线计算厚透镜精确对焦补偿量 Δz = -y_img / u_img
            tmp_eff = shared_aperture(sim_lens)
            tmp_sys = optic(tmp_eff, spec.line if spec.line is not None else len(tmp_eff.wavelengths) // 2)
            y_trace, u_trace = tmp_sys.paraxial.marginal_ray()
            y_img = float(np.asarray(y_trace).ravel()[-1])
            u_img = float(np.asarray(u_trace).ravel()[-1])
            if abs(u_img) > 1e-12:
                dz = -y_img / u_img
                last = sim_lens.surfaces[-1]
                if last.gap + dz > 0.05:
                    surfaces = list(sim_lens.surfaces)
                    surfaces[-1] = last.model_copy(update={"gap": last.gap + dz})
                    sim_lens = sim_lens.model_copy(update={"surfaces": surfaces})
                    refocus_shift_mm = float(dz)

    lens_eff = shared_aperture(sim_lens)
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
    dist_info = None
    if spec.object_distance_m is not None:
        fov_width_m = 2.0 * float(spec.object_distance_m) * math.tan(math.radians(max_field))
        gsd_mm = (fov_width_m * 1000.0) / n
        target_size_is_default = spec.target_size_m is None
        eff_target_size_m = (
            float(spec.target_size_m) if spec.target_size_m is not None
            else float(_DEFAULT_TARGET_SIZE_M.get(spec.target, 1.0))
        )
        fill_ratio = 1.0 if spec.preprojected_fov else ((eff_target_size_m / fov_width_m) if fov_width_m > 0 else 1.0)
        if not spec.preprojected_fov:
            source_img = _scale_target_for_distance(
                source_img,
                fill_ratio,
                is_scene=(spec.target in _SCENE_TARGETS),
                illumination_preset=spec.illumination_preset,
                scene_lux=spec.scene_lux,
                object_distance_m=float(spec.object_distance_m),
            )
        pixels_on_target = float(fill_ratio * n)
        johnson_level = (
            "辨认 (Identification)" if pixels_on_target >= 12.0 else
            "识别 (Recognition)" if pixels_on_target >= 6.0 else
            "探测 (Detection)" if pixels_on_target >= 2.0 else
            "低于探测阈值"
        )
        dist_info = {
            "object_distance_m": float(spec.object_distance_m),
            "refocus_for_distance": bool(spec.refocus_for_distance),
            "refocus_shift_mm": refocus_shift_mm,
            "fov_width_m": float(fov_width_m),
            "gsd_mm": float(gsd_mm),
            "target_size_m": eff_target_size_m,
            "target_size_is_default": target_size_is_default,
            "preprojected_fov": bool(spec.preprojected_fov),
            "fill_ratio": float(fill_ratio),
            "pixels_on_target": pixels_on_target,
            "johnson_level": johnson_level,
        }

    # 归一化像面网格坐标（单位 mm 与相对像高）
    yy, xx = np.mgrid[0:n, 0:n]
    x_mm = (xx - (n - 1) / 2.0) * (2.0 * half_h_mm / n)
    y_mm = ((n - 1) / 2.0 - yy) * (2.0 * half_h_mm / n)
    rr_mm = np.hypot(x_mm, y_mm)
    phi = np.arctan2(y_mm, x_mm)
    zone_angles = np.linspace(0., max_field, spec.psf_zones)
    # 三个颜色通道共用参考色的理想像高，保留倍率色差。
    object_coord = np.tan(np.radians(angles)) * (lens_eff.object_distance_mm or 1.)
    ref_scale = abs(_paraxial_chief_scale(lens_eff, ref_line)[1])
    ideal_h = ref_scale * object_coord
    channel_cache = {}
    planes = [None] * len(ch_lines)
    for li in dict.fromkeys(ch_lines):
        wave = lens_eff.wavelengths[li]
        sys_i = ref_sys if li == ref_line else optic(lens_eff, li)
        rays_i = ref_rays if li == ref_line else [chief_ray(sys_i, float(a), propagation_sign=final_sign) for a in angles]
        for a, ray in zip(angles, rays_i, strict=True):
            if ray is None:
                raise ValueError(f"{wave:g} nm、{a:g}° 主光线未通过，无法建立像高映射。")
        signed_h = np.array([r["height_mm"] for r in rays_i])
        real_h = abs(signed_h)
        if np.any(np.diff(real_h) <= 0) or np.any(signed_h[1:]*signed_h[-1] <= 0):
            raise ValueError(f"{wave:g} nm 像高映射折返，无法唯一反求视场。")
        local_scale = ref_scale if li == ref_line else abs(_paraxial_chief_scale(lens_eff, li)[1])
        dist_pct = np.zeros_like(angles)
        dist_pct[1:] = 100 * (real_h[1:] / (local_scale*object_coord[1:]) - 1.)
        ri_curve = None
        if spec.include_illumination:
            ri_data = RelativeIllumination(sys_i, num_fields=len(angles), num_pupil=24).data
            ri_curve = np.asarray(ri_data["relative_illumination"][0], dtype=float)
            good = np.asarray(ri_data["reliable"][0], dtype=bool) & np.isfinite(ri_curve)
            if not good.all():
                bad = angles[np.flatnonzero(~good)[0]]
                raise ValueError(f"{wave:g} nm、{bad:g}° 相对照度不可靠，无法合成像面。")
        image_h = real_h if spec.include_distortion else ideal_h
        kernels, radii, zones = [], [], []
        if spec.include_psf:
            for angle in zone_angles:
                field = (0., float(normalized_field(sys_i, angle)))
                try:
                    result = fft_psf(sys_i, field, spec.psf_grid, lens_eff)
                    image, pitch = result["image"], result["pixel_um"]
                    kernel = _resample_psf_to_sensor(image, pitch, sensor_pitch_um, n)
                except (ValueError, ArithmeticError) as exc:
                    raise ValueError(f"{wave:g} nm、{angle:g}° PSF 失效，{exc}") from exc
                kernels.append(kernel if signed_h[-1] > 0 else kernel[::-1, ::-1])
                radii.append(float(np.interp(angle, angles, image_h)))
                zones.append(dict(field_deg=float(angle), relative_field=float(angle/max_field),
                                  strehl=result["strehl"], fwhm_um=_psf_fwhm_um(image, pitch[0]),
                                  distortion_pct=float(np.interp(angle, angles, dist_pct)),
                                  relative_illumination_pct=None if ri_curve is None else float(100*np.interp(angle, angles, ri_curve))))
        coords = None
        if spec.include_distortion:
            source_r = np.interp(rr_mm, real_h, ideal_h)
            scale = np.divide(source_r, rr_mm, out=np.ones_like(rr_mm), where=rr_mm>0)
            coords = [(n-1)/2 - y_mm*scale*1000/sensor_pitch_um, (n-1)/2 + x_mm*scale*1000/sensor_pitch_um]
        illumination = np.interp(rr_mm, image_h, ri_curve) if ri_curve is not None else None
        for channel, line in enumerate(ch_lines):
            if li != line:
                continue
            plane = source_img[:, :, channel] if is_color else source_img
            if coords is not None:
                plane = map_coordinates(plane, coords, order=1, mode="constant", cval=0.)
            if illumination is not None:
                plane = plane * illumination
            if spec.include_distortion or spec.include_illumination or spec.include_psf:
                plane = np.where(rr_mm <= image_h[-1], plane, 0.)
            if kernels:
                plane = _convolve_spatially_varying(plane, kernels, radii, rr_mm, phi)
            planes[channel] = np.clip(plane, 0., 1.)
        channel_cache[li] = (zones, float(max(abs(dist_pct))), None if ri_curve is None else float(100*ri_curve[-1]))

    sim_img = np.stack(planes, axis=-1) if is_color else planes[0]
    ref_zones, max_dist_pct, corner_ri_pct = channel_cache[ref_line]
    # 只在参考色覆盖的圆形视场内比较标准差，排除视场外的黑边。
    inside = rr_mm <= (full_height_mm if spec.include_distortion else ideal_h[-1])

    try:
        efl_mm = abs(float(ref_sys.paraxial.f2()))
        if not math.isfinite(efl_mm) or efl_mm <= 0:
            efl_mm = float(half_h_mm / max(1e-4, math.tan(math.radians(max_field))))
    except Exception:
        efl_mm = float(half_h_mm / max(1e-4, math.tan(math.radians(max_field))))

    motion_info = None
    if spec.motion_speed_mps > 0 or spec.jitter_urad > 0:
        sim_img, motion_info = _apply_motion_and_jitter(
            sim_img,
            efl_mm=efl_mm,
            object_distance_m=spec.object_distance_m,
            pixel_pitch_um=float(sensor_pitch_um),
            exposure_ms=float(spec.exposure_ms),
            motion_speed_mps=float(spec.motion_speed_mps),
            motion_angle_deg=float(spec.motion_angle_deg),
            jitter_urad=float(spec.jitter_urad),
        )

    illum_info = None
    active_lux = None if spec.spectral_mode.startswith("lwir_") else (
        spec.scene_lux if spec.scene_lux is not None else (
            None if spec.illumination_preset == "daylight" else _ILLUMINATION_LUX.get(spec.illumination_preset)
        )
    )
    if active_lux is not None:
        try:
            wfno = abs(float(ref_sys.paraxial.FNO()))
            if not math.isfinite(wfno) or wfno <= 0:
                wfno = 2.0
        except Exception:
            wfno = 2.0
        sim_img, illum_info = _apply_low_light_radiometry(
            sim_img, inside,
            scene_lux=float(active_lux),
            working_fno=wfno,
            pixel_pitch_um=float(sensor_pitch_um),
            exposure_ms=float(spec.exposure_ms),
            qe=float(spec.quantum_efficiency),
            read_noise_e=float(spec.read_noise_e),
            auto_gain=bool(spec.auto_gain),
            preset=spec.illumination_preset,
        )

    spectral_info = None
    if spec.spectral_mode != "visible":
        sim_img, spectral_info = _apply_spectral_mode(
            sim_img, inside,
            spectral_mode=spec.spectral_mode,
            thermal_netd_mk=float(spec.thermal_netd_mk),
        )

    johnson_info = _compute_johnson_criteria(
        efl_mm=efl_mm,
        object_distance_m=spec.object_distance_m,
        target_critical_dim_m=spec.target_critical_dim_m,
        pixel_pitch_um=float(sensor_pitch_um),
        motion_blur_px=float(motion_info["motion_blur_px"]) if motion_info else 0.0,
        jitter_blur_px=float(motion_info["jitter_blur_px"]) if motion_info else 0.0,
        center_strehl=ref_zones[0]["strehl"] if ref_zones else None,
    )

    src_std = float(np.std(source_img[inside])) if inside.any() else 0.
    contrast_retention = float(np.std(sim_img[inside])) / src_std if src_std > 0 else None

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
            "contrast_retention": contrast_retention,
        },
        "efl_mm": float(efl_mm),
        "distance_simulation": dist_info,
        "illumination_simulation": illum_info,
        "motion_simulation": motion_info,
        "spectral_simulation": spectral_info,
        "johnson_criteria": johnson_info,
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
    overlap = np.sum(e_img * np.conj(e_f), axis=(-2, -1))
    eta = float(np.sum(abs(overlap) ** 2) / (img_energy * e_f_energy))
    return float(min(1.0, max(0.0, eta)))


def fiber_coupling(lens: Lens, spec: FiberCoupling) -> dict:
    """单模光纤耦合效率（对标 Zemax Single Mode Fiber Coupling）：复重叠积分 + 偏心/倾斜/离焦失调扫描。"""
    from .imaging import fft_pupil
    from .pupil import working_field

    require_coaxial(lens, "同轴单模光纤耦合效率分析")
    system = _system(lens, spec.line)
    field = _field(system, lens, spec.field_deg)
    if chief_intercept(system, field) is None:
        raise ValueError(f"{spec.field_deg:g}° 主光线未通过，无法计算光纤耦合。")

    wave_um = lens.wavelengths[spec.line] / 1000.0
    psf = fft_pupil(system, field, spec.grid, lens)

    # Optiland 的偶数均匀瞳以 (N-1)/2 为中心。ifftshift 后原点为 -1/2，
    # 必须移除半样本线性相位，单看强度无法发现这一偏差。
    pupils = np.asarray(psf._pad_pupils())
    axes = (-2, -1)
    amp = np.fft.fft2(np.fft.ifftshift(pupils, axes=axes), axes=axes)
    freq = np.fft.fftfreq(psf.grid_size)
    amp *= np.exp(-1j*np.pi*(freq[:, None] + freq))
    img_energy = float(np.sum(abs(amp)**2))
    if not math.isfinite(img_energy) or img_energy <= 0:
        raise ValueError("当前视场没有有效的衍射复振幅场。")
    # 每个非相干输入态由 Optiland 依次返回 Ex、Ey、Ez。光纤接收两个横向基模，
    # 各分量独立计算重叠功率，归一分母保留纵向能量。
    if lens.polarization != "ignore":
        amp = amp.reshape(-1, 3, psf.grid_size, psf.grid_size)[:, :2]
    e_img = np.fft.fftshift(amp, axes=axes)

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
    pupil_trans = float(np.mean(pupil_int))
    working = working_field(optic(lens, spec.line, ignore_apertures=True), lens, spec.field_deg, field)
    fno = working["working_fno"]

    # 确定单模光纤模场半径 w0（μm）
    if spec.mfd_um is not None:
        w0_um = 0.5 * float(spec.mfd_um)
        mode_source = "mfd_um"
    elif spec.fiber_na is not None:
        w0_um = wave_um / (math.pi * float(spec.fiber_na))
        mode_source = "fiber_na"
    else:
        if fno is None:
            raise ValueError(working["error"] or "工作 F/# 无有限值，请指定接收端 MFD 或 NA。")
        # 均匀圆瞳与高斯基模的最优匹配 exp(β²)=1+2β²，β=πw0/(2λF/#)。
        w0_um = 0.7136 * wave_um * fno
        mode_source = "optimal_match"
    mfd_um = 2.0 * w0_um
    fiber_na = wave_um / (math.pi * w0_um)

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

    alignment = {key: getattr(spec, key) for key in
                 ("decenter_x_um", "decenter_y_um", "tilt_x_deg", "tilt_y_deg", "defocus_um")}
    scans = {}
    for key, offsets in (("decenter_x_um", dec_vals), ("decenter_y_um", dec_vals),
                         ("tilt_x_deg", tilt_vals), ("tilt_y_deg", tilt_vals), ("defocus_um", def_vals)):
        curve = []
        for v in offsets:
            position = {**alignment, key: alignment[key] + v}
            eta = _fiber_overlap(e_img, xx_um, yy_um, w0_um, wave_um, img_energy=img_energy,
                                 dx_um=position["decenter_x_um"], dy_um=position["decenter_y_um"],
                                 tilt_x_deg=position["tilt_x_deg"], tilt_y_deg=position["tilt_y_deg"],
                                 defocus_um=position["defocus_um"])
            curve.append(dict(offset=float(v), receiver_efficiency=eta, system_efficiency=eta*pupil_trans))
        scans[key] = curve

    # 计算 1 dB 失调容差（半宽）
    def _tol_1db(curve: list[dict]) -> float | None:
        values = np.array([p["receiver_efficiency"] for p in curve])
        index = int(values.argmax())
        peak = values[index]
        if peak <= 1e-12:
            return None
        thresh = peak * (10.0 ** (-0.1))  # -1 dB ≈ 79.43% of peak
        left = np.flatnonzero(values[:index] < thresh)
        right = np.flatnonzero(values[index+1:] < thresh)
        if not left.size or not right.size:
            return None

        def crossing(i, j):
            return np.interp(thresh, [values[i], values[j]], [curve[i]["offset"], curve[j]["offset"]])

        a, b = left[-1], index+1+right[0]
        return float((crossing(b, b-1) - crossing(a, a+1)) / 2)

    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "line": spec.line,
        "field_deg": spec.field_deg,
        "grid": spec.grid,
        "mfd_um": float(mfd_um),
        "waist_um": float(w0_um),
        "fiber_na": float(fiber_na),
        "mode_source": mode_source,
        "working_fno": fno,
        "field_x": lens.field_points()[lens.fields.index(spec.field_deg)][0],
        "field_unit": lens.field_unit,
        "polarization": lens.polarization,
        "strehl": float(np.asarray(psf.strehl_ratio()).item()),
        "summary": {
            "receiver_efficiency": eta_recv,
            "pupil_transmission": pupil_trans,
            "system_efficiency": eta_sys,
            "insertion_loss_db": loss_db,
            **{"tolerance_1db_" + key: _tol_1db(curve) for key, curve in scans.items()},
        },
        "alignment": alignment,
        "scans": scans,
    }
