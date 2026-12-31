"""OS Optics 项目、镜头数据检索和独立近轴校核。"""

import json
from importlib.resources import files

import numpy as np

from .imaging import optic
from .model import Lens, first_order, require_coaxial, require_transmissive


def os_project(lens: Lens, line: int = 0):
    """每条谱线生成独立的单色镜头数据。折射率用该波长下的绝对值。"""
    from os_optics.prescription import import_prescription, merge_into_project

    require_coaxial(lens, "OS Optics 同轴转换与复算")
    require_transmissive(lens, "OS Optics 转换与复算")
    if lens.agf_absorption:
        raise ValueError("当前 OS Optics 转换不支持 AGF 体吸收。")
    if lens.polarization != "ignore":
        raise ValueError("当前 OS Optics 镜头数据转换不支持偏振与镀膜。")
    if lens.object_distance_mm is not None:
        raise ValueError("当前 OS Optics 转换尚未支持有限物距。")
    for i, surface in enumerate(lens.surfaces, 1):
        if surface.apertures:
            raise ValueError(f"第 {i} 面设置了孔径或遮光，OS Optics 当前的圆形半口径转换无法保留。")
        if surface.is_q or any(surface.asphere):
            raise ValueError(f"第 {i} 面有高阶非球面项，当前 OS Optics 转换不支持。")
    wave = lens.wavelengths[line]
    low, high = wave - 0.5, wave + 0.5
    rows = [
        "#! pressure_pa = 0",
        f"#! wavelength_min_nm = {low}",
        f"#! wavelength_max_nm = {high}",
        "surface,radius,thickness,material,semi_diameter,stop,conic",
    ]
    glasses = ["[materials]", "name,kind,index,min_nm,max_nm,absorption_per_mm"]
    for i, s in enumerate(lens.surfaces, 1):
        material = ""
        if s.index(line) != 1:
            material = f"M{i}"
            glasses.append(f"{material},CONSTANT_INDEX,{s.index(line)},{low},{high},0")
        rows.append(
            f"{i},{s.radius or 'inf'},{s.gap},{material},{s.clear},{int(s.stop)},{s.conic}"
        )
    data = import_prescription(
        "\n".join(rows + glasses), glass_source="inline", unknown_glass="refuse"
    )
    return merge_into_project(
        {
            "schema": "opensci.project",
            "project_schema_version": "2.0",
            "design_intent": "OPTICAL_SYSTEM",
            "components": [],
            "observations": [],
            "targets": [],
        },
        data,
    ).payload()


def optiland_first_order(lens: Lens, line: int):
    """Optiland 的 F2 相对像面，工作台后焦距相对最后一个光学面。"""
    o = optic(lens, line)
    return {
        "efl_mm": float(o.paraxial.f2()),
        "bfl_mm": float(o.paraxial.F2() + lens.surfaces[-1].gap),
    }


def compare(lens: Lens):
    from os_optics.local import EvaluationSession

    engine = EvaluationSession()
    checks = []
    for line, wave in enumerate(lens.wavelengths):
        p = os_project(lens, line)
        local = first_order(lens, line)
        os = engine.paraxial_analysis(
            p, {"components": ["prescription"], "wavelength_nm": wave}
        )["system"]
        ol = optiland_first_order(lens, line)
        for key, value in ol.items():
            values = {"matrix": local[key], "os_optics": os[key], "optiland": value}
            if not all(v is not None and np.isfinite(v) for v in values.values()):
                raise ValueError(f"{wave} nm 的 {key} 无法比较。")
            checks.append(
                {
                    "wavelength_nm": wave,
                    "metric": key,
                    "values": values,
                    "spread_mm": max(values.values()) - min(values.values()),
                }
            )
    return checks


def search_lenses(efl_mm: float, limit=5):
    from os_optics_lens.query import search
    from os_optics_lens.store import Index

    with Index.open() as index:
        data = search(
            index,
            {
                "mode": "starting_point",
                "targets": [
                    {
                        "fact": "first_order.effective_focal_length_mm",
                        "target": efl_mm,
                        "relative_tolerance": 0.05,
                    }
                ],
                "limit": limit,
            },
        )
    return {
        "snapshot": data["snapshot"],
        "candidates": [
            {
                k: r[k]
                for k in (
                    "record_id",
                    "title",
                    "configuration_id",
                    "revision",
                    "shortfalls",
                )
            }
            for r in data["result"]["candidates"]
        ],
    }


def inspect_lens(record_id: str, configuration_id: str | None, prescription: str):
    """读取原生镜头数据及来源，保留材料和配置的原始表示。"""
    from os_optics_lens.errors import LensError
    from os_optics_lens.query import inspect
    from os_optics_lens.store import Index

    try:
        with Index.open() as index:
            data = inspect(
                index,
                record_id,
                configuration=configuration_id,
                prescription=prescription,
                provenance=True,
                max_output_bytes=262144,
            )["result"]
    except LensError as exc:
        raise ValueError(str(exc)) from exc
    return {
        key: data[key]
        for key in (
            "record_id",
            "revision",
            "title",
            "design",
            "configuration",
            "prescription",
            "provenance",
        )
    }


