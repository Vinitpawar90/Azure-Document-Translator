import './MonthlyLimit.css';

const GREEN_HUE = 120;
const RED_AT = 90; // percent used at which the bar is fully red

/** Green when little is used, through yellow and orange, to red at 90% and above. */
function barColor(percent) {
  const share = Math.max(0, 1 - percent / RED_AT);
  return `hsl(${Math.round(share * GREEN_HUE)}, 75%, 42%)`;
}

function resetLabel(day) {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** How much of this month's limit is used. limit: { enabled, used_percent, resets_on } */
function MonthlyLimit({ limit, collapsed }) {
  if (!limit?.enabled) return null;
  const percent = limit.used_percent;
  const resets = `Resets on ${resetLabel(limit.resets_on)}`;

  return (
    <div
      className={`monthly-limit${collapsed ? ' monthly-limit--collapsed' : ''}`}
      title={collapsed ? `Monthly limit: ${percent}% used. ${resets}` : undefined}
    >
      <div className="monthly-limit__row">
        {!collapsed && <span>Monthly limit</span>}
        <strong>{percent}%{!collapsed && ' used'}</strong>
      </div>
      <div
        className="monthly-limit__track"
        role="progressbar"
        aria-label="Monthly limit used"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div className="monthly-limit__fill" style={{ width: `${percent}%`, background: barColor(percent) }} />
      </div>
      {!collapsed && (
        <span className="monthly-limit__note">{percent >= 100 ? `Limit reached. ${resets}` : resets}</span>
      )}
    </div>
  );
}

export default MonthlyLimit;
