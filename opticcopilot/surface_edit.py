"""面序约定：新面位置记录原面号，0 为新建面。间隔按相邻两面识别。"""

from pydantic import Field

from .assembly import glass_surfaces
from .design import (ELEMENT_DECENTER_TILT_PARAMS, Optimization, Tolerance, manufacturing_lens,
                     tolerance_inputs)
from .model import Lens, Model, Surface
from .requirements import RequirementsRecord
from .reverse_elements import ReverseRange, reversed_plan
from .zoom import ZoomSettings, ZoomSweep, prepare_path


class EditContext(Model):
    optimize: Optimization | None = None
    tolerance: Tolerance | None = None
    zoom: ZoomSettings | None = None
    requirements: RequirementsRecord | None = None


class SurfaceEdit(Model):
    lens: Lens
    order: list[int]
    surfaces: list[Surface]
    reverse: ReverseRange | None = None
    context: EditContext = Field(default_factory=EditContext)
    assignments: dict[str, int] = Field(default_factory=dict)


# 这些参数指向两面之间的介质或尺寸，不能只按其前面号迁移。
SPACES = {"gap", "GAP", "EDGE", "MINGAP", "MINTH", "MINEDGE", "SPACER", "BOREGAP",
          "edge_thickness", "min_gap", "min_thickness", "min_rim", "spacer_capacity",
          "bore_gap", "index_nd", "abbe_vd_pct", "glass", "blank"}


def insertion_order(count, after, added, removed=0):
    return [*range(1, after+1), *([0]*added), *range(after+removed+1, count+1)]


class SurfaceMap:
    def __init__(self, lens, order, spaces=None):
        self.order = order
        self.original = lens
        self.n = len(lens.surfaces)
        ids = [s for s in order if s]
        if len(set(ids)) != len(ids) or any(not 1 <= i <= self.n for i in ids):
            raise ValueError("原面号越界或重复。新增面请用 0 标记。")
        self.faces = {old: new for new, old in enumerate(order, 1) if old}
        self.faces[self.n + 1] = len(order) + 1
        self.spaces = {i: j for i, j in self.faces.items() if self.faces.get(i+1) == j+1}
        if spaces is not None:  # Optiland 翻转返回的内部介质位置，外部气隙不动。
            self.spaces = {old: new for new, old in enumerate(spaces, 1) if old}

    def rebuild(self, surfaces):
        if len(self.order) != len(surfaces):
            raise ValueError("面序和新镜头的面数不一致。")

        def face(i):
            if i not in self.faces:
                raise ValueError(f"S{i} 仍被求解或坐标返回引用，请先调整引用。")
            return self.faces[i]

        rules = []
        for rule in self.original.solves:
            row = rule.model_dump()
            i = rule.surface
            if rule.kind in ("paraxial_focus", "ray_height"):
                row["surface"] = len(surfaces)
            else:
                for key in ("surface", "source", "start", "end"):
                    if key in row:
                        row[key] = face(row[key])
                if rule.kind == "edge" and i not in self.spaces:
                    raise ValueError(f"S{i} 的边厚求解需要保留原相邻面 S{i+1}。")
                if rule.kind == "power" and rule.scope == "element" and i-1 not in self.spaces:
                    raise ValueError(f"S{i} 的双面光焦度求解需要保留原前面 S{i-1}。")
                if rule.kind == "pickup" and (
                    (rule.parameter == "gap" and i not in self.spaces)
                    or ((rule.source_parameter or rule.parameter) == "gap" and rule.source not in self.spaces)
                ):
                    raise ValueError(f"S{i} 的间隔拾取涉及已改变的相邻面，请先调整求解。")
            rules.append(row)

        rows = [s.model_dump() for s in surfaces]
        for old, row in zip(self.order, rows, strict=True):
            if old and row["return_surface"]:
                row["return_surface"] = face(row["return_surface"])
        return Lens.model_validate(dict(self.original.model_dump(), surfaces=rows, solves=rules))

    def migrate(self, lens, context, assignments, *, reverse=None):
        """一次列出所有失去唯一对应关系的引用，未解决前不产出部分方案。"""
        conflicts, moved = [], []
        data = context.model_dump(exclude_none=True)
        if reverse and context.optimize:
            data["optimize"] = reversed_plan(context.optimize, reverse).model_dump(exclude_none=True)
        count = len(self.order)
        glass = set(glass_surfaces(lens)) if not lens.has_mirrors else set()

        def resolve(path, old, new, kind, allowed):
            if new is None:
                new = assignments.get(path)
                if new not in allowed:
                    conflicts.append(dict(path=path, original=old, kind=kind, choices=list(allowed)))
                    return old
            if old != new or path in assignments:
                moved.append(dict(path=path, original=old, surface=new, kind=kind))
            return new

        def move(row, path, kind=None):
            if not row or row.get("surface") is None:
                return
            old = row["surface"]
            kind = kind or row.get("parameter") or row.get("metric")
            if kind in SPACES:
                new = self.spaces.get(old)
                options = range(1, count+1)
                if kind in ("MINTH", "MINEDGE", "BOREGAP", "min_thickness", "min_rim", "bore_gap",
                            "glass", "blank", "index_nd", "abbe_vd_pct"):
                    options = sorted(glass)
                    if new not in glass:
                        new = None
                elif kind in ("SPACER", "spacer_capacity"):
                    options = [j for j in range(2, count) if j-1 in glass and j not in glass and j+1 in glass]
                    if new not in options:
                        new = None
            else:
                new = self.faces.get(old) if old <= self.n else None
                options = range(1, count+1)
            row["surface"] = resolve(path, old, new, kind, options)

        def group(row, path, key, first, last):
            members = [self.faces.get(i) for i in range(first, last+1)]
            start = members[0]
            same = start is not None and members == list(range(start, start+len(members)))
            if reverse and None not in members:
                start = min(members)
                same = max(members)-start == last-first
            row["surface"] = resolve(path+".first", first, start if same else None, "镜组首面", range(1, count+1))
            row[key] = resolve(path+".last", last, start+last-first if same else None, "镜组末面", range(1, count+1))

        def rows(items, path):
            for i, row in enumerate(items, 1):
                move(row, f"{path}[{i}]")

        for key in ("optimize", "tolerance"):
            plan = data.get(key)
            if plan is None or (key == "optimize" and reverse):
                continue
            rows(plan.get("variables", []), key+".variables")
            stages = plan.get("stages", {})
            for field, kind in (("glass_surfaces", "glass"), ("asphere_surfaces", "asphere")):
                for i, number in enumerate(stages.get(field, [])):
                    row = dict(surface=number)
                    move(row, f"{key}.stages.{field}[{i+1}]", kind)
                    stages[field][i] = row["surface"]
            limits = plan["limits"]
            rows(limits["operands"], key+".operands")
            for cfg in limits["configurations"]:
                for i, row in enumerate(cfg["offsets"], 1):
                    path = f"{key}.{cfg['name']}.offsets[{i}]"
                    if "group_end" in row:
                        group(row, path, "group_end", row["surface"], row["group_end"])
                    else:
                        move(row, path)
        if tol := data.get("tolerance"):
            for i, row in enumerate(tol["deviations"]):
                path = f"tolerance.deviations[{i+1}]"
                if row["parameter"] in ELEMENT_DECENTER_TILT_PARAMS:
                    dev = context.tolerance.deviations[i]
                    group(row, path, "end_surface", *dev.element_range(self.original))
                else:
                    move(row, path)
            move(tol.get("compensator"), "tolerance.compensator")
            rows(tol["compensators"], "tolerance.compensators")
        if zoom := data.get("zoom"):
            for i, blank in enumerate(zoom["blanks"], 1):
                move(blank, f"zoom.blanks[{i}]", "blank")
        if record := data.get("requirements"):
            for field in ("requirements", "variables"):
                rows(record["draft"][field], "draft."+field)

        result = dict(surface_order=self.order, space_order=[0]*count, moved=moved, conflicts=conflicts)
        for old, new in self.spaces.items():
            result["space_order"][new-1] = old
        if not conflicts:
            updated = EditContext.model_validate(data)
            validate_context(lens, updated)
            result["context"] = updated.model_dump(exclude_none=True)
        return result


