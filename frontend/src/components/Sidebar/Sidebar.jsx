import MonthlyLimit from '../MonthlyLimit/MonthlyLimit.jsx';
import MenuToggle from '../MenuToggle/MenuToggle.jsx';
import './Sidebar.css';

const NAV_ITEMS = [
  { id: 'translate', label: 'Translator', icon: '文' },
  { id: 'history', label: 'History', icon: '🕘' },
  { id: 'usage', label: 'Usage', icon: '📊' },
  { id: 'help', label: 'Help', icon: '?' },
];

/**
 * Desktop: open = full width, closed = narrow strip of icons.
 *          Hovering the menu button opens it over the page (peek); a click keeps it open.
 * Mobile:  open = slides in over the page, closed = hidden.
 * The menu button sits beside New translation, above it when collapsed (on mobile the header has one too, to open it).
 */
function Sidebar({ open, isMobile, peek, onPeek, onClose, onToggle, activeView, onNavigate, onNewTranslation, historyCount, monthlyLimit }) {
  const collapsed = !open && !isMobile;
  const classes = [
    'sidebar',
    collapsed && 'sidebar--collapsed',
    peek && 'sidebar--peek',
    isMobile && 'sidebar--drawer',
    isMobile && open && 'sidebar--drawer-open',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <>
      {isMobile && open && <div className="sidebar__backdrop" onClick={onClose} aria-hidden="true" />}

      <aside
        id="app-sidebar"
        className={classes}
        aria-hidden={isMobile && !open ? true : undefined}
        onPointerLeave={() => onPeek(false)}
      >
        <div className="sidebar__top">
          <MenuToggle
            open={open && !peek}
            onToggle={onToggle}
            onHover={isMobile || open ? undefined : () => onPeek(true)}
          />
          <button
            type="button"
            className="sidebar__new"
            onClick={onNewTranslation}
            title={collapsed ? 'New translation' : undefined}
          >
            <span className="sidebar__new-icon" aria-hidden="true">＋</span>
            <span className="sidebar__text">New translation</span>
          </button>
        </div>

        <nav className="sidebar__nav" aria-label="Main">
          {NAV_ITEMS.map((item) => {
            const isActive = activeView === item.id;
            const showBadge = item.id === 'history' && historyCount > 0;
            return (
              <button
                key={item.id}
                type="button"
                className={`sidebar__item${isActive ? ' sidebar__item--active' : ''}`}
                onClick={() => onNavigate(item.id)}
                aria-current={isActive ? 'page' : undefined}
                aria-label={collapsed ? item.label : undefined}
                title={collapsed ? item.label : undefined}
              >
                <span className="sidebar__icon" aria-hidden="true">
                  {item.icon}
                  {showBadge && collapsed && <span className="sidebar__dot" />}
                </span>
                <span className="sidebar__text sidebar__label">{item.label}</span>
                {showBadge && !collapsed && <span className="sidebar__badge">{historyCount}</span>}
              </button>
            );
          })}
        </nav>

        <MonthlyLimit limit={monthlyLimit} collapsed={collapsed} />
      </aside>
    </>
  );
}

export default Sidebar;
