"""KnowledgeAgent for OpticCopilot.

Uses LLM to formulate search queries, calls search_optical_knowledge via
ToolRegistry, and synthesizes results into a coherent answer with citations.
Refuses to answer without search results (answer_without_search safeguard).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import structlog

from opticcopilot.agents.base import (
    AgentResult,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.core.text_encoding import repair_mojibake_text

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
    "searching the knowledge base.\n"
    "7. Every factual paragraph or bullet must contain at least one citation "
    "copied exactly from the provided source IDs.\n"
    "8. If the user asks about CRA, answer specifically about chief ray angle; "
    "if the retrieved evidence does not directly address chief ray angle, say "
    "that the knowledge base evidence is indirect or insufficient."
)

_ANSWER_WITHOUT_SEARCH = (
    "I cannot answer this question without searching the optical knowledge base. "
    "Please ensure the search tool is available and try again."
)


class KnowledgeAgent:
    """Agent that searches optical knowledge and synthesizes answers with citations."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Return explicit degraded state when LLM is disabled.

        Args:
            task: TaskContext with the user's question as goal.

        Returns:
            AgentResult indicating that LLM is required for knowledge retrieval.
        """
        return AgentResult(
            success=False,
            errors=["KnowledgeAgent requires LLM — use execute_with_llm()"],
            data={
                "execution_mode": "degraded_llm_required",
                "warnings": [
                    "Knowledge answers must be synthesized from real knowledge search results; "
                    "no rule-based answer was produced."
                ],
            },
            messages=["Knowledge answer halted: LLM is required."],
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
            logger.info("knowledge_llm_required", reason="use_llm=False")
            return self._llm_required_result()

        registry = task.tool_registry
        if registry is None:
            logger.warning("knowledge_no_registry", reason="no_tool_registry")
            return LLMExecutionResult(
                thought_process="",
                tool_calls=[],
                final_response=_ANSWER_WITHOUT_SEARCH,
                tokens_used=0,
                cost=0.0,
                execution_mode="knowledge_search_unavailable",
                warnings=[
                    "ERROR: KnowledgeAgent has no tool registry; real knowledge search cannot run."
                ],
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
                execution_mode="llm_query_formulation_failed",
                warnings=[
                    "ERROR: KnowledgeAgent LLM did not produce usable search queries."
                ],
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
                execution_mode="knowledge_no_results",
                warnings=[
                    "ERROR: Real knowledge search returned no usable results."
                ],
            )

        synthesis, synth_tokens, synth_cost = self._synthesize_answer(
            task, llm_client, search_results
        )
        if synthesis == _ANSWER_WITHOUT_SEARCH:
            return LLMExecutionResult(
                thought_process=(
                    f"Formulated queries: {queries}. Retrieved "
                    f"{len(search_results)} results. LLM synthesis failed."
                ),
                tool_calls=total_tool_calls,
                final_response=(
                    "Knowledge answer halted: LLM synthesis failed after real "
                    "knowledge search. No rule-based or fabricated answer was produced."
                ),
                tokens_used=query_tokens + synth_tokens,
                cost=query_cost + synth_cost,
                execution_mode="llm_synthesis_failed_halted",
                warnings=[
                    "ERROR: KnowledgeAgent LLM synthesis failed after real search."
                ],
            )
        validation_error = _citation_validation_error(synthesis, search_results)
        if validation_error:
            repaired, repair_tokens, repair_cost = self._repair_citations(
                task,
                llm_client,
                search_results,
                synthesis,
                validation_error,
            )
            synth_tokens += repair_tokens
            synth_cost += repair_cost
            repair_error = _citation_validation_error(repaired, search_results)
            if repair_error:
                warning = (
                    "ERROR: KnowledgeAgent LLM produced unsupported citations. "
                    f"{repair_error}"
                )
                evidence_summary = _build_citation_safe_evidence_summary(
                    task.goal,
                    search_results,
                    validation_error=repair_error,
                )
                return LLMExecutionResult(
                    thought_process=(
                        f"Formulated queries: {queries}. Retrieved "
                        f"{len(search_results)} results. Citation validation failed; "
                        "returned citation-safe evidence summary."
                    ),
                    tool_calls=total_tool_calls,
                    final_response=evidence_summary,
                    tokens_used=query_tokens + synth_tokens,
                    cost=query_cost + synth_cost,
                    execution_mode="citation_safe_evidence_summary",
                    warnings=[warning],
                    data={
                        "queries": queries,
                        "search_results": _normalize_search_results(search_results),
                    },
                )
            synthesis = repaired

        relevance_error = _answer_relevance_error(task.goal, synthesis)
        if relevance_error:
            warning = (
                "ERROR: KnowledgeAgent LLM answer did not address the requested "
                f"optical concept. {relevance_error}"
            )
            evidence_summary = _build_citation_safe_evidence_summary(
                task.goal,
                search_results,
                validation_error=relevance_error,
            )
            return LLMExecutionResult(
                thought_process=(
                    f"Formulated queries: {queries}. Retrieved "
                    f"{len(search_results)} results. Answer relevance validation "
                    "failed; returned citation-safe evidence summary."
                ),
                tool_calls=total_tool_calls,
                final_response=evidence_summary,
                tokens_used=query_tokens + synth_tokens,
                cost=query_cost + synth_cost,
                execution_mode="citation_safe_evidence_summary",
                warnings=[warning],
                data={
                    "queries": queries,
                    "search_results": _normalize_search_results(search_results),
                },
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
            data={
                "queries": queries,
                "search_results": _normalize_search_results(search_results),
            },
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
            {"role": "user", "content": _expand_domain_acronyms(task.goal)},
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
                "content": f"[source: {r.get('id', '')}] {r.get('content', '')[:max_content_len]}",
            })
        allowed_ids = [item["id"] for item in limited_results if item.get("id")]

        results_text = json.dumps(limited_results, indent=2, ensure_ascii=False)
        user_content = (
            f"User question: {_expand_domain_acronyms(task.goal)}\n\n"
            f"Allowed source IDs: {allowed_ids}\n\n"
            f"Search results:\n{results_text}\n\n"
            "Please synthesize the above results into a clear answer. "
            "Use only citations copied exactly from Allowed source IDs."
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

        content = repair_mojibake_text(response.get("content", ""))
        tokens = response.get("tokens", 0) or 0
        cost = response.get("cost", 0.0) or 0.0
        return content, tokens, cost

    def _repair_citations(
        self,
        task: TaskContext,
        llm_client: Any,
        search_results: list[dict],
        draft_answer: str,
        validation_error: str,
    ) -> tuple[str, int, float]:
        """Ask the LLM to rewrite an answer using only retrieved source IDs."""
        allowed_ids = [str(item.get("id", "")) for item in search_results if item.get("id")]
        limited_results = [
            {
                "id": item.get("id", ""),
                "category": item.get("category", ""),
                "content": str(item.get("content", ""))[:1200],
            }
            for item in search_results[:5]
        ]
        messages = [
            {
                "role": "system",
                "content": (
                    _SYNTHESIS_SYSTEM_PROMPT
                    + "\n\nCitation repair rule: every citation must use exactly "
                    f"one of these source IDs: {allowed_ids}. If evidence is "
                    "insufficient, say so clearly using only citations to the "
                    "retrieved sources. Every bullet must end with [source: exact_id]."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"User question: {_expand_domain_acronyms(task.goal)}\n\n"
                    f"Retrieved results:\n{json.dumps(limited_results, ensure_ascii=False, indent=2)}\n\n"
                    f"Invalid draft answer:\n{draft_answer}\n\n"
                    f"Validation error: {validation_error}\n\n"
                    "Rewrite the answer using only the retrieved source IDs."
                ),
            },
        ]
        try:
            response = llm_client.complete(messages=messages)
        except Exception as exc:
            logger.warning("knowledge_citation_repair_failed", error=str(exc))
            return "", 0, 0.0
        return (
            repair_mojibake_text(response.get("content", "")),
            response.get("tokens", 0) or 0,
            response.get("cost", 0.0) or 0.0,
        )

    def _llm_required_result(self) -> LLMExecutionResult:
        """Return a non-answer that explicitly requires LLM execution."""
        return LLMExecutionResult(
            thought_process="LLM disabled; no knowledge answer produced.",
            tool_calls=[],
            final_response=(
                "Knowledge answer halted: LLM query formulation and synthesis are required. "
                "No rule-based or fabricated answer was produced."
            ),
            tokens_used=0,
            cost=0.0,
            execution_mode="degraded_llm_required",
            warnings=[
                "ERROR: KnowledgeAgent use_llm=False; rule-based knowledge fallback is disabled."
            ],
        )


def _expand_domain_acronyms(text: str) -> str:
    """Disambiguate common optical acronyms before query formulation."""
    if re.search(r"\bCRA\b", text, flags=re.IGNORECASE):
        return (
            f"{text}\n\nOptical acronym note: CRA means chief ray angle in "
            "lens design unless the user explicitly says chromatic aberration."
        )
    return text


def _normalize_search_results(search_results: list[dict]) -> list[dict]:
    entries: list[dict] = []
    for item in search_results:
        metadata = item.get("metadata", {}) if isinstance(item.get("metadata"), dict) else {}
        title = (
            metadata.get("title")
            or metadata.get("document_title")
            or metadata.get("source_title")
            or item.get("title")
            or item.get("source")
            or item.get("id")
        )
        entries.append(
            {
                "id": str(item.get("id", "")),
                "title": str(title or ""),
                "content": str(item.get("content", "")),
                "score": item.get("score"),
                "source": item.get("source", ""),
                "category": item.get("category", ""),
                "metadata": metadata,
            }
        )
    return entries


def _citation_validation_error(answer: str, search_results: list[dict]) -> str | None:
    """Return an error when an answer cites missing or fabricated source IDs."""
    allowed = {str(item.get("id", "")) for item in search_results if item.get("id")}
    cited = set(re.findall(r"\[source:\s*([^\]]+)\]", answer or "", flags=re.IGNORECASE))
    cited = {item.strip() for item in cited if item.strip()}
    if not cited:
        return "No valid source citations were present in the synthesized answer."
    invalid = sorted(cited - allowed)
    if invalid:
        return f"Unsupported citation IDs: {invalid}. Allowed IDs: {sorted(allowed)}."
    return None


def _answer_relevance_error(question: str, answer: str) -> str | None:
    """Return an error when the answer dodges a required optical term."""
    if re.search(r"\bCRA\b", question, flags=re.IGNORECASE):
        if not re.search(r"\bCRA\b|chief ray angle", answer or "", flags=re.IGNORECASE):
            return (
                "The user asked about CRA (chief ray angle), but the synthesized "
                "answer did not mention CRA or chief ray angle."
            )
    return None


def _build_citation_safe_evidence_summary(
    question: str,
    search_results: list[dict],
    *,
    validation_error: str,
) -> str:
    """Build an explicit degraded answer from real retrieved excerpts only."""
    lines = [
        "Knowledge answer degraded: the LLM failed citation validation, so this "
        "is an evidence-only summary from real knowledge search results.",
        "",
    ]
    if re.search(r"\bCRA\b", question, flags=re.IGNORECASE):
        lines.append(
            "The question asks about CRA, interpreted as chief ray angle. "
            "If the retrieved entries are indirect, treat them as supporting "
            "lens-design context rather than a complete CRA recipe."
        )
        lines.append("")
    for item in search_results[:3]:
        source_id = str(item.get("id", "")).strip()
        content = " ".join(repair_mojibake_text(str(item.get("content", ""))).split())
        excerpt = content[:360].rstrip()
        if source_id and excerpt:
            lines.append(f"- {excerpt} [source: {source_id}]")
    lines.append("")
    lines.append(f"Citation validation note: {validation_error}")
    return "\n".join(lines)
