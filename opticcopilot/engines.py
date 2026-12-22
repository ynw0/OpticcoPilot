"""OS Optics 项目、光学处方检索和独立近轴校核。"""

import json
from importlib.resources import files

import numpy as np

from .imaging import optic
from .model import Lens, first_order


def os_project(lens: Lens, line: int = 0):
    """每条谱线生成独立的单色处方。折射率用该波长下的绝对值。"""
    from os_optics.prescription import import_prescription, merge_into_project

    wave = lens.wavelengths[line]
    low, high = wave - 0.5, wave + 0.5
    rows = [
        "#! pressure_pa = 0",
        f"#! wavelength_min_nm = {low}",
        f"#! wavelength_max_nm = {high}",
        "surface,radius,thickness,material,semi_diameter,stop,conic",
    ]
    glasses = ["[materials]", "name,kind,index,min_nm,max_nm"]
    for i, s in enumerate(lens.surfaces, 1):
        material = ""
        if s.index(line) != 1:
            material = f"M{i}"
            glasses.append(f"{material},CONSTANT_INDEX,{s.index(line)},{low},{high}")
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
        o = optic(lens, line)
        ol = {
            "efl_mm": float(o.paraxial.f2()),
            "bfl_mm": float(o.paraxial.F2() + lens.surfaces[-1].gap),
        }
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


def cases():
    root = files("os_optics_kit") / "_data"
    return [
        r
        for r in json.loads((root / "cases.json").read_text("utf8"))["cases"]
        if r["catalog"] is None
    ]


def load_source(key: str):
    if key.startswith("lens-"):
        from os_optics_lens.store import Index

        with Index.open() as index:
            return json.loads(index.project_bytes(index.get_record(key)["record_pk"]))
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
