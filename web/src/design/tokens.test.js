import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const RAW_VALUES = [
  { problem: 'raw hex colour', pattern: /(?<![\w&])#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b/gi },
  { problem: 'pixel font size', pattern: /font-size\s*:\s*[\d.]+px/gi },
  { problem: 'pixel font size', pattern: /\bfont\s*:[^;}]*?\b[\d.]+px/gi },
  { problem: 'pixel font size', pattern: /\bfontSize\s*:\s*['"]?[\d.]+(?:px)?['"]?\s*[,}]/g },
];

/** Every raw colour or pixel font size in `source`, as "<problem>: <text>". */
function rawValuesIn(source) {
  return RAW_VALUES.flatMap(({ problem, pattern }) => [...source.matchAll(pattern)].map((match) => `${problem}: ${match[0]}`));
}

const DESIGN_FILES = import.meta.glob(['./**/*.{css,ts,tsx}', '../e/fan.css', '../e/screens/staff/staff.css', '../e/screens/staff/{Queue,Events,EventForm,ReferenceUpload,Redeem,Insights,Choir}.tsx', '../e/App.tsx', '../e/BeforeAfter.tsx', '../e/BackupNotice.tsx', '../e/Celebration.tsx', '../e/screens/{Login,Clips,Upload,Perks,Studio,Result,PlanReasons}.tsx', '../e/core/CoreStudio.tsx', '!./tokens.css', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true });
const DESIGN_SOURCES = Object.fromEntries(Object.keys(DESIGN_FILES).map((file) => [file, readFileSync(new URL(file, import.meta.url), 'utf8')]));


describe('design tokens check', () => {
  it('finds raw hex colours and pixel font sizes in CSS and in React styles', () => {
    expect(rawValuesIn('.a { color: #19ff3c; background: #fff; }')).toEqual(['raw hex colour: #19ff3c', 'raw hex colour: #fff']);
    expect(rawValuesIn('.a { font-size: 14px; } .b { font: 600 12.5px/1 var(--font-text); }')).toHaveLength(2);
    expect(rawValuesIn("<i style={{ fontSize: 14 }} /> <b style={{ fontSize: '12px' }} />")).toHaveLength(2);
  });

  it('lets tokens, ids and links through', () => {
    expect(rawValuesIn(".a { color: var(--color-text); font: 600 var(--text-sm) / 1 var(--font-text); width: 480px; } #root {} <a href='#/clips'>&#123;</a>")).toEqual([]);
    expect(rawValuesIn("<i style={{ fontSize: 'var(--text-lg)' }} />")).toEqual([]);
  });

  it('design components and migrated fan screens use tokens only', () => {
    expect(Object.keys(DESIGN_SOURCES).length).toBeGreaterThan(5);
    expect(Object.entries(DESIGN_SOURCES).filter(([, source]) => !source.length).map(([file]) => file)).toEqual([]);
    const found = Object.entries(DESIGN_SOURCES).flatMap(([file, source]) => rawValuesIn(source).map((value) => `${file}: ${value}`));
    expect(found).toEqual([]);
  });
});
