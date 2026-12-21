import { useEffect, useMemo, useRef, useState } from 'react';
import './TranslatingOverlay.css';

/*
 * Shown while a translation runs. The browser only learns when the whole file is done,
 * so the page being "rewritten" is an illustration (sample lines) that keeps going
 * until the translated file arrives.
 */

// First letter of the 12 Indian scripts, circling the page
const SCRIPTS = { hi: 'अ', bn: 'অ', ta: 'அ', te: 'అ', kn: 'ಅ', ml: 'അ', gu: 'અ', pa: 'ਅ', or: 'ଅ', ur: 'ا', mni: 'ꯑ', en: 'A' };
const SCRIPT_NAMES = { hi: 'Hindi', bn: 'Bengali', ta: 'Tamil', te: 'Telugu', kn: 'Kannada', ml: 'Malayalam', gu: 'Gujarati', pa: 'Punjabi', or: 'Odia', ur: 'Urdu', mni: 'Manipuri', en: 'English' };
const SCRIPT_OF = { mr: 'अ', ne: 'अ', sa: 'अ', mai: 'अ', as: 'অ' }; // languages that share one of the scripts

// Sample page sections: [English, Hindi, kept as is (glossary name)]
const SAMPLES = [
  [['Policy Document', 'पॉलिसी दस्तावेज़'], ['Bajaj Life Insurance', null], ['Sum assured', 'बीमा राशि'],
   ['Premium due date', 'प्रीमियम की तिथि'], ['Nominee details', 'नामांकित व्यक्ति'], ['Terms apply', 'नियम लागू']],
  [['Benefits Summary', 'लाभ सारांश'], ['Death benefit', 'मृत्यु लाभ'], ['Maturity benefit', 'परिपक्वता लाभ'],
   ['Bajaj Life', null], ['Free look period', 'फ्री लुक अवधि'], ['Grace period', 'अनुग्रह अवधि']],
  [['Premium Details', 'प्रीमियम विवरण'], ['Payment mode', 'भुगतान का तरीका'], ['Annual premium', 'वार्षिक प्रीमियम'],
   ['Due on 15 March', '15 मार्च को देय'], ['Bajaj Finserv', null], ['Late fee', 'विलंब शुल्क']],
  [['Policyholder', 'पॉलिसीधारक'], ['Name', 'नाम'], ['Date of birth', 'जन्म तिथि'],
   ['Address', 'पता'], ['Mobile number', 'मोबाइल नंबर'], ['Bajaj Life Insurance', null]],
  [['Claims', 'दावे'], ['How to claim', 'दावा कैसे करें'], ['Documents needed', 'आवश्यक दस्तावेज़'],
   ['Bajaj Life', null], ['Paid in 30 days', '30 दिन में भुगतान'], ['Contact us', 'संपर्क करें']],
  [['Declaration', 'घोषणा'], ['I confirm that', 'मैं पुष्टि करता हूँ कि'], ['details are true', 'विवरण सत्य हैं'],
   ['Signature', 'हस्ताक्षर'], ['Place and date', 'स्थान और तिथि'], ['Bajaj Life Insurance', null]],
];
const SCRAMBLE = 'अआइउएओकखगघचजटडतथदनपबमयरलवशसह';
const PAGES = SAMPLES.length;
const LINES = 6;
const TICK_MS = 90;
const TICKS_PER_LINE = 4; // a line every 0.36 s; a page about 2.5 s
const TICKS_PER_PAGE = LINES * TICKS_PER_LINE + 3;

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

// the translation "decoding": the first part already right, the rest still random letters
function decoding(text, share) {
  const chars = Array.from(text);
  const known = Math.floor(chars.length * share);
  return chars.map((c, i) => (i < known || c === ' ' ? c : SCRAMBLE[Math.floor(Math.random() * SCRAMBLE.length)])).join('');
}

