/* eslint-disable @typescript-eslint/no-require-imports */
// Generates frontend/src/app/globals.css: a themed palette (dark + light) that every existing
// Tailwind colour class maps onto, so the whole app switches theme without per-class edits.
const fs = require('fs');
const SH = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950];
const scale = (hexes) => Object.fromEntries(SH.map((s, i) => [s, hexes[i]]));

// Palette: clean Graphite Slate neutrals, Crisp Cobalt Blue (#2563EB) primary,
// Ocean Teal (#14B8A6) secondary accent, and Warm Coral (#F97316) for key CTAs.
// Easy to read, balanced contrast in both dark and light mode, clear 2-accent hierarchy.
const inkDark = scale([
  '#f8fafc', // 50  - crisp headings
  '#eef2f7', // 100 - primary body text
  '#d8e0ec', // 200 - secondary text
  '#b4c1d4', // 300 - tertiary text
  '#8d9db5', // 400 - muted labels (~6.5:1 on 950/900)
  '#677892', // 500 - subtle metadata / icons
  '#47566e', // 600 - dividers / disabled controls
  '#334157', // 700 - hover borders
  '#232e42', // 800 - card hairline borders
  '#161e2e', // 900 - elevated card / sidebar surface
  '#0c111b', // 950 - main page canvas
]);

const inkLight = scale([
  '#0f172a', // 50  - crisp headings
  '#1e293b', // 100 - primary body text
  '#334155', // 200 - secondary text
  '#475569', // 300 - tertiary text
  '#64748b', // 400 - muted labels (>4.5:1 on white/canvas)
  '#7c8ba1', // 500 - subtle metadata
  '#94a3b8', // 600 - soft icons
  '#cbd5e1', // 700 - hover borders
  '#e2e8f0', // 800 - crisp card borders
  '#ffffff', // 900 - pure white cards / sidebar
  '#f4f7fb', // 950 - soft cool-alabaster canvas
]);

const families = {
  // Primary: Crisp Cobalt Blue (buttons at 600 = #2563EB, 500 = #3B82F6).
  azure: scale(['#eff6ff', '#dbeafe', '#bfdbfe', '#93c5fd', '#60a5fa', '#3b82f6', '#2563eb', '#1d4ed8', '#1e40af', '#1e3a8a', '#172554']),
  // Secondary accent: Ocean Teal (500 = #14B8A6, 600 = #0D9488).
  teal: scale(['#f0fdfa', '#ccfbf1', '#99f6e4', '#5eead4', '#2dd4bf', '#14b8a6', '#0d9488', '#0f766e', '#115e59', '#134e4a', '#042f2e']),
  // Action pop / CTA: Warm Coral-Orange (500 = #F97316, 600 = #EA580C).
  coral: scale(['#fff7ed', '#ffedd5', '#fed7aa', '#fdba74', '#fb923c', '#f97316', '#ea580c', '#c2410c', '#9a3412', '#7c2d12', '#431407']),
  // Platform accent (Instagram etc.): Crisp Berry Pink (500 = #EC4899).
  berry: scale(['#fdf2f8', '#fce7f3', '#fbcfe8', '#f9a8d4', '#f472b6', '#ec4899', '#db2777', '#be185d', '#9d174d', '#831843', '#500724']),
  // Warning / Tokens: Warm Amber.
  amber: scale(['#fffbeb', '#fef3c7', '#fde68a', '#fcd34d', '#fbbf24', '#f59e0b', '#d97706', '#b45309', '#92400e', '#78350f', '#451a03']),
  emerald: scale(['#ecfdf5', '#d1fae5', '#a7f3d0', '#6ee7b7', '#34d399', '#10b981', '#059669', '#047857', '#065f46', '#064e3b', '#022c22']),
  green: scale(['#f0fdf4', '#dcfce7', '#bbf7d0', '#86efac', '#4ade80', '#22c55e', '#16a34a', '#15803d', '#166534', '#14532d', '#052e16']),
  rose: scale(['#fff1f2', '#ffe4e6', '#fecdd3', '#fda4af', '#fb7185', '#f43f5e', '#e11d48', '#be123c', '#9f1239', '#881337', '#4c0519']),
  red: scale(['#fef2f2', '#fee2e2', '#fecaca', '#fca5a5', '#f87171', '#ef4444', '#dc2626', '#b91c1c', '#991b1b', '#7f1d1d', '#450a0a']),
};

