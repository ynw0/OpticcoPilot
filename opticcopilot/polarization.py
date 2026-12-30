"""逐面三维偏振光线追迹、全光瞳偏振光瞳图与偏振透过率曲线：复用 Optiland 膜层传输矩阵与真实 3D 光线追迹。"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Literal

import numpy as np
from pydantic import Field

from .aberrations import SingleRay, _local_normal, single_ray
from .imaging import coating_for, normalized_field, optic, optical_surface_indices
from .model import Lens, Model, surface_frames

PolarizationInput = Literal["unpolarized", "H", "V", "L45", "L-45", "RCP", "LCP", "custom"]

_PAULI = (
    np.array([[1.0, 0.0], [0.0, 1.0]], dtype=complex),
    np.array([[1.0, 0.0], [0.0, -1.0]], dtype=complex),
    np.array([[0.0, 1.0], [1.0, 0.0]], dtype=complex),
    np.array([[0.0, -1.0j], [1.0j, 0.0]], dtype=complex),
)

_INPUT_JONES: dict[str, tuple[float, float, float, float]] = {
    "unpolarized": (1.0, 0.0, 0.0, 0.0),
    "H": (1.0, 0.0, 0.0, 0.0),
    "V": (0.0, 1.0, 0.0, 0.0),
    "L45": (math.sqrt(0.5), math.sqrt(0.5), 0.0, 0.0),
    "L-45": (math.sqrt(0.5), -math.sqrt(0.5), 0.0, 0.0),
    "RCP": (math.sqrt(0.5), math.sqrt(0.5), 0.0, -90.0),
    "LCP": (math.sqrt(0.5), math.sqrt(0.5), 0.0, 90.0),
}


class PolarizationStateSpec(Model):
    input_state: PolarizationInput = Field(
        default="H",
        description="入射偏振态：unpolarized、H、V、L45、L-45、RCP、LCP 或 custom（使用 jx/jy/x_phase_deg/y_phase_deg）",
    )
    jx: float = Field(default=1.0, description="custom 入射 Jones 振幅 Jx（对齐 Zemax Jx）")
    jy: float = Field(default=0.0, description="custom 入射 Jones 振幅 Jy（对齐 Zemax Jy）")
    x_phase_deg: float = Field(default=0.0, description="custom 入射 Ex 相位 °（对齐 Zemax X-Phase）")
    y_phase_deg: float = Field(default=0.0, description="custom 入射 Ey 相位 °（对齐 Zemax Y-Phase）")


class PolarizationRay(PolarizationStateSpec):
    line: int = Field(default=0, ge=0)
    field_deg: float = 0.0
    px: float = Field(default=0.0, ge=-1, le=1)
    py: float = Field(default=0.0, ge=-1, le=1)


class PolarizationPupilMap(PolarizationStateSpec):
    line: int = Field(default=0, ge=0)
    field_deg: float = 0.0
    grid: int = Field(default=11, ge=5, le=33, description="光瞳采样网格数（建议奇数，如 11、15、21）")


class PolarizationTransmission(PolarizationStateSpec):
    line: int | None = Field(default=None, ge=0, description="留空则计算全部谱线，与 Zemax 偏振透过率曲线一致")
    axis: Literal["field", "py", "px"] = Field(
        default="field",
        description="扫描轴：field 沿视场（对标 Zemax Polarization Transmission），py/px 沿光瞳主截面",
    )
    field_deg: float = Field(default=0.0, description="当 axis 为 py/px 时使用的视场角")
    points: int = Field(default=21, ge=5, le=101, description="扫描采样点数")
    rings: int = Field(default=4, ge=1, le=12, description="axis=field 时每个视场点的光瞳平均六角环数")
    input_state: PolarizationInput = Field(
        default="unpolarized",
        description="入射偏振态（默认 unpolarized，结果同时给出无偏振、X 偏振与 Y 偏振透过率曲线）",
    )


def resolve_input_state(spec: PolarizationStateSpec) -> tuple[np.ndarray, np.ndarray | None, tuple[float, float, float, float]]:
    """返回 (input_stokes[4], input_jones[2] or None, (jx, jy, x_phase_deg, y_phase_deg))。"""
    if spec.input_state == "unpolarized":
        return np.array([1.0, 0.0, 0.0, 0.0], dtype=float), None, (1.0, 0.0, 0.0, 0.0)
    if spec.input_state == "custom":
        jx, jy, px_deg, py_deg = float(spec.jx), float(spec.jy), float(spec.x_phase_deg), float(spec.y_phase_deg)
        norm = math.hypot(jx, jy)
        if norm <= 0:
            raise ValueError("自定义入射 Jones 振幅 Jx、Jy 不能全为零。")
        jx, jy = jx / norm, jy / norm
    else:
        jx, jy, px_deg, py_deg = _INPUT_JONES[spec.input_state]
    ex = jx * complex(math.cos(math.radians(px_deg)), math.sin(math.radians(px_deg)))
    ey = jy * complex(math.cos(math.radians(py_deg)), math.sin(math.radians(py_deg)))
    e_vec = np.array([ex, ey], dtype=complex)
    s0 = float(abs(ex) ** 2 + abs(ey) ** 2)
    s1 = float(abs(ex) ** 2 - abs(ey) ** 2)
    s2 = float(2.0 * (ex * ey.conjugate()).real)
    s3 = float(2.0 * (ex.conjugate() * ey).imag)
    return np.array([s0, s1, s2, s3], dtype=float), e_vec, (jx, jy, px_deg, py_deg)


def jones_to_mueller(jones: np.ndarray) -> np.ndarray:
    """由 2×2 复 Jones 矩阵精确构造 4×4 实 Mueller 矩阵：M_ij = 0.5 Tr(σ_i J σ_j J†)。"""
    j_dag = jones.conj().T
    m = np.empty((4, 4), dtype=float)
    for i in range(4):
        for j in range(4):
            m[i, j] = 0.5 * float(np.trace(_PAULI[i] @ jones @ _PAULI[j] @ j_dag).real)
    return m


def _unit(v: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(v))
    if norm <= 0:
        raise ValueError("零向量无法归一化。")
    return v / norm


def _transverse_basis(k: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """为传播方向 k 构造正交横向基 (x_k, y_k)，使 (x_k, y_k, k) 为右手系。"""
    k = _unit(k)
    ref = np.array([1.0, 0.0, 0.0], dtype=float)
    if abs(float(np.dot(k, ref))) > 0.999:
        ref = np.array([0.0, 1.0, 0.0], dtype=float)
    x_k = _unit(ref - float(np.dot(ref, k)) * k)
    y_k = _unit(np.cross(k, x_k))
    return x_k, y_k


def _sp_basis(k_in: np.ndarray, k_out: np.ndarray, normal: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """构造界面局部 s/p 正交基 (s, p_in, p_out)。"""
    k_in = _unit(k_in)
    k_out = _unit(k_out)
    n = _unit(normal)
    s_raw = np.cross(k_in, n)
    if float(np.linalg.norm(s_raw)) < 1e-12:
        s, _ = _transverse_basis(k_in)
    else:
        s = _unit(s_raw)
    p_in = _unit(np.cross(k_in, s))
    p_out = _unit(np.cross(k_out, s))
    return s, p_in, p_out


def _phase_deg(z: complex) -> float | None:
    if abs(z) <= 1e-15:
        return None
    return float(math.degrees(math.atan2(z.imag, z.real)))


def _ellipse_from_stokes(stokes: np.ndarray) -> dict:
    """由 Stokes 矢量提取偏振椭圆方位角 ψ、椭圆率角 χ 与归一化半轴（对齐 Zemax 偏振光瞳图）。"""
    s0, s1, s2, s3 = (float(v) for v in stokes)
    sp = math.sqrt(s1 * s1 + s2 * s2 + s3 * s3)
    if s0 <= 1e-15 or sp <= 1e-15:
        return {
            "azimuth_deg": 0.0,
            "ellipticity_deg": 0.0,
            "semi_major": 0.0,
            "semi_minor": 0.0,
            "handedness": "none",
        }
    psi = 0.5 * math.degrees(math.atan2(s2, s1))
    sin_2chi = max(-1.0, min(1.0, s3 / sp))
    chi = 0.5 * math.degrees(math.asin(sin_2chi))
    amp = math.sqrt(max(0.0, s0))
    chi_rad = math.radians(abs(chi))
    semi_major = amp * math.cos(chi_rad)
    semi_minor = amp * math.sin(chi_rad)
    handedness = "LCP" if chi > 1e-6 else ("RCP" if chi < -1e-6 else "linear")
    return {
        "azimuth_deg": float(psi),
        "ellipticity_deg": float(chi),
        "semi_major": float(semi_major),
        "semi_minor": float(semi_minor),
        "handedness": handedness,
    }


def _surface_coefficients(lens: Lens, line: int, surf_idx: int, incidence_deg: float, stack_cache=None):
    """返回界面能量归一化复振幅 (a_s, a_p) 及原始 (t_s, t_p, T_s, T_p, R_s, R_p, A_s, A_p)。"""
    surface = lens.surfaces[surf_idx]
    if surface.is_mirror:
        return (-1.0 + 0.0j, 1.0 + 0.0j, -1.0 + 0.0j, 1.0 + 0.0j, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0)
    if surface.coating == "ideal":
        return (1.0 + 0.0j, 1.0 + 0.0j, 1.0 + 0.0j, 1.0 + 0.0j, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)
    if stack_cache is not None and surf_idx in stack_cache:
        stack = stack_cache[surf_idx]
    else:
        stack = coating_for(lens, line, surf_idx).stack
        if stack_cache is not None:
            stack_cache[surf_idx] = stack
    wave_um = lens.wavelengths[line] / 1000.0
    theta = math.radians(incidence_deg)
    res_s = stack.compute_rtRTA(wave_um, theta, "s")
    res_p = stack.compute_rtRTA(wave_um, theta, "p")
    ts = complex(np.asarray(res_s["t"]).item())
    tp = complex(np.asarray(res_p["t"]).item())
    Ts = max(0.0, float(np.asarray(res_s["T"]).item()))
    Tp = max(0.0, float(np.asarray(res_p["T"]).item()))
    Rs = max(0.0, float(np.asarray(res_s["R"]).item()))
    Rp = max(0.0, float(np.asarray(res_p["R"]).item()))
    As = max(0.0, float(np.asarray(res_s["A"]).item()))
    Ap = max(0.0, float(np.asarray(res_p["A"]).item()))
    a_s = math.sqrt(Ts) * (ts / abs(ts)) if abs(ts) > 1e-15 else 0.0j
    a_p = math.sqrt(Tp) * (tp / abs(tp)) if abs(tp) > 1e-15 else 0.0j
    return (a_s, a_p, ts, tp, Ts, Tp, Rs, Rp, As, Ap)


def _summarize_jones(jones_final: np.ndarray, s_in: np.ndarray, jones_proper: np.ndarray | None = None) -> dict:
    """由系统总 2×2 Jones 矩阵计算 Mueller、Stokes、透射率、二向衰减与 Chipman 物理相位延迟（剥离几何平行输运旋转 Q）。"""
    mueller_final = jones_to_mueller(jones_final)
    stokes_final = mueller_final @ s_in
    s0 = float(stokes_final[0])
    dop_final = float(math.sqrt(stokes_final[1] ** 2 + stokes_final[2] ** 2 + stokes_final[3] ** 2) / s0) if s0 > 1e-15 else 0.0
    m00 = float(mueller_final[0, 0])
    total_diatt = float(math.sqrt(mueller_final[0, 1] ** 2 + mueller_final[0, 2] ** 2 + mueller_final[0, 3] ** 2) / m00) if m00 > 1e-15 else 0.0
    u, _, vh = np.linalg.svd(jones_proper if jones_proper is not None else jones_final)
    u_ret = u @ vh
    eig = np.linalg.eigvals(u_ret)
    total_ret_deg = float(abs(math.degrees(math.atan2((eig[0] * eig[1].conjugate()).imag, (eig[0] * eig[1].conjugate()).real))))
    s_h = np.array([1.0, 1.0, 0.0, 0.0], dtype=float)
    s_v = np.array([1.0, -1.0, 0.0, 0.0], dtype=float)
    t_x = float((mueller_final @ s_h)[0])
    t_y = float((mueller_final @ s_v)[0])
    return {
        "transmittance": s0 / float(s_in[0]) if s_in[0] > 0 else 0.0,
        "unpolarized_transmittance": m00,
        "tx": t_x,
        "ty": t_y,
        "stokes": stokes_final,
        "dop": min(1.0, dop_final),
        "diattenuation": min(1.0, total_diatt),
        "retardance_deg": total_ret_deg,
        "jones": jones_final,
        "mueller": mueller_final,
    }


def _trace_polarization_batch(
    system,
    lens: Lens,
    line: int,
    hx: float,
    hy: float,
    px_arr: np.ndarray,
    py_arr: np.ndarray,
    s_in: np.ndarray,
    frames=None,
    mapping=None,
    stack_cache=None,
) -> list[dict | None]:
    """使用 Optiland 一次批量追迹多条实光线，并逐面累乘 3D 偏振矩阵 P。"""
    n_rays = len(px_arr)
    if n_rays == 0:
        return []
    system.trace_generic(hx, hy, px_arr, py_arr, system.primary_wavelength)
    surfaces = system.surfaces
    if frames is None:
        frames = surface_frames(lens)
    if mapping is None:
        mapping = optical_surface_indices(lens)
    if stack_cache is None:
        stack_cache = {}

    xs = np.asarray(surfaces.x, dtype=float)
    ys = np.asarray(surfaces.y, dtype=float)
    zs = np.asarray(surfaces.z, dtype=float)
    ls = np.asarray(surfaces.L, dtype=float)
    ms = np.asarray(surfaces.M, dtype=float)
    ns = np.asarray(surfaces.N, dtype=float)
    intens = np.asarray(surfaces.intensity, dtype=float)

    opt_entries = [
        (i - 1, s, frames[i - 1], mapping[i])
        for i, s in enumerate(lens.surfaces, 1)
        if not s.is_coordinate_break
    ]
    img_opt = mapping["image"]
    results: list[dict | None] = [None] * n_rays

    for r in range(n_rays):
        if not (intens[img_opt, r] > 0 and np.isfinite(xs[img_opt, r]) and np.isfinite(ys[img_opt, r]) and np.isfinite(zs[img_opt, r])):
            continue
        p_total = np.eye(3, dtype=complex)
        q_total = np.eye(3, dtype=float)
        k_initial = None
        k_current = None
        prev_opt = 0
        ok = True

        for surf_idx, surface, frame, opt_i in opt_entries:
            if not (intens[opt_i, r] > 0 and np.isfinite(xs[opt_i, r]) and np.isfinite(ys[opt_i, r]) and np.isfinite(zs[opt_i, r])):
                ok = False
                break
            k_in_raw = np.array([ls[prev_opt, r], ms[prev_opt, r], ns[prev_opt, r]], dtype=float)
            k_out_raw = np.array([ls[opt_i, r], ms[opt_i, r], ns[opt_i, r]], dtype=float)
            if not (np.isfinite(k_in_raw).all() and np.isfinite(k_out_raw).all()):
                ok = False
                break
            k_in = _unit(k_in_raw)
            k_out = _unit(k_out_raw)
            if k_initial is None:
                k_initial = k_in
            k_current = k_out

            coords = np.array([xs[opt_i, r], ys[opt_i, r], zs[opt_i, r]], dtype=float)
            local_coords = frame.rotation.T @ (coords - frame.origin)
            local_in = frame.rotation.T @ k_in

            if surface.is_toroidal or surface.is_freeform:
                geom = surfaces[opt_i].geometry
                hit = SimpleNamespace(x=np.asarray(local_coords[0]), y=np.asarray(local_coords[1]))
                local_n = -np.asarray(geom.surface_normal(hit), dtype=float).reshape(3)
                if not np.isfinite(local_n).all():
                    ok = False
                    break
            else:
                local_n = np.asarray(_local_normal(surface, float(local_coords[0]), float(local_coords[1])), dtype=float)

            global_n = _unit(frame.rotation @ local_n)
            inc_deg = math.degrees(
                math.atan2(
                    float(np.linalg.norm(np.cross(local_in, local_n))),
                    abs(float(np.dot(local_in, local_n))),
                )
            )
            a_s, a_p = _surface_coefficients(lens, line, surf_idx, inc_deg, stack_cache=stack_cache)[:2]
            s_vec, p_in, p_out = _sp_basis(k_in, k_out, global_n)
            o_out = np.column_stack((s_vec, p_out, k_out))
            o_in = np.vstack((s_vec, p_in, k_in))
            p_total = (o_out @ np.diag([a_s, a_p, 1.0]) @ o_in) @ p_total
            q_total = (o_out @ o_in) @ q_total
            prev_opt = opt_i

        if not ok or k_initial is None or k_current is None:
            continue

        x_in, y_in = _transverse_basis(k_initial)
        x_out, y_out = _transverse_basis(k_current)
        b_in = np.column_stack((x_in, y_in))
        jones_final = np.vstack((x_out, y_out)) @ p_total @ b_in
        jones_proper = b_in.T @ (q_total.T @ p_total) @ b_in
        results[r] = _summarize_jones(jones_final, s_in, jones_proper=jones_proper)

    return results


def polarization_ray_trace(lens: Lens, spec: PolarizationRay) -> dict:
    """沿单条实光线逐面计算 s/p 振幅相位、二向衰减、相位延迟、Stokes 与 Mueller 矩阵。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")
    if spec.px**2 + spec.py**2 > 1.0 + 1e-12:
        raise ValueError("光瞳坐标超出单位圆。")

    s_in, e_in, jones_tuple = resolve_input_state(spec)
    ray = single_ray(lens, SingleRay(line=spec.line, field_deg=spec.field_deg, px=spec.px, py=spec.py))

    p_total = np.eye(3, dtype=complex)
    q_total = np.eye(3, dtype=float)
    k_initial = None
    k_current = None
    rows = []

    for step in ray["path"]:
        surf_id = step["surface"]
        passed = bool(step["passed"])
        if step["surface_type"] == "coordinate_break":
            rows.append({
                "surface": surf_id,
                "surface_type": "coordinate_break",
                "coating": "ideal",
                "incidence_deg": None,
                "passed": True,
                "ts_amp": 1.0,
                "tp_amp": 1.0,
                "ts_phase_deg": 0.0,
                "tp_phase_deg": 0.0,
                "Ts": 1.0,
                "Tp": 1.0,
                "Rs": 0.0,
                "Rp": 0.0,
                "diattenuation": 0.0,
                "retardance_deg": 0.0,
                "stokes": rows[-1]["stokes"] if rows else s_in.tolist(),
                "dop": rows[-1]["dop"] if rows else (0.0 if e_in is None else 1.0),
                "transmittance": rows[-1]["transmittance"] if rows else 1.0,
            })
            continue

        if not passed:
            rows.append({
                "surface": surf_id,
                "surface_type": step["surface_type"],
                "coating": lens.surfaces[surf_id - 1].coating if isinstance(surf_id, int) else "image",
                "incidence_deg": None,
                "passed": False,
                "error": step.get("error") or "光线中止",
            })
            break

        k_in = _unit(np.asarray(step["incoming_lmn"], dtype=float))
        k_out = _unit(np.asarray(step["lmn"], dtype=float))
        normal = _unit(np.asarray(step["normal"], dtype=float))
        if k_initial is None:
            k_initial = k_in
        k_current = k_out

        if surf_id == "image":
            coating_kind = "image"
            a_s = a_p = ts = tp = 1.0 + 0.0j
            Ts = Tp = 1.0
            Rs = Rp = As = Ap = 0.0
            p_surf = np.eye(3, dtype=complex)
            q_surf = np.eye(3, dtype=float)
        else:
            surf_idx = surf_id - 1
            coating_kind = lens.surfaces[surf_idx].coating
            a_s, a_p, ts, tp, Ts, Tp, Rs, Rp, As, Ap = _surface_coefficients(
                lens, spec.line, surf_idx, float(step["incidence_deg"])
            )
            s_vec, p_in, p_out = _sp_basis(k_in, k_out, normal)
            o_out = np.column_stack((s_vec, p_out, k_out))
            o_in = np.vstack((s_vec, p_in, k_in))
            p_surf = o_out @ np.diag([a_s, a_p, 1.0]) @ o_in
            q_surf = o_out @ o_in

        p_total = p_surf @ p_total
        q_total = q_surf @ q_total
        x_in, y_in = _transverse_basis(k_initial)
        x_out, y_out = _transverse_basis(k_current)
        b_out = np.vstack((x_out, y_out))
        b_in = np.column_stack((x_in, y_in))
        jones = b_out @ p_total @ b_in
        mueller = jones_to_mueller(jones)
        stokes = mueller @ s_in
        s0 = float(stokes[0])
        dop = float(math.sqrt(stokes[1] ** 2 + stokes[2] ** 2 + stokes[3] ** 2) / s0) if s0 > 1e-15 else 0.0
        diatt = float((Ts - Tp) / (Ts + Tp)) if (Ts + Tp) > 1e-15 else 0.0
        retard = _phase_deg(tp * ts.conjugate())

        item = {
            "surface": surf_id,
            "surface_type": step["surface_type"],
            "coating": coating_kind,
            "incidence_deg": float(step["incidence_deg"]),
            "passed": True,
            "ts_amp": float(abs(ts)),
            "tp_amp": float(abs(tp)),
            "ts_phase_deg": _phase_deg(ts),
            "tp_phase_deg": _phase_deg(tp),
            "Ts": Ts,
            "Tp": Tp,
            "Rs": Rs,
            "Rp": Rp,
            "As": As,
            "Ap": Ap,
            "diattenuation": diatt,
            "retardance_deg": retard,
            "stokes": [float(v) for v in stokes],
            "dop": min(1.0, dop),
            "transmittance": s0 / float(s_in[0]) if s_in[0] > 0 else 0.0,
        }
        if e_in is not None:
            e_out = jones @ e_in
            item.update(
                ex_amp=float(abs(e_out[0])),
                ex_phase_deg=_phase_deg(e_out[0]),
                ey_amp=float(abs(e_out[1])),
                ey_phase_deg=_phase_deg(e_out[1]),
            )
        rows.append(item)

    summary_out = None
    if ray["arrived"] and k_initial is not None and k_current is not None:
        x_in, y_in = _transverse_basis(k_initial)
        x_out, y_out = _transverse_basis(k_current)
        b_in = np.column_stack((x_in, y_in))
        jones_final = np.vstack((x_out, y_out)) @ p_total @ b_in
        jones_proper = b_in.T @ (q_total.T @ p_total) @ b_in
        stat = _summarize_jones(jones_final, s_in, jones_proper=jones_proper)
        summary_out = {
            "transmittance": stat["transmittance"],
            "unpolarized_transmittance": stat["unpolarized_transmittance"],
            "final_stokes": [float(v) for v in stat["stokes"]],
            "final_dop": stat["dop"],
            "total_diattenuation": stat["diattenuation"],
            "total_retardance_deg": stat["retardance_deg"],
            "jones_2x2": {
                "real": [[float(v.real) for v in r] for r in stat["jones"]],
                "imag": [[float(v.imag) for v in r] for r in stat["jones"]],
            },
            "mueller_4x4": [[float(v) for v in r] for r in stat["mueller"]],
        }

    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "field_deg": spec.field_deg,
        "px": spec.px,
        "py": spec.py,
        "input_state": spec.input_state,
        "input_stokes": [float(v) for v in s_in],
        "input_jones": {
            "jx": jones_tuple[0],
            "jy": jones_tuple[1],
            "x_phase_deg": jones_tuple[2],
            "y_phase_deg": jones_tuple[3],
        },
        "arrived": bool(ray["arrived"]),
        "path": rows,
        "summary": summary_out,
    }


