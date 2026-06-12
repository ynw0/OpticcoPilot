"""手动验证脚本：假 OpenAI 兼容端点 + 向导选项 3 全流程（管道输入）。

运行: echo 输入序列 | python tests/manual_wizard_test.py
不入 pytest 套件——会写真实 configs/，由调用方负责备份恢复。
"""

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from rich.console import Console

from opticcopilot.app.provider_setup import run_provider_wizard

EXPECTED_KEY = "sk-test-123"


class FakeModels(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path != "/v1/models":
            self.send_error(404)
            return
        if self.headers.get("Authorization") != f"Bearer {EXPECTED_KEY}":
            self.send_error(401, "bad key")
            return
        body = json.dumps(
            {"data": [{"id": "Qwen/Qwen3-32B"}, {"id": "Qwen/Qwen2.5-7B-Instruct"}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静默
        pass


async def main() -> None:
    server = HTTPServer(("127.0.0.1", 0), FakeModels)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"fake endpoint on 127.0.0.1:{port}", flush=True)

    # 把端口注入 stdin 脚本：调用方传占位 PORT，这里替换不可行——改为从 argv 读输入序列模板
    inputs = sys.argv[1].replace("PORT", str(port)).split("|")
    it = iter(inputs)

    console = Console(force_terminal=False)
    # hub=None 路径走 console.input；替换为脚本化输入
    console.input = lambda prompt="": (print(f"[prompt] {prompt!r}"), next(it))[1]

    config = await run_provider_wizard(console, hub=None)
    server.shutdown()

    print("=== ProviderConfig ===")
    print(json.dumps(config.__dict__, ensure_ascii=False, indent=2))
    print("=== litellm_config.yaml ===")
    print(
        (Path(__file__).parent.parent / "configs" / "litellm_config.yaml").read_text(
            encoding="utf-8"
        )
    )


asyncio.run(main())
