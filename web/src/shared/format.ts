export const fmtT = (s: number) => { const m = Math.floor(s / 60); const r = s - m * 60; return `${m}:${r.toFixed(1).padStart(4, '0')}`; };
export const fmtViews = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace('.0', '')}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1).replace('.0', '')}K` : `${n}`).replace('.', ',');
export const fmtDur = (s: number) => `0:${Math.round(s).toString().padStart(2, '0')}`;
