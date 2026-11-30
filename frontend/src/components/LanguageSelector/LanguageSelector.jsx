import './LanguageSelector.css';

function LanguageSelector({
  languages,
  sourceLang,
  targetLang,
  onSourceChange,
  onTargetChange,
  onSwap,
  disabled,
}) {
  const options = languages.map((lang) => (
    <option key={lang.code} value={lang.code}>
      {lang.name}
      {lang.native_name && lang.native_name !== lang.name ? ` (${lang.native_name})` : ''}
    </option>
  ));

  return (
    <div className="language-selector">
      <label className="language-selector__field">
        <span className="language-selector__label">From</span>
        <select
          className="language-selector__select"
          value={sourceLang}
          onChange={(e) => onSourceChange(e.target.value)}
          disabled={disabled}
        >
          <option value="auto">Detect automatically</option>
          {options}
        </select>
      </label>

      <button
        type="button"
        className="language-selector__swap"
        onClick={onSwap}
        disabled={disabled || sourceLang === 'auto'}
        title={sourceLang === 'auto' ? 'Pick a source language to swap' : 'Swap languages'}
        aria-label="Swap languages"
      >
        ⇄
      </button>

      <label className="language-selector__field">
        <span className="language-selector__label">To</span>
        <select
          className="language-selector__select"
          value={targetLang}
          onChange={(e) => onTargetChange(e.target.value)}
          disabled={disabled}
        >
          {options}
        </select>
      </label>
    </div>
  );
}

export default LanguageSelector;
