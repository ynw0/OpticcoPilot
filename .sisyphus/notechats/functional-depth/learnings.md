# Functional Depth Learnings

## A7. KnowledgeAgent + ZemaxOperatorAgent Cleanup

### KnowledgeAgent.execute() Error Message
- **File**: `src/opticcopilot/agents/knowledge.py`
- **Change**: Updated `execute()` to return `AgentResult(success=False, errors=["KnowledgeAgent requires LLM — use execute_with_llm()"], data={})`
- **Rationale**: Matches task requirement for explicit "requires LLM" message
- **Verified**: QA scenario passes — `assert 'requires LLM' in result.errors[0]`

### ZemaxOperatorAgent.execute_with_llm() Verification
- **File**: `src/opticcopilot/agents/zemax_operator.py`
- **Verified**: Method exists at lines 119-266 with correct structure:
  - LLM-guided per-step review via `_SYSTEM_PROMPT` (lines 25-34)
  - Loop iterates through plan with LLM review after each step (lines 168-243)
  - Decision parsing via `_parse_llm_decision()` (lines 293-323)
  - Supports continue/stop/retry actions from LLM
  - Max iterations safeguard (`_MAX_ITERATIONS = 10`, lines 165-251)
  - Fallback to linear `execute()` when `use_llm=False` or client unavailable
- **QA**: `hasattr(agent, 'execute_with_llm')` returns `True`
- **No structural changes needed** — structure already correct

### Signatures Preserved
- `KnowledgeAgent.execute(task: TaskContext) -> AgentResult` — unchanged
- `KnowledgeAgent.execute_with_llm(task, llm_client)` — unchanged
- `ZemaxOperatorAgent.execute(task: TaskContext) -> AgentResult` — unchanged
- `ZemaxOperatorAgent.execute_with_llm(task, llm_client) -> LLMExecutionResult` — unchanged
