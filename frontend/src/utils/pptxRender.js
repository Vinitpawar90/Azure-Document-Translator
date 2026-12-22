/**
 * Draws the slides of a PowerPoint file (.pptx) in the page, for the preview.
 *
 * Browsers cannot show PowerPoint files, so the file is read here (it is a zip of XML parts)
 * and each slide is drawn with HTML: text boxes and placeholders with their text, size, weight,
 * colour and alignment; pictures; tables; filled shapes; the slide background; and the shapes
 * of the slide's layout and master (logos, bands). Positions are kept in proportion, so each
 * slide scales with the window. It is a faithful preview, not PowerPoint itself: effects,
 * charts, SmartArt and exact fonts are not drawn.
 */
import JSZip from 'jszip';

const EMU_PER_POINT = 12700;
const PICTURE_TYPES = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp', svg: 'image/svg+xml', webp: 'image/webp', tif: 'image/tiff', tiff: 'image/tiff' };

// ---------- XML helpers (namespaces ignored: elements are found by their local name) ----------

const parse = (text) => new DOMParser().parseFromString(text, 'application/xml');
const kids = (el, name) => (el ? Array.from(el.children).filter((c) => c.localName === name) : []);
const kid = (el, name) => kids(el, name)[0] || null;
const path = (el, ...names) => names.reduce((node, name) => kid(node, name), el);
const deep = (el, name) => (el ? el.getElementsByTagNameNS('*', name)[0] || null : null);
const attr = (el, name) => (el ? el.getAttribute(name) : null);
const num = (value, fallback = 0) => (value == null || value === '' ? fallback : Number(value));
// a link to another part: r:id / r:embed (a plain "id" attribute beside it is something else)
const relId = (el, name) => {
  if (!el) return null;
  const found = Array.from(el.attributes).filter((a) => a.localName === name);
  return (found.find((a) => (a.namespaceURI || '').endsWith('/relationships')) || found.find((a) => a.prefix) || found[0])?.value ?? null;
};

function resolvePath(base, target) {
  if (target.startsWith('/')) return target.slice(1);
  const parts = base.split('/').slice(0, -1);
  for (const piece of target.split('/')) {
    if (piece === '..') parts.pop();
    else if (piece !== '.') parts.push(piece);
  }
  return parts.join('/');
}

const relsPath = (part) => {
  const parts = part.split('/');
  const file = parts.pop();
  return [...parts, '_rels', `${file}.rels`].join('/');
};

// ---------- the file ----------

class Package {
  constructor(zip) {
    this.zip = zip;
    this.xml = new Map();
    this.urls = [];
  }

  async read(part) {
    if (!this.xml.has(part)) {
      const file = this.zip.file(part);
      this.xml.set(part, file ? parse(await file.async('text')) : null);
    }
    return this.xml.get(part);
  }

  /** { rId: part path } of a part's relationships */
  async rels(part) {
    const doc = await this.read(relsPath(part));
    const map = {};
    if (!doc) return map;
    for (const rel of Array.from(doc.getElementsByTagNameNS('*', 'Relationship'))) {
      if (attr(rel, 'TargetMode') === 'External') continue;
      map[attr(rel, 'Id')] = { target: resolvePath(part, attr(rel, 'Target')), type: attr(rel, 'Type') || '' };
    }
    return map;
  }

  async pictureUrl(part) {
    const file = this.zip.file(part);
    const type = PICTURE_TYPES[part.split('.').pop().toLowerCase()];
    if (!file || !type) return null; // EMF/WMF and the like: browsers cannot draw them
    const url = URL.createObjectURL(new Blob([await file.async('arraybuffer')], { type }));
    this.urls.push(url);
    return url;
  }
}

// ---------- colours ----------

const SCHEME_ALIASES = { tx1: 'dk1', bg1: 'lt1', tx2: 'dk2', bg2: 'lt2' };

