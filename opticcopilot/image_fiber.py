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

from . import jobs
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
}


class Detector(Model):
    columns: int = Field(ge=1, le=4096)
    rows: int = Field(ge=1, le=4096)
    pitch_um: float = Field(gt=0)
    fill_factor: float = Field(default=1., gt=0, le=1, description="单像元光敏面积占比，用于光电子数计算")


class ImageSimulation(Model):
    detector: Detector | None = Field(default=None, description="3D 实际探测器，指定后按列数和行数逐像元追迹合成")
    source_half_angle_deg: float | None = Field(default=None, gt=0, lt=90, description="正方形直投影源图半视场角，默认使用处方最大半视场")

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
    scene_depth_b64: str | None = Field(
        default=None, description="3D 直投影的同尺寸 RGB PNG。低 23 位为轴向深度 mm（0 为天空），最高位为可见选中目标。源图为线性 RGB。",
    )
    background_image_b64: str | None = Field(default=None, description="运动目标移除后的线性 RGB 背景 PNG")
    background_depth_b64: str | None = Field(default=None, description="运动目标移除后的背景深度 PNG，编码同 scene_depth_b64")
    sensor_pixel_pitch_um: float | None = Field(default=None, gt=0, description="实际探测器像元间距 μm，与输出图采样分开")
    line: int | None = Field(
        default=None,
        ge=0,
        description="指定单波长索引（从 0 开始）；留空时多波长系统自动合成 RGB 彩色像面",
    )
    image_size_px: int = Field(default=256, ge=64, le=4096, description="正方形源图边长，3D 指定探测器时输出尺寸由探测器决定")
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
        description="目标物理宽度（m）；填写 object_distance_m 时生效，内置靶标按预设宽度，自定义图片按物距缩放时必填",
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
    psf_grid: Literal[32, 64, 128, 256, 512] = Field(default=64, description="Optiland FFT PSF 光瞳采样网格")
    psf_zones: int = Field(default=3, ge=2, le=5, description="径向空变 PSF 采样区数（中心到边缘）")
    include_distortion: bool = Field(default=True, description="是否施加真实主光线畸变与倍率色差")
    include_illumination: bool = Field(default=True, description="是否施加真实相对照度衰减")
    include_psf: bool = Field(default=True, description="是否施加空变衍射 FFT PSF 卷积")
    spectral_mode: Literal[
        "visible", "lltv", "lwir_white_hot", "lwir_black_hot", "lwir_ironbow",
    ] = Field(
        default="visible",
        description="显示预览模式。微光与热像伪彩不改变镜头波长，不提供红外辐射测量。",
    )
    thermal_netd_mk: float = Field(default=0.0, ge=0.0, le=500.0, description="热像预览噪声参数（mK，假设显示温跨 40 K）")
    motion_speed_mps: float = Field(default=0.0, ge=0.0, le=500.0, description="目标相对横向运动速度（m/s）")
    motion_angle_deg: float = Field(default=0.0, ge=-180.0, le=180.0, description="目标运动模糊方向角（°）")
    jitter_urad: float = Field(default=0.0, ge=0.0, le=5000.0, description="平台/吊舱残余角抖动 RMS（μrad）")
    target_critical_dim_m: float | None = Field(
        default=None, gt=0,
        description="已知目标特征尺寸（m），用于非 3D 图像几何采样估算",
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


def _blur(image, kernel):
    kernel = kernel.astype(image.dtype, copy=False)
    if image.ndim == 2:
        return fftconvolve(image, kernel, mode="same")
    out = np.empty_like(image)
    for c in range(image.shape[2]):
        jobs.check_cancelled()
        out[:, :, c] = fftconvolve(image[:, :, c], kernel, mode="same")
    return out


def _motion_kernel(length_px, angle_deg, size):
    """匀速直线曝光，超出画幅的部分保留能量损失。"""
    radius = min(size - 1, math.ceil(length_px / 2))
    angle = math.radians(angle_deg)
    dx, dy = math.cos(angle), -math.sin(angle)
    span = min(length_px, 2 * (radius + 1) / max(abs(dx), abs(dy)))
    rx = min(radius, math.ceil(abs(dx) * span / 2))
    ry = min(radius, math.ceil(abs(dy) * span / 2))
    kernel = np.zeros((2 * ry + 1, 2 * rx + 1))
    count = max(2, math.ceil(span * 4))
    t = ((np.arange(count) + .5) / count - .5) * span
    x, y = rx + t * dx, ry + t * dy
    ix, iy = np.floor(x).astype(int), np.floor(y).astype(int)
    for col, wx in ((ix, 1 - (x - ix)), (ix + 1, x - ix)):
        for row, wy in ((iy, 1 - (y - iy)), (iy + 1, y - iy)):
            valid = (row >= 0) & (row <= 2 * ry) & (col >= 0) & (col <= 2 * rx)
            np.add.at(kernel, (row[valid], col[valid]), (wx * wy)[valid] * (span / length_px) / count)
    return kernel


def _jitter_blur(image, sigma):
    # 像元边界间的高斯概率。画幅以外没有入射能量。
    from scipy.special import ndtr

    # 两次一维卷积，与二维高斯外积等效，避免构造两倍画幅的方阵。
    for axis, n in enumerate(image.shape[:2]):
        jobs.check_cancelled()
        weights = np.diff(ndtr((np.arange(1 - n, n + 1) - .5) / sigma))
        kernel = np.expand_dims(weights.astype(image.dtype), tuple(i for i in range(image.ndim) if i != axis))
        image = fftconvolve(image, kernel, mode="same", axes=(axis,))
    return image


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
        # 仅用于微光显示预览。
        noise = rng.normal(0.0, 0.032, size=gray.shape)
        val = np.clip(np.power(np.clip(gray, 0.0, 1.0), 0.78) * 1.15 + noise, 0.0, 1.0)
        rgb = np.stack([val * 0.16, val * 0.96, val * 0.32], axis=-1)
        rgb = np.where(inside[:, :, None], rgb, 0.0)
        return np.clip(rgb, 0.0, 1.0), {"mode": "lltv", "preview_only": True, "seed": 2026, "label": "微光显示预览"}

    # 灰度显示效果，固定 40 K 显示温跨，不能用于红外辐射测量。
    netd_k = max(0.0, float(thermal_netd_mk)) * 1e-3
    sigma = netd_k / 40.0
    if sigma > 0:
        gray = np.clip(gray + rng.normal(0.0, sigma, size=gray.shape), 0.0, 1.0)
    if spectral_mode == "lwir_black_hot":
        inv = 1.0 - gray
        rgb = np.stack([inv, inv, inv], axis=-1)
        label = f"黑热效果预览 (假设 NETD {thermal_netd_mk:g} mK)"
    elif spectral_mode == "lwir_ironbow":
        rgb = _ironbow_lut(gray)
        label = f"铁红效果预览 (假设 NETD {thermal_netd_mk:g} mK)"
    else:
        rgb = np.stack([gray, gray, gray], axis=-1)
        label = f"白热效果预览 (假设 NETD {thermal_netd_mk:g} mK)"
    rgb = np.where(inside[:, :, None], rgb, 0.0)
    return np.clip(rgb, 0.0, 1.0), {
        "mode": spectral_mode, "preview_only": True, "seed": 2026, "display_span_k": 40.0,
        "label": label,
        "thermal_netd_mk": float(thermal_netd_mk),
    }


def _depth_map(encoded, size):
    with Image.open(io.BytesIO(base64.b64decode(encoded.split(",", 1)[-1]))) as img:
        if img.size != (size, size) or img.mode not in ("RGB", "RGBA") or img.format != "PNG":
            raise ValueError("3D 深度图需要与源图同尺寸的 RGB PNG。")
        rgb = np.asarray(img)
    packed = (rgb[:, :, 0].astype(np.uint32) << 16) | (rgb[:, :, 1].astype(np.uint32) << 8) | rgb[:, :, 2]
    return packed & 0x7fffff, (packed & 0x800000) != 0


def _depth_layers(depth, active):
    """物方屈光度分区，天空单独追迹。各区仅分配可见源像素。"""
    sky = active & (depth == 0)
    if sky.any():
        yield None, sky
    finite = active & (depth > 0)
    if not finite.any():
        return
    inv = np.divide(1000., depth, out=np.zeros(depth.shape), where=finite)
    values = inv[finite]
    limits = np.linspace(values.min(), values.max(), 4)
    bins = np.searchsorted(limits[1:-1], inv)
    for i in np.unique(bins[finite]):
        mask = finite & (bins == i)
        yield float(np.median(depth[mask])), mask


def _encode_png_b64(img_float: np.ndarray) -> str:
    jobs.check_cancelled()
    arr = np.clip(np.round(img_float * 255.0), 0, 255).astype(np.uint8)
    mode = "RGB" if arr.ndim == 3 else "L"
    pil = Image.fromarray(arr, mode=mode)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    jobs.check_cancelled()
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
    target_mask=None,
    fill_factor=1.,
) -> tuple[np.ndarray, dict]:
    """按 E_sensor = E_scene * rho * T / (4 * F#^2) 计算像元光电子数，叠加泊松散粒噪声与高斯读出噪声。"""
    # 555 nm 视见函数：1 lux = 1 lm/m^2 ≈ 4.09e15 photons / (s * m^2)
    photons_per_lux_s_m2 = 4.09e15
    transmittance = 0.85
    max_reflectance = 0.90
    pixel_area_m2 = (pixel_pitch_um * 1e-6) ** 2 * fill_factor
    t_s = exposure_ms * 1e-3
    fno = float(working_fno)

    # 满白 (sim_img = 1.0) 对应的光电子数
    full_white_e = (
        scene_lux * max_reflectance * transmittance / (4.0 * fno * fno)
        * photons_per_lux_s_m2 * pixel_area_m2 * t_s * qe
    )
    signal_e = np.clip(sim_img, 0.0, 1.0) * full_white_e
    dark_e = 0.5 * t_s  # 典型室温暗电流 ~0.5 e-/s

    rng = np.random.default_rng(20261230)
    lam = np.clip(signal_e + dark_e, 0.0, 1e12)
    jobs.check_cancelled()
    noisy_e = rng.poisson(lam).astype(signal_e.dtype) - dark_e
    del lam
    if read_noise_e > 0:
        noisy_e += rng.normal(0.0, read_noise_e, size=noisy_e.shape)

    # 仅在有效圆形视场内统计平均信号与信噪比
    valid_sig = signal_e[inside_mask] if inside_mask.any() else signal_e.ravel()
    mean_sig_e = float(np.mean(valid_sig)) if valid_sig.size else 0.0
    peak_sig_e = float(np.percentile(valid_sig, 99.0)) if valid_sig.size else 0.0
    def snr_db(signal):
        if signal is None or signal <= 0:
            return None
        return 20 * math.log10(signal / math.sqrt(signal + dark_e + read_noise_e ** 2))

    target_e = None
    if target_mask is not None and target_mask.any():
        target_e = float(np.mean(signal_e[target_mask]))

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
        "seed": 20261230,
        "preset": preset,
        "assumed_transmittance": transmittance,
        "assumed_white_reflectance": max_reflectance,
        "scene_lux": float(scene_lux),
        "working_fno": float(fno),
        "exposure_ms": float(exposure_ms),
        "quantum_efficiency": float(qe),
        "read_noise_e": float(read_noise_e),
        "auto_gain": bool(auto_gain),
        "full_white_e": float(full_white_e),
        "mean_signal_e": mean_sig_e,
        "peak_signal_e": peak_sig_e,
        "mean_snr_db": snr_db(mean_sig_e),
        "target_mean_signal_e": target_e,
        "target_snr_db": snr_db(target_e),
        "fill_factor": fill_factor,
        "gain_applied": float(gain),
    }


