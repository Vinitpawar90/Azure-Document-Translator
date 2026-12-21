import FileUploader from '../../components/FileUploader/FileUploader.jsx';
import LanguageSelector from '../../components/LanguageSelector/LanguageSelector.jsx';
import TranslateButton from '../../components/TranslateButton/TranslateButton.jsx';
import ProgressStatus from '../../components/ProgressStatus/ProgressStatus.jsx';
import DownloadResult from '../../components/DownloadResult/DownloadResult.jsx';
import TranslatingOverlay from '../../components/TranslatingOverlay/TranslatingOverlay.jsx';
import './TranslatePage.css';

function TranslatePage({ translation: t }) {
  const isLoading = t.status === 'loading';

  return (
    <div className="translate-view">
      <header className="hero">
        <p className="hero__eyebrow"></p>
        <h1 className="hero__title">Translate any document, keep its layout</h1>
        <p className="hero__lead">

        </p>
        <ul className="hero__chips">
          <li className="hero__chip">Layout and fonts kept</li>
          <li className="hero__chip">12 Indian languages</li>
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
