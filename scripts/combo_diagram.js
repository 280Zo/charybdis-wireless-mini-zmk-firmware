/**
 * Finishes the combo drawing made by keymap-drawer.
 *
 * - Fits each label background to its text.
 * - Marks where each connector ends on its trigger key.
 * - Moves connectors behind the keys, so a line that only passes a key isn't mistaken
 *   for one that ends on it. The last bit of each line stays on top.
 *
 * Which keys belong to which combo, and where labels go, comes from keymap-drawer.
 */
const CHARACTER_WIDTH = 0.6; // JetBrains Mono, in em
const LINE_HEIGHT = 1.2; // in em, same as keymap-drawer
const LABEL_PADDING = 3.5;
const LABEL_RADIUS = 4;
const MARKER_RADIUS = 2.2;
const END_LENGTH = 10;

const round = (value) => Number(value.toFixed(2));

/** Start, end and final direction of a connector path. */
const tracePath = (d) => {
  let x = 0;
  let y = 0;
  let start = null;
  let direction = [0, 0];
  for (const [, command, rest] of d.matchAll(/([a-zA-Z])([^a-zA-Z]*)/g)) {
    const values = (rest.match(/-?[\d.]+/g) || []).map(Number);
    if (command === 'M') {
      [x, y] = values;
      start = [x, y];
    } else if ('lhva'.includes(command)) {
      let step;
      if (command === 'h') step = [values[0], 0];
      else if (command === 'v') step = [0, values[0]];
      else step = values.slice(-2);
      x += step[0];
      y += step[1];
      const length = Math.hypot(...step);
      if (length > 0) direction = step.map((value) => value / length);
    } else {
      throw new Error(`Unexpected command "${command}" in combo connector: ${d}`);
    }
  }
  return { start, end: [x, y], direction, straight: /^M[^a-zA-Z]*l[^a-zA-Z]*$/.test(d) };
};

const measureLabel = (text, fontSize) => {
  const tspans = [...text.matchAll(/<tspan([^>]*)>([^<]*)<\/tspan>/g)];
  const lines = tspans.length > 0
    ? tspans.map(([, attributes, content]) => ({
      content,
      scale: Number((attributes.match(/font-size: ([\d.]+)%/) || [])[1] || 100) / 100,
    }))
    : [{ content: text.replace(/<[^>]*>/g, ''), scale: 1 }];
  const widths = lines.map(({ content, scale }) => (
    content.trim().replace(/&[^;]+;/g, ' ').length * CHARACTER_WIDTH * fontSize * scale
  ));
  return {
    width: Math.max(...widths) + 2 * LABEL_PADDING,
    height: lines.length * LINE_HEIGHT * fontSize + 1.5 * LABEL_PADDING,
  };
};

const finishCombos = (svg) => {
  const fontSize = Number((svg.match(/text\.combo\.tap \{[^}]*font-size: ([\d.]+)px/) || [])[1]);
  if (!fontSize) throw new Error('No label font size found in the combo SVG');

  const connectors = [];
  const finished = svg.replace(/(<g class="combo combopos-\d+">)([\s\S]*?)(<\/g>)/g, (full, open, body, close) => {
    const text = body.match(/<text x="([\d.-]+)" y="([\d.-]+)"[\s\S]*?<\/text>/);
    if (!text) throw new Error(`No label found in combo: ${full}`);
    const [x, y] = [Number(text[1]), Number(text[2])];
    const { width, height } = measureLabel(text[0], fontSize);

    const markers = [];
    const ends = [...body.matchAll(/<path d="([^"]+)" class="combo"\/>/g)].map(([, d]) => {
      const { start, end, direction, straight } = tracePath(d);
      let [endX, endY] = end;
      let length = END_LENGTH;
      const labelEdge = Math.min(
        width / 2 / Math.abs(direction[0] || 1e-9),
        height / 2 / Math.abs(direction[1] || 1e-9),
      );
      const reach = Math.hypot(end[0] - start[0], end[1] - start[1]);
      if (straight && reach < labelEdge + MARKER_RADIUS + END_LENGTH) {
        // Neighboring keys: the label covers the line, so mark the label's edge on each key.
        length = Math.max(reach, labelEdge);
        endX = start[0] + direction[0] * length;
        endY = start[1] + direction[1] * length;
      } else {
        connectors.push(`<path d="${d}" class="combo"/>`);
      }
      const back = [endX - direction[0] * length, endY - direction[1] * length];
      markers.push(`<circle cx="${round(endX)}" cy="${round(endY)}" r="${MARKER_RADIUS}" class="combo-end"/>\n`);
      return `<path d="M${round(back[0])},${round(back[1])} L${round(endX)},${round(endY)}" class="combo-end"/>\n`;
    });

    const label = `<rect rx="${LABEL_RADIUS}" ry="${LABEL_RADIUS}" x="${round(x - width / 2)}" y="${round(y - height / 2)}" `
      + `width="${round(width)}" height="${round(height)}" class="combo"/>\n`;
    return `${open}\n${ends.join('')}${label}${markers.join('')}${text[0]}\n${close}`;
  });

  const firstKey = finished.search(/<g [^>]*class="key keypos-/);
  if (firstKey < 0) throw new Error('No keys found in the combo SVG');
  return `${finished.slice(0, firstKey)}${connectors.join('\n')}\n${finished.slice(firstKey)}`;
};

module.exports = { finishCombos };
