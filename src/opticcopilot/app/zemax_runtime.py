"""Zemax 运行时共享件（无 agent 引擎依赖）。

ZOS-API 调用固定在单线程 executor 上（pythonnet/.NET 连接有线程亲和，必须在
创建它的同一线程使用）。写操作工具集供 LangGraph 写门禁判定。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from opticcopilot.tools.zemax_native import NATIVE_WRITE_TOOLS

# 写操作工具：会修改 Zemax 系统/文件，调用前必须经用户确认门禁。
WRITE_TOOLS = {
    "create_lens_system",
    "apply_first_order_prescription",
    "save_lens_file",
    "build_merit_function",
    "optimize_lens",
    "restore_snapshot",
    "zosapi_set",
    "zosapi_call",
} | set(NATIVE_WRITE_TOOLS)

# 全部 ZOS-API 工具共享这一个工作线程。
ZEMAX_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zemax")
