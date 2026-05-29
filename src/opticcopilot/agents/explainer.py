"""Design Decision Explainability engine.

Generates natural language explanations for every design decision,
enabling the AI to communicate its reasoning like a Chief Optical Designer.
"""

from __future__ import annotations


def explain_decision(decision_type: str, context: dict, result: dict) -> str:
    """Generate a natural language explanation for a design decision.

    Args:
        decision_type: One of 'lens_form', 'surface_count', 'glass_choice',
            'merit_weights', 'optimization_strategy'.
        context: The requirements and constraints that informed the decision.
        result: The actual decision that was made.

    Returns:
        A human-readable explanation string.
    """
    explanations = {
        "lens_form": _explain_lens_form,
        "glass_choice": _explain_glass_choice,
        "merit_weights": _explain_merit_weights,
        "optimization_strategy": _explain_optimization_strategy,
    }
    explainer = explanations.get(decision_type, _explain_generic)
    return explainer(context, result)


def _explain_lens_form(context: dict, result: dict) -> str:
    form = result.get("form", "unknown")
    fov = context.get("fov")
    efl = context.get("efl")
    f_number = context.get("f_number")
    rationale = result.get("rationale", "")

    parts = []
    if form == "inverted_telephoto":
        parts.append(
            f"I chose an inverted telephoto form because the wide FOV ({fov}°) "
            "requires a back focal length longer than the effective focal length."
        )
    elif form == "double_gauss":
        parts.append(
            f"I selected the Double Gauss form — it provides excellent correction "
            f"for a {fov}° field with good symmetry, reducing coma and distortion."
        )
    elif form == "cooke_triplet":
        parts.append(
            f"The Cooke Triplet is ideal for this {efl}mm design. With just 3 "
            "elements, it provides sufficient degrees of freedom to correct all "
            "primary aberrations while keeping the design simple."
        )
    elif form == "telephoto":
        parts.append(
            f"A telephoto form was chosen because the long EFL ({efl}mm) requires "
            "a compact physical length. The telephoto ratio reduces TTL significantly."
        )
    elif form == "petzval":
        parts.append(
            f"The Petzval form suits this fast F/{f_number} design — its separated "
            "doublet design achieves high speed with good correction on-axis."
        )

    if rationale and rationale not in " ".join(parts):
        parts.append(rationale)
    return " ".join(parts) if parts else f"Selected {form} lens form based on requirements."


def _explain_glass_choice(context: dict, result: dict) -> str:
    glasses = result.get("glasses", [])
    parts = ["Material choices:"]

    for g in glasses:
        if isinstance(g, dict):
            glass = g.get("glass", g.get("name", ""))
            reason = g.get("reason", "")
            parts.append(f"- {glass}: {reason}")
        else:
            parts.append(f"- {g}")

    if len(parts) == 1:
        parts.append("Standard crown/flint pair for chromatic correction.")
    return "\n".join(parts)


def _explain_merit_weights(context: dict, result: dict) -> str:
    operands = result.get("operands", {})
    parts = ["Merit function weights were set based on requirement priorities:"]
    for name, weight in list(operands.items())[:5]:
        parts.append(f"- {name}: weight={weight}")
    if not operands:
        parts.append("Default weights applied for balanced optimization.")
    return "\n".join(parts)


def _explain_optimization_strategy(context: dict, result: dict) -> str:
    strategy = result.get("strategy", "local")
    if strategy == "mtf_first":
        return (
            "Strategy: Optimize MTF first, then add distortion and CRA constraints. "
            "This prioritizes resolution before controlling field-dependent aberrations."
        )
    elif strategy == "balanced":
        return (
            "Strategy: Balanced optimization — all operands optimized simultaneously "
            "for a well-rounded solution."
        )
    return f"Strategy: {strategy} optimization selected based on design requirements."


def _explain_generic(context: dict, result: dict) -> str:
    return f"Decision made: {result}. Context: {context}."
