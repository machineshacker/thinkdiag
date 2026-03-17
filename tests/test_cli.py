from typer.testing import CliRunner

from think_diag.cli import app

runner = CliRunner()


def test_status():
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "think-diag" in result.output


def test_no_args_shows_help():
    result = runner.invoke(app, [])
    assert "Diagnostic tool" in result.output
