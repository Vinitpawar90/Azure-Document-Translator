import './MenuToggle.css';

function MenuToggle({ open, onToggle, onHover }) {
  return (
    <button
      type="button"
      className="menu-toggle"
      onClick={onToggle}
      onPointerEnter={(e) => e.pointerType === 'mouse' && onHover?.()}
      aria-label={open ? 'Close menu' : 'Open menu'}
      aria-expanded={open}
      aria-controls="app-sidebar"
      title={open ? 'Close menu' : 'Open menu'}
    >
      <svg className="menu-toggle__icon" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 6h18M3 12h18M3 18h18" />
      </svg>
    </button>
  );
}

export default MenuToggle;
