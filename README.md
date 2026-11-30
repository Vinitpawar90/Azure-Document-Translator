# Azure Document Translator

Upload a document, choose a language, and download it translated, with the original layout kept.
It uses the **Azure AI Translator synchronous Document Translation API**, so you need only an API key, a region and an endpoint. No Blob Storage is required.

- **Backend:** Python + FastAPI (keeps your Azure key on the server)
- **Frontend:** React + Vite (one folder per component, each with its own CSS)

Supported files (up to 10 MB). Every file comes back in the same format it was uploaded in:

- Documents: `.docx .pdf .pptx .xlsx .txt .html .md .csv .tsv`
- Images: `.jpg .jpeg .png .bmp .tif .tiff .webp`

**How PDFs work:** Azure's synchronous Document Translation rejects PDF
("The format parameter is not valid"), so the backend converts PDF → DOCX with
[pdf2docx](https://github.com/ArtifexSoftware/pdf2docx), translates the DOCX with Azure, then turns
it back into a PDF with **Microsoft Word** (needs Windows + Word on the server, via `pywin32`).
If Word is not available, the translated DOCX is returned instead.
**Scanned PDFs** (pages that are pictures with no text, including "searchable" scans whose text
layer is invisible) are translated like images: each page is read by Azure AI Document Intelligence,
the lines are translated, and the translation is drawn over the original lines. A PDF with both kinds
of page is split into runs, each translated its own way, and joined back in order. Up to 50 scanned
pages per file; cost ≈ ₹0.14 per page for OCR plus text translation. The user sees a note asking them
to check the result.
Before translating, the backend also:
- removes text that is invisible in the PDF (e.g. a copy of the text hidden under a photo),
  which the Word conversion would otherwise bring to the front;
- repairs Hindi/Devanagari text stored with a broken font map (doubled vowel signs and stray
  symbols such as "पॉलि6सी" for "पॉलिसी", common in brochures from design tools). The user sees
  a note when this happens;
- re-reads lines whose letters are stored as unrelated symbols (decorative fonts, e.g. "Ëलस" for
  "प्लस") with Azure AI Document Intelligence (OCR), one call per affected page (≈ ₹0.14), and puts the correct
  text into the Word file before translation. Skipped if Document Intelligence is not configured;
- corrects mirrored pictures, which pdf2docx would otherwise turn upside down.

**How images work:** **Azure AI Document Intelligence** (Read model) finds each line of text and its position.
Azure Translator translates the lines, and the backend covers each original line with its
background colour and draws the translation in the same place (matching text colour, sized to fit)
using PyMuPDF, which renders Hindi, Marathi, Tamil, Arabic, Chinese, etc. correctly.
The result is saved in the original image format. Bold and decorative fonts become plain text.

Not supported: OpenDocument (`.odt .ods .odp`).

## 1. Azure setup

1. Create a **Translator** resource in the Azure Portal. Document Translation needs the **S1** tier or higher; the free F0 tier does not support it.
2. Open **Keys and Endpoint** and copy:
   - **Key 1**
   - **Location/Region** (e.g. `centralindia`)
   - The **Document Translation** endpoint: `https://<resource-name>.cognitiveservices.azure.com`
3. **For images (and unreadable PDF lines):** create a **Document Intelligence** resource (Central India)
   and copy its **Key** and **Endpoint** into `AZURE_DOCINTEL_KEY` and `AZURE_DOCINTEL_ENDPOINT`.
   Use the **S0** tier for real use (the free F0 tier is small: about 500 pages a month, 4 MB per file).
   Documents work without it.

## 2. Backend

```bash
cd backend
copy .env.example .env        # then edit .env with your key, region and endpoint
python -m venv venv
venv\Scripts\activate         # macOS/Linux: source venv/bin/activate
pip install -r ../requirements.txt
python run.py
```

The API runs at http://127.0.0.1:8000. Docs are at http://127.0.0.1:8000/docs.

| Method | Path              | Description                                              |
| ------ | ----------------- | -------------------------------------------------------- |
| GET    | `/api/health`     | Status and whether Azure is configured                   |
| GET    | `/api/languages`  | Supported languages                                      |
| POST   | `/api/translate`  | Form fields: `file`, `target_language`, `source_language` (optional) |

## 3. Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite forwards `/api` requests to the backend.

## Project structure

```
backend/app/
  config/settings.py          .env loading
  database/db.py              SQLite tables and connection
  routes/                     API endpoints (translate, languages, history)
  services/                   Azure calls, history, usage & cost, audit log, file storage
  utils/file_validator.py     file type and size checks
  models/schemas.py           response models
frontend/src/
  components/<Name>/          reusable pieces: <Name>.jsx + <Name>.css
                              (Header, Sidebar, FileUploader, LanguageSelector, TranslateButton,
                               ProgressStatus, DownloadResult, HistoryItem, Footer)
  pages/<Name>/               sidebar pages: TranslatePage, HistoryPage, HelpPage
  hooks/useTranslation.js     translate-flow state
  hooks/useHistory.js         history state
  services/api.js             backend calls
  services/clientId.js        anonymous browser id sent with every request
  utils/formatters.js         size, date and language-name helpers
  assets/                     logo
  styles/                     global styles and CSS variables
```

## Database: history, usage & cost, audit log

A **SQLite** database (one file, no install) is created automatically on first start:
`D:\translator-data\app.db` (or `backend/data/app.db` if there is no D: drive; change with `DATA_DIR`).

| Table | What it holds |
| ----- | ------------- |
| `translations` | Every attempt (success or failed): file name, type, size, languages, pages, characters, images, **estimated cost in ₹**, time taken, error, paths of the saved files |
| `audit_log` | Translate, failed translate, download, delete, clear, exports: time, browser id, IP, details. **No document content.** Read-only (database triggers block edits and deletes) |
| `feedback` | Messages sent with **Send feedback** (text, screen it was sent from, browser id, IP); the optional screenshot is saved in `D:\translator-data\files\feedback\`. View: `report_feedback` |
| `settings` | Prices used for the cost estimate (Azure list prices, Central India, INR, excl. GST) |

- Original and translated files are saved in `D:\translator-data\files\<id>\` and deleted after
  `FILE_RETENTION_DAYS` (default 30). The record and its usage numbers are kept.
- **Usage, cost and the audit log are not in the UI or the API.** They are only in the database,
  so only people who can open the `translator-data` folder can see them. Ready-made reports:
  `report_usage_daily`, `report_usage_monthly`, `report_usage_by_language`,
  `report_usage_by_file_type`, `report_translations`, `report_audit_log`, `report_feedback` (times in IST).
- **No logins yet:** each browser sends a random id (`X-Client-Id`), so people see only their own
  history (without cost figures).
- Cost is an estimate: documents = characters × Document Translation price; images = 1 OCR call +
  characters × Text Translation price.
- Back up by copying the `translator-data` folder while the backend is stopped.

| Method | Path | Description |
| ------ | ---- | ----------- |
| GET    | `/api/history` | This browser's history |
| GET    | `/api/history/{id}/download?file=translated\|original` | Download again |
| DELETE | `/api/history/{id}`, `/api/history` | Remove one / all (usage is kept) |
