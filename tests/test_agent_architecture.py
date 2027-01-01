"""全面回归测试：进程隔离计算池、多协议模型客户端、工具分层按需加载与并行光学子 Agent。"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot import (
    agent,
    api,
    catalogs,
    compute_pool,
    design,
    jobs,
    llm_client,
    modeling,
    subagents,
    toolsets,
)
from opticcopilot.candidate_study import CandidateStudy, candidate_study
from opticcopilot.design import Limits, Optimization, Substitution, Variable, substitute
from opticcopilot.model import Lens
from opticcopilot.tools import TOOLS

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _singlet_lens() -> Lens:
    return Lens.model_validate_json((EXAMPLES / "singlet.json").read_text("utf8"))


def test_finite_focus_and_singular_focus():
    # 物距 100 mm，首面折射力 (1.5-1)/50=0.01/mm，玻璃内平行，第二面后 100 mm 成像。
    lens = Lens.model_validate(dict(_singlet_lens().model_dump(), object_distance_mm=100))
    focus = modeling.QuickFocus(mode="paraxial", rings=4)
    result = modeling.quick_focus(lens, focus)
    assert result["new_gap_mm"] == pytest.approx(100, abs=1e-6)
    assert "improved" not in result
    focused = Lens.model_validate(result["candidate"])
    assert not modeling.quick_focus(focused, focus)["rms_improved"]
    assert lens.surfaces[-1].gap == 49
    # 物在无穷远，平行平板没有有限的近轴像面。
    flat = _singlet_lens().model_dump()
    for face in flat["surfaces"]:
        face["radius"] = None
    with pytest.raises(ValueError, match="斜率"):
        modeling.quick_focus(Lens.model_validate(flat), focus)


@pytest.mark.parametrize("progressive", [True, False])
def test_agent_focus_retains_spectrum_constraints_and_exact_prompt(monkeypatch, progressive):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = Lens.model_validate(dict(_singlet_lens().model_dump(), wavelengths=[486.1, 587.6, 656.3]))
    plan = Optimization(variables=[Variable(surface=2, parameter="gap", lower=40, upper=60)],
                        limits=Limits(max_rms_um=100, configurations=[{"name": "小孔径", "aperture": 6}]))
    options = agent.AssistantSettings(endpoint="https://model.test/v1", model="optics", stream=False,
                                      progressive_tools=progressive, disabled_tools={"spawn_subagents"})
    task = "近轴调焦两次再复核现有方案"
    preview = api.agent_context(api.Task(task=task, lens=lens, settings=options, line=1, working_plan=plan))
    assert ("load_toolset" in preview["system"]) == progressive
    assert "spawn_subagents" not in preview["system"]
    calls = [("load_toolset", {"packs": ["modeling"]})] if progressive else []
    calls += [("quick_focus", {"mode": "paraxial"})] * 2 + [("merit", {})]

    def reply(request):
        body = json.loads(request.content)
        replies = [m for m in body["messages"] if m["role"] == "tool"]
        if not replies:
            assert body["messages"][0]["content"] == preview["system"]
            assert [t["function"]["name"] for t in body["tools"]] == [t["name"] for t in preview["tools"]]
        else:
            payload = json.loads(replies[-1]["content"])
            assert payload["record_number"] == len(replies)
            assert "input_revision" in payload and "output_revision" in payload
            assert "error" not in payload
        message = {"role": "assistant", "content": ""}
        if len(replies) < len(calls):
            name, args = calls[len(replies)]
            message["tool_calls"] = [{"id": str(len(replies)), "type": "function",
                                      "function": {"name": name, "arguments": json.dumps(args)}}]
        else:
            message["content"] = "已复核"
        return httpx.Response(200, json={"choices": [{"message": message}]})

    result = agent.run_agent(lens, task, line=1, working_plan=plan, interactive=True,
                             settings=options, transport=httpx.MockTransport(reply))
    first, repeated, merit = result["actions"][-3:]
    assert json.loads(first["arguments"])["line"] == result["candidate_line"] == 1
    assert first["result"]["adopted"] and not repeated["result"]["adopted"]
    assert repeated["output_revision"] == merit["input_revision"] == 1
    assert result["candidate_plan"] == plan.model_dump(mode="json")
    assert [c["name"] for c in merit["result"]["configurations"]] == ["基准", "小孔径"]
    assert merit["result"]["requirements"]["max_rms_um"] == 100


def test_surface_reordering_does_not_reuse_old_operand_numbers():
    lens = _singlet_lens()
    plan = Optimization(limits=Limits(operands=[{"metric": "GAP", "surface": 1, "target": 5}]))
    args = {"action": "move_stop", "insert_stop_after": 0}
    result = modeling.edit_surface_ops(lens, modeling.EditSurfaceOps(**args))
    candidate = Lens.model_validate(result["candidate"])
    assert len(candidate.surfaces) == 3
    assert "improved" not in result
    assert agent._candidate_plan("edit_surface_ops", args, result, plan, lens, candidate) is None
    assert "面号" in result["plan_issue"]


def test_substitution_inherits_hard_limits_with_and_without_search(monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()
    active = Optimization(variables=[Variable(surface=2, parameter="gap", lower=40, upper=60)],
                          limits=Limits(efl_mm=100, efl_tolerance_mm=1, verification_rings=8),
                          method="hammer", starts=3, max_evaluations=6)
    args = {"surface": 1, "materials": ["schott:N-BK7"]}
    for changes in ({}, {"optimization": {"method": "dls"}}):
        request = Substitution.model_validate(agent._substitution_args({**args, **changes}, active, None))
        assert request.limits == active.limits
        if changes:
            assert request.optimization.variables == active.variables
            assert request.optimization.starts == 1 and request.optimization.max_evaluations == 6
        else:
            assert request.optimization is None
        result = substitute(lens, request)
        # 移动像面不能把这片约 50 mm 的双凸透镜变为 100 mm。
        assert result["samples"][0]["state"] == "optical_fail"
        assert "candidate" not in result
    assert active.starts == 3 and active.method == "hammer"


def test_edit_flip_reverses_layers_and_maps_bounds_without_losing_image_solve():
    data = _singlet_lens().model_dump()
    data["polarization"] = "unpolarized"
    data["surfaces"][0].update(coating="film", layers=[
        {"n": 1.38, "thickness_nm": 95}, {"n": 2.05, "thickness_nm": 65},
    ])
    data["solves"] = [{"kind": "paraxial_focus", "surface": 2, "wavelength_nm": 546}]
    lens = Lens.model_validate(data)
    plan = Optimization(variables=[Variable(surface=1, parameter="radius", lower=40, upper=60)])
    args = dict(action="flip_element", first_surface=1, last_surface=2)
    result = modeling.edit_surface_ops(lens, modeling.EditSurfaceOps(**args))
    candidate = Lens.model_validate(result["candidate"])
    assert [row["original"] for row in result["mapping"]] == [2, 1]
    assert [x.thickness_nm for x in candidate.surfaces[1].layers] == [65, 95]
    assert candidate.surfaces[1].stop and candidate.solves == lens.solves
    mapped = agent._candidate_plan("edit_surface_ops", args, result, plan, lens, candidate)
    assert mapped.variables == [Variable(surface=2, parameter="radius", lower=-60, upper=-40)]
    assert plan.variables[0].surface == 1 and lens.surfaces[0].layers[0].thickness_nm == 95


def test_insert_split_delete_keep_physical_solve_references():
    lens = Lens.model_validate(dict(_singlet_lens().model_dump(), solves=[
        {"kind": "pickup", "surface": 2, "parameter": "clear", "source": 1},
        {"kind": "paraxial_focus", "surface": 2, "wavelength_nm": 546},
    ]))
    window = modeling.InsertElement(after_surface=0, kind="window", glass=1.5)
    inserted = Lens.model_validate(modeling.insert_element(lens, window)["candidate"])
    pickup, focus = inserted.solves
    assert (pickup.source, pickup.surface, focus.surface) == (3, 4, 4)
    delete = modeling.EditSurfaceOps(action="delete_element", first_surface=1, last_surface=2)
    restored = Lens.model_validate(modeling.edit_surface_ops(inserted, delete)["candidate"])
    assert restored.solves == lens.solves
    split = modeling.split_element(lens, modeling.SplitElement(first_surface=1))
    pickup, focus = Lens.model_validate(split["candidate"]).solves
    assert (pickup.source, pickup.surface, focus.surface) == (1, 4, 4)
    with pytest.raises(ValueError, match="S3"):
        modeling.edit_surface_ops(inserted, modeling.EditSurfaceOps(action="delete_element", first_surface=3))


def test_new_stop_moves_track_endpoint_and_rejects_broken_edge_solve():
    base = _singlet_lens().model_dump()
    stop = modeling.EditSurfaceOps(action="move_stop", insert_stop_after=2)
    lens = Lens.model_validate(dict(base, solves=[
        {"kind": "length", "surface": 2, "start": 1, "end": 3, "target_mm": 54},
    ]))
    result = Lens.model_validate(modeling.edit_surface_ops(lens, stop)["candidate"])
    assert result.solves[0].end == 4
    assert sum(s.gap for s in result.surfaces) == pytest.approx(54, abs=1e-10)
    edge = Lens.model_validate(dict(base, solves=[{"kind": "edge", "surface": 1, "target_mm": 3}]))
    with pytest.raises(ValueError, match="边厚"):
        modeling.split_element(edge, modeling.SplitElement(first_surface=1))


def test_subagent_common_conditions_and_mtf_monitor(monkeypatch):
    from opticcopilot.imaging import trace

    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()
    unjudged = subagents._verify_candidate(lens.model_dump(), lens, None, None, 6, None, lambda: None)
    assert unjudged["passed_hard_constraints"] is None
    base = Lens.model_validate(dict(lens.model_dump(), aperture_type="imageFNO", aperture_value=2.5))
    other = Lens.model_validate(dict(base.model_dump(), aperture_value=4, fields_x=[0, 2], field_weights=[1, 2]))
    mismatches = subagents._system_condition_mismatches(base, other)
    assert len(mismatches) == 3
    limits = Limits(frequency_lp_mm=10, min_mtf=0, configurations=[
        {"name": "离焦", "offsets": [{"surface": 2, "parameter": "gap", "delta": 2}],
         "frequency_lp_mm": 15, "min_mtf": 0},
    ])
    check = subagents._verify_candidate(lens.model_dump(), lens, limits, None, 6, 25, lambda: None)
    # 独立逐结构追迹 25 lp/mm，核对同次多频读取没有混入 10 或 15 lp/mm 的约束读数。
    expected = min((field["mtf"][axis]["value"], name) for name, variant in limits.check_configurations(lens)
                   for wave in trace(variant, rings=6, frequency=25) for field in wave["fields"] for axis in ("T", "S"))
    assert check["worst_mtf"] == pytest.approx(expected[0], abs=1e-10)
    assert check["worst_mtf_case"]["configuration"] == expected[1]
    assert check["worst_mtf_case"]["at_lp_mm"] == 25


def test_merit_read_record_preserves_last_operand_and_violation():
    settings = agent.AssistantSettings()
    assert (settings.max_output_tokens, settings.summary_limit) == (384000, 160000)
    limits = Limits(operands=[{"metric": "RMS", "relation": "<=", "target": i/1000, "hard": True}
                             for i in range(1, 81)])
    raw = design.summary(_singlet_lens(), limits)
    assert len(raw["violations"]) > 10
    actions = [dict(name="merit", input_revision=1, output_revision=1, result=raw)]
    parts = []
    offset = 0
    while offset is not None:
        spec = agent.ReadRecord(source="tool", number=1, offset=offset)
        page = agent._read_record(spec, [], settings, actions, {"merit"})
        parts.append(page["text"])
        offset = page["next_offset"]
    recovered = json.loads("".join(parts))
    assert len(parts) > 1
    assert recovered["operands"][-1]["number"] == 80
    assert recovered["violations"][-1] == raw["violations"][-1]


def _worker_probe_env(delay_s: float = 0.05) -> dict:
    """在子进程中返回 PID 与 BLAS 线程环境变量，用于验证真实进程隔离。"""
    import os as _os
    import time as _time

    if delay_s > 0:
        _time.sleep(delay_s)
    return {
        "pid": _os.getpid(),
        "OMP_NUM_THREADS": _os.environ.get("OMP_NUM_THREADS"),
        "OPENBLAS_NUM_THREADS": _os.environ.get("OPENBLAS_NUM_THREADS"),
        "MKL_NUM_THREADS": _os.environ.get("MKL_NUM_THREADS"),
        "NUMEXPR_NUM_THREADS": _os.environ.get("NUMEXPR_NUM_THREADS"),
    }


def _worker_cooperative_wait(steps: int = 100, step_s: float = 0.05) -> dict:
    """配合协作取消信号循环检查，验证取消时工作进程保活不重建。"""
    import os as _os
    import time as _time

    from opticcopilot import jobs as _jobs

    for i in range(steps):
        _jobs.check_cancelled()
        _jobs.progress("waiting", i + 1, steps)
        _time.sleep(step_s)
    return {"pid": _os.getpid(), "done": True}


def _worker_stuck_sleep(seconds: float = 10.0) -> dict:
    """模拟忽略协作取消的阻塞 C/SciPy 调用，用于测试超时硬杀单槽自愈。"""
    import os as _os
    import time as _time

    _time.sleep(seconds)
    return {"pid": _os.getpid()}


# =====================================================================
# 1. 进程隔离计算池（ComputePool）
# =====================================================================


def test_compute_pool_parallel_workers_thread_cap_and_optiland_equivalence(monkeypatch):
    monkeypatch.delenv("OPTICCOPILOT_INPROCESS", raising=False)
    pool = compute_pool.ComputePool(max_workers=3, preload_optiland=True)
    try:
        pool.warmup()
        stats = pool.stats()
        assert stats["mode"] == "process_pool"
        assert stats["max_workers"] == 3
        assert stats["alive_workers"] == 3
        assert len(set(stats["pids"])) == 3

        # 并发探测 3 个工作槽的 PID 与单线程 BLAS 限制
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = [
                ex.submit(pool.run_callable, f"{__name__}:_worker_probe_env", 0.15)
                for _ in range(3)
            ]
            probes = [f.result(timeout=30) for f in futs]

        pids = {p["pid"] for p in probes}
        assert len(pids) == 3
        assert os.getpid() not in pids
        for p in probes:
            assert p["OMP_NUM_THREADS"] == "1"
            assert p["OPENBLAS_NUM_THREADS"] == "1"
            assert p["MKL_NUM_THREADS"] == "1"
            assert p["NUMEXPR_NUM_THREADS"] == "1"

        # 真实 Optiland 并发优化与主进程直算逐位对照
        lens = _singlet_lens()
        opt_args = {
            "method": "dls",
            "variables": [
                {"surface": 1, "parameter": "radius", "lower": 20, "upper": 120},
                {"surface": 2, "parameter": "radius", "lower": -120, "upper": -20},
                {"surface": 2, "parameter": "gap", "lower": 25, "upper": 75},
            ],
            "limits": {"efl_mm": 50.0, "efl_tolerance_mm": 5.0, "verification_rings": 8},
            "search_rings": 6,
            "max_evaluations": 18,
            "starts": 1,
            "seed": 42,
        }
        direct = design.optimize(lens, Optimization.model_validate(opt_args))

        events: list[tuple[str, dict]] = []
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = [
                ex.submit(
                    pool.run_tool,
                    "optimize",
                    opt_args,
                    lens,
                    on_event=lambda ev, payload: events.append((ev, payload)),
                )
                for _ in range(3)
            ]
            results = [f.result(timeout=60) for f in futs]

        for res in results:
            assert res["improved"] == direct["improved"]
            assert abs(res["after"]["merit"] - direct["after"]["merit"]) < 1e-9
            assert abs(res["before"]["merit"] - direct["before"]["merit"]) < 1e-9
        # 验证 IPC 真实回传了进度与无损 lens_preview
        assert any(ev == "lens_preview" for ev, _ in events)
        assert any(ev == "progress" for ev, _ in events)
    finally:
        pool.shutdown(force=True)


def test_compute_pool_agf_catalog_revision_sync(tmp_path, monkeypatch):
    monkeypatch.delenv("OPTICCOPILOT_INPROCESS", raising=False)
    monkeypatch.setenv("OPTICCOPILOT_GLASSCAT_DIR", str(tmp_path))
    compute_pool._clear_worker_catalog_caches()
    pool = compute_pool.ComputePool(max_workers=2, preload_optiland=True)
    try:
        pool.warmup()
        # 预热两个槽确保已缓存旧目录
        with ThreadPoolExecutor(max_workers=2) as ex:
            for f in [
                ex.submit(pool.run_tool, "glasses", {"query": "N-BK7", "wavelengths": [587.5618]}, None)
                for _ in range(2)
            ]:
                f.result(timeout=30)

        rev_before = compute_pool.get_pool().catalog_revision
        agf_text = (
            b"CC Test dynamic AGF sync\n"
            b"NM SYNCTEST1 1 0 1.52345 58.12 0 0 0 0 0 0\n"
            b"ED 0 0 0 0\n"
            b"CD 1.03961212 0.231792344 1.01046945 0.00600069867 0.0200179144 103.560653\n"
            b"TD 0 0 0 0 0 0 20\n"
            b"LD 0.35 2.0\n"
        )
        imported = catalogs.import_agf("SYNCTEST.agf", agf_text)
        assert imported["status"] == "imported"
        rev_after = compute_pool.get_pool().catalog_revision
        assert rev_after == rev_before + 1
        # 手动构建的独立 pool 实例同步提升版本，模拟共享单例池收到版本递增
        pool.bump_catalog_revision()

        # 主进程参考折射率
        spec = "agf:SYNCTEST:SYNCTEST1"
        n_main = catalogs.indices(spec, [587.5618])[0]

        # 在子进程中用新材料做真实光学追迹，验证两个槽都自动刷新了缓存且折射率差 < 1e-12
        test_lens = Lens.model_validate({
            "name": "AGF同步测试",
            "epd": 10,
            "fields": [0],
            "wavelengths": [587.5618],
            "surfaces": [
                {"radius": 50, "gap": 5, "n": spec, "clear": 10, "stop": True},
                {"radius": -50, "gap": 45, "n": 1, "clear": 10},
            ],
        })
        for _ in range(3):
            out = pool.run_tool("glasses", {"query": "SYNCTEST1", "wavelengths": [587.5618]}, None)
            matches = [m for m in out["items"] if m["code"] == spec]
            assert matches
            assert abs(matches[0]["indices"][0] - n_main) < 1e-12
            traced = pool.run_tool("analyze", {"rings": 6}, test_lens)
            assert traced["lines"][0]["efl_mm"] > 0
    finally:
        pool.shutdown(force=True)
        compute_pool._clear_worker_catalog_caches()


def test_compute_pool_cooperative_cancel_and_hard_kill_self_heal(monkeypatch):
    monkeypatch.delenv("OPTICCOPILOT_INPROCESS", raising=False)
    pool = compute_pool.ComputePool(max_workers=2, preload_optiland=False)
    try:
        pool.warmup()
        # 预导入本测试模块，避免首次 import 耗时计入取消响应时间
        with ThreadPoolExecutor(max_workers=2) as ex:
            for f in [ex.submit(pool.run_callable, f"{__name__}:_worker_probe_env", 0.01) for _ in range(2)]:
                f.result(timeout=30)
        initial_pids = set(pool.stats()["pids"])
        assert len(initial_pids) == 2

        # 1) 协作取消：迅速退出且进程保持存活（PID 不变）
        cancel_flag = threading.Event()
        timer = threading.Timer(0.18, cancel_flag.set)
        timer.start()
        t0 = time.monotonic()
        with pytest.raises(CancelledError):
            pool.run_callable(
                f"{__name__}:_worker_cooperative_wait",
                200,
                0.04,
                cancel_check=lambda: (_ for _ in ()).throw(CancelledError()) if cancel_flag.is_set() else None,
            )
        timer.cancel()
        assert time.monotonic() - t0 < 1.5
        assert set(pool.stats()["pids"]) == initial_pids

        # 2) 超时硬杀：仅终止故障槽并自愈重建新 PID，其余槽不受影响
        t1 = time.monotonic()
        with pytest.raises(TimeoutError):
            pool.run_callable(
                f"{__name__}:_worker_stuck_sleep",
                15.0,
                timeout_s=0.25,
                cancel_grace_s=0.15,
            )
        assert time.monotonic() - t1 < 3.0
        healed_pids = set(pool.stats()["pids"])
        assert len(healed_pids) == 2
        assert len(healed_pids & initial_pids) == 1  # 仅替换了 1 个故障槽
        assert len(healed_pids - initial_pids) == 1

        # 自愈后池仍可正常执行真实 Optiland 计算
        res = pool.run_tool("analyze", {"rings": 6}, _singlet_lens())
        assert res["lines"][0]["efl_mm"] > 0
    finally:
        pool.shutdown(force=True)


def test_fanout_candidate_study_and_substitute_match_inprocess(monkeypatch):
    lens = _singlet_lens()
    plan = Optimization(
        method="dls",
        variables=[
            Variable(surface=1, parameter="radius", lower=25, upper=120),
            Variable(surface=2, parameter="radius", lower=-120, upper=-25),
            Variable(surface=2, parameter="gap", lower=25, upper=75),
        ],
        limits=Limits(efl_mm=50.0, efl_tolerance_mm=5.0, verification_rings=6),
        search_rings=6,
        max_evaluations=12,
        starts=1,
        seed=7,
    )
    alt = lens.model_copy(deep=True)
    alt.surfaces[0].radius = 65.0
    alt.surfaces[1].radius = -40.0
    study = CandidateStudy(
        alternatives=[alt],
        plan=plan,
    )

    # 先跑进程内基准
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    study_inproc = candidate_study(lens, study)
    sub_plan = Substitution(
        surface=1,
        materials=["schott:N-BK7", "schott:N-F2"],
        optimization=plan,
    )
    sub_inproc = substitute(lens, sub_plan)

    # 再跑真实多进程扇出
    monkeypatch.delenv("OPTICCOPILOT_INPROCESS", raising=False)
    monkeypatch.setenv("OPTICCOPILOT_WORKERS", "2")
    compute_pool.shutdown(force=True)
    try:
        study_pool = candidate_study(lens, study)
        sub_pool = substitute(lens, sub_plan)
    finally:
        compute_pool.shutdown(force=True)

    assert study_pool["best_number"] == study_inproc["best_number"]
    assert len(study_pool["scores"]) == len(study_inproc["scores"])
    for a, b in zip(study_pool["scores"], study_inproc["scores"], strict=True):
        assert abs(a["merit"] - b["merit"]) < 1e-9

    assert len(sub_pool["samples"]) == len(sub_inproc["samples"])
    for a, b in zip(sub_pool["samples"], sub_inproc["samples"], strict=True):
        assert a["glass"] == b["glass"]
        assert abs(a["merit"] - b["merit"]) < 1e-9


# =====================================================================
# 2. 多协议 Python LLM 客户端与预算控制（llm_client.py）
# =====================================================================


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_llm_client_four_protocols_streaming_multimodal_and_schema():
    tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    messages = [
        {"role": "system", "content": "你是光学专家。"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "检查点列图并调用 analyze"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{tiny_png}"}},
            ],
        },
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "analyze",
                "description": "追迹分析",
                "parameters": {
                    "$defs": {"Inner": {"type": "object", "properties": {"k": {"type": "integer"}}}},
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "rings": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": 8},
                        "nested": {"$ref": "#/$defs/Inner"},
                    },
                },
            },
        }
    ]

    # 1) OpenAI Chat Completions (SSE + <think> 过滤 + tool_calls + usage + multimodal)
    oai_seen = {}

    def oai_handler(req: httpx.Request) -> httpx.Response:
        oai_seen["url"] = str(req.url)
        oai_seen["body"] = json.loads(req.content)
        chunks = [
            {"choices": [{"delta": {"content": "<think>内部推导</think>可见结论"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "analyze", "arguments": '{"rings":'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "12}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155}},
        ]
        sse = "".join(f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    deltas: list[str] = []
    res_oai = llm_client.complete(
        _mock_client(oai_handler),
        llm_client.ModelProfile(
            provider="openai_compatible",
            endpoint="https://oai.test/v1",
            model="gpt-test",
            reasoning_effort="medium",
            stream=True,
        ),
        api_key=None,
        messages=messages,
        tools=tools,
        on_event=lambda ev: deltas.append(ev.text) if ev.kind == "text_delta" else None,
        publish_live=False,
    )
    assert oai_seen["url"].endswith("/chat/completions")
    assert oai_seen["body"]["reasoning_effort"] == "medium"
    assert res_oai.message["content"] == "可见结论"
    assert "".join(deltas) == "可见结论"
    assert res_oai.message["tool_calls"][0]["function"]["name"] == "analyze"
    assert json.loads(res_oai.message["tool_calls"][0]["function"]["arguments"]) == {"rings": 12}
    assert res_oai.usage.total_tokens == 155

    # 2) OpenAI Responses (SSE + multimodal input_image + forced tool_choice)
    resp_seen = {}

    def resp_handler(req: httpx.Request) -> httpx.Response:
        resp_seen["url"] = str(req.url)
        resp_seen["body"] = json.loads(req.content)
        lines = [
            "event: response.output_text.delta\n" + f"data: {json.dumps({'type': 'response.output_text.delta', 'delta': '响应文本'})}\n\n",
            "event: response.output_item.added\n" + f"data: {json.dumps({'type': 'response.output_item.added', 'output_index': 0, 'item': {'type': 'function_call', 'call_id': 'fc_1', 'name': 'analyze', 'arguments': ''}})}\n\n",
            "event: response.function_call_arguments.delta\n" + f"data: {json.dumps({'type': 'response.function_call_arguments.delta', 'output_index': 0, 'delta': json.dumps({'rings': 10}, separators=(',', ':'))})}\n\n",
            "event: response.completed\n" + f"data: {json.dumps({'type': 'response.completed', 'response': {'status': 'completed', 'usage': {'input_tokens': 80, 'output_tokens': 20, 'total_tokens': 100}}})}\n\n",
        ]
        return httpx.Response(200, text="".join(lines), headers={"content-type": "text/event-stream"})

    res_resp = llm_client.complete(
        _mock_client(resp_handler),
        llm_client.ModelProfile(
            provider="openai_responses",
            endpoint="https://oai.test/v1",
            model="o3-test",
            reasoning_effort="high",
            stream=True,
        ),
        api_key=None,
        messages=messages,
        tools=tools,
        tool_choice={"type": "function", "function": {"name": "analyze"}},
        publish_live=False,
    )
    assert resp_seen["url"].endswith("/responses")
    assert resp_seen["body"]["tool_choice"] == {"type": "function", "name": "analyze"}
    assert any(p.get("type") == "input_image" for p in resp_seen["body"]["input"][0]["content"])
    assert res_resp.message["content"] == "响应文本"
    assert res_resp.message["tool_calls"][0]["id"] == "fc_1"
    assert res_resp.usage.total_tokens == 100

    # 3) Anthropic Messages (SSE + thinking 过滤 + tool_use + base64 image + usage)
    anth_seen = {}

    def anth_handler(req: httpx.Request) -> httpx.Response:
        anth_seen["url"] = str(req.url)
        anth_seen["headers"] = dict(req.headers)
        anth_seen["body"] = json.loads(req.content)
        events = [
            ("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 90, "cache_read_input_tokens": 10}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "私有思考"}}),
            ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Claude结论"}}),
            ("content_block_start", {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "analyze"}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"rings":16}'}}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 40}}),
        ]
        sse = "".join(f"event: {e}\ndata: {json.dumps(d, ensure_ascii=False)}\n\n" for e, d in events)
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    res_anth = llm_client.complete(
        _mock_client(anth_handler),
        llm_client.ModelProfile(
            provider="anthropic",
            endpoint="https://api.anthropic.com",
            model="claude-sonnet-4",
            reasoning_effort="medium",
            stream=True,
        ),
        api_key="sk-ant-test",
        messages=messages,
        tools=tools,
        publish_live=False,
    )
    assert anth_seen["url"].endswith("/v1/messages")
    assert anth_seen["headers"]["x-api-key"] == "sk-ant-test"
    assert anth_seen["body"]["thinking"]["type"] == "enabled"
    assert any(b.get("type") == "image" for b in anth_seen["body"]["messages"][0]["content"])
    assert res_anth.message["content"] == "Claude结论"
    assert "私有思考" not in res_anth.message["content"]
    assert res_anth.message["tool_calls"][0]["id"] == "toolu_1"
    assert res_anth.usage.input_tokens == 90
    assert res_anth.usage.output_tokens == 40
    assert res_anth.usage.cached_tokens == 10

    # 4) Google Gemini REST (SSE + thought 过滤 + inlineData + Schema $ref/anyOf 清洗 + forced toolConfig)
    gem_seen = {}

    def gem_handler(req: httpx.Request) -> httpx.Response:
        gem_seen["url"] = str(req.url)
        gem_seen["body"] = json.loads(req.content)
        chunks = [
            {"candidates": [{"content": {"parts": [{"text": "思考过程", "thought": True}, {"text": "Gemini结论"}]}}]},
            {
                "candidates": [{"content": {"parts": [{"functionCall": {"name": "analyze", "args": {"rings": 14}}}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 70, "candidatesTokenCount": 25, "totalTokenCount": 95},
            },
        ]
        sse = "".join(f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks)
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    res_gem = llm_client.complete(
        _mock_client(gem_handler),
        llm_client.ModelProfile(
            provider="gemini",
            endpoint="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-2.5-pro",
            stream=True,
        ),
        api_key="gkey",
        messages=messages,
        tools=tools,
        tool_choice={"type": "function", "function": {"name": "analyze"}},
        publish_live=False,
    )
    assert ":streamGenerateContent" in gem_seen["url"]
    decl_params = gem_seen["body"]["tools"][0]["functionDeclarations"][0]["parameters"]
    # 验证 $defs/$ref/anyOf/additionalProperties 已被清洗掉，不会触发 Gemini 400
    assert "$defs" not in json.dumps(decl_params)
    assert "$ref" not in json.dumps(decl_params)
    assert "anyOf" not in json.dumps(decl_params)
    assert "additionalProperties" not in json.dumps(decl_params)
    assert decl_params["properties"]["rings"]["nullable"] is True
    assert decl_params["properties"]["nested"]["properties"]["k"]["type"].lower() == "integer"
    assert gem_seen["body"]["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"] == ["analyze"]
    assert any("inlineData" in p for p in gem_seen["body"]["contents"][0]["parts"])
    assert res_gem.message["content"] == "Gemini结论"
    assert "思考过程" not in res_gem.message["content"]
    assert json.loads(res_gem.message["tool_calls"][0]["function"]["arguments"]) == {"rings": 14}
    assert res_gem.usage.total_tokens == 95


def test_extract_requirements_and_review_history_work_on_anthropic():
    """验证结构化需求抽取与记忆整理已通过 llm_client 支持 Anthropic 协议。"""
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        calls.append(body)
        if "review_requirements" in json.dumps(body.get("tools", [])):
            return httpx.Response(200, json={
                "content": [{
                    "type": "tool_use",
                    "id": "tu_req",
                    "name": "review_requirements",
                    "input": {
                        "purpose": "焦距 50 mm 镜片",
                        "requirements": [{
                            "metric": "EFL",
                            "name": "有效焦距",
                            "relation": "=",
                            "priority": "hard",
                            "value": 50.0,
                            "unit": "mm",
                            "source": "焦距 50 mm",
                        }],
                        "variables": [],
                        "missing": [],
                        "conflicts": [],
                    },
                }],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 20, "output_tokens": 15},
            })
        return httpx.Response(200, json={
            "content": [{
                "type": "tool_use",
                "id": "tu_mem",
                "name": "memory",
                "input": {
                    "action": "add",
                    "target": "global",
                    "text": "优先使用国产 CDGM 玻璃",
                    "category": "preference",
                    "quote": "以后都优先用 CDGM 玻璃",
                },
            }],
            "stop_reason": "tool_use",
            "usage": {"input_tokens": 20, "output_tokens": 15},
        })

    settings = agent.AssistantSettings(
        provider="anthropic",
        endpoint="https://api.anthropic.com",
        model="claude-sonnet-4",
        stream=False,
        memory_scopes={"global"},
    )
    req_out = agent.extract_requirements(
        "设计一个焦距 50 mm 的镜片",
        settings=settings,
        api_key="sk-ant",
        transport=httpx.MockTransport(handler),
    )
    assert req_out["record"]["draft"]["requirements"][0]["metric"] == "EFL"

    mem_out = agent.collect_memories(
        [["以后都优先用 CDGM 玻璃"]],
        settings,
        api_key="sk-ant",
        transport=httpx.MockTransport(handler),
    )
    assert mem_out["items"][0]["proposal"]["text"] == "优先使用国产 CDGM 玻璃"
    assert len(calls) == 2


def test_llm_client_cancellable_retry_and_budget_tracker():
    attempts = {"n": 0}

    def retry_handler(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 2:
            return httpx.Response(429, text="rate limited")
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": "恢复成功"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        })

    out = llm_client.complete(
        _mock_client(retry_handler),
        llm_client.ModelProfile(
            provider="openai_compatible",
            endpoint="https://oai.test/v1",
            model="m",
            stream=False,
            max_retries=2,
        ),
        api_key=None,
        messages=[{"role": "user", "content": "hi"}],
        publish_live=False,
    )
    assert out.message["content"] == "恢复成功"
    assert attempts["n"] == 2

    # 取消信号必须在重试退避期间立即中断
    cancel_evt = threading.Event()
    threading.Timer(0.15, cancel_evt.set).start()
    t0 = time.monotonic()
    with pytest.raises(CancelledError):
        llm_client.complete(
            _mock_client(lambda req: httpx.Response(503, text="busy")),
            llm_client.ModelProfile(
                provider="openai_compatible",
                endpoint="https://oai.test/v1",
                model="m",
                stream=False,
                max_retries=3,
            ),
            api_key=None,
            messages=[{"role": "user", "content": "hi"}],
            cancel_check=lambda: (_ for _ in ()).throw(CancelledError()) if cancel_evt.is_set() else None,
            publish_live=False,
        )
    assert time.monotonic() - t0 < 1.5

    # ExecutionBudget & BudgetTracker 停机码 + 断点 wall_seconds 延续
    tracker = llm_client.BudgetTracker(
        llm_client.ExecutionBudget(max_model_requests=2, max_tool_calls=1, max_total_tokens=100, max_compute_seconds=5.0)
    )
    assert tracker.check_exceeded()[0] is None
    tracker.record_model(llm_client.TokenUsage(input_tokens=60, output_tokens=50, total_tokens=110))
    assert tracker.check_exceeded()[0] == "budget_exhausted_tokens"

    wall_budget = llm_client.ExecutionBudget(max_wall_seconds=10.0)
    tracker2 = llm_client.BudgetTracker(wall_budget)
    snap = tracker2.snapshot()
    snap["wall_seconds"] = 9.95
    restored = llm_client.BudgetTracker.from_snapshot(wall_budget, snap)
    time.sleep(0.08)
    assert restored.check_exceeded()[0] == "budget_exhausted_time"


# =====================================================================
# 3. 光学工具分层与按需加载（toolsets.py）
# =====================================================================


def test_toolsets_complete_coverage_schema_reduction_and_http_endpoints():
    # 47/47 光学工具全覆盖，零遗漏、零重复
    classified = set(toolsets.CORE_OPTICAL_TOOLS)
    for spec in toolsets.TOOLSETS.values():
        assert classified.isdisjoint(spec.tools), f"重复工具: {classified & spec.tools}"
        classified |= spec.tools
    assert classified == set(TOOLS), f"遗漏={set(TOOLS)-classified}, 多余={classified-set(TOOLS)}"
    assert len(toolsets.CORE_OPTICAL_TOOLS) == 4
    assert len(toolsets.TOOLSETS) == 8
    assert "match_glasses" in toolsets.TOOLSETS["materials"].tools
    assert "match_glasses" in agent.PLAN_TOOLS
    assert "full_field" in toolsets.TOOLSETS["wavefront_diffraction"].tools
    assert "full_field" in agent.PLAN_TOOLS

    # 对比全量平铺与按需分层初始工具 Schema 体积，确认下降 >= 50%
    lens = _singlet_lens()
    _, _, funcs = agent.prepare_agent(lens, agent.AssistantSettings(progressive_tools=True))
    flat_tools = agent.available_tools(funcs, lens, progressive=False)
    tiered_tools = agent.available_tools(funcs, lens, active_toolsets=set(), progressive=True)
    funcs_with_mcp = {
        **funcs,
        "mcp_demo_tool": {
            "type": "function",
            "function": {"name": "mcp_demo_tool", "description": "demo", "parameters": {"type": "object", "properties": {}}},
        },
    }
    assert "mcp_demo_tool" in agent.available_tools(funcs_with_mcp, lens, active_toolsets=set(), progressive=True)
    flat_chars = len(json.dumps(list(flat_tools.values()), ensure_ascii=False))
    tiered_chars = len(json.dumps(list(tiered_tools.values()), ensure_ascii=False))
    reduction = 1.0 - tiered_chars / flat_chars
    assert reduction >= 0.50, f"初始 Schema 缩减仅 {reduction:.1%}"

    # 校验 HTTP 接口 /api/toolsets、/api/compute-pool、/api/tools、/api/agent/context
    with TestClient(api.app) as client:
        r_ts = client.get("/api/toolsets")
        assert r_ts.status_code == 200
        ts_data = r_ts.json()
        assert set(ts_data["toolsets"]) == set(toolsets.TOOLSETS)
        assert set(ts_data["core_optical"]) == set(toolsets.CORE_OPTICAL_TOOLS)

        r_pool = client.get("/api/compute-pool")
        assert r_pool.status_code == 200
        assert "max_workers" in r_pool.json()
        assert "catalog_revision" in r_pool.json()

        r_tools = client.get("/api/tools?agent=true")
        assert r_tools.status_code == 200
        assert r_tools.json()["optimize"]["toolset"] == "optimization"
        assert r_tools.json()["analyze"]["toolset"] == "core"

        r_ctx = client.post("/api/agent/context", json={
            "task": "分析单透镜",
            "lens": lens.model_dump(mode="json"),
            "settings": {"progressive_tools": True},
        })
        assert r_ctx.status_code == 200
        ctx_data = r_ctx.json()
        assert ctx_data["progressive_tools"] is True
        assert ctx_data["total_permitted_tools"] > len(ctx_data["tools"])
        ctx_tool_names = {t["name"] for t in ctx_data["tools"]}
        assert "load_toolset" in ctx_tool_names
        assert "optimize" not in ctx_tool_names


def test_progressive_load_toolset_permissions_and_checkpoint_resume(monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()

    # 1) Plan 模式即使挂载 optimization 工具包，仍严禁修改类工具 optimize
    round_tools_seen: list[list[str]] = []
    plan_turn = {"n": 0}

    def plan_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        names = [t["function"]["name"] for t in body.get("tools", [])]
        round_tools_seen.append(names)
        plan_turn["n"] += 1
        if plan_turn["n"] == 1:
            return httpx.Response(200, json={
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "tc_load",
                            "type": "function",
                            "function": {"name": "load_toolset", "arguments": json.dumps({"packs": ["optimization", "materials"]})},
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
            })
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": "规划完成。"}, "finish_reason": "stop"}],
        })

    out = agent.run_agent(
        lens,
        "检查玻璃并规划优化",
        settings=agent.AssistantSettings(
            endpoint="https://oai.test/v1",
            model="m",
            mode="plan",
            stream=False,
            progressive_tools=True,
            disabled_tools={"glass_catalog"},
        ),
        transport=httpx.MockTransport(plan_handler),
    )
    assert "glasses" not in round_tools_seen[0]
    assert "glasses" in round_tools_seen[1]
    assert "glass_catalog" not in round_tools_seen[1]  # disabled_tools 严格拦截
    assert "optimize" not in round_tools_seen[1]  # PLAN_TOOLS 严格拦截
    assert set(out["active_toolsets"]) == {"optimization", "materials"}

    # 2) 断点暂停与恢复保留 active_toolsets 与 budget_usage
    pause_turn = {"n": 0}
    resumed_tools: list[list[str]] = []
    pause_now = {"flag": False}

    def pause_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        resumed_tools.append([t["function"]["name"] for t in body.get("tools", [])])
        pause_turn["n"] += 1
        if pause_turn["n"] == 1:
            return httpx.Response(200, json={
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "tc_1",
                                "type": "function",
                                "function": {"name": "load_toolset", "arguments": json.dumps({"packs": ["materials"]})},
                            },
                            {
                                "id": "tc_2",
                                "type": "function",
                                "function": {"name": "analyze", "arguments": json.dumps({"rings": 6})},
                            },
                        ],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
            })
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": "续算结束。"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50},
        })

    # 在执行完第一个工具 load_toolset 后请求暂停（通过 hooks.after_tool 置 pause 标志）
    monkeypatch.setattr(jobs, "pause_requested", lambda: pause_now["flag"])
    settings = agent.AssistantSettings(
        endpoint="https://oai.test/v1",
        model="m",
        stream=False,
        progressive_tools=True,
        budget=llm_client.ExecutionBudget(max_model_requests=10),
    )
    cp_result = agent.run_agent(
        lens,
        "先挂载材料工具包然后暂停",
        settings=settings,
        transport=httpx.MockTransport(pause_handler),
        hooks=agent.AgentHooks(
            after_tool=lambda name, res, st: pause_now.__setitem__("flag", True) if name == "load_toolset" else None
        ),
    )
    assert isinstance(cp_result, jobs.Checkpoint)
    cp = cp_result.state
    assert "materials" in cp["active_toolsets"]
    assert cp["budget_usage"]["model_requests"] == 1
    assert cp["budget_usage"]["usage"]["total_tokens"] == 60

    pause_now["flag"] = False
    resumed = agent.run_agent(
        lens,
        "先挂载材料工具包然后暂停",
        settings=settings,
        transport=httpx.MockTransport(pause_handler),
        resume=cp,
    )
    # 恢复后执行剩余 analyze 后下一轮即拥有 materials 工具包（无需模型重调 load_toolset）且累计请求数为 2
    assert "glasses" in resumed_tools[1]
    assert resumed["budget_usage"]["model_requests"] == 2
    assert resumed["budget_usage"]["usage"]["total_tokens"] == 110


# =====================================================================
# 4. 原生并行光学子 Agent（subagents.py）与钩子/停机语义
# =====================================================================


def test_subagents_fail_before_spawn_and_locked_plan_guards():
    with pytest.raises(ValueError, match="重复"):
        subagents.SpawnSubagents.model_validate({
            "tasks": [
                {"id": "dup", "goal": "方案A", "toolsets": ["optimization"]},
                {"id": "dup", "goal": "方案B", "toolsets": ["materials"]},
            ]
        })

    with pytest.raises(ValueError, match="zemax_interop"):
        subagents.SubagentTask.model_validate({
            "id": "z",
            "goal": "尝试挂载 ZOS",
            "toolsets": ["zemax_interop"],
        })

    # 锁定方案下严禁子任务覆盖 starting_lens 或 plan_override（在发起任何 LLM 请求前拒绝）
    lens = _singlet_lens()
    locked_plan = Optimization(
        variables=[Variable(surface=1, parameter="radius", lower=20, upper=120)],
        limits=Limits(efl_mm=50.0, efl_tolerance_mm=5.0),
    )
    req = subagents.SpawnSubagents.model_validate({
        "tasks": [{
            "id": "override_try",
            "goal": "尝试改写初始镜头",
            "toolsets": ["optimization"],
            "starting_lens": lens.model_dump(mode="json"),
        }]
    })
    called = {"n": 0}
    with pytest.raises(ValueError, match="锁定"):
        subagents.run_subagents(
            req,
            base_lens=lens,
            line=0,
            locked_plan=locked_plan,
            working_plan=locked_plan,
            zoom=None,
            requirements=None,
            parent_options=agent.AssistantSettings(endpoint="https://oai.test/v1", model="m"),
            api_key=None,
            transport=None,
            run_agent_fn=lambda *a, **kw: called.__setitem__("n", called["n"] + 1) or {},
            batch_index=1,
        )
    assert called["n"] == 0


def test_locked_sampling_and_saved_branch_reverification(monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()
    locked = Optimization(variables=[Variable(surface=2, parameter="gap", lower=40, upper=60)],
                          limits=Limits(verification_rings=9))
    spec = subagents.SpawnSubagents(tasks=[{"id": "focus", "goal": "近轴调焦"}], verify_rings=4)

    def focus_branch(branch, task, **kwargs):
        return modeling.quick_focus(branch, modeling.QuickFocus(mode="paraxial"))

    report, store, _ = subagents.run_subagents(
        spec, base_lens=lens, line=0, locked_plan=locked, working_plan=None, zoom=None, requirements=None,
        parent_options=agent.AssistantSettings(endpoint="https://model.test/v1", model="optics"),
        api_key=None, transport=None, run_agent_fn=focus_branch, batch_index=1,
    )
    row = report["ranked"][0]
    assert report["verify_rings"] == report["baseline"]["verify_rings"] == row["verification"]["verify_rings"] == 9
    assert row["verification"]["passed_hard_constraints"] is True
    selection = subagents.AdoptCandidate(candidate_ref=row["candidate_ref"], reason="采用近轴焦面")
    assert "candidate" not in json.loads(agent.tool_content("spawn_subagents", report))["ranked"][0]
    turn = agent.Exchange(task="调焦", answer="已计算", subagent_runs=[report])
    history = [agent.Exchange.model_validate_json(turn.model_dump_json())]
    saved = subagents.history_candidate(history, 0, selection.candidate_ref)
    assert saved["candidate"] == store[selection.candidate_ref]["candidate"]
    assert subagents.history_candidate(history, 1, selection.candidate_ref) is None
    accepted = subagents.review_candidate(selection, saved, lens, 0, locked, None, lambda: None)
    assert accepted["source_turn"] == 1 and accepted["candidate"] == saved["candidate"]
    tight = Optimization(limits=Limits(verification_rings=7, max_rms_um=0.001))
    for old in (saved, dict(store[selection.candidate_ref], source_revision=0)):
        denied = subagents.review_candidate(selection, old, lens, 1, None, tight, lambda: None)
        assert not denied["adopted"] and "candidate" not in denied
        assert denied["verification"]["verify_rings"] == 7
        assert denied["verification"]["passed_hard_constraints"] is False
        assert old["verification"]["passed_hard_constraints"] is True
    with pytest.raises(ValueError, match="锁定变量"):
        subagents.review_candidate(selection, saved, lens, 0, Optimization(), None, lambda: None)


def test_subagents_parallel_real_optiland_ranking_logs_adopt_and_key_isolation(monkeypatch):
    """3 分支在真实多进程池中并行执行 Optiland 光学探索，验证统一最差工况复算、系统工况防作弊、
    子日志回查、主副本隔离、主工作台预览无污染以及子 Agent 独立密钥隔离。"""
    monkeypatch.delenv("OPTICCOPILOT_INPROCESS", raising=False)
    monkeypatch.setenv("OPTICCOPILOT_WORKERS", "3")
    compute_pool.shutdown(force=True)

    lens = _singlet_lens()
    plan = Optimization(
        method="dls",
        variables=[
            Variable(surface=1, parameter="radius", lower=20, upper=120),
            Variable(surface=2, parameter="radius", lower=-120, upper=-20),
            Variable(surface=2, parameter="gap", lower=25, upper=75),
        ],
        limits=Limits(efl_mm=50.0, efl_tolerance_mm=5.0, verification_rings=6),
        search_rings=6,
        max_evaluations=15,
        starts=1,
        seed=11,
    )

    main_keys_seen: list[str | None] = []
    sub_keys_seen: list[str | None] = []
    branch_turn: dict[str, int] = {}
    main_turn = {"n": 0}
    lock = threading.Lock()

    def router(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        auth = req.headers.get("authorization")
        body = json.loads(req.content)
        user_text = body["messages"][1]["content"] if len(body["messages"]) > 1 else ""
        if isinstance(user_text, list):
            user_text = " ".join(p.get("text", "") for p in user_text if isinstance(p, dict))

        # 子 Agent 独立 endpoint
        if "subagent.test" in url:
            assert "主模型专用记忆" not in user_text
            assert "工程专用记忆" not in user_text
            with lock:
                sub_keys_seen.append(auth)
            if "分支：dls_opt" in user_text:
                bid = "dls_opt"
            elif "分支：glass_nbk7" in user_text:
                bid = "glass_nbk7"
            else:
                bid = "cheat_epd"
            with lock:
                branch_turn[bid] = branch_turn.get(bid, 0) + 1
                step = branch_turn[bid]

            if bid == "dls_opt":
                if step == 1:
                    return httpx.Response(200, json={"choices": [{"message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{"id": "c1", "type": "function", "function": {
                            "name": "optimize", "arguments": json.dumps(plan.model_dump(mode="json")),
                        }}],
                    }, "finish_reason": "tool_calls"}]})
                return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "已完成 DLS 优化。"}, "finish_reason": "stop"}]})

            if bid == "glass_nbk7":
                if step == 1:
                    cand = lens.model_dump(mode="json")
                    cand["surfaces"][0]["n"] = "schott:N-BK7"
                    return httpx.Response(200, json={"choices": [{"message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{"id": "c2", "type": "function", "function": {
                            "name": "propose", "arguments": json.dumps(cand),
                        }}],
                    }, "finish_reason": "tool_calls"}]})
                if step == 2:
                    return httpx.Response(200, json={"choices": [{"message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{"id": "c3", "type": "function", "function": {
                            "name": "optimize", "arguments": json.dumps(plan.model_dump(mode="json")),
                        }}],
                    }, "finish_reason": "tool_calls"}]})
                return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "已替换为 N-BK7 并重优化。"}, "finish_reason": "stop"}]})

            # cheat_epd：擅自缩小 EPD=2mm 企图压低 RMS，必须被系统工况一致性校验判定不通过
            if step == 1:
                cheated = lens.model_dump(mode="json")
                cheated["epd"] = 2.0
                return httpx.Response(200, json={"choices": [{"message": {
                    "role": "assistant", "content": "",
                    "tool_calls": [{"id": "c4", "type": "function", "function": {
                        "name": "propose", "arguments": json.dumps(cheated),
                    }}],
                }, "finish_reason": "tool_calls"}]})
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "缩小孔径后光斑变小。"}, "finish_reason": "stop"}]})

        # 主 Agent endpoint
        with lock:
            main_keys_seen.append(auth)
            main_turn["n"] += 1
            step = main_turn["n"]

        if step == 1:
            return httpx.Response(200, json={"choices": [{"message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "m1", "type": "function", "function": {
                    "name": "spawn_subagents",
                    "arguments": json.dumps({
                        "verify_rings": 8,
                        "verify_frequency_lp_mm": 30.0,
                        "tasks": [
                            {"id": "dls_opt", "strategy": "optimization_strategy", "goal": "直接 DLS 优化", "toolsets": ["optimization"]},
                            {"id": "glass_nbk7", "strategy": "glass_substitution", "goal": "换 N-BK7 并重优化", "toolsets": ["optimization", "materials"]},
                            {"id": "cheat_epd", "strategy": "custom", "goal": "尝试改孔径", "toolsets": ["optimization"]},
                        ],
                    }),
                }}],
            }, "finish_reason": "tool_calls"}]})
        if step == 2:
            study_msg = json.loads(body["messages"][-1]["content"])
            best_ref = study_msg["best_candidate_ref"]
            first_branch = study_msg["ranked"][0]["branch_ref"]
            return httpx.Response(200, json={"choices": [{"message": {
                "role": "assistant", "content": "",
                "tool_calls": [
                    {"id": "m2", "type": "function", "function": {
                        "name": "read_record", "arguments": json.dumps({"source": "subagent", "subagent_ref": first_branch}),
                    }},
                    {"id": "m3", "type": "function", "function": {
                        "name": "adopt_subagent_candidate",
                        "arguments": json.dumps({"candidate_ref": best_ref, "reason": "统一复算排名第一且满足全部约束"}),
                    }},
                ],
            }, "finish_reason": "tool_calls"}]})
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "已完成 3 路并行探索并升格最优候选。"}, "finish_reason": "stop"}]})

    published_snapshots: list[list[dict]] = []
    preview_frames: list[dict] = []
    orig_bound_publish = jobs.bound_publish
    orig_raw_preview = jobs.publish_raw_preview

    def spy_bound_publish():
        inner = orig_bound_publish()

        def wrapped(**fields):
            if "subagents" in fields:
                published_snapshots.append(fields["subagents"])
            return inner(**fields)

        return wrapped

    def spy_preview(frame, *, job=None):
        cur = job if job is not None else jobs._current.get()
        if (cur and cur.get("active_tool") == "spawn_subagents") or frame.get("method") is not None:
            preview_frames.append(frame)
        return orig_raw_preview(frame, job=job)

    monkeypatch.setattr(jobs, "bound_publish", spy_bound_publish)
    monkeypatch.setattr(jobs, "publish_raw_preview", spy_preview)

    try:
        settings = agent.AssistantSettings(
            endpoint="https://main.test/v1",
            model="main-model",
            subagent_endpoint="https://subagent.test/v1",
            subagent_model="sub-fast-model",
            memory=["主模型专用记忆"],
            project_notes=["工程专用记忆"],
            stream=False,
            progressive_tools=True,
        )
        job_id = jobs.submit(
            lambda: agent.run_agent(
                lens,
                "并行探索优化与换材方案",
                settings=settings,
                api_key="MAIN-SECRET-KEY",
                subagent_api_key="SUB-SECRET-KEY",
                working_plan=plan,
                transport=httpx.MockTransport(router),
                interactive=True,
            ),
            steerable=True,
        )["id"]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            st = jobs.inspect(job_id)
            if st["state"] in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        st = jobs.inspect(job_id)
        assert st["state"] == "done", f"job failed: {st.get('error')}"
        result = st["result"]

        # 1) 验证密钥严格隔离（主密钥绝不泄露给子 Agent 独立地址）
        assert all(k == "Bearer MAIN-SECRET-KEY" for k in main_keys_seen)
        assert sub_keys_seen and all(k == "Bearer SUB-SECRET-KEY" for k in sub_keys_seen)

        # 2) 验证排行榜与真实最差工况指标 + 系统工况防作弊
        spawn_action = next(a for a in result["actions"] if a["name"] == "spawn_subagents")
        study = spawn_action["result"]
        assert study["total"] == 3
        assert study["completed"] == 3
        assert study["best_candidate_ref"] is not None
        by_id = {r["id"]: r for r in study["ranked"]}

        # cheat_epd 必须被捕获并判不通过
        assert by_id["cheat_epd"]["verification"]["passed_hard_constraints"] is False
        assert any("孔径" in v for v in by_id["cheat_epd"]["verification"]["violations"])
        assert by_id["cheat_epd"]["rank"] is None
        assert by_id["cheat_epd"]["delta_worst_rms_um"] is None
        assert by_id["dls_opt"]["rank"] is not None

        # 核对真实最差 RMS 与最差 MTF（不是平均值）
        assert by_id["dls_opt"]["verification"]["passed_hard_constraints"] is True
        assert by_id["dls_opt"]["verification"]["worst_rms_um"] > 0
        assert by_id["dls_opt"]["verification"]["worst_mtf"] is not None
        assert 0.0 <= by_id["dls_opt"]["verification"]["worst_mtf"] <= 1.0
        assert by_id["dls_opt"]["verification"]["min_ray_fraction"] > 0.9

        # 3) 验证子日志隔离回查成功
        read_action = next(a for a in result["actions"] if a["name"] == "read_record")
        assert read_action["result"]["source"] == "subagent"
        assert "task_id" in read_action["result"]["text"]

        # 4) 验证 adopt_subagent_candidate 升格了最终候选，且初始 lens 未被原地篡改
        adopt_action = next(a for a in result["actions"] if a["name"] == "adopt_subagent_candidate")
        assert adopt_action["result"]["adopted"] is True
        assert "improved" not in adopt_action["result"]
        assert result["candidate_line"] == 0
        turn = agent.Exchange(task="并行优化", answer=result["answer"], subagent_runs=[study])
        assert api.Task(task="继续", history=[turn.model_dump()]).history[0].subagent_runs == [study]
        assert adopt_action["output_revision"] >= 1
        assert result["candidate"] is not None
        assert lens.surfaces[0].radius == 50.0  # 原始基准镜头未被破坏

        # 5) 验证实时 subagents 状态在父任务中成功发布，且子 Agent 优化未污染主工作台 LDE 预览
        assert len(published_snapshots) >= 2
        assert any(any(item["status"] in ("running", "verifying", "done") for item in snap) for snap in published_snapshots)
        assert not preview_frames  # 子 Agent 运行期间不发送主 LDE preview_lens
    finally:
        compute_pool.shutdown(force=True)


def test_subagents_parent_cancellation_propagates(monkeypatch):
    """父任务取消时，通过 bound_cancel_check 传播到子 Agent 线程，及时中断不再继续执行。"""
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()
    started = threading.Event()

    def slow_llm(req: httpx.Request) -> httpx.Response:
        started.set()
        time.sleep(0.15)
        return httpx.Response(200, json={
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": "tc_wait",
                        "type": "function",
                        "function": {"name": "analyze", "arguments": json.dumps({"rings": 6})},
                    }],
                },
                "finish_reason": "tool_calls",
            }],
        })

    settings = agent.AssistantSettings(endpoint="https://oai.test/v1", model="m", stream=False)
    req = subagents.SpawnSubagents.model_validate({
        "tasks": [
            {"id": "b1", "goal": "探索1", "toolsets": ["optimization"], "max_turns": 10},
            {"id": "b2", "goal": "探索2", "toolsets": ["optimization"], "max_turns": 10},
        ]
    })

    def run_task():
        return subagents.run_subagents(
            req,
            base_lens=lens,
            line=0,
            locked_plan=None,
            working_plan=None,
            zoom=None,
            requirements=None,
            parent_options=settings,
            api_key=None,
            subagent_api_key=None,
            transport=httpx.MockTransport(slow_llm),
            run_agent_fn=agent.run_agent,
            batch_index=1,
        )

    job_id = jobs.submit(run_task, steerable=True)["id"]
    assert started.wait(timeout=5.0)
    jobs.inspect(job_id, cancel=True)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        st = jobs.inspect(job_id)
        if st["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    assert jobs.inspect(job_id)["state"] == "cancelled"


def test_agent_hooks_and_truthful_stop_reasons(monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = _singlet_lens()

    hook_trace: list[str] = []
    call_count = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        return httpx.Response(200, json={
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": f"tc_{call_count['n']}",
                        "type": "function",
                        "function": {"name": "analyze", "arguments": json.dumps({"rings": 6})},
                    }],
                },
                "finish_reason": "tool_calls",
            }],
            "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
        })

    # 1) 验证 4 个 Pi 风格 AgentHooks 均被依次触发，且 should_stop 正确停机
    hooks = agent.AgentHooks(
        transform_context=lambda msgs, state, bt: (hook_trace.append("transform"), msgs)[1],
        before_tool=lambda name, args, state: hook_trace.append(f"before:{name}"),
        after_tool=lambda name, result, state: hook_trace.append(f"after:{name}"),
        should_stop=lambda state, bt: ("hook_stop", "自定义钩子要求在首轮后停止") if state["used"] >= 1 else (None, None),
    )
    out = agent.run_agent(
        lens,
        "测试钩子",
        settings=agent.AssistantSettings(endpoint="https://oai.test/v1", model="m", stream=False),
        transport=httpx.MockTransport(handler),
        hooks=hooks,
    )
    assert out["stop_reason"] == "hook_stop"
    assert "transform" in hook_trace
    assert "before:analyze" in hook_trace
    assert "after:analyze" in hook_trace

    # 2) 验证请求预算硬停止输出明确 budget_exhausted_requests
    call_count["n"] = 0
    out_budget = agent.run_agent(
        lens,
        "测试预算停机",
        settings=agent.AssistantSettings(
            endpoint="https://oai.test/v1",
            model="m",
            stream=False,
            budget=llm_client.ExecutionBudget(max_model_requests=1),
        ),
        transport=httpx.MockTransport(handler),
    )
    assert out_budget["stop_reason"] == "budget_exhausted_requests"
    assert out_budget["budget_usage"]["model_requests"] == 1

