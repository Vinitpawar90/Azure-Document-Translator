import { useState } from 'react';
import DocumentViewer, { viewerKind } from '../DocumentViewer/DocumentViewer.jsx';
import './DownloadResult.css';

function DownloadResult({ result, onReset }) {
  const canView = Boolean(viewerKind(result.filename) || viewerKind(result.original.filename));
  // opens by itself when a translation finishes (this panel appears anew for each result)
  const [viewing, setViewing] = useState(canView);

  const documents = [
    { url: result.original.url, filename: result.original.filename, label: 'Original' },
    { url: result.url, filename: result.filename, label: 'Translated', downloadable: true },
  ];

  return (
    <div className="download-result">
      <div className="download-result__message">
        <span className="download-result__check" aria-hidden="true">✓</span>
        <div>
          <p className="download-result__title">Translation complete</p>
          <p className="download-result__filename">{result.filename}</p>
        </div>
      </div>

      {result.notice && (
        <p className="download-result__notice" role="note">
          <span aria-hidden="true">ℹ️</span> {result.notice}
        </p>
      )}

      <div className="download-result__actions">
        {canView && (
          <button type="button" className="download-result__view" onClick={() => setViewing(true)}>
            View
          </button>
        )}
        <a className="download-result__download" href={result.url} download={result.filename}>
          Download
        </a>
        <button type="button" className="download-result__reset" onClick={onReset}>
          Translate another
        </button>
      </div>

      {viewing && <DocumentViewer documents={documents} onClose={() => setViewing(false)} />}
    </div>
  );
}

export default DownloadResult;
