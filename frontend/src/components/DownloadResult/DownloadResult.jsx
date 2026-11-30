import './DownloadResult.css';

function DownloadResult({ result, onReset }) {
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
        <a className="download-result__download" href={result.url} download={result.filename}>
          Download
        </a>
        <button type="button" className="download-result__reset" onClick={onReset}>
          Translate another
        </button>
      </div>
    </div>
  );
}

export default DownloadResult;