function readTheme(themeDoc) {
  const colors = {};
  const scheme = deep(themeDoc, 'clrScheme');
  for (const entry of scheme ? Array.from(scheme.children) : []) {
    const srgb = kid(entry, 'srgbClr');
    const sys = kid(entry, 'sysClr');
    colors[entry.localName] = srgb ? attr(srgb, 'val') : attr(sys, 'lastClr') || null;
  }
  return colors;
}

/** A CSS colour from a fill element's colour child (srgbClr, schemeClr, sysClr), or null. */
function color(fill, theme) {
  if (!fill) return null;
  const srgb = kid(fill, 'srgbClr');
  const scheme = kid(fill, 'schemeClr');
  const sys = kid(fill, 'sysClr');
  let hex = null;
  let node = null;
  if (srgb) [hex, node] = [attr(srgb, 'val'), srgb];
  else if (scheme) {
    const name = attr(scheme, 'val');
    [hex, node] = [theme[SCHEME_ALIASES[name] || name], scheme];
  } else if (sys) [hex, node] = [attr(sys, 'lastClr') || '000000', sys];
  if (!hex) return null;
  let [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
  // brightness changes themes use (lumMod / lumOff), and transparency
  const lumMod = num(attr(kid(node, 'lumMod'), 'val'), 100000) / 100000;
  const lumOff = num(attr(kid(node, 'lumOff'), 'val'), 0) / 100000;
  if (lumMod !== 1 || lumOff) [r, g, b] = [r, g, b].map((v) => Math.min(255, Math.round(v * lumMod + 255 * lumOff)));
  const alpha = num(attr(kid(node, 'alpha'), 'val'), 100000) / 100000;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

// ---------- positions ----------

/** { x, y, w, h, rot, flipH, flipV } in EMU from an a:xfrm, or null */
function frame(xfrm) {
  if (!xfrm) return null;
  const off = kid(xfrm, 'off');
  const ext = kid(xfrm, 'ext');
  if (!off || !ext) return null;
  return {
    x: num(attr(off, 'x')), y: num(attr(off, 'y')), w: num(attr(ext, 'cx')), h: num(attr(ext, 'cy')),
    rot: num(attr(xfrm, 'rot')) / 60000, flipH: attr(xfrm, 'flipH') === '1', flipV: attr(xfrm, 'flipV') === '1',
  };
}

/** Placeholder identity of a shape: { type, idx } or null */
function placeholder(shape) {
  const ph = deep(path(shape, 'nvSpPr') || path(shape, 'nvPicPr') || path(shape, 'nvGraphicFramePr'), 'ph');
  if (!ph) return null;
  return { type: attr(ph, 'type') || 'body', idx: attr(ph, 'idx') };
}

const sameKind = (a, b) => {
  const title = (t) => (t === 'ctrTitle' ? 'title' : t);
  return title(a) === title(b);
};

/** The shape in a layout or master that a slide's placeholder takes its place and look from. */
function inherited(ph, tree) {
  if (!tree) return null;
  const shapes = kids(tree, 'sp');
  return (ph.idx != null && shapes.find((s) => placeholder(s)?.idx === ph.idx))
    || shapes.find((s) => placeholder(s) && sameKind(placeholder(s).type, ph.type))
    || null;
}

// ---------- drawing ----------

class Slide {
  constructor(pkg, size, theme, container) {
    Object.assign(this, { pkg, size, theme, container });
  }

  pct(value, total) {
    return `${(value / total) * 100}%`;
  }

  /** font size (points) as a share of the slide's width, so text scales with the slide */
  fontSize(points) {
    return `${((points * EMU_PER_POINT) / this.size.w) * 100}cqw`;
  }

  place(el, box) {
    Object.assign(el.style, {
      position: 'absolute',
      left: this.pct(box.x, this.size.w), top: this.pct(box.y, this.size.h),
      width: this.pct(box.w, this.size.w), height: this.pct(box.h, this.size.h),
    });
    const turns = [];
    if (box.rot) turns.push(`rotate(${box.rot}deg)`);
    if (box.flipH) turns.push('scaleX(-1)');
    if (box.flipV) turns.push('scaleY(-1)');
    if (turns.length) el.style.transform = turns.join(' ');
  }

  async background(parts) {
    // the first of slide, layout, master that has a background
    for (const { doc, part } of parts) {
      const bg = deep(doc, 'bg');
      if (!bg) continue;
      const props = kid(bg, 'bgPr');
      const solid = kid(props, 'solidFill');
      if (solid) {
        this.container.style.background = color(solid, this.theme) || '#fff';
        return;
      }
      const blip = deep(kid(props, 'blipFill'), 'blip');
      if (blip) {
        const rels = await this.pkg.rels(part);
        const url = rels[relId(blip, 'embed')] && await this.pkg.pictureUrl(rels[relId(blip, 'embed')].target);
        if (url) {
          Object.assign(this.container.style, { backgroundImage: `url(${url})`, backgroundSize: '100% 100%' });
          return;
        }
      }
      const ref = kid(bg, 'bgRef');
      if (ref) {
        this.container.style.background = color(ref, this.theme) || '#fff';
        return;
      }
    }
  }

  /** Draw a shape tree (a slide's, a layout's or a master's); map turns group coordinates into the slide's. */
  async tree(tree, part, layers, map = (box) => box) {
    const rels = await this.pkg.rels(part);
    for (const node of tree ? Array.from(tree.children) : []) {
      try {
        if (node.localName === 'sp') this.shape(node, layers, map);
        else if (node.localName === 'pic') await this.picture(node, rels, map);
        else if (node.localName === 'graphicFrame') this.table(node, map);
        else if (node.localName === 'grpSp') await this.group(node, part, layers, map);
      } catch {
        // one shape that cannot be read never stops the slide
      }
    }
  }

  async group(node, part, layers, map) {
    const xfrm = path(node, 'grpSpPr', 'xfrm');
    const outer = frame(xfrm);
    const chOff = kid(xfrm, 'chOff');
    const chExt = kid(xfrm, 'chExt');
    if (!outer || !chOff || !chExt) return this.tree(node, part, layers, map);
    const [cx, cy, cw, ch] = [num(attr(chOff, 'x')), num(attr(chOff, 'y')), num(attr(chExt, 'cx'), 1), num(attr(chExt, 'cy'), 1)];
    const inner = (box) => map({
      ...box,
      x: outer.x + ((box.x - cx) * outer.w) / cw, y: outer.y + ((box.y - cy) * outer.h) / ch,
      w: (box.w * outer.w) / cw, h: (box.h * outer.h) / ch,
    });
    return this.tree(node, part, layers, inner);
  }

  shape(node, layers, map) {
    const ph = placeholder(node);
    // a placeholder may leave its position and text look to the layout or master
    const fromLayout = ph && inherited(ph, layers.layout);
    const fromMaster = ph && inherited(ph, layers.master);
    let box = frame(path(node, 'spPr', 'xfrm'))
      || frame(path(fromLayout, 'spPr', 'xfrm')) || frame(path(fromMaster, 'spPr', 'xfrm'));
    if (!box) return;
    box = map(box);

    const el = document.createElement('div');
    el.className = 'pptx-shape';
    this.place(el, box);
    const props = kid(node, 'spPr');
    const fill = color(kid(props, 'solidFill'), this.theme)
      || (!kid(props, 'noFill') && color(path(node, 'style', 'fillRef'), this.theme));
    if (fill && attr(path(props, 'prstGeom'), 'prst') !== 'line') el.style.background = fill;
    const line = kid(props, 'ln');
    const stroke = line && !kid(line, 'noFill') && color(kid(line, 'solidFill'), this.theme);
    if (stroke) el.style.border = `1px solid ${stroke}`;
    const geometry = attr(path(props, 'prstGeom'), 'prst');
    if (geometry === 'ellipse') el.style.borderRadius = '50%';
    if (geometry === 'roundRect') el.style.borderRadius = '8%';

    const body = kid(node, 'txBody');
    if (body) this.text(el, body, ph, [kid(fromLayout, 'txBody'), kid(fromMaster, 'txBody')], layers);
    this.container.appendChild(el);
  }

  text(el, body, ph, inheritedBodies, layers) {
    const bodyPr = kid(body, 'bodyPr');
    const anchor = attr(bodyPr, 'anchor')
      || inheritedBodies.map((b) => attr(kid(b, 'bodyPr'), 'anchor')).find(Boolean)
      || (ph && sameKind(ph.type, 'title') ? 'ctr' : 't');
    const autofit = kid(bodyPr, 'normAutofit');
    const shrink = num(attr(autofit, 'fontScale'), 100000) / 100000;
    const inset = (name, fallback) => num(attr(bodyPr, name), fallback);
    Object.assign(el.style, {
      display: 'flex', flexDirection: 'column',
      justifyContent: { t: 'flex-start', ctr: 'center', b: 'flex-end' }[anchor] || 'flex-start',
      padding: `${this.pct(inset('tIns', 45720), this.size.w)} ${this.pct(inset('rIns', 91440), this.size.w)} `
        + `${this.pct(inset('bIns', 45720), this.size.w)} ${this.pct(inset('lIns', 91440), this.size.w)}`,
      boxSizing: 'border-box', overflow: 'visible',
    });
    if (attr(bodyPr, 'vert') === 'vert' || attr(bodyPr, 'vert') === 'eaVert') el.style.writingMode = 'vertical-rl';

    const isTitle = ph && sameKind(ph.type, 'title');
    const masterStyle = deep(layers.masterDoc, isTitle ? 'titleStyle' : (ph ? 'bodyStyle' : 'otherStyle'));
    const bulleted = ph && !isTitle && ['body', 'obj'].includes(ph.type) && ph.type !== 'subTitle';

    for (const para of kids(body, 'p')) {
      const p = document.createElement('p');
      p.className = 'pptx-para';
      const pPr = kid(para, 'pPr');
      const level = num(attr(pPr, 'lvl'));
      // the look of this level: the slide's own, else the layout's, else the master's
      const levelName = `lvl${level + 1}pPr`;
      const levelLooks = [
        ...inheritedBodies.map((b) => path(b, 'lstStyle', levelName)),
        path(masterStyle, levelName),
      ].filter(Boolean);
      const look = (name) => attr(pPr, name) ?? levelLooks.map((l) => attr(l, name)).find((v) => v != null);
      const defaultRun = (name) => levelLooks.map((l) => attr(kid(l, 'defRPr'), name)).find((v) => v != null);
      const defaultColor = levelLooks.map((l) => color(path(l, 'defRPr', 'solidFill'), this.theme)).find(Boolean);

      p.style.textAlign = { l: 'left', ctr: 'center', r: 'right', just: 'justify', dist: 'justify' }[look('algn')] || 'left';
      p.style.margin = '0';
      p.style.paddingLeft = this.pct(num(look('marL')), this.size.w);
      const baseSize = num(defaultRun('sz'), isTitle ? 4400 : 1800) / 100;

      const runs = Array.from(para.children).filter((c) => ['r', 'br', 'fld'].includes(c.localName));
      const hasText = runs.some((r) => (deep(r, 't')?.textContent || '').trim());
      const noBullet = kid(pPr, 'buNone') || levelLooks.some((l) => kid(l, 'buNone'));
      const ownBullet = attr(kid(pPr, 'buChar'), 'char') || levelLooks.map((l) => attr(kid(l, 'buChar'), 'char')).find(Boolean);
      if (hasText && !noBullet && (ownBullet || (bulleted && kid(pPr, 'buAutoNum') == null))) {
        const bullet = document.createElement('span');
        bullet.textContent = `${ownBullet || '•'} `;
        p.appendChild(bullet);
      }

      let largest = 0;
      for (const run of runs) {
        if (run.localName === 'br') {
          p.appendChild(document.createElement('br'));
          continue;
        }
        const rPr = kid(run, 'rPr');
        const span = document.createElement('span');
        span.textContent = deep(run, 't')?.textContent || '';
        const size = (num(attr(rPr, 'sz'), baseSize * 100) / 100) * shrink;
        largest = Math.max(largest, size);
        span.style.fontSize = this.fontSize(size);
        const bold = attr(rPr, 'b') ?? defaultRun('b');
        const italic = attr(rPr, 'i') ?? defaultRun('i');
        if (bold === '1' || bold === 'true') span.style.fontWeight = 'bold';
        if (italic === '1' || italic === 'true') span.style.fontStyle = 'italic';
        if (attr(rPr, 'u') && attr(rPr, 'u') !== 'none') span.style.textDecoration = 'underline';
        const runColor = color(kid(rPr, 'solidFill'), this.theme) || defaultColor;
        if (runColor) span.style.color = runColor;
        p.appendChild(span);
      }
      // an empty paragraph still takes a line
      if (!hasText) p.style.minHeight = this.fontSize((num(attr(kid(para, 'endParaRPr'), 'sz'), baseSize * 100) / 100) * shrink * 1.2);
      p.style.fontSize = this.fontSize((largest || baseSize) * shrink);
      p.style.lineHeight = '1.15';
      el.appendChild(p);
    }
  }

  async picture(node, rels, map) {
    const box = frame(path(node, 'spPr', 'xfrm'));
    const blip = deep(kid(node, 'blipFill'), 'blip');
    if (!box || !blip) return;
    const rel = rels[relId(blip, 'embed')];
    const url = rel && await this.pkg.pictureUrl(rel.target);
    const el = document.createElement(url ? 'img' : 'div');
    if (url) {
      el.src = url;
      el.alt = '';
      el.style.objectFit = 'fill';
    } else {
      el.className = 'pptx-missing';
      el.textContent = 'Picture';
    }
    this.place(el, map(box));
    this.container.appendChild(el);
  }

  table(node, map) {
    const tbl = deep(node, 'tbl');
    const box = frame(kid(node, 'xfrm'));
    if (!tbl || !box) return;
    const wrapper = document.createElement('div');
    this.place(wrapper, map(box));
    wrapper.style.height = 'auto';
    const table = document.createElement('table');
    table.className = 'pptx-table';
    const widths = kids(kid(tbl, 'tblGrid'), 'gridCol').map((c) => num(attr(c, 'w')));
    const total = widths.reduce((a, b) => a + b, 0) || 1;
    const cols = document.createElement('colgroup');
    for (const w of widths) {
      const col = document.createElement('col');
      col.style.width = `${(w / total) * 100}%`;
      cols.appendChild(col);
    }
    table.appendChild(cols);
    for (const row of kids(tbl, 'tr')) {
      const tr = document.createElement('tr');
      for (const cell of kids(row, 'tc')) {
        if (attr(cell, 'hMerge') === '1' || attr(cell, 'vMerge') === '1') continue;
        const td = document.createElement('td');
        if (attr(cell, 'gridSpan')) td.colSpan = num(attr(cell, 'gridSpan'), 1);
        if (attr(cell, 'rowSpan')) td.rowSpan = num(attr(cell, 'rowSpan'), 1);
        const fill = color(path(cell, 'tcPr', 'solidFill'), this.theme);
        if (fill) td.style.background = fill;
        const size = num(attr(deep(cell, 'rPr'), 'sz'), 1400) / 100;
        td.style.fontSize = this.fontSize(size);
        td.textContent = kids(kid(cell, 'txBody'), 'p')
          .map((p) => Array.from(p.getElementsByTagNameNS('*', 't')).map((t) => t.textContent).join(''))
          .join('\n');
        tr.appendChild(td);
      }
      table.appendChild(tr);
    }
    wrapper.appendChild(table);
    this.container.appendChild(wrapper);
  }
}

/**
 * Draw every slide of the .pptx (a Blob) into container. Returns a function that frees the
 * pictures' memory; call it when the preview closes.
 */
export async function renderPptx(blob, container) {
  const pkg = new Package(await JSZip.loadAsync(blob));
  const presentation = await pkg.read('ppt/presentation.xml');
  if (!presentation) throw new Error('Not a PowerPoint file');
  const sizeEl = deep(presentation, 'sldSz');
  const size = { w: num(attr(sizeEl, 'cx'), 9144000), h: num(attr(sizeEl, 'cy'), 6858000) };
  const presentationRels = await pkg.rels('ppt/presentation.xml');
  const slideParts = kids(deep(presentation, 'sldIdLst'), 'sldId')
    .map((s) => presentationRels[relId(s, 'id')]?.target)
    .filter(Boolean);

  container.innerHTML = '';
  for (const [number, part] of slideParts.entries()) {
    const page = document.createElement('div');
    page.className = 'pptx-slide';
    page.style.aspectRatio = `${size.w} / ${size.h}`;
    page.setAttribute('aria-label', `Slide ${number + 1}`);
    const label = document.createElement('div');
    label.className = 'pptx-slide-number';
    label.textContent = `Slide ${number + 1}`;
    container.appendChild(label);
    container.appendChild(page);

    const slideDoc = await pkg.read(part);
    const slideRels = await pkg.rels(part);
    const layoutPart = Object.values(slideRels).find((r) => r.type.endsWith('/slideLayout'))?.target;
    const layoutDoc = layoutPart ? await pkg.read(layoutPart) : null;
    const masterPart = layoutPart
      ? Object.values(await pkg.rels(layoutPart)).find((r) => r.type.endsWith('/slideMaster'))?.target
      : null;
    const masterDoc = masterPart ? await pkg.read(masterPart) : null;
    const themePart = masterPart
      ? Object.values(await pkg.rels(masterPart)).find((r) => r.type.endsWith('/theme'))?.target
      : null;
    const theme = readTheme(themePart ? await pkg.read(themePart) : null);

    const tree = (doc) => path(deep(doc, 'cSld'), 'spTree');
    const layers = { layout: tree(layoutDoc), master: tree(masterDoc), masterDoc };
    const slide = new Slide(pkg, size, theme, page);
    await slide.background([
      { doc: slideDoc, part }, { doc: layoutDoc, part: layoutPart }, { doc: masterDoc, part: masterPart },
    ].filter((p) => p.doc));

    // the master's and layout's own shapes (logos, bands), unless the slide or layout hides them
    const shows = (doc) => attr(doc?.documentElement, 'showMasterSp') !== '0';
    const decorations = (shapeTree) => {
      const copy = shapeTree.cloneNode(true);
      for (const child of Array.from(copy.children)) {
        if (placeholder(child)) copy.removeChild(child); // placeholders only show through the slide
      }
      return copy;
    };
    if (masterDoc && layers.master && shows(slideDoc) && shows(layoutDoc)) {
      await slide.tree(decorations(layers.master), masterPart, layers);
    }
    if (layoutDoc && layers.layout && shows(slideDoc)) await slide.tree(decorations(layers.layout), layoutPart, layers);
    await slide.tree(tree(slideDoc), part, layers);
  }
  if (!slideParts.length) container.textContent = 'This presentation has no slides.';
  return () => pkg.urls.forEach((url) => URL.revokeObjectURL(url));
}
