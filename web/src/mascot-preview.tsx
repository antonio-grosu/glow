/**
 * Preview of GLOW's mascot (web/mascot.html, dev server only): a blank page with <Mascot /> and buttons for its
 * moods. The URL can preset everything, for screenshots: ?mood=celebrate&bg=light&size=96.
 */
import { createRoot } from 'react-dom/client';
import { useEffect, useState } from 'react';
import { Mascot, type MascotMood } from './e/mascot/Mascot';

const q = new URLSearchParams(location.search);
const MOODS: MascotMood[] = ['walk', 'idle', 'celebrate'];
const SIZES = [64, 80, 112];

function Preview() {
  const [mood, setMood] = useState<MascotMood>((MOODS as string[]).includes(q.get('mood') ?? '') ? (q.get('mood') as MascotMood) : 'walk');
  const [light, setLight] = useState(q.get('bg') === 'light');
  const [size, setSize] = useState(Number(q.get('size')) || 80);
  const [reduced, setReduced] = useState(() => matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(() => {
    const mq = matchMedia('(prefers-reduced-motion: reduce)');
    const on = () => setReduced(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);

  const ink = light ? '#140c26' : '#eef0f7';
  const button = (on: boolean) => ({
    font: '600 13px/1 system-ui, sans-serif', padding: '10px 14px', borderRadius: 999, cursor: 'pointer',
    border: `1px solid ${on ? '#5cf0ff' : light ? 'rgba(20,12,38,.25)' : 'rgba(238,240,247,.25)'}`,
    background: on ? 'rgba(92,240,255,.18)' : 'transparent', color: ink,
  });
  return (
    <div style={{ minHeight: '100vh', background: light ? '#f4f1ea' : '#04050b', color: ink, font: '15px/1.5 system-ui, sans-serif', padding: '28px 20px', boxSizing: 'border-box' }}>
      <h1 style={{ font: '700 22px/1.2 system-ui, sans-serif', margin: '0 0 6px' }}>Glow the crab: preview</h1>
      <p style={{ margin: '0 0 18px', opacity: 0.7, maxWidth: '52ch' }}>
        The Perks page mascot. Tap the crab to make it celebrate. Reduced motion is {reduced ? 'on: it stands still' : 'off'}.
      </p>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
        {MOODS.map((m) => <button key={m} style={button(mood === m)} onClick={() => setMood(m)}>{m}</button>)}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        <button style={button(light)} onClick={() => setLight(!light)}>{light ? 'light' : 'dark'} background</button>
        {SIZES.map((s) => <button key={s} style={button(size === s)} onClick={() => setSize(s)}>{s} px</button>)}
      </div>
      <Mascot mood={mood} size={size} />
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<Preview />);
