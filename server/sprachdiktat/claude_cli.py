"""Claude über die Claude-Code-Kommandozeile aufrufen (kein API-Schlüssel nötig)."""

import shutil
import subprocess


class ClaudeCLIError(RuntimeError):
    pass


class ClaudeCLI:
    def __init__(self, model: str = "sonnet", timeout_s: float = 90.0, executable: str | None = None):
        self.model = model
        self.timeout_s = timeout_s
        self.executable = executable or shutil.which("claude") or "claude"

    def complete(self, system: str, user: str) -> str:
        cmd = [
            self.executable,
            "-p",
            "--model",
            self.model,
            "--output-format",
            "text",
            "--setting-sources",
            "",
            "--system-prompt",
            system,
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=user,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                cwd="/",
            )
        except FileNotFoundError as e:
            raise ClaudeCLIError(f"claude nicht gefunden: {e}") from e
        except subprocess.TimeoutExpired as e:
            raise ClaudeCLIError(f"claude hat nach {self.timeout_s}s nicht geantwortet") from e
        if proc.returncode != 0:
            raise ClaudeCLIError(f"claude Exit {proc.returncode}: {proc.stderr.strip()[:500]}")
        return proc.stdout
