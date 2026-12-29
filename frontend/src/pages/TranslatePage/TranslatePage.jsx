import FileUploader from '../../components/FileUploader/FileUploader.jsx';
import LanguageSelector from '../../components/LanguageSelector/LanguageSelector.jsx';
import TranslateButton from '../../components/TranslateButton/TranslateButton.jsx';
import ProgressStatus from '../../components/ProgressStatus/ProgressStatus.jsx';
import DownloadResult from '../../components/DownloadResult/DownloadResult.jsx';
import TranslatingOverlay from '../../components/TranslatingOverlay/TranslatingOverlay.jsx';
import './TranslatePage.css';

function TranslatePage({ translation: t }) {
  const isLoading = t.status === 'loading';
  const indianLanguages = t.languages.filter((lang) => lang.code !== 'en').length;

  return (
    <div className="translate-view">
      <header className="hero">
        <h1 className="hero__title">Translate any document, keep its layout</h1>
        <ul className="hero__chips">
          <li className="hero__chip">Layout and fonts kept</li>
          <li className="hero__chip">{indianLanguages ? `${indianLanguages} Indian languages` : 'Indian languages'}</li>
          <li className="hero__chip">Scanned PDFs and photos</li>
        </ul>
      </header>

      <section className="translate-page">
        <div className="translate-page__heading">
          <h2 className="translate-page__title">Translate a document</h2>
          <p className="translate-page__subtitle">
            Upload a file, pick a language, and download it translated with its layout kept.
          </p>
        </div>

        <FileUploader file={t.file} onFileSelect={t.selectFile} disabled={isLoading} />

        <LanguageSelector
          languages={t.languages}
          sourceLang={t.sourceLang}
          targetLang={t.targetLang}
          onSourceChange={t.setSourceLang}
          onTargetChange={t.setTargetLang}
          onSwap={t.swapLanguages}
          disabled={isLoading}
        />

        <TranslateButton
          onClick={t.translate}
          disabled={!t.file || !t.targetLang || isLoading}
          loading={isLoading}
        />

        <ProgressStatus status={t.status} error={t.error} />

        {t.result && <DownloadResult result={t.result} onReset={t.reset} />}

        {isLoading && (
          <TranslatingOverlay targetLang={t.targetLang} languages={t.languages} onCancel={t.cancel} />
        )}
      </section>
    </div>
  );
}

export default TranslatePage;
