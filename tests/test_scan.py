"""Acceptance tests for which files are checked: skipped folders, unreadable files and `exclude`."""

from __future__ import annotations

import secrets

import pytest

from conftest import Project

BROKEN = "import psycopg\ndef work(conn):\n    conn.execute('SELECT totl FROM orders')\n"


def test_files_in_ordinary_folders_are_checked(project: Project) -> None:
    project.write(BROKEN, "src/shop/orders.py")
    project.write(BROKEN, "builders/house.py")  # starts like "build", but is not that folder
    report = project.check_folder()
    assert report.exit_code == 1
    assert [r["file"] for r in report.results] == ["builders/house.py", "src/shop/orders.py"]
    assert report.skipped_folders == []


@pytest.mark.parametrize("folder", [".venv", ".hidden", "build", "dist", "vendor/site-packages"])
def test_folders_the_user_did_not_write_are_skipped(project: Project, folder: str) -> None:
    project.write(BROKEN, f"{folder}/library/code.py")
    report = project.check_folder()
    assert (report.exit_code, report.results, report.skipped_folders) == (0, [], [folder])


def test_virtual_environment_with_any_name_is_skipped(project: Project) -> None:
    project.write("home = somewhere\n", "my-python/pyvenv.cfg")
    project.write(BROKEN, "my-python/Lib/code.py")
    report = project.check_folder()
    assert (report.exit_code, report.results, report.skipped_folders) == (0, [], ["my-python"])


def test_text_report_names_skipped_folders(project: Project) -> None:
    project.write(BROKEN, ".venv/code.py")
    exit_code, out, _ = project.run()
    assert exit_code == 0
    assert ".venv" in out


@pytest.mark.parametrize("content", [b"def broken(:\n", b"name = '\xff\xfe'\n"], ids=["not Python", "not UTF-8"])
def test_unreadable_file_is_listed_and_the_rest_is_checked(project: Project, content: bytes) -> None:
    (project.folder / "a_bad.py").write_bytes(content)
    project.write(BROKEN, "b_good.py")
    report = project.check_folder()
    assert [(r["file"], r["status"]) for r in report.results] == [("a_bad.py", "unchecked"), ("b_good.py", "fail")]
    assert report.codes() == ["unreadable-file", "unknown-column"]
    assert report.results[0]["findings"][0]["message"]


def test_unreadable_file_alone_does_not_fail_the_check(project: Project) -> None:
    report = project.check("def broken(:\n")
    assert (report.exit_code, report.only["status"]) == (0, "unchecked")


def test_exclude_setting_skips_more_folders(project: Project) -> None:
    project.write('[tool.sqlvouch]\nexclude = ["old/reports"]\n', "pyproject.toml")
    project.write(BROKEN, "old/reports/code.py")
    project.write(BROKEN, "old/code.py")
    report = project.check_folder()
    assert [r["file"] for r in report.results] == ["old/code.py"]
    assert report.skipped_folders == ["old/reports"]


def test_other_tools_settings_are_left_alone(project: Project) -> None:
    project.write('[project]\nname = "shop"\n\n[tool.other]\nexclude = ["src"]\n', "pyproject.toml")
    project.write(BROKEN, "src/code.py")
    assert project.check_folder().exit_code == 1


def test_database_address_in_settings_is_refused_and_not_shown(project: Project) -> None:
    password = secrets.token_hex(8)
    address = f"postgresql://someone:{password}@127.0.0.1/app"
    project.write(f'[tool.sqlvouch]\ndatabase_url = "{address}"\n', "pyproject.toml")
    exit_code, out, err = project.run()
    assert exit_code == 2
    assert "database_url" in out + err and "DATABASE_URL" in out + err
    assert password not in out + err
