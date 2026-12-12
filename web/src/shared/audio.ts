/** Live audio level from a <video>, so visuals react to the fan's real sound (screams, the drop). */
let ctx: AudioContext | null = null;
const nodes = new WeakMap<HTMLMediaElement, AnalyserNode>();

export function analyserFor(el: HTMLMediaElement): AnalyserNode | null {
  try {
    ctx ??= new AudioContext();
    if (ctx.state === 'suspended') void ctx.resume();
    let a = nodes.get(el);
    if (!a) {
      const src = ctx.createMediaElementSource(el);
      a = ctx.createAnalyser();
      a.fftSize = 1024; a.smoothingTimeConstant = 0.6;
      src.connect(a); a.connect(ctx.destination);
      nodes.set(el, a);
    }
    return a;
  } catch { return null; }
}

const buf = new Float32Array(1024);
const fbuf = new Uint8Array(512);
/** RMS 0..1 (roughly) and a crude "scream band" (1-3 kHz) energy 0..1. */
export function levels(a: AnalyserNode | null) {
  if (!a) return { rms: 0, high: 0, low: 0 };
  a.getFloatTimeDomainData(buf);
  let s = 0; for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
  a.getByteFrequencyData(fbuf);
  const bin = (hz: number) => Math.round((hz / (a.context.sampleRate / 2)) * fbuf.length);
  const avg = (lo: number, hi: number) => { let t = 0; for (let i = bin(lo); i < bin(hi); i++) t += fbuf[i]; return t / Math.max(1, bin(hi) - bin(lo)) / 255; };
  return { rms: Math.min(1, Math.sqrt(s / buf.length) * 2.2), high: avg(900, 3000), low: avg(30, 160) };
}
