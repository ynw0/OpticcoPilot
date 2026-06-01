"""LensArchitectAgent for OpticCopilot.

Selects an appropriate lens form from optical specifications using an LLM
with knowledge-base context, and provides a rule-based fallback.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from opticcopilot.agents.base import (
    AgentResult,
    LLMExecutionResult,
    TaskContext,
)

logger = structlog.get_logger(__name__)

LENS_ARCHITECT_SYSTEM_PROMPT = (
    "You are an expert optical lens architect. "
    "Your task is to recommend the most suitable classical lens form "
    "given a set of optical specifications. "
    "Consider focal length, f-number, field of view, and sensor size. "
    "Available lens forms include: Double Gauss, Tessar, Cooke Triplet, "
    "Telephoto, Reverse Telephoto, Petzval, Doublet, Singlet, and others. "
    "Respond with a JSON object containing:\n"
    "- recommended_form: str (name of the lens form)\n"
    "- element_count: int (number of elements)\n"
    "- starting_prescription: str (brief description of starting layout)\n"
    "- reasoning: str (why this form was chosen)\n"
    "- knowledge_references: list[str] (titles or IDs of knowledge base entries referenced)\n"
    "Be concise and technically accurate."
)


def _build_user_prompt(
    specs: dict[str, Any],
    kb_context: list[dict],
    similar_cases: list[dict] | None = None,
) -> str:
    """Build the user prompt from specs and knowledge base context."""
    lines = [
        "Optical Specifications:",
        f"  Focal Length: {specs.get('focal_length', 'unknown')} mm",
        f"  F-number: {specs.get('f_number', 'unknown')}",
        f"  Field of View: {specs.get('fov', 'unknown')} degrees",
        f"  Sensor Size: {specs.get('sensor_size', 'unknown')} mm (diagonal or width)",
    ]

    if kb_context:
        lines.append("")
        lines.append("Relevant Knowledge Base Entries:")
        for entry in kb_context:
            title = entry.get("title", entry.get("id", "unknown"))
            snippet = entry.get("content", entry.get("snippet", ""))[:300]
            lines.append(f"  - {title}: {snippet}")

    if similar_cases:
        lines.append("")
        lines.append("Similar Historical Lens Cases:")
        for case in similar_cases:
            name = case.get("name", "unknown")
            case_data = case.get("case", {})
            merit = case.get("merit", {})
            snippet = f"form={case_data.get('form', 'unknown')}, "
            snippet += f"efl={case_data.get('efl', 'unknown')}, "
            snippet += f"f_number={case_data.get('f_number', 'unknown')}"
            lines.append(f"  - {name}: {snippet}")
            if merit:
                lines.append(f"    Merit config: {json.dumps(merit, indent=2)[:200]}")

    lines.append("")
    lines.append(
        "Recommend the best lens form and provide a starting prescription. "
        "Respond in JSON format only."
    )
    return "\n".join(lines)


def _parse_recommendation(content: str) -> dict[str, Any]:
    """Parse JSON recommendation from LLM response content."""
    try:
        if "```json" in content:
            json_block = content.split("```json")[1].split("```")[0]
            return json.loads(json_block.strip())
        elif "```" in content:
            json_block = content.split("```")[1].split("```")[0]
            return json.loads(json_block.strip())
        else:
            return json.loads(content)
    except (json.JSONDecodeError, IndexError):
        logger.warning(
            "json_parse_failed",
            agent="LensArchitectAgent",
            content=content[:200],
        )
        return {}


def _rule_based_fallback(specs: dict[str, Any]) -> dict[str, Any]:
    """Return a heuristic lens form recommendation based on specs."""
    focal_length = specs.get("focal_length", 50.0)
    f_number = specs.get("f_number", 4.0)
    fov = specs.get("fov", 40.0)
    lens_type = specs.get("lens_type", "")

    if lens_type in {"cassegrain", "newtonian", "ritchey_chretien", "catadioptric"}:
        subtype = str(lens_type).replace("_", " ").title()
        return {
            "recommended_form": lens_type,
            "element_count": 2 if lens_type in {"cassegrain", "newtonian"} else 3,
            "starting_prescription": (
                "Reflective design must start from a real Zemax mirror "
                "prescription with MIRROR surfaces and verified ray trace."
            ),
            "reasoning": (
                f"The request explicitly names a {subtype} reflective form. "
                "OpticCopilot should use a real reflective .zmx starting point "
                "instead of substituting a refractive approximation."
            ),
            "knowledge_references": [],
        }

    if lens_type in ("cemented_doublet", "doublet"):
        return {
            "recommended_form": "Cemented Doublet",
            "element_count": 2,
            "starting_prescription": (
                "Positive crown element cemented to a negative flint element, "
                "three refracting surfaces, stop ahead of the objective"
            ),
            "reasoning": (
                "The requested cemented doublet form is a standard achromatic "
                "objective starting point for narrow-field telescope designs."
            ),
            "knowledge_references": [],
        }

    if f_number <= 2.0:
        return {
            "recommended_form": "Double Gauss",
            "element_count": 6,
            "starting_prescription": (
                "Symmetric about stop, two thick meniscus elements "
                "near stop, high-index crown and flint glasses, "
                "split positive elements for speed"
            ),
            "reasoning": (
                "Low f-number (high speed) demands excellent spherical "
                "aberration and coma correction; Double Gauss is the "
                "classic high-speed solution."
            ),
            "knowledge_references": [],
        }

    if focal_length > 100 and fov < 20:
        return {
            "recommended_form": "Telephoto",
            "element_count": 4,
            "starting_prescription": (
                "Positive front group (doublet) + negative rear group, "
                "long back focal length, compact physical length"
            ),
            "reasoning": (
                "Long focal length with narrow FOV benefits from telephoto "
                "construction to reduce overall system length."
            ),
            "knowledge_references": [],
        }

    if focal_length < 35 and fov > 60:
        return {
            "recommended_form": "Reverse Telephoto",
            "element_count": 6,
            "starting_prescription": (
                "Negative front group + positive rear group, "
                "long back focal length for mirror clearance, "
                "strong negative meniscus front element"
            ),
            "reasoning": (
                "Short focal length and wide FOV require reverse telephoto "
                "to achieve adequate back focal length and control distortion."
            ),
            "knowledge_references": [],
        }

    if f_number <= 4.0 and fov <= 45:
        return {
            "recommended_form": "Tessar",
            "element_count": 4,
            "starting_prescription": (
                "Front positive crown doublet + rear negative flint meniscus, "
                "stop between second and third surfaces, "
                "compact four-element design"
            ),
            "reasoning": (
                "Tessar offers a good balance of correction and simplicity "
                "for moderate apertures and moderate fields of view."
            ),
            "knowledge_references": [],
        }

    return {
        "recommended_form": "Cooke Triplet",
        "element_count": 3,
        "starting_prescription": (
            "Positive front element + negative central element "
            "+ positive rear element, stop at central negative element, "
            "bend radii to balance Petzval sum and astigmatism"
        ),
        "reasoning": (
            "Cooke Triplet is a versatile starting point for general-purpose "
            "designs with reasonable aperture and field."
        ),
        "knowledge_references": [],
    }


class LensArchitectAgent:
    """Agent that recommends lens forms from optical specifications."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute lens form recommendation.

        Routes to LLM when ``use_llm=True``, otherwise uses rule-based fallback.

        Args:
            task: TaskContext with specs in context or context["specs"].

        Returns:
            AgentResult with recommendation in data.
        """
        specs = task.context.get("specs", {})
        if not specs and any(
            k in task.context for k in ("focal_length", "f_number", "fov", "sensor_size", "efl")
        ):
            specs = task.context

        if not specs:
            return AgentResult(
                success=False,
                errors=["No optical specs found in task.context['specs']"],
                messages=["Cannot recommend lens form without specifications."],
            )

        if task.use_llm:
            try:
                from opticcopilot.core.llm import get_llm_client
                llm_result = self.execute_with_llm(task, get_llm_client())
                try:
                    data = json.loads(llm_result.final_response)
                except (json.JSONDecodeError, TypeError):
                    data = {}
                required_keys = {"recommended_form", "element_count", "starting_prescription"}
                if required_keys.issubset(data.keys()):
                    return AgentResult(
                        success=True,
                        data=data,
                        messages=[
                            f"LLM recommendation: {data['recommended_form']} "
                            f"({data['element_count']} elements)"
                        ],
                    )
            except Exception as exc:
                logger.error(
                    "llm_execution_failed", agent="LensArchitectAgent", error=str(exc)
                )

        recommendation = _rule_based_fallback(specs)

        return AgentResult(
            success=True,
            data=recommendation,
            messages=[
                f"Rule-based recommendation: {recommendation['recommended_form']} "
                f"({recommendation['element_count']} elements)"
            ],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """LLM-based lens form recommendation with knowledge base context.

        Args:
            task: TaskContext with specs and optional llm_context / context.
            llm_client: Client with a ``complete(messages) -> dict`` method.

        Returns:
            LLMExecutionResult with parsed recommendation.
        """
        specs = task.context.get("specs", {})
        if not specs and any(
            k in task.context for k in ("focal_length", "f_number", "fov", "sensor_size", "efl")
        ):
            specs = task.context

        if not specs:
            return LLMExecutionResult(
                thought_process="Missing specifications in task context.",
                final_response=json.dumps({
                    "recommended_form": "",
                    "element_count": 0,
                    "starting_prescription": "",
                    "reasoning": "No specs provided.",
                    "knowledge_references": [],
                }),
            )

        kb_context: list[dict] = []
        if task.llm_context:
            kb_context = task.llm_context.get("knowledge_entries", [])
        if not kb_context and task.context:
            kb_context = task.context.get("knowledge_entries", [])

        similar_cases: list[dict] = []
        if task.tool_registry is not None:
            try:
                cases_result = task.tool_registry.call(
                    "search_lens_cases",
                    specs={
                        "focal_length": specs.get("focal_length"),
                        "f_number": specs.get("f_number"),
                        "fov": specs.get("fov"),
                    },
                )
                if cases_result.success:
                    similar_cases = cases_result.data.get("cases", []) if cases_result.data else []
            except Exception as exc:
                logger.warning(
                    "search_lens_cases_failed",
                    agent="LensArchitectAgent",
                    error=str(exc),
                )

        user_prompt = _build_user_prompt(specs, kb_context, similar_cases)
        messages = [
            {"role": "system", "content": LENS_ARCHITECT_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        try:
            response = llm_client.complete(messages=messages)
        except Exception as exc:
            logger.error("llm_call_failed", agent="LensArchitectAgent", error=str(exc))
            fallback = _rule_based_fallback(specs)
            return LLMExecutionResult(
                thought_process=(
                    f"ERROR: Lens architect LLM failed ({exc}); "
                    "rule-based fallback recommendation is not confirmed."
                ),
                final_response=json.dumps(fallback),
                execution_mode="rule_based_fallback",
                warnings=[
                    f"ERROR: Lens architect LLM failed; used rule-based fallback: {exc}"
                ],
            )

        content = response.get("content", "")
        tokens_used = response.get("tokens", 0)
        cost = response.get("cost", 0.0)

        parsed = _parse_recommendation(content)

        required_keys = {"recommended_form", "element_count", "starting_prescription"}
        if not required_keys.issubset(parsed.keys()):
            fallback = _rule_based_fallback(specs)
            thought = (
                "LLM response did not contain a valid JSON recommendation. "
                f"Raw content: {content[:200]}. Using rule-based fallback."
            )
            return LLMExecutionResult(
                thought_process=thought,
                final_response=json.dumps(fallback),
                tokens_used=tokens_used,
                cost=cost,
                execution_mode="invalid_llm_response_fallback",
                warnings=[
                    "ERROR: Lens architect LLM returned invalid JSON; used rule-based fallback."
                ],
            )

        if "knowledge_references" not in parsed:
            parsed["knowledge_references"] = []

        if not parsed.get("knowledge_references") and kb_context:
            first_ref = kb_context[0].get("title", kb_context[0].get("id", "unknown"))
            parsed["knowledge_references"] = [first_ref]

        thought = (
            f"Analyzed specs: {specs}. "
            f"Selected form '{parsed['recommended_form']}' based on "
            f"focal_length={specs.get('focal_length')}, f_number={specs.get('f_number')}, "
            f"fov={specs.get('fov')}, sensor_size={specs.get('sensor_size')}."
        )
        if similar_cases:
            case_names = [c.get("name", "unknown") for c in similar_cases]
            thought += f" Referenced similar cases: {case_names}."
        if parsed.get("knowledge_references"):
            thought += (
                f" Referenced knowledge base entries: {parsed['knowledge_references']}."
            )

        return LLMExecutionResult(
            thought_process=thought,
            final_response=json.dumps(parsed),
            tokens_used=tokens_used,
            cost=cost,
            execution_mode="llm",
        )

    # ------------------------------------------------------------------
    # AI Reasoning helpers (rule-based, no LLM calls)
    # ------------------------------------------------------------------

    @staticmethod
    def _reason_lens_form(requirements: dict) -> dict:
        """Intelligently select lens form from optical requirements.

        Args:
            requirements: Dict with optional keys: ``fov`` (degrees),
                ``f_number`` (F/#), ``efl`` (effective focal length, mm).

        Returns:
            ``{"form": str, "rationale": str, "confidence": float}``.
            Always returns a valid recommendation; defaults to
            ``"cooke_triplet"`` when requirements are empty or ambiguous.
        """
        fov: float = float(requirements.get("fov", 0) or 0)
        f_number: float = float(requirements.get("f_number", 0) or 0)
        efl: float = float(requirements.get("efl", 0) or 0)
        lens_type = str(requirements.get("lens_type", "") or "")

        if lens_type in ("cemented_doublet", "doublet"):
            return {
                "form": "cemented_doublet",
                "rationale": (
                    "The requirement explicitly requests a cemented doublet; "
                    "use a crown/flint achromatic objective as the starting form."
                ),
                "confidence": 0.95,
            }

        # Wide-angle: inverted telephoto (retrofocus) for FOV > 60°
        if fov > 60:
            return {
                "form": "inverted_telephoto",
                "rationale": (
                    f"FOV={fov}° exceeds 60°; inverted telephoto (retrofocus) "
                    "provides the necessary back focal length for mirror clearance "
                    "and controls distortion with a negative front group."
                ),
                "confidence": 0.85 if fov > 75 else 0.7,
            }

        # Narrow FOV + long EFL → telephoto
        if (fov > 0 and fov < 20) or efl > 80:
            return {
                "form": "telephoto",
                "rationale": (
                    f"With FOV={fov}° and EFL={efl} mm, a telephoto design "
                    "reduces overall system length by placing the rear principal "
                    "plane behind the last element, while maintaining narrow-field "
                    "performance."
                ),
                "confidence": 0.9 if (fov < 20 and efl > 80) else 0.65,
            }

        # Fast lens (f_number < 2.0) → Petzval or Double Gauss
        if f_number > 0 and f_number < 2.0:
            return {
                "form": "petzval",
                "rationale": (
                    f"Fast aperture (f/{f_number}) benefits from a Petzval layout: "
                    "the separated positive groups reduce higher-order spherical "
                    "aberration and allow a large aperture with good central sharpness."
                ),
                "confidence": 0.75 if f_number <= 1.4 else 0.6,
            }

        # Moderate wide angle (FOV > 40°) → Double Gauss
        if fov > 40:
            return {
                "form": "double_gauss",
                "rationale": (
                    f"FOV={fov}° is a moderate wide-angle; the symmetric "
                    "Double Gauss provides excellent correction of coma, "
                    "astigmatism, and field curvature for standard to wide fields."
                ),
                "confidence": 0.8,
            }

        # Default → Cooke Triplet (simple, general-purpose)
        return {
            "form": "cooke_triplet",
            "rationale": (
                "No strongly discriminating requirement found; the Cooke Triplet "
                "is a versatile three-element form well-suited to general-purpose "
                "designs with reasonable apertures and fields."
            ),
            "confidence": 0.6,
        }

    @staticmethod
    def _reason_glass(requirements: dict, lens_form: str) -> list[dict]:
        """Recommend optical glasses for each surface pair.

        Args:
            requirements: Dict with optional keys: ``fov``, ``f_number``,
                ``efl``.
            lens_form: The lens form name as returned by
                :meth:`_reason_lens_form`.

        Returns:
            List of dicts ``[{"surface": int, "glass": str, "reason": str}, ...]``.
            Always returns a valid (non-empty) list; defaults to a basic
            BK7/SF2 crown-flint achromatic pair.
        """
        fov: float = float(requirements.get("fov", 0) or 0)
        f_number: float = float(requirements.get("f_number", 0) or 0)
        lens_type = str(requirements.get("lens_type", "") or "")

        if lens_type in ("cemented_doublet", "doublet") or lens_form in (
            "cemented_doublet",
            "doublet",
            "Cemented Doublet",
        ):
            return [
                {
                    "surface": 1,
                    "glass": "N-BK7",
                    "reason": "Crown glass for the positive front element of an achromatic doublet.",
                },
                {
                    "surface": 2,
                    "glass": "N-F2",
                    "reason": "Flint glass paired with crown to correct axial colour across F, d, and C lines.",
                },
            ]

        # --- Fast lens: low-dispersion glasses to control chromatic focal shift ---
        if f_number > 0 and f_number < 2.0:
            return [
                {
                    "surface": 1,
                    "glass": "FK5",
                    "reason": (
                        "Low-dispersion fluor-crown minimises chromatic focal "
                        "shift at fast apertures (f/{:.1f}); high Abbe number "
                        "reduces secondary spectrum."
                    ).format(f_number),
                },
                {
                    "surface": 2,
                    "glass": "N-F2",
                    "reason": (
                        "Moderate-index flint paired with FK5 forms a colour-"
                        "corrected fast doublet with minimal spherochromatism."
                    ),
                },
            ]

        # --- Wide-angle: high-index glasses to reduce field curvature ---
        if lens_form in ("inverted_telephoto", "wide_angle") or fov > 60:
            return [
                {
                    "surface": 1,
                    "glass": "LaSFN9",
                    "reason": (
                        "High-index lanthanum flint (n_d ≈ 1.85) reduces "
                        "Petzval sum and field curvature, critical for "
                        "wide-angle designs where flat-field performance "
                        "is required."
                    ),
                },
                {
                    "surface": 2,
                    "glass": "SF11",
                    "reason": (
                        "Dense flint with high dispersion (V_d ≈ 25) "
                        "pairs with LaSFN9 to correct lateral colour in "
                        "the wide field while maintaining a compact layout."
                    ),
                },
            ]

        # --- Default: crown/flint achromatic pair (BK7 + SF2) ---
        return [
            {
                "surface": 1,
                "glass": "BK7",
                "reason": (
                    "Borosilicate crown (n_d ≈ 1.517, V_d ≈ 64.2) is the "
                    "standard choice for general-purpose positive elements: "
                    "good transmission, low cost, and well-characterised."
                ),
            },
            {
                "surface": 2,
                "glass": "SF2",
                "reason": (
                    "Medium-dispersion flint (n_d ≈ 1.648, V_d ≈ 33.8) "
                    "completes an achromatic crown/flint pair, correcting "
                    "primary axial colour for the nominal design wavelength."
                ),
            },
        ]
