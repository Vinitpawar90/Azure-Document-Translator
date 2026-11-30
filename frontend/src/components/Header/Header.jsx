import MenuToggle from '../MenuToggle/MenuToggle.jsx';
import logo from '../../assets/bajaj-life-logo.webp';
import './Header.css';

function Header({ menuOpen, onMenuToggle }) {
  return (
    <header className="header">
      <div className="header__inner">
        <MenuToggle open={menuOpen} onToggle={onMenuToggle} />
        <img className="header__logo" src={logo} alt="Bajaj Life" />
      </div>
    </header>
  );
}

export default Header;
