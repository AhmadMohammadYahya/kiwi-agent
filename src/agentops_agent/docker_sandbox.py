"""Full command sandboxing using hardened Alpine Linux Docker containers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class DockerSandbox:
    """Executes shell commands inside an isolated Alpine Linux Docker container."""

    def __init__(
        self,
        workspace_root: Path,
        *,
        image: str = "alpine:3.20",
        allow_network: bool = False,
        memory_limit: str = "512m",
        cpu_limit: str = "1.0",
        pids_limit: int = 128,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.image = image
        self.allow_network = allow_network
        self.memory_limit = memory_limit
        self.cpu_limit = cpu_limit
        self.pids_limit = pids_limit

    def is_available(self) -> bool:
        """Check whether the Docker CLI and daemon are available."""
        if not shutil.which("docker"):
            return False
        try:
            proc = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def build_docker_command(self, command: str) -> list[str]:
        """Construct a hardened `docker run` invocation mounted only to the workspace."""
        network_mode = "bridge" if self.allow_network else "none"
        return [
            "docker",
            "run",
            "--rm",
            "--init",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory",
            self.memory_limit,
            "--cpus",
            self.cpu_limit,
            "--pids-limit",
            str(self.pids_limit),
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--network",
            network_mode,
            "-v",
            f"{self.workspace_root}:/workspace:rw",
            "-w",
            "/workspace",
            self.image,
            "sh",
            "-c",
            command,
        ]

    def run(self, command: str, *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        """Run a command inside the Alpine Linux container."""
        docker_cmd = self.build_docker_command(command)
        return subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
