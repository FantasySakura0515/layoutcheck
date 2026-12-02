"""``layoutcheck deck.odp``: print where text left its box.

Exit status: 0 nothing overflowed, 1 something did, 2 the check could not give
a verdict (no LibreOffice, conversion failed, unsupported file type).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .layout import LayoutReport, check_layout
from .preview import render_pages
from .soffice import find_soffice


def _exit_code(report: LayoutReport) -> int:
    if report.status == "ok":
        return 0
    return 1 if report.status == "overflow" else 2


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="layoutcheck",
        description="用 LibreOffice 實際排版,找出 .odp / .odt 裡超出框或頁面的文字。",
    )
    parser.add_argument("files", nargs="+", type=Path, help=".odp 或 .odt 檔")
    parser.add_argument("--json", action="store_true", help="輸出 JSON(給程式或 agent 讀)")
    parser.add_argument("--soffice", type=Path, help="LibreOffice 執行檔路徑(預設自動尋找)")
    parser.add_argument(
        "--png", type=Path, metavar="DIR", help="另外把每一頁存成 PNG 到這個資料夾"
    )
    parser.add_argument("--version", action="version", version=f"layoutcheck {__version__}")
    args = parser.parse_args(argv)

    soffice = args.soffice or find_soffice()
    worst = 0
    results = []
    for path in args.files:
        if not path.is_file():
            report = LayoutReport("unavailable", f"找不到檔案:{path}")
        else:
            report = check_layout(path, soffice)
        worst = max(worst, _exit_code(report))
        entry = {"file": str(path), **report.to_dict()}
        if args.png and path.is_file() and report.status in ("ok", "overflow"):
            out_dir = args.png / path.stem if len(args.files) > 1 else args.png
            try:
                entry["pages"] = [str(p) for p in render_pages(path, out_dir)]
            except Exception as exc:  # the verdict stands without the pictures
                entry["pages_error"] = f"{type(exc).__name__}: {exc}"
        results.append((path, report, entry))

    if args.json:
        payload = [entry for _, _, entry in results]
        json.dump(payload[0] if len(payload) == 1 else payload, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return worst

    for path, report, entry in results:
        print(f"{path}: {report.message}")
        for finding in report.findings:
            print(f"  - {finding.describe()}")
        if "pages" in entry:
            print(f"  頁面圖:{Path(entry['pages'][0]).parent}" if entry["pages"] else "  頁面圖:(沒有頁面)")
        if "pages_error" in entry:
            print(f"  頁面圖沒有產生:{entry['pages_error']}")
    return worst
