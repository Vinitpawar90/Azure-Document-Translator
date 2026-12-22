/**
 * Shows the sheets of an Excel file (.xlsx) as tables, for the preview: one tab per sheet,
 * cells with their values (text, numbers, results of formulas) in their rows and columns,
 * merged cells joined. Formatting (colours, fonts, number formats) is not reproduced.
 */
import JSZip from 'jszip';

const MAX_ROWS = 500; // a preview: larger sheets are cut, with a note
const MAX_COLUMNS = 60;

const parse = (text) => new DOMParser().parseFromString(text, 'application/xml');
const all = (el, name) => (el ? Array.from(el.getElementsByTagNameNS('*', name)) : []);
const kid = (el, name) => (el ? Array.from(el.children).find((c) => c.localName === name) || null : null);
// the sheet's link to its part: r:id (a plain "sheetId" or "id" beside it is something else)
const relId = (el) => {
  const found = Array.from(el.attributes).filter((a) => a.localName === 'id');
  return (found.find((a) => (a.namespaceURI || '').endsWith('/relationships')) || found.find((a) => a.prefix) || found[0])?.value ?? null;
};

/** "B12" -> [11, 1] (row, column, from 0) */
function cellPosition(ref) {
  const match = /^([A-Z]+)(\d+)$/.exec(ref || '');
  if (!match) return null;
  const column = match[1].split('').reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1;
  return [Number(match[2]) - 1, column];
}

const columnName = (index) => {
  let name = '';
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) name = String.fromCharCode(65 + ((n - 1) % 26)) + name;
  return name;
};

/** the text of a shared or inline string (all its runs) */
const stringText = (el) => all(el, 't').map((t) => t.textContent).join('');

async function readSheets(blob) {
  const zip = await JSZip.loadAsync(blob);
  const text = async (part) => (zip.file(part) ? parse(await zip.file(part).async('text')) : null);
  const workbook = await text('xl/workbook.xml');
  if (!workbook) throw new Error('Not an Excel file');
  const rels = await text('xl/_rels/workbook.xml.rels');
  const targets = {};
  for (const rel of all(rels, 'Relationship')) {
    const target = rel.getAttribute('Target');
    targets[rel.getAttribute('Id')] = target.startsWith('/') ? target.slice(1) : `xl/${target}`;
  }
  const shared = all(await text('xl/sharedStrings.xml'), 'si').map(stringText);

  const sheets = [];
  for (const sheet of all(workbook, 'sheet')) {
    if (sheet.getAttribute('state') === 'hidden') continue;
    const doc = await text(targets[relId(sheet)]);
    const cells = new Map();
    let rows = 0;
    let columns = 0;
    for (const cell of all(doc, 'c')) {
      const position = cellPosition(cell.getAttribute('r'));
      if (!position) continue;
      const type = cell.getAttribute('t');
      const value = kid(cell, 'v')?.textContent ?? '';
      let shown = value;
      if (type === 's') shown = shared[Number(value)] ?? '';
      else if (type === 'inlineStr') shown = stringText(kid(cell, 'is'));
      else if (type === 'b') shown = value === '1' ? 'TRUE' : 'FALSE';
      if (shown === '') continue;
      cells.set(`${position[0]},${position[1]}`, shown);
      rows = Math.max(rows, position[0] + 1);
      columns = Math.max(columns, position[1] + 1);
    }
    const merges = all(doc, 'mergeCell').map((m) => {
      const [from, to] = (m.getAttribute('ref') || '').split(':').map(cellPosition);
      return from && to ? { from, to } : null;
    }).filter(Boolean);
    sheets.push({ name: sheet.getAttribute('name'), cells, rows, columns, merges });
  }
  return sheets;
}

function drawSheet(sheet, into) {
  into.innerHTML = '';
  if (!sheet.rows) {
    into.textContent = 'This sheet is empty.';
    return;
  }
  const rows = Math.min(sheet.rows, MAX_ROWS);
  const columns = Math.min(sheet.columns, MAX_COLUMNS);
  const covered = new Set();
  const spans = new Map();
  for (const { from, to } of sheet.merges) {
    spans.set(`${from[0]},${from[1]}`, [to[0] - from[0] + 1, to[1] - from[1] + 1]);
    for (let r = from[0]; r <= to[0]; r += 1) {
      for (let c = from[1]; c <= to[1]; c += 1) if (r !== from[0] || c !== from[1]) covered.add(`${r},${c}`);
    }
  }

  const table = document.createElement('table');
  table.className = 'xlsx-table';
  const head = table.insertRow();
  head.appendChild(document.createElement('th'));
  for (let c = 0; c < columns; c += 1) {
    const th = document.createElement('th');
    th.textContent = columnName(c);
    head.appendChild(th);
  }
  for (let r = 0; r < rows; r += 1) {
    const tr = table.insertRow();
    const th = document.createElement('th');
    th.textContent = String(r + 1);
    tr.appendChild(th);
    for (let c = 0; c < columns; c += 1) {
      const key = `${r},${c}`;
      if (covered.has(key)) continue;
      const td = tr.insertCell();
      const value = sheet.cells.get(key) ?? '';
      td.textContent = value;
      if (value !== '' && !Number.isNaN(Number(value))) td.className = 'xlsx-number';
      const span = spans.get(key);
      if (span) [td.rowSpan, td.colSpan] = span;
    }
  }
  into.appendChild(table);
  if (sheet.rows > MAX_ROWS || sheet.columns > MAX_COLUMNS) {
    const note = document.createElement('p');
    note.className = 'xlsx-note';
    note.textContent = `Showing the first ${rows} rows and ${columns} columns. Download the file to see all of it.`;
    into.appendChild(note);
  }
}

/** Show the .xlsx (a Blob) in container: tabs for its sheets, and the chosen sheet's table. */
export async function renderXlsx(blob, container) {
  const sheets = await readSheets(blob);
  container.innerHTML = '';
  if (!sheets.length) {
    container.textContent = 'This workbook has no sheets to show.';
    return;
  }
  const tabs = document.createElement('div');
  tabs.className = 'xlsx-tabs';
  tabs.setAttribute('role', 'tablist');
  const body = document.createElement('div');
  body.className = 'xlsx-body';
  const buttons = sheets.map((sheet, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'xlsx-tab';
    button.setAttribute('role', 'tab');
    button.textContent = sheet.name;
    button.addEventListener('click', () => {
      buttons.forEach((b) => b.setAttribute('aria-selected', 'false'));
      button.setAttribute('aria-selected', 'true');
      drawSheet(sheet, body);
    });
    tabs.appendChild(button);
    return button;
  });
  if (sheets.length > 1) container.appendChild(tabs);
  container.appendChild(body);
  buttons[0].click();
}
