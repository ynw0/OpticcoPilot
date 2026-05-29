#!/usr/bin/env python3
"""OpticCopilot Installer & Setup Wizard

Usage:
    python install.py              # Full install + setup
    python install.py --setup-only # Only run setup wizard
    python install.py --no-venv    # Skip venv creation
    python install.py --offline     # Offline install from wheelhouse/
    python install.py --dev        # Include dev dependencies
"""

from __future__ import annotations
import os, sys, subprocess
from pathlib import Path

def main() -> int:
    args = sys.argv[1:]
    print(r"""
  +============================================+
  |     OpticCopilot 安装程序                  |
  |     AI 光学工程助手                        |
  |     适用于 ANSYS Zemax OpticStudio         |
  +============================================+
""")
    v = sys.version_info
    if v < (3, 11):
        print(f"  Python {v.major}.{v.minor} detected. Requires 3.11+")
        return 1
    print(f"  Python {v.major}.{v.minor}.{v.micro} OK\n")

    project_root = Path(__file__).parent

    if "--no-venv" not in args:
        venv_dir = project_root / ".venv"
        if not (venv_dir / ("Scripts" if sys.platform == "win32" else "bin") / "python").exists():
            print("[1/4] 创建虚拟环境...")
            subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
        else:
            print("[1/4] 使用已有的 .venv")
        if sys.platform == "win32":
            python_exe = str(venv_dir / "Scripts" / "python.exe")
            pip_exe = [python_exe, "-m", "pip"]
        else:
            python_exe = str(venv_dir / "bin" / "python")
            pip_exe = [python_exe, "-m", "pip"]
    else:
        python_exe = sys.executable
        pip_exe = [python_exe, "-m", "pip"]
        print("[1/4] 跳过虚拟环境 (--no-venv)")

    if "--setup-only" not in args:
        print("[2/4] 安装依赖...")
        extras = "web,llm,report"
        if "--dev" in args:
            extras += ",dev,knowledge"
        subprocess.run([pip_exe, "install", "--upgrade", "pip"], check=True)

        wheelhouse = str(project_root / "wheelhouse")
        if "--offline" in args and os.path.isdir(wheelhouse):
            print(f"  离线模式：从 {wheelhouse} 安装")
            # 先安装构建工具 wheel 和 setuptools（离线安装 editable 包需要）
            print("  安装构建工具 wheel + setuptools...")
            subprocess.run(
                [pip_exe, "install", "--no-index", "--find-links", wheelhouse, "wheel", "setuptools"],
                check=False,
                cwd=str(project_root),
            )
            subprocess.run(
                [pip_exe, "install", "--no-index", "--find-links", wheelhouse, "-e", f".[{extras}]"],
                check=True,
                cwd=str(project_root),
            )
        else:
            subprocess.run([pip_exe, "install", "-e", f".[{extras}]"], check=True, cwd=str(project_root))
        print("  依赖安装完成\n")
    else:
        print("[2/4] 跳过安装 (--setup-only)\n")

    print("[3/4] 运行配置向导...\n")
    wizard = str(project_root / "src" / "opticcopilot" / "setup_wizard.py")
    subprocess.run([python_exe, wizard], cwd=str(project_root))

    print("\n[4/4] 验证配置...")
    r = subprocess.run([python_exe, "-c", "from opticcopilot.config import get_settings; get_settings(); print('OK')"], capture_output=True, text=True, cwd=str(project_root))
    if "OK" in (r.stdout + r.stderr):
        print("  配置验证通过")

    print(f"""
  +============================================+
  |  OpticCopilot 安装完成！                   |
  |                                            |
  |  启动: {python_exe} -m uvicorn\\
  |        opticcopilot.api.server:create_app \\
  |        --factory --host 0.0.0.0 --port 8000
  |                                            |
  |  检查: {python_exe} -m opticcopilot check-env
  |  配置: {python_exe} src/opticcopilot/setup_wizard.py
  +============================================+
""")
    return 0

if __name__ == "__main__":
    sys.exit(main())
