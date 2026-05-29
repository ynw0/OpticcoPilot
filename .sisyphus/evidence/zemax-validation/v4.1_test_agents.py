#!/usr/bin/env python3
"""V4.1: Verify all Agent LLM paths using local gemma-4-e2b @ 127.0.0.1:1234/v1."""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from datetime import datetime, timezone
from typing import Any

# Configure local LLM BEFORE any module imports that cache settings
os.environ["OPTICCOPILOT_LLM_PROVIDER"] = "openai"
os.environ["OPTICCOPILOT_LLM_MODEL"] = "google/gemma-4-e2b"
os.environ["OPTICCOPILOT_LLM_API_BASE"] = "http://127.0.0.1:1234/v1"
os.environ["OPTICCOPILOT_LLM_API_KEY"] = "not-needed"
os.environ["OPTICCOPILOT_LLM_TEMPERATURE"] = "0.1"
os.environ["OPTICCOPILOT_LLM_MAX_TOKENS"] = "4096"
os.environ["OPTICCOPILOT_LLM_TIMEOUT"] = "60"

# Ensure project src is on path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SRC = os.path.join(PROJECT_ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from opticcopilot.agents.base import TaskContext
from opticcopilot.core.llm import LLMClient


class MockToolResult:
    def __init__(self, success: bool = True, data: dict | None = None, error: dict | None = None):
        self.success = success
        self.data = data or {}
        self.error = error

    def model_dump(self):
        return {"success": self.success, "data": self.data, "error": self.error}


class MockToolRegistry:
    """Minimal mock registry for agents that require tool calls."""

    def __init__(self):
        self._tools = {
            "search_optical_knowledge": self._search_optical_knowledge,
            "search_lens_cases": self._search_lens_cases,
            "analyze_lens": self._analyze_lens,
            "optimize_lens": self._optimize_lens,
            "build_merit_function": self._build_merit_function,
            "generate_report": self._generate_report,
            "tune_weights": self._tune_weights,
        }

    def call(self, name: str, **kwargs) -> MockToolResult:
        handler = self._tools.get(name)
        if handler:
            return handler(**kwargs)
        return MockToolResult(
            success=False,
            error={"message": f"Tool '{name}' not found in mock registry"},
        )

    def get_all_functions(self):
        return list(self._tools.keys())

    def _search_optical_knowledge(self, query: str, n_results: int = 5, **kwargs) -> MockToolResult:
        return MockToolResult(
            success=True,
            data={
                "results": [
                    {
                        "id": "mock-1",
                        "category": "lens_design",
                        "content": f"Mock knowledge result for: {query}. Double Gauss lenses use symmetric meniscus elements.",
                    },
                    {
                        "id": "mock-2",
                        "category": "aberration",
                        "content": "Spherical aberration can be minimized by splitting elements or using aspheric surfaces.",
                    },
                ]
            },
        )

    def _search_lens_cases(self, specs: dict, **kwargs) -> MockToolResult:
        return MockToolResult(
            success=True,
            data={
                "cases": [
                    {
                        "name": "Mock Cooke Triplet",
                        "case": {"form": "cooke_triplet", "efl": 50, "f_number": 4},
                        "merit": {"type": "rms_wavefront"},
                    }
                ]
            },
        )

    def _analyze_lens(self, system_id: str, analysis_types: list | None = None, **kwargs) -> MockToolResult:
        return MockToolResult(
            success=True,
            data={
                "mtf": {"average_mtf": 0.45, "mtf_values": {"on_axis": [0.6, 0.5, 0.4], "0.7_field": [0.5, 0.4, 0.3]}},
                "spot": {"rms_radius": {"on_axis": 1.2, "0.7_field": 1.8}},
                "wavefront": {"rms": 0.08},
                "distortion": 2.5,
                "cra": 18.0,
            },
        )

    def _optimize_lens(self, system_id: str, cycles: str = "5", **kwargs) -> MockToolResult:
        return MockToolResult(
            success=True,
            data={"before": 0.85, "after": 0.42, "improved": True},
        )

    def _build_merit_function(self, system_id: str, template_name: str = "default", constraints: dict | None = None, **kwargs) -> MockToolResult:
        return MockToolResult(success=True, data={"built": True})

    def _generate_report(self, system_id: str, **kwargs) -> MockToolResult:
        return MockToolResult(success=True, data={"report": "Mock report generated."})

    def _tune_weights(self, merit_config: dict, analysis_results: dict, targets: dict, **kwargs) -> MockToolResult:
        return MockToolResult(success=True, data={"merit_config": {**merit_config, "tuned": True}})


