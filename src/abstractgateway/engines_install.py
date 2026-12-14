"""Local engine installs a non-technical user can finish without a terminal.

`GET /api/gateway/engines` rows and `POST /api/gateway/engines/{id}/install`
jobs (contract `gateway_engines_v2` / `engine_install_job_v1`, documented in
docs/engines.md). The ORDER every installer follows:

1. USER-LEVEL FIRST. Prebuilt wheels into the gateway's own Python
   environment; vendor-signed apps into a folder this user can already write
   (`/Applications` for an admin account -- the plain drag-to-Applications
   act, no password -- else `~/Applications`). No compiler, no sudo.
2. TOOLS, VISIBLY. A step that needs a compiler (a llama.cpp source build when
   no prebuilt wheel exists) stops in `needs_tools` with the reason BEFORE it
   starts. On macOS the one action is `xcode-select --install`: Apple's own
   installer dialog, no admin rights involved; the job resumes by itself once
   the tools are there.
3. ADMIN ONLY THROUGH THE OS PROMPT, AND ONLY AFTER SAYING SO. A step that
   genuinely needs administrator rights (an app into a `/Applications` this
   user cannot write, Ollama's Linux installer) stops in `needs_admin` with
   the exact reason and command. Nothing elevated runs until a person presses
   Continue; then the gateway asks the OS (macOS: the standard password dialog
   through `osascript ... with administrator privileges`; Linux desktop:
   `pkexec`). There is no `sudo` in a hidden shell anywhere in this module, and
   `_JobContext.run_admin` is the one door every elevated command goes through.

ADR-0026: every job keeps its FULL log (`details`, and a log file on disk),
never a tail; `message` is plain language written for the person pressing the
button, and the log is behind it. Downloads report bytes/total; long steps
heartbeat at least every `HEARTBEAT_S` seconds.

This module does its own subprocess/network work on purpose: AbstractCore's
`engine_install` runs a fixed vendor command and can only report its exit
code, which is what put a 43-line CMake log and "uv exited 1" in front of a
user. Detection (installed? version? running?) is still AbstractCore's, read
through `core_config`; this module adds only what AbstractCore cannot see yet
(apps placed in `~/Applications`).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import plistlib
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ENGINES_SCHEMA = "gateway_engines_v2"
JOB_SCHEMA = "engine_install_job_v1"

STATES = ("queued", "downloading", "installing", "needs_admin", "needs_tools", "done", "failed", "cancelled")
TERMINAL_STATES = frozenset({"done", "failed", "cancelled"})
PAUSED_STATES = frozenset({"needs_admin", "needs_tools"})

#: Seconds of silence after which a running step says it is still working.
HEARTBEAT_S = 3.0

# --- llama.cpp: upstream's prebuilt wheels (abetlen/llama-cpp-python) -----------
# PyPI carries only the sdist, so a plain `pip install llama-cpp-python` is a
# CMake build. Upstream publishes wheels per backend under one flat
# `--find-links` page per backend. The pins match scripts/install.sh (the
# root installer measured them): Metal 0.3.32-0.3.36 wheels fail zip CRC
# checks and uv refuses them, 0.3.28 is the newest that installs.
LLAMA_WHEEL_INDEX = "https://abetlen.github.io/llama-cpp-python/whl"
LLAMA_METAL_PIN = "0.3.28"
LLAMA_CPU_PIN = "0.3.36"
# llama.cpp's CUDA builds of the same pin, by PyTorch's CUDA major (the root installer's rule:
# torch CUDA 13 -> cu130 with driver 580+, CUDA 12 -> cu125 with driver 525+). An update on an
# NVIDIA host keeps the CUDA build: the CPU wheel would silently drop GPU offload.
LLAMA_CUDA_BUILDS = {"13": "cu130", "12": "cu125"}
# ADR 0003 (engine installation contract): prebuilt binaries only. The native packages an
# AbstractCore setting pulls in are installed from wheels only; a missing wheel refuses the
# install with its reason, never a source build (a compiler on an operator's server is not a
# prerequisite: OVH 2026-10-29, a Hugging Face install started building llama.cpp from source).
PREBUILT_ONLY = ("llama-cpp-python", "torch", "torchvision", "torchaudio", "vllm", "mlx", "mlx-lm", "mlx-metal")

# --- Ollama -----------------------------------------------------------------------
OLLAMA_RELEASES = "https://github.com/ollama/ollama/releases"
OLLAMA_MAC_ASSET = "Ollama-darwin.zip"
# Ollama's Linux build, as its own installer fetches it (`ollama-linux-<arch>.tar.zst`: bin/ollama and
# lib/ollama), unpacked into ~/.local for the account running the gateway: no administrator, ever
# (operator 2026-10-29: "the gateway never requires admin rights for an engine").
OLLAMA_LINUX_ARCH = {"x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
OLLAMA_USER_UNIT = "ollama.service"
#: Developer ID team that signs Ollama.app ("Infra Technologies, Inc").
OLLAMA_TEAM_ID = "3MU9H2V9Y9"
OLLAMA_BUNDLE_ID = "com.electron.ollama"
OLLAMA_LINUX_SCRIPT = "curl -fsSL https://ollama.com/install.sh | sh"
OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"

# --- LM Studio ------------------------------------------------------------------------
#: Redirects to the current signed dmg on installers.lmstudio.ai.
LMSTUDIO_MAC_LATEST = "https://lmstudio.ai/download/latest/darwin/arm64"
#: Developer ID team that signs LM Studio.app ("Element Labs Inc").
LMSTUDIO_TEAM_ID = "D65G88RHWN"
LMSTUDIO_LINUX_SCRIPT = "curl -fsSL https://lmstudio.ai/install.sh | bash"
LMSTUDIO_DEFAULT_URL = "http://127.0.0.1:1234"

_USER_AGENT = "abstractgateway-engine-installer"
#: The Windows one-line installer (AbstractFramework); it brings llama.cpp's prebuilt build.
WINDOWS_INSTALLER_COMMAND = 'powershell -ExecutionPolicy ByPass -c "irm https://abstractframework.ai/install.ps1 | iex"'

# --- Python engines arrive ONLY with an AbstractCore install setting ---------------------
# Operator ruling (2026-09-29): users are only ever advised to install `abstractcore`,
# `abstractcore[apple]` (Apple silicon) or `abstractcore[gpu]` (GPU machines), never a bare
# engine package. MLX, llama.cpp, Hugging Face and vLLM rows therefore install this host's
# setting; a host with no setting (an Intel Mac, Windows on ARM, a Rosetta Python) is told
# plainly that the engine is not available there. `host_setting` and the sentence mirror
# `abstractcore.utils.install_settings` (the gateway does not import AbstractCore directly,
# and keeps working on older AbstractCore floors); tests/test_gateway_engines_install.py
# compares both with AbstractCore's so they cannot drift.
def host_setting(os_id: Optional[str], arch: Optional[str]) -> Optional[str]:
    """``apple`` (macOS arm64), ``gpu`` (Linux, Windows x86_64) or None."""

    os_key = str(os_id or "").strip().lower()
    arch_key = str(arch or "").strip().lower()
    if os_key == "darwin":
        return "apple" if arch_key in {"arm64", "aarch64"} else None
    if os_key == "linux":
        return "gpu"
    if os_key in {"windows", "win32"}:
        return "gpu" if arch_key in {"x86_64", "amd64", "x64"} else None
    return None


def _not_available_here(what: str) -> str:
    return (
        f"{what} is not available on this machine with AbstractCore's install settings "
        "(light: every remote provider; apple: Apple silicon; gpu: NVIDIA or AMD on Linux, NVIDIA on "
        "Windows x86_64); "
        "use a remote provider or a local server such as Ollama or LM Studio"
    )


_SETTING_ENGINE_WHAT = {
    "llamacpp": "The in-process llama.cpp engine (GGUF models)",
    "huggingface": "The Hugging Face Transformers engine",
}

ENGINE_TEXT: Dict[str, Dict[str, str]] = {
    "ollama": {
        "name": "Ollama",
        "description": "A local model server with its own model library. Runs in the background (menu bar on macOS, notification area on Windows) and starts at login.",
        "download_url": "https://ollama.com/download",
        "docs_url": "https://docs.ollama.com",
    },
    "lmstudio": {
        "name": "LM Studio",
        "description": "A desktop app to find, download and serve local models, with a local server for other apps.",
        "download_url": "https://lmstudio.ai/download",
        "docs_url": "https://lmstudio.ai/docs",
    },
    "mlx": {
        "name": "MLX (mlx-lm)",
        "description": "Apple's machine-learning framework: the fastest way to run models on an Apple Silicon Mac.",
        "download_url": "https://pypi.org/project/mlx-lm/",
        "docs_url": "https://github.com/ml-explore/mlx-lm",
    },
    "llamacpp": {
        "name": "llama.cpp",
        "description": "Runs GGUF model files inside the gateway: Metal on Apple Silicon; on Windows the installer's CUDA, Vulkan or CPU build; on Linux its CUDA build with the gpu setting on an NVIDIA GPU, else the CPU build.",
        "download_url": "https://github.com/abetlen/llama-cpp-python",
        "docs_url": "https://llama-cpp-python.readthedocs.io",
    },
    "vllm": {
        "name": "vLLM",
        "description": "A high-throughput model server for NVIDIA GPUs on Linux.",
        "download_url": "https://docs.vllm.ai/en/latest/getting_started/installation/",
        "docs_url": "https://docs.vllm.ai",
    },
    "huggingface": {
        "name": "Hugging Face (transformers)",
        "description": "PyTorch + transformers inside the gateway, for models no other engine runs. Several GB.",
        "download_url": "https://pypi.org/project/transformers/",
        "docs_url": "https://huggingface.co/docs/transformers",
    },
}
ENGINE_IDS: Tuple[str, ...] = ("ollama", "lmstudio", "mlx", "llamacpp", "vllm", "huggingface")
SERVER_ENGINES = frozenset({"ollama", "lmstudio"})
PYTHON_ENGINES = frozenset({"llamacpp", "mlx", "huggingface", "vllm"})


# ---------------------------------------------------------------------------
# Typed outcomes of a step
# ---------------------------------------------------------------------------


@dataclass
class AdminPrompt:
    """One elevated act, surfaced to a person before it may run."""

    key: str
    reason: str
    command: str  # the exact shell command that runs elevated
    method: str  # osascript | pkexec | manual
    prompt_text: str = ""

    def public(self) -> Dict[str, Any]:
        label = {
            "osascript": "Continue with administrator password",
            "pkexec": "Continue with administrator password",
            "manual": "I ran it -- re-check",
        }[self.method]
        return {
            "key": self.key,
            "reason": self.reason,
            "command": self.command,
            "method": self.method,
            "button": label,
            "prompt_text": self.prompt_text or self.reason,
            "where": "the gateway host's screen" if self.method != "manual" else "a terminal on the gateway host",
        }


@dataclass
class ToolsPrompt:
    key: str
    reason: str
    tools: str
    action_kind: str  # xcode_select_install | manual
    command: str
    started: bool = False

    def public(self) -> Dict[str, Any]:
        automatic = self.action_kind == "xcode_select_install"
        return {
            "key": self.key,
            "reason": self.reason,
            "tools": self.tools,
            "action": {
                "kind": self.action_kind,
                "command": self.command,
                "available": automatic,
                "button": "Install tools" if automatic else "I installed them -- re-check",
            },
            "started": self.started,
        }


class NeedsAdmin(Exception):
    def __init__(self, prompt: AdminPrompt, message: Optional[str] = None):
        super().__init__(prompt.reason)
        self.prompt = prompt
        self.message = message


class NeedsTools(Exception):
    def __init__(self, prompt: ToolsPrompt):
        super().__init__(prompt.reason)
        self.prompt = prompt


def _llama_takes_effect() -> str:
    """Make a new llama.cpp take effect, and say when: the model host child (gateway #28)
    imported the old one, so it is restarted (no model is loaded: the route refused the update
    otherwise); in-process, the next model load uses it."""
    try:
        from . import model_host

        sup = model_host.supervisor()
    except Exception:  # noqa: BLE001
        sup = None
    if sup is not None:
        sup.kill("llama.cpp updated: restarting the model host with the new llama.cpp", requested=True)
        return "The model host restarts with the new llama.cpp; the next model load uses it"
    return "The next model load uses the new llama.cpp"


class InstallFailed(Exception):
    def __init__(self, message: str, *, code: str = "failed"):
        super().__init__(message)
        self.message = message
        self.code = code


class Cancelled(Exception):
    pass


class PrivilegeViolation(RuntimeError):
    """An elevated command was about to run without a surfaced, approved prompt."""


class JobStateError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 409, reason: str = "bad_state"):
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason


# ---------------------------------------------------------------------------
# Host facts
# ---------------------------------------------------------------------------


@dataclass
class HostFacts:
    os_id: str
    arch: str
    accelerator: Optional[str] = None
    macos_version: Optional[Tuple[int, int]] = None
    translated: bool = False  # an x86_64 Python under Rosetta on an Apple Silicon Mac
    libc: Optional[str] = None  # glibc | musl
    is_root: bool = False
    gui_session: bool = True
    python: str = sys.executable

    def public(self) -> Dict[str, Any]:
        return {
            "os": self.os_id,
            "arch": self.arch,
            "accelerator": self.accelerator,
            "macos_version": ".".join(str(p) for p in self.macos_version) if self.macos_version else None,
            "rosetta": self.translated,
            "libc": self.libc,
            "python": self.python,
        }


def _norm_arch(raw: str) -> str:
    raw = (raw or "").lower()
    if raw in {"arm64", "aarch64", "armv8", "arm64e"}:
        return "arm64"
    if raw in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    return raw


def detect_host(accelerator: Optional[str] = None) -> HostFacts:
    system = platform.system().lower()
    os_id = {"darwin": "darwin", "linux": "linux", "windows": "windows"}.get(system, system)
    facts = HostFacts(os_id=os_id, arch=_norm_arch(platform.machine()), accelerator=accelerator)
    if os_id == "darwin":
        try:
            parts = [int(p) for p in (platform.mac_ver()[0] or "0.0").split(".")[:2]]
            facts.macos_version = (parts[0], parts[1] if len(parts) > 1 else 0)
        except ValueError:
            facts.macos_version = None
        try:
            from .host_programs import host_program

            out = subprocess.run([host_program("sysctl"), "-n", "sysctl.proc_translated"], capture_output=True, text=True, timeout=3)
            facts.translated = out.stdout.strip() == "1"
        except Exception:
            facts.translated = False
    if os_id == "linux":
        libc = platform.libc_ver()[0] or ""
        facts.libc = "glibc" if libc == "glibc" else ("musl" if not libc else libc)
        facts.gui_session = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        if facts.accelerator is None:
            facts.accelerator = _linux_accelerator()
    if hasattr(os, "geteuid"):
        facts.is_root = os.geteuid() == 0
    return facts


def _linux_accelerator() -> Optional[str]:
    """"cuda" when an NVIDIA GPU answers `nvidia-smi -L` (the root installer's test), else None.
    The engine installer was built without it (OVH 8080, 2026-10-29): "Update llama.cpp" chose
    the CPU wheel on an NVIDIA server."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        out = subprocess.run([smi, "-L"], capture_output=True, text=True, timeout=10)
        return "cuda" if out.returncode == 0 and "GPU" in (out.stdout or "") else None
    except Exception:
        return None


def _current_login_name() -> str:
    """The account that owns this process, from the password database (the
    uid is the truth; an inherited USER variable can name someone else, e.g.
    under sudo). Empty when it cannot be resolved (the caller then skips the
    chown)."""
    try:
        import pwd

        return str(pwd.getpwuid(os.getuid()).pw_name or "")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Side effects, in one replaceable object (tests substitute a recorder)
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


class System:
    """Every process launch, download and filesystem probe the installers make."""

    def which(self, name: str) -> Optional[str]:
        return shutil.which(name)

    def run(self, argv: List[str], *, env: Optional[Dict[str, str]] = None, timeout: float = 60.0, input_text: Optional[str] = None) -> Tuple[int, str]:
        try:
            proc = subprocess.run(  # noqa: S603 - argv built from constants and paths this module chose
                argv, capture_output=True, text=True, timeout=timeout, env=env, input=input_text,
                stdin=None if input_text is not None else subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            return 127, f"{argv[0]}: not found ({exc})"
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            return 124, out + f"\n{argv[0]}: timed out after {timeout:.0f} s"
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def stream(
        self,
        argv: List[str],
        *,
        env: Optional[Dict[str, str]] = None,
        on_line: Callable[[str], None],
        on_quiet: Callable[[float], None],
        cancel: threading.Event,
        on_proc: Callable[[Optional[subprocess.Popen]], None] = lambda p: None,
    ) -> int:
        try:
            proc = subprocess.Popen(  # noqa: S603
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, bufsize=1, env=env, start_new_session=(os.name != "nt"),
            )
        except FileNotFoundError as exc:
            on_line(f"{argv[0]}: not found ({exc})")
            return 127
        on_proc(proc)
        lines: "queue.Queue[Optional[str]]" = queue.Queue()

        def pump() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                lines.put(raw.rstrip("\n"))
            lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        started = last = time.monotonic()
        try:
            while True:
                if cancel.is_set():
                    _terminate(proc)
                    raise Cancelled()
                try:
                    item = lines.get(timeout=0.5)
                except queue.Empty:
                    if time.monotonic() - last >= HEARTBEAT_S:
                        on_quiet(time.monotonic() - started)
                        last = time.monotonic()
                    continue
                if item is None:
                    break
                on_line(item)
                last = time.monotonic()
            return proc.wait()
        finally:
            on_proc(None)

    def resolve_redirect(self, url: str, timeout: float = 20.0) -> Optional[str]:
        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _USER_AGENT})
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.geturl()
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                return exc.headers.get("Location")
            raise

    def head(self, url: str, timeout: float = 20.0) -> Dict[str, str]:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https constants
            return {k.lower(): v for k, v in resp.headers.items()}

    def fetch_text(self, url: str, timeout: float = 30.0) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.read().decode("utf-8", "replace")

    def http_json(self, url: str, timeout: float = 2.0) -> Optional[Any]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - loopback
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            return None

    def download(
        self,
        url: str,
        dest: Path,
        *,
        on_progress: Callable[[int, Optional[int]], None],
        cancel: threading.Event,
    ) -> Dict[str, Any]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        sha, md5 = hashlib.sha256(), hashlib.md5()  # noqa: S324 - md5 only compares with a vendor ETag
        done = 0
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as fh:  # noqa: S310
            total = int(resp.headers.get("Content-Length") or 0) or None
            final_url = resp.geturl()
            on_progress(0, total)
            while True:
                if cancel.is_set():
                    fh.close()
                    part.unlink(missing_ok=True)
                    raise Cancelled()
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
                sha.update(chunk)
                md5.update(chunk)
                done += len(chunk)
                on_progress(done, total)
        if total is not None and done != total:
            part.unlink(missing_ok=True)
            raise InstallFailed(f"The download stopped early ({done} of {total} bytes). Check the connection and try again.", code="download_incomplete")
        os.replace(part, dest)
        return {"path": str(dest), "bytes": done, "sha256": sha.hexdigest(), "md5": md5.hexdigest(), "final_url": final_url}

    def spawn_detached(self, argv: List[str], *, env: Dict[str, str], log_path: Path) -> int:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(  # noqa: S603
                argv, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                start_new_session=(os.name != "nt"),
            )
        return proc.pid

    def writable_dir(self, path: Path) -> bool:
        return path.is_dir() and os.access(path, os.W_OK | os.X_OK)


def _terminate(proc: subprocess.Popen) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def applescript_admin_argv(command: str, prompt_text: str) -> List[str]:
    """`osascript` argv that shows macOS's standard administrator password dialog."""

    def q(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    return ["osascript", "-e", f"do shell script {q(command)} with prompt {q(prompt_text)} with administrator privileges"]


def pkexec_argv(command: str) -> List[str]:
    return ["pkexec", "/bin/sh", "-c", command]


XCODE_SELECT_INSTALL = ["xcode-select", "--install"]


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class EngineJob:
    def __init__(self, engine: str, *, force: bool, location: str, log_dir: Optional[Path]):
        self.id = "eng_" + uuid.uuid4().hex[:12]
        self.engine = engine
        self.force = force
        self.location = location
        self.state = "queued"
        self.phase = "queued"
        self.percent: Optional[float] = 0.0
        self.bytes_done: Optional[int] = None
        self.bytes_total: Optional[int] = None
        self.message = "Waiting to start"
        self._base_message = self.message
        self.log: List[str] = []
        self.events: List[Dict[str, Any]] = []
        self.admin_prompt: Optional[AdminPrompt] = None
        self.tools_prompt: Optional[ToolsPrompt] = None
        self.approved_admin: set = set()
        self.tools_requested: set = set()
        self.tools_launched: set = set()
        self.cancel_event = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.started_at = _now_iso()
        self.updated_at = self.started_at
        self.finished_at: Optional[str] = None
        self._t0 = time.monotonic()
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[Dict[str, Any]] = None
        self.command: List[str] = []
        self.attempt = 0
        self.lock = threading.RLock()
        self.log_path: Optional[Path] = (log_dir / f"{self.id}.log") if log_dir else None
        self.thread: Optional[threading.Thread] = None
        self._event("queued", "Waiting to start")

    # -- recording ---------------------------------------------------------
    def _write_log(self, line: str) -> None:
        self.log.append(line)
        if self.log_path is not None:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    def _event(self, state: str, message: str) -> None:
        stamp = _now_iso()
        self.events.append({"at": stamp, "state": state, "message": message, "percent": self.percent})
        self._write_log(f"[{stamp}] {state}: {message}")

    def logline(self, line: str) -> None:
        with self.lock:
            self._write_log(line)
            self.updated_at = _now_iso()

    def set_state(self, state: str, message: str, *, percent: Optional[float] = None) -> None:
        assert state in STATES, state
        with self.lock:
            changed = state != self.state or message != self._base_message
            self.state = state
            self._base_message = message
            self.message = message
            if percent is not None and (self.percent is None or percent >= self.percent or state in {"queued", "done"}):
                self.percent = round(float(percent), 1)  # never goes backwards within a run
            self.updated_at = _now_iso()
            if changed:
                self._event(state, message)

    def heartbeat(self, elapsed: float) -> None:
        with self.lock:
            self.message = f"{self._base_message} (still working, {int(elapsed)} s)"
            self.updated_at = _now_iso()

    def set_bytes(self, done: int, total: Optional[int], lo: float, hi: float) -> None:
        with self.lock:
            self.bytes_done, self.bytes_total = done, total
            if total:
                self.percent = max(self.percent or 0.0, round(lo + (hi - lo) * min(1.0, done / total), 1))
                self.message = f"{self._base_message} ({done / 1e6:.0f} of {total / 1e6:.0f} MB)"
            else:
                self.message = f"{self._base_message} ({done / 1e6:.0f} MB)"
            self.updated_at = _now_iso()

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            legacy = {
                "queued": "queued", "downloading": "running", "installing": "running", "needs_admin": "running",
                "needs_tools": "running", "done": "completed", "failed": "failed", "cancelled": "cancelled",
            }[self.state]
            continue_actions: List[str] = []
            if self.state == "needs_admin":
                continue_actions = ["approve_admin"] if self.admin_prompt and self.admin_prompt.method != "manual" else ["recheck"]
            elif self.state == "needs_tools":
                if self.tools_prompt and self.tools_prompt.action_kind == "xcode_select_install" and not self.tools_prompt.started:
                    continue_actions = ["install_tools", "recheck"]
                else:
                    continue_actions = ["recheck"]
            return {
                "schema": JOB_SCHEMA,
                "job_id": self.id,
                "kind": "engine_install",
                "engine": self.engine,
                "engine_name": ENGINE_TEXT.get(self.engine, {}).get("name", self.engine),
                "state": self.state,
                "status": legacy,
                "host_status": legacy,
                "percent": self.percent,
                "bytes_done": self.bytes_done,
                "bytes_total": self.bytes_total,
                "message": self.message,
                "details": "\n".join(self.log),
                "log_path": str(self.log_path) if self.log_path else None,
                "admin_prompt": self.admin_prompt.public() if self.state == "needs_admin" and self.admin_prompt else None,
                "tools_prompt": self.tools_prompt.public() if self.state == "needs_tools" and self.tools_prompt else None,
                "continue_actions": continue_actions,
                "can_cancel": self.state not in TERMINAL_STATES,
                "events": [dict(e) for e in self.events],
                "command": list(self.command),
                "started_at": self.started_at,
                "updated_at": self.updated_at,
                "finished_at": self.finished_at,
                "elapsed_s": round(time.monotonic() - self._t0, 1),
                "force": self.force,
                "location": self.location,
                "dry_run": False,
                "result": dict(self.result) if self.result else None,
                "error": dict(self.error) if self.error else None,
                "cli_equivalent": f"abstractgateway engines install {self.engine} --yes",
            }


class _JobContext:
    """What an installer may do. `run_admin` is the ONLY door to elevation."""

    def __init__(self, job: EngineJob, installer: "EngineInstaller"):
        self.job = job
        self.inst = installer
        self.sys = installer.system

    # progress
    def state(self, state: str, message: str, percent: Optional[float] = None) -> None:
        self.check_cancel()
        self.job.set_state(state, message, percent=percent)

    def log(self, line: str) -> None:
        self.job.logline(line)

    def check_cancel(self) -> None:
        if self.job.cancel_event.is_set():
            raise Cancelled()

    def run(self, argv: List[str], *, timeout: float = 120.0, input_text: Optional[str] = None) -> Tuple[int, str]:
        self.check_cancel()
        self.log("$ " + " ".join(shlex.quote(a) for a in argv))
        # The command runs on a worker thread so the job keeps saying it is
        # alive (codesign / ditto / hdiutil on a 500 MB app take 10-30 s).
        box: Dict[str, Any] = {}

        def work() -> None:
            try:
                box["res"] = self.sys.run(argv, timeout=timeout, input_text=input_text)
            except BaseException as exc:  # re-raised below, on the job's thread
                box["exc"] = exc

        worker = threading.Thread(target=work, daemon=True)
        t0 = time.monotonic()
        worker.start()
        while True:
            worker.join(HEARTBEAT_S)
            if not worker.is_alive():
                break
            self.job.heartbeat(time.monotonic() - t0)
        if "exc" in box:
            raise box["exc"]
        rc, out = box["res"]
        for line in (out or "").splitlines():
            self.log(line)
        self.log(f"(exit {rc})")
        return rc, out

    def stream(self, argv: List[str], *, env: Optional[Dict[str, str]] = None, on_line: Optional[Callable[[str], None]] = None) -> Tuple[int, str]:
        self.check_cancel()
        self.job.command = list(argv)
        self.log("$ " + " ".join(shlex.quote(a) for a in argv))
        captured: List[str] = []

        def line(text: str) -> None:
            captured.append(text)
            self.log(text)
            if on_line is not None:
                on_line(text)

        def set_proc(p: Optional[subprocess.Popen]) -> None:
            self.job.proc = p

        rc = self.sys.stream(argv, env=env, on_line=line, on_quiet=self.job.heartbeat, cancel=self.job.cancel_event, on_proc=set_proc)
        self.log(f"(exit {rc})")
        return rc, "\n".join(captured)

    def download(self, url: str, dest: Path, *, lo: float, hi: float) -> Dict[str, Any]:
        self.log(f"download {url} -> {dest}")
        return self.sys.download(url, dest, on_progress=lambda d, t: self.job.set_bytes(d, t, lo, hi), cancel=self.job.cancel_event)

    # tools & admin
    def require_tools(self, present: Callable[[], bool], prompt: ToolsPrompt) -> None:
        if present():
            return
        job = self.job
        if prompt.action_kind == "xcode_select_install" and prompt.key in job.tools_requested:
            if prompt.key not in job.tools_launched:
                job.tools_launched.add(prompt.key)
                prompt.started = True
                job.tools_prompt = prompt
                self.state("needs_tools", "Apple's installer for the command-line tools is open on the gateway host's screen. "
                           "Click Install there; this continues by itself when it finishes.")
                self.run(list(XCODE_SELECT_INSTALL), timeout=60)
            prompt.started = True
            job.tools_prompt = prompt
            deadline = time.monotonic() + self.inst.tools_wait_s
            waited = 0.0
            while time.monotonic() < deadline:
                self.check_cancel()
                if present():
                    self.log("command-line tools are now installed")
                    return
                time.sleep(self.inst.tools_poll_s)
                waited += self.inst.tools_poll_s
                job.heartbeat(waited)
            prompt.started = True
            raise NeedsTools(prompt)
        raise NeedsTools(prompt)

    def run_admin(self, prompt: AdminPrompt) -> None:
        """Run `prompt.command` with administrator rights -- only after a person approved THIS prompt."""

        job = self.job
        if prompt.key not in job.approved_admin:
            raise NeedsAdmin(prompt)
        # The approval exists only because `continue` saw this very prompt in
        # the `needs_admin` state (see EngineJobRegistry.continue_job).
        if job.admin_prompt is None or job.admin_prompt.key != prompt.key or job.admin_prompt.command != prompt.command:
            raise PrivilegeViolation(f"refusing an elevated command that was never shown: {prompt.command}")
        if prompt.method == "osascript":
            argv = applescript_admin_argv(prompt.command, prompt.prompt_text or prompt.reason)
        elif prompt.method == "pkexec":
            argv = pkexec_argv(prompt.command)
        else:
            # manual: a person ran it in a terminal; re-checking is the caller's job.
            job.approved_admin.discard(prompt.key)
            return
        self.state("installing", "Waiting for the administrator password on the gateway host's screen")
        rc, out = self.run(argv, timeout=15 * 60)
        job.approved_admin.discard(prompt.key)  # one approval, one run
        if rc != 0:
            text = out or ""
            if "-128" in text or "User canceled" in text or "cancelled" in text.lower() or rc == 126:
                raise NeedsAdmin(prompt, message="The administrator password prompt was cancelled. Press Continue to try again.")
            if "-1713" in text or "No user interaction allowed" in text or "not authorized" in text.lower():
                manual = AdminPrompt(prompt.key + ":manual", prompt.reason + " No password dialog can be shown on this host (no desktop session).",
                                     f"sudo sh -c {shlex.quote(prompt.command)}", "manual")
                raise NeedsAdmin(manual, message="The gateway host cannot show a password dialog. Run the command in a terminal on the host, then re-check.")
            raise InstallFailed(f"The administrator step failed ({prompt.reason})", code="admin_step_failed")


# ---------------------------------------------------------------------------
# Installers
# ---------------------------------------------------------------------------


@dataclass
class InstallPlan:
    engine: str
    available: bool
    method: str  # wheel | app | script | unsupported
    target: Optional[str] = None
    needs_admin: bool = False
    admin_reason: Optional[str] = None
    needs_tools: bool = False
    tools_action: Optional[Dict[str, Any]] = None
    notes: str = ""
    command_preview: List[str] = field(default_factory=list)
    steps: List[str] = field(default_factory=list)
    download_bytes: Optional[int] = None

    def public(self, url: Optional[str]) -> Dict[str, Any]:
        return {
            "available": self.available,
            "method": self.method,
            "target": self.target,
            "needs_admin": self.needs_admin,
            "admin_reason": self.admin_reason,
            "needs_tools": self.needs_tools,
            "tools_action": self.tools_action,
            "notes": self.notes,
            "steps": list(self.steps),
            "command_preview": list(self.command_preview),
            # contract-B names the older console and CLI read
            "argv": list(self.command_preview),
            "url": url,
            "requires_admin": self.needs_admin,
            "download_bytes": self.download_bytes,
        }


def _systemd_exec_path(path: Any) -> str:
    """A unit's ExecStart program, always double-quoted: a home directory with a space keeps one
    argument; `"` and `\\` are escaped, and a literal `%` is not read as a systemd specifier."""
    text = str(path).replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


class EngineInstaller:
    """Plans and runs one engine install. Every path and URL is a parameter so a
    scratch prefix can be tested for real without touching the host's own."""

    def __init__(
        self,
        *,
        system: Optional[System] = None,
        host: Optional[HostFacts] = None,
        python: Optional[str] = None,
        cache_dir: Optional[Path] = None,
        home: Optional[Path] = None,
        system_apps_dir: Path = Path("/Applications"),
        ollama_url: str = OLLAMA_DEFAULT_URL,
        lmstudio_url: str = LMSTUDIO_DEFAULT_URL,
        start_mode: str = "app",  # app | serve (serve: run the bundled `ollama serve`, no GUI)
        llama_index: str = LLAMA_WHEEL_INDEX,
        start_timeout_s: float = 60.0,
        tools_wait_s: float = 45 * 60.0,
        tools_poll_s: float = 5.0,
        core_rows: Optional[Dict[str, Dict[str, Any]]] = None,
        legacy_argv: Optional[Callable[[str], List[str]]] = None,
    ):
        self.system = system or System()
        self.host = host or detect_host()
        self.python = python or self.host.python
        self.cache_dir = Path(cache_dir) if cache_dir else _default_engines_cache_dir()
        self.home = Path(home) if home else Path(os.path.expanduser("~"))
        self.system_apps_dir = Path(system_apps_dir)
        self.ollama_url = ollama_url.rstrip("/")
        self.lmstudio_url = lmstudio_url.rstrip("/")
        self.start_mode = start_mode
        self.llama_index = llama_index.rstrip("/")
        self.start_timeout_s = start_timeout_s
        self.tools_wait_s = tools_wait_s
        self.tools_poll_s = tools_poll_s
        self.core_rows = core_rows or {}
        self.legacy_argv = legacy_argv
        self.last_spawned_pid: Optional[int] = None

    # -- support ------------------------------------------------------------
    def support(self, eid: str) -> Tuple[bool, Optional[str]]:
        h = self.host
        mac_arm = h.os_id == "darwin" and h.arch == "arm64"
        if eid == "mlx":
            if h.os_id != "darwin":
                return False, "MLX runs only on Apple Silicon Macs."
            if h.translated:
                return False, "This gateway's Python runs under Rosetta (x86_64); MLX needs a native Apple Silicon Python."
            if h.arch != "arm64":
                return False, "MLX runs only on Apple Silicon Macs; this is an Intel Mac."
            if h.macos_version and h.macos_version < (14, 0):
                return False, "MLX needs macOS 14 (Sonoma) or later."
            return True, None
        if eid == "lmstudio":
            if h.os_id == "darwin" and not mac_arm:
                return False, "LM Studio for Mac needs Apple Silicon (M1 or later); this is an Intel Mac."
            if h.os_id == "darwin" and h.macos_version and h.macos_version < (14, 0):
                return False, "LM Studio needs macOS 14 (Sonoma) or later."
            if h.os_id in {"darwin", "linux", "windows"}:
                return True, None
            return False, f"LM Studio has no build for {h.os_id}."
        if eid == "vllm":
            if h.os_id == "linux" and h.accelerator == "cuda":
                return True, None
            if h.os_id == "darwin":
                return False, "vLLM does not run on macOS. Use MLX, llama.cpp, Ollama or LM Studio here, or point the gateway at a vLLM server on a Linux machine with an NVIDIA GPU."
            if h.os_id == "windows":
                return False, "vLLM has no native Windows build. Run vLLM in WSL2 or on a Linux machine with an NVIDIA GPU and point the gateway at that server; on this computer, llama.cpp, Hugging Face, Ollama and LM Studio run local models."
            return False, "vLLM needs Linux with an NVIDIA GPU (CUDA). Point the gateway at a remote vLLM server instead."
        if eid == "ollama":
            if h.os_id == "darwin" and h.macos_version and h.macos_version < (14, 0):
                return False, "Ollama for Mac needs macOS 14 (Sonoma) or later."
            if h.os_id in {"darwin", "linux", "windows"}:
                return True, None
            return False, f"Ollama has no build for {h.os_id}."
        if eid in {"llamacpp", "huggingface"}:
            if h.os_id not in {"darwin", "linux", "windows"}:
                return False, f"no supported build for {h.os_id}"
            if self.local_setting() is None:
                return False, _not_available_here(_SETTING_ENGINE_WHAT[eid])
            return True, None
        return False, f"unknown engine {eid!r}"

    def local_setting(self) -> Optional[str]:
        """This host's AbstractCore local-engine setting: ``apple`` (native Apple silicon),
        ``gpu`` (Linux, Windows x86_64) or None (Intel Mac, a Rosetta Python, Windows on ARM).

        `host_setting` (AbstractCore's table) decides; the gateway adds only what it alone
        knows: a Python running under Rosetta is not a native Apple silicon Python."""

        h = self.host
        if h.os_id == "darwin" and h.translated:
            return None
        return host_setting(h.os_id, h.arch)

    def _torch_backend_args(self) -> List[str]:
        """``--torch-backend=auto`` for a uv install on Windows: PyPI's Windows PyTorch is the CPU
        build, and uv then takes PyTorch's CUDA build for the NVIDIA driver it finds (pip has no
        such option; it gets PyPI's build)."""

        if self.host.os_id == "windows" and self.pip_prefix()[1:3] == ["pip", "install"]:
            return ["--torch-backend=auto"]
        return []

    def _core_version(self) -> Optional[str]:
        """The AbstractCore version installed in the gateway's Python (kept as it is)."""

        rc, out = self.system.run([self.python, "-c", "import importlib.metadata as m; print(m.version('abstractcore'))"], timeout=30)
        return out.strip().splitlines()[-1] if rc == 0 and out and out.strip() else None

    @staticmethod
    def _core_spec(setting: str, version: Optional[str] = None) -> str:
        return f"abstractcore[{setting}]" + (f"=={version}" if version else "")

    # -- app locations ---------------------------------------------------------
    def user_apps_dir(self) -> Path:
        return self.home / "Applications"

    def app_candidates(self, app_name: str) -> List[Path]:
        return [self.system_apps_dir / app_name, self.user_apps_dir() / app_name]

    def find_app(self, app_name: str) -> Optional[Path]:
        for path in self.app_candidates(app_name):
            if (path / "Contents" / "Info.plist").exists():
                return path
        return None

    def app_target(self, location: str) -> Tuple[Path, bool]:
        """(apps dir, needs admin). `auto` = /Applications when this user can write it, else ~/Applications."""

        if location == "user":
            return self.user_apps_dir(), False
        writable = self.system.writable_dir(self.system_apps_dir)
        if location == "system":
            return self.system_apps_dir, not writable
        return (self.system_apps_dir, False) if writable else (self.user_apps_dir(), False)

    # -- python env helpers ------------------------------------------------------
    def uv(self) -> Optional[str]:
        found = self.system.which("uv")
        if found:
            return found
        for cand in (self.home / ".local" / "bin" / "uv", self.home / ".cargo" / "bin" / "uv", Path("/opt/homebrew/bin/uv"), Path("/usr/local/bin/uv")):
            if cand.exists():
                return str(cand)
        return None

    def pip_prefix(self) -> List[str]:
        uv = self.uv()
        if uv:
            return [uv, "pip", "install", "--python", self.python]
        return [self.python, "-m", "pip", "install", "--disable-pip-version-check"]

    def _llama_wheel(self) -> Optional[Tuple[str, str, str]]:
        """(pin, backend, find-links URL) of the prebuilt wheel for this host, or None."""

        h = self.host
        if h.os_id == "darwin" and h.arch == "arm64" and not h.translated:
            return LLAMA_METAL_PIN, "metal", f"{self.llama_index}/metal/llama-cpp-python/"
        if h.os_id == "linux" and h.arch in {"x86_64", "arm64"}:
            cuda = (self._torch_cuda_build() or self._installed_llama_cuda_build()) if h.accelerator == "cuda" else None
            if cuda:
                return LLAMA_CPU_PIN, cuda, f"{self.llama_index}/{cuda}/llama-cpp-python/"
            return LLAMA_CPU_PIN, "cpu", f"{self.llama_index}/cpu/llama-cpp-python/"
        if h.os_id == "windows" and h.arch == "x86_64":
            return LLAMA_CPU_PIN, "cpu", f"{self.llama_index}/cpu/llama-cpp-python/"
        return None

    def _torch_cuda_build(self) -> Optional[str]:
        """The llama.cpp CUDA build matching the gateway environment's PyTorch CUDA major, or
        None (no torch, a CPU torch, or a CUDA major with no llama.cpp build)."""
        rc, out = self.system.run([self.python, "-c", "import torch; print(torch.version.cuda or '')"], timeout=120)
        major = (out or "").strip().splitlines()[-1].split(".")[0] if rc == 0 and (out or "").strip() else ""
        return LLAMA_CUDA_BUILDS.get(major)

    def _llama_only_argv(self, version: str, links: str, *extra: str) -> List[str]:
        return [*self.pip_prefix(), f"llama-cpp-python=={version}", "--find-links", links,
                "--only-binary", "llama-cpp-python", "--no-deps", *extra]

    def _llama_build_problem(self, ctx: _JobContext, backend: str, version: str, stage: Optional[Path] = None) -> Optional[str]:
        """Why this llama.cpp (the staged copy, or the installed one) is not fit to serve, or None.
        Loads it in a child Python with the CUDA libraries preloaded, as the gateway does."""
        code = (
            "import json, pathlib, sys\n"
            + (f"sys.path.insert(0, {str(stage)!r})\n" if stage else "")
            + "from abstractcore.utils.windows_dll import prepare_llama_cpp_import\n"
            "prepare_llama_cpp_import()\n"
            "import llama_cpp\n"
            "lib = pathlib.Path(llama_cpp.__file__).parent / 'lib'\n"
            "print('__AG_LLAMA_CHECK__' + json.dumps({'version': llama_cpp.__version__, 'file': llama_cpp.__file__, "
            "'gpu_offload': bool(llama_cpp.llama_supports_gpu_offload()), 'cuda_lib': bool(sorted(lib.glob('libggml-cuda*')))}))\n"
        )
        rc, out = ctx.run([self.python, "-c", code], timeout=180)
        info: Dict[str, Any] = {}
        for line in (out or "").splitlines():
            if line.startswith("__AG_LLAMA_CHECK__"):
                try:
                    info = json.loads(line[len("__AG_LLAMA_CHECK__"):])
                except Exception:
                    info = {}
        if rc != 0 or not info:
            return f"does not load ({_last_error_line(out) or 'see the job log'})"
        if stage and not str(info.get("file") or "").startswith(str(stage)):
            return "was not the copy that loaded (the check found another llama.cpp first)"
        if str(info.get("version")) != version:
            return f"loads as version {info.get('version')}, not {version}"
        if backend.startswith("cu") and not info.get("cuda_lib"):
            return f"came from the {backend} index but carries no libggml-cuda library"
        if (backend.startswith("cu") or backend == "metal") and not info.get("gpu_offload"):
            return f"came from the {backend} index but reports no GPU offload"
        return None

    def _update_llamacpp(self, ctx: _JobContext, old: str, pin: str, backend: str, links: str) -> Dict[str, Any]:
        keep = f"llama.cpp {old} stays installed and unchanged"
        reinstall = ["--reinstall-package", "llama-cpp-python"] if self.pip_prefix()[1:3] == ["pip", "install"] else []
        stage = Path(tempfile.mkdtemp(prefix="ag-llama-stage-"))
        try:
            ctx.state("downloading", f"Downloading the prebuilt llama.cpp {backend} wheel {pin} to check it before it replaces {old}", percent=5)
            rc, out = self._pip(ctx, self._llama_only_argv(pin, links, "--target", str(stage)), lo=5, hi=60)
            if rc != 0:
                raise InstallFailed(f"{keep}: the prebuilt {backend} wheel {pin} did not download ({_last_error_line(out) or 'see the job log'}).", code="update_refused")
            ctx.state("installing", f"Checking that llama.cpp {pin} loads before it replaces {old}", percent=62)
            problem = self._llama_build_problem(ctx, backend, pin, stage)
            if problem:
                raise InstallFailed(f"{keep}: the {backend} wheel {pin} {problem}.", code="update_refused")
            ctx.state("installing", f"Replacing llama.cpp {old} by the checked {backend} wheel {pin}", percent=70)
            rc, out = self._pip(ctx, self._llama_only_argv(pin, links, *reinstall), lo=70, hi=90)
            problem = (f"its install failed: {_last_error_line(out) or 'see the job log'}" if rc != 0
                       else self._llama_build_problem(ctx, backend, pin))
            if problem:
                ctx.log(f"llama.cpp {pin} did not take its place ({problem}); putting {old} back")
                back_rc, _ = self._pip(ctx, self._llama_only_argv(old, links, *reinstall), lo=90, hi=95)
                back = back_rc == 0 and self._llama_build_problem(ctx, backend, old) is None
                raise InstallFailed(
                    f"llama.cpp {pin} did not take its place ({problem}); "
                    + (f"{old} is installed again and serves as before." if back
                       else f"putting {old} back failed too: re-run the installer to repair llama.cpp."),
                    code="update_failed")
            importlib.invalidate_caches()
            return {"installed": True, "version": pin, "previous_version": old, "gpu_offload": backend != "cpu",
                    "location": self.python, "method": f"{backend} wheel (update)", "message": _llama_takes_effect()}
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def _installed_llama_version(self) -> Optional[str]:
        rc, out = self.system.run([self.python, "-c", "import importlib.metadata as m; print(m.version('llama-cpp-python'))"], timeout=60)
        v = (out or "").strip().splitlines()[-1] if rc == 0 and (out or "").strip() else ""
        return v or None

    def _installed_llama_cuda_build(self) -> Optional[str]:
        """The CUDA build of the llama-cpp-python ALREADY installed (the root installer chooses it
        by the driver, not by PyTorch): the CUDA runtime its libggml-cuda links, or None."""
        probe = ("import pathlib, llama_cpp; d = pathlib.Path(llama_cpp.__file__).parent / 'lib'; "
                 "f = next(iter(sorted(d.glob('libggml-cuda*'))), None); "
                 "b = f.read_bytes() if f else b''; "
                 "print('13' if b'libcudart.so.13' in b else ('12' if b'libcudart.so.12' in b else ''))")
        rc, out = self.system.run([self.python, "-c", probe], timeout=120)
        major = (out or "").strip().splitlines()[-1] if rc == 0 and (out or "").strip() else ""
        return LLAMA_CUDA_BUILDS.get(major)

    def _llama_wheel_argv(self, pin: str, links: str, version: Optional[str] = None) -> List[str]:
        # The host's setting, with its llama-cpp-python taken from upstream's prebuilt wheel
        # (`--only-binary`, uv pip and pip alike): the PyPI sdist is never built on this path.
        setting = self.local_setting() or "apple"
        argv = [*self.pip_prefix(), self._core_spec(setting, version), f"llama-cpp-python=={pin}",
                "--find-links", links, *self._prebuilt_only_args()]
        if self.pip_prefix()[1:3] == ["pip", "install"] and "/cu1" in links:
            # uv keeps an installed llama-cpp-python of the same version: a CPU build already there
            # would stay in place of the CUDA one.
            argv += ["--reinstall-package", "llama-cpp-python"]
        return argv

    def _raise_if_no_wheel(self, out: str, *, links: Optional[str] = None) -> None:
        if links is None:
            wheel = self._llama_wheel() if self.host.os_id != "windows" else None
            links = wheel[2] if wheel else None
        sentence = _no_wheel_failure(out, host=self.host, links=links)
        if sentence:
            raise InstallFailed(sentence, code="no_prebuilt_wheel")

    def _prebuilt_only_args(self) -> List[str]:
        out: List[str] = []
        for name in PREBUILT_ONLY:
            out += ["--only-binary", name]
        return out

    def _setting_argv(self, setting: str, version: Optional[str], *, extra: Sequence[str] = ()) -> List[str]:
        """Every install of an AbstractCore setting (llama.cpp, MLX, Hugging Face, vLLM): the setting
        pins llama-cpp-python, so when it is not installed yet its prebuilt wheel for this host is
        named here (the same wheel the llama.cpp install takes); every native package is wheels-only."""
        argv = [*self.pip_prefix(), self._core_spec(setting, version), *extra]
        # On Windows the settings leave llama-cpp-python out (PyPI has only its source build; the
        # AbstractFramework installer adds the prebuilt build), so nothing is named there.
        wheel = self._llama_wheel() if self.host.os_id != "windows" else None
        if wheel and self.host.os_id == "linux" and self.host.accelerator == "cuda" and not wheel[1].startswith("cu"):
            wheel = None  # never the CPU llama.cpp on an NVIDIA host; wheels-only then refuses loudly
        if wheel and not self._installed_llama_version():
            pin, _backend, links = wheel
            argv += [f"llama-cpp-python=={pin}", "--find-links", links]
        return argv + self._prebuilt_only_args()

    _LIBATOMIC_DIRS = ("/usr/lib/x86_64-linux-gnu", "/usr/lib/aarch64-linux-gnu", "/lib/x86_64-linux-gnu",
                       "/lib/aarch64-linux-gnu", "/usr/lib64", "/lib64", "/usr/lib")

    def _libatomic_present(self) -> bool:
        """LM Studio's Linux daemon (llmster) links libatomic.so.1, which minimal server images
        (Ubuntu cloud, Debian slim) lack: its installer then fails half-way (operator QA on the
        OVH test instance, 2026-10-28). Checked BEFORE the installer runs."""
        if self.host.os_id != "linux":
            return True
        rc, out = self.system.run(["ldconfig", "-p"], timeout=10)
        if rc == 0 and out.strip():
            return "libatomic.so.1" in out
        return any(Path(d, "libatomic.so.1").exists() for d in self._LIBATOMIC_DIRS)

    def _libatomic_prompt(self) -> ToolsPrompt:
        return ToolsPrompt(
            "libatomic1",
            "LM Studio's Linux daemon needs the libatomic1 system library, which this server does not have. "
            "An administrator installs it once; then press re-check.",
            "the libatomic1 system library",
            "manual",
            "sudo apt-get install -y libatomic1   # Fedora/RHEL: sudo dnf install -y libatomic",
        )

    # -- plans ----------------------------------------------------------------------------
    def plan(self, eid: str, *, location: str = "auto") -> InstallPlan:
        supported, reason = self.support(eid)
        if not supported:
            return InstallPlan(eid, False, "unsupported", notes=reason or "not supported on this machine")
        h = self.host
        # Windows: the vendor commands AbstractCore plans, except Hugging Face, which installs
        # this gateway's AbstractCore gpu setting at its installed version (below).
        if h.os_id == "windows" and eid == "llamacpp":
            # PyPI has only llama-cpp-python's source build; the AbstractFramework installer
            # (install.ps1) adds the prebuilt CUDA / Vulkan / CPU build that loads on this machine.
            return InstallPlan(eid, False, "wheel", target=self.python,
                               notes=("The in-process llama.cpp engine (GGUF models) comes with the AbstractFramework installer "
                                      "on Windows: run it again (it keeps your settings and data) to add llama.cpp's prebuilt "
                                      "GPU build that matches this computer's NVIDIA driver, or its Vulkan or CPU build."),
                               command_preview=[WINDOWS_INSTALLER_COMMAND], steps=["run the AbstractFramework installer again"])
        if h.os_id == "windows" and eid != "huggingface":
            argv = self.legacy_argv(eid) if self.legacy_argv else []
            return InstallPlan(eid, bool(argv), "script" if eid in SERVER_ENGINES else "wheel", notes="Windows: runs the vendor command AbstractCore plans (unchanged).", command_preview=argv, steps=["run the vendor command"])
        if eid == "llamacpp":
            setting = self.local_setting()
            wheel = self._llama_wheel()
            if wheel:
                pin, backend, links = wheel
                return InstallPlan(
                    eid, True, "wheel", target=self.python,
                    notes=(f"Installs AbstractCore's {setting} setting (every local engine for this machine; several GB) "
                           f"into the gateway's Python, with the prebuilt llama.cpp {backend} wheel {pin}; no compiler, no admin."),
                    command_preview=self._llama_wheel_argv(pin, links),
                    steps=["download the prebuilt wheel", "install into the gateway's Python", "check that it loads"],
                )
            return InstallPlan(
                eid, False, "unsupported",
                notes=_no_prebuilt_llama(h),
            )
        if eid == "mlx":
            return InstallPlan(eid, True, "wheel", target=self.python,
                               notes="Installs AbstractCore's apple setting (every local engine for Apple silicon, including mlx and mlx-lm as prebuilt wheels; several GB) into the gateway's Python; no admin.",
                               command_preview=self._mlx_argv(), steps=["install the apple setting", "check that MLX sees the GPU"])
        if eid == "huggingface":
            setting = self.local_setting()
            return InstallPlan(eid, True, "wheel", target=self.python,
                               notes=f"Installs AbstractCore's {setting} setting (every local engine for this machine, including transformers, torch and huggingface_hub) into the gateway's Python; several GB, no admin.",
                               command_preview=self._setting_argv(setting or "gpu", "<installed>", extra=self._torch_backend_args()), steps=["install", "check that it loads"])
        if eid == "vllm":
            return InstallPlan(eid, True, "wheel", target=self.python,
                               notes="Installs AbstractCore's gpu setting (every local engine for GPU machines, including vLLM: PyTorch + CUDA wheels, several GB) into the gateway's Python; no admin.",
                               command_preview=self._vllm_argv(), steps=["install", "check that it loads"])
        if eid == "ollama":
            if h.os_id == "darwin":
                apps, admin = self.app_target(location)
                return InstallPlan(
                    eid, True, "app", target=str(apps / "Ollama.app"), needs_admin=admin,
                    admin_reason=(f"{apps} is not writable by the gateway's service account; placing Ollama.app there needs an administrator." if admin else None),
                    notes=f"Downloads Ollama's signed macOS app from its official GitHub release, checks its SHA-256 and signature, places it in {apps} and starts it.",
                    command_preview=[f"download {OLLAMA_RELEASES}/latest/download/{OLLAMA_MAC_ASSET}", f"place {apps}/Ollama.app", "open -j -a Ollama.app --args hidden"],
                    steps=["download (about 200 MB)", "verify checksum and signature", f"place in {apps}", "start the server"],
                    download_bytes=None,
                )
            # ADR 0003: the vendor's non-root path (its release archive), whatever account the
            # gateway runs as; never `curl | sh` as root.
            return self._ollama_user_plan()
        if eid == "lmstudio":
            if h.os_id == "darwin":
                apps, admin = self.app_target(location)
                return InstallPlan(
                    eid, True, "app", target=str(apps / "LM Studio.app"), needs_admin=admin,
                    admin_reason=(f"{apps} is not writable by the gateway's service account; placing LM Studio.app there needs an administrator." if admin else None),
                    notes=f"Downloads LM Studio's signed disk image from lmstudio.ai, checks its signature, copies the app to {apps} and starts its local server.",
                    command_preview=[f"download {LMSTUDIO_MAC_LATEST}", "hdiutil attach -readonly -nobrowse", f"ditto 'LM Studio.app' {apps}", "hdiutil detach", "lms server start"],
                    steps=["download (about 570 MB)", "verify signature", f"copy to {apps}", "start the local server"],
                )
            atomic = self._libatomic_present()
            if not atomic and not h.is_root:
                # A system library needs the machine's administrator, which this gateway never asks
                # for (operator 2026-10-29): say so plainly, and what installs here instead.
                here = self._user_space_engines(exclude="lmstudio")
                return InstallPlan(
                    eid, False, "unsupported",
                    notes=("LM Studio's Linux daemon needs the libatomic1 system library, which this machine does not have; "
                           "a system library is installed by the machine's administrator (the AbstractFramework server "
                           "installer adds it). "
                           + (f"Installs here without an administrator: {here}." if here else "No other engine installs here without an administrator either.")),
                )
            prompt = self._libatomic_prompt()
            return InstallPlan(eid, True, "script", needs_tools=not atomic,
                               tools_action=prompt.public()["action"] if not atomic else None,
                               notes="Runs LM Studio's official installer: the headless daemon (llmster) and the `lms` CLI under ~/.lmstudio; no admin."
                               + ("" if atomic else " First, an administrator installs libatomic1 (" + prompt.command.split("   #")[0] + ")."),
                               command_preview=["bash", "-c", LMSTUDIO_LINUX_SCRIPT],
                               steps=(["check libatomic1"] if not atomic else []) + ["run the vendor installer", "start the local server"])
        return InstallPlan(eid, False, "unsupported", notes=f"unknown engine {eid}")

    def _user_space_engines(self, *, exclude: str = "") -> str:
        """The engines that install here without an administrator ("llama.cpp, Ollama and vLLM")."""
        names = []
        for other in ("llamacpp", "ollama", "vllm", "huggingface", "mlx"):
            if other == exclude:
                continue
            try:
                plan = self.plan(other)
            except Exception:  # noqa: BLE001
                continue
            if plan.available and not plan.needs_admin:
                names.append(str(ENGINE_TEXT.get(other, {}).get("name") or other))
        if len(names) <= 1:
            return "".join(names)
        return ", ".join(names[:-1]) + " and " + names[-1]

    def _mlx_argv(self, version: Optional[str] = None) -> List[str]:
        return self._setting_argv("apple", version)

    def _vllm_argv(self, version: Optional[str] = None) -> List[str]:
        extra = ["--torch-backend=auto"] if self.pip_prefix()[1:3] == ["pip", "install"] else []
        return self._setting_argv("gpu", version, extra=extra)

    # -- detection this module adds --------------------------------------------------
    def app_version(self, app: Path) -> Optional[str]:
        try:
            with open(app / "Contents" / "Info.plist", "rb") as fh:
                v = plistlib.load(fh).get("CFBundleShortVersionString")
            return str(v) if v else None
        except Exception:
            return None

    def lms_cli(self) -> Optional[str]:
        found = self.system.which("lms")
        if found:
            return found
        cand = self.home / ".lmstudio" / "bin" / "lms"
        return str(cand) if cand.exists() else None

    # -- run ------------------------------------------------------------------------------
    def install(self, eid: str, ctx: _JobContext) -> Dict[str, Any]:
        supported, reason = self.support(eid)
        if not supported:
            raise InstallFailed(reason or "not supported on this machine", code="unsupported")
        if self.host.os_id == "windows" and eid != "huggingface":
            return self._install_legacy(eid, ctx)
        probe = _ALREADY_PROBES.get(eid)
        if probe and not ctx.job.force:
            rc, out = self.system.run([self.python, "-c", probe], timeout=120)
            for line in (out or "").splitlines():
                if rc == 0 and line.startswith("__AG_VERIFY__"):
                    info = json.loads(line[len("__AG_VERIFY__"):])
                    ctx.log(f"already importable in {self.python}: {info}")
                    return {"installed": True, "already_installed": True, "location": self.python, **info}
        fn = {
            "llamacpp": self._install_llamacpp,
            "mlx": self._install_mlx,
            "huggingface": self._install_huggingface,
            "vllm": self._install_vllm,
            "ollama": self._install_ollama,
            "lmstudio": self._install_lmstudio,
        }[eid]
        if eid in PYTHON_ENGINES:
            return self._atomically(ctx, fn)
        return fn(ctx)

    # ADR 0003: an engine update is atomic -- if the new one fails to install or to load, the
    # packages it changed go back to the versions they had, so the engine installed before stays.
    _SNAPSHOT = ("import json, importlib.metadata as m; "
                 "print('__AG_PKGS__' + json.dumps({(d.metadata['Name'] or '').lower(): d.version "
                 "for d in m.distributions() if d.metadata['Name']}))")

    def _packages(self) -> Optional[Dict[str, str]]:
        rc, out = self.system.run([self.python, "-c", self._SNAPSHOT], timeout=120)
        for line in (out or "").splitlines() if rc == 0 else []:
            if line.startswith("__AG_PKGS__"):
                try:
                    return {str(k): str(v) for k, v in json.loads(line[len("__AG_PKGS__"):]).items()}
                except ValueError:
                    return None
        return None

    def _atomically(self, ctx: "_JobContext", fn: Callable[["_JobContext"], Dict[str, Any]]) -> Dict[str, Any]:
        before = self._packages()
        try:
            return fn(ctx)
        except InstallFailed as exc:
            after = self._packages() if before is not None else None
            changed = sorted(n for n, v in (before or {}).items() if after is not None and after.get(n) != v)
            if not changed:
                raise
            ctx.log("restoring the packages this install changed: " + ", ".join(f"{n}=={before[n]}" for n in changed))
            rc, out = ctx.run([*self.pip_prefix(), "--no-deps", *[f"{n}=={before[n]}" for n in changed],
                               *self._prebuilt_only_args()], timeout=3600)
            if rc != 0:
                raise InstallFailed(f"{exc} Restoring the previous versions also failed ({_last_error_line(out) or 'see the log'}); "
                                    "the log lists them.", code=exc.code) from exc
            loads = ""
            probe = _ALREADY_PROBES.get(getattr(ctx.job, "engine", "") or "")
            if probe:
                rc2, out2 = ctx.run([self.python, "-c", probe], timeout=180)
                info = next((json.loads(l[len("__AG_VERIFY__"):]) for l in (out2 or "").splitlines()
                             if l.startswith("__AG_VERIFY__")), None) if rc2 == 0 else None
                loads = (f" The previous version loads again ({info.get('version')})." if info
                         else " The previous version was reinstalled but does not load; the log shows why.")
            raise InstallFailed(f"{exc} The packages it changed were put back to the versions they had: the engine "
                                "installed before is unchanged." + loads, code=exc.code) from exc

    # wheels -------------------------------------------------------------------------------
    def _abstract_pins(self, ctx: _JobContext) -> List[str]:
        """Keep every `abstract*` package the gateway runs exactly as it is:
        `name==version` requirements for the same install command (never a
        `--constraint <file>`; see apps_desktop.pin_requirements for why)."""

        from .apps_desktop import abstract_pins_argv, pin_requirements

        rc, out = self.system.run(abstract_pins_argv(self.python), timeout=30)
        if rc != 0:
            return []
        try:
            pins = json.loads(out.strip().splitlines()[-1])
        except Exception:
            return []
        if not isinstance(pins, dict) or not pins:
            return []
        reqs = pin_requirements({str(k): str(v) for k, v in pins.items()})
        ctx.log(f"keeping the gateway's own packages as they are: {', '.join(reqs)}")
        return reqs

    def _pip_phases(self, ctx: _JobContext, lo: float, hi: float) -> Callable[[str], None]:
        def on_line(text: str) -> None:
            t = text.strip()
            span = hi - lo
            if t.startswith("Resolved"):
                ctx.job.set_state("downloading", "Resolving packages", percent=lo + 0.15 * span)
            elif t.startswith("Downloading") or t.startswith("Collecting"):
                ctx.job.set_state("downloading", "Downloading packages", percent=lo + 0.35 * span)
            elif t.startswith("Building") or "Building wheel" in t:
                ctx.job.set_state("installing", "Building from source (this takes several minutes)", percent=lo + 0.5 * span)
            elif t.startswith("Prepared") or t.startswith("Installing collected"):
                ctx.job.set_state("installing", "Installing packages", percent=lo + 0.8 * span)
            elif t.startswith("Installed") or t.startswith("Successfully installed"):
                ctx.job.set_state("installing", "Packages installed", percent=lo + 0.95 * span)
        return on_line

    def _pip(self, ctx: _JobContext, argv: List[str], *, lo: float, hi: float, env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
        full_env = dict(os.environ)
        full_env.update(env or {})
        full_env.setdefault("UV_NO_PROGRESS", "1")
        return ctx.stream(argv, env=full_env, on_line=self._pip_phases(ctx, lo, hi))

    def _verify_import(self, ctx: _JobContext, code: str, what: str) -> Dict[str, Any]:
        ctx.state("installing", f"Checking that {what} loads", percent=96)
        rc, out = ctx.run([self.python, "-c", code.replace("print(json.dumps(", "print('__AG_VERIFY__' + json.dumps(")], timeout=180)
        if rc != 0:
            raise InstallFailed(f"{what} installed, but it does not load in the gateway's Python. The log shows why.", code="verify_failed")
        for line in (out or "").splitlines():
            if line.startswith("__AG_VERIFY__"):
                try:
                    return json.loads(line[len("__AG_VERIFY__"):])
                except Exception:
                    break
        return {"output": (out or "").strip()}

    def _install_llamacpp(self, ctx: _JobContext) -> Dict[str, Any]:
        h = self.host
        wheel = self._llama_wheel()
        pins = self._abstract_pins(ctx)
        wheel_error = ""
        setting = self.local_setting()
        if setting is None:
            raise InstallFailed(_not_available_here(_SETTING_ENGINE_WHAT["llamacpp"]), code="unsupported")
        version = self._core_version()
        if wheel and h.os_id == "linux" and h.accelerator == "cuda" and wheel[1] == "cpu":
            # Never replace a GPU llama.cpp by the CPU wheel (merge desk review): no CUDA build
            # could be determined (no CUDA PyTorch, no CUDA llama.cpp installed).
            raise InstallFailed(
                "This computer has an NVIDIA GPU, but neither the gateway's PyTorch nor its llama.cpp has a CUDA "
                "build, so this update would install llama.cpp without GPU offload. Install the GPU stack first "
                "(re-run the installer with --profile gpu), then update llama.cpp.",
                code="needs_cuda_stack",
            )
        old = self._installed_llama_version()
        if old:
            # AN UPDATE (OVH 8080, 2026-10-29): it never leaves the engine broken. The new wheel is
            # downloaded into a staging folder and checked there; only a wheel that loads (with GPU
            # offload on a GPU build) replaces the old one, llama.cpp alone (`--no-deps`: re-resolving
            # AbstractCore's gpu setting built stable-diffusion-cpp-python from source); never a
            # source build, never a compiler.
            if not wheel:
                raise InstallFailed(
                    f"llama.cpp {old} stays installed and unchanged: no prebuilt llama.cpp wheel exists for "
                    f"{h.os_id} {h.arch}, and an update never builds from source.", code="update_refused")
            return self._update_llamacpp(ctx, old, *wheel)
        if wheel:
            pin, backend, links = wheel
            ctx.state("downloading", f"Installing AbstractCore's {setting} setting with the prebuilt llama.cpp {backend} wheel {pin}", percent=5)
            rc, out = self._pip(ctx, [*self._llama_wheel_argv(pin, links, version), *pins], lo=5, hi=90)
            if rc == 0:
                info = self._verify_import(ctx, "from abstractcore.utils.windows_dll import prepare_llama_cpp_import as _p; _p(); import json, llama_cpp; print(json.dumps({'version': llama_cpp.__version__, 'gpu_offload': bool(llama_cpp.llama_supports_gpu_offload())}))", "llama.cpp")
                if h.os_id == "darwin" and h.arch == "arm64" and not info.get("gpu_offload"):
                    ctx.log("warning: llama.cpp loaded but reports no GPU offload (Metal)")
                if backend.startswith("cu"):
                    # A CUDA wheel that does not offload is a FAILURE, never a warning in the log
                    # (OVH 8080, 2026-10-29: the CPU build stayed in place silently).
                    problem = self._llama_build_problem(ctx, backend, pin)
                    if problem:
                        raise InstallFailed(f"llama.cpp {pin} {problem}: the CUDA build did not load. See the job log.",
                                            code="cuda_build_not_loaded")
                importlib.invalidate_caches()
                return {"installed": True, "version": info.get("version"), "gpu_offload": info.get("gpu_offload"), "location": self.python,
                        "method": f"{backend} wheel", "message": _llama_takes_effect()}
            self._raise_if_no_wheel(out, links=links)
            wheel_error = _last_error_line(out)
            ctx.log(f"the prebuilt wheel did not install: {wheel_error}")
            raise InstallFailed(
                f"The prebuilt llama.cpp {backend} wheel {pin} did not install ({wheel_error or 'see the log'}). "
                "Nothing was built from source, and the llama.cpp that was installed before (if any) is kept.",
                code="wheel_failed",
            )
        raise InstallFailed(_no_prebuilt_llama(h), code="no_prebuilt_build")

    def _install_mlx(self, ctx: _JobContext) -> Dict[str, Any]:
        ctx.state("downloading", "Installing AbstractCore's apple setting (MLX as prebuilt wheels)", percent=5)
        rc, out = self._pip(ctx, [*self._mlx_argv(self._core_version()), *self._abstract_pins(ctx)], lo=5, hi=90)
        if rc != 0:
            self._raise_if_no_wheel(out)
            raise InstallFailed("MLX could not be installed: " + (_last_error_line(out) or "see the log"), code="pip_failed")
        info = self._verify_import(ctx, "import json, mlx.core as mx, importlib.metadata as m; print(json.dumps({'version': m.version('mlx'), 'mlx_lm': m.version('mlx-lm'), 'device': str(mx.default_device())}))", "MLX")
        importlib.invalidate_caches()
        return {"installed": True, "version": info.get("version"), "mlx_lm_version": info.get("mlx_lm"), "device": info.get("device"), "location": self.python, "method": "wheel"}

    def _install_huggingface(self, ctx: _JobContext) -> Dict[str, Any]:
        setting = self.local_setting()
        if setting is None:
            raise InstallFailed(_not_available_here(_SETTING_ENGINE_WHAT["huggingface"]), code="unsupported")
        ctx.state("downloading", f"Installing AbstractCore's {setting} setting: transformers and PyTorch (several GB)", percent=5)
        rc, out = self._pip(ctx, [*self._setting_argv(setting, self._core_version(), extra=self._torch_backend_args()),
                                  *self._abstract_pins(ctx)], lo=5, hi=90)
        if rc != 0:
            self._raise_if_no_wheel(out)
            raise InstallFailed("The Hugging Face stack could not be installed: " + (_last_error_line(out) or "see the log"), code="pip_failed")
        info = self._verify_import(ctx, "import json, importlib.metadata as m; import transformers; print(json.dumps({'version': m.version('transformers')}))", "transformers")
        importlib.invalidate_caches()
        return {"installed": True, "version": info.get("version"), "location": self.python, "method": "wheel"}

    def _install_vllm(self, ctx: _JobContext) -> Dict[str, Any]:
        ctx.state("downloading", "Installing AbstractCore's gpu setting: vLLM (PyTorch + CUDA wheels, several GB)", percent=5)
        rc, out = self._pip(ctx, [*self._vllm_argv(self._core_version()), *self._abstract_pins(ctx)], lo=5, hi=90)
        if rc != 0:
            self._raise_if_no_wheel(out)
            raise InstallFailed("vLLM could not be installed: " + (_last_error_line(out) or "see the log"), code="pip_failed")
        info = self._verify_import(ctx, "import json, importlib.metadata as m; import vllm; print(json.dumps({'version': m.version('vllm')}))", "vLLM")
        importlib.invalidate_caches()
        return {"installed": True, "version": info.get("version"), "location": self.python, "method": "wheel"}

    def _install_legacy(self, eid: str, ctx: _JobContext) -> Dict[str, Any]:
        argv = self.legacy_argv(eid) if self.legacy_argv else []
        if not argv:
            raise InstallFailed("No install command for this engine on this host.", code="no_plan")
        ctx.state("installing", f"Running the vendor installer for {ENGINE_TEXT[eid]['name']}", percent=10)
        rc, out = ctx.stream(argv)
        if rc != 0:
            raise InstallFailed(f"The {ENGINE_TEXT[eid]['name']} installer failed: " + (_last_error_line(out) or "see the log"), code="installer_failed")
        return {"installed": True, "location": None, "method": "vendor command"}

    # apps: shared -------------------------------------------------------------------------
    def _verify_signature(self, ctx: _JobContext, app: Path, team_id: str, vendor: str) -> Dict[str, Any]:
        ctx.state("installing", f"Checking {vendor}'s signature", percent=74)
        rc, out = ctx.run(["codesign", "--verify", "--deep", "--strict", str(app)], timeout=300)
        if rc != 0:
            raise InstallFailed(f"The downloaded {app.name} failed Apple's code-signature check; it was not installed.", code="signature_invalid")
        rc, out = ctx.run(["codesign", "-dv", "--verbose=2", str(app)], timeout=60)
        m = re.search(r"TeamIdentifier=(\S+)", out or "")
        if not m or m.group(1) != team_id:
            raise InstallFailed(
                f"The downloaded {app.name} is signed by team {m.group(1) if m else 'unknown'}, not {vendor} ({team_id}); it was not installed.",
                code="signature_team_mismatch",
            )
        rc_gk, out_gk = ctx.run(["spctl", "--assess", "--type", "execute", "--verbose=2", str(app)], timeout=120)
        return {"team_id": team_id, "gatekeeper": "accepted" if rc_gk == 0 else f"not assessed ({_last_error_line(out_gk)})"}

    def _place_app(self, ctx: _JobContext, staged: Path, apps_dir: Path, needs_admin: bool, vendor: str) -> Path:
        dest = apps_dir / staged.name
        if needs_admin:
            user = _current_login_name()
            # Copied beside the installed app, then swapped in (ADR 0003: a failed copy keeps the old one).
            new = shlex.quote(str(dest) + ".new")
            old = shlex.quote(str(dest) + ".old")
            q = shlex.quote(str(dest))
            cmd = (f"/bin/mkdir -p {shlex.quote(str(apps_dir))} && /bin/rm -rf {new} && "
                   f"/usr/bin/ditto {shlex.quote(str(staged))} {new} && "
                   f"{{ [ ! -e {q} ] || /bin/mv {q} {old}; }} && /bin/mv {new} {q} && /bin/rm -rf {old}")
            if user:
                cmd += f" && /usr/sbin/chown -R {shlex.quote(user)}:admin {shlex.quote(str(dest))}"
            prompt = AdminPrompt(
                key=f"place:{dest}",
                reason=f"Copying {staged.name} into {apps_dir}, which the gateway's service account cannot write, needs an administrator.",
                command=cmd,
                method="osascript",
                prompt_text=f"AbstractGateway wants to install {vendor} in {apps_dir}.",
            )
            ctx.state("installing", f"Placing {staged.name} in {apps_dir} (administrator)", percent=85)
            ctx.run_admin(prompt)
        else:
            apps_dir.mkdir(parents=True, exist_ok=True)
            ctx.state("installing", f"Placing {staged.name} in {apps_dir}", percent=85)
            aside = None
            if dest.exists():
                aside = dest.with_name(dest.name + f".replaced-{int(time.time())}")
                os.rename(dest, aside)
            rc, _ = ctx.run(["ditto", str(staged), str(dest)], timeout=900)
            if rc != 0:
                # ADR 0003, atomic update: a half-copied app goes, the previous one comes back.
                if dest.exists():
                    shutil.rmtree(dest, ignore_errors=True)
                if aside is not None:
                    os.rename(aside, dest)
                raise InstallFailed(f"Copying {staged.name} to {apps_dir} failed; the version installed before (if any) "
                                    "is unchanged. The log shows why.", code="place_failed")
            if aside is not None:
                shutil.rmtree(aside, ignore_errors=True)
        if not (dest / "Contents" / "Info.plist").exists():
            raise InstallFailed(f"{dest} is not there after the copy.", code="place_failed")
        return dest

    def _wait_http(self, ctx: Optional[_JobContext], url: str, what: str) -> Optional[Any]:
        deadline = time.monotonic() + self.start_timeout_s
        t0 = time.monotonic()
        while time.monotonic() < deadline:
            if ctx is not None:
                ctx.check_cancel()
            got = self.system.http_json(url, timeout=2.0)
            if got is not None:
                return got
            if ctx is not None:
                ctx.job.heartbeat(time.monotonic() - t0)
            time.sleep(1.0)
        return None

    # Ollama -------------------------------------------------------------------------------
    def _ollama_release(self, ctx: _JobContext, asset: str = OLLAMA_MAC_ASSET) -> Tuple[str, str, Optional[str]]:
        """(tag, asset url, expected sha256) from Ollama's official GitHub release."""

        loc = ""
        try:
            loc = self.system.resolve_redirect(f"{OLLAMA_RELEASES}/latest") or ""
        except Exception as exc:
            ctx.log(f"could not resolve the latest Ollama release: {exc}")
        m = re.search(r"/tag/(v[\w.\-]+)", loc)
        if not m:
            raise InstallFailed("Could not find the current Ollama release on GitHub. Check the internet connection and try again.", code="release_lookup_failed")
        tag = m.group(1)
        base = f"{OLLAMA_RELEASES}/download/{tag}"
        expected: Optional[str] = None
        try:
            sums = self.system.fetch_text(f"{base}/sha256sum.txt")
            for line in sums.splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1].lstrip("./") == asset:
                    expected = parts[0].lower()
        except Exception as exc:
            ctx.log(f"sha256sum.txt unavailable: {exc}")
        if not expected:
            raise InstallFailed(f"Ollama {tag} publishes no checksum for {asset}; not installing an unverified download.", code="checksum_unavailable")
        return tag, f"{base}/{asset}", expected

    def _install_ollama(self, ctx: _JobContext) -> Dict[str, Any]:
        if self.host.os_id == "linux":
            return self._install_ollama_linux(ctx)
        job = ctx.job
        existing = self.find_app("Ollama.app")
        if existing and not job.force:
            ctx.log(f"Ollama.app already at {existing}")
            status = self.start_ollama(ctx)
            return {"installed": True, "already_installed": True, "location": str(existing), "version": self.app_version(existing), **status}
        apps_dir, needs_admin = self.app_target(job.location)
        ctx.state("downloading", "Finding the current Ollama release", percent=1)
        tag, url, expected = self._ollama_release(ctx)
        dest = self.cache_dir / "downloads" / f"Ollama-darwin-{tag}.zip"
        if dest.exists() and sha256_file(dest) == expected:
            ctx.log(f"reusing the verified download {dest}")
            job.set_bytes(dest.stat().st_size, dest.stat().st_size, 2, 70)
        else:
            ctx.state("downloading", f"Downloading Ollama {tag}", percent=2)
            got = ctx.download(url, dest, lo=2, hi=70)
            if got["sha256"] != expected:
                dest.unlink(missing_ok=True)
                raise InstallFailed(f"The Ollama download does not match its published SHA-256; it was deleted and not installed.", code="checksum_mismatch")
            ctx.log(f"sha256 verified: {expected}")
        ctx.state("installing", "Unpacking Ollama.app", percent=72)
        staging = self.cache_dir / "staging" / job.id
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        rc, _ = ctx.run(["ditto", "-x", "-k", str(dest), str(staging)], timeout=600)
        app = staging / "Ollama.app"
        if rc != 0 or not app.exists():
            raise InstallFailed("The Ollama download could not be unpacked; the log shows why.", code="unpack_failed")
        signature = self._verify_signature(ctx, app, OLLAMA_TEAM_ID, "Ollama")
        placed = self._place_app(ctx, app, apps_dir, needs_admin, "Ollama")
        shutil.rmtree(staging, ignore_errors=True)
        ctx.state("installing", "Starting Ollama", percent=92)
        status = self.start_ollama(ctx)
        return {"installed": True, "location": str(placed), "version": self.app_version(placed), "release": tag, "sha256": expected, "signature": signature, **status}

    def ollama_user_binary(self) -> Path:
        return self.home / ".local" / "bin" / "ollama"

    def _ollama_binary(self) -> Optional[str]:
        """The `ollama` on PATH, else the one this gateway unpacked into ~/.local (a service's PATH
        often leaves ~/.local/bin out)."""
        found = self.system.which("ollama")
        if found:
            return found
        user = self.ollama_user_binary()
        return str(user) if user.exists() else None

    def _ollama_user_plan(self) -> "InstallPlan":
        arch = OLLAMA_LINUX_ARCH.get(self.host.arch)
        if arch is None:
            return InstallPlan("ollama", False, "unsupported", notes=f"Ollama publishes no Linux build for {self.host.arch}.")
        if not self.system.which("zstd"):
            return InstallPlan(
                "ollama", False, "unsupported",
                notes=("Ollama's Linux build is a .tar.zst archive and this machine has no `zstd` to unpack it. "
                       "The AbstractFramework server installer adds it; or install it with the system's packages."),
            )
        asset = f"ollama-linux-{arch}.tar.zst"
        dest = self.home / ".local"
        return InstallPlan(
            "ollama", True, "user_archive", target=str(dest),
            notes=(f"Downloads Ollama's official Linux build ({asset}, about 1.5 GB) from its GitHub release, checks its "
                   f"SHA-256, unpacks it into {dest} (bin/ollama, lib/ollama) under the gateway's service account, once "
                   "for this computer and shared by every user of the gateway, no administrator, and starts `ollama "
                   "serve` on its default port as a user service."),
            command_preview=[f"download {OLLAMA_RELEASES}/latest/download/{asset}", f"zstd -d | tar -x -C {dest}",
                             f"systemctl --user enable --now {OLLAMA_USER_UNIT}"],
            steps=["download (about 1.5 GB)", "verify checksum", f"unpack into {dest}", "start the server"],
        )

    def _install_ollama_user(self, ctx: _JobContext) -> Dict[str, Any]:
        """Ollama for the account running the gateway: the verified archive into ~/.local, then
        `ollama serve` as a systemd user service (a detached process when there is no user bus)."""
        plan = self._ollama_user_plan()
        if not plan.available:
            raise InstallFailed(plan.notes, code="unsupported")
        arch = OLLAMA_LINUX_ARCH[self.host.arch]
        asset = f"ollama-linux-{arch}.tar.zst"
        ctx.state("downloading", "Finding the current Ollama release", percent=1)
        tag, url, expected = self._ollama_release(ctx, asset)
        archive = self.cache_dir / "downloads" / f"{tag}-{asset}"
        if archive.exists() and sha256_file(archive) == expected:
            ctx.log(f"reusing the verified download {archive}")
        else:
            ctx.state("downloading", f"Downloading Ollama {tag}", percent=2)
            got = ctx.download(url, archive, lo=2, hi=80)
            if got["sha256"] != expected:
                archive.unlink(missing_ok=True)
                raise InstallFailed("The Ollama download does not match its published SHA-256; it was deleted and not installed.", code="checksum_mismatch")
            ctx.log(f"sha256 verified: {expected}")
        dest = self.home / ".local"
        dest.mkdir(parents=True, exist_ok=True)
        ctx.state("installing", f"Unpacking Ollama into {dest}", percent=82)
        # ADR 0003, atomic update: unpack beside the installed Ollama, then swap it in; a failed
        # unpack leaves the installed one exactly as it was.
        staging = dest / f".ollama-staging-{uuid.uuid4().hex[:8]}"
        staging.mkdir(parents=True)
        try:
            rc, _ = ctx.run(["sh", "-c", f"zstd -d -c {shlex.quote(str(archive))} | tar -xf - -C {shlex.quote(str(staging))}"], timeout=1800)
            if rc != 0 or not (staging / "bin" / "ollama").exists():
                raise InstallFailed("The Ollama download could not be unpacked; the Ollama installed before (if any) is "
                                    "unchanged. The log shows why.", code="unpack_failed")
            _swap_in(staging / "bin" / "ollama", dest / "bin" / "ollama")
            if (staging / "lib" / "ollama").exists():
                _swap_in(staging / "lib" / "ollama", dest / "lib" / "ollama")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        binary = self.ollama_user_binary()
        archive.unlink(missing_ok=True)
        ctx.state("installing", "Starting Ollama", percent=92)
        started = self._start_ollama_user_service(ctx, binary)
        got = self._wait_http(ctx, self.ollama_url + "/api/version", "Ollama")
        return {"installed": True, "location": str(binary), "release": tag, "sha256": expected, "service": started,
                "running": got is not None, "server_version": (got or {}).get("version"), "base_url": self.ollama_url}

    def _start_ollama_user_service(self, ctx: _JobContext, binary: Path) -> str:
        """`ollama serve` under the user's systemd (restarts with it, starts at boot when lingering is
        on), else a detached process of this gateway. Returns which one."""
        rc, _ = ctx.run(["systemctl", "--user", "show-environment"], timeout=15) if self.system.which("systemctl") else (1, "")
        if rc == 0:
            unit_dir = self.home / ".config" / "systemd" / "user"
            unit_dir.mkdir(parents=True, exist_ok=True)
            host = urllib.parse.urlparse(self.ollama_url).netloc
            (unit_dir / OLLAMA_USER_UNIT).write_text(
                "# Written by AbstractGateway (Ollama for this computer, under the gateway's service account, in ~/.local).\n"
                "[Unit]\nDescription=Ollama (user)\nAfter=network-online.target\n\n"
                f"[Service]\nExecStart={_systemd_exec_path(binary)} serve\nEnvironment=OLLAMA_HOST={host}\nRestart=on-failure\nRestartSec=3\n\n"
                "[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            ctx.run(["systemctl", "--user", "daemon-reload"], timeout=30)
            rc2, out = ctx.run(["systemctl", "--user", "enable", "--now", OLLAMA_USER_UNIT], timeout=60)
            if rc2 == 0:
                return "systemd-user"
            ctx.log(f"systemctl --user could not start {OLLAMA_USER_UNIT}: {_last_error_line(out) or out[-300:]}")
        self._spawn_ollama_serve(None, ctx.log, binary=str(binary))
        return "detached"

    def _install_ollama_linux(self, ctx: _JobContext) -> Dict[str, Any]:
        if self._ollama_binary() and not ctx.job.force:
            return {"installed": True, "already_installed": True, **self.start_ollama(ctx)}
        return self._install_ollama_user(ctx)

    def start_ollama(self, ctx: Optional[_JobContext] = None) -> Dict[str, Any]:
        got = self.system.http_json(self.ollama_url + "/api/version")
        if got is not None:
            return {"running": True, "server_version": got.get("version"), "base_url": self.ollama_url, "started": False}
        app = self.find_app("Ollama.app") if self.host.os_id == "darwin" else None
        log = (lambda s: ctx.log(s)) if ctx else (lambda s: None)
        if app is not None and self.start_mode == "app" and self.ollama_url == OLLAMA_DEFAULT_URL:
            argv = ["open", "-j", "-g", "-a", str(app), "--args", "hidden"]
            if not str(app).startswith(str(self.system_apps_dir) + "/"):
                # Outside /Applications the app would ask to move itself there; `--fast-startup` skips that prompt.
                argv.append("--fast-startup")
            rc, out = (ctx.run(argv, timeout=30) if ctx else self.system.run(argv, timeout=30))
            if rc != 0:
                log("`open` could not start the app (no desktop session?); starting the bundled server instead")
                self._spawn_ollama_serve(app, log)
        elif app is not None:
            self._spawn_ollama_serve(app, log)
        elif self._ollama_binary():
            self._spawn_ollama_serve(None, log, binary=self._ollama_binary())
        else:
            return {"running": False, "base_url": self.ollama_url, "started": False, "message": "Ollama is not installed"}
        got = self._wait_http(ctx, self.ollama_url + "/api/version", "Ollama")
        if got is None:
            raise InstallFailed(f"Ollama was installed but its server did not answer at {self.ollama_url} within {int(self.start_timeout_s)} s.", code="start_failed")
        return {"running": True, "server_version": got.get("version"), "base_url": self.ollama_url, "started": True}

    def _spawn_ollama_serve(self, app: Optional[Path], log: Callable[[str], None], *, binary: Optional[str] = None) -> None:
        binary = binary or (str(app / "Contents" / "Resources" / "ollama") if app else (self.system.which("ollama") or "ollama"))
        env = dict(os.environ)
        env["OLLAMA_HOST"] = urllib.parse.urlparse(self.ollama_url).netloc
        env["HOME"] = str(self.home)
        log_path = self.cache_dir / "logs" / "ollama-serve.log"
        pid = self.system.spawn_detached([binary, "serve"], env=env, log_path=log_path)
        log(f"started `{binary} serve` (pid {pid}, OLLAMA_HOST={env['OLLAMA_HOST']}, log {log_path})")
        self.last_spawned_pid = pid

    def stop_ollama(self) -> Dict[str, Any]:
        if self.last_spawned_pid:
            try:
                os.kill(self.last_spawned_pid, signal.SIGTERM)
                out = f"stopped pid {self.last_spawned_pid}"
            except OSError as exc:
                out = f"pid {self.last_spawned_pid}: {exc}"
            self.last_spawned_pid = None
        elif self.host.os_id == "darwin" and self.start_mode == "app":
            # Not elevated: asks the app to quit, as its menu's Quit does.
            rc, out = self.system.run(["osascript", "-e", f'tell application id "{OLLAMA_BUNDLE_ID}" to quit'], timeout=30)
        else:
            return {"running": self.system.http_json(self.ollama_url + "/api/version") is not None, "base_url": self.ollama_url,
                    "message": "This Ollama runs as a system service; stop it with the host's service manager (systemctl stop ollama)."}
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:
            if self.system.http_json(self.ollama_url + "/api/version") is None:
                return {"running": False, "base_url": self.ollama_url, "output": out}
            time.sleep(0.5)
        return {"running": True, "base_url": self.ollama_url, "output": out, "message": "Ollama is still answering"}

    # LM Studio ------------------------------------------------------------------------
    def _install_lmstudio(self, ctx: _JobContext) -> Dict[str, Any]:
        if self.host.os_id == "linux":
            if self.lms_cli() and not ctx.job.force:
                return {"installed": True, "already_installed": True, "cli": self.lms_cli(), **self.start_lmstudio(ctx)}
            ctx.require_tools(self._libatomic_present, self._libatomic_prompt())
            ctx.state("installing", "Running LM Studio's official installer (headless daemon and lms CLI)", percent=10)
            rc, out = ctx.stream(["bash", "-c", LMSTUDIO_LINUX_SCRIPT])
            if rc != 0:
                raise InstallFailed("LM Studio's installer failed: " + (_last_error_line(out) or "see the log"), code="installer_failed")
            return {"installed": True, "cli": self.lms_cli(), **self.start_lmstudio(ctx)}
        job = ctx.job
        existing = self.find_app("LM Studio.app")
        if existing and not job.force:
            return {"installed": True, "already_installed": True, "location": str(existing), "version": self.app_version(existing), **self.start_lmstudio(ctx)}
        apps_dir, needs_admin = self.app_target(job.location)
        ctx.state("downloading", "Finding the current LM Studio release", percent=1)
        try:
            url = self.system.resolve_redirect(LMSTUDIO_MAC_LATEST) or ""
        except Exception as exc:
            ctx.log(f"could not resolve the LM Studio download: {exc}")
            url = ""
        if not url.startswith("https://") or not url.endswith(".dmg"):
            raise InstallFailed("Could not find the current LM Studio download on lmstudio.ai. Check the internet connection and try again.", code="release_lookup_failed")
        name = url.rsplit("/", 1)[-1]
        version = (re.search(r"LM-Studio-([\w.\-]+)-arm64\.dmg", name) or [None, None])[1]
        etag = ""
        try:
            etag = (self.system.head(url).get("etag") or "").strip('"')
        except Exception as exc:
            ctx.log(f"HEAD {url} failed: {exc}")
        dest = self.cache_dir / "downloads" / name
        if dest.exists() and re.fullmatch(r"[0-9a-f]{32}", etag) and _md5_file(dest) == etag:
            ctx.log(f"reusing the verified download {dest}")
            job.set_bytes(dest.stat().st_size, dest.stat().st_size, 2, 70)
        else:
            ctx.state("downloading", f"Downloading LM Studio {version or ''}".strip(), percent=2)
            got = ctx.download(url, dest, lo=2, hi=70)
            if re.fullmatch(r"[0-9a-f]{32}", etag):
                if got["md5"] != etag:
                    dest.unlink(missing_ok=True)
                    raise InstallFailed("The LM Studio download is corrupted (it does not match the server's checksum); it was deleted.", code="checksum_mismatch")
                ctx.log(f"md5 matches the server ETag {etag} (transfer integrity; authenticity is the code signature below)")
            else:
                ctx.log("the server published no single-part ETag; authenticity rests on the code signature check")
        mount = self.cache_dir / "mnt" / job.id
        mount.mkdir(parents=True, exist_ok=True)
        ctx.state("installing", "Opening the LM Studio disk image", percent=71)
        rc, out = ctx.run(["hdiutil", "attach", "-nobrowse", "-noautoopen", "-readonly", "-mountpoint", str(mount), str(dest)], timeout=600, input_text="Y\n")
        if rc != 0:
            raise InstallFailed("The LM Studio disk image could not be opened; the log shows why.", code="mount_failed")
        try:
            apps = sorted(mount.glob("*.app"))
            if not apps:
                raise InstallFailed("The LM Studio disk image holds no app.", code="unpack_failed")
            staged = apps[0]
            signature = self._verify_signature(ctx, staged, LMSTUDIO_TEAM_ID, "LM Studio")
            placed = self._place_app(ctx, staged, apps_dir, needs_admin, "LM Studio")
        finally:
            rc_d, _ = ctx.run(["hdiutil", "detach", str(mount)], timeout=120)
            if rc_d != 0:
                ctx.run(["hdiutil", "detach", "-force", str(mount)], timeout=120)
        result = {"installed": True, "location": str(placed), "version": self.app_version(placed), "release": version, "signature": signature}
        if self.autostart_lmstudio:
            ctx.state("installing", "Starting LM Studio and its local server", percent=92)
            result.update(self.start_lmstudio(ctx, launch_app=True))
        return result

    autostart_lmstudio = True

    def start_lmstudio(self, ctx: Optional[_JobContext] = None, *, launch_app: bool = False) -> Dict[str, Any]:
        url = self.lmstudio_url + "/v1/models"
        got = self.system.http_json(url)
        if got is not None:
            return {"running": True, "base_url": self.lmstudio_url, "started": False}
        run = (lambda argv, t: ctx.run(argv, timeout=t)) if ctx else (lambda argv, t: self.system.run(argv, timeout=t))
        cli = self.lms_cli()
        app = self.find_app("LM Studio.app") if self.host.os_id == "darwin" else None
        if cli is None and app is not None:
            # First launch of the app installs its `lms` CLI under ~/.lmstudio/bin.
            run(["open", "-j", "-g", "-a", str(app)], 30)
            t0 = time.monotonic()
            while cli is None and time.monotonic() - t0 < self.start_timeout_s:
                if ctx:
                    ctx.check_cancel()
                    ctx.job.heartbeat(time.monotonic() - t0)
                time.sleep(1.0)
                cli = self.lms_cli()
        if cli is None:
            return {"running": False, "base_url": self.lmstudio_url, "started": False,
                    "message": "LM Studio is installed. Open it once on the gateway host to finish its first-run setup, then press Start."}
        rc, out = run([cli, "server", "start"], 120)
        got = self._wait_http(ctx, url, "LM Studio")
        return {"running": got is not None, "base_url": self.lmstudio_url, "started": True,
                **({} if got is not None else {"message": "LM Studio's server did not answer: " + (_last_error_line(out) or "see the log")})}

    def stop_lmstudio(self) -> Dict[str, Any]:
        cli = self.lms_cli()
        if cli is None:
            return {"running": None, "message": "the `lms` CLI is not installed"}
        rc, out = self.system.run([cli, "server", "stop"], timeout=60)
        return {"running": self.system.http_json(self.lmstudio_url + "/v1/models") is not None, "output": out}


#: "Is it already there?" for the in-process engines (skipped with `force`).
_ALREADY_PROBES: Dict[str, str] = {
    "llamacpp": "import json, importlib.metadata as m, llama_cpp; print('__AG_VERIFY__' + json.dumps({'version': m.version('llama-cpp-python')}))",
    "mlx": "import json, importlib.metadata as m, mlx.core, mlx_lm; print('__AG_VERIFY__' + json.dumps({'version': m.version('mlx'), 'mlx_lm_version': m.version('mlx-lm')}))",
    "vllm": "import json, importlib.metadata as m; import vllm; print('__AG_VERIFY__' + json.dumps({'version': m.version('vllm')}))",
    "huggingface": "import json, importlib.metadata as m; import transformers, torch; print('__AG_VERIFY__' + json.dumps({'version': m.version('transformers')}))",
}


_NO_WHEEL_MARKERS = ("has no wheels with a matching platform tag", "no matching distribution found",
                     "could not find a version that satisfies the requirement", "building source distributions is disabled",
                     "only-binary", "has no usable wheels", "no wheels are available")


def _no_wheel_failure(out: str, *, host: "HostFacts", links: Optional[str]) -> Optional[str]:
    """ADR 0003: the sentence for an install that needed a source build (wheels-only refused it), naming
    the package, the host and the index; None when the failure is something else."""
    text = out or ""
    if not any(m in text.lower() for m in _NO_WHEEL_MARKERS):
        return None
    found = re.search(r"(?:Because|because|requirement|for)\s+([A-Za-z0-9_.\-]+)(?:==|\[|\s|$)", text)
    package = found.group(1) if found else "a native package"
    where = f"{host.os_id} {host.arch}" + (f", {host.accelerator}" if getattr(host, "accelerator", None) else "")
    index = links or "PyPI"
    return (f"A prebuilt wheel is not available for this platform ({package} for {where}, from {index}). The gateway "
            "never builds engines from source; nothing was installed or changed.")


def _swap_in(new: Path, target: Path) -> None:
    """Replace `target` (a file or a directory) by `new` with renames on one filesystem: the old one is
    moved aside first and restored if the move of the new one fails."""
    target.parent.mkdir(parents=True, exist_ok=True)
    aside = target.with_name(f".{target.name}.previous-{uuid.uuid4().hex[:8]}")
    had = target.exists() or target.is_symlink()
    if had:
        os.replace(target, aside)
    try:
        os.replace(new, target)
    except BaseException:
        if had:
            os.replace(aside, target)
        raise
    if had:
        if aside.is_dir() and not aside.is_symlink():
            shutil.rmtree(aside, ignore_errors=True)
        else:
            aside.unlink(missing_ok=True)


def _no_prebuilt_llama(h: "HostFacts") -> str:
    """ADR 0003: no prebuilt llama.cpp build for this host means llama.cpp is not offered here (never
    a source build, never a compiler requirement); the same sentence on every OS."""
    where = f"{h.os_id} {h.arch}" + (" under Rosetta" if getattr(h, "translated", False) else "")
    return (f"llama.cpp has no prebuilt build for this computer ({where}), and the gateway never builds engines from "
            "source. Ollama or LM Studio run GGUF models here when they are offered on this computer.")


def _md5_file(path: Path) -> str:
    h = hashlib.md5()  # noqa: S324
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_ERROR_HINTS = (
    (re.compile(r"xcrun: error|xcode-select|CommandLineTools|No developer tools", re.I), "the Apple command-line tools are missing"),
    (re.compile(r"CMAKE_C_COMPILER|No CMAKE_C_COMPILER|C compiler .* not found|cc: not found|gcc: not found", re.I), "no C compiler was found"),
    (re.compile(r"CRC|BadZipFile|corrupt", re.I), "the wheel file is corrupted"),
    (re.compile(r"No solution found|Could not find a version|no matching distribution|No matching distribution", re.I), "no matching package for this Python and machine"),
    (re.compile(r"Temporary failure in name resolution|Name or service not known|nodename nor servname|Connection refused|timed out", re.I), "the network is unreachable"),
    (re.compile(r"No space left on device", re.I), "the disk is full"),
)


def _last_error_line(output: str) -> str:
    text = output or ""
    for pattern, hint in _ERROR_HINTS:
        if pattern.search(text):
            return hint
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("(exit")]
    for ln in reversed(lines):
        if re.search(r"error|failed|cannot|not found", ln, re.I):
            return ln
    return lines[-1] if lines else ""


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class EngineJobRegistry:
    """Install jobs in this process. One install at a time."""

    def __init__(self, installer_factory: Callable[[], EngineInstaller], *, log_dir: Optional[Path] = None):
        self._factory = installer_factory
        self._jobs: Dict[str, EngineJob] = {}
        self._installers: Dict[str, EngineInstaller] = {}
        self._lock = threading.Lock()
        self.log_dir = log_dir

    def service_installer(self) -> EngineInstaller:
        """One long-lived installer for start/stop (it remembers a server it spawned)."""

        with self._lock:
            if getattr(self, "_service", None) is None:
                self._service = self._factory()
            return self._service

    def active(self) -> Optional[EngineJob]:
        with self._lock:
            for job in self._jobs.values():
                if job.state not in TERMINAL_STATES:
                    return job
        return None

    def active_for(self, eid: str) -> Optional[EngineJob]:
        job = self.active()
        return job if job is not None and job.engine == eid else None

    def get(self, job_id: str) -> Optional[EngineJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            jobs = list(self._jobs.values())
        return [j.snapshot() for j in sorted(jobs, key=lambda j: j.started_at, reverse=True)]

    def start(self, eid: str, *, force: bool = False, location: str = "auto", run_inline: bool = False) -> Tuple[Dict[str, Any], bool]:
        """(snapshot, joined). Joins the engine's running job; 409 while another engine installs."""

        if eid not in ENGINE_TEXT:
            raise JobStateError(f"unknown engine {eid!r}; known: {', '.join(ENGINE_IDS)}", status_code=404, reason="unknown_engine")
        if location not in {"auto", "user", "system"}:
            raise JobStateError("location must be auto, user or system", status_code=400, reason="bad_location")
        installer = self._factory()
        supported, reason = installer.support(eid)
        if not supported:
            raise JobStateError(reason or "not supported on this machine", status_code=409, reason="unsupported_on_this_machine")
        with self._lock:
            for job in self._jobs.values():
                if job.state not in TERMINAL_STATES:
                    if job.engine == eid:
                        return job.snapshot(), True
                    raise JobStateError(f"{ENGINE_TEXT[job.engine]['name']} is being installed; wait for it to finish (job {job.id}).", reason="busy")
            job = EngineJob(eid, force=force, location=location, log_dir=self.log_dir)
            self._jobs[job.id] = job
            self._installers[job.id] = installer
        job.logline(f"install {eid} on {installer.host.os_id} {installer.host.arch} (python {installer.python}, location {location}, force {force})")
        self._launch(job, run_inline=run_inline)
        return job.snapshot(), False

    def _launch(self, job: EngineJob, *, run_inline: bool) -> None:
        if run_inline:
            self._run(job)
            return
        t = threading.Thread(target=self._run, args=(job,), name=f"engine-install-{job.id}", daemon=True)
        job.thread = t
        t.start()

    def _run(self, job: EngineJob) -> None:
        installer = self._installers[job.id]
        ctx = _JobContext(job, installer)
        job.attempt += 1
        try:
            result = installer.install(job.engine, ctx)
            with job.lock:
                job.result = result
                job.admin_prompt = None
                job.tools_prompt = None
                job.finished_at = _now_iso()
            name = ENGINE_TEXT[job.engine]["name"]
            if result.get("already_installed"):
                msg = f"{name} is already installed" + (f" ({result['version']})" if result.get("version") else "")
            else:
                msg = f"{name} is installed" + (f" ({result['version']})" if result.get("version") else "")
            if result.get("running") is True:
                msg += " and running"
            elif result.get("message"):
                msg += ". " + str(result["message"])
            job.set_state("done", msg, percent=100)
        except NeedsAdmin as exc:
            with job.lock:
                job.admin_prompt = exc.prompt
            job.set_state("needs_admin", exc.message or f"{exc.prompt.reason} Press \"{exc.prompt.public()['button']}\" to continue.")
            job.logline(f"needs_admin: {exc.prompt.reason} | command: {exc.prompt.command} | method: {exc.prompt.method}")
        except NeedsTools as exc:
            with job.lock:
                job.tools_prompt = exc.prompt
            tail = " Apple's installer is open on the gateway host; press Continue when it finishes." if exc.prompt.started else ""
            job.set_state("needs_tools", exc.prompt.reason + tail)
            job.logline(f"needs_tools: {exc.prompt.reason} | action: {exc.prompt.command}")
        except Cancelled:
            with job.lock:
                job.finished_at = _now_iso()
            job.set_state("cancelled", "Cancelled; nothing further was changed")
        except InstallFailed as exc:
            with job.lock:
                job.error = {"code": exc.code, "message": exc.message}
                job.finished_at = _now_iso()
            job.set_state("failed", exc.message)
        except PrivilegeViolation as exc:
            with job.lock:
                job.error = {"code": "privilege_violation", "message": str(exc)}
                job.finished_at = _now_iso()
            job.set_state("failed", "Refused to run an administrator command that was never shown to you.")
        except Exception as exc:  # the full traceback goes to the log; the message stays readable
            job.logline(traceback.format_exc())
            with job.lock:
                job.error = {"code": "unexpected", "message": f"{type(exc).__name__}: {exc}"}
                job.finished_at = _now_iso()
            job.set_state("failed", f"The install stopped on an unexpected error ({type(exc).__name__}: {exc}). The log has the details.")

    def continue_job(self, job_id: str, action: Optional[str] = None, *, run_inline: bool = False) -> Dict[str, Any]:
        job = self.get(job_id)
        if job is None:
            raise JobStateError(f"no job {job_id}", status_code=404, reason="not_found")
        with job.lock:
            if job.state not in PAUSED_STATES:
                raise JobStateError(f"job {job_id} is {job.state}; only a job waiting for tools or an administrator can continue", reason="not_paused")
            if job.state == "needs_admin":
                prompt = job.admin_prompt
                act = action or ("approve_admin" if prompt and prompt.method != "manual" else "recheck")
                if act not in {"approve_admin", "recheck"}:
                    raise JobStateError(f"action {act!r} does not apply to needs_admin", status_code=400, reason="bad_action")
                if prompt is not None:
                    # THE approval: only a prompt that was surfaced (it is the job's
                    # current admin_prompt, state needs_admin) can be approved.
                    job.approved_admin.add(prompt.key)
                job.logline(f"continue ({act}) after needs_admin: {prompt.command if prompt else ''}")
            else:
                prompt_t = job.tools_prompt
                act = action or ("install_tools" if prompt_t and prompt_t.action_kind == "xcode_select_install" and not prompt_t.started else "recheck")
                if act not in {"install_tools", "recheck"}:
                    raise JobStateError(f"action {act!r} does not apply to needs_tools", status_code=400, reason="bad_action")
                if act == "install_tools":
                    if not prompt_t or prompt_t.action_kind != "xcode_select_install":
                        raise JobStateError("these tools cannot be installed from here; install them on the host, then re-check", status_code=400, reason="manual_tools")
                    job.tools_requested.add(prompt_t.key)
                job.logline(f"continue ({act}) after needs_tools")
            job.state = "queued"
            job._base_message = job.message = "Continuing"
            job.events.append({"at": _now_iso(), "state": "queued", "message": f"Continuing ({act})", "percent": job.percent})
        self._launch(job, run_inline=run_inline)
        return job.snapshot()

    def cancel(self, job_id: str) -> Optional[Dict[str, Any]]:
        job = self.get(job_id)
        if job is None:
            return None
        with job.lock:
            if job.state in TERMINAL_STATES:
                return job.snapshot()
            job.cancel_event.set()
            proc = job.proc
            paused = job.state in PAUSED_STATES or job.state == "queued" and job.thread is None
        if proc is not None:
            _terminate(proc)
        if paused:
            with job.lock:
                job.finished_at = _now_iso()
            job.set_state("cancelled", "Cancelled; nothing further was changed")
        return job.snapshot()


# ---------------------------------------------------------------------------
# Rows (GET /engines)
# ---------------------------------------------------------------------------


def engine_row(installer: EngineInstaller, core_row: Dict[str, Any], *, active_job: Optional[EngineJob], install_allowed: bool, is_admin: bool = True) -> Dict[str, Any]:
    eid = str(core_row.get("id"))
    text = ENGINE_TEXT.get(eid, {"name": core_row.get("name") or eid, "description": "", "download_url": core_row.get("docs_url"), "docs_url": core_row.get("docs_url")})
    supported, reason = installer.support(eid)
    installed = bool(core_row.get("installed"))
    version = core_row.get("version")
    location = core_row.get("install_location")
    if installer.host.os_id == "darwin" and eid in {"ollama", "lmstudio"}:
        app = installer.find_app("Ollama.app" if eid == "ollama" else "LM Studio.app")
        if app is not None:
            installed = True
            location = location if location and str(location).endswith(".app") else str(app)
            version = version or installer.app_version(app)
    if installer.host.os_id == "linux" and eid == "ollama" and not installed and installer.ollama_user_binary().exists():
        # Installed by this gateway for its account (~/.local/bin, often off the service's PATH).
        installed, location = True, str(installer.ollama_user_binary())
    if eid == "mlx" and installed and not supported:
        installed = False  # a stray wheel on an unsupported host is not a working engine
    plan = installer.plan(eid)
    install = plan.public(text.get("download_url"))
    install["available"] = bool(plan.available and supported)
    install["allowed"] = bool(install_allowed)
    install["fallback"] = {"kind": "open_page", "url": text.get("download_url"), "recheck": True}
    running = core_row.get("running")
    reachable = core_row.get("reachable")
    base_url = core_row.get("base_url") or ({"ollama": installer.ollama_url, "lmstudio": installer.lmstudio_url}.get(eid))
    actions: List[Dict[str, Any]] = []

    def act(aid: str, label: str, *, method: str = "POST", path: Optional[str] = None, enabled: bool = True, why: Optional[str] = None, url: Optional[str] = None) -> None:
        a: Dict[str, Any] = {"id": aid, "label": label, "enabled": enabled}
        if path:
            a.update(method=method, path=path)
        if url:
            a["url"] = url
        if why:
            a["reason"] = why
        actions.append(a)

    busy = active_job is not None and active_job.state not in TERMINAL_STATES
    if supported and not installed and install["available"]:
        why = None if install_allowed else "Engine installs are turned off on this gateway (allow_engine_install)."
        if not is_admin:
            why = "Only an administrator can install engines."
        label = "Install"
        if plan.needs_admin:
            label = "Install (administrator)"
        act("install", label, path=f"/api/gateway/engines/{eid}/install", enabled=bool(install_allowed and is_admin and not busy), why=why or ("An install is running." if busy else None))
    if supported and not installed and text.get("download_url"):
        act("open_page", "Open download page", method="GET", url=text["download_url"], enabled=True)
        act("recheck", "I have installed it -- re-check", method="GET", path="/api/gateway/engines?probe=1")
    if eid in SERVER_ENGINES and installed and supported:
        # `running` is known only on a probed read (?probe=1); unknown -> neither button.
        if running is True:
            act("stop", "Stop", path=f"/api/gateway/engines/{eid}/stop", enabled=is_admin)
        elif running is False:
            act("start", "Start", path=f"/api/gateway/engines/{eid}/start", enabled=is_admin)
    act("docs", "Docs", method="GET", url=text.get("docs_url"), enabled=True)
    row = {
        # the v2 contract
        "id": eid,
        "name": text.get("name"),
        "description": text.get("description"),
        "supported": supported,
        "support_reason": reason,
        "installed": installed,
        "version": version,
        "install_location": location,
        "running": running,
        "reachable": reachable,
        "base_url": base_url,
        "models_count": core_row.get("models_count"),
        "install": install,
        "actions": actions,
        "active_job": ({"job_id": active_job.id, "state": active_job.state, "percent": active_job.percent, "message": active_job.message} if active_job else None),
        # contract-B names kept for the older console and the CLI
        "kind": core_row.get("kind"),
        "provider": core_row.get("provider"),
        "supported_on_host": supported,
        "unsupported_reason": reason,
        "reachability": core_row.get("reachability"),
        "docs_url": text.get("docs_url"),
    }
    for key in ("cli", "cli_version", "mlx_lm_version", "llama_server", "huggingface_hub_version"):
        if key in core_row:
            row[key] = core_row[key]
    return row


def engines_payload(installer: EngineInstaller, core_payload: Dict[str, Any], registry: EngineJobRegistry, *, install_allowed: bool, is_admin: bool = True) -> Dict[str, Any]:
    rows_in = {str(r.get("id")): r for r in (core_payload.get("engines") or []) if isinstance(r, dict)}
    active = registry.active()
    engines = []
    for eid in ENGINE_IDS:
        core_row = rows_in.get(eid) or {"id": eid}
        engines.append(engine_row(installer, core_row, active_job=active if active and active.engine == eid else None, install_allowed=install_allowed, is_admin=is_admin))
    for eid, core_row in rows_in.items():  # an engine AbstractCore knows and this module does not: pass it through
        if eid not in ENGINE_IDS:
            engines.append(dict(core_row))
    out = dict(core_payload)
    out.update(
        schema=ENGINES_SCHEMA,
        core_schema=core_payload.get("schema"),
        engines=engines,
        host=dict(core_payload.get("host") or {}, **installer.host.public()),
        active_job=active.snapshot() if active else None,
    )
    return out


def _core_rows_by_id(payload: Any) -> Dict[str, Dict[str, Any]]:
    return {str(r.get("id")): r for r in ((payload or {}).get("engines") or []) if isinstance(r, dict)}


# ---------------------------------------------------------------------------
# Process-wide wiring for the gateway
# ---------------------------------------------------------------------------

_REGISTRY: Optional[EngineJobRegistry] = None
_REGISTRY_LOCK = threading.Lock()


def gateway_engines_dir() -> Path:
    try:
        from .users import gateway_data_dir_from_env

        return Path(gateway_data_dir_from_env()) / "engines"
    except Exception:
        return _default_engines_cache_dir()


def _default_engines_cache_dir() -> Path:
    """The per-OS user cache (honours XDG_CACHE_HOME on Linux, ~/Library/Caches
    on macOS, %LOCALAPPDATA% on Windows) - never a hard-coded ~/.cache."""
    from .host_paths import user_cache_dir

    return user_cache_dir() / "engines"


def _legacy_argv(eid: str) -> List[str]:
    try:
        from .core_config import core_engine_install_plan

        return [str(a) for a in (core_engine_install_plan(eid).get("argv") or [])]
    except Exception:
        return []


def default_installer(*, accelerator: Optional[str] = None) -> EngineInstaller:
    return EngineInstaller(host=detect_host(accelerator), cache_dir=gateway_engines_dir(), legacy_argv=_legacy_argv)


def default_registry() -> EngineJobRegistry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = EngineJobRegistry(default_installer, log_dir=gateway_engines_dir() / "jobs")
        return _REGISTRY


def reset_default_registry_for_tests(registry: Optional[EngineJobRegistry] = None) -> None:
    global _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY = registry


def dry_run_payload(installer: EngineInstaller, eid: str, *, location: str = "auto") -> Dict[str, Any]:
    if eid not in ENGINE_TEXT:
        raise JobStateError(f"unknown engine {eid!r}; known: {', '.join(ENGINE_IDS)}", status_code=404, reason="unknown_engine")
    plan = installer.plan(eid, location=location)
    public = plan.public(ENGINE_TEXT[eid].get("download_url"))
    msg = ("would: " + "; ".join(plan.steps)) if plan.available else (plan.notes or "no install path on this machine")
    return {
        "schema": JOB_SCHEMA,
        "job_id": None,
        "kind": "engine_install",
        "engine": eid,
        "dry_run": True,
        "state": "done" if plan.available else "failed",
        "status": "completed" if plan.available else "failed",
        "message": msg,
        "plan": public,
        "command": list(plan.command_preview),
        "result": {"status": "planned" if plan.available else "unsupported", "message": msg},
        "cli_equivalent": f"abstractgateway engines install {eid} --yes",
    }
