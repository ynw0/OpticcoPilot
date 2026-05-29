# Draft: Functional Depth Remediation

## Context
Previous audit-remediation (27/27 tasks done) fixed structural issues:
- Code duplication eliminated
- Error handling unified
- God object split
- Tools wired into agents
- AgentOrchestrator revived

This new audit reveals **functional depth** issues remain:
19% fix rate for the original functional gaps.

## Remaining Issues (21 items)

### Group A: Agent Intelligence (8 issues)
1. PlannerAgent._design_plan() — fixed params (50mm F4 FOV=40), ignores user input
2. PlannerAgent._fallback_plan() — takes first 5 tools blindly
3. OptimizationAgent._fallback_single_pass() — one optimize→analyze cycle only
4. LensArchitectAgent._rule_based_recommendation() — 5 if/else chains
5. LensArchitectAgent._reason_glass() — 3 fixed glass combos
6. KnowledgeAgent.execute() — refuses work without LLM ("KnowledgeAgent requires LLM...")
7. AnalysisAgent._check_* — 4 hardcoded thresholds (MTF<0.3, spot>2μm, distortion>5%, CRA>30°)
8. ReviewAgent._review_* — 4 pass/fail thresholds, no weights

### Group B: Placeholder Engineering (5 issues)
9. zemax/stray_light.py — fake VGI formula (not Zemax PST)
10. zemax/thermal.py — hardcoded 4-glass list, no CTE analysis
11. zemax/multi_config.py — fixed 50mm EFL, no paraxial calc
12. merit_intelligence.py — 3 strategies, linear scaling, no learning
13. batch_optimizer.py — brute force 5 strategies

### Group C: Missing/Shell Components (4 issues)
14. core/optimization_loop.py — file doesn't exist
15. design_loop.py — orphan state machine, no agent/tool connections
16. ReportAgent._build_rule_based_report() — fill-in-the-blank template
17. reports/charts.py placeholder fallback (partially fixed)

### Group D: Docs/Code Gap (4 issues)
18-21. Various documentation claims not matched by implementation

## Key Questions (ALL RESOLVED)
- [x] Priority: All 21 items → 4 waves (Agent LLM → ZOSAPI → Missing Components → Integration)
- [x] Feasibility: Use ZOSAPI calls to Zemax for ALL optical calculations (stray_light PST, thermal CTE, multi_config paraxial, etc.)
- [x] LLM dependency: Accept LLM dependency. Keep rule-based fallbacks minimal but non-harmful (clear error messages, not silent wrong outputs)
- [x] Scope: optimization_loop.py is new feature work → OUT. design_loop.py is already wired to ChiefDesigner → NOT orphan (Metis correction)
- [x] Report/review: LLM generates full reports. Rule-based generates structured template from analysis results (no fake data)

## Scope Boundaries (CONFIRMED)
- IN: All 21 items across 4 groups (Agent Intelligence, Placeholder→ZOSAPI, Missing Components, Integration)
- IN: ZOSAPI wrappers for paraxial ray trace, stray light PST, glass CTE lookup
- IN: Wiring merit_intelligence.py and batch_optimizer.py into production paths
- IN: LLM-primary path for all 8 agents (preserving rule-based fallbacks)
- OUT: Building optimization_loop.py from scratch (new feature, not remediation)
- OUT: Removing rule-based fallbacks (they degrade gracefully when LLM unavailable)
- OUT: Rewiring design_loop.py (already connected to ChiefDesigner)

## Test Strategy
- Infrastructure exists: pytest (957 tests, baseline established)
- Automated tests: Tests-after (modify tests as needed after implementation)
- Framework: pytest
- Agent-Executed QA: Every task includes QA scenarios (bash/curl/Python import)
- Evidence saved to: .sisyphus/evidence/functional-depth/
- Per-wave verification: Run full test suite, verify no new failures vs baseline
