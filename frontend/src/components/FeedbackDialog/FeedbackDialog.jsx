import { useEffect, useRef, useState } from 'react';
import { sendFeedback } from '../../services/api.js';
import './FeedbackDialog.css';

const MAX_CHARS = 5000;
const MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024;

/** Take a picture of the app page (without this dialog) and return it as an image Blob. */
async function capturePage() {
  const { default: html2canvas } = await import('html2canvas');
  const canvas = await html2canvas(document.body, {
    scale: Math.min(window.devicePixelRatio || 1, 1.5),
    logging: false,
    useCORS: true,
    ignoreElements: (element) => element.classList?.contains('feedback-dialog__overlay'),
  });
  const toBlob = (type, quality) => new Promise((resolve) => canvas.toBlob(resolve, type, quality));
  const png = await toBlob('image/png');
  if (png && png.size <= MAX_SCREENSHOT_BYTES) return png;
  return toBlob('image/jpeg', 0.8); // very large pages: smaller JPEG instead
}

function FeedbackDialog({ open, page, translationId, onClose }) {
  const [message, setMessage] = useState('');
  const [screenshot, setScreenshot] = useState(null); // { blob, url }
  const [status, setStatus] = useState('idle'); // idle | capturing | sending | sent
  const [error, setError] = useState('');
  const textRef = useRef(null);

  // Fresh form each time it opens; focus the text box
  useEffect(() => {
    if (!open) return undefined;
    setMessage('');
    setScreenshot(null);
    setStatus('idle');
    setError('');
    const timer = setTimeout(() => textRef.current?.focus(), 0);
    return () => clearTimeout(timer);
  }, [open]);

  // Free the preview image URL
  useEffect(() => () => screenshot && URL.revokeObjectURL(screenshot.url), [screenshot]);

  // Escape closes (not while sending)
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === 'Escape' && status !== 'sending' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, status, onClose]);

  // Close a moment after the thank-you message
  useEffect(() => {
    if (status !== 'sent') return undefined;
    const timer = setTimeout(onClose, 1600);
    return () => clearTimeout(timer);
  }, [status, onClose]);

  if (!open) return null;

  const busy = status === 'capturing' || status === 'sending';
  const canSend = message.trim().length > 0 && !busy && status !== 'sent';

  const handleCapture = async () => {
    setError('');
    setStatus('capturing');
    try {
      const blob = await capturePage();
      if (!blob) throw new Error('empty');
      setScreenshot({ blob, url: URL.createObjectURL(blob) });
    } catch {
      setError('Could not capture a screenshot. You can still send your feedback.');
    } finally {
      setStatus('idle');
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!canSend) return;
    setError('');
    setStatus('sending');
    try {
      await sendFeedback(message.trim(), page, screenshot?.blob, translationId);
      setStatus('sent');
    } catch (err) {
      setError(err.message);
      setStatus('idle');
    }
  };

  return (
    <div className="feedback-dialog__overlay" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <form
        className="feedback-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="feedback-title"
        onSubmit={handleSubmit}
      >
        <div className="feedback-dialog__header">
          <h2 id="feedback-title" className="feedback-dialog__title">Send feedback</h2>
          <button
            type="button"
            className="feedback-dialog__close"
            onClick={onClose}
            disabled={status === 'sending'}
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {status === 'sent' ? (
          <p className="feedback-dialog__thanks" role="status">
            <span aria-hidden="true">✓</span> Thank you! Your feedback has been sent.
          </p>
        ) : (
          <>
            <label className="feedback-dialog__label" htmlFor="feedback-message">
              Describe your feedback (required)
            </label>
            <textarea
              id="feedback-message"
              ref={textRef}
              className="feedback-dialog__text"
              placeholder="Tell us what prompted this feedback..."
              value={message}
              maxLength={MAX_CHARS}
              onChange={(e) => setMessage(e.target.value)}
              required
              rows={5}
            />
            <p className="feedback-dialog__hint">
              Please don’t include any sensitive information
              <span
                className="feedback-dialog__help"
                tabIndex={0}
                role="img"
                aria-label="Sensitive information includes passwords, Aadhaar or PAN numbers, bank or card details, and customers' personal data."
                title="Sensitive information includes passwords, Aadhaar or PAN numbers, bank or card details, and customers' personal data."
              >
                ?
              </span>
            </p>

            {translationId && (
              <p className="feedback-dialog__shot-text">
                Your feedback will be linked to the translation on screen, so we can look at its files.
              </p>
            )}

            <p className="feedback-dialog__shot-text">A screenshot will help us better understand your feedback.</p>

            {screenshot ? (
              <div className="feedback-dialog__preview">
                <img src={screenshot.url} alt="Screenshot that will be sent with your feedback" />
                <button type="button" className="feedback-dialog__remove" onClick={() => setScreenshot(null)}>
                  Remove screenshot
                </button>
              </div>
            ) : (
              <button type="button" className="feedback-dialog__capture" onClick={handleCapture} disabled={busy}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path
                    fill="currentColor"
                    d="M20 3H4a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h5v2H7v2h10v-2h-2v-2h5a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2Zm0 13H4V5h16v11Z"
                  />
                </svg>
                {status === 'capturing' ? 'Capturing…' : 'Capture screenshot'}
              </button>
            )}

            {error && <p className="feedback-dialog__error" role="alert">{error}</p>}

            <div className="feedback-dialog__actions">
              <button type="button" className="feedback-dialog__cancel" onClick={onClose} disabled={status === 'sending'}>
                Cancel
              </button>
              <button type="submit" className="feedback-dialog__send" disabled={!canSend}>
                {status === 'sending' ? 'Sending…' : 'Send'}
              </button>
            </div>
          </>
        )}
      </form>
    </div>
  );
}

export default FeedbackDialog;
