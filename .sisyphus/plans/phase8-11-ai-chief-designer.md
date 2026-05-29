# OpticCopilot Phase 8–11 — AI Chief Optical Designer

## TL;DR
> **Vision**: Transform OpticCopilot from a tool-execution platform into an AI that *thinks like a Chief Optical Designer* — user states requirements, AI autonomously designs, reasons, optimizes, and learns.
> **Deliverables**: Real-time AI Lens Designer, AI Lens Reasoning Engine, Merit Function Intelligence, Optical Memory System.
> **Effort**: Extra Large | **Parallel**: YES — 4 Waves x 4 systems | **Critical Path**: Memory → Reasoning → Designer → Merit

---

## Context

### Current State
- 8 agents exist but use rule-based fallback (`use_llm=False` by default)
- LLM integration is wired but agents default to non-LLM path
- Knowledge base has vector search but no design memory persistence
- Merit templates are static JSON files — no intelligence
- Orchestrator handles sequential agent chains but no feedback loops

### Target State
User says: *"Design a 12mm F1.8 wide-angle lens for 1/2.3" sensor, CRA < 25°"*
System:
1. **Understands** requirements → extracts EFL, FOV, sensor constraints
2. **Reasons** about lens form → "This needs an inverted telephoto for wide angle"
3. **Recalls** similar designs from memory → "Found 3 Cooke triplet wide-angle cases"
4. **Designs** initial structure → selects surfaces, glasses, aperture
5. **Optimizes** with intelligent merit function → dynamically weights MTF/distortion/CRA
6. **Refines** iteratively → analyzes → identifies aberrations → adjusts → re-optimizes
7. **Reports** results with engineering reasoning → explains every design decision

---

## Work Objectives

### Core Objective
Build four interconnected AI systems that together enable autonomous optical design: Real-time AI Lens Designer, AI Lens Reasoning Engine, Merit Function Intelligence, and Optical Memory System — all orchestrated through a feedback-loop architecture that mimics how a Chief Optical Designer thinks and works.

### Concrete Deliverables
1. **Optical Memory System** (Phase 8) — SQLite-based design history with pattern extraction
2. **AI Lens Reasoning** (Phase 9) — Chain-of-thought reasoning in Lens Architect + Analysis agents
3. **AI Lens Designer** (Phase 10) — Autonomous design loop with refinement feedback
4. **Merit Function Intelligence** (Phase 11) — Dynamic merit from goals + learned from history
5. All 4 systems integrated into unified `ChiefDesigner` orchestrator

### Definition of Done
- [ ] User gives requirements text → system produces lens design with explanation
- [ ] Design is automatically optimized with intelligent merit function
- [ ] System explains WHY each design decision was made
- [ ] System recalls and references similar past designs
- [ ] Design quality improves over time (memory learns from successes/failures)
- [ ] 100% of existing tests still pass
- [ ] New tests for each system (target: 50+ new test cases)

### Must Have
- Autonomous requirements-to-design pipeline
- Chain-of-thought reasoning with explainability
- Dynamic merit function construction from goals
- Design history persistence with search/recall
- Iterative refinement loop (design → analyze → adjust → repeat)
- Integration with existing agent/tool/knowledge infrastructure