def cases():
    root = files("os_optics_kit") / "_data"
    return [
        r
        for r in json.loads((root / "cases.json").read_text("utf8"))["cases"]
        if r["catalog"] is None
    ]


def load_source(key: str):
    if key.startswith("lens-"):
        from os_optics_lens.errors import LensError
        from os_optics_lens.store import Index

        try:
            with Index.open() as index:
                return json.loads(
                    index.project_bytes(index.get_record(key)["record_pk"])
                )
        except LensError as exc:
            raise ValueError(str(exc)) from exc
    for case in cases():
        if case["name"] == key:
            return json.loads(
                (
                    files("os_optics_kit") / "_data" / case["path"] / "project.json"
                ).read_text("utf8")
            )
    raise ValueError("没有找到指定的离线案例。")


def native_analysis(
    project, configuration_id=None, monitor=None, analysis="power", settings=None
):
    from os_optics.local import EvaluationSession

    e = EvaluationSession().evaluate(
        project, outputs=("complete",), configuration_id=configuration_id
    )
    results = e.results()
    monitors = [p["observation_id"] for p in project["observations"]]
    out = {
        "status": e.status,
        "requirements": e.requirements(),
        "power": results.power_budget(),
        "monitors": monitors,
        "engine_input_hash": e.engine_input_hash,
    }
    if analysis != "power":
        if monitor not in monitors:
            raise ValueError(f"可用观测面为 {monitors}")
        fn = {"imaging": results.imaging, "ghosts": results.ghosts}[analysis]
        out["analysis"] = fn(monitor, settings).model_dump(mode="json", by_alias=True)
    return out


def ghosts(
    lens: Lens, line: int, waist_mm: float, power_w: float, order: int, detail: bool
):
    """轴上高斯光束，束腰位于第一面前 25 mm，未镀膜、无体吸收。"""
    if line >= len(lens.wavelengths):
        raise ValueError("谱线序号超出当前设计。")
    p = os_project(lens, line)
    p["components"].append(
        {
            "custom_part": {"custom_part_key": "beam", "description": "Gaussian beam"},
            "instance_id": "beam",
            "nominal_pose": {
                "position_mm": [0, 0, -25],
                "quaternion_wxyz": [1, 0, 0, 0],
            },
            "optical_role": "source",
            "retained_dofs": [],
            "selected_parameters": [],
            "source_model": {
                "model_kind": "GAUSSIAN_BEAM",
                "m2": 1,
                "polarization": {"kind": "UNPOLARIZED"},
                "power_w": power_w,
                "waist_position_mm": 0,
                "waist_radius_mm": waist_mm,
                "wavelength_nm": lens.wavelengths[line],
            },
        }
    )
    p["observations"] = [
        {
            "observation_id": "sensor",
            "absorbing": True,
            "medium": "air",
            "pose": {
                "position_mm": [0, 0, sum(s.gap for s in lens.surfaces)],
                "quaternion_wxyz": [1, 0, 0, 0],
            },
        }
    ]
    data = native_analysis(
        p,
        monitor="sensor",
        analysis="ghosts",
        settings={"max_listed": 4096, "max_bounce_order": order},
    )
    a = data["analysis"]
    quantities = {q["quantity_id"]: q for q in a["quantities"]}
    grouped = {}
    for row in a["arrays"].get("beam#0.ghosts", []):
        if not row["reaches_image_plane"]:
            continue
        q = next(
            (quantities[k] for k in row["quantities"] if k.endswith(".relative_power")),
            None,
        )
        known = q and q["state"] in ("KNOWN", "KNOWN_ZERO")
        # 非偏振光被分为两个互不相干的分量，它们的功率均以总主光束为基准。
        key = tuple(row["bounce_surfaces"])
        path = grouped.setdefault(
            key, {"surfaces": list(key), "components": [], "relative_to_primary": 0.0}
        )
        path["components"].append(
            {"path_id": row["path_id"], "state": q["state"] if q else "UNAVAILABLE"}
        )
        if not known:
            path["relative_to_primary"] = None
        elif path["relative_to_primary"] is not None:
            path["relative_to_primary"] += q["value"]
    paths = sorted(
        grouped.values(), key=lambda path: -(path["relative_to_primary"] or 0)
    )
    coverage = a["arrays"].get("beam#0.completeness")
    if coverage and coverage["listed"] < coverage["enumerated_ghost_paths"]:
        for path in paths:
            if len(path["components"]) < 2:
                path["relative_to_primary"] = None
    result = {
        "wavelength_nm": lens.wavelengths[line],
        "complete": a["execution"]["complete"],
        "coverage": coverage,
        "paths": paths if detail else paths[:12],
        "image_path_count": len(paths),
        "issues": a["issues"],
        "assumptions": "轴上非偏振高斯光束，束腰在首面前 25 mm，理想无吸收材料，裸表面，按指定反射阶数计算。",
    }
    if detail:
        result["native"] = data
    return result
