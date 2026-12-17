import { useEffect, useMemo, useState } from 'react';
import { fetchUsage } from '../../services/api.js';
import { downloadBlob, languageName } from '../../utils/formatters.js';
import './UsagePage.css';

// Rough time a person needs per page, used for "Time saved". An estimate, not a measurement.
const MANUAL_MINUTES_PER_PAGE = 3;
const TOP_LANGUAGES = 4;

const pad = (n) => String(n).padStart(2, '0');
const toKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const thisMonth = () => toKey(new Date()).slice(0, 7);

function monthLabel(month, style = 'long') {
  const [year, m] = month.split('-').map(Number);
  return new Date(year, m - 1, 1).toLocaleDateString(undefined, { month: style, year: 'numeric' });
}

function dayLabel(key) {
  const [y, m, d] = key.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** Every day of the month up to today (or the whole month, for a past month), with its pages. */
function dailySeries(month, days) {
  const byDay = Object.fromEntries(days.map((d) => [d.date, d.pages]));
  const [year, m] = month.split('-').map(Number);
  const today = toKey(new Date());
  const series = [];
  for (let date = new Date(year, m - 1, 1); date.getMonth() === m - 1; date.setDate(date.getDate() + 1)) {
    const key = toKey(date);
    if (key > today) break;
    series.push({ date: key, pages: byDay[key] || 0, isToday: key === today });
  }
  return series;
}

function timeSaved(pages) {
  const minutes = pages * MANUAL_MINUTES_PER_PAGE;
  if (minutes === 0) return '0 h';
  if (minutes < 60) return `~${minutes} min`;
  return `~${Math.round(minutes / 60)} h`;
}

function pagesChange(pages, previous) {
  if (!previous) return pages ? 'None last month' : 'None yet';
  const change = Math.round(((pages - previous) / previous) * 100);
  return `${change >= 0 ? '+' : '−'}${Math.abs(change)}% on last month`;
}

function csvCell(value) {
  return `"${String(value ?? '').replace(/"/g, '""')}"`;
}

function StatCard({ label, value, note, title }) {
  return (
    <div className="usage-stat" title={title}>
      <span className="usage-stat__label">{label}</span>
      <span className="usage-stat__value">{value}</span>
      <span className="usage-stat__note">{note}</span>
    </div>
  );
}

function PagesChart({ series, isCurrentMonth }) {
  const [hovered, setHovered] = useState(null);
  const max = Math.max(1, ...series.map((d) => d.pages));
  const middle = Math.floor((series.length - 1) / 2);
  const last = series.length - 1;
  const tickFor = (i) => {
    if (i === last) return isCurrentMonth ? 'Today' : dayLabel(series[i].date);
    if (i === 0 || i === middle) return dayLabel(series[i].date);
    return '';
  };

  return (
    <div className="usage-chart">
      <div className="usage-chart__plot" onMouseLeave={() => setHovered(null)}>
        {series.map((day, i) => (
          <div
            key={day.date}
            className="usage-chart__slot"
            onMouseEnter={() => setHovered(i)}
            aria-hidden="true"
          >
            {day.pages > 0 && (
              <div
                className={`usage-chart__bar${day.isToday ? ' usage-chart__bar--today' : ''}${hovered === i ? ' usage-chart__bar--hover' : ''}`}
                style={{ height: `${(day.pages / max) * 100}%` }}
              />
            )}
            {hovered === i && (
              <div
                className={`usage-chart__tip${i > series.length * 0.7 ? ' usage-chart__tip--left' : ''}`}
                style={{ bottom: `calc(${(day.pages / max) * 100}% + 6px)` }}
              >
                <strong>{day.pages} {day.pages === 1 ? 'page' : 'pages'}</strong>
                <span>{day.isToday ? 'Today' : dayLabel(day.date)}</span>
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="usage-chart__axis" aria-hidden="true">
        {series.map((day, i) => (
          <span key={day.date} className="usage-chart__tick">{tickFor(i)}</span>
        ))}
      </div>

      {/* The same numbers as a table, for screen readers */}
      <table className="visually-hidden">
        <caption>Pages translated per day</caption>
        <thead>
          <tr><th>Day</th><th>Pages</th></tr>
        </thead>
        <tbody>
          {series.map((day) => (
            <tr key={day.date}><td>{dayLabel(day.date)}</td><td>{day.pages}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function UsagePage({ languages }) {
  const [month, setMonth] = useState(thisMonth);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    fetchUsage(month)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError('');
      })
      .catch((err) => !cancelled && setError(`Could not load usage: ${err.message}`));
    return () => {
      cancelled = true;
    };
  }, [month]);

  const isCurrentMonth = month === thisMonth();
  const series = useMemo(() => (data ? dailySeries(month, data.days) : []), [data, month]);
  const monthOptions = useMemo(
    () => [...new Set([thisMonth(), month, ...(data?.months || [])])].sort().reverse(),
    [data, month]
  );

  const handleExport = () => {
    const lines = [
      ['Month', monthLabel(month)],
      ['Documents', data.documents],
      ['Pages', data.pages],
      ['Failed', data.results.failed],
      [],
      ['Language', 'Documents'],
      ...data.languages.map((l) => [languageName(languages, l.code), l.documents]),
      [],
      ['Day', 'Pages'],
      ...series.map((d) => [d.date, d.pages]),
    ];
    const csv = lines.map((line) => line.map(csvCell).join(',')).join('\r\n');
    downloadBlob(new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' }), `usage-${month}.csv`);
  };

  const periodText = isCurrentMonth ? 'this month' : `in ${monthLabel(month, 'short')}`;

  const header = (
    <div className="usage-page__header">
      <div>
        <h2 className="usage-page__title">Usage</h2>
        <p className="usage-page__subtitle">Your translations {periodText}.</p>
      </div>
      <div className="usage-page__controls">
        <select aria-label="Month" value={month} onChange={(e) => setMonth(e.target.value)}>
          {monthOptions.map((m) => (
            <option key={m} value={m}>{monthLabel(m)}</option>
          ))}
        </select>
        <button type="button" className="usage-page__button" onClick={handleExport} disabled={!data}>
          Export
        </button>
      </div>
    </div>
  );

  if (!data) {
    return (
      <section className="usage-page">
        {header}
        {error ? <p className="usage-page__error">{error}</p> : <p className="usage-page__muted">Loading usage…</p>}
      </section>
    );
  }

  const totalLanguageDocs = data.languages.reduce((sum, l) => sum + l.documents, 0);
  const topLanguage = data.languages[0];
  const limit = data.monthly_page_limit;
  const limitShare = limit > 0 ? data.pages / limit : 0;

  return (
    <section className="usage-page">
      {header}
      {error && <p className="usage-page__error">{error}</p>}

      <div className="usage-page__stats">
        <StatCard label="Documents" value={data.documents} note={`Translated ${periodText}`} />
        <StatCard label="Pages" value={data.pages} note={pagesChange(data.pages, data.previous_pages)} />
        <StatCard
          label="Languages"
          value={data.languages.length}
          note={topLanguage ? `${languageName(languages, topLanguage.code)} used most` : 'None yet'}
        />
        <StatCard
          label="Time saved"
          value={timeSaved(data.pages)}
          note="Against manual translation"
          title={`Estimate: about ${MANUAL_MINUTES_PER_PAGE} minutes of manual work per page`}
        />
      </div>

      {limit > 0 && (
        <div className="usage-page__card usage-limit">
          <span className="usage-limit__label">Monthly limit</span>
          <div
            className="usage-limit__track"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={limit}
            aria-valuenow={Math.min(data.pages, limit)}
            aria-label="Pages used this month"
          >
            <div
              className={`usage-limit__fill${limitShare >= 1 ? ' usage-limit__fill--over' : ''}`}
              style={{ width: `${Math.min(100, limitShare * 100)}%` }}
            />
          </div>
          <span className="usage-limit__text">
            {data.pages} of {limit} pages used{limitShare >= 1 ? ' · limit reached' : ''}
          </span>
        </div>
      )}

      <div className="usage-page__grid">
        <div className="usage-page__card usage-page__card--raised">
          <div className="usage-page__card-head">
            <h3 className="usage-page__card-title">Pages per day</h3>
            <span className="usage-page__muted">{isCurrentMonth ? 'This month so far' : monthLabel(month)}</span>
          </div>
          {data.pages > 0 ? (
            <PagesChart series={series} isCurrentMonth={isCurrentMonth} />
          ) : (
            <p className="usage-page__empty">No pages translated {periodText}.</p>
          )}
        </div>

        <div className="usage-page__card">
          <h3 className="usage-page__card-title">Top languages</h3>
          {data.languages.length === 0 ? (
            <p className="usage-page__muted usage-page__gap">None yet.</p>
          ) : (
            <ul className="usage-langs">
              {data.languages.slice(0, TOP_LANGUAGES).map((lang) => {
                const share = Math.round((lang.documents / totalLanguageDocs) * 100);
                return (
                  <li key={lang.code} className="usage-langs__item">
                    <div className="usage-langs__row">
                      <span>{languageName(languages, lang.code)}</span>
                      <span className="usage-page__muted">{share}%</span>
                    </div>
                    <div className="usage-langs__track">
                      <div className="usage-langs__fill" style={{ width: `${share}%` }} />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          <h3 className="usage-page__card-title usage-page__gap-lg">Job results</h3>
          <div className="usage-results">
            <span className="usage-results__chip usage-results__chip--done">{data.results.done} done</span>
            <span className="usage-results__chip usage-results__chip--failed">{data.results.failed} failed</span>
          </div>
          {data.top_failure && (
            <p className="usage-page__muted usage-page__failure" title={data.top_failure}>
              Most failures: {data.top_failure}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

export default UsagePage;
