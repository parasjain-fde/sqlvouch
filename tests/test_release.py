"""The release check stops a release that is not ready."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "release" / "check_release.py"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def check(folder: Path, target: str, typed: str, version: str, extra: str = "", readme: str = "") -> tuple[int, str]:
    (folder / "release").mkdir()
    (folder / "release" / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
    (folder / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n{extra}\n', encoding="utf-8")
    (folder / "README.md").write_text(readme, encoding="utf-8")
    command = [sys.executable, str(folder / "release" / SCRIPT.name), target, typed]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    return done.returncode, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("target", "version", "readme"), [("testpypi", "0.1.0rc1", "It is not on PyPI yet"), ("pypi", "0.1.0", "")]
)
def test_ready_release_may_go(tmp_path: Path, target: str, version: str, readme: str) -> None:
    assert check(tmp_path, target, version, version, readme=readme) == (0, "")


@pytest.mark.parametrize(
    ("target", "typed", "version", "extra", "readme", "words"),
    [
        ("testpypi", "0.1.0", "0.1.0rc1", "", "", "You typed '0.1.0'"),
        ("testpypi", "0.1.0rc1", "0.1.0rc1", '# "Private :: Do Not Upload"', "", "Do Not Upload"),
        ("pypi", "0.1.0rc1", "0.1.0rc1", "", "", "Only a final version"),
        ("pypi", "0.1.0", "0.1.0", "", "It is not on PyPI yet", "README.md still says"),
        ("elsewhere", "0.1.0", "0.1.0", "", "", "Unknown target"),
    ],
)
def test_release_that_is_not_ready_is_stopped(
    tmp_path: Path, target: str, typed: str, version: str, extra: str, readme: str, words: str
) -> None:
    exit_code, output = check(tmp_path, target, typed, version, extra, readme)
    assert exit_code == 1
    assert words in output


def test_workflow_starts_only_by_hand_and_never_signs() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text[text.index("\non:\n") : text.index("\npermissions:")]
    assert [line.strip() for line in start.splitlines() if line.startswith("  ") and line[2] != " "] == ["workflow_dispatch:"]
    assert text.count("gh-action-pypi-publish@") == text.count("attestations: false") == 2
