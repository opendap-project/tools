"""core/kicad/kicadcli.py: the one kicad-cli locator ($KICAD_CLI, then KiCad.app, then PATH)."""
import os
import pathlib
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parents[1] / "kicad"))
import kicadcli  # noqa: E402


def exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return str(path)


def test_the_variable_then_the_app_then_path(tmp_path, monkeypatch):
    app = tmp_path / "KiCad.app"
    bundled = exe(app / "Contents/MacOS/kicad-cli")
    on_path = exe(tmp_path / "bin/kicad-cli")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setenv("KICAD_APP", str(app))
    monkeypatch.setenv("KICAD_CLI", "/chosen/kicad-cli")
    assert kicadcli.cli() == "/chosen/kicad-cli"
    monkeypatch.delenv("KICAD_CLI")
    assert kicadcli.cli() == bundled
    monkeypatch.setenv("KICAD_APP", str(tmp_path / "none.app"))
    assert kicadcli.cli() == on_path
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert kicadcli.cli() is None


def test_the_default_app(monkeypatch):
    monkeypatch.delenv("KICAD_APP", raising=False)
    assert kicadcli.app() == "/Applications/KiCad/KiCad.app"