// On a light page, pale text shades become dark ones and dark tint backgrounds become pale ones.
const LIGHT_SWAP = { 50: 950, 100: 900, 200: 800, 300: 700, 400: 600, 500: 500, 600: 600, 700: 700, 800: 200, 900: 100, 950: 50 };

// Which Tailwind palettes map to which themed family.
const MAP = {
  ink: ['slate', 'gray', 'zinc', 'neutral', 'stone'],
  azure: ['violet', 'indigo', 'blue', 'purple'],
  teal: ['cyan', 'sky', 'teal'],
  coral: ['orange'],
  berry: ['fuchsia', 'pink'],
  amber: ['amber', 'yellow'],
  emerald: ['emerald'],
  green: ['green', 'lime'],
  rose: ['rose'],
  red: ['red'],
};
// Keep old variable aliases intact in case inline styles reference them.
const ALIASES = { aqua: 'teal', magenta: 'berry' };

let darkVars = '', lightVars = '', themeVars = '';
for (const s of SH) {
  darkVars += `  --ink-${s}: ${inkDark[s]};\n`;
  lightVars += `  --ink-${s}: ${inkLight[s]};\n`;
}
for (const [fam, sc] of Object.entries(families)) {
  for (const s of SH) {
    darkVars += `  --${fam}-${s}: ${sc[s]};\n`;
    lightVars += `  --${fam}-${s}: ${sc[LIGHT_SWAP[s]]};\n`;
  }
}
for (const [a, to] of Object.entries(ALIASES)) {
  for (const sh of SH) {
    darkVars += `  --${a}-${sh}: var(--${to}-${sh});\n`;
    lightVars += `  --${a}-${sh}: var(--${to}-${sh});\n`;
  }
}
for (const [fam, palettes] of Object.entries(MAP)) {
  for (const p of palettes) for (const s of SH) themeVars += `  --color-${p}-${s}: var(--${fam}-${s});\n`;
}

// Light mode keeps white text only on solid fills (and their direct children), never on a page
// root or translucent tint container.
const SOLID = [
  'bg-violet-5', 'bg-violet-6', 'bg-violet-7', 'bg-indigo-6', 'from-violet', 'from-indigo', 'from-emerald',
  'from-amber', 'from-rose', 'bg-emerald-5', 'bg-emerald-6', 'bg-rose-5', 'bg-rose-6', 'bg-red-5', 'bg-red-6',
  'bg-cyan-5', 'bg-cyan-6', 'bg-teal-5', 'bg-teal-6', 'bg-blue-5', 'bg-blue-6', 'bg-orange-5', 'bg-orange-6',
  'from-blue', 'from-cyan', 'bg-pink-5', 'bg-pink-6', 'bg-fuchsia-5', 'bg-fuchsia-6', 'from-pink', 'bg-black',
];
const TINTS = [
  'bg-violet-500/', 'bg-violet-600/', 'bg-blue-500/', 'bg-blue-600/', 'bg-emerald-500/', 'bg-rose-500/',
  'bg-cyan-500/', 'bg-teal-500/', 'bg-amber-500/', 'bg-orange-500/', 'from-violet-600/', 'from-violet-500/',
  'from-indigo-600/', 'from-emerald-500/',
];
const WHITE = ':is(.text-white, .hover\\:text-white:hover)';
function whiteOn(list, color) {
  const fill = `:is(${list.map((c) => `[class*="${c}"]:not([class*="selection:"])`).join(', ')})`;
  return `html.light ${fill}${WHITE},\nhtml.light ${fill} > ${WHITE},\nhtml.light ${fill} > * > ${WHITE} {\n  color: ${color};\n}`;
}