### Must NOT Have
- NO replacement of existing agents (extend, don't rewrite)
- NO new LLM provider requirements (use existing litellm)
- NO breaking changes to existing APIs
- NO GUI-based Zemax automation (stay ZOS-API)
- NO hardcoded rules replacing learned intelligence

---

## Architecture

```
User Requirement
       │
       ▼
┌─────────────────────────────────────────────────────┐
│                 Chief Optical Designer                │
│                                                       │
│  ┌─────────┐  ┌──────────┐  ┌──────────┐            │
│  │ Memory  │  │ Reasoning│  │  Merit   │            │
│  │ System  │◄─┤  Engine  ├─►│Function  │            │
│  └────┬────┘  └────┬─────┘  │Intelligen│            │
│       │            │        └────┬─────┘            │
│       │            ▼             │                   │
│       │    ┌──────────────┐      │                   │
│       └───►│ AI Lens      │◄─────┘                   │
│            │ Designer     │                          │
│            │ (Design Loop)│                          │
│            └──────┬───────┘                          │
│                   │                                   │
└───────────────────┼───────────────────────────────────┘
                    │
    ┌───────────────┼───────────────┐
    ▼               ▼               ▼
┌────────┐   ┌──────────┐   ┌──────────┐
│Planner │   │Zemax Op  │   │Analysis  │
│ Agent  │   │  Agent   │   │  Agent   │
└────────┘   └──────────┘   └──────────┘
```

---

## Execution Strategy

### Wave 1 — Optical Memory System (Foundation)
```
Task 1: Design History Database (SQLite schema + CRUD)
Task 2: Design Memory Store (save/load/search design records)
Task 3: Pattern Extraction Engine (extract rules from design history)
Task 4: Similarity Search (find similar past designs)
Task 5: Memory integration tests
```

### Wave 2 — AI Lens Reasoning Engine
```
Task 6: Lens Form Reasoning (inverted telephoto, double gauss, etc.)
Task 7: Aberration Reasoning (identify root causes from analysis)
Task 8: Material Selection Reasoning (glass choice logic)
Task 9: Design Decision Explainability (natural language explanations)
Task 10: Chain-of-thought pipeline in Lens Architect agent
```

### Wave 3 — AI Lens Designer (Real-time Loop)
```
Task 11: Requirements Parser (natural language → structured specs)
Task 12: Design Loop Controller (plan → execute → analyze → refine)
Task 13: Streaming Progress Feedback (SSE events for design stages)
Task 14: ChiefDesigner orchestrator (unified pipeline)
Task 15: Designer integration tests
```

### Wave 4 — Merit Function Intelligence
```
Task 16: Dynamic Merit Builder (goals → merit function)
Task 17: Adaptive Weight Tuning (feedback-driven weight adjustment)
Task 18: Learned Merit Templates (extract from successful designs)
Task 19: Multi-objective Strategy Selector
Task 20: Full pipeline integration tests
```

### Final Wave
```
F1: Plan Compliance Audit (oracle)
F2: Code Quality Review (unspecified-high)
F3: End-to-end Design QA (unspecified-high)
F4: Scope Fidelity Check (deep)
```

---

## TODOs

### Wave 1 — Optical Memory System

- [ ] 1. **Design History Database**

  **What to do**: Create `opticcopilot/memory/` module with:
  - `design_record.py` — Pydantic model for design records (requirements, lens structure, performance metrics, timestamp, success/failure)
  - `history_db.py` — SQLite CRUD operations (create, read, search, list, stats)
  - Schema: `designs` table with id, requirements_json, lens_json, metrics_json, status, created_at, updated_at

  **Category**: `deep` | **Wave**: 1 | **Blocks**: 2, 3, 4
  **Acceptance**: Can store and retrieve 1000 design records in <100ms
  **QA**: `python -c "from opticcopilot.memory.history_db import DesignHistoryDB; db = DesignHistoryDB(':memory:'); db.create(...); assert len(db.list()) == 1"`

- [ ] 2. **Design Memory Store**

  **What to do**: Create `memory/store.py` with `DesignMemory` class:
  - `remember(design_record)` — save to history
  - `recall(design_id)` — retrieve by ID
  - `forget(design_id)` — soft delete
  - `summarize()` — statistics (total designs, success rate, avg iterations)
  - Integration with existing `core/versioning.py`

  **Category**: `deep` | **Wave**: 1 | **Blocks**: 4, 5
  **Acceptance**: Full CRUD with 100 record test
  **QA**: Create 100 designs, recall each, verify all fields intact

- [ ] 3. **Pattern Extraction Engine**

  **What to do**: Create `memory/patterns.py`:
  - `extract_design_rules(designs)` → list of learned rules (e.g., "wide-angle designs benefit from aspheric surfaces")
  - `extract_merit_patterns(designs)` → common merit function configurations
  - `extract_glass_patterns(designs)` → frequently used glass combinations
  - Uses statistical analysis on design history (no LLM needed)

  **Category**: `deep` | **Wave**: 1 | **Blocks**: 16, 18
  **Acceptance**: Given 50+ design records, extracts >= 5 actionable rules
  **QA**: `patterns = extract_design_rules(historical_designs); assert len(patterns) >= 5`

- [ ] 4. **Similarity Search**

  **What to do**: Create `memory/similarity.py`:
  - `find_similar(requirements, top_k=5)` → most similar past designs
  - Similarity metric: weighted combination of EFL, F/#, FOV, sensor size, CRA
  - Returns ranked list with similarity scores
  - Integrates with vector search when embeddings available

  **Category**: `deep` | **Wave**: 1 | **Blocks**: 11, 14
  **Acceptance**: Query with requirements → returns relevant past designs
  **QA**: Insert 3 wide-angle designs; query for wide-angle → all 3 returned with score > 0.7

- [ ] 5. **Memory Tests**

  **What to do**: Create `tests/unit/test_design_memory.py`:
  - Test CRUD operations
  - Test pattern extraction with mock data
  - Test similarity search accuracy
  - Test concurrent access
  - Test large dataset (1000+ records)

  **Category**: `quick` | **Wave**: 1
  **Acceptance**: 15+ tests, all pass
  **QA**: `pytest tests/unit/test_design_memory.py -v`

### Wave 2 — AI Lens Reasoning Engine

- [ ] 6. **Lens Form Reasoning**

  **What to do**: Enhance `agents/lens_architect.py` with LLM-powered reasoning:
  - `_reason_lens_form(requirements)` → selected form + rationale
  - Knowledge: Cooke triplet (simple), Double Gauss (normal), Telephoto (long EFL), Inverted telephoto (wide), Petzval (fast)
  - Chain-of-thought: "Requirements are X. This matches pattern Y because Z. Recommended form is W because..."
  - Fallback to rule-based when LLM unavailable

  **Category**: `deep` | **Wave**: 2 | **Blocks**: 11, 14
  **Acceptance**: Given requirements → returns lens form with explanation
  **QA**: Test 5 requirement types (wide, normal, tele, fast, compact) → correct form + non-empty explanation

- [ ] 7. **Aberration Reasoning**

  **What to do**: Enhance `agents/analysis.py` with root cause analysis:
  - `_reason_aberration(analysis_results)` → identified aberrations + root causes
  - Maps: low MTF → spherical/comatic; high distortion → stop position; field curvature → Petzval sum
  - Generates natural language: "Edge MTF is low (0.15 at 50 lp/mm). Root cause: spherical aberration from surface 3. Suggested fix: add aspheric on surface 3."
  - Uses `_extract_issues()` as base, enriches with LLM reasoning

  **Category**: `deep` | **Wave**: 2 | **Blocks**: 13, 14
  **Acceptance**: MTF data → specific aberration identified + root cause + fix suggestion
  **QA**: Feed synthetic MTF/spot data → verify root cause identification accuracy

- [ ] 8. **Material Selection Reasoning**

  **What to do**: Add glass selection intelligence to Lens Architect:
  - `_reason_glass(requirements, lens_form)` → recommended glasses + rationale
  - Rules: Achromat needs crown+flint; wide-angle favors high-index; fast lenses need low-dispersion
  - Output: list of (surface, glass_name, reason) tuples
  - Uses knowledge base for glass catalog data

  **Category**: `quick` | **Wave**: 2 | **Blocks**: 11
  **Acceptance**: Requirements → recommended glass list with reasons
  **QA**: Test achromatic doublet → returns crown+flint pair

- [ ] 9. **Design Decision Explainability**

  **What to do**: Create `agents/explainer.py`:
  - `explain_decision(decision_type, context, result)` → natural language explanation
  - Decision types: lens_form, surface_count, glass_choice, merit_weights, optimization_strategy
  - Template: "I chose [decision] because [evidence]. Alternative [X] was considered but rejected because [reason]."
  - Used by all agents to explain their decisions

  **Category**: `quick` | **Wave**: 2 | **Blocks**: 14
  **Acceptance**: Each decision type produces non-empty explanation
  **QA**: Test all 5 decision types → each returns explanation with evidence

- [ ] 10. **Chain-of-Thought Pipeline**

  **What to do**: Wire LLM reasoning into Lens Architect + Analysis agents:
  - Enable `use_llm=True` path in both agents
  - Add structured reasoning prompts with optical engineering context
  - Parse structured reasoning from LLM responses (thought_process + final_response)
  - Add reasoning trace to agent output for transparency
  - Verification: rule-based fallback produces same structure as LLM path

  **Category**: `deep` | **Wave**: 2 | **Blocks**: 14, 15
  **Acceptance**: LLM path produces valid structured output matching rule-based format
  **QA**: With mock LLM returning predefined responses → verify parsing and output structure

### Wave 3 — AI Lens Designer (Real-time Loop)

- [ ] 11. **Requirements Parser**

  **What to do**: Create `core/requirements.py`:
  - `parse_requirements(text: str)` → structured `DesignRequirements` Pydantic model
  - Extracts: EFL, F/#, FOV, sensor size, CRA max, TTL max, distortion limit, MTF target
  - Handles natural language: "Design a 12mm F1.8 wide-angle for 1/2.3 sensor, CRA < 25°"
  - Uses LLM for ambiguous requirements, regex for explicit specs
  - Output validated against physical constraints (F/# > 0.5, EFL > 0, etc.)

  **Category**: `deep` | **Wave**: 3 | **Blocks**: 14
  **Acceptance**: 10 diverse requirement strings → 10 correctly parsed DesignRequirements
  **QA**: Test edge cases: missing fields, ambiguous units, conflicting constraints

- [ ] 12. **Design Loop Controller**

  **What to do**: Create `core/design_loop.py`:
  - `DesignLoop` class with state machine: PLANNING → BUILDING → OPTIMIZING → ANALYZING → REFINING → COMPLETE
  - Each iteration: analyze current state → identify issues → adjust strategy → re-optimize
  - Max iterations configurable (default: 5)
  - Early exit when performance meets targets
  - Tracks design evolution (before/after each iteration)

  **Category**: `deep` | **Wave**: 3 | **Blocks**: 14, 15
  **Acceptance**: Runs complete design loop with mock Zemax
  **QA**: Start loop with requirements → verify all stages execute → design improves over iterations

- [ ] 13. **Streaming Progress Feedback**

  **What to do**: Enhance `api/server.py` with design progress SSE:
  - Endpoint: `GET /api/design/stream?requirements=...` → SSE events
  - Events: `stage_start`, `stage_complete`, `stage_error`, `iteration_update`, `design_complete`
  - Each event carries: stage name, progress %, data, timestamp
  - Frontend: `templates/design.html` updated to show live progress

  **Category**: `visual-engineering` | **Wave**: 3 | **Blocks**: 14
  **Acceptance**: SSE stream produces 10+ events for a complete design
  **QA**: Start design stream → verify event sequence → verify final event has design data

- [ ] 14. **ChiefDesigner Orchestrator**

  **What to do**: Create `agents/chief_designer.py`:
  - `ChiefDesigner` class — the "Chief Optical Designer" AI
  - `design(requirements_text: str)` → complete design pipeline:
    1. Parse requirements (Task 11)
    2. Search memory for similar designs (Task 4)
    3. Reason about lens form (Task 6)
    4. Select materials (Task 8)
    5. Build initial structure (Zemax Operator)
    6. Build intelligent merit function (Task 16)
    7. Run design loop (Task 12)
    8. Analyze results with reasoning (Task 7)
    9. Generate report with explanations (Report Agent + Task 9)
    10. Save to memory (Task 2)
  - Returns: `DesignResult` with design, reasoning trace, merit function, performance metrics

  **Category**: `deep` | **Wave**: 3 | **Blocks**: 15, F3
  **Acceptance**: `chief.design("12mm F1.8 wide-angle")` produces complete design
  **QA**: End-to-end test with mock Zemax → design produced with all 10 stages executed

- [ ] 15. **Designer Tests**

  **What to do**: Create `tests/unit/test_chief_designer.py`:
  - Test requirements parsing with 10+ cases
  - Test design loop state machine
  - Test ChiefDesigner pipeline with mock agents
  - Test streaming event generation
  - Test memory integration (designs are saved)
  - Test error handling (Zemax unavailable, invalid requirements)

  **Category**: `quick` | **Wave**: 3
  **Acceptance**: 20+ tests, all pass
  **QA**: `pytest tests/unit/test_chief_designer.py -v`

### Wave 4 — Merit Function Intelligence

- [ ] 16. **Dynamic Merit Builder**

  **What to do**: Create `zemax/merit_intelligence.py`:
  - `build_intelligent_merit(requirements, lens_form, memory)` → merit function config
  - Maps requirements to merit operands: EFL → EFFL, F/# → ISFN, distortion → DIMX, CRA → RAID, MTF → MTFA/MTFT/MTFS
  - Sets initial weights based on requirement priorities
  - Uses memory to find successful merit configs for similar designs
  - Generates default operands (boundary constraints, glass constraints, center thickness)

  **Category**: `deep` | **Wave**: 4 | **Blocks**: 17, 18, 14
  **Acceptance**: Requirements → valid merit function with 15+ operands and justified weights
  **QA**: Test 5 requirement types → each generates appropriate operands

- [ ] 17. **Adaptive Weight Tuning**

  **What to do**: Extend merit_intelligence.py with:
  - `tune_weights(merit_config, analysis_results, targets)` → adjusted weights
  - Feedback loop: analysis shows distortion high → increase distortion weight
  - Convergence detection: weights stabilize → stop tuning
  - Uses gradient-inspired approach: weight delta ∝ (actual - target) / target
  - Capped weight changes (max 3x per iteration)

  **Category**: `deep` | **Wave**: 4 | **Blocks**: 20
  **Acceptance**: Given analysis showing MTF low → MTF weight increases
  **QA**: Simulate 3 iterations → verify weights converge toward targets

- [ ] 18. **Learned Merit Templates**

  **What to do**: Extend memory/patterns.py with:
  - `extract_merit_template(designs)` → ideal merit config for design type
  - Aggregates successful merit configs by lens form category
  - Returns: median operand weights, common operands, success rate per config
  - Updates dynamically as new designs are added to memory
  - Template library replaces static JSON merit_templates/

  **Category**: `deep` | **Wave**: 4 | **Blocks**: 16
  **Acceptance**: 10+ successful designs → extracted template outperforms static template
  **QA**: Compare learned template vs static template on same design → learned produces better result

- [ ] 19. **Multi-objective Strategy Selector**

  **What to do**: Create `zemax/multi_objective.py`:
  - `select_strategy(requirements)` → optimization strategy (sequential, weighted sum, constraint-based)
  - Strategies: "MTF First" (optimize MTF → add distortion constraint), "Balanced" (all in parallel), "Field-by-Field" (optimize per field then combine)
  - Selects based on requirement priorities and lens form
  - Generates optimization plan: which operands to optimize, in what order, with what strategy

  **Category**: `deep` | **Wave**: 4 | **Blocks**: 20
  **Acceptance**: 5 requirement types → 5 different strategies selected
  **QA**: Test each strategy type → verify plan has operands + order + method

- [ ] 20. **Full Pipeline Tests**

  **What to do**: Create `tests/unit/test_merit_intelligence.py`:
  - Test dynamic merit builder with mock requirements
  - Test adaptive weight tuning convergence
  - Test learned template extraction
  - Test multi-objective strategy selection
  - Test integration with ChiefDesigner pipeline
  - Test edge cases: contradictory requirements, impossible targets

  **Category**: `quick` | **Wave**: 4
  **Acceptance**: 20+ tests, all pass
  **QA**: `pytest tests/unit/test_merit_intelligence.py -v`

---

## Final Verification Wave

- [ ] F1. Plan Compliance Audit — `oracle`
  Verify all 4 systems have Must Have items present, Must NOT Have absent.

- [ ] F2. Code Quality Review — `unspecified-high`
  Syntax check all new modules, verify import correctness, check for AI slop.

- [ ] F3. Integration QA — `unspecified-high`
  End-to-end test: "Design a 50mm F4 Cooke Triplet" through ChiefDesigner → design produced with reasoning, merit function, memory record.

- [ ] F4. Scope Fidelity Check — `deep`
  Verify all 20 tasks implemented, no unplanned file modifications, all guardrails respected.

---

## Success Criteria

```bash
# Unit tests pass
pytest tests/unit/test_design_memory.py tests/unit/test_chief_designer.py tests/unit/test_merit_intelligence.py -v

# Chief Designer end-to-end
python -c "
from opticcopilot.agents.chief_designer import ChiefDesigner
chief = ChiefDesigner()
result = chief.design('Design a 50mm F4 Cooke Triplet for 35mm sensor')
assert result.design is not None
assert len(result.reasoning_trace) >= 3
assert result.merit_function_config.operands
assert result.memory_id is not None
print('CHIEF DESIGNER: FUNCTIONAL')
"

# All existing tests still pass (no regressions)
pytest tests/unit/ -q --ignore=tests/unit/test_knowledge_store.py
```

---

## Commit Strategy

```
feat(memory): Optical Memory System with design history and pattern extraction
feat(reasoning): AI Lens Reasoning with CoT in Lens Architect
feat(designer): Real-time AI Lens Designer with feedback loop
feat(merit): Merit Function Intelligence with dynamic builder
test: 50+ new tests for AI design capabilities
```
