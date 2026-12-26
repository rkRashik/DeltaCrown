// Organizer workspace (TOC) stylesheet: npm run build-toc-css -> static/dist/toc.css
const token = (name) => `color-mix(in srgb, var(--ws-${name}) calc(<alpha-value> * 100%), transparent)`;

/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './templates/tournaments/toc/**/*.html',
    './static/tournaments/toc/js/*.js',
    './static/tournaments/js/results-achievements-engine.js',
    './static/tournaments/js/rich-text-editor.js',
  ],
  darkMode: ['selector', '[data-workspace-theme="dark"]'],
  theme: {
    extend: {
      fontFamily: { sans: ['Inter', 'system-ui', 'sans-serif'] },
      colors: {
        theme: { DEFAULT: token('gold'), muted: token('amber-bg'), surface: token('raised'), border: token('border'), dark: token('gold') },
        accent: token('accent'),
        onaccent: token('on-accent'),
        scrim: 'rgb(12 12 11 / .55)',
        dc: {
          bg: token('canvas'), surface: token('surface'), panel: token('raised'),
          border: token('border'), borderLight: token('border'),
          text: token('muted'), textBright: token('ink'),
          danger: token('red'), dangerBg: token('red-bg'),
          warning: token('warning'), warningBg: token('warning-bg'),
          success: token('green'), successBg: token('green-bg'),
          info: token('blue'), infoBg: token('blue-bg'),
        },
      },
      boxShadow: { pop: 'var(--ws-shadow)' },
    },
  },
};
