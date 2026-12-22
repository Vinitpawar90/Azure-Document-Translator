import { useEffect, useRef, useState } from 'react';
import './DocumentViewer.css';

// How each type is shown. Browsers cannot show PowerPoint or Excel files: their slides and sheets
// are drawn by the app itself (utils/pptxRender, utils/xlsxRender), as a close preview.
const KINDS = {
  pdf: 'pdf',
  png: 'image', jpg: 'image', jpeg: 'image', bmp: 'image', gif: 'image', webp: 'image', tif: 'image', tiff: 'image',
  txt: 'text', md: 'text', csv: 'text', tsv: 'text',
  html: 'html', htm: 'html',
  docx: 'word',
  pptx: 'slides',
  xlsx: 'sheets',
};

// a note under the name for previews the app draws itself
const APPROXIMATE = {
  slides: 'Preview: fonts and effects may differ from PowerPoint',
  sheets: 'Preview: values only, without Excel formatting',
};

const extension = (filename = '') => filename.split('.').pop().toLowerCase();

/** The viewer for this file name, or null when it can only be downloaded. */
export const viewerKind = (filename) => KINDS[extension(filename)] || null;

/** One document, shown as well as the browser can. */
function DocumentPane({ url, filename, label, downloadable = false }) {
  const kind = viewerKind(filename);
  const wordRef = useRef(null);
  const drawnRef = useRef(null); // slides or sheets drawn by the app
  const [text, setText] = useState('');
  const [frameUrl, setFrameUrl] = useState('');
  const [error, setError] = useState(kind ? '' : 'There is no preview for this type of file. Close this window and use Download to open it.');
  const [loading, setLoading] = useState(Boolean(kind) && kind !== 'image');

  useEffect(() => {
    if (!kind || kind === 'image') return undefined;
    let cancelled = false;
    let ownUrl = '';
    let release = null; // frees the pictures of drawn slides
    const load = async () => {
      try {
        const blob = await (await fetch(url)).blob();
        if (kind === 'pdf') {
          // the PDF viewer needs the right type, whatever the server sent
          ownUrl = URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }));
          if (!cancelled) setFrameUrl(ownUrl);
        } else if (kind === 'text' || kind === 'html') {
          const content = await blob.text();
          if (!cancelled) setText(content);
        } else if (kind === 'word') {
          const { renderAsync } = await import('docx-preview'); // loaded only when a Word file is viewed
          if (!cancelled && wordRef.current) {
            wordRef.current.innerHTML = '';
            await renderAsync(blob, wordRef.current, null, { inWrapper: true });
          }
        } else if (kind === 'slides' || kind === 'sheets') {
          // loaded only when such a file is viewed
          const draw = kind === 'slides'
            ? (await import('../../utils/pptxRender.js')).renderPptx
            : (await import('../../utils/xlsxRender.js')).renderXlsx;
          if (!cancelled && drawnRef.current) release = await draw(blob, drawnRef.current);
        }
      } catch {
        if (!cancelled) setError('This file could not be shown. Close this window and use Download to open it.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    load();
    return () => {
      cancelled = true;
      if (ownUrl) URL.revokeObjectURL(ownUrl);
      if (typeof release === 'function') release();
    };
  }, [url, kind]);

  return (
    <section className="viewer__pane" aria-label={`${label}: ${filename}`}>
      <header className="viewer__pane-header">
        <span className="viewer__pane-label">{label}</span>
        <span className="viewer__pane-name" title={filename}>{filename}</span>
        {APPROXIMATE[kind] && <span className="viewer__pane-note">{APPROXIMATE[kind]}</span>}
        {downloadable && (
          <a className="viewer__pane-download" href={url} download={filename}>Download</a>
        )}
      </header>

      <div className="viewer__pane-body">
        {loading && <p className="viewer__status">Loading preview…</p>}
        {error && <p className="viewer__status">{error}</p>}

        {!error && kind === 'pdf' && frameUrl && <iframe className="viewer__frame" src={`${frameUrl}#toolbar=0`} title={filename} />}
        {!error && kind === 'image' && (
          <img className="viewer__image" src={url} alt={filename} onError={() => setError('This picture could not be shown.')} />
        )}
        {!error && kind === 'text' && !loading && <pre className="viewer__text">{text}</pre>}
        {!error && kind === 'html' && !loading && (
          // sandboxed: the page is shown, but none of its scripts or forms can run
          <iframe className="viewer__frame viewer__frame--page" sandbox="" srcDoc={text} title={filename} />
        )}
        {kind === 'word' && <div className="viewer__word" ref={wordRef} />}
        {kind === 'slides' && <div className="viewer__slides" ref={drawnRef} />}
        {kind === 'sheets' && <div className="viewer__sheets" ref={drawnRef} />}
      </div>
    </section>
  );
}

/**
 * documents: [{ url, filename, label, downloadable }], shown side by side (stacked on narrow screens).
 * Closes with Escape, the ✕ button or a click outside.
 */
function DocumentViewer({ documents, onClose }) {
  useEffect(() => {
    const onKey = (event) => event.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden'; // the page behind does not scroll
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  return (
    <div className="viewer" role="dialog" aria-modal="true" aria-label="Document preview" onClick={onClose}>
      <div className="viewer__panel" onClick={(event) => event.stopPropagation()}>
        <header className="viewer__header">
          <span className="viewer__title">{documents.length > 1 ? 'Original and translation' : 'Preview'}</span>
          <button type="button" className="viewer__close" onClick={onClose} aria-label="Close preview">✕</button>
        </header>
        <div className={`viewer__panes viewer__panes--${documents.length}`}>
          {documents.map((doc) => <DocumentPane key={doc.url} {...doc} />)}
        </div>
      </div>
    </div>
  );
}

export default DocumentViewer;
