/**
 * Timeline of the README keymap animation.
 *
 * Used by render_stacked_composite.js when KEYMAP_FRAMES_DIR is set. Each frame is the
 * normal composite with extra CSS added to the three SVGs, so the last frame (no extra
 * CSS) is identical to the still picture.
 */
const FRAME_MS = 50;

// Start of each stage, in seconds. The corner classes are the layers of make_stacked.py.
const START = {
  keys: 0.25,
  tap: 1.45, // BASE
  tr: 2.45, // NUM
  bl: 3.4, // NAV
  br: 4.35, // SYM
  tl: 5.3, // EXTRAS
  comboKeys: 6.25,
  comboLines: 6.75,
  comboLabels: 7.35,
  end: 7.95,
};
const LAYERS = ['tap', 'tr', 'bl', 'br', 'tl'];
const FIRST_THUMB_KEY = 36;

const frameCount = Math.round((START.end * 1000) / FRAME_MS) + 1;

const clamp = (t) => Math.max(0, Math.min(1, t));
const easeOut = (t) => 1 - (1 - clamp(t)) ** 3;
const easeInOut = (t) => clamp(t) ** 2 * (3 - 2 * clamp(t));
// Grows slightly past full size before settling.
const popScale = (t) => {
  const u = clamp(t) - 1;
  return (0.6 + 0.4 * (1 + 2.4 * u ** 3 + 1.4 * u ** 2)).toFixed(4);
};

const readKeys = (svg) => {
  const pattern = /<g transform="translate\(([\d.-]+), ([\d.-]+)\)[^"]*" class="key keypos-(\d+)">/g;
  const keys = [...svg.matchAll(pattern)].map((m) => ({ x: Number(m[1]), y: Number(m[2]), pos: Number(m[3]) }));
  if (keys.length < 2) throw new Error('No keys found to animate in the keymap SVG');
  const xs = keys.map((key) => key.x);
  const min = Math.min(...xs);
  const width = Math.max(...xs) - min;
  return keys.map((key) => {
    const fromLeft = (key.x - min) / width;
    return { ...key, fromLeft, fromEdge: 1 - Math.abs(fromLeft - 0.5) * 2 };
  });
};

const stackedCss = (keys, t) => keys.map(({ pos, y, fromLeft, fromEdge }) => {
  const delay = pos >= FIRST_THUMB_KEY ? 0.72 + 0.18 * fromEdge : 0.75 * fromEdge + 0.0004 * y;
  const pop = (t - START.keys - delay) / 0.32;
  const rect = `.keypos-${pos} rect{opacity:${easeOut(pop)};transform:scale(${popScale(pop)})}`;
  const texts = LAYERS.map((layer) => {
    const opacity = easeOut((t - START[layer] - 0.4 * fromLeft) / 0.35);
    return `.keypos-${pos} text.${layer}{opacity:${opacity}}`;
  });
  return rect + texts.join('');
}).join('');

const legendCss = (t) => {
  const pop = (t - START.tap + 0.1) / 0.32;
  const names = LAYERS.map((layer) => {
    const opacity = layer === 'tap'
      ? easeOut((t - START.tap - 0.1) / 0.35)
      : easeOut((t - START[layer] + 0.1) / 0.2);
    return `text.${layer}{opacity:${opacity}}`;
  });
  return `rect{opacity:${easeOut(pop)};transform:scale(${popScale(pop)})}${names.join('')}`;
};

const combosCss = (keys, t) => {
  const rects = keys.map(({ pos, fromEdge }) => (
    `.keypos-${pos} rect{opacity:${easeOut((t - START.comboKeys - 0.25 * fromEdge) / 0.3)}}`
  ));
  const drawn = easeInOut((t - START.comboLines) / 0.65);
  // Lines are drawn from the label out to the keys. pathLength makes every line 1 long.
  const lines = drawn < 1
    ? `path.combo{stroke-dasharray:1 2;stroke-dashoffset:${1 - drawn};visibility:${drawn > 0 ? 'visible' : 'hidden'}}`
    : '';
  const labels = `rect.combo,text.combo{opacity:${easeOut((t - START.comboLabels) / 0.4)}}`;
  const ends = `.combo-end{opacity:${easeOut((t - START.comboLines - 0.45) / 0.25)}}`;
  return rects.join('') + lines + ends + labels;
};

const withCss = (svg, css) => svg.replace('</style>', `${css}</style>`);

/** Returns the SVGs of one frame. `legend` may be empty when the legend is switched off. */
const createAnimation = ({ stacked, legend, combos }) => {
  const stackedKeys = readKeys(stacked);
  const comboKeys = readKeys(combos);
  const drawableCombos = combos.replace(/<path (?=[^>]*class="combo")/g, '<path pathLength="1" ');
  return (index) => {
    if (index >= frameCount - 1) return { stacked, legend, combos };
    const t = (index * FRAME_MS) / 1000;
    return {
      stacked: withCss(stacked, stackedCss(stackedKeys, t)),
      legend: legend && withCss(legend, legendCss(t)),
      combos: withCss(drawableCombos, combosCss(comboKeys, t)),
    };
  };
};

module.exports = { createAnimation, frameCount };
