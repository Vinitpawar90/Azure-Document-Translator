# PDF samples

Every PDF in this folder is checked on each test run (`python -m pytest tests`, from the
backend folder): it is laid out with stand-in translations (no Azure call) and must come out
with no overlapping text, no passage left out and no original words left behind.

When a document comes out wrong, put it (or just the page that went wrong) here. Once the
fault is fixed, the test keeps it fixed.

- `two_column_paper.pdf`: a justified two-column paper with a narrow gutter (the columns were
  once read as one line and their translations written over each other).
