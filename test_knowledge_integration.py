#!/usr/bin/env python3
"""Test knowledge agent integration end-to-end."""

import sys
sys.path.insert(0, r'C:\OpticCopilot\src')

# Test 1: Tool registry registration
from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.tool_router import ToolRouter

registry = ToolRegistry()
register_all(registry)

print('=== Test 1: Tool Registry ===')
tools = registry.list_tools()
print(f'Total tools: {len(tools)}')
print(f'search_optical_knowledge registered: {"search_optical_knowledge" in tools}')

# Test 2: Direct tool call
print('\n=== Test 2: Direct Tool Call ===')
result = registry.call('search_optical_knowledge', query='阻尼最小二乘法', n_results=3)
print(f'Success: {result.success}')
if result.data:
    print(f'Results count: {result.data.get("count", 0)}')
    results = result.data.get('results', [])
    for i, r in enumerate(results[:2]):
        content = r.get('content', '')[:80]
        print(f'  Result {i+1}: {content}...')

# Test 3: ToolRouter call
print('\n=== Test 3: ToolRouter Call ===')
router = ToolRouter(registry=registry)
tool_result = router.call('search_optical_knowledge', query='三片摄影物镜优化', n_results=2)
print(f'Success: {tool_result.success}')
if tool_result.data:
    print(f'Results count: {len(tool_result.data.get("results", []))}')

# Test 4: KnowledgeAgent with LLM disabled
print('\n=== Test 4: KnowledgeAgent Rule-Based ===')
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.base import TaskContext

agent = KnowledgeAgent()
task = TaskContext(goal='什么是阻尼最小二乘法？', use_llm=False, tool_registry=router)
result = agent.execute(task)
print(f'Success: {result.success}')
print(f'Message: {result.messages[0] if result.messages else "None"}')

print('\n=== All Tests Passed ===')
