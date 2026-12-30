import { useRef, useState } from 'react';
import { formatSize } from '../../utils/formatters.js';
import './FileUploader.css';

const DOCUMENT_TYPES = '.docx,.pdf,.pptx,.xlsx,.txt,.html,.htm,.md,.csv,.tsv';
const IMAGE_TYPES = '.jpg,.jpeg,.png,.bmp,.tif,.tiff,.webp';
const ACCEPTED = `${DOCUMENT_TYPES},${IMAGE_TYPES}`;

function isImage(file) {
  return /\.(jpe?g|png|bmp|tiff?|webp)$/i.test(file.name);
}

function FileUploader({ file, onFileSelect, disabled }) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);

  const openPicker = () => {
    if (!disabled) inputRef.current?.click();
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    const dropped = event.dataTransfer.files?.[0];
    if (dropped) onFileSelect(dropped);
  };

  const handleChange = (event) => {
    const selected = event.target.files?.[0];
    if (selected) onFileSelect(selected);
    event.target.value = ''; // allow re-selecting the same file
  };

  if (file) {
    return (
      <div className="file-uploader__selected">
        <span className="file-uploader__icon" aria-hidden="true">{isImage(file) ? '🖼️' : '📄'}</span>
        <div className="file-uploader__info">
          <span className="file-uploader__name">{file.name}</span>
          <span className="file-uploader__size">{formatSize(file.size)}</span>
        </div>
        <button
          type="button"
          className="file-uploader__remove"
          onClick={() => onFileSelect(null)}
          disabled={disabled}
          aria-label="Remove file"
        >
          ✕
        </button>
      </div>
    );
  }

  return (
    <div
      className={`file-uploader__dropzone${isDragging ? ' file-uploader__dropzone--active' : ''}`}
      role="button"
      tabIndex={0}
      onClick={openPicker}
      onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && openPicker()}
      onDragOver={(e) => {
        e.preventDefault();
        setIsDragging(true);
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={handleDrop}
    >
      <span className="file-uploader__dropzone-icon" aria-hidden="true">⬆</span>
      <p className="file-uploader__dropzone-text">
        {isDragging ? (
          <strong>Drop it here to upload</strong>
        ) : (
          <>
            <strong>Drag &amp; drop</strong> your document here, or <u>browse</u>
          </>
        )}
      </p>
      <p className="file-uploader__hint">
        Documents: DOCX, PDF, PPTX, XLSX, TXT, HTML, MD, CSV, TSV
        <br />
        Images: JPG, PNG, BMP, TIFF, WEBP · up to 10 MB
      </p>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED}
        onChange={handleChange}
        hidden
      />
    </div>
  );
}

export default FileUploader;
