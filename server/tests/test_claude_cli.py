import pytest

from sprachdiktat.claude_cli import ClaudeCLI, ClaudeCLIError
from sprachdiktat.pipeline import run_pipeline


@pytest.mark.slow
def test_real_claude_returns_parseable_dictation():
    result = run_pipeline(
        ClaudeCLI(),
        "Also ich habe heute die Deployment getestet und zwei Fehler gefunden, "
        "einmal die Login funktioniert nicht und die Export ist sehr langsam.",
        app="jira",
        field_kind="textarea",
    )
    assert "deploy" in result.english_markdown.lower()
    assert result.correction.reformulation
    assert "Deployment" in result.correction.reformulation or "Bereitstellung" in result.correction.reformulation
    assert "artikel" in result.error_tags


def test_missing_executable_raises_clear_error():
    cli = ClaudeCLI(executable="/nonexistent/claude")
    with pytest.raises(ClaudeCLIError, match="nicht gefunden"):
        cli.complete("sys", "user")
