"""Local shell for the workbench. The configured directory is a cwd, not a sandbox."""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from secrets import compare_digest
from threading import Event, Thread
from time import monotonic

from pydantic import Field

from . import jobs
from .model import Model


class Command(Model):
    command: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    timeout: int = Field(default=60, ge=1, le=600, description="最长执行秒数")


def configuration():
    root = os.getenv("OPTIC_TERMINAL_ROOT")
    shell = shutil.which("pwsh" if os.name == "nt" else "bash")
    if os.name == "nt" and not shell:
        shell = shutil.which("powershell")
    if not (root and Path(root).is_dir() and shell and os.getenv("OPTIC_TERMINAL_TOKEN")):
        return None
    return {"cwd": str(Path(root).resolve()), "shell": shell}


def authorized(token):
    expected = os.getenv("OPTIC_TERMINAL_TOKEN", "")
    return bool(expected and isinstance(token, str) and compare_digest(expected.encode(), token.encode()))


def environment():
    # Do not pass the server's model credentials or terminal capability to children.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "HOME", "USER", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "USERPROFILE",
        "LANG", "LC_ALL", "VIRTUAL_ENV", "APPDATA", "LOCALAPPDATA", "PATHEXT", "COMSPEC",
        "OPTILAND_AGF_PATH", "OPTICCOPILOT_ZEMAX_DATA",
    }}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    return env


def run(command: Command, *, approval=False):
    config = configuration()
    if not config:
        raise ValueError("终端未启用。请配置工作目录、终端令牌和 Shell。")
    if approval:
        jobs.ask_terminal({**config, **command.model_dump()})
    jobs.progress("终端运行中", 0)
    env = environment()
    flags = ["-NoProfile", "-NonInteractive", "-Command"] if os.name == "nt" else ["--noprofile", "--norc", "-c"]
    script = command.command
    if os.name == "nt":
        script = "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n" + script
    try:
        proc = subprocess.Popen(
            [config["shell"], *flags, script], cwd=config["cwd"], env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
    except (OSError, ValueError) as exc:
        raise ValueError(f"终端启动失败，{exc}") from exc
    started = monotonic()
    output = bytearray()
    eof = Event()
    timed_out = truncated = False

    def read():
        nonlocal truncated
        try:
            with proc.stdout as pipe:
                while chunk := pipe.read1(4096):
                    output.extend(chunk)
                    if len(output) > 16384:
                        del output[:-16384]
                        truncated = True
        finally:
            eof.set()

    Thread(target=read, daemon=True).start()
    try:
        while not eof.is_set() or proc.poll() is None:
            jobs.check_cancelled()
            jobs.publish(console=output.decode("utf-8", "replace"), truncated=truncated)
            if monotonic() - started >= command.timeout:
                timed_out = True
                break
            if eof.is_set():
                try:
                    proc.wait(timeout=0.15)
                except subprocess.TimeoutExpired:
                    pass
            else:
                eof.wait(0.15)
    finally:
        if os.name == "nt":
            if proc.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait()
        eof.wait(1)
    return {"exit_code": proc.returncode, "timed_out": timed_out, "truncated": truncated,
            "output": output.decode("utf-8", "replace"), "elapsed_s": round(monotonic()-started, 3)}
