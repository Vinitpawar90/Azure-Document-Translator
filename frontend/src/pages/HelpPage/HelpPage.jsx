import './HelpPage.css';

const FORMATS = [
  { ext: 'DOCX', name: 'Word' },
  { ext: 'PDF', name: 'PDF' },
  { ext: 'PPTX', name: 'PowerPoint' },
  { ext: 'XLSX', name: 'Excel' },
  { ext: 'TXT', name: 'Plain text' },
  { ext: 'HTML', name: 'Web page' },
  { ext: 'MD', name: 'Markdown' },
  { ext: 'CSV / TSV', name: 'Tables' },
  { ext: 'JPG / PNG', name: 'Image' },
  { ext: 'BMP / TIFF / WEBP', name: 'Image' },
];

const STEPS = [
  'Click "New translation" and upload or drag in a document or image.',
  'Leave "From" as "Detect automatically", or pick the source language.',
  'Choose the language to translate into and click "Translate document".',
  'Download the translated file. It is also saved under History.',
];

function HelpPage() {
  return (
    <section className="help-page">
      <h2 className="help-page__title">Help</h2>

      <div className="help-page__section">
        <h3 className="help-page__heading">How to translate</h3>
        <ol className="help-page__steps">
          {STEPS.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </div>

      <div className="help-page__section">
        <h3 className="help-page__heading">Supported files</h3>
        <ul className="help-page__formats">
          {FORMATS.map((format) => (
            <li key={format.ext} className="help-page__format">
              <span className="help-page__ext">{format.ext}</span>
              <span className="help-page__format-name">{format.name}</span>
            </li>
          ))}
        </ul>
        <p className="help-page__note">Maximum file size: 10 MB.</p>
      </div>

      <div className="help-page__section">
        <h3 className="help-page__heading">Good to know</h3>
        <ul className="help-page__tips">
          <li>The translated file keeps the same format and layout as the original.</li>
          <li>
            PDFs take a little longer (about 10–15 seconds). Text, tables and pictures are kept,
            but complex layouts may shift slightly.
          </li>
          <li>
            Images come back as the same kind of image. The text in the picture is replaced with
            the translation, in a matching colour and size. Bold and special fonts become plain
            text.
          </li>
          <li>
            Scanned PDFs (pages that are only pictures) are translated too: the text is read from
            the page and the translation is drawn in its place. Please check names and numbers.
          </li>
          <li>OpenDocument files (ODT, ODS, ODP): save them as DOCX, XLSX or PPTX first.</li>
          <li>
            History is saved on the server for this browser. Files can be downloaded again for 30
            days; after that only the record is kept. Another browser or computer has its own
            history.
          </li>
        </ul>
      </div>
    </section>
  );
}

export default HelpPage;
