import './ProgressStatus.css';

function ProgressStatus({ status, error }) {
  if (status === 'loading') {
    return (
      <div className="progress-status progress-status--loading" role="status">
        <div className="progress-status__bar">
          <div className="progress-status__bar-fill" />
        </div>
        <p>Translating with Azure… large documents can take a minute.</p>
      </div>
    );
  }

  if (status === 'error' && error) {
    return (
      <div className="progress-status progress-status--error" role="alert">
        <strong>Translation failed.</strong> {error}
      </div>
    );
  }

  return null;
}

export default ProgressStatus;
