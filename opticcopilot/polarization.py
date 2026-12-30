"""逐面三维偏振光线追迹：复用 Optiland 膜层传输矩阵，计算 s/p 振幅相位、3D P 矩阵、Jones、Mueller 与 Stokes 演化。"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from pydantic import Field

from .aberrations import SingleRay, single_ray
from .imaging import coating_for
from .model import Lens, Model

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


class PolarizationRay(Model):
    line: int = Field(default=0, ge=0)
    field_deg: float = 0.0
    px: float = Field(default=0.0, ge=-1, le=1)
    py: float = Field(default=0.0, ge=-1, le=1)
    input_state: PolarizationInput = Field(
        default="H",
        description="入射偏振态：unpolarized、H、V、L45、L-45、RCP、LCP 或 custom（使用 jx/jy/x_phase_deg/y_phase_deg）",
    )
    jx: float = Field(default=1.0, description="custom 入射 Jones 振幅 Jx（对齐 Zemax Jx）")
    jy: float = Field(default=0.0, description="custom 入射 Jones 振幅 Jy（对齐 Zemax Jy）")
    x_phase_deg: float = Field(default=0.0, description="custom 入射 Ex 相位 °（对齐 Zemax X-Phase）")
    y_phase_deg: float = Field(default=0.0, description="custom 入射 Ey 相位 °（对齐 Zemax Y-Phase）")


def resolve_input_state(spec: PolarizationRay) -> tuple[np.ndarray, np.ndarray | None, tuple[float, float, float, float]]:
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


def _surface_coefficients(lens: Lens, line: int, surf_idx: int, incidence_deg: float):
    """返回界面能量归一化复振幅 (a_s, a_p) 及原始 (t_s, t_p, T_s, T_p, R_s, R_p, A_s, A_p)。"""
    surface = lens.surfaces[surf_idx]
    if surface.is_mirror:
        # 理想反射面：s 分量反相 π，p 分量同相，无损耗。
        return (-1.0 + 0.0j, 1.0 + 0.0j, -1.0 + 0.0j, 1.0 + 0.0j, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0)
    if surface.coating == "ideal":
        return (1.0 + 0.0j, 1.0 + 0.0j, 1.0 + 0.0j, 1.0 + 0.0j, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)
    stack = coating_for(lens, line, surf_idx).stack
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
    # 按功率透射率归一化复振幅，使 Jones -> Mueller 满足 S0_out / S0_in = T。
    a_s = math.sqrt(Ts) * (ts / abs(ts)) if abs(ts) > 1e-15 else 0.0j
    a_p = math.sqrt(Tp) * (tp / abs(tp)) if abs(tp) > 1e-15 else 0.0j
    return (a_s, a_p, ts, tp, Ts, Tp, Rs, Rp, As, Ap)


def polarization_ray_trace(lens: Lens, spec: PolarizationRay) -> dict:
    """沿单条实光线逐面计算 s/p 振幅相位、二向衰减、相位延迟、Stokes 与 Mueller 矩阵。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")
    if spec.px**2 + spec.py**2 > 1.0 + 1e-12:
        raise ValueError("光瞳坐标超出单位圆。")

    s_in, e_in, jones_tuple = resolve_input_state(spec)
    ray = single_ray(lens, SingleRay(line=spec.line, field_deg=spec.field_deg, px=spec.px, py=spec.py))

    p_total = np.eye(3, dtype=complex)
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

        p_total = p_surf @ p_total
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
        jones_final = np.vstack((x_out, y_out)) @ p_total @ np.column_stack((x_in, y_in))
        mueller_final = jones_to_mueller(jones_final)
        stokes_final = mueller_final @ s_in
        s0 = float(stokes_final[0])
        dop_final = float(math.sqrt(stokes_final[1] ** 2 + stokes_final[2] ** 2 + stokes_final[3] ** 2) / s0) if s0 > 1e-15 else 0.0
        # 总体二向衰减 D = sqrt(M01^2 + M02^2 + M03^2) / M00（Chipman Eq. 14.35）
        m00 = float(mueller_final[0, 0])
        total_diatt = float(math.sqrt(mueller_final[0, 1] ** 2 + mueller_final[0, 2] ** 2 + mueller_final[0, 3] ** 2) / m00) if m00 > 1e-15 else 0.0
        # SVD 分解提取总相位延迟（单位度）
        u, _, vh = np.linalg.svd(jones_final)
        u_ret = u @ vh
        eig = np.linalg.eigvals(u_ret)
        total_ret_deg = float(abs(math.degrees(math.atan2((eig[0] * eig[1].conjugate()).imag, (eig[0] * eig[1].conjugate()).real))))
        summary_out = {
            "transmittance": s0 / float(s_in[0]) if s_in[0] > 0 else 0.0,
            "unpolarized_transmittance": m00,
            "final_stokes": [float(v) for v in stokes_final],
            "final_dop": min(1.0, dop_final),
            "total_diattenuation": min(1.0, total_diatt),
            "total_retardance_deg": total_ret_deg,
            "jones_2x2": {
                "real": [[float(v.real) for v in r] for r in jones_final],
                "imag": [[float(v.imag) for v in r] for r in jones_final],
            },
            "mueller_4x4": [[float(v) for v in r] for r in mueller_final],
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
