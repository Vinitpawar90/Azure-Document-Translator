import './SidebarUsage.css';

const WARNING_SHARE = 0.8; // amber from 80% of the limit

function resetDate() {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth() + 1, 1).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
  });
}

/** Pages used this month against the monthly limit, at the bottom of the sidebar. Opens the Usage page. */
function SidebarUsage({ usage, collapsed, onOpen }) {
  if (usage?.error) {
    if (collapsed) return null;
    return (
      <div className="sidebar-usage">
        <button type="button" className="sidebar-usage__card" onClick={onOpen}>
          <span className="sidebar-usage__title">Usage this month</span>
          <span className="sidebar-usage__note">Not available: no server reply</span>
        </button>
      </div>
    );
  }
  if (!usage || !(usage.limit > 0)) return null; // not loaded yet, or no limit set

  const { pages, limit } = usage;
  const left = Math.max(0, limit - pages);
  const percent = Math.min(100, (pages / limit) * 100);
  const level = pages >= limit ? 'full' : pages >= limit * WARNING_SHARE ? 'warning' : 'normal';
  const note =
    level === 'full' ? `Limit reached · resets ${resetDate()}` : `${left} ${left === 1 ? 'page' : 'pages'} left`;
  const summary = `Usage this month: ${pages} of ${limit} pages. ${note}`;

  return (
    <div className="sidebar-usage">
      <button
        type="button"
        className={`sidebar-usage__card sidebar-usage__card--${level}${collapsed ? ' sidebar-usage__card--collapsed' : ''}`}
        onClick={onOpen}
        aria-label={`${summary}. Open usage`}
        title={collapsed ? summary : undefined}
      >
        {collapsed ? (
          <span className="sidebar-usage__ring" style={{ '--share': `${percent}%` }}>
            <span className="sidebar-usage__ring-text">{Math.floor(percent)}%</span>
          </span>
        ) : (
          <>
            <span className="sidebar-usage__title">Usage this month</span>
            <span className="sidebar-usage__count">
              <strong>{pages}</strong> / {limit} pages
            </span>
            <span className="sidebar-usage__track">
              <span className="sidebar-usage__fill" style={{ width: `${percent}%` }} />
            </span>
            <span className="sidebar-usage__note">{note}</span>
          </>
        )}
      </button>
    </div>
  );
}

export default SidebarUsage;
