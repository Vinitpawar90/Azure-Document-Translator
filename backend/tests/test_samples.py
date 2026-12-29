"""Every PDF in tests/samples is laid out with a stand-in translation and checked.

When a document comes out wrong, put it (or a page of it) in tests/samples. From then on
every test run checks it, so a later change cannot bring the fault back unnoticed.
No Azure call is made. With no samples, this test is skipped.
"""
from pathlib import Path

import pytest

from app.services.pdf.layout_check import check_pdf

SAMPLES = sorted(p for p in (Path(__file__).parent / "samples").glob("*.pdf") if not p.name.endswith(".check.pdf"))


@pytest.mark.skipif(not SAMPLES, reason="no PDFs in tests/samples")
@pytest.mark.parametrize("sample", SAMPLES, ids=[p.name for p in SAMPLES])
def test_sample_pdf_translates_cleanly(sample):
    report = check_pdf(sample.read_bytes())
    details = "\n".join(f"page {p.page}: {p.kind}: {p.detail}" for p in report.problems[:20])
    assert report.ok, f"{len(report.problems)} problems in {sample.name}:\n{details}"
