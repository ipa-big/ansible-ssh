#!/usr/bin/env python3
"""Release helpers shared by CI and developers.

  python scripts/release_tools.py version          print the version in src/ansible_ssh/__init__.py
  python scripts/release_tools.py check vX.Y.Z      fail unless the tag matches the version and CHANGELOG.md
  python scripts/release_tools.py notes X.Y.Z       print that version's CHANGELOG.md section
"""

import os
import re
import sys
from typing import List, Optional

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT = os.path.join(REPO, "src", "ansible_ssh", "__init__.py")
CHANGELOG = os.path.join(REPO, "CHANGELOG.md")

_VERSION_RE = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def read_version(init_path: str = INIT) -> str:
    with open(init_path, encoding="utf-8") as fh:
        match = _VERSION_RE.search(fh.read())
    if not match:
        raise ValueError(f"no __version__ in {init_path}")
    return match.group(1)


def changelog_section(changelog_text: str, version: str) -> Optional[str]:
    heading = re.compile(rf"^## \[?{re.escape(version)}\]?(\s|$)")
    lines = changelog_text.splitlines()
    for i, line in enumerate(lines):
        if heading.match(line):
            body = []
            for following in lines[i + 1 :]:
                if following.startswith("## "):
                    break
                body.append(following)
            return "\n".join(body).strip()
    return None


def check_release(tag: str, version: str, changelog_text: str) -> List[str]:
    problems = []
    if not _SEMVER_RE.match(version):
        problems.append(f"version {version} is not MAJOR.MINOR.PATCH")
    if tag != f"v{version}":
        problems.append(f"tag {tag} does not match version v{version}")
    if not changelog_section(changelog_text, version):
        problems.append(f"CHANGELOG.md has no section for {version}")
    return problems


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def main(argv: List[str]) -> int:
    if argv[:1] == ["version"] and len(argv) == 1:
        print(read_version())
        return 0
    if argv[:1] == ["check"] and len(argv) == 2:
        problems = check_release(argv[1], read_version(), _read(CHANGELOG))
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1 if problems else 0
    if argv[:1] == ["notes"] and len(argv) == 2:
        section = changelog_section(_read(CHANGELOG), argv[1])
        if not section:
            print(f"error: CHANGELOG.md has no section for {argv[1]}", file=sys.stderr)
            return 1
        print(section)
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
