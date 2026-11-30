import './TranslateButton.css';

function TranslateButton({ onClick, disabled, loading }) {
  return (
    <button type="button" className="translate-button" onClick={onClick} disabled={disabled}>
      {loading && <span className="translate-button__spinner" aria-hidden="true" />}
      {loading ? 'Translating…' : 'Translate document'}
    </button>
  );
}

export default TranslateButton;
