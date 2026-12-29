from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from types import ModuleType

BLOB = "https://github.com/zenture-development/zenture-client/blob/v1.3.0"


def _load() -> ModuleType:
    path = Path("scripts/changelog_section.py")
    spec = importlib.util.spec_from_file_location("changelog_section", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(tmp_path: Path, text: str, tag: str = "v1.3.0") -> str:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(text, encoding="utf-8")
    return str(_load().release_notes(tag, changelog))


def test_found_section_without_heading_and_without_next_section(tmp_path: Path) -> None:
    notes = _run(
        tmp_path,
        "# Changelog\n\n## 1.3.1 (2027-01-01)\n\n- newer\n\n## 1.3.0 (2026-12-21)\n\n- one\n- two\n\n"
        "## 1.2.4 (2026-11-21)\n\n- older\n",
    )
    assert notes == "- one\n- two\n"


def test_prerelease_tag_matches_exact_version_only(tmp_path: Path) -> None:
    text = "## 1.3.0 (d)\n\n- final\n\n## 1.3.0rc1 (d)\n\n- candidate\n"
    assert _run(tmp_path, text, "v1.3.0rc1") == "- candidate\n"


def test_missing_section_exits_non_zero(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        _run(tmp_path, "## 1.2.4 (d)\n\n- older\n")
    assert "1.3.0" in str(exc.value)


def test_empty_section_exits_non_zero(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        _run(tmp_path, "## 1.3.0 (d)\n\n   \n\n## 1.2.4 (d)\n\n- older\n")


def test_relative_links_become_tag_pinned_blob_links(tmp_path: Path) -> None:
    notes = _run(
        tmp_path,
        "## 1.3.0 (d)\n\nSee [guide](docs/run-guide.md#follow) and [mig](./docs/migration.md).\n",
    )
    assert f"[guide]({BLOB}/docs/run-guide.md#follow)" in notes
    assert f"[mig]({BLOB}/docs/migration.md)" in notes


def test_absolute_mail_and_anchor_links_stay_untouched(tmp_path: Path) -> None:
    body = "[a](https://example.com/x) [b](#local) [c](mailto:a@b.de)"
    assert _run(tmp_path, f"## 1.3.0 (d)\n\n{body}\n") == f"{body}\n"
