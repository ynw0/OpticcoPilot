"""KnowledgeAgent for OpticCopilot.

Uses LLM to formulate search queries, calls search_optical_knowledge via
ToolRegistry, and synthesizes results into a coherent answer with citations.
Refuses to answer without search results (answer_without_search safeguard).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog

from opticcopilot.agents.base import (
    AgentResult,
    LLMExecutionResult,
    TaskContext,
)

logger = structlog.get_logger(__name__)

_QUERY_FORMULATION_SYSTEM_PROMPT = (
    "You are an expert optical engineering research assistant. "
    "Your task is to formulate effective search queries based on a user's question. "
    "Given the user's question, produce 1 to 3 concise search queries that will help "
    "find relevant information in an optical engineering knowledge base.\n\n"
    "Respond with a JSON object in this exact format:\n"
    '{"queries": ["query 1", "query 2", "query 3"]}\n\n'
    "Rules:\n"
    "1. Each query should be specific and targeted to optical engineering.\n"
    "2. Use technical terminology appropriate for Zemax OpticStudio and lens design.\n"
    "3. Do not include explanatory text outside the JSON object.\n"
    "4. If the question is vague, produce broader queries.\n"
    "5. Always return at least one query."
)

_SYNTHESIS_SYSTEM_PROMPT = (
    "You are an expert optical engineering research assistant. "
    "Synthesize the provided search results into a clear, accurate, and well-cited answer.\n\n"
    "Rules:\n"
    "1. Base your answer ONLY on the provided search results. Do not use prior knowledge.\n"
    "2. Cite sources using [source: <id>] format after each claim.\n"
    "3. If results are insufficient to answer the question, say so clearly.\n"
    "4. Keep the answer concise but technically accurate.\n"
    "5. Do not fabricate information or citations.\n"
    "6. If no relevant results are found, state that you cannot answer without "
    "searching the knowledge base."
)

_ANSWER_WITHOUT_SEARCH = (
    "I cannot answer this question without searching the optical knowledge base. "
    "Please ensure the search tool is available and try again."
)


class KnowledgeAgent:
    """Agent that searches optical knowledge and synthesizes answers with citations."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Rule-based fallback: search is required but LLM is disabled.

        Args:
            task: TaskContext with the user's question as goal.

        Returns:
            AgentResult indicating that LLM is required for knowledge retrieval.
        """
        return AgentResult(
            success=False,
            errors=["KnowledgeAgent requires LLM — use execute_with_llm()"],
            data={},
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute knowledge retrieval with LLM query formulation and synthesis.

        Steps:
        1. Use LLM to formulate search queries from task.goal.
        2. Call search_optical_knowledge via ToolRegistry for each query.
        3. Use LLM to synthesize results into a coherent answer with citations.
        4. Refuse to answer if no search results are available.

        Args:
            task: TaskContext with goal (user's question), tool_registry, and use_llm flag.
            llm_client: Client for LLM calls (e.g., LLMClient).

        Returns:
            LLMExecutionResult with synthesized answer and citation metadata.
        """
        if not task.use_llm:
            logger.info("knowledge_fallback_rule_based", reason="use_llm=False")
            return self._fallback_to_rule_based(task)

        registry = task.tool_registry
        if registry is None:
            logger.warning("knowledge_no_registry", reason="no_tool_registry")
            return LLMExecutionResult(
                thought_process="",
                tool_calls=[],
                final_response=_ANSWER_WITHOUT_SEARCH,
                tokens_used=0,
                cost=0.0,
            )

        queries, query_tokens, query_cost = self._formulate_queries(task, llm_client)
        if not queries:
            logger.warning("knowledge_no_queries", reason="llm_returned_empty_queries")
            return LLMExecutionResult(
                thought_process="Failed to formulate search queries.",
                tool_calls=[],
                final_response=_ANSWER_WITHOUT_SEARCH,
                tokens_used=query_tokens,
                cost=query_cost,
            )

        search_results: list[dict] = []
        total_tool_calls: list[dict] = []
        for query in queries:
            try:
                tool_result = registry.call(
                    "search_optical_knowledge",
                    query=query,
                    n_results=5,
                )
                total_tool_calls.append({
                    "name": "search_optical_knowledge",
                    "arguments": {"query": query, "n_results": 5},
                })
                if tool_result.success and tool_result.data:
                    results_data = tool_result.data.get("results", [])
                    search_results.extend(results_data)
                else:
                    logger.warning(
                        "knowledge_search_failed",
                        query=query,
                        error=tool_result.error,
                    )
            except Exception as exc:
                logger.warning(
                    "knowledge_search_exception",
                    query=query,
                    error=str(exc),
                )

        if not search_results:
            logger.warning("knowledge_no_results", reason="search_returned_empty")
            return LLMExecutionResult(
                thought_process=f"Formulated queries: {queries}. No results found.",
                tool_calls=total_tool_calls,
                final_response=_ANSWER_WITHOUT_SEARCH,
                tokens_used=query_tokens,
                cost=query_cost,
            )

        synthesis, synth_tokens, synth_cost = self._synthesize_answer(
            task, llm_client, search_results
        )

        total_tokens = query_tokens + synth_tokens
        total_cost = query_cost + synth_cost

        logger.info(
            "knowledge_llm_success",
            queries=len(queries),
            results=len(search_results),
            tokens=total_tokens,
            cost=total_cost,
        )

        thought = (
            f"Formulated queries: {queries}. "
            f"Retrieved {len(search_results)} results."
        )
        return LLMExecutionResult(
            thought_process=thought,
            tool_calls=total_tool_calls,
            final_response=synthesis,
            tokens_used=total_tokens,
            cost=total_cost,
        )

    def _load_skills_context(self) -> str:
        """Load skill files as context for query formulation."""
        skills_dir = Path(__file__).parents[2] / "skills"
        if not skills_dir.exists():
            return ""

        parts = []
        for skill_file in skills_dir.glob("*.md"):
            try:
                content = skill_file.read_text(encoding="utf-8")
                parts.append(f"--- {skill_file.name} ---\n{content[:800]}")
            except Exception:
                continue

        return "\n\n".join(parts)

    def _formulate_queries(
        self, task: TaskContext, llm_client: Any
    ) -> tuple[list[str], int, float]:
        """Use LLM to formulate search queries from the user's goal.

        Args:
            task: TaskContext with goal.
            llm_client: LLM client.

        Returns:
            Tuple of (list of queries, tokens_used, cost).
        """
        system_prompt = task.llm_context.get(
            "system_prompt", _QUERY_FORMULATION_SYSTEM_PROMPT
        )

        skills_context = self._load_skills_context()
        if skills_context:
            system_prompt = (
                f"{system_prompt}\n\n"
                f"Relevant optical engineering skills:\n{skills_context}"
            )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task.goal},
        ]

        try:
            response = llm_client.complete(messages=messages)
        except Exception as exc:
            logger.warning("knowledge_query_formulation_failed", error=str(exc))
            return [], 0, 0.0

        content = response.get("content", "")
        tokens = response.get("tokens", 0) or 0
        cost = response.get("cost", 0.0) or 0.0

        queries = self._parse_queries(content)
        return queries, tokens, cost

    def _parse_queries(self, content: str) -> list[str]:
        """Parse JSON queries from LLM response.

        Args:
            content: Raw LLM response string.

        Returns:
            List of query strings.
        """
        content = content.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict) and "queries" in parsed:
                queries = parsed["queries"]
                if isinstance(queries, list):
                    return [str(q).strip() for q in queries if str(q).strip()]
            if isinstance(parsed, list):
                return [str(q).strip() for q in parsed if str(q).strip()]
        except json.JSONDecodeError:
            pass

        lines = [line.strip("- *\"'").strip() for line in content.splitlines() if line.strip()]
        return [line for line in lines if line]

    def _synthesize_answer(
        self, task: TaskContext, llm_client: Any, search_results: list[dict]
    ) -> tuple[str, int, float]:
        """Use LLM to synthesize search results into a coherent answer.

        Args:
            task: TaskContext with goal.
            llm_client: LLM client.
            search_results: List of result dicts from search_optical_knowledge.

        Returns:
            Tuple of (synthesized answer, tokens_used, cost).
        """
        system_prompt = task.llm_context.get(
            "synthesis_system_prompt", _SYNTHESIS_SYSTEM_PROMPT
        )

        # Limit results to avoid exceeding LLM context window
        max_results = 5
        max_content_len = 1500
        limited_results = []
        for r in search_results[:max_results]:
            limited_results.append({
                "id": r.get("id", ""),
                "category": r.get("category", ""),
                "content": r.get("content", "")[:max_content_len],
            })

        results_text = json.dumps(limited_results, indent=2, ensure_ascii=False)
        user_content = (
            f"User question: {task.goal}\n\n"
            f"Search results:\n{results_text}\n\n"
            "Please synthesize the above results into a clear answer with citations."
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        try:
            response = llm_client.complete(messages=messages)
        except Exception as exc:
            logger.warning("knowledge_synthesis_failed", error=str(exc))
            return _ANSWER_WITHOUT_SEARCH, 0, 0.0

        content = response.get("content", "")
        tokens = response.get("tokens", 0) or 0
        cost = response.get("cost", 0.0) or 0.0
        return content, tokens, cost

    def _fallback_to_rule_based(self, task: TaskContext) -> LLMExecutionResult:
        """Fall back to rule-based execute() and wrap the result."""
        result = self.execute(task)
        return LLMExecutionResult(
            thought_process="Rule-based fallback: LLM disabled.",
            tool_calls=[],
            final_response=result.messages[0] if result.messages else _ANSWER_WITHOUT_SEARCH,
            tokens_used=0,
            cost=0.0,
        )
