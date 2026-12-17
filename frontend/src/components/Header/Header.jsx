import MenuToggle from '../MenuToggle/MenuToggle.jsx';
import logo from '../../assets/bajaj-life-logo.webp';
import './Header.css';

function Header({ menuOpen, onMenuToggle, onHelp, helpActive }) {
  return (
    <header className="header">
      <div className="header__inner">
        <MenuToggle open={menuOpen} onToggle={onMenuToggle} />
        <img className="header__logo" src={logo} alt="Bajaj Life" />

        <div className="header__actions">
          <button
            type="button"
            className={`header__icon-btn${helpActive ? ' header__icon-btn--active' : ''}`}
            onClick={onHelp}
            aria-label="Help"
            aria-current={helpActive ? 'page' : undefined}
            title="Help"
          >
            <svg className="header__icon" viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="12" r="9.5" />
              <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6" />
              <circle className="header__icon-dot" cx="12" cy="17" r="0.6" />
            </svg>
          </button>

          <button
            type="button"
            className="header__icon-btn"
            aria-label="Notifications (new)"
            title="Notifications"
          >
            <svg className="header__icon" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15z" />
              <path d="M10 20.5a2 2 0 0 0 4 0" />
            </svg>
            <span className="header__badge" />
          </button>
        </div>
      </div>
    </header>
  );
}

export default Header;
