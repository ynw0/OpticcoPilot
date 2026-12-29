"""交互式本机终端。手动连接与澄光任务各自持有独立的 PTY。"""

import codecs
import os
import signal
import subprocess
from threading import Event, Lock, Thread
from time import monotonic
from typing import Literal

from pydantic import Field, model_validator

from . import jobs, terminal
from .model import Model


class Size(Model):
    rows: int = Field(ge=1, le=1000)
    cols: int = Field(ge=2, le=2000)


class Shell:
    def __init__(self, config, size: Size):
        env = terminal.environment()
        if os.name == "nt":
            from winpty import PtyProcess, WinptyError as DriverError

            flags = ["-NoLogo", "-NoProfile", "-NoExit", "-Command",
                     "if (Get-Command Set-PSReadLineOption -ErrorAction Ignore) { "
                     "Set-PSReadLineOption -HistorySaveStyle SaveNothing }"]
        else:
            from ptyprocess import PtyProcess, PtyProcessError as DriverError

            env.update(TERM="xterm-256color", HISTFILE=os.devnull, PS1=r"\w \$ ")
            flags = ["--noprofile", "--norc", "-i"]
        self.driver_error = DriverError
        try:
            self.proc = PtyProcess.spawn([config["shell"], *flags], env=env, cwd=config["cwd"],
                                         dimensions=(size.rows, size.cols))
        except DriverError as exc:
            raise OSError("伪终端启动失败") from exc
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def read(self):
        block = self.proc.read(16384)
        return block if isinstance(block, str) else self.decoder.decode(block)

    def write(self, text):
        try:
            self.proc.write(text if os.name == "nt" else text.encode("utf-8"))
        except self.driver_error as exc:
            raise OSError("前台程序已无法接收输入") from exc

    def exit_code(self):
        if self.proc.isalive():
            return None
        if self.proc.exitstatus is not None:
            return self.proc.exitstatus
        return -self.proc.signalstatus if getattr(self.proc, "signalstatus", None) else None

    def close(self):
        if os.name == "nt" and self.proc.isalive():
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
        elif os.name != "nt":
            # Bash 为前台程序创建独立进程组，关闭 shell 前先结束这个作业。
            try:
                foreground = os.tcgetpgrp(self.proc.fd)
                if foreground > 0 and foreground != self.proc.pid:
                    os.killpg(foreground, signal.SIGKILL)
            except OSError:
                pass  # 终端已随前台作业退出。
            # 先唤醒另一个线程的阻塞 read，再关闭 BufferedRWPair。
            self.proc.terminate(force=True)
        self.proc.close(force=True)


class Action(Model):
    operation: Literal["run", "start", "input", "read", "interrupt", "close"] = "run"
    command: str = Field(default="", max_length=8000, description="run 必填，start 可带第一条命令")
    timeout: int = Field(default=60, ge=1, le=600, description="仅用于独立命令 run，单位秒")
    text: str = Field(default="", max_length=8000, description="input 发送给当前前台程序的文字")
    enter: bool = Field(default=True, description="input 末尾是否按回车")
    wait_ms: int = Field(default=1000, ge=0, le=30000, description="交互后观察屏幕的毫秒数，不终止运行进程")

    @model_validator(mode="after")
    def validate_action(self):
        if self.operation == "run" and not self.command.strip():
            raise ValueError("run 需要 command。")
        if self.operation not in ("run", "start") and self.command:
            raise ValueError("会话内请用 input 的 text 发送输入。")
        if self.operation != "input" and self.text:
            raise ValueError("只有 input 可以发送 text。")
        if self.operation == "input" and not self.enter and not self.text:
            raise ValueError("请提供输入内容或发送回车。")
        return self


class AgentTerminal:
    """一轮设计任务内复用进程。连续读取以免服务输出填满终端，按授权返回屏幕。"""

    shell = None

    def _start(self, config):
        import pyte

        size = Size(rows=32, cols=120)
        self.shell = Shell(config, size)
        self.screen = pyte.HistoryScreen(size.cols, size.rows, history=96)
        self.screen.write_process_input = self.shell.write
        self.stream = pyte.Stream(self.screen)
        self.lock = Lock()
        self.done = Event()
        self.error = None
        self.reader = Thread(target=self._drain, daemon=True)
        self.reader.start()

    def _drain(self):
        try:
            while True:
                block = self.shell.read()
                with self.lock:
                    self.stream.feed(block)
        except EOFError:
            pass
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc)
        finally:
            self.done.set()

    def snapshot(self):
        with self.lock:
            lines = ["".join(row[x].data for x in range(self.screen.columns)).rstrip()
                     for row in self.screen.history.top]
            lines.extend(line.rstrip() for line in self.screen.display)
            return "\n".join(lines).rstrip()

    def close(self):
        if self.shell is not None:
            self.shell.close()
            self.reader.join(timeout=1)
            self.shell = None

    def execute(self, action: Action):
        op = action.operation
        if op == "run":
            return terminal.run(terminal.Command(command=action.command, timeout=action.timeout), approval=True)
        config = terminal.configuration()
        if not config:
            raise ValueError("本机终端未启用。")
        if op == "start" and self.shell:
            if not self.done.is_set():
                raise ValueError("已有交互终端。使用 input 继续或 close 退出。")
            self.close()
        if op != "start" and not self.shell:
            raise ValueError("本任务没有交互终端。暂停或结束后进程不保留，请重新申请 start。")
        jobs.ask_terminal({**config, **action.model_dump(),
                           "screen": self.snapshot() if self.shell else ""})
        jobs.check_cancelled()
        if jobs.pause_requested():
            raise jobs.PauseRequested
        try:
            if op == "close":
                output = self.snapshot()
                self.close()
                return {"operation": op, "session_open": False, "output": output}
            if op == "start":
                self._start(config)
                if action.command:
                    self.shell.write(action.command + "\r")
            elif not self.done.is_set():
                if op == "input":
                    self.shell.write(action.text + ("\r" if action.enter else ""))
                elif op == "interrupt":
                    self.shell.write("\x03")
            elif op != "read":
                raise ValueError("交互终端已退出，未执行操作。可用 read 查看最后屏幕。")
            jobs.progress("交互终端 · " + op, 0)
            until = monotonic() + action.wait_ms / 1000
            while not self.done.is_set() and (remaining := until - monotonic()) > 0:
                jobs.check_cancelled()
                if jobs.pause_requested():
                    break
                jobs.publish(console=self.snapshot())
                self.done.wait(min(remaining, 0.2))
            result = {"operation": op, "session_open": not self.done.is_set(),
                      "pid": self.shell.proc.pid, "output": self.snapshot()}
            if not result["session_open"]:
                result["exit_code"] = self.shell.exit_code()
                if self.error:
                    result["error"] = self.error
            return result
        except ImportError as exc:
            raise ValueError("交互终端缺少运行依赖，请按 README 更新工作台安装。") from exc
        except (OSError, EOFError) as exc:
            raise ValueError(f"交互终端 {op} 失败，{exc}") from exc