const css = `@import "tailwindcss";

/* dark: follows the class on <html> (set before paint by the script in layout.tsx), not the OS. */
@custom-variant dark (&:where(.dark, .dark *));

/* ------------------------------------------------------------------------------------------
   Theme. Every Tailwind colour class in the app maps onto these themed scales, so switching
   html.dark / html.light restyles everything:
   - ink   (slate, gray, zinc, neutral, stone): graphite dark / clean alabaster light surfaces.
   - azure (violet, indigo, blue, purple): primary accent, crisp cobalt #2563EB.
   - teal  (cyan, sky, teal): secondary accent, ocean teal #14B8A6.
   - coral (orange): primary CTA highlight, warm coral #F97316.
   - berry (fuchsia, pink): platform accent #EC4899.
   - amber / emerald / green / rose / red: semantic status colours.
   Generated by scripts/gen_theme.js; edit the scales there rather than by hand.
------------------------------------------------------------------------------------------- */
@theme inline {
${themeVars}  --color-accent: var(--azure-500);
  --font-sans: "Segoe UI Variable Text", "Segoe UI", ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Roboto, "Helvetica Neue", Arial, sans-serif;
  --font-mono: ui-monospace, "Cascadia Mono", SFMono-Regular, Menlo, Consolas, monospace;
}

:root,
html.dark {
  color-scheme: dark;
${darkVars}  --on-light-text: #ffffff;
  --glow: 0 0 0 1px color-mix(in oklab, var(--azure-400) 40%, transparent), 0 14px 30px -14px rgba(2, 6, 23, 0.75);
  --btn-glow: 0 8px 20px -8px color-mix(in oklab, var(--azure-500) 55%, transparent);
  --card-shadow: 0 1px 2px rgba(2, 6, 23, 0.35), 0 8px 24px -16px rgba(2, 6, 23, 0.55);
}

html.light {
  color-scheme: light;
${lightVars}  --glow: 0 0 0 1px color-mix(in oklab, var(--azure-500) 35%, transparent), 0 12px 26px -14px rgba(15, 23, 42, 0.16);
  --btn-glow: 0 8px 18px -8px color-mix(in oklab, var(--azure-600) 40%, transparent);
  --card-shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 10px 24px -18px rgba(15, 23, 42, 0.14);
}

/* Light mode: "white" text is body text, except on solid accent / status fills and media. */
html.light .text-white,
html.light .hover\\:text-white:hover,
html.light .group:hover .group-hover\\:text-white {
  color: var(--ink-50);
}
${whiteOn(SOLID, '#ffffff')}
/* Tints meant to be translucent (bg-violet-600/20 etc.) keep body text colour. */
${whiteOn(TINTS, 'var(--ink-50)')}
/* Glass borders and fills drawn in white become ink lines on a light page. */
html.light [class*="border-white/"] {
  border-color: var(--ink-800);
}
html.light [class*="bg-white/"]:not([class*="bg-white/9"]) {
  background-color: rgba(15, 23, 42, 0.04);
}
html.light [class*="shadow-"] {
  --tw-shadow-color: rgba(15, 23, 42, 0.08);
}

@layer base {
  html {
    -webkit-tap-highlight-color: transparent;
  }
  body {
    font-family: var(--font-sans);
    overflow-x: hidden;
    background: var(--ink-950);
    color: var(--ink-100);
  }
  ::selection {
    background: color-mix(in oklab, var(--azure-500) 30%, transparent);
  }
}

/* Plain surfaces: crisp sidebar and subtle card elevation. */
aside {
  background-color: var(--ink-900);
}

/* Smooth theme switch: colours glide instead of snapping. Off for motion-sensitive users. */
html.theme-switching *,
html.theme-switching *::before,
html.theme-switching *::after {
  transition: background-color 350ms ease, border-color 350ms ease, color 350ms ease, fill 350ms ease !important;
}

/* ---- Motion -------------------------------------------------------------------------------
   One easing everywhere: a soft ease-out so things settle instead of stopping. */
:root { --ease-out: cubic-bezier(0.22, 1, 0.36, 1); }

/* Buttons: colours glide, every enabled button sinks a little when pressed, and solid accent
   buttons rise with a soft glow on hover. */
button, a {
  transition-property: transform, background-color, border-color, color, box-shadow, opacity, filter;
  transition-duration: 200ms;
  transition-timing-function: var(--ease-out);
}
button:not(:disabled):active {
  transform: scale(0.98);
  transition-duration: 80ms;
}
:is(button, a):is([class*="bg-blue-6"], [class*="bg-violet-6"], [class*="bg-indigo-6"], [class*="bg-orange-5"], [class*="bg-pink-6"], [class*="bg-fuchsia-6"], [class*="bg-emerald-6"], [class*="bg-rose-6"]):not(:disabled):hover {
  transform: translateY(-1px);
  box-shadow: var(--btn-glow);
  filter: brightness(1.06);
}
:is(button, a):is([class*="bg-blue-6"], [class*="bg-violet-6"], [class*="bg-indigo-6"], [class*="bg-orange-5"], [class*="bg-pink-6"], [class*="bg-fuchsia-6"], [class*="bg-emerald-6"], [class*="bg-rose-6"]):not(:disabled):active {
  transform: translateY(0) scale(0.98);
  box-shadow: none;
}

/* Views fade and rise in, their sections one after another (direct children of the view). */
@keyframes rise-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: none; }
}
main > div > * {
  animation: rise-in 420ms var(--ease-out) both;
}
main > div > *:nth-child(2) { animation-delay: 50ms; }
main > div > *:nth-child(3) { animation-delay: 100ms; }
main > div > *:nth-child(4) { animation-delay: 150ms; }
main > div > *:nth-child(n + 5) { animation-delay: 200ms; }

/* Interactive lift helper for clickable cards. */
.lift {
  transition: transform 240ms var(--ease-out), box-shadow 240ms var(--ease-out), border-color 200ms ease, background-color 200ms ease;
}
.lift:hover {
  transform: translateY(-2px);
  box-shadow: var(--glow);
}

/* Fade helpers for anything that appears or disappears without Framer Motion. */
.fade-in { animation: rise-in 360ms var(--ease-out) both; }
@keyframes fade-out { to { opacity: 0; transform: translateY(-6px); } }
.fade-out { animation: fade-out 220ms ease-in both; }

/* Inputs: the focus ring grows in smoothly. */
:is(input, textarea, select) {
  transition: border-color 200ms ease, box-shadow 200ms var(--ease-out), background-color 200ms ease;
}
:is(input:not([type="range"]), textarea, select):focus {
  box-shadow: 0 0 0 3px color-mix(in oklab, var(--azure-500) 25%, transparent);
}

:focus-visible {
  outline: 2px solid var(--azure-500);
  outline-offset: 2px;
}

/* Custom subtle scrollbar */
::-webkit-scrollbar {
  width: 8px;
  height: 8px;
}
::-webkit-scrollbar-track {
  background: transparent;
}
::-webkit-scrollbar-thumb {
  background: color-mix(in oklab, var(--ink-500) 35%, transparent);
  border-radius: 9999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
::-webkit-scrollbar-thumb:hover {
  background: color-mix(in oklab, var(--ink-500) 60%, transparent);
  background-clip: padding-box;
}

@keyframes shimmer {
  0% { transform: translateX(-100%); }
  100% { transform: translateX(100%); }
}
.animate-shimmer {
  display: none;
}

/* Accent word in a headline: solid warm coral accent. */
.text-fresh {
  color: var(--coral-500);
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: 1ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 1ms !important;
  }
  button:active, button:hover, a:hover, .lift:hover { transform: none !important; }
}
`;
fs.writeFileSync(require('path').join(__dirname, '../src/app/globals.css'), css);
console.log('globals.css written', css.length, 'bytes');
