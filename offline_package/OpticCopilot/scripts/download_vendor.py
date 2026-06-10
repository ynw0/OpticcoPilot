#!/usr/bin/env python3
"""Download CDN dependencies for offline WebUI usage."""

import urllib.request
from pathlib import Path

STATIC_DIR = Path(__file__).parents[1] / "src" / "opticcopilot" / "web" / "static" / "vendor"

FILES = {
    "htmx.min.js": "https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js",
    "alpinejs.min.js": "https://cdn.jsdelivr.net/npm/alpinejs@3.14.8/dist/cdn.min.js",
    "chart.js": "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.js",
}


def download() -> None:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
        path = STATIC_DIR / name
        if path.exists():
            print(f"  已存在: {name}")
            continue
        print(f"  下载: {name} ...")
        try:
            urllib.request.urlretrieve(url, path)
            print(f"  完成: {name} ({path.stat().st_size / 1024:.1f} KB)")
        except Exception as exc:
            print(f"  失败: {name} - {exc}")


if __name__ == "__main__":
    download()
