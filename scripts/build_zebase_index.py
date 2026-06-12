"""一次性构建 ZEBASE 结构化索引（含 Zemax 真实光线追迹的 EFL/F#）。

用法:
  .venv\\Scripts\\python.exe scripts\\build_zebase_index.py            # 文本 + Zemax 富化
  .venv\\Scripts\\python.exe scripts\\build_zebase_index.py --no-zemax # 仅文本解析

输出 data/zebase_index.json（入库，应用直接读取）。ZEBASE 是静态库（2007），
只需在库内容变化后重跑。
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opticcopilot.app.zebase_index import (  # noqa: E402
    INDEX_PATH,
    ZEBASE_DIR,
    build_text_index,
    save_index,
)


def enrich_with_zemax(entries: list[dict]) -> None:
    """逐个加载 ZMX，用真实 ZOS-API 读 EFL，再由 EFL/EPD 得 F/#。失败的条目留 None。"""
    logging.disable(logging.INFO)  # get_system_metrics 每文件十几条日志，压掉
    from opticcopilot.zemax.analysis import get_system_metrics
    from opticcopilot.zemax.connection import ZemaxConnection

    conn = ZemaxConnection()
    conn.connect("standalone")
    system = conn.primary_system
    ok = failed = 0
    start = time.monotonic()
    try:
        for i, entry in enumerate(entries, 1):
            path = ZEBASE_DIR / entry["file"]
            try:
                system.LoadFile(str(path), False)
                metrics = get_system_metrics(system)
                efl = metrics.get("efl")
                fno = metrics.get("f_number")
                entry["efl"] = round(float(efl), 3) if efl is not None else None
                entry["fno"] = round(float(fno), 3) if fno is not None else None
                ok += 1
            except Exception as exc:  # noqa: BLE001 — 单文件失败不中断批量
                entry["efl"] = entry["fno"] = None
                failed += 1
                print(f"  ! {entry['file']}: {type(exc).__name__}: {exc}")
            if i % 50 == 0:
                print(f"  {i}/{len(entries)} ({time.monotonic() - start:.0f}s)")
    finally:
        conn.disconnect()
        logging.disable(logging.NOTSET)
    print(f"Zemax 富化完成: 成功 {ok}, 失败 {failed}")


def main() -> None:
    entries = build_text_index()
    print(f"文本索引: {len(entries)} 条")
    if "--no-zemax" not in sys.argv:
        enrich_with_zemax(entries)
    save_index(entries)
    print(f"已写入 {INDEX_PATH}")


if __name__ == "__main__":
    main()