def assess_quality(agent_name: str, output: str) -> str:
    """Rate LLM output: OK, NEEDS_REVIEW, or FAILED."""
    if not output or not output.strip():
        return "FAILED"

    lower = output.lower()

    # FAILED indicators
    if any(k in lower for k in ("error", "exception", "traceback", "failed", "llm call failed")):
        # But only if it seems like a real error, not just mentioning error in context
        if len(output) < 200 and any(k in lower for k in ("failed", "error:", "exception:")):
            return "FAILED"

    # Generic / vague indicators
    generic_phrases = [
        "i cannot answer",
        "i don't know",
        "no information",
        "i'm sorry",
        "i am sorry",
        "unable to",
        "cannot provide",
    ]
    if any(p in lower for p in generic_phrases):
        return "NEEDS_REVIEW"

    # OK indicators: contains specific optical terms or values
    optical_terms = [
        "mtf", "spot", "aberration", "distortion", "cra", "efl", "f-number",
        "focal length", "field of view", "fov", "wavelength", "nm",
        "aspheric", "spherical", "chromatic", "coma", "astigmatism",
        "petzval", "double gauss", "cooke triplet", "telephoto",
        "merit function", "optimization", "rms", "wavefront",
        "bk7", "sf2", "n-bk7", "schott", "glass", "index", "dispersion",
        "element", "surface", "curvature", "thickness", "aperture",
        "pass", "fail", "review", "recommendation",
    ]

    has_optical = any(term in lower for term in optical_terms)
    has_numbers = any(ch.isdigit() for ch in output)

    if has_optical and has_numbers:
        return "OK"

    if has_optical:
        return "NEEDS_REVIEW"

    return "NEEDS_REVIEW"


def run_agent_test(agent_name: str, agent, task: TaskContext, llm_client: LLMClient) -> dict:
    """Run a single agent and capture result."""
    result = {
        "agent": agent_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "UNKNOWN",
        "rating": "FAILED",
        "output": "",
        "tokens": 0,
        "cost": 0.0,
        "latency_ms": 0.0,
        "error": "",
    }

    start = time.perf_counter()
    try:
        if hasattr(agent, "execute_with_llm") and callable(getattr(agent, "execute_with_llm")):
            llm_result = agent.execute_with_llm(task, llm_client)
            result["output"] = llm_result.final_response or ""
            result["tokens"] = getattr(llm_result, "tokens_used", 0) or 0
            result["cost"] = getattr(llm_result, "cost", 0.0) or 0.0
            result["thought_process"] = getattr(llm_result, "thought_process", "")
        elif hasattr(agent, "execute") and callable(getattr(agent, "execute")):
            # ChiefDesigner path
            agent_result = agent.execute(task)
            result["output"] = json.dumps(agent_result.data, indent=2, default=str) if agent_result.data else ""
            # ChiefDesigner also produces messages
            if agent_result.messages:
                result["output"] = "\n".join(agent_result.messages) + "\n\n" + result["output"]
            result["tokens"] = 0
            result["cost"] = 0.0
        else:
            result["error"] = "Agent has no execute or execute_with_llm method"
            result["status"] = "FAILED"
            return result

        result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        result["status"] = "COMPLETED"
        result["rating"] = assess_quality(agent_name, result["output"])
    except Exception as exc:
        result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        result["status"] = "FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["rating"] = "FAILED"
        result["output"] = traceback.format_exc()

    return result