function TranslatingOverlay({ targetLang, languages = [], onCancel }) {
  const [tick, setTick] = useState(reducedMotion() ? TICKS_PER_LINE * 3 + 1 : 0);
  const [tilt, setTilt] = useState({ x: 0, y: 0 }); // the page leans toward the pointer
  const stageRef = useRef(null);

  useEffect(() => {
    if (reducedMotion()) return undefined;
    const timer = setInterval(() => setTick((t) => t + 1), TICK_MS);
    return () => clearInterval(timer);
  }, []);

  // The page cannot leave the screen behind it while it is up
  useEffect(() => {
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = overflow; };
  }, []);

  const target = languages.find((lang) => lang.code === targetLang);
  const targetName = target?.native_name || target?.name || targetLang;
  const showHindi = targetLang === 'hi'; // sample translations exist in Hindi only

  // the target language's letter sits at the top of the ring, lit up: the letters fly from it.
  // The other Indian scripts circle round.
  const mine = SCRIPTS[targetLang] || SCRIPT_OF[targetLang] || (targetName || 'A').charAt(0);
  const glyphs = useMemo(() => {
    const others = Object.entries(SCRIPTS).filter(([, c]) => c !== mine).slice(0, 11);
    return others.map(([code, c], i) => {
      const angle = ((i + 0.5) / others.length) * Math.PI * 2 - Math.PI / 2;
      return { c, name: SCRIPT_NAMES[code], x: 150 + 150 * Math.cos(angle), y: 150 + 150 * Math.sin(angle) };
    });
  }, [mine]);

  // the timer runs round the sample pages until the file arrives
  const page = Math.floor(tick / TICKS_PER_PAGE) % PAGES;
  const pageTick = tick % TICKS_PER_PAGE;
  const at = Math.min(Math.floor(pageTick / TICKS_PER_LINE), LINES); // the line being translated
  const share = (pageTick % TICKS_PER_LINE) / TICKS_PER_LINE; // how far along that line is

  const lines = SAMPLES[page].map(([english, hindi], i) => {
    const keep = hindi === null;
    const passed = i < at;
    const under = i === at;
    let text = english;
    if (showHindi && !keep) {
      if (passed) text = hindi;
      else if (under) text = decoding(hindi, share);
    }
    let state = 'waiting';
    if (keep && (passed || under)) state = 'kept';
    else if (passed) state = 'done';
    else if (under) state = 'active';
    return { text, state, title: i === 0, finished: passed };
  });

  const lean = (event) => {
    if (reducedMotion() || !stageRef.current) return;
    const box = stageRef.current.getBoundingClientRect();
    const dx = (event.clientX - box.left) / box.width - 0.5;
    const dy = (event.clientY - box.top) / box.height - 0.5;
    setTilt({ x: -dy * 16, y: dx * 16 });
  };

  const current = SAMPLES[page][Math.min(at, LINES - 1)];
  const pageAlt = `A document page being translated into ${target?.name || targetName}. `
    + (current[1] === null ? `${current[0]} is a glossary name and stays as it is.` : `Now translating: ${current[0]}.`);

  return (
    <div
      className="xlating"
      role="dialog"
      aria-modal="true"
      aria-busy="true"
      aria-label={`Translating into ${target?.name || targetName}`}
    >
      <div className="xlating__card">
        <div
          className="xlating__stage"
          ref={stageRef}
          onMouseMove={lean}
          onMouseLeave={() => setTilt({ x: 0, y: 0 })}
        >
          <div className="xlating__ring" aria-hidden="true" />
          <div className="xlating__orbit" aria-hidden="true">
            {glyphs.map((g) => (
              <span key={g.c} className="xlating__slot" style={{ left: g.x, top: g.y }}>
                <span className="xlating__glyph">
                  {g.c}
                  <span className="xlating__tip">{g.name}</span>
                </span>
              </span>
            ))}
          </div>

          <span className="xlating__source" aria-hidden="true">
            <span className="xlating__glyph xlating__glyph--lit">
              {mine}
              <span className="xlating__tip">{`${target?.name || targetName} · translating`}</span>
            </span>
          </span>

          {/* a letter flies from the target language into the line being translated */}
          {at < LINES && (
            <span
              key={`${page}-${at}`}
              className={`xlating__spark${current[1] === null ? ' xlating__spark--kept' : ''}`}
              style={{ '--to-y': `${47 + 18 + at * 32 + 13}px` }}
              aria-hidden="true"
            >
              {mine}
            </span>
          )}

          <div
            className="xlating__tilt"
            style={{ transform: `perspective(700px) rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)` }}
          >
            {/* a new key for each section: the page flips in */}
            <div key={page} className="xlating__page" role="img" aria-label={pageAlt}>
              {lines.map((line, i) => (
                <div
                  key={i}
                  aria-hidden="true"
                  className={`xlating__line xlating__line--${line.state}${line.title ? ' xlating__line--title' : ''}`}
                >
                  <span className="xlating__text">{line.text}</span>
                  {line.finished && <span className="xlating__tick">✓</span>}
                </div>
              ))}
            </div>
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
