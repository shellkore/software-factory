// The same small set of line icons is used throughout the local UI.
const paths = {
  products: 'M3 5h7l2 2h9v12H3z M3 10h18',
  runs: 'M5 4h14v16H5z M10 9l5 3-5 3z',
  agents:
    'M12 3v3m-2-3h4M6 7h12a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2M1.5 12v3m21-3v3M9 12v2m6-2v2m-5 3h4',
  approvals:
    'M9 5H6a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-3M9 3h6v4H9z M9 14l2 2 4-5',
  changes: 'M14 2H5v20h14V7l-5-5v5h5M9 12h6m-3-3v6m-3 3h6',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
  activity: 'M2 12h5l3-8 4 16 3-8h5',
  plus: 'M5 12h14M12 5v14',
  close: 'M6 6l12 12M18 6 6 18',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  right: 'm9 6 6 6-6 6',
  down: 'm6 9 6 6 6-6',
  copy: 'M9 9h11v12H9zM15 6V3H4v12h2',
  folder: 'M3 6a1 1 0 0 1 1-1h6l2 2h8a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1Z',
  terminal: 'm4 6 6 6-6 6m9-1h7',
  menu: 'M4 6h16M4 12h16M4 18h16',
  panel: 'M3 4h18v16H3zM9 4v16',
  check: 'm5 12 4 4L19 6',
  circle: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0m-13 0 3 3 5-6',
  play: 'M6 4v16l13-8Z',
  pause: 'M8 5v14M16 5v14',
  stop: 'M5 5h14v14H5z',
  warn: 'M12 3 2 20h20ZM12 9v4m0 3v.2',
  more: 'M5 12v.1M12 12v.1M19 12v.1',
  retry: 'M3 10a9 9 0 1 1 2 8M3 4v6h6',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  search: 'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 5 5',
  book: 'M4 19V6a3 3 0 0 1 3-3h13v14H7a2 2 0 0 0 0 4h13M18 17v4M9 8h6',
  cpu: 'M5 5h14v14H5z M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3',
  layers: 'm2 8 10-5 10 5-10 5Zm0 4 10 5 10-5M2 16l10 5 10-5',
  message: 'M3 4h18v13H9l-6 4ZM7 9h10m-10 4h6',
  file: 'M14 2H5v20h14V7l-5-5v5h5M9 12h6m-6 4h4',
  edit: 'm4 16 12-12 4 4-12 12H4Zm10-10 4 4',
  flow: 'M2 9h6v6H2zM16 3h6v6h-6zM16 15h6v6h-6zM8 12h4m4-6h-4v12h4',
  pulse: 'M4 9a7 7 0 0 0 0 6m16-6a7 7 0 0 1 0 6M8 10a4 4 0 0 0 0 4m8-4a4 4 0 0 1 0 4M12 12v.1',
};
export const icon = (name, size = 18) =>
  `<svg aria-hidden="true" class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${name === 'more' ? 3.5 : 1.8}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;

// Original 32×32 sprites. Each specialist has its own helmet, palette and tools.
const colors = [
  ['#10bbcc', '#8ff6ef', '#057d9e'],
  ['#9860ea', '#d9bcff', '#7142c5'],
  ['#ffb32c', '#ffe788', '#df721e'],
  ['#427bf4', '#96cbff', '#2553c8'],
  ['#ed6da9', '#ffc5df', '#be3d7e'],
  ['#2ac890', '#a4f4cd', '#119069'],
  ['#fa8055', '#ffc4a1', '#d64834'],
  ['#408797', '#a8eaf3', '#19515f'],
];
export function bot(i) {
  const [base, light, shade] = colors[i];
  const ink = '#1c2946',
    white = '#fff';
  let art = '';
  function box(x, y, w, h, c = ink) {
    art += `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${c}"/>`;
  }
  function shape(d, c = ink) {
    art += `<path d="${d}" fill="${c}"/>`;
  }
  function mirrored(draw) {
    for (const flip of [false, true]) draw((x, y, w, h, c) => box(flip ? 32 - x - w : x, y, w, h, c));
  }
  mirrored((r) => {
    r(9, 25, 6, 5);
    r(8, 27, 6, 3);
    r(10, 26, 3, 2, shade);
    r(5, 20, 5, 6);
    r(6, 19, 4, 5);
    r(6, 21, 3, 3, base);
    r(6, 21, 2, 1, light);
    r(6, 25, 3, 2);
  });
  box(9, 18, 14, 9);
  box(10, 20, 12, 6, shade);
  box(11, 20, 10, 5, base);
  box(12, 21, 8, 4);
  box(13, 22, 3, 2, light);
  box(17, 22, 2, 2, white);
  if (i === 2) {
    box(12, 21, 8, 4, white);
    box(15, 21, 2, 4);
  }
  if ([0, 3, 5].includes(i)) {
    box(15, 3, 2, 5);
    box(14, 1, 4, 4);
    box(15, 2, 2, 2, base);
  }
  if ([1, 4].includes(i))
    mirrored((r) => {
      r(6, 3, 4, 6);
      r(8, 5, 4, 3);
      r(7, 4, 2, 4, base);
      r(7, 4, 1, 2, light);
    });
  mirrored((r) => {
    r(3, 10, 5, 7);
    r(4, 11, 3, 5, shade);
    r(4, 11, 1, 3, light);
  });
  shape('M8 6H24V7H26V9H27V17H26V19H24V20H8V19H6V17H5V9H6V7H8Z');
  shape('M8 7H24V8H25V9H26V17H25V18H24V19H8V18H7V17H6V9H7V8H8Z', shade);
  box(7, 8, 18, 9, base);
  box(8, 7, 15, 1, light);
  box(7, 8, 2, 2, light);
  box(9, 10, 14, 8);
  box(8, 11, 16, 6);
  box(10, 17, 12, 1, shade);
  mirrored((r) => {
    r(11, 12, 3, 4, light);
    r(11, 12, 2, 3, white);
    r(7, 16, 1, 1, white);
  });
  if (i === 2 || i === 6) {
    shape('M6 8V6H8V4H12V3H20V4H24V6H26V8H28V11H4V8Z');
    box(7, 7, 18, 2, base);
    box(9, 5, 14, 3, base);
    box(13, 4, 6, 4, light);
    box(5, 9, 22, 1, light);
    box(10, 5, 2, 2, light);
    if (i === 6) {
      box(14, 5, 4, 4);
      box(15, 6, 2, 2, light);
    }
  }
  if (i === 0) {
    box(21, 16, 7, 9);
    box(20, 17, 9, 7);
    box(21, 18, 7, 5, light);
    box(22, 17, 5, 7, light);
    box(22, 18, 2, 3, white);
    box(26, 23, 3, 3);
    box(28, 25, 3, 3);
  }
  if (i === 1) {
    shape('M18 27V23L27 14H30V18L21 27Z');
    shape('M20 24L27 17H29L21 25H20Z', '#ffbf44');
    box(27, 15, 2, 2, '#ff9292');
  }
  if (i === 3) {
    box(6, 8, 20, 2, light);
    box(9, 6, 14, 3);
    box(10, 7, 12, 2, base);
    for (const x of [12, 15, 18]) box(x, 7, 2, 2, light);
    box(3, 12, 2, 3, base);
    box(27, 12, 2, 3, base);
  }
  if (i === 4) {
    mirrored((r) => {
      r(3, 9, 4, 9);
      r(4, 10, 2, 7, base);
      r(4, 11, 1, 4, light);
    });
    box(19, 6, 3, 3, light);
    box(20, 5, 1, 5, white);
    box(18, 7, 5, 1, white);
  }
  if (i === 5 || i === 6) {
    shape('M20 19H23V18H27V19H30V26H29V27H27V28H23V27H21V26H20Z');
    shape('M21 20H24V19H26V20H29V25H28V26H26V27H24V26H22V25H21Z', i === 5 ? shade : base);
    box(22, 22, 2, 2, white);
    box(24, 24, 1, 1, white);
    box(25, 22, 2, 2, white);
    box(27, 21, 1, 1, white);
  }
  return `<svg viewBox="0 0 32 32" shape-rendering="crispEdges" aria-hidden="true" class="sprite">${art}</svg>`;
}
