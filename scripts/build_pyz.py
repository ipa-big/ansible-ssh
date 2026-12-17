#!/usr/bin/env python3
"""Build dist/ansible-ssh.pyz (a single-file zipapp) and its sha256 file.

  python scripts/build_pyz.py [--out DIR]
"""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import zipapp
from typing import Tuple

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYZ_NAME = "ansible-ssh.pyz"


def build(out_dir: str = os.path.join(REPO, "dist"), src_dir: str = os.path.join(REPO, "src")) -> Tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    pyz_path = os.path.join(out_dir, PYZ_NAME)
    sha_path = pyz_path + ".sha256"
    with tempfile.TemporaryDirectory() as staging:
        shutil.copytree(
            os.path.join(src_dir, "ansible_ssh"),
            os.path.join(staging, "ansible_ssh"),
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        # Our own __main__.py: zipapp's generated one (main="pkg:func") ignores the return value,
        # so every exit code would become 0.
        with open(os.path.join(staging, "__main__.py"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("import sys\n\nfrom ansible_ssh.cli import main\n\nsys.exit(main())\n")
        zipapp.create_archive(staging, pyz_path, interpreter="/usr/bin/env python3", compressed=True)
    with open(pyz_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    with open(sha_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{digest}  {PYZ_NAME}\n")
    return pyz_path, sha_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--out", default=os.path.join(REPO, "dist"), help="output directory (default: dist)")
    args = parser.parse_args()
    for path in build(args.out):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
