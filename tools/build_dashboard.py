#!/usr/bin/env python3
"""Génère le dashboard HTML à partir de package.zip (ou d'un export décompressé)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from analyze_discord import analyze_package
from package_reader import PackageRoot

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
TEMPLATE = TOOLS / "dashboard_template.html"
OUT_DIR = ROOT / "dashboard"
OUT_HTML = OUT_DIR / "index.html"
OUT_JSON = OUT_DIR / "stats.json"
DEFAULT_ZIP = ROOT / "package.zip"
VENDOR_JS = TOOLS / "vendor" / "chart.umd.min.js"


def render_html(data: dict) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return template.replace("/*__DATA__*/", payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Génère le dashboard Discord HTML")
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Dossier portable contenant package.zip",
    )
    parser.add_argument(
        "--package",
        type=Path,
        default=None,
        help="Chemin explicite vers package.zip ou un dossier d'export (optionnel)",
    )
    parser.add_argument(
        "--activity-lines",
        type=int,
        default=500_000,
        help="Lignes max à lire dans Activité/modeling (0 = ignorer)",
    )
    args = parser.parse_args()

    root = args.root.resolve()
    out_dir = root / "dashboard"
    out_html = out_dir / "index.html"
    out_json = out_dir / "stats.json"

    try:
        if args.package:
            pkg = PackageRoot.open(args.package.resolve())
        else:
            pkg = PackageRoot.open_default(root)
    except FileNotFoundError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    print(f"Analyse de {pkg.source_label} …")
    try:
        with pkg:
            data = analyze_package(pkg, activity_lines=args.activity_lines)
    except ValueError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    out_html.write_text(render_html(data), encoding="utf-8")
    if VENDOR_JS.exists():
        vendor_dir = out_dir / "vendor"
        vendor_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(VENDOR_JS, vendor_dir / "chart.umd.min.js")

    o = data["overview"]
    v = data.get("voice", {})
    print(f"OK — {o['total_messages']:,} messages · {o['total_channels']:,} salons")
    if v.get("available"):
        print(f"     Vocal : {v['total_fmt']} ({v['sessions']:,} sessions)")
    print(f"Dashboard : {out_html}")
    print(f"Stats JSON : {out_json}")
    print("\nRemplace package.zip puis relance pour mettre à jour le dashboard.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