def main():
    llm_client = LLMClient()
    registry = MockToolRegistry()

    # Quick connectivity check
    print("=" * 60)
    print("V4.1 Agent LLM Path Verification")
    print(f"Model: google/gemma-4-e2b @ http://127.0.0.1:1234/v1")
    print("=" * 60)

    try:
        ping = llm_client.complete(messages=[
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Say 'PONG' and nothing else."},
        ])
        if ping.get("error"):
            print(f"WARNING: LLM ping returned error: {ping['error']}")
        else:
            print(f"LLM ping OK: {ping.get('content', '').strip()[:50]}")
    except Exception as exc:
        print(f"WARNING: LLM connectivity check failed: {exc}")
    print("-" * 60)

    results: list[dict] = []

    # 1. AnalysisAgent
    from opticcopilot.agents.analysis import AnalysisAgent
    results.append(run_agent_test(
        "AnalysisAgent",
        AnalysisAgent(tool_registry=registry),
        TaskContext(
            goal="Analyze optical design results",
            use_llm=True,
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.6, 0.5, 0.4], "0.7_field": [0.5, 0.4, 0.3]}},
                    "spot": {"rms_radius": {"on_axis": 1.2, "0.7_field": 1.8}},
                    "distortion": 2.5,
                    "cra": 18.0,
                },
                "specs": {"target_mtf": 0.3, "target_spot": 2.0, "target_distortion": 5.0, "target_cra": 30},
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 2. LensArchitectAgent
    from opticcopilot.agents.lens_architect import LensArchitectAgent
    results.append(run_agent_test(
        "LensArchitectAgent",
        LensArchitectAgent(),
        TaskContext(
            goal="Recommend lens form",
            use_llm=True,
            context={
                "specs": {"focal_length": 50, "f_number": 2.8, "fov": 45, "sensor_size": 36},
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 3. ReportAgent
    from opticcopilot.agents.report import ReportAgent
    results.append(run_agent_test(
        "ReportAgent",
        ReportAgent(),
        TaskContext(
            goal="Generate engineering report",
            use_llm=True,
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.6, 0.5, 0.4], "0.7_field": [0.5, 0.4, 0.3]}},
                    "spot": {"rms_radius": {"on_axis": 1.2, "0.7_field": 1.8}},
                    "distortion": 2.5,
                    "cra": 18.0,
                },
                "system_id": "mock_design_01",
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 4. ReviewAgent
    from opticcopilot.agents.review import ReviewAgent
    results.append(run_agent_test(
        "ReviewAgent",
        ReviewAgent(),
        TaskContext(
            goal="Review lens design against requirements",
            use_llm=True,
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.6, 0.5, 0.4], "0.7_field": [0.5, 0.4, 0.3]}},
                    "spot": {"rms_radius": {"on_axis": 1.2, "0.7_field": 1.8}},
                    "distortion": 2.5,
                    "cra": 18.0,
                },
                "specs": {"target_mtf": 0.3, "target_spot": 2.0, "target_distortion": 5.0, "target_cra": 30},
            },
        ),
        llm_client,
    ))

    # 5. KnowledgeAgent
    from opticcopilot.agents.knowledge import KnowledgeAgent
    results.append(run_agent_test(
        "KnowledgeAgent",
        KnowledgeAgent(),
        TaskContext(
            goal="What are the best practices for minimizing spherical aberration in a Double Gauss lens?",
            use_llm=True,
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 6. PlannerAgent
    from opticcopilot.agents.planner import PlannerAgent
    results.append(run_agent_test(
        "PlannerAgent",
        PlannerAgent(),
        TaskContext(
            goal="Design a 50mm F2.8 lens for a full-frame camera",
            use_llm=True,
            context={
                "available_tools": [
                    "create_lens_system", "build_merit_function", "optimize_lens",
                    "analyze_lens", "generate_report", "search_optical_knowledge",
                ],
                "focal_length": 50,
                "f_number": 2.8,
                "fov": 45,
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 7. OptimizationAgent
    from opticcopilot.agents.optimization import OptimizationAgent
    results.append(run_agent_test(
        "OptimizationAgent",
        OptimizationAgent(),
        TaskContext(
            goal="Optimize lens design",
            use_llm=True,
            context={
                "system_id": "mock_design_01",
                "cycles": "5",
                "specs": {"focal_length": 50, "f_number": 2.8, "fov": 45},
                "lens_form": "double_gauss",
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 8. ZemaxOperatorAgent
    from opticcopilot.agents.zemax_operator import ZemaxOperatorAgent
    results.append(run_agent_test(
        "ZemaxOperatorAgent",
        ZemaxOperatorAgent(),
        TaskContext(
            goal="Execute lens design plan",
            use_llm=True,
            context={
                "plan": [
                    {"step": 1, "tool": "analyze_lens", "args": {"system_id": "mock", "analysis_types": ["mtf", "spot"]}},
                    {"step": 2, "tool": "optimize_lens", "args": {"system_id": "mock", "cycles": "5"}},
                    {"step": 3, "tool": "generate_report", "args": {"system_id": "mock"}},
                ],
            },
            tool_registry=registry,
        ),
        llm_client,
    ))

    # 9. ChiefDesigner (special path — calls LensArchitectAgent internally)
    from opticcopilot.agents.chief_designer import ChiefDesigner
    results.append(run_agent_test(
        "ChiefDesigner",
        ChiefDesigner(memory_path="data/design_history_test.db"),
        TaskContext(
            goal="Design a 50mm F4 Cooke Triplet for 35mm sensor",
            use_llm=True,
            context={"requirements_text": "Design a 50mm F4 Cooke Triplet for 35mm sensor"},
        ),
        llm_client,
    ))

    # Print summary
    print("\n" + "=" * 60)
    print("RESULTS SUMMARY")
    print("=" * 60)
    ok_count = 0
    review_count = 0
    failed_count = 0
    for r in results:
        status = r["status"]
        rating = r["rating"]
        if rating == "OK":
            ok_count += 1
        elif rating == "NEEDS_REVIEW":
            review_count += 1
        else:
            failed_count += 1
        print(f"{r['agent']:25s} | {status:10s} | {rating:13s} | {r['tokens']:4d} tok | {r['latency_ms']:7.1f} ms")
        if r["error"]:
            print(f"  Error: {r['error'][:120]}")
    print("-" * 60)
    print(f"OK: {ok_count} | NEEDS_REVIEW: {review_count} | FAILED: {failed_count}")
    print("=" * 60)

    # Write evidence file
    evidence_dir = os.path.join(PROJECT_ROOT, ".sisyphus", "evidence", "zemax-validation")
    os.makedirs(evidence_dir, exist_ok=True)
    evidence_path = os.path.join(evidence_dir, "v4.1-agents.txt")

    with open(evidence_path, "w", encoding="utf-8") as f:
        f.write("=" * 70 + "\n")
        f.write("V4.1 Agent LLM Path Verification Evidence\n")
        f.write(f"Timestamp: {datetime.now(timezone.utc).isoformat()}\n")
        f.write(f"Model: google/gemma-4-e2b @ http://127.0.0.1:1234/v1\n")
        f.write("=" * 70 + "\n\n")

        for r in results:
            f.write(f"AGENT: {r['agent']}\n")
            f.write(f"Status: {r['status']}\n")
            f.write(f"Rating: {r['rating']}\n")
            f.write(f"Tokens: {r['tokens']}\n")
            f.write(f"Cost: {r['cost']}\n")
            f.write(f"Latency: {r['latency_ms']} ms\n")
            if r["error"]:
                f.write(f"Error: {r['error']}\n")
            f.write("-" * 70 + "\n")
            f.write("OUTPUT:\n")
            output = r["output"] or "(no output)"
            # Truncate very long outputs for readability but keep enough for assessment
            if len(output) > 8000:
                output = output[:4000] + "\n\n...[truncated]...\n\n" + output[-4000:]
            f.write(output)
            f.write("\n" + "=" * 70 + "\n\n")

    print(f"\nEvidence saved to: {evidence_path}")

    # Append to learnings
    learnings_path = os.path.join(PROJECT_ROOT, ".sisyphus", "notepads", "zemax-e2e-validation", "learnings.md")
    os.makedirs(os.path.dirname(learnings_path), exist_ok=True)

    with open(learnings_path, "a", encoding="utf-8") as f:
        f.write(f"\n## V4.1 Agent LLM Verification — {datetime.now(timezone.utc).isoformat()}\n\n")
        f.write(f"Model: `google/gemma-4-e2b` @ `http://127.0.0.1:1234/v1`\n\n")
        f.write("| Agent | Status | Rating | Tokens | Latency (ms) |\n")
        f.write("|-------|--------|--------|--------|-------------|\n")
        for r in results:
            f.write(f"| {r['agent']} | {r['status']} | {r['rating']} | {r['tokens']} | {r['latency_ms']} |\n")
        f.write("\n")
        if failed_count:
            f.write(f"**Failures:** {failed_count} agent(s) failed.\n\n")
            for r in results:
                if r["rating"] == "FAILED":
                    f.write(f"- **{r['agent']}**: {r['error'] or 'See evidence file'}\n")
            f.write("\n")
        if review_count:
            f.write(f"**Needs Review:** {review_count} agent(s) returned vague or generic output.\n\n")
        f.write(f"**Evidence:** `.sisyphus/evidence/zemax-validation/v4.1-agents.txt`\n\n")

    print(f"Learnings appended to: {learnings_path}")

    # Return exit code based on failures
    sys.exit(1 if failed_count > 0 else 0)


if __name__ == "__main__":
    main()
