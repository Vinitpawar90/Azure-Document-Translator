# Azure Document Translator

Upload a document or picture, choose a language, and download it translated, **in the same format and with the same layout**.

The app runs on your own computer or server. The translation work is done by two Microsoft Azure services:

| Azure service | What it does here |
| ------------- | ----------------- |
| **Azure AI Translator** | Translates the text of documents, and of text found in pictures |
| **Azure AI Document Intelligence** | Reads text in pictures and scanned pages (OCR), and repairs Hindi PDF text that can't be read directly |

---

## Contents

1. [What it can translate](#1-what-it-can-translate)
2. [How to use it](#2-how-to-use-it)
3. [How it works](#3-how-it-works)
4. [Installing and running it](#4-installing-and-running-it)
5. [Where data is stored](#5-where-data-is-stored)
6. [Cost](#6-cost)
7. [Limits and known issues](#7-limits-and-known-issues)
8. [Troubleshooting](#8-troubleshooting)
9. [For developers](#9-for-developers)

---

## 1. What it can translate

Files up to **10 MB**. Each file comes back in the format it was uploaded in.

| Kind | File types |
| ---- | ---------- |
| Documents | Word `.docx`, PDF `.pdf`, PowerPoint `.pptx`, Excel `.xlsx`, `.txt`, `.html`, `.md`, `.csv`, `.tsv` |
| Pictures | `.jpg`, `.jpeg`, `.png`, `.bmp`, `.tif`, `.tiff`, `.webp` |
| Scanned PDFs | PDFs whose pages are photos or scans, up to 50 such pages per file |

Not supported: OpenDocument files (`.odt`, `.ods`, `.odp`). Save them as Word, Excel or PowerPoint first.

## 2. How to use it

1. Open the app in your browser (normally http://localhost:5173).
2. **Translate** page: drag a file in, or click to choose one.
3. Choose the language to translate **to**. The language it's **from** can be left on *Detect automatically*.
4. Click **Translate**, wait, then click **Download**.
   - The original and the translation open side by side. PDFs, Word files, pictures, text and web pages are shown as they are; PowerPoint slides and Excel sheets are drawn by the app as a close preview (fonts, effects and Excel formatting may differ), so download the file for the exact result.
   - If the app shows a note (for example "Some text was repaired", "This file contained scanned pages" or "Some translated passages were set in a smaller font"), check the result before sharing it.
5. **History** page: download your earlier translations (original or translated) again, or delete them.
   History is kept per browser. Another browser or computer has its own history.
6. **Help** page: supported files and tips.
7. **Send feedback** (bottom of the page): describe a problem or idea and, if you like, attach a screenshot of the page. It goes to the app's database for the team to read. Please don't include passwords, Aadhaar/PAN numbers, bank details or customer data.

## 3. How it works

### Word, PowerPoint, Excel and text files
The file is sent to **Azure Translator (Document Translation)**, which translates it and keeps the layout, fonts, tables and pictures. Then the app finishes what Azure leaves:

- **Text Azure kept in the original language** (titles in quotes, names of conferences, words in capitals such as "HI" or "TERMS AND CONDITIONS", short forms) is found and sent to Azure again on its own, from the document's language, and once more in small letters if it still comes back unchanged. This also reaches SmartArt, charts, text boxes, Word comments and PowerPoint slide masters. Into English, Hindi or other script left behind is handled the same way. Left as they are: the names and lines to keep (below), e-mail and web addresses, codes mixing letters and digits (policy numbers, Seq2Seq), single letters and Roman numerals ("Plan A", "Part II").
- **Text inside pictures** (screenshots, diagrams, charts saved as images) is read with Document Intelligence, translated and drawn back into the picture, which keeps its size and transparency. Pictures without text, and icons too small to hold text, are left untouched.

### PDF files
The text is translated **where it stands on the page**, so pictures, shapes, lines and backgrounds stay exactly as they were:

1. **Clean up:** removes text that is hidden in the PDF (for example a copy of the text under a photo), which would otherwise show up in the result.
2. **Read the paragraphs:** each paragraph, heading, bullet point and label is read with its position, size, colour, weight, alignment and indent. In tables with drawn borders, each cell is read on its own, so rows are never merged. On title pages, a sentence broken over several centred lines is translated as one sentence and stays centred. Rows typed with tabs or spaces (a name, then its roll number) stay one row each.
3. **Repair Hindi/Devanagari text:** many brochures made with design tools store Hindi with a broken font map, so the text reads like "पॉलि6सी" instead of "पॉलिसी". The app fixes these. Lines that are completely unreadable (decorative titles) are re-read from the page picture with Document Intelligence.
4. **Translate** the paragraphs with Azure Translator.
5. **Replace the text:** only the original text is removed (the page is then checked again, and anything of it left behind is removed too), and each translation is written into the same box. A one-line heading or label may use empty space beside it; a longer translation may use empty space just below its paragraph (in a table: the rest of its cell). No translation is ever allowed to run into another one. If it still doesn't fit, its font is made smaller, and if it had to be made much smaller the app shows a note. No passage is ever left out.
6. **Columns:** two-column pages (research papers, newsletters) are recognised from the empty strip between the columns, even a narrow one, so a line of one column is never joined to the line beside it.
7. **Text standing on end** (column headings turned upright, labels along a side) is translated and written the same way round. Slanted text such as a diagonal "DRAFT" watermark is left as it is.
8. **English Azure kept** is translated in a second pass, and **text inside the PDF's pictures** is translated, as for Word files above.

### Names that must not be translated
Brand and product names listed in **`backend/glossary.txt`** (one per line), or added to the database with `scripts/terms.py add-name`, are kept exactly as written, in every kind of file. Without it, Translator may turn a name into ordinary words (for example "Bajaj Life" into "बाज लाइफ"). **No restart is needed:** changes are picked up within a minute, on every server.

### Logos and taglines that must stay exactly as they are
Lines listed in **`backend/keep_as_is.txt`** (one per line) are left completely untouched in PDFs, pictures and scanned pages: not translated, not removed and not redrawn, so a logo keeps its own lettering and colours. It already lists the Bajaj Life logo (`BAJAJ`, `LIFE`, `BAJAJ LIFE`, `LIFE GOALS. DONE.`). A line is kept only when it reads exactly like an entry; spaces and punctuation are ignored, but upper and lower case count, so an ordinary heading "Life" is still translated. Entries can also be added with `scripts/terms.py add-line`. Changes are picked up within a minute, without a restart.

### Every translation is checked
Before a translation is returned, the finished file is checked for text left in the original language (English in a Hindi or Marathi translation, or Hindi in an English one). The result is saved with the translation, phrase by phrase, and the user sees a note when a noticeable part was left. The `report_untranslated` view (or `python scripts/terms.py untranslated`) lists the phrases kept most often across **all** users' files, so problems show up before anyone reports them.

### Pictures and scanned PDF pages
1. **Document Intelligence** finds each line of text and where it is.
2. **Azure Translator** translates the lines.
3. The app covers each original line with its background colour and writes the translation in the same place, in a matching colour and sized to fit.

Hindi, Marathi, Tamil, Arabic, Chinese and other scripts are drawn correctly. Bold or decorative fonts become plain text.

A PDF that has both normal and scanned pages is split, each part is translated in the right way, and the parts are joined back in the original order.

## 4. Installing and running it

### What you need
- Windows, macOS or Linux (Microsoft Word is not needed).
- **Python 3.11 or newer** and **Node.js 18 or newer**.
- An **Azure subscription**.

### Step 1: Create the Azure resources
In the [Azure Portal](https://portal.azure.com):

1. **Translator** (required)
   - Create a *Translator* resource, region **Central India**, pricing tier **S1** (the free F0 tier can't translate documents).
   - Open **Keys and Endpoint** and copy **Key 1**, the **Location/Region** (e.g. `centralindia`), and the **Document Translation** endpoint (`https://<resource-name>.cognitiveservices.azure.com`).
2. **Document Intelligence** (needed for pictures, scanned PDFs and Hindi PDF repair; plain documents work without it)
   - Create a *Document Intelligence* resource, region **Central India**, tier **S0** (the free F0 tier allows only about 500 pages a month and 4 MB per file).
   - Copy its **Key** and **Endpoint**.

### Step 2: Add your keys
In the `backend` folder, copy `.env.example` to `.env` and fill it in:

```ini
AZURE_TRANSLATOR_KEY=<Translator Key 1>
AZURE_TRANSLATOR_REGION=centralindia
AZURE_TRANSLATOR_ENDPOINT=https://<translator-resource>.cognitiveservices.azure.com

AZURE_DOCINTEL_KEY=<Document Intelligence key>
AZURE_DOCINTEL_ENDPOINT=https://<docintel-resource>.cognitiveservices.azure.com
```

> **Keep `.env` private.** Never email it, commit it, or put real keys in `.env.example`. If a key is ever shared, regenerate it in the Azure Portal.

Other optional settings (with defaults) are listed in `.env.example`: `MAX_FILE_SIZE_MB` (10), `FILE_RETENTION_DAYS` (30), `FEEDBACK_RETENTION_DAYS` (0 = keep), `DATA_DIR`, `FRONTEND_ORIGIN`, and the limits below.

**Limits on use** (0 = no limit): `MONTHLY_COST_LIMIT_INR` (100) is what each user may spend on Azure per month, in ₹ including GST. Users see only the percentage used, at the bottom of the sidebar; a file that needs more than is left is refused before Azure is called, and the limit resets on the 1st (India time). Until logins exist, a "user" is a browser. `DAILY_PAGE_LIMIT_TOTAL` caps the pages everyone together may translate per day, and so your Azure bill; `MONTHLY_PAGE_LIMIT` is per browser; `TRANSLATIONS_PER_HOUR_BROWSER` (60) and `TRANSLATIONS_PER_HOUR_ADDRESS` (300) are counted per server process. **Set `DAILY_PAGE_LIMIT_TOTAL` before putting the app where others can reach it.** Browser ids are easy to change, so these limits do not replace logins.

### Step 3: Start the backend (server)
```bash
cd backend
python -m venv venv
venv\Scripts\activate            # macOS/Linux: source venv/bin/activate
pip install -r ../requirements.txt
python run.py
```
It runs at http://127.0.0.1:8000. Check http://127.0.0.1:8000/api/health: `azure_configured` and `document_intelligence_configured` should both be `true`.

### Step 4: Start the frontend (website), in a second terminal
```bash
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173**.

Next time, you only need `python run.py` (with the venv activated) and `npm run dev`.

## 5. Where data is stored

Records are kept in a **PostgreSQL** database. Files (uploads, translations, feedback screenshots) are kept in **Azure Blob Storage** when `AZURE_STORAGE_CONNECTION_STRING` is set in `.env`; otherwise in a local folder, created automatically on first start:

- `D:\translator-data\` if the computer has a D: drive,
- otherwise `backend\data\`.

To use a different folder, set `DATA_DIR` in `.env`.

| Item | Location |
| ---- | -------- |
| Database (PostgreSQL) | the database named in `DATABASE_URL` in `backend\.env` (e.g. `azure_translator`) |
| Uploaded and translated files | Blob container `translator-files` (or `translator-data\files`), as `<id>/original.pdf` and `<id>/translated.pdf`; deleted after 30 days, the record is kept |
| Feedback screenshots | same place, as `feedback/<id>.png` |

### What the database holds

| Table | Contents |
| ----- | -------- |
| `translations` | Every translation, successful or failed: file name, type, size, languages, pages, characters, pictures, **estimated cost in ₹**, time taken, error message |
| `audit_log` | Who did what and when: translate, download, delete, feedback (browser id, IP address). No document content. Entries can't be edited or deleted |
| `feedback` | Feedback messages: text, page it was sent from, browser id, time, screenshot file, and the translation that was on screen (its original and translated files) |
| `untranslated_phrases` | Text each translation left in the original language (from the check of every translation) |
| `terms` | Names and lines never to translate, besides `glossary.txt` and `keep_as_is.txt` (see `scripts/terms.py`) |
| `pending_deletions` | Translations whose saved files are still to be deleted; retried every 6 hours |
| `settings` | Prices used for the cost estimate |

**Usage, cost and the audit log are not shown in the app.** Only people with a login to the PostgreSQL database can see them. Users see only their own history, without costs.

### How to view it
- **pgAdmin** (installed with PostgreSQL): Servers → PostgreSQL → Databases → `azure_translator` → Schemas → public → Tables / Views.
- **Command line:** `psql -U postgres -d azure_translator`, then e.g. `SELECT * FROM report_usage_monthly;`

Ready-made reports (times in Indian time):

| Report | Shows |
| ------ | ----- |
| `report_translations` | Every translation, newest first |
| `report_usage_daily` / `report_usage_monthly` | Count, pages, characters and cost per day / month (monthly also with 18% GST) |
| `report_usage_by_language` / `report_usage_by_file_type` | Usage split by language or file type |
| `report_audit_log` | The audit trail |
| `report_feedback` | Feedback messages, with the files of the translation the user was looking at |
| `report_untranslated` | Phrases translations kept in the original language, most widespread first |

**Backup:** `pg_dump -U postgres -d azure_translator -f translator-backup.sql` for the records. Files in Blob Storage are kept in 3 copies by Azure (turn on soft delete to recover deleted ones); with local storage, copy the `translator-data` folder.

### Setting up PostgreSQL
1. Install PostgreSQL and create the database: `CREATE DATABASE azure_translator;` (or let step 3 do it).
2. In `backend\.env` set `DATABASE_URL=postgresql://postgres:<password>@localhost:5432/azure_translator`.
3. Moving from the older SQLite version? With the backend stopped, run `python scripts/move_to_postgres.py` from the `backend` folder. It copies everything from `app.db`, checks the counts, then renames `app.db` to `app.db.before-postgres`.
4. Start the backend: the tables and reports are created on start.

### Setting up Azure Blob Storage (production files)
1. Azure Portal → **Storage accounts** → Create: region Central India, Standard, ZRS, anonymous access off.
2. Create a private container `translator-files` (the backend also creates it if missing).
3. **Access keys** → copy the connection string into `backend\.env` as `AZURE_STORAGE_CONNECTION_STRING` (and on the hosting site, e.g. Render → Environment).
4. Optional: **Lifecycle management** rule "delete blobs not modified for 30 days".
5. Moving existing files: run `python scripts/move_files_to_blob.py` from the `backend` folder. It copies `translator-data\files` into the container and checks every file; the local copies are left for you to delete.

## 6. Cost

Azure charges for what is translated. The app has no other running costs. Approximate costs at Azure list prices (Central India, excluding 18% GST):

| Item | Approx. cost |
| ---- | ------------ |
| 1 document page (~3,000 characters) | ₹4.29 |
| 1 picture | ₹0.43 |
| 1 scanned PDF page | ₹3.00 |
| 1 page of Hindi PDF needing repair | ₹4.43 |

Translator makes up about 98% of the bill. The full breakdown, with monthly scenarios you can edit, is in **`Azure_Translator_DocIntelligence_Costing.xlsx`**. The actual bill is in **Azure Portal → Cost Management**.

## 7. Limits and known issues

- **Machine translation:** check important documents (legal, policy, customer letters) before sending them.
- **PDFs keep their layout, but the font changes:** the translation is written in a standard font (Noto for Indian scripts), and a translation much longer than the original gets a smaller font.
- **Text inside pictures** is read with OCR, so check names and numbers in it. Up to 60 pictures are read per file; vector pictures (EMF, WMF, SVG) and GIFs inside Word/PowerPoint files are not. Without Document Intelligence configured, pictures are left untranslated and the user is told.
- **Every word is translated or written in the target script**, short forms too ("NLP" → "एनएलपी") and people's names ("Hussain" → "हुसेन"). Anything that must stay as written (a product name, a short form your readers know in English) goes on the list of names to keep: `python scripts\terms.py add-name "NLP"`.
- **Copying text out of a translated PDF:** the page shows Hindi/Marathi correctly, but text copied or searched in it can come out wrong for joined letters (न्य, र्त). The translated Word, PowerPoint and Excel files are not affected.
- **Pictures and scanned pages** are translated line by line, so a sentence split across lines may read less naturally. Fonts become plain.
- **No logins yet.** Each browser gets a random id, so history belongs to the browser, not the person. Clearing browser data starts a new history.

## 8. Troubleshooting

| Problem | What to do |
| ------- | ---------- |
| "Azure is not configured" | Check the three `AZURE_TRANSLATOR_*` values in `backend\.env`, then restart the backend |
| Pictures or scanned PDFs fail | Check `AZURE_DOCINTEL_KEY` and `AZURE_DOCINTEL_ENDPOINT` |
| 401 / "access denied" from Azure | Wrong key or region; copy them again from **Keys and Endpoint** |
| A brand name is translated | `python scripts\terms.py add-name "Name"` (or add it to `backend\glossary.txt`); it applies within a minute, no restart |
| A user reports untranslated or wrong text | See **Handling a user's report** below |
| "File too large" | Maximum is 10 MB (change `MAX_FILE_SIZE_MB`) and 50 scanned pages |
| The website opens but nothing works | The backend isn't running: start it with `python run.py` |
| Backend stops at start with "DATABASE_URL is not set" or a connection error | Check `DATABASE_URL` in `backend\.env`, and that the PostgreSQL service is running (Windows: Services → postgresql-x64-16) |
| New feedback doesn't appear in pgAdmin | Press Refresh (F5) on the table |

### Handling a user's report

Most reports need no code change:

1. Open `report_feedback`: the message comes with `original_path` and `output_path`, the files of the translation the user was looking at (in Blob Storage or the files folder).
2. **Text kept in English that should stay** (a product name): `python scripts\terms.py add-name "Name"`. **A logo line**: `add-line`. Live within a minute.
3. **Text kept in English that should be translated**, or **a layout fault** (overlap, missing text): put the PDF in `backend\tests\samples\`, run `python scripts\check_pdf.py tests\samples` to see it fail, fix the code, and run `python -m pytest tests`. The sample stays in the tests, so the fault cannot come back.
4. Once a week or so, look at `report_untranslated` (or `python scripts\terms.py untranslated`): phrases many files keep are names to add or faults to fix, found before users report them.

---

## 9. For developers

**Stack:** Python + FastAPI (backend; keeps the Azure keys on the server) · React 18 + Vite 5 (frontend) · PostgreSQL (psycopg) · PyMuPDF, Pillow, NumPy.

During development, Vite forwards `/api` requests to the backend at 127.0.0.1:8000. Interactive API docs: http://127.0.0.1:8000/docs.

### API

| Method | Path | Description |
| ------ | ---- | ----------- |
| GET | `/api/health` | Status, and whether Azure, Document Intelligence and the database are ready |
| GET | `/api/languages` | Supported languages |
| POST | `/api/translate` | Form fields `file`, `target_language`, `source_language` (optional). Returns the translated file; headers `X-Translation-Id`, `X-Translation-Notice` |
| GET | `/api/history` | This browser's history |
| GET | `/api/history/{id}/download?file=translated\|original` | Download again |
| DELETE | `/api/history/{id}` · `/api/history` | Remove one / all (usage records are kept) |
| GET | `/api/usage?month=YYYY-MM&tz_offset=330` | This browser's usage for a month |
| POST | `/api/feedback` | Form fields `message`, `page` (optional), `screenshot` (optional PNG/JPEG, ≤ 5 MB) |

Every request carries an `X-Client-Id` header (a random id kept in the browser's localStorage), which is used for history.

### Project structure

```
requirements.txt                 Python packages
backend/
  run.py                         starts the server
  scripts/check_pdf.py           checks PDFs' layout for free (no Azure call)
  scripts/terms.py               names/lines to keep, and what translations left untranslated
  glossary.txt                   names that must not be translated
  keep_as_is.txt                 logos and taglines left exactly as they are
  .env.example                   settings template (copy to .env)
  app/
    main.py                      app start-up, routes, cleanup of old files
    config/settings.py           reads .env
    database/db.py               PostgreSQL tables, report views, prices
    routes/                      API endpoints: translate, languages, history, usage, feedback
    services/
      errors.py                  error type shared by all services
      job.py                     the running translation: cancelled or not, and what Azure billed
      limits.py                  limits on how much may be translated
      azure/                     calls to Azure
        azure_docintel_ocr.py    Document Intelligence (OCR)
        azure_http.py            Azure requests, tried again when Azure is busy
        azure_text_translator.py Text Translation (PDF text, pictures, scanned pages)
        azure_translator.py      Document Translation
        language_service.py      languages Azure supports
        ocr.py                   OCR entry point
        ocr_types.py             the text line OCR returns
      pdf/                       PDF translation
        layout_check.py          free PDF layout check with stand-in translations (scripts/check_pdf.py)
        pdf_converter.py         PDF checks, hidden-text removal, scanned pages, split/join
        pdf_inplace.py           translates PDF text in place, keeping the layout
        pdf_text_fix.py          re-reads unreadable Hindi PDF lines with OCR
        scanned_pdf.py           translates scanned PDF pages
      pictures/                  text inside pictures
        embedded_pictures.py     text inside pictures in Word/PowerPoint/Excel files and PDFs
        image_translator.py      translates pictures
      text/                      names to keep, repairs, untranslated text
        glossary.py              names kept untranslated (from backend/glossary.txt)
        keep_as_is.py            logos and taglines left untouched (from backend/keep_as_is.txt)
        leftover_english.py      second pass: English Azure left untranslated, in every format
        quality_check.py         checks every finished translation for text left untranslated
        term_store.py            names/lines to keep: text files + database table, re-read every minute
        text_repair.py           applies Devanagari repairs inside Word/PowerPoint files
      records/                   what is saved
        audit_service.py         audit log
        feedback_service.py      feedback storage
        file_store.py            saved files
        history_service.py       history records
        my_usage_service.py      numbers for the Usage page
        usage_service.py         cost estimate
    utils/                       file checks, Devanagari repair rules, page/character counts,
                                 browser id, locks
frontend/src/
  App.jsx                        layout and page switching
  components/<Name>/             Header, Sidebar, MenuToggle, FileUploader, LanguageSelector,
                                 TranslateButton, ProgressStatus, DownloadResult, HistoryItem,
                                 Footer, FeedbackDialog (each: <Name>.jsx + <Name>.css)
  pages/                         TranslatePage, HistoryPage, UsagePage, HelpPage
  hooks/                         useTranslation (translate flow), useHistory
  services/api.js                calls to the backend
  services/clientId.js           browser id
  utils/formatters.js            size, date and language-name helpers
  assets/, styles/               logo, global styles
```

### Tests

Tests for the PDF and picture translators (tables, lines stored in pieces, two-column pages, text standing on end, headings between rules, centred title pages, crowded pages, borders in pictures), for the second pass on English left untranslated, for text inside pictures in every format, and for the check of every translation. They build their own test files and never call Azure:

```bash
cd backend
pip install pytest
python -m pytest tests
```

Run them after any change to `pdf_inplace.py` or `image_translator.py`. When a document comes out wrong, add a test that rebuilds its layout, so the fix stays fixed.

Every PDF in `backend/tests/samples/` is also checked on each run (no overlapping text, no passage left out, no original words left behind). To check any PDF by hand, free of charge (stand-in translations, no Azure call):

```bash
python scripts/check_pdf.py "C:/path/to/file-or-folder"
```

It writes `<name>.check.pdf` beside each file with every problem outlined in red.

### Cost calculation (`usage_service.py`)
- Documents: characters × Document Translation price.
- PDFs, pictures and scanned pages: characters × Text Translation price + OCR calls × Read price.
- What Azure accepted is counted as it happens (`job.py`), so second passes, and translations that failed or were cancelled half way, are included.

Prices live in the database's `settings` table. If you edit them there, your edits are kept when the app restarts.