def validate_context(lens, state):
    if plan := state.optimize:
        plan.limits.check_configurations(lens)
        plan.check_variables(lens)
        if plan.stages:
            for number in plan.stages.glass_surfaces:
                if number not in glass_surfaces(lens):
                    raise ValueError(f"S{number} 不是分阶段换材的玻璃前面。")
            for number in plan.stages.asphere_surfaces:
                if number > len(lens.surfaces) or lens.surfaces[number-1].is_coordinate_break:
                    raise ValueError(f"S{number} 不能作为分阶段非球面。")
    if state.tolerance:
        tolerance_inputs(manufacturing_lens(lens), state.tolerance)
    if state.zoom:
        if not state.optimize:
            raise ValueError("变焦行程需要已有优化方案中的多重结构。")
        prepare_path(lens, ZoomSweep(**state.zoom.model_dump(), limits=state.optimize.limits))


def edit_order(spec: SurfaceEdit):
    if group := spec.reverse:
        # 翻转预览已由 Optiland 逐面核过。内部间隔属于反序后另一侧的面。
        spaces = list(range(1, len(spec.lens.surfaces)+1))
        a, b = group.first-1, group.last
        if not a+1 < b <= len(spaces) or spec.order != spaces[:a]+spaces[a:b][::-1]+spaces[b:]:
            raise ValueError("翻转范围与新面序不符。")
        spaces[a:b-1] = reversed(spaces[a:b-1])
        mapping = SurfaceMap(spec.lens, spec.order, spaces)
        lens = Lens.model_validate(dict(spec.lens.model_dump(), surfaces=spec.surfaces))
    else:
        mapping = SurfaceMap(spec.lens, spec.order)
        lens = mapping.rebuild(spec.surfaces)
    return dict(design=lens.model_dump(), **mapping.migrate(lens, spec.context, spec.assignments, reverse=group))
