import tomllib
from pathlib import Path
from unittest.mock import Mock

import pytest
from rich.console import Console

from src import main as main_module
from src.storage.manager import ConfigError


def test_version_matches_project_without_config_or_banner(monkeypatch, capsys, tmp_path):
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    expected = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["horizon", "--version"])

    with pytest.raises(SystemExit) as exc_info:
        main_module.main()

    assert exc_info.value.code == 0
    output = capsys.readouterr()
    assert output.out == f"Horizon {expected}\n"
    assert output.err == ""


@pytest.fixture
def cli(monkeypatch):
    module = main_module
    monkeypatch.setattr(module, "StorageManager", Mock())
    monkeypatch.setattr(module, "configure_logging", Mock())
    monkeypatch.setattr(module, "load_dotenv", lambda: None)
    monkeypatch.setattr(module, "console", Console(width=120, force_terminal=False))
    return module


@pytest.mark.parametrize(
    "args, data_dir, config_path, level",
    [
        ([], "data", None, "WARNING"),
        (
            ["--data-dir", "state", "--config", "custom.json", "--log-level", "debug"],
            "state",
            "custom.json",
            "DEBUG",
        ),
    ],
)
def test_cli_forwards_options(monkeypatch, cli, args, data_dir, config_path, level):
    cli.StorageManager.return_value.load_config.side_effect = ConfigError("invalid config")
    monkeypatch.setattr("sys.argv", ["horizon", *args])

    with pytest.raises(SystemExit):
        cli.main()

    cli.StorageManager.assert_called_once_with(data_dir=data_dir, config_path=config_path)
    cli.configure_logging.assert_called_once_with(cli.console, level=level)


def test_config_error_preserves_literal_markup(monkeypatch, capsys, cli):
    cli.StorageManager.return_value.load_config.side_effect = ConfigError("invalid [/bold red] config")
    monkeypatch.setattr("sys.argv", ["horizon"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "Error loading configuration: invalid [/bold red] config" in capsys.readouterr().out


def test_fatal_error_preserves_literal_markup(monkeypatch, capsys):
    monkeypatch.setattr(main_module, "configure_logging", Mock())
    monkeypatch.setattr(main_module, "console", Console(width=120, force_terminal=False))
    monkeypatch.setattr(main_module, "load_dotenv", Mock(side_effect=RuntimeError("bad [name]")))
    monkeypatch.setattr("sys.argv", ["horizon"])
    with pytest.raises(SystemExit) as exc:
        main_module.main()
    assert exc.value.code == 1
    assert "Fatal error: bad [name]" in capsys.readouterr().out


def test_missing_custom_config_shows_literal_path_and_points_to_readme(monkeypatch, tmp_path, capsys):
    config_path = tmp_path / "[name]" / "horizon.json"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main_module, "console", Console(width=500, force_terminal=False))
    monkeypatch.setattr(main_module, "configure_logging", Mock())
    monkeypatch.setattr(main_module, "load_dotenv", lambda: None)
    monkeypatch.setattr("sys.argv", ["horizon", "--config", str(config_path)])

    with pytest.raises(SystemExit) as exc:
        main_module.main()

    assert exc.value.code == 1
    rendered = capsys.readouterr().out
    assert f"Expected config: {config_path}" in rendered
    assert "README.md" in rendered
