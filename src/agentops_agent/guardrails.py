"""Command-line guardrails with 3-tier policy (allow / ask_approval / block)."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from .classifier import SafetyClassifier


@dataclass(frozen=True)
class GuardrailResult:
    """Outcome of a command safety evaluation."""

    allowed: bool
    reason: str
    risk_level: str = "low"  # low | medium | high | blocked
    decision: str = "allow"  # allow | ask_approval | block

    @property
    def requires_approval(self) -> bool:
        return self.decision == "ask_approval"


@dataclass(frozen=True)
class ApprovalRequest:
    """Details presented to a human reviewer when a command requires approval."""

    command: str
    reason: str
    risk_level: str


# Truly catastrophic binaries that are always hard-blocked (never allowed even with approval).
HARD_BLOCKED_BINARIES = frozenset(
    {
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
    }
)

# Privileged / system-altering binaries that require explicit human approval.
APPROVAL_BINARIES = frozenset(
    {
        "sudo",
        "su",
        "doas",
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

# Network binaries requiring approval when allow_network=False (curl is explicitly allowed!).
APPROVAL_NETWORK_BINARIES = frozenset(
    {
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

# Catastrophic patterns that are always hard-blocked.
HARD_BLOCK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "Fork bomb detected"),
    (re.compile(r"\brm\s+[^\n]*-[a-zA-Z]*r[a-zA-Z]*f[^\n]*\s+(/|~|\.\.)(\s|$)"), "Destructive recursive delete of root/home/parent detected"),
    (re.compile(r"\brm\s+[^\n]*-[a-zA-Z]*f[a-zA-Z]*r[^\n]*\s+(/|~|\.\.)(\s|$)"), "Destructive recursive delete of root/home/parent detected"),
    (re.compile(r"\bchmod\s+(-R\s+)?777\s+/"), "Global chmod 777 on root blocked"),
    (re.compile(r"\bkill\s+-9\s+(-1|1)\b"), "System process kill blocked"),
]

# Risky patterns that pause for human approval before running.
APPROVAL_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(killall|pkill)\b"), "Process termination requires approval"),
    (re.compile(r"\b(printenv|env)\s*$"), "Environment dump requires approval"),
    (re.compile(r"(^|[;&|]\s*)cd\s+\.\."), "Changing directory above workspace requires approval"),
    (re.compile(r"(^|[;&|]\s*)cd\s+(/|~)"), "Changing directory to absolute/home path requires approval"),
    (re.compile(r">\s*/(etc|usr|bin|sbin|System|Library|var)/"), "Redirecting output to system path requires approval"),
    (re.compile(r"\|\s*(sh|bash|zsh)\b"), "Piping into a shell interpreter requires approval"),
    (re.compile(r"\brm\s+[^\n]*-[a-zA-Z]*r"), "Recursive file deletion requires approval"),
    (re.compile(r"\bgit\s+(reset\s+--hard|clean\s+-[a-zA-Z]*f|push\s+[^\n]*--force)"), "Destructive git operation requires approval"),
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
        classifier: SafetyClassifier | None = None,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.allow_network = allow_network
        self.max_command_length = max_command_length
        self.classifier = classifier

    def evaluate(self, command: str) -> GuardrailResult:
        """Evaluate a shell command: allow, ask_approval (HITL), or block."""
        cmd = command.strip()
        if not cmd:
            return GuardrailResult(False, "Empty command is not allowed.", "blocked", "block")

        if len(cmd) > self.max_command_length:
            return GuardrailResult(
                False,
                f"Command exceeds maximum length ({self.max_command_length} chars).",
                "blocked",
                "block",
            )

        # 1. Hard-block catastrophic patterns
        for pattern, reason in HARD_BLOCK_PATTERNS:
            if pattern.search(cmd):
                return GuardrailResult(False, f"Guardrail hard-blocked: {reason}.", "blocked", "block")

        # 2. Check for risky patterns requiring human approval
        for pattern, reason in APPROVAL_PATTERNS:
            if pattern.search(cmd):
                return GuardrailResult(False, f"Approval required: {reason}.", "high", "ask_approval")

        # 3. Token-level checks across chained segments
        segments = re.split(r"\s*(?:&&|\|\||;|\|)\s*", cmd)
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            try:
                tokens = shlex.split(seg)
            except ValueError as exc:
                return GuardrailResult(False, f"Invalid shell syntax: {exc}", "blocked", "block")

            if not tokens:
                continue

            # Skip leading KEY=VAL env assignments
            idx = 0
            while idx < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx]):
                idx += 1
            if idx >= len(tokens):
                continue

            binary = Path(tokens[idx]).name
            if binary in HARD_BLOCKED_BINARIES or binary.startswith("mkfs."):
                return GuardrailResult(
                    False,
                    f"Guardrail hard-blocked: '{binary}' is not permitted.",
                    "blocked",
                    "block",
                )

            if binary in APPROVAL_BINARIES:
                return GuardrailResult(
                    False,
                    f"Approval required: privileged command '{binary}'.",
                    "high",
                    "ask_approval",
                )

            if not self.allow_network and binary in APPROVAL_NETWORK_BINARIES:
                return GuardrailResult(
                    False,
                    f"Approval required: network command '{binary}'.",
                    "medium",
                    "ask_approval",
                )

            # Check arguments for workspace escape attempts (require human approval)
            for token in tokens[idx + 1 :]:
                if token.startswith("-"):
                    continue
                escape_reason = self._check_path_token(token)
                if escape_reason:
                    return GuardrailResult(False, escape_reason, "high", "ask_approval")

        # 4. Safety classification model check (runs alongside hard blocks)
        if self.classifier is not None and self.classifier.enabled:
            verdict = self.classifier.classify_command(cmd)
            if verdict.decision == "block":
                return GuardrailResult(
                    False,
                    f"Safety classifier blocked ({verdict.category}): {verdict.reason}",
                    "blocked",
                    "block",
                )
            if verdict.decision == "needs_approval":
                return GuardrailResult(
                    False,
                    f"Safety classifier flagged ({verdict.category}): {verdict.reason}",
                    "high",
                    "ask_approval",
                )

        risk = "medium" if re.search(r"\b(rm|mv|git\s+reset|git\s+clean)\b", cmd) else "low"
        return GuardrailResult(True, "Command passed guardrails.", risk, "allow")

    def _check_path_token(self, token: str) -> str | None:
        """Detect tokens that reference paths outside the workspace."""
        # Ignore URLs (e.g. http://localhost:8000/api for curl)
        if re.match(r"^https?://", token, re.IGNORECASE):
            return None

        if token.startswith("~"):
            return f"Approval required: home-directory path '{token}' is outside workspace."

        # Check explicit parent traversal
        if ".." in Path(token).parts:
            candidate = (self.workspace_root / token).resolve(strict=False)
            if not candidate.is_relative_to(self.workspace_root):
                return f"Approval required: path '{token}' escapes workspace."

        # Check absolute paths (allow /dev/null and /tmp, and paths inside workspace or standard bins)
        if token.startswith("/") and len(token) > 1:
            allowed_prefixes = (
                str(self.workspace_root),
                "/dev/null",
                "/tmp/",
                "/var/tmp/",
            )
            if not any(token == p or token.startswith(p) for p in allowed_prefixes):
                if not token.startswith(("/usr/bin/", "/bin/", "/opt/homebrew/bin/")):
                    return (
                        f"Approval required: absolute path '{token}' is outside workspace "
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
