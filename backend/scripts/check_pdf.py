"""Check how PDFs would come out of the translator, before (or without) translating them.

No Azure call is made and nothing is charged: each passage is replaced by stand-in words
about as long as a real translation, and the layout is checked for overlapping text,
passages left out and original words left behind.

Run from the backend folder:
    python scripts/check_pdf.py "C:/path/to/file.pdf"            one file
    python scripts/check_pdf.py "C:/path/to/folder"              every PDF in a folder
    python scripts/check_pdf.py file.pdf --growth 1.8            translations 80% longer

For each file it writes <name>.check.pdf beside it: the stand-in translation, with every
problem outlined in red. A file that shows problems: copy it into tests/samples so the
test suite checks it from then on (python -m pytest tests).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.pdf.layout_check import check_pdf  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path, help="a PDF, or a folder of PDFs")
    parser.add_argument("--growth", type=float, default=1.5,
                        help="how much longer the stand-in translation is (default 1.5)")
    args = parser.parse_args()

    files = sorted(args.path.glob("*.pdf")) if args.path.is_dir() else [args.path]
    files = [f for f in files if not f.name.endswith(".check.pdf")]
    if not files:
        print(f"No PDF found at {args.path}")
        return 2

    failed = 0
    for file in files:
        try:
            report = check_pdf(file.read_bytes(), args.growth)
        except Exception as error:  # one bad file must not stop the rest
            print(f"[ERROR] {file.name}: {error}")
            failed += 1
            continue
        out = file.with_name(file.stem + ".check.pdf")
        out.write_bytes(report.content)
        status = "OK  " if report.ok else "FAIL"
        notes = f"{report.pages} pages, {report.passages} passages"
        if report.scanned:
            notes += f", scanned pages {report.scanned} skipped (they go through OCR)"
        if report.cramped:
            notes += f", {report.cramped} set much smaller to fit"
        print(f"[{status}] {file.name}: {notes}")
        for problem in report.problems[:15]:
            print(f"         page {problem.page}: {problem.kind}: {problem.detail}")
        if len(report.problems) > 15:
            print(f"         ... and {len(report.problems) - 15} more (outlined in red in {out.name})")
        failed += not report.ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
