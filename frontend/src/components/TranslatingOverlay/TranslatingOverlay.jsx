import { useEffect, useMemo } from 'react';
import './TranslatingOverlay.css';

/*
 * Shown while a translation runs: the first letters of India's scripts turning as a wheel,
 * the target language's letter lit up. The browser only learns when the whole file is done,
 * so the wheel simply turns until the translated file arrives.
 */

// First letter of the 12 Indian scripts
const SCRIPTS = { hi: 'अ', bn: 'অ', ta: 'அ', te: 'అ', kn: 'ಅ', ml: 'അ', gu: 'અ', pa: 'ਅ', or: 'ଅ', ur: 'ا', mni: 'ꯑ', en: 'A' };
const SCRIPT_NAMES = { hi: 'Hindi', bn: 'Bengali', ta: 'Tamil', te: 'Telugu', kn: 'Kannada', ml: 'Malayalam', gu: 'Gujarati', pa: 'Punjabi', or: 'Odia', ur: 'Urdu', mni: 'Manipuri', en: 'English' };
const SCRIPT_OF = { mr: 'अ', ne: 'अ', sa: 'अ', mai: 'अ', as: 'অ' }; // languages that share one of the scripts

function TranslatingOverlay({ targetLang, languages = [], onCancel }) {
  // The page cannot leave the screen behind it while it is up
  useEffect(() => {
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = overflow; };
  }, []);

  const target = languages.find((lang) => lang.code === targetLang);
  const targetName = target?.name || target?.native_name || targetLang;
  const mine = SCRIPTS[targetLang] || SCRIPT_OF[targetLang] || (target?.native_name || 'A').charAt(0);

  // all 12 letters on one wheel, the target language's first (at the top) and lit up
  const glyphs = useMemo(() => {
    const others = Object.entries(SCRIPTS).filter(([, c]) => c !== mine).slice(0, 11);
    const wheel = [{ c: mine, name: targetName, lit: true },
      ...others.map(([code, c]) => ({ c, name: SCRIPT_NAMES[code], lit: false }))];
    return wheel.map((g, i) => {
      const angle = (i / wheel.length) * Math.PI * 2 - Math.PI / 2;
      return { ...g, x: 150 + 150 * Math.cos(angle), y: 150 + 150 * Math.sin(angle) };
    });
  }, [mine, targetName]);

  return (
    <div
      className="xlating"
      role="dialog"
      aria-modal="true"
      aria-busy="true"
      aria-label={`Translating into ${targetName}`}
    >
      <div className="xlating__card">
        <div className="xlating__stage" role="img" aria-label={`A wheel of Indian script letters turning while the document is translated into ${targetName}`}>
          <div className="xlating__ring" aria-hidden="true" />
          <div className="xlating__orbit" aria-hidden="true">
            {glyphs.map((g) => (
              <span key={g.c} className="xlating__slot" style={{ left: g.x, top: g.y }}>
                <span className={`xlating__glyph${g.lit ? ' xlating__glyph--lit' : ''}`}>
                  {g.c}
                  <span className="xlating__tip">{g.lit ? `${g.name} · translating` : g.name}</span>
                </span>
              </span>
            ))}
          </div>
        </div>

        <div className="xlating__actions">
          <button type="button" className="xlating__cancel" onClick={onCancel}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

export default TranslatingOverlay;
