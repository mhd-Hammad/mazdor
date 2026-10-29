"""
Mazdor command executors (Lesson 3 — sandboxing).

The "seam": the bash tool calls executor.run(...) and never knows WHERE the
command runs. The harness picks the executor from SANDBOX_MODE:

    none   -> LocalExecutor   (subprocess.run on your real machine; today's behavior)
    docker -> DockerExecutor  (runs inside a long-lived container via `docker exec`)

Only the dangerous bash tool goes through this. The harness, the loop, and the
meta-tools stay local. Adding a new backend (e.g. Modal) = one more class here,
with no change to the tool.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ExecResult:
    """Uniform result shape so the tool doesn't care which backend ran it."""
    stdout: str
    stderr: str
    exit_code: int


class CommandExecutor:
    """Base interface. A backend implements run() (and optionally setup/teardown)."""

    def setup(self) -> None:
        """Called once at session start. Default: nothing."""

    def run(self, command: str, cwd: Path, timeout_s: int = 30) -> ExecResult:
        raise NotImplementedError

    def teardown(self) -> None:
        """Called once at session end. Default: nothing."""


class LocalExecutor(CommandExecutor):
    """Runs the command directly on the host. Identical to Mazdor's original
    behavior — this is what makes 'build the seam first' a zero-change refactor."""

    def run(self, command: str, cwd: Path, timeout_s: int = 30) -> ExecResult:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            timeout=timeout_s, cwd=cwd,
        )
        return ExecResult(result.stdout or "", result.stderr or "", result.returncode)


class DockerExecutor(CommandExecutor):
    """Runs commands inside a long-lived Docker container (local sandbox).

    Lifecycle (from the course):
      setup()  -> start one container with `sleep infinity`, mount the project
      run()    -> `docker exec <container> sh -c "<command>"`  (fast, reuses container)
      teardown() -> stop + remove the container

    A bad command (rm -rf, etc.) hits the container's copy, not your real machine.
    The project is mounted at /workspace so edits are still visible on the host.
    """

    def __init__(self, image: str = "python:3.12-slim", workspace: Path | None = None):
        self.image = image
        self.workspace = (workspace or Path(".")).resolve()
        self.container_id: str | None = None

    def setup(self) -> None:
        # Verify the docker daemon is reachable before trying to start anything.
        probe = subprocess.run(
            ["docker", "info"], capture_output=True, text=True
        )
        if probe.returncode != 0:
            raise RuntimeError(
                "Docker is not running. Start Docker Desktop, or set SANDBOX_MODE=none."
            )

        # Start a detached container that stays alive so we can exec into it.
        run = subprocess.run(
            [
                "docker", "run", "-d", "--rm",
                "-v", f"{self.workspace}:/workspace",
                "-w", "/workspace",
                self.image,
                "sleep", "infinity",
            ],
            capture_output=True, text=True,
        )
        if run.returncode != 0:
            raise RuntimeError(f"Failed to start sandbox container: {run.stderr.strip()}")
        self.container_id = run.stdout.strip()

    def run(self, command: str, cwd: Path, timeout_s: int = 30) -> ExecResult:
        if not self.container_id:
            raise RuntimeError("Sandbox container not started (call setup first).")
        # Exec the command inside the running container. cwd is mapped to /workspace.
        result = subprocess.run(
            ["docker", "exec", self.container_id, "sh", "-c", command],
            capture_output=True, text=True, timeout=timeout_s,
        )
        return ExecResult(result.stdout or "", result.stderr or "", result.returncode)

    def teardown(self) -> None:
        if self.container_id:
            subprocess.run(
                ["docker", "stop", self.container_id],
                capture_output=True, text=True,
            )
            self.container_id = None


# ---- the seam: one place that picks the backend ----

_executor: CommandExecutor | None = None


def select_executor(mode: str, workspace: Path | None = None) -> CommandExecutor:
    """Build the executor for the given SANDBOX_MODE. Unknown modes fall back
    to local (safe default)."""
    mode = (mode or "none").lower()
    if mode == "docker":
        return DockerExecutor(workspace=workspace)
    return LocalExecutor()


def init_executor(mode: str, workspace: Path | None = None) -> CommandExecutor:
    """Create the process-wide executor and run its setup. Called once at start."""
    global _executor
    _executor = select_executor(mode, workspace)
    _executor.setup()
    return _executor


def get_executor() -> CommandExecutor:
    """Return the active executor, defaulting to local if init was never called."""
    global _executor
    if _executor is None:
        _executor = LocalExecutor()
    return _executor


def shutdown_executor() -> None:
    """Tear down the active executor (stops the container in docker mode)."""
    global _executor
    if _executor is not None:
        _executor.teardown()
        _executor = None
