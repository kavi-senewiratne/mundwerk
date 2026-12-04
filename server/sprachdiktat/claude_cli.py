"""Claude über die Claude-Code-Kommandozeile aufrufen (kein API-Schlüssel nötig)."""

import json
import shutil
import subprocess


class ClaudeCLIError(RuntimeError):
    pass


class ClaudeCLI:
    def __init__(self, model: str = "sonnet", timeout_s: float = 90.0, executable: str | None = None):
        self.model = model
        self.timeout_s = timeout_s
        self.executable = executable or shutil.which("claude") or "claude"

    def complete(self, system: str, user: str, schema: dict | None = None) -> str:
        """Mit `schema` erzwingt die CLI gültiges JSON (structured output); zurück kommt der JSON-Text."""
        cmd = [
            self.executable,
            "-p",
            "--model",
            self.model,
            "--output-format",
            "json" if schema else "text",
            "--setting-sources",
            "",
            "--system-prompt",
            system,
        ]
        if schema:
            cmd += ["--json-schema", json.dumps(schema)]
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
        if not schema:
            return proc.stdout
        return self._unwrap_structured(proc.stdout)

    @staticmethod
    def _unwrap_structured(stdout: str) -> str:
        try:
            envelope = json.loads(stdout)
        except json.JSONDecodeError as e:
            raise ClaudeCLIError(f"claude-Ausgabe kein JSON-Umschlag: {e}: {stdout[:300]!r}") from e
        if envelope.get("is_error"):
            raise ClaudeCLIError(f"claude meldet Fehler: {str(envelope.get('result'))[:500]}")
        data = envelope.get("structured_output")
        if data is None:
            raise ClaudeCLIError(f"claude lieferte kein structured_output: {str(envelope.get('result'))[:300]!r}")
        return json.dumps(data, ensure_ascii=False)