def polarization_pupil_map(lens: Lens, spec: PolarizationPupilMap) -> dict:
    """全光瞳偏振光瞳图（对标 Zemax Polarization Pupil Map）：输出每瞳点透射率、二向衰减、延迟与偏振椭圆。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")
    if spec.field_deg not in lens.fields:
        raise ValueError(f"镜头数据中没有 {spec.field_deg:g}° 视场。")

    s_in, _, jones_tuple = resolve_input_state(spec)
    system = optic(lens, spec.line)
    hx, hy = system.fields.get_field_coords()[lens.fields.index(spec.field_deg)]

    coords = np.linspace(-1.0, 1.0, spec.grid)
    px_list, py_list = [], []
    for py in coords:
        for px in coords:
            if px * px + py * py <= 1.0 + 1e-12:
                px_list.append(float(px))
                py_list.append(float(py))
    px_arr = np.asarray(px_list, dtype=float)
    py_arr = np.asarray(py_list, dtype=float)

    batch = _trace_polarization_batch(system, lens, spec.line, float(hx), float(hy), px_arr, py_arr, s_in)

    samples = []
    chief_item = None
    best_chief_r2 = float("inf")
    for px, py, stat in zip(px_list, py_list, batch, strict=True):
        if stat is None:
            continue
        ell = _ellipse_from_stokes(stat["stokes"])
        item = {
            "px": px,
            "py": py,
            "transmittance": stat["transmittance"],
            "unpolarized_transmittance": stat["unpolarized_transmittance"],
            "tx": stat["tx"],
            "ty": stat["ty"],
            "diattenuation": stat["diattenuation"],
            "retardance_deg": stat["retardance_deg"],
            "dop": stat["dop"],
            "stokes": [float(v) for v in stat["stokes"]],
            **ell,
        }
        samples.append(item)
        r2 = px * px + py * py
        if r2 < best_chief_r2:
            best_chief_r2 = r2
            chief_item = item

    if not samples:
        raise ValueError(f"{lens.wavelengths[spec.line]:g} nm、{spec.field_deg:g}° 视场没有有效光线到达像面。")

    t_vals = [s["transmittance"] for s in samples]
    tu_vals = [s["unpolarized_transmittance"] for s in samples]
    d_vals = [s["diattenuation"] for s in samples]
    r_vals = [s["retardance_deg"] for s in samples]

    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "line": spec.line,
        "field_deg": spec.field_deg,
        "grid": spec.grid,
        "input_state": spec.input_state,
        "input_stokes": [float(v) for v in s_in],
        "input_jones": {
            "jx": jones_tuple[0],
            "jy": jones_tuple[1],
            "x_phase_deg": jones_tuple[2],
            "y_phase_deg": jones_tuple[3],
        },
        "launched": len(px_list),
        "arrived": len(samples),
        "summary": {
            "mean_transmittance": float(np.mean(t_vals)),
            "min_transmittance": float(np.min(t_vals)),
            "max_transmittance": float(np.max(t_vals)),
            "mean_unpolarized_transmittance": float(np.mean(tu_vals)),
            "mean_diattenuation": float(np.mean(d_vals)),
            "max_diattenuation": float(np.max(d_vals)),
            "mean_retardance_deg": float(np.mean(r_vals)),
            "max_retardance_deg": float(np.max(r_vals)),
            "chief_transmittance": chief_item["transmittance"] if chief_item else None,
            "chief_diattenuation": chief_item["diattenuation"] if chief_item else None,
            "chief_retardance_deg": chief_item["retardance_deg"] if chief_item else None,
        },
        "samples": samples,
    }


def polarization_transmission(lens: Lens, spec: PolarizationTransmission) -> dict:
    """偏振透过率曲线（对标 Zemax Polarization Transmission）：按视场或光瞳截面计算各波长无偏振/X/Y 偏振透过率。"""
    if spec.line is not None and spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")
    if spec.axis != "field" and spec.field_deg not in lens.fields:
        raise ValueError(f"镜头数据中没有 {spec.field_deg:g}° 视场。")

    s_in, _, jones_tuple = resolve_input_state(spec)
    lines = [spec.line] if spec.line is not None else list(range(len(lens.wavelengths)))
    frames = surface_frames(lens)
    mapping = optical_surface_indices(lens)

    curves = []
    if spec.axis == "field":
        from optiland.distribution import HexagonalDistribution

        dist = HexagonalDistribution()
        dist.generate_points(spec.rings)
        px_arr = np.asarray(dist.x, dtype=float)
        py_arr = np.asarray(dist.y, dtype=float)

        max_field = max(abs(f) for f in lens.fields) if lens.fields else 0.0
        if max_field <= 0.0:
            axis_values = [0.0]
        else:
            axis_values = [float(v) for v in np.linspace(0.0, max_field, spec.points)]

        for li in lines:
            system = optic(lens, li)
            stack_cache: dict = {}
            rows = []
            for angle in axis_values:
                hy = float(normalized_field(system, angle)) if max_field > 0.0 else 0.0
                batch = _trace_polarization_batch(
                    system, lens, li, 0.0, hy, px_arr, py_arr, s_in,
                    frames=frames, mapping=mapping, stack_cache=stack_cache,
                )
                valid = [b for b in batch if b is not None]
                if valid:
                    t_unpol = float(np.mean([b["unpolarized_transmittance"] for b in valid]))
                    t_x = float(np.mean([b["tx"] for b in valid]))
                    t_y = float(np.mean([b["ty"] for b in valid]))
                    t_in = float(np.mean([b["transmittance"] for b in valid]))
                    diatt = float(np.mean([b["diattenuation"] for b in valid]))
                    ret = float(np.mean([b["retardance_deg"] for b in valid]))
                else:
                    t_unpol = t_x = t_y = t_in = diatt = ret = None
                rows.append({
                    "coord": angle,
                    "arrived": len(valid),
                    "launched": len(px_arr),
                    "unpolarized": t_unpol,
                    "tx": t_x,
                    "ty": t_y,
                    "input": t_in,
                    "diattenuation": diatt,
                    "retardance_deg": ret,
                })
            valid_rows = [r for r in rows if r["unpolarized"] is not None]
            curves.append({
                "line": li,
                "wavelength_nm": lens.wavelengths[li],
                "rows": rows,
                "summary": {
                    "min_unpolarized": min((r["unpolarized"] for r in valid_rows), default=None),
                    "max_unpolarized": max((r["unpolarized"] for r in valid_rows), default=None),
                    "min_tx": min((r["tx"] for r in valid_rows), default=None),
                    "min_ty": min((r["ty"] for r in valid_rows), default=None),
                    "max_polarization_split": max((abs(r["tx"] - r["ty"]) for r in valid_rows), default=None),
                },
            })
        axis_label = "视场"
        axis_unit = "°" if lens.field_type == "angle" else "mm"
    else:
        axis_values = [float(v) for v in np.linspace(-1.0, 1.0, spec.points)]
        zeros = np.zeros(len(axis_values), dtype=float)
        coords_arr = np.asarray(axis_values, dtype=float)
        px_arr = coords_arr if spec.axis == "px" else zeros
        py_arr = coords_arr if spec.axis == "py" else zeros

        for li in lines:
            system = optic(lens, li)
            hx, hy = system.fields.get_field_coords()[lens.fields.index(spec.field_deg)]
            stack_cache = {}
            batch = _trace_polarization_batch(
                system, lens, li, float(hx), float(hy), px_arr, py_arr, s_in,
                frames=frames, mapping=mapping, stack_cache=stack_cache,
            )
            rows = []
            for coord, b in zip(axis_values, batch, strict=True):
                rows.append({
                    "coord": coord,
                    "arrived": 1 if b is not None else 0,
                    "launched": 1,
                    "unpolarized": b["unpolarized_transmittance"] if b else None,
                    "tx": b["tx"] if b else None,
                    "ty": b["ty"] if b else None,
                    "input": b["transmittance"] if b else None,
                    "diattenuation": b["diattenuation"] if b else None,
                    "retardance_deg": b["retardance_deg"] if b else None,
                })
            valid_rows = [r for r in rows if r["unpolarized"] is not None]
            curves.append({
                "line": li,
                "wavelength_nm": lens.wavelengths[li],
                "rows": rows,
                "summary": {
                    "min_unpolarized": min((r["unpolarized"] for r in valid_rows), default=None),
                    "max_unpolarized": max((r["unpolarized"] for r in valid_rows), default=None),
                    "min_tx": min((r["tx"] for r in valid_rows), default=None),
                    "min_ty": min((r["ty"] for r in valid_rows), default=None),
                    "max_polarization_split": max((abs(r["tx"] - r["ty"]) for r in valid_rows), default=None),
                },
            })
        axis_label = "光瞳 Px" if spec.axis == "px" else "光瞳 Py"
        axis_unit = ""

    return {
        "axis": spec.axis,
        "axis_label": axis_label,
        "axis_unit": axis_unit,
        "field_deg": spec.field_deg if spec.axis != "field" else None,
        "points": len(axis_values),
        "rings": spec.rings if spec.axis == "field" else None,
        "input_state": spec.input_state,
        "input_jones": {
            "jx": jones_tuple[0],
            "jy": jones_tuple[1],
            "x_phase_deg": jones_tuple[2],
            "y_phase_deg": jones_tuple[3],
        },
        "curves": curves,
    }
