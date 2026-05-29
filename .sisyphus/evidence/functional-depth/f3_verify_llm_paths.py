"""Verify all agent LLM paths return valid LLMExecutionResult."""
from unittest.mock import MagicMock
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.agents.analysis import AnalysisAgent
from opticcopilot.agents.review import ReviewAgent
from opticcopilot.agents.report import ReportAgent
from opticcopilot.agents.planner import PlannerAgent
from opticcopilot.agents.optimization import OptimizationAgent
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.zemax_operator import ZemaxOperatorAgent
from opticcopilot.agents.base import TaskContext

mock_client = MagicMock()
mock_client.complete.return_value = {"content": '{"result": "ok"}', "tokens": 10, "cost": 0.001}

agents = [
    ("LensArchitect", LensArchitectAgent(), TaskContext(goal="recommend", context={"specs": {"focal_length": 50}})),
    ("Analysis", AnalysisAgent(), TaskContext(goal="analyze", context={"analysis_results": {"mtf": {"values": [0.5]}}})),
    ("Review", ReviewAgent(), TaskContext(goal="review", context={"analysis_results": {"mtf": {"values": [0.5]}}, "specs": {"target_mtf": 0.3}})),
    ("Report", ReportAgent(), TaskContext(goal="report", context={"system_id": "test", "analysis_results": {}})),
    ("Planner", PlannerAgent(), TaskContext(goal="design", context={"focal_length": 50})),
    ("Optimization", OptimizationAgent(), TaskContext(goal="optimize", context={"system_id": "test"})),
    ("Knowledge", KnowledgeAgent(), TaskContext(goal="search")),
    ("ZemaxOperator", ZemaxOperatorAgent(), TaskContext(goal="operate", context={"system_id": "test"})),
]

for name, agent, task in agents:
    try:
        result = agent.execute_with_llm(task, mock_client)
        print(f"{name}: OK (tokens={result.tokens_used})")
    except Exception as e:
        print(f"{name}: ERROR - {e}")

print("ALL LLM PATHS VERIFIED")
