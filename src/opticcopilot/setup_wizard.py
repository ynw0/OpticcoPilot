"""OpticCopilot Setup Wizard - Interactive TUI Configuration.

Steps: Zemax path + auto-discover → AI model → Server → Settings → Save.
Uses stdlib only (no extra deps). Run: python src/opticcopilot/setup_wizard.py
"""

from __future__ import annotations
import json, os, re, sys
from pathlib import Path

def main() -> int:
    w = Wizard()
    try: w.run(); return 0
    except KeyboardInterrupt: print("\n\n  Cancelled."); return 1

class Wizard:
    def __init__(self):
        self.cfg: dict = {}
        self.root = Path(__file__).parents[2]
        self.env = self.root / ".env"
        if self.env.exists():
            for line in open(self.env):
                if "=" in line and not line.startswith("#"):
                    k, v = line.strip().split("=", 1)
                    self.cfg[k.strip()] = v.strip()

    def run(self):
        print("\n" + "=" * 55)
        print("  OpticCopilot Setup Wizard")
        print("=" * 55)
        input("  Press Enter to begin...")
        self.step_zemax()
        self.step_ai()
        self.step_server()
        self.step_extra()
        self.step_save()

    # ── Zemax ──
    def step_zemax(self):
        print("\n── [1/4] Zemax OpticStudio ──")
        cur = self.cfg.get("OPTICCOPILOT_ZEMAX__INSTALLATION_PATH", "")
        if cur:
            print(f"  Current: {cur}")

        if sys.platform == "win32":
            d = self._detect_zemax()
            if d and self._yn(f"  Use detected: {d}?"):
                self.cfg["OPTICCOPILOT_ZEMAX__INSTALLATION_PATH"] = d
                self._discover(d)
                self.cfg["OPTICCOPILOT_ZEMAX__MODE"] = self._pick("Mode", ["standalone","interactive"], "standalone")
                self.cfg["OPTICCOPILOT_ZEMAX__VERSION"] = self._ask("Version", "2024 R2")
                self.cfg["OPTICCOPILOT_ZEMAX__TIMEOUT_SECONDS"] = self._ask("Timeout (s)", "30")
                return

        p = self._ask("Zemax installation path", cur or r"C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio")
        if p:
            self.cfg["OPTICCOPILOT_ZEMAX__INSTALLATION_PATH"] = p
            self._discover(p)
        self.cfg["OPTICCOPILOT_ZEMAX__MODE"] = self._pick("Mode", ["standalone","interactive"], "standalone")
        self.cfg["OPTICCOPILOT_ZEMAX__VERSION"] = self._ask("Version", "2024 R2")
        self.cfg["OPTICCOPILOT_ZEMAX__TIMEOUT_SECONDS"] = self._ask("Timeout (s)", "30")

    def _detect_zemax(self):
        try:
            import winreg
            for hk, sk in [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Zemax"), (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Zemax")]:
                try:
                    with winreg.OpenKey(hk, sk) as k:
                        v, _ = winreg.QueryValueEx(k, "ZemaxRoot")
                        if v and os.path.isdir(v): return v
                except OSError: continue
        except (ImportError, OSError):
            pass
        for base in [r"C:\Program Files\ANSYS Inc", r"C:\Program Files\Zemax OpticStudio"]:
            if os.path.isdir(base):
                for e in os.listdir(base):
                    fp = os.path.join(base, e)
                    if os.path.isdir(fp) and "zemax" in e.lower(): return fp
        return None

    def _discover(self, zp):
        print(f"\n  Discovering resources...")
        for sub, label in [("ZemaxData\\Samples", "Samples"), ("Samples", "Samples")]:
            d = os.path.join(zp, sub)
            if os.path.isdir(d):
                n = sum(1 for f in Path(d).rglob("*.zmx") if f.is_file())
                n += sum(1 for f in Path(d).rglob("*.zos") if f.is_file())
                print(f"  + Samples: {d} ({n} files)")
                self.cfg["OPTICCOPILOT_ZEMAX__SAMPLES_DIR"] = d; break

        for sub in ["Glasscat", "ZemaxData\\Glasscat"]:
            d = os.path.join(zp, sub)
            if os.path.isdir(d):
                n = sum(1 for f in Path(d).rglob("*.agf") if f.is_file())
                print(f"  + Glasscat: {d} ({n} catalogs)")
                self.cfg["OPTICCOPILOT_ZEMAX__GLASSCAT_DIR"] = d; break

        dll = os.path.join(zp, "ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll")
        print(f"  {'+' if os.path.isfile(dll) else '!'} ZOS-API: {'FOUND' if os.path.isfile(dll) else 'NOT FOUND'}")

    # ── AI ──
    def step_ai(self):
        print("\n── [2/4] AI Model ──")
        p = self._pick("Provider", ["openai","local","custom"], self.cfg.get("OPTICCOPILOT_LLM__PROVIDER","openai"))
        self.cfg["OPTICCOPILOT_LLM__PROVIDER"] = p
        if p == "local":
            self.cfg["OPTICCOPILOT_LLM__MODEL"] = self._ask("Model", "llama3")
            self.cfg["OPTICCOPILOT_LLM__API_BASE"] = self._ask("API URL", "http://localhost:11434/v1")
            self.cfg["OPTICCOPILOT_LLM__API_KEY"] = ""
        else:
            self.cfg["OPTICCOPILOT_LLM__MODEL"] = self._ask("Model", "gpt-4o")
            self.cfg["OPTICCOPILOT_LLM__API_BASE"] = self._ask("API URL (empty=default)", "")
            self.cfg["OPTICCOPILOT_LLM__API_KEY"] = self._ask_secret("API key")
        self.cfg["OPTICCOPILOT_LLM__TEMPERATURE"] = self._ask("Temperature", "0.1")
        self.cfg["OPTICCOPILOT_LLM__MAX_TOKENS"] = self._ask("Max tokens", "4096")
        self.cfg["OPTICCOPILOT_LLM__TIMEOUT"] = self._ask("Timeout (s)", "60")

    # ── Server ──
    def step_server(self):
        print("\n── [3/4] Web Server ──")
        self.cfg["OPTICCOPILOT_WEB__HOST"] = self._ask("Host", "0.0.0.0")
        self.cfg["OPTICCOPILOT_WEB__PORT"] = self._ask("Port", "8000")

    # ── Extra ──
    def step_extra(self):
        print("\n── [4/4] Additional ──")
        self.cfg["OPTICCOPILOT_DEBUG"] = "true" if self._yn("Debug mode?") else "false"
        self.cfg["OPTICCOPILOT_ENVIRONMENT"] = self._pick("Environment", ["production","development"], "production")
        self.cfg["OPTICCOPILOT_MEMORY_PATH"] = self._ask("Memory DB path", str(self.root / "data" / "design_history.db"))
        self.cfg["OPTICCOPILOT_WEB__OUTPUTS_DIR"] = self._ask("Outputs dir", str(self.root / "data" / "outputs"))
        self.cfg["OPTICCOPILOT_KNOWLEDGE__STORE_PATH"] = self._ask("Vector store", str(self.root / "data" / "chroma"))
        os.makedirs(self.cfg["OPTICCOPILOT_WEB__OUTPUTS_DIR"], exist_ok=True)

    # ── Save ──
    def step_save(self):
        print("\n── Summary ──")
        for k in ["OPTICCOPILOT_ZEMAX__INSTALLATION_PATH","OPTICCOPILOT_LLM__PROVIDER","OPTICCOPILOT_LLM__MODEL","OPTICCOPILOT_WEB__HOST","OPTICCOPILOT_WEB__PORT"]:
            print(f"  {k}: {self.cfg.get(k, 'NOT SET')}")
        if not self._yn("Save?"):
            print("  Not saved."); return
        with open(self.env, "w") as f:
            f.write("# OpticCopilot Configuration\n")
            for k, v in sorted(self.cfg.items()):
                f.write(f"{k}={v}\n" if v else f"#{k}=\n")
        print(f"  Saved to {self.env}")

    # ── Helpers ──
    def _ask(self, msg, default=""):
        d = f" [{default}]" if default else ""
        v = input(f"  {msg}{d}: ").strip()
        return v if v else default
    def _ask_secret(self, msg):
        return input(f"  {msg}: ").strip()
    def _pick(self, msg, choices, default=""):
        print(f"  {msg}:")
        for i, c in enumerate(choices, 1):
            print(f"    [{i}] {c}{' (default)' if c == default else ''}")
        while True:
            v = input("  Choose: ").strip()
            if v.isdigit() and 1 <= int(v) <= len(choices): return choices[int(v)-1]
            if not v and default: return default
    def _yn(self, msg):
        return input(f"  {msg} [Y/n]: ").strip().lower() in ("","y","yes")

if __name__ == "__main__":
    sys.exit(main())
