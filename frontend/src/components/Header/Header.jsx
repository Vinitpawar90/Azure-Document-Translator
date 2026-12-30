import MenuToggle from '../MenuToggle/MenuToggle.jsx';
import logo from '../../assets/drag-n-fly-logo.png';
import logoIcon from '../../assets/drag-n-fly-icon.png';
import bajajLogo from '../../assets/bajaj-life-logo.webp';
import './Header.css';

function Header({ menuOpen, onMenuToggle, showMenuToggle, onHelp, helpActive }) {
  return (
    <header className="header">
      <div className="header__inner">
        {/* desktop: the menu button is at the top of the sidebar; mobile: the sidebar is hidden, so it is here */}
        {showMenuToggle && <MenuToggle open={menuOpen} onToggle={onMenuToggle} />}
        {/* sidebar open: full logo with the name; closed: the badge only */}
        <div className="header__brand">
          <img
            className={`header__logo${menuOpen ? '' : ' header__logo--icon'}`}
            src={logoIcon}
            alt="Drag-N-Fly Studio"
          />
          {menuOpen && (
            <span className="header__name" style={{ backgroundImage: `url(${logo})` }} aria-hidden="true" />
          )}
        </div>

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

          <img className="header__partner-logo" src={bajajLogo} alt="Bajaj Life" />
        </div>
      </div>
    </header>
  );
}

export default Header;
