"""Builds the GitHub Pages site: pages, committed results, recorded jobs, the verify script.

python -m tools.build_site --out site --commit <sha> --run <url>
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

from gtfsrepair.validator.runner import JAR_SHA256, VERSION, jar_path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/drexthealpha/gtfsrepair"


def main() -> int:
    """Copy and fill the site."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run", default="")
    parser.add_argument("--api", default="none", help="address of the live app, or none")
    args = parser.parse_args()
    shutil.copytree(ROOT / "web", args.out, dirs_exist_ok=True)
    shutil.copyfile(ROOT / "tools" / "verify_certificate.py", args.out / "verify_certificate.py")
    shutil.copyfile(ROOT / "rules" / "reference.json", args.out / "reference.json")
    with zipfile.ZipFile(args.out / "gtfsrepair.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "src" / "gtfsrepair").rglob("*.py")):
            archive.write(path, f"gtfsrepair/{path.relative_to(ROOT / 'src' / 'gtfsrepair')}")
        for folder in ("rules", "prompts"):
            for path in sorted((ROOT / folder).iterdir()):
                archive.write(path, f"gtfsrepair/{folder}/{path.name}")
    cassettes = {
        path.name: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "eval" / "demo_cassettes").glob("*.json"))
    }
    body = json.dumps(cassettes, ensure_ascii=False)
    (args.out / "cassettes.json").write_text(body, encoding="utf-8")
    shutil.copyfile(jar_path(), args.out / f"gtfs-validator-{VERSION}-cli.jar")
    site = {
        "api": args.api,
        "repo": REPO,
        "commit": args.commit,
        "run": args.run,
        "validator": {"version": VERSION, "jar_sha256": JAR_SHA256},
    }
    (args.out / "site.json").write_text(json.dumps(site), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
