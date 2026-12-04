"""Command-line guardrails and safe environment construction."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GuardrailResult:
    """Outcome of a command safety evaluation."""

    allowed: bool
    reason: str
    risk_level: str = "low"  # low | medium | blocked


# High-risk command prefixes / executables that should never run from an agent.
BLOCKED_BINARIES = frozenset(
    {
        "sudo",
        "su",
        "doas",
        "shutdown",
        "reboot",
        "halt",
        "poweroff",
        "mkfs",
        "fdisk",
        "diskutil",
        "dd",
        "mount",
        "umount",
        "launchctl",
        "systemctl",
        "passwd",
        "useradd",
        "userdel",
        "usermod",
        "chown",
        "chroot",
        "iptables",
        "pfctl",
        "crontab",
    }
)

NETWORK_BINARIES = frozenset(
    {
        "curl",
        "wget",
        "nc",
        "netcat",
        "ncat",
        "ssh",
        "scp",
        "sftp",
        "rsync",
        "telnet",
        "ftp",
        "nmap",
    }
)

# Regex patterns for dangerous shell constructs.
DANGEROUS_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "Fork bomb detected"),
    (re.compile(r"\brm\s+[^\n]*-[a-zA-Z]*r[a-zA-Z]*f[^\n]*\s+(/|~|\.\.)"), "Destructive recursive delete detected"),
    (re.compile(r"\brm\s+[^\n]*-[a-zA-Z]*f[a-zA-Z]*r[^\n]*\s+(/|~|\.\.)"), "Destructive recursive delete detected"),
    (re.compile(r"\bchmod\s+(-R\s+)?777\s+/"), "Global chmod 777 blocked"),
    (re.compile(r"\b(killall|pkill)\b"), "Mass process termination blocked"),
    (re.compile(r"\bkill\s+-9\s+(-1|1)\b"), "System process kill blocked"),
    (re.compile(r"\b(printenv|env)\s*$"), "Full environment dump blocked to protect secrets"),
    (re.compile(r"(^|[;&|]\s*)cd\s+\.\."), "Changing directory above workspace root is blocked"),
    (re.compile(r"(^|[;&|]\s*)cd\s+(/|~)"), "Changing directory to absolute/home path is blocked"),
    (re.compile(r">\s*/(etc|usr|bin|sbin|System|Library|var)/"), "Redirecting output to system path is blocked"),
    (re.compile(r"\|\s*(sh|bash|zsh)\b"), "Piping directly into a shell interpreter is blocked"),
]

# Environment variable name fragments to scrub from child processes.
SENSITIVE_ENV_FRAGMENTS = (
    "API_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "PRIVATE_KEY",
    "CREDENTIAL",
    "AWS_ACCESS_KEY",
    "AWS_SESSION",
)


class CommandGuardrails:
    """Evaluates shell commands before execution and prepares a safe environment."""

    def __init__(
        self,
        workspace_root: Path,
        *,
        allow_network: bool = False,
        max_command_length: int = 2000,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.allow_network = allow_network
        self.max_command_length = max_command_length

    def evaluate(self, command: str) -> GuardrailResult:
        """Check whether a shell command is safe to execute inside the workspace."""
        cmd = command.strip()
        if not cmd:
            return GuardrailResult(False, "Empty command is not allowed.", "blocked")

        if len(cmd) > self.max_command_length:
            return GuardrailResult(
                False,
                f"Command exceeds maximum length ({self.max_command_length} chars).",
                "blocked",
            )

        # 1. Pattern checks
        for pattern, reason in DANGEROUS_PATTERNS:
            if pattern.search(cmd):
                return GuardrailResult(False, f"Guardrail blocked: {reason}.", "blocked")

        # 2. Token-level checks across chained segments
        segments = re.split(r"\s*(?:&&|\|\||;|\|)\s*", cmd)
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            try:
                tokens = shlex.split(seg)
            except ValueError as exc:
                return GuardrailResult(False, f"Invalid shell syntax: {exc}", "blocked")

            if not tokens:
                continue

            # Skip leading KEY=VAL env assignments
            idx = 0
            while idx < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx]):
                idx += 1
            if idx >= len(tokens):
                continue

            binary = Path(tokens[idx]).name
            if binary in BLOCKED_BINARIES:
                return GuardrailResult(
                    False,
                    f"Guardrail blocked: '{binary}' is not permitted.",
                    "blocked",
                )

            if not self.allow_network and binary in NETWORK_BINARIES:
                return GuardrailResult(
                    False,
                    f"Guardrail blocked: network command '{binary}' is disabled.",
                    "blocked",
                )

            # Check arguments for workspace escape attempts
            for token in tokens[idx + 1 :]:
                if token.startswith("-"):
                    continue
                escape_reason = self._check_path_token(token)
                if escape_reason:
                    return GuardrailResult(False, escape_reason, "blocked")

        # Classify medium risk for destructive-but-in-workspace commands
        risk = "medium" if re.search(r"\b(rm|mv|git\s+reset|git\s+clean)\b", cmd) else "low"
        return GuardrailResult(True, "Command passed guardrails.", risk)

    def _check_path_token(self, token: str) -> str | None:
        """Detect tokens that clearly reference paths outside the workspace."""
        if token.startswith("~"):
            return f"Guardrail blocked: home-directory path '{token}' is outside workspace."

        # Check explicit parent traversal
        if ".." in Path(token).parts:
            candidate = (self.workspace_root / token).resolve(strict=False)
            if not candidate.is_relative_to(self.workspace_root):
                return f"Guardrail blocked: path '{token}' escapes workspace."

        # Check absolute paths (allow /dev/null and /tmp, and paths inside workspace or venv)
        if token.startswith("/") and len(token) > 1:
            allowed_prefixes = (
                str(self.workspace_root),
                "/dev/null",
                "/tmp/",
                "/var/tmp/",
            )
            if not any(token == p or token.startswith(p) for p in allowed_prefixes):
                # Allow invoking standard executables if passed as an argument like /usr/bin/python3
                if not token.startswith(("/usr/bin/", "/bin/", "/opt/homebrew/bin/")):
                    return (
                        f"Guardrail blocked: absolute path '{token}' is outside workspace "
                        f"'{self.workspace_root}'."
                    )

        return None

    def build_safe_env(self) -> dict[str, str]:
        """Return a scrubbed environment dictionary with secrets removed."""
        safe_env: dict[str, str] = {}
        for key, value in os.environ.items():
            upper = key.upper()
            if any(frag in upper for frag in SENSITIVE_ENV_FRAGMENTS):
                continue
            safe_env[key] = value
        safe_env["AGENTOPS_SANDBOX_ROOT"] = str(self.workspace_root)
        return safe_env
