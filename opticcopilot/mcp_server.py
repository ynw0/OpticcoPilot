"""让外部智能体通过标准输入输出调用与工作台相同的工具。"""

from typing import Any

from mcp.server.fastmcp import FastMCP

from .model import Lens
from .tools import TOOLS, execute

server = FastMCP("OpticcoPilot")


def _register(name, schema, description):
    if name in {"illuminate", "reference", "search", "propose"}:

        def run(args: schema) -> dict[str, Any]:
            return execute(name, args.model_dump(), None)
    else:

        def run(lens: Lens, args: schema) -> dict[str, Any]:
            return execute(name, args.model_dump(), lens)

    server.add_tool(run, name=name, description=description, structured_output=True)


for name, (schema, description) in TOOLS.items():
    _register(name, schema, description)


def main():
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
