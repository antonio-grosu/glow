/** Wall-clock times in Europe/Bucharest, the festivals' time zone, whatever zone the browser is in. */
const ZONE = 'Europe/Bucharest';
const PARTS = new Intl.DateTimeFormat('en-GB', { timeZone: ZONE, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
const SHOWN = new Intl.DateTimeFormat('ro-RO', { timeZone: ZONE, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const LOCAL = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;

const pad = (n: number) => String(n).padStart(2, '0');

function wallClock(ms: number) {
  const p = Object.fromEntries(PARTS.formatToParts(ms).map((part) => [part.type, Number(part.value)]));
  return { year: p.year, month: p.month, day: p.day, hour: p.hour, minute: p.minute, second: p.second };
}

function offsetAt(ms: number): number {
  const w = wallClock(ms);
  return Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute, w.second) - Math.floor(ms / 1000) * 1000;
}

export function isoToBucharest(iso: string): string {
  const w = wallClock(Date.parse(iso));
  return `${w.year}-${pad(w.month)}-${pad(w.day)}T${pad(w.hour)}:${pad(w.minute)}`;
}

export function bucharestToIso(local: string): string | null {
  const m = LOCAL.exec(local);
  if (!m) return null;
  const wall = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
  const iso = new Date(wall - offsetAt(wall - offsetAt(wall))).toISOString();
  return isoToBucharest(iso) === local ? iso : null;
}

export const fmtBucharest = (iso: string) => SHOWN.format(Date.parse(iso));
