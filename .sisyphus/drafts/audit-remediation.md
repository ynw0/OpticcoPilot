# Draft: Audit Remediation — Full Issue Inventory

## Issues from Original Audit (12 items, 5 partially fixed, 6 unresolved)

| # | Issue | Post-remainder-integration Status |
|---|-------|-----------------------------------|
| 1 | 8-stage pipeline in 3 places | ⚠️ Partial — server.py fixed, chat.py still has 185-line copy |
| 2 | server.py God File | ⚠️ Partial — 989→503 lines, but still 14× ZemaxConnection, 4× LLMClient, 3× ToolRegistry init |
| 3 | merit_intelligence zombie | ⚠️ Partial — tool registered, NOT used by OptimizationAgent in pipeline |
| 4 | AgentOrchestrator + ZemaxOperatorAgent abandoned | ❌ Unresolved |
| 5 | ChiefDesigner × AgentProtocol | ✅ Fixed — execute(task) added |
| 6 | OptimizationAgent no execute() fallback | ❌ Unresolved |
| 7 | optic_tools.py God Object (710+ lines) | ❌ Worse — grew with 3 new tools |
| 8 | lens_cases not integrated in pipeline | ⚠️ Partial — tool registered, NOT queried by LensArchitectAgent |
| 9 | explainer hidden from pipeline stages | ⚠️ Partial — tool + /api/explain, NOT used by other 7 stages |
| 10 | cli.py bypasses abstractions | ❌ Unresolved |
| 11 | AnalysisResult ABC empty shell | ❌ Unresolved |
| 12 | report.py mixed call patterns | ❌ Unresolved |

## Issues from Fresh Scan (9 new items)

| # | Issue | Severity |
|---|-------|----------|
| 13 | chat.py full pipeline duplicate (185 lines) | CRITICAL — same as #1 |
| 14 | build/lib/ out of sync (missing pipeline.py, stale server.py) | CRITICAL |
| 15 | server.py dead agent imports (8 lines) | HIGH |
| 16 | _unwrap_system() duplicated in 7 zemax/*.py files | HIGH |
| 17 | 60+ identical exception handlers across codebase | HIGH |
| 18 | ZemaxConnection instantiation ×14 in server.py routes | HIGH |
| 19 | ToolRegistry init ×3 identical 3-line blocks in server.py | HIGH |
| 20 | pipeline.py hardcoded agents — no DI | MODERATE |
| 21 | _zemax_available() check ×16 in optic_tools.py | MODERATE |

## Scope Boundaries

**IN SCOPE:**
- All 12 original + 9 new issues (consolidated/overlapping issues merged)
- Existing modules only — no new feature development
- Agent-Executed QA verification for all changes
- Server must remain running at http://127.0.0.1:8000 after all changes

**OUT OF SCOPE:**
- Building test infrastructure (no automated tests)
- Adding new agents, tools, or external integrations
- Docker/WSL setup changes
- Performance optimization
- Database schema changes

## Technical Decisions

- Test strategy: NO automated tests, Agent-Executed QA only
- Server verification: curl-based regression against all API endpoints after each wave
- Commit strategy: One commit per wave
- File modification safety: Only touch files identified in issues — no refactoring of untouched modules

## Plan Structure

Four sequential waves, each building on the previous:

### Wave 1 (P1): Structural Cleanup
- Eliminate chat.py pipeline duplicate → call run_design_pipeline()
- Remove server.py dead agent imports (8 lines)
- Regenerate build (pip install -e .)
- Extract _unwrap_system() to zemax/utils.py (×7 duplicate sites)
- Extract create_tool_router() helper (×3 duplicate sites)
- Extract get_zemax_connection() helper (×14 duplicate sites)

### Wave 2 (P2): Error Handling + Init Consolidation
- Create @handle_tool_errors decorator → apply to optic_tools.py (23 call sites)
- Apply decorator to scan.py (12 call sites)
- Extract shared _zemax_available() check pattern
- Extract route handler logic from server.py to api/service_handlers.py
- Add dependency injection (agent factory) to pipeline.py
- Consolidate LLMClient instantiation (×4) in server.py

### Wave 3 (P3): Module Decomposition
- Split optic_tools.py into domain modules (lens_ops, scanning, knowledge, reporting, versioning)
- Integrate merit_intelligence tools into OptimizationAgent stage
- Integrate lens_cases search into LensArchitectAgent stage
- Integrate explain_decision into AnalysisAgent + OptimizationAgent stages
- Unify report.py to ToolRouter-only pattern

### Wave 4 (P4): Architecture Modernization
- Revive AgentOrchestrator as primary orchestration mode
- Add execute() fallback to OptimizationAgent (rule-based path)
- Refactor cli.py to use ToolRouter
- Fix AnalysisResult ABC
- Deprecate/clean up ZemaxOperatorAgent loose ends

## Open Questions
- None — all issues are well-defined and actionable
