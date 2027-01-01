/**
 * Finishes the combo drawing made by keymap-drawer.
 *
 * - Fits each label background to its text.
 * - Marks where each connector ends on its trigger key.
 * - Moves connectors behind the keys, so a line that only passes a key isn't mistaken
 *   for one that ends on it. The last bit of each line stays on top.
 * - Repeats the label on the trigger keys when the line has to cross another key to
 *   reach them, and keeps that line in front.
 *
 * Which keys belong to which combo, and where labels go, comes from keymap-drawer.
 */
const CHARACTER_WIDTH = 0.6; // JetBrains Mono, in em
const LINE_HEIGHT = 1.2; // in em, same as keymap-drawer
const LABEL_PADDING = 3.5;
const LABEL_RADIUS = 4;
const MARKER_RADIUS = 2.2;
const END_LENGTH = 10;
const KEY_SIZE = 52; // key_w minus the padding in config-combo.yaml

const round = (value) => Number(value.toFixed(2));

/** Start, end and final direction of a connector path. */
const tracePath = (d) => {
  let x = 0;
  let y = 0;
  let start = null;
  let direction = [0, 0];
  const points = [];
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
    points.push([x, y]);
  }
  return { start, end: [x, y], direction, points, straight: /^M[^a-zA-Z]*l[^a-zA-Z]*$/.test(d) };
};

const isOnKey = ([keyX, keyY], [x, y]) => (
  Math.abs(x - keyX) <= KEY_SIZE / 2 && Math.abs(y - keyY) <= KEY_SIZE / 2
);

/** The key a connector ends on, if the line crosses another key on the way there. */
const findCrossedTrigger = (keys, { points, end }) => {
  const trigger = keys.find((key) => isOnKey(key, end));
  if (!trigger) return null;
  const crosses = points.slice(1).some(([x, y], index) => {
    const [fromX, fromY] = points[index];
    const steps = Math.ceil(Math.hypot(x - fromX, y - fromY));
    return Array.from({ length: steps }, (_, step) => step / steps).some((t) => (
      keys.some((key) => key !== trigger && isOnKey(key, [fromX + (x - fromX) * t, fromY + (y - fromY) * t]))
    ));
  });
  return crosses ? trigger : null;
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

  const keys = [...svg.matchAll(/<g transform="translate\(([\d.-]+), ([\d.-]+)\)[^"]*" class="key keypos-/g)]
    .map(([, x, y]) => [Number(x), Number(y)]);
  const connectors = [];
  const finished = svg.replace(/(<g class="combo combopos-\d+">)([\s\S]*?)(<\/g>)/g, (full, open, body, close) => {
    const text = body.match(/<text x="([\d.-]+)" y="([\d.-]+)"[\s\S]*?<\/text>/);
    if (!text) throw new Error(`No label found in combo: ${full}`);
    const [x, y] = [Number(text[1]), Number(text[2])];
    const { width, height } = measureLabel(text[0], fontSize);

    const labelAt = (labelX, labelY) => (
      `<rect rx="${LABEL_RADIUS}" ry="${LABEL_RADIUS}" x="${round(labelX - width / 2)}" y="${round(labelY - height / 2)}" `
      + `width="${round(width)}" height="${round(height)}" class="combo"/>\n`
      + text[0].replaceAll(`x="${text[1]}"`, `x="${labelX}"`).replace(`y="${text[2]}"`, `y="${labelY}"`)
    );

    const markers = [];
    const keyLabels = [];
    const ends = [...body.matchAll(/<path d="([^"]+)" class="combo"\/>/g)].map(([, d]) => {
      const connector = tracePath(d);
      const crossedTrigger = findCrossedTrigger(keys, connector);
      if (crossedTrigger) {
        keyLabels.push(`${labelAt(...crossedTrigger)}\n`);
        return `<path d="${d}" class="combo"/>\n`
          + `<path d="M${connector.end.join()} L${crossedTrigger.join()}" class="combo-end"/>\n`;
      }
      const { start, end, direction, straight } = connector;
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

    return `${open}\n${ends.join('')}${keyLabels.join('')}${labelAt(x, y)}\n${markers.join('')}${close}`;
  });

  const firstKey = finished.search(/<g [^>]*class="key keypos-/);
  if (firstKey < 0) throw new Error('No keys found in the combo SVG');
  return `${finished.slice(0, firstKey)}${connectors.join('\n')}\n${finished.slice(firstKey)}`;
};

module.exports = { finishCombos };