def _build_target_image(spec: ImageSimulation, color: bool) -> np.ndarray:
    n = spec.image_size_px
    if spec.target == "custom":
        if not spec.source_image_b64:
            raise ValueError("target=custom 时必须提供 source_image_b64。")
        raw = spec.source_image_b64.split(",", 1)[-1]
        pil = Image.open(io.BytesIO(base64.b64decode(raw)))
        if spec.scene_depth_b64 and pil.size != (n, n):
            raise ValueError("三维源图与深度图必须匹配指定的源图采样。")
        pil = pil.convert("RGB" if color else "L")
        if spec.scene_depth_b64:
            return np.asarray(pil, dtype=np.float32) / 255.
        pil = pil.resize((n, n), Image.Resampling.LANCZOS)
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
    azimuth = (np.mod(phi, 2*math.pi) * (4/math.pi)).astype(channel.dtype, copy=False)
    for j, kernel in enumerate(kernels):
        jobs.check_cancelled()
        weight = np.interp(radius_mm, radii, np.arange(len(radii)) == j)
        source = channel * weight.astype(channel.dtype, copy=False)
        if not source.any():
            continue
        if kernel.shape == (1, 1):
            result += source * kernel.item()
            continue
        if j == 0:
            result += fftconvolve(source, kernel, mode="same")
            continue
        # 旋转前扩展到能容纳对角线的奇数方阵，中心保持在整像素。
        padded = np.pad(kernel, math.ceil((math.sqrt(2)-1)*(kernel.shape[0]//2)))
        for i in range(8):
            jobs.check_cancelled()
            delta = np.abs(azimuth - i)
            part = source * np.maximum(0., 1. - np.minimum(delta, 8. - delta))
            if not np.any(part):
                continue
            rotated = rotate(padded, i*45 - 90, reshape=False, order=1, mode="constant")
            if rotated.sum() <= 0:
                raise ValueError("旋转后的 PSF 没有有效能量。")
            # 只计算非空扇区并保留卷积核的完整边缘。
            y = np.flatnonzero(part.any(axis=1))
            x = np.flatnonzero(part.any(axis=0))
            pad = rotated.shape[0] // 2
            region = np.s_[max(0, y[0]-pad):y[-1]+pad+1, max(0, x[0]-pad):x[-1]+pad+1]
            rotated *= kernel.sum()/rotated.sum()
            result[region] += fftconvolve(part[region], rotated, mode="same")
    return result


def _stage_lens(lens):
    """在原物距锁定入瞳，焦比、物方 NA 或光阑定义不随分层物距变化。"""
    from .imaging import reference_epd

    if lens.aperture_type == "EPD":
        return lens
    return lens.model_copy(update=dict(aperture_type="EPD", epd=reference_epd(lens),
                                       aperture_value=None, fno_axis="y", working_fno_line=0))


def _image_lines(lens, line=None):
    if line is not None or len(lens.wavelengths) == 1:
        return [line or 0]
    order = sorted(range(len(lens.wavelengths)), key=lens.wavelengths.__getitem__, reverse=True)
    return [order[0], order[0 if len(order) == 2 else len(order)//2], order[-1]]


def _signed_image_heights(lens, system, line, angles):
    sign = propagation_signs(lens)[-1]
    heights = np.empty_like(angles)
    for i, angle in enumerate(angles):
        ray = chief_ray(system, float(angle), propagation_sign=sign)
        if ray is None or not math.isfinite(ray["height_mm"]):
            raise ValueError(f"{lens.wavelengths[line]:g} nm、{angle:g}° 主光线未通过，无法建立像高映射。")
        heights[i] = ray["height_mm"]
    if np.any(np.diff(abs(heights)) <= 0) or np.any(heights[1:]*heights[-1] <= 0):
        raise ValueError(f"{lens.wavelengths[line]:g} nm 像高映射折返，无法唯一反求视场。")
    return heights


def stage_projection(lens: Lens, detector: Detector) -> dict:
    """以原处方参考色实际像高反求覆盖矩形四角的正方形透视源图。"""
    require_coaxial(lens, "三维投影")
    require_transmissive(lens, "三维投影")
    if lens.field_type != "angle" or lens.has_2d_fields or lens.fields[-1] <= 0:
        raise ValueError("三维投影需要含非零半视场的一维角度视场。")
    lens = _stage_lens(lens)
    lines = _image_lines(lens)
    line = lines[len(lines)//2]
    angles = field_axis(lens, 17)
    heights = abs(_signed_image_heights(lens, optic(lens, line), line, angles))
    diagonal = math.hypot(detector.columns, detector.rows)
    span = detector.pitch_um * diagonal / 2000
    tangent = np.tan(np.radians(angles))
    return {"half_angle_deg": math.degrees(math.atan(np.interp(span, heights, tangent))),
            "vertical_half_angle_deg": math.degrees(math.atan(np.interp(
                detector.pitch_um * detector.rows / 2000, heights, tangent))),
            "source_size_px": max(64, min(4096, math.ceil(diagonal)))}


def _image_grid(spec, half_h_mm):
    n = spec.image_size_px
    detector = spec.detector
    w, h = (detector.columns, detector.rows) if detector else (n, n)
    pitch = detector.pitch_um if detector else 2000 * half_h_mm / n
    x = (np.arange(w) - (w - 1) / 2) * (pitch / 1000)
    y = ((h - 1) / 2 - np.arange(h)) * (pitch / 1000)
    return x[None, :], y[:, None], pitch


def _source_coordinates(x, y, radius, image_h, ideal_h, spec, pitch, source_ratio):
    n = spec.image_size_px
    source_r = np.interp(radius, image_h, ideal_h)
    if spec.preprojected_fov:
        source_r *= n / (2 * ideal_h[-1]) / source_ratio
    else:
        source_r *= 1000 / pitch
    scale = np.divide(source_r, radius, out=np.zeros_like(radius), where=radius > 0)
    mid = (n - 1) / 2
    return [mid - y * scale, mid + x * scale]


def _sensor_selection(lens, line, spec, half_h_mm, depth, selected, source_ratio):
    """用对焦前的真实主光线映射，排除探测器矩形之外的目标表面。"""
    angles = field_axis(lens, 17)
    heights = abs(_signed_image_heights(lens, optic(lens, line), line, angles))
    tangent = np.tan(np.radians(angles))
    if not spec.include_distortion:
        from .fields import _paraxial_chief_scale
        heights = abs(_paraxial_chief_scale(lens, line)[1]) * (lens.object_distance_mm or 1.) * tangent
    x, y, pitch = _image_grid(spec, half_h_mm)
    radius = np.hypot(x, y)
    coords = _source_coordinates(x, y, radius, heights, tangent, spec, pitch, source_ratio)
    measured = map_coordinates(np.where(selected, depth, 0), coords, order=0, mode="constant")
    valid = (measured > 0) & (radius <= heights[-1])
    return float(np.median(measured[valid])) / 1000 if valid.any() else None


def _trace_image_layer(lens_eff, spec, ch_lines, source_img, half_h_mm, selection=None, source_ratio=1.):
    """以同一传感器和同一像面追迹一个物面。源图已按可见区域分配能量。"""
    from optiland.analysis.relative_illumination import RelativeIllumination
    from .fields import _paraxial_chief_scale

    is_color = source_img.ndim == 3
    ref_line = ch_lines[1] if is_color else ch_lines[0]
    ref_sys = optic(lens_eff, ref_line)
    angles = field_axis(lens_eff, 17)
    max_field = float(angles[-1]) if len(angles) else 0.0
    if max_field <= 0.0:
        raise ValueError("像面模拟需要至少一个非零视场。")

    ref_h = _signed_image_heights(lens_eff, ref_sys, ref_line, angles)
    full_height_mm = float(abs(ref_h[-1]))
    if half_h_mm is None:
        half_h_mm = full_height_mm
    n = spec.image_size_px
    x_mm, y_mm, grid_pitch_um = _image_grid(spec, half_h_mm)
    visible = None
    rr_mm = np.hypot(x_mm, y_mm)
    phi = np.arctan2(y_mm, x_mm)
    edge_mm = (math.hypot(spec.detector.columns, spec.detector.rows) * grid_pitch_um / 2000
               if spec.detector else None)
    # 三个颜色通道共用参考色的理想像高，保留倍率色差。
    object_coord = np.tan(np.radians(angles)) * (lens_eff.object_distance_mm or 1.)
    ref_scale = abs(_paraxial_chief_scale(lens_eff, ref_line)[1])
    ideal_h = ref_scale * object_coord
    channel_cache = {}
    planes = [None] * len(ch_lines)
    for li in dict.fromkeys(ch_lines):
        jobs.check_cancelled()
        wave = lens_eff.wavelengths[li]
        sys_i = ref_sys if li == ref_line else optic(lens_eff, li)
        signed_h = ref_h if li == ref_line else _signed_image_heights(lens_eff, sys_i, li, angles)
        real_h = abs(signed_h)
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
        edge_angle = float(np.interp(edge_mm, image_h, angles)) if edge_mm is not None else max_field
        kernels, radii, zones = [], [], []
        if spec.include_psf:
            for angle in np.linspace(0., edge_angle, spec.psf_zones):
                jobs.check_cancelled()
                field = (0., float(normalized_field(sys_i, angle)))
                try:
                    result = fft_psf(sys_i, field, spec.psf_grid, lens_eff, check_sampling=spec.scene_depth_b64 is not None)
                    image, pitch = result["image"], result["pixel_um"]
                    kernel = _resample_psf_to_sensor(image, pitch, grid_pitch_um, n).astype(source_img.dtype)
                except (ValueError, ArithmeticError) as exc:
                    raise ValueError(f"{wave:g} nm、{angle:g}° PSF 失效，{exc}") from exc
                kernels.append(kernel if signed_h[-1] > 0 else kernel[::-1, ::-1])
                radii.append(float(np.interp(angle, angles, image_h)))
                zones.append(dict(field_deg=float(angle), relative_field=float(angle/max_field),
                                  strehl=result["strehl"], fwhm_um=_psf_fwhm_um(image, pitch[0]),
                                  distortion_pct=float(np.interp(angle, angles, dist_pct)),
                                  relative_illumination_pct=None if ri_curve is None else float(100*np.interp(angle, angles, ri_curve))))
        coords = None
        if spec.include_distortion or spec.preprojected_fov:
            coords = _source_coordinates(x_mm, y_mm, rr_mm, image_h, ideal_h, spec, grid_pitch_um, source_ratio)
        if li == ref_line and selection is not None:
            visible = map_coordinates(selection.view(np.uint8), coords, order=0, mode="constant").astype(bool)
            visible &= rr_mm <= image_h[-1]
        illumination = np.interp(rr_mm, image_h, ri_curve) if ri_curve is not None else None
        for channel, line in enumerate(ch_lines):
            if li != line:
                continue
            plane = source_img[:, :, channel] if is_color else source_img
            if coords is not None:
                plane = map_coordinates(plane, coords, order=1, mode="constant", cval=0.)
            if illumination is not None:
                plane = plane * illumination.astype(plane.dtype, copy=False)
            if spec.preprojected_fov or spec.include_distortion or spec.include_illumination or spec.include_psf:
                plane = np.where(rr_mm <= image_h[-1], plane, 0.)
            if kernels:
                plane = _convolve_spatially_varying(plane, kernels, radii, rr_mm, phi)
            planes[channel] = plane
        peak_dist = max(np.max(abs(dist_pct[angles <= edge_angle])), abs(np.interp(edge_angle, angles, dist_pct)))
        edge_ri = None if ri_curve is None else float(100 * np.interp(edge_angle, angles, ri_curve))
        channel_cache[li] = (zones, float(peak_dist), edge_ri)

    sim_img = np.stack(planes, axis=-1) if is_color else planes[0]
    ref_zones, max_dist_pct, corner_ri_pct = channel_cache[ref_line]
    # 只在参考色覆盖的圆形视场内比较标准差，排除视场外的黑边。
    inside = rr_mm <= (full_height_mm if spec.include_distortion else ideal_h[-1])

    return sim_img, inside, half_h_mm, visible, ref_zones, max_dist_pct, corner_ri_pct


def _display_rgb(linear):
    linear = np.clip(linear, 0., 1.)
    return np.where(linear <= .0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - .055)


def image_simulation(lens: Lens, spec: ImageSimulation) -> dict:
    """固定传感器和像面，按物距分别计算各谱线的真实像高、照度与空变 PSF。"""
    from .imaging import aperture_axes

    require_coaxial(lens, "同轴像面模拟")
    require_transmissive(lens, "同轴像面模拟")
    if lens.field_type != "angle" or lens.has_2d_fields:
        raise ValueError("径向像面模拟使用一维角度视场。请先在视场表换算到角度。")
    if spec.line is not None and spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")

    n = spec.image_size_px
    stage = spec.scene_depth_b64 is not None
    detector = spec.detector
    if detector:
        if not stage or spec.sensor_half_height_mm is not None or spec.sensor_pixel_pitch_um is not None:
            raise ValueError("矩形探测器仅用于 3D 深度图，直接按探测器行列与像元间距标定。")
        if n < max(detector.columns, detector.rows):
            raise ValueError("源图边长不能低于探测器长边像素数。")
    elif n > 512:
        raise ValueError("未指定矩形探测器时，像面网格上限为 512。")
    if spec.source_half_angle_deg is not None and not stage:
        raise ValueError("源图半视场角仅用于三维直投影。")
    jobs.check_cancelled()
    if spec.illumination_preset == "custom_lux" and spec.scene_lux is None:
        raise ValueError("自定义照度需要填写 scene_lux。")
    if stage and (not spec.preprojected_fov or spec.target != "custom"):
        raise ValueError("3D 深度图需要匹配的直投影自定义源图。")
    if spec.preprojected_fov and spec.motion_speed_mps and not stage:
        raise ValueError("3D 目标运动需要深度和可见目标区域。")
    if lens.fields[-1] <= 0:
        raise ValueError("像面模拟需要至少一个非零视场。")

    lens_eff = _stage_lens(lens) if stage else shared_aperture(lens)
    ch_lines = _image_lines(lens_eff, spec.line)
    is_color = len(ch_lines) == 3
    ref_line = ch_lines[len(ch_lines)//2]
    source_img = _build_target_image(spec, color=is_color)
    half_h_mm = spec.sensor_half_height_mm
    distance_m = spec.object_distance_m
    selected = None
    source_ratio = 1.
    if stage:
        depth, selected = _depth_map(spec.scene_depth_b64, n)
        if spec.source_half_angle_deg:
            source_ratio = math.tan(math.radians(spec.source_half_angle_deg)) / math.tan(math.radians(lens.fields[-1]))
        axis = (np.arange(n) - (n - 1) / 2) * (2 * source_ratio / n)
        field = np.hypot(axis[:, None], axis[None, :]) <= 1
        if not field.any():
            raise ValueError("源图没有覆盖处方视场的采样点。")
        selected &= field & (depth > 0)
        if detector:
            half_h_mm = detector.rows * detector.pitch_um / 2000
        elif half_h_mm is None:
            edge = chief_ray(optic(lens_eff, ref_line), lens.fields[-1], propagation_sign=propagation_signs(lens_eff)[-1])
            if edge is None or not math.isfinite(edge["height_mm"]) or edge["height_mm"] == 0:
                raise ValueError("原处方最大视场主光线无法确定像面宽度，请检查视场和孔径。")
            half_h_mm = abs(edge["height_mm"])
        distance_m = (_sensor_selection(lens_eff, ref_line, spec, half_h_mm, depth, selected, source_ratio)
                      if selected.any() else None)
        if (spec.refocus_for_distance or spec.motion_speed_mps) and distance_m is None:
            raise ValueError("选中目标在当前探测器内不可见，请检查机位、遮挡和有效像面。")

    if distance_m is not None and (not stage or spec.refocus_for_distance or spec.motion_speed_mps):
        lens_eff = lens_eff.model_copy(update={"object_distance_mm": distance_m * 1000})
    refocus_shift_mm = 0.
    if spec.refocus_for_distance:
        if distance_m is None:
            raise ValueError("自动对焦需要视场内可见的选中目标。" if stage else "自动对焦需要填写物距。")
        y, u = optic(lens_eff, ref_line).paraxial.marginal_ray()
        slope = float(np.asarray(u).ravel()[-1])
        if not math.isfinite(slope) or abs(slope) <= 1e-12:
            raise ValueError("近轴边缘光线像方斜率无效，无法自动对焦。")
        refocus_shift_mm = -float(np.asarray(y).ravel()[-1]) / slope
        surfaces = list(lens_eff.surfaces)
        gap = surfaces[-1].gap + refocus_shift_mm
        if not math.isfinite(gap) or gap <= 0:
            raise ValueError("近轴对焦所需的末面到像面距离无效。")
        surfaces[-1] = surfaces[-1].model_copy(update={"gap": gap})
        lens_eff = lens_eff.model_copy(update={"surfaces": surfaces})

    ref_sys = optic(lens_eff, ref_line)
    efl_mm = abs(float(np.asarray(ref_sys.paraxial.f2()).item()))
    if not math.isfinite(efl_mm) or efl_mm <= 0:
        raise ValueError("参考谱线无有效焦距，无法标定像面。")
    max_field = lens.fields[-1]
    dist_info = None
    if distance_m is not None:
        fov_width_m = 2 * distance_m * math.tan(math.radians(max_field))
        dist_info = dict(object_distance_m=distance_m, fov_width_m=fov_width_m,
                         refocus_for_distance=spec.refocus_for_distance, refocus_shift_mm=refocus_shift_mm,
                         preprojected_fov=spec.preprojected_fov)
        if not spec.preprojected_fov:
            size_m = spec.target_size_m or _DEFAULT_TARGET_SIZE_M.get(spec.target)
            if size_m is None:
                raise ValueError("自定义图按物距缩放时需要目标物理宽度。")
            fill_ratio = size_m / fov_width_m
            source_img = _scale_target_for_distance(
                source_img, fill_ratio, is_scene=spec.target in _SCENE_TARGETS,
                illumination_preset=spec.illumination_preset, scene_lux=spec.scene_lux,
                object_distance_m=distance_m,
            )
            dist_info.update(target_size_m=size_m, target_size_is_default=spec.target_size_m is None,
                             fill_ratio=fill_ratio)

    # 静态场景的深度分区只取决于场景本身。选中掩码只用于量测。
    layers = []
    primary = source_img
    primary_selection = None
    if stage:
        separate = spec.refocus_for_distance or spec.motion_speed_mps > 0
        active = field & ~selected if separate else field
        background = source_img
        if separate:
            primary_selection = selected
            primary = source_img * (selected[:, :, None] if is_color else selected)
        if spec.motion_speed_mps:
            if not spec.background_image_b64 or not spec.background_depth_b64:
                raise ValueError("目标运动需要移除目标后的背景图与深度。")
            background = _build_target_image(spec.model_copy(update={"source_image_b64": spec.background_image_b64}), is_color)
            depth, _ = _depth_map(spec.background_depth_b64, n)
            length = spec.motion_speed_mps * spec.exposure_ms * .001 * n / (fov_width_m * source_ratio)
            kernel = _motion_kernel(length, spec.motion_angle_deg, n)
            front = (depth > 0) & (depth < distance_m * 1000) & ~selected
            cover = np.clip(_blur(selected.astype(source_img.dtype), kernel), 0., 1.)
            cover[front] = 0
            primary = _blur(primary, kernel)
            primary[front] = 0
            background *= 1 - (cover[:, :, None] if is_color else cover)
            del cover, kernel, front
            active = field
        layers = list(_depth_layers(depth, active))
        if not separate:
            layers.sort(key=lambda item: np.count_nonzero(item[1]), reverse=True)
            z, part = layers.pop(0)
            lens_eff = lens_eff.model_copy(update={"object_distance_mm": z})
            ref_sys = optic(lens_eff, ref_line)
            primary = background * (part[:, :, None] if is_color else part)
            primary_selection = selected & part
        jobs.progress("追迹参考物面", 0, len(layers) + 1)

    sim_img, inside, half_h_mm, visible, ref_zones, max_dist_pct, corner_ri_pct = _trace_image_layer(
        lens_eff, spec, ch_lines, primary, half_h_mm, primary_selection, source_ratio)
    del primary
    layer_depths = [lens_eff.object_distance_mm]
    for z, part in layers:
        name = "无穷远" if z is None else f"{z / 1000:g} m"
        jobs.progress(f"景深追迹 · {name}", len(layer_depths), len(layers)+1)
        plane = lens_eff.model_copy(update={"object_distance_mm": z})
        contribution = background * (part[:, :, None] if is_color else part)
        measure = None if separate else selected & part
        try:
            extra, valid, _, projected, *_ = _trace_image_layer(
                plane, spec, ch_lines, contribution, half_h_mm, measure, source_ratio)
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"景深分层 {name} 追迹失败，{exc}") from exc
        sim_img += extra
        inside |= valid
        if projected is not None:
            visible |= projected
        layer_depths.append(z)
        del extra, contribution
    if stage:
        jobs.progress("合成探测器图像", len(layer_depths), len(layer_depths))
        del depth, background, layers
        if not visible.any():
            if separate:
                raise ValueError("选中目标未落入传感器有效区域，请调整构图后重试。")
            dist_info = None
        # 在相同的物理网格上给出无畸变、无模糊的近轴参考投影，供像素对照。
        from .fields import _paraxial_chief_scale
        x, y, grid_pitch_um = _image_grid(spec, half_h_mm)
        scale = abs(_paraxial_chief_scale(lens_eff, ref_line)[1]) * (lens_eff.object_distance_mm or 1.)
        extent = scale * math.tan(math.radians(max_field))
        step = 2 * extent * source_ratio / n
        coords = np.broadcast_arrays((n-1)/2 - y / step, (n-1)/2 + x / step)
        def project(channel):
            return map_coordinates(channel, coords, order=1, mode="constant")
        source_img = (np.stack([project(c) for c in source_img.transpose(2, 0, 1)], axis=-1)
                      if is_color else project(source_img))
        source_img[np.hypot(x, y) > extent] = 0.
    else:
        grid_pitch_um = 2 * half_h_mm * 1000 / n
    pitch_um = detector.pitch_um if detector else spec.sensor_pixel_pitch_um
    if pitch_um is None and not stage:
        pitch_um = grid_pitch_um
    if pitch_um and pitch_um > 2 * half_h_mm * 1000:
        raise ValueError("像元间距超过像面宽度。")
    sampling = None
    if stage and visible.any():
        width = int(np.ptp(np.flatnonzero(visible.any(axis=0)))) + 1
        height = int(np.ptp(np.flatnonzero(visible.any(axis=1)))) + 1
        sampling = dict(visible_samples=int(np.count_nonzero(visible)), width_samples=width, height_samples=height,
                        width_px=width * grid_pitch_um / pitch_um if pitch_um else None,
                        height_px=height * grid_pitch_um / pitch_um if pitch_um else None)
    if dist_info is not None:
        if pitch_um:
            dist_info["gsd_mm"] = distance_m * pitch_um / efl_mm
        if not spec.preprojected_fov:
            dist_info["pixels_on_target"] = fill_ratio * n * grid_pitch_um / pitch_um
            if spec.target_critical_dim_m:
                dist_info["critical_dimension_px"] = spec.target_critical_dim_m / fov_width_m * n * grid_pitch_um / pitch_um
    motion_info = None
    if spec.motion_speed_mps or spec.jitter_urad:
        if spec.motion_speed_mps and distance_m is None:
            raise ValueError("目标运动需要实际物距。")
        motion_um = efl_mm * spec.motion_speed_mps * spec.exposure_ms / distance_m if spec.motion_speed_mps else 0.
        jitter_um = efl_mm * spec.jitter_urad * .001
        if motion_um and not stage:
            sim_img = _blur(sim_img, _motion_kernel(motion_um / grid_pitch_um, spec.motion_angle_deg, n))
        if jitter_um:
            sim_img = _jitter_blur(sim_img, jitter_um / grid_pitch_um)
        motion_info = dict(efl_mm=efl_mm, exposure_ms=spec.exposure_ms, motion_speed_mps=spec.motion_speed_mps,
                           motion_angle_deg=spec.motion_angle_deg, jitter_urad=spec.jitter_urad,
                           motion_blur_um=motion_um, jitter_blur_um=jitter_um,
                           motion_blur_px=motion_um / pitch_um if pitch_um else None,
                           jitter_blur_px=jitter_um / pitch_um if pitch_um else None)
    sim_img = np.clip(sim_img, 0., 1.)
    src_std = float(np.std(source_img[inside])) if inside.any() else 0.
    contrast_retention = float(np.std(sim_img[inside])) / src_std if src_std > 0 else None

    # 探测器比预览网格粗时，对完整像元做面积积分，噪声在像元上施加。
    display_index = None
    if pitch_um and pitch_um > grid_pitch_um:
        ratio = pitch_um / grid_pitch_um
        count = math.floor(2 * half_h_mm * 1000 / pitch_um)
        edges = (np.arange(count + 1) - count / 2) * ratio + n / 2
        weights = np.diff(np.clip(edges[:, None] - np.arange(n), 0., 1.), axis=0) / ratio
        display_index = np.clip(np.searchsorted(edges, np.arange(n) + .5) - 1, 0, count - 1)
        if sim_img.ndim == 3:
            sim_img = np.stack([weights @ channel @ weights.T for channel in sim_img.transpose(2, 0, 1)], axis=-1)
        else:
            sim_img = weights @ sim_img @ weights.T
        inside = (weights @ inside.astype(float) @ weights.T) > 0
        if visible is not None:
            visible = (weights @ visible.astype(float) @ weights.T) >= .5

    illum_info = None
    active_lux = None if spec.spectral_mode.startswith("lwir_") else (
        spec.scene_lux if spec.scene_lux is not None else (
            None if spec.illumination_preset == "daylight" else _ILLUMINATION_LUX.get(spec.illumination_preset)
        )
    )
    if active_lux is not None and pitch_um is not None:
        wfno = aperture_axes(lens_eff, ref_line, ref_sys)["y"]["paraxial_working_fno"]
        if wfno is None or not math.isfinite(wfno) or wfno <= 0:
            raise ValueError("参考谱线无法确定有效工作 F/#，无法估算低照度噪声。")
        sim_img, illum_info = _apply_low_light_radiometry(
            sim_img, inside,
            scene_lux=float(active_lux),
            working_fno=wfno,
            pixel_pitch_um=pitch_um,
            exposure_ms=float(spec.exposure_ms),
            qe=float(spec.quantum_efficiency),
            read_noise_e=float(spec.read_noise_e),
            auto_gain=bool(spec.auto_gain),
            preset=spec.illumination_preset,
            target_mask=visible,
            fill_factor=detector.fill_factor if detector else 1.,
        )

    spectral_info = None
    if spec.spectral_mode != "visible":
        sim_img, spectral_info = _apply_spectral_mode(
            sim_img, inside,
            spectral_mode=spec.spectral_mode,
            thermal_netd_mk=float(spec.thermal_netd_mk),
        )

    if display_index is not None:
        sim_img = sim_img[display_index[:, None], display_index[None, :]]
    if stage:
        source_img = _display_rgb(source_img)
        if spec.spectral_mode == "visible":
            sim_img = _display_rgb(sim_img)
    return {
        "target": spec.target,
        "color": sim_img.ndim == 3,
        "wavelengths_nm": [lens_eff.wavelengths[li] for li in ch_lines],
        "reference_wavelength_nm": lens_eff.wavelengths[ref_line],
        "image_size_px": n,
        "sensor_width_mm": float(grid_pitch_um * sim_img.shape[1] / 1000),
        "output_width_px": int(sim_img.shape[1]),
        "output_height_px": int(sim_img.shape[0]),
        "detector": detector.model_dump() if detector else None,
        "sensor_height_mm": float(2.0 * half_h_mm),
        "pixel_pitch_um": pitch_um,
        "grid_pitch_um": grid_pitch_um,
        "reference_object_distance_mm": lens_eff.object_distance_mm,
        "layer_depths_mm": layer_depths,
        "target_sampling": sampling,
        "max_field_deg": max_field,
        "psf_grid": spec.psf_grid if spec.include_psf else None,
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
