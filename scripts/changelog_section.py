"""Print the CHANGELOG.md section of a release tag for the GitHub release notes."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REPOSITORY_BLOB_URL = "https://github.com/zenture-development/zenture-client/blob"
HEADING_PATTERN = re.compile(r"^## (\S+)(?:\s.*)?$")
LINK_PATTERN = re.compile(r"(\]\()([^)\s]+)(\))")
SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def _absolute_link(tag: str, match: re.Match[str]) -> str:
    target = match.group(2)
    if target.startswith(("#", "/")) or SCHEME_PATTERN.match(target):
        return match.group(0)
    path = target.removeprefix("./")
    return f"{match.group(1)}{REPOSITORY_BLOB_URL}/{tag}/{path}{match.group(3)}"


def release_notes(tag: str, changelog: Path) -> str:
    version = tag.removeprefix("v")
    section: list[str] | None = None
    for line in changelog.read_text(encoding="utf-8").splitlines():
        heading = HEADING_PATTERN.match(line)
        if heading is not None:
            if section is not None:
                break
            if heading.group(1) == version:
                section = []
            continue
        if section is not None:
            section.append(line)
    if section is None:
        raise SystemExit(f"CHANGELOG.md has no section for version '{version}'.")
    body = "\n".join(section).strip()
    if not body:
        raise SystemExit(f"CHANGELOG.md section for version '{version}' is empty.")
    return LINK_PATTERN.sub(lambda match: _absolute_link(tag, match), body) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tag", help="Git tag, including the leading v.")
    parser.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    args = parser.parse_args()
    print(release_notes(args.tag, args.changelog), end="")


if __name__ == "__main__":
    main()
