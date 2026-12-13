import { Choir } from './screens/staff/Choir';
import { SimulatedBadge } from '../design/SimulatedBadge';
import './fan.css';
import { createContext, useContext, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { Universe, type Shot } from './universe';
import { CoreWorld } from './core/world';
import { useRoute, go } from '../shared/router';
import { useStore, setState } from '../shared/store';
import { type FestivalId } from '../shared/data';
import { canOpen, initialsOf, redirectFor, restoreSession, signOut } from '../shared/auth';
import { Login } from './screens/Login';
import { ResetPassword } from './screens/ResetPassword';
import { screenFor } from '../shared/auth';
import { Terms } from './screens/Terms';
import { mustAcceptTerms } from '../shared/terms';
import { Clips } from './screens/Clips';
import { Upload } from './screens/Upload';
import { Studio } from './screens/Studio';
import { Crew } from './screens/Crew';
import { Join } from './screens/Join';
import { Perks } from './screens/Perks';
import { CelebrationHost } from './Celebration';
import { TikTokControl, TikTokReturn } from './TikTokControl';
import { Insights } from './screens/staff/Insights';
import { Events } from './screens/staff/Events';
import { Queue } from './screens/staff/Queue';
import { Redeem } from './screens/staff/Redeem';

const Ctx = createContext<Universe | null>(null);
export const useUniverse = () => useContext(Ctx);
const CoreCtx = createContext<CoreWorld | null>(null);
/** GLOW's core: the living planet where clips are edited (from concept A). */
export const useCore = () => useContext(CoreCtx);
const CELEBRATE_ON = new Set(['clips', 'upload', 'crew', 'perks']);
export const skinOf = (f: FestivalId) => (f === 'beachplease' ? 'bp' : 'nibiru');

export function App() {
  const route = useRoute();
  const user = useStore((s) => s.user);
  const authChecked = useStore((s) => s.authChecked);
  const festival = useStore((s) => s.festival);
  const canvas = useRef<HTMLCanvasElement>(null);
  const labels = useRef<HTMLDivElement>(null);
  const [uni, setUni] = useState<Universe | null>(null);
  const [resultMode, setResultMode] = useState(false);
  const coreCanvas = useRef<HTMLCanvasElement>(null);
  const coreLabels = useRef<HTMLDivElement>(null);
  const [core, setCore] = useState<CoreWorld | null>(null);
  const [coreOn, setCoreOn] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false);
  useEffect(() => {
    const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!preference) return;
    const update = () => setReducedMotion(preference.matches);
    preference.addEventListener('change', update);
    return () => preference.removeEventListener('change', update);
  }, []);

  useEffect(() => {
    const u = new Universe(canvas.current!, labels.current!);
    setUni(u);
    // the core is built once (shaders compiled while hidden), then sleeps until the studio
    const c = new CoreWorld(coreCanvas.current!, coreLabels.current!);
    c.setLayout('studio'); setCore(c);
    const id = window.setTimeout(() => c.pause(), 700);
    return () => { window.clearTimeout(id); u.dispose(); c.dispose(); };
  }, []);

  useEffect(() => { void restoreSession(); }, []);
  useEffect(() => {
    const target = user && redirectFor(user, route);
    if (target) go(target);
  }, [user, route]);
  const screen = screenFor(user, authChecked, route);
  // the terms first (screenFor): without the top bar, so nothing else opens until they are accepted (US-17)
  const termsFirst = mustAcceptTerms(user);
  useEffect(() => { uni?.setSkin(skinOf(festival)); core?.setSkin(skinOf(festival)); }, [uni, core, festival]);
  useEffect(() => {
    if (!uni) return;
    void festival;
    const map: Record<string, Shot> = { login: 'login', reset: 'login', terms: 'overview', clips: 'clips', upload: 'upload', studio: 'studio', result: 'result', crew: 'clips', join: 'clips', perks: 'overview', staff: 'overview' };
    if (screen === 'result') uni.setShot('result'); else if (screen !== 'upload' && screen !== 'studio') uni.setShot(map[screen] ?? 'overview');
    if (screen !== 'studio') uni.setLabelMode(screen === 'result' || screen === 'staff' || screen === 'perks' || screen === 'terms' ? 'none' : 'all');
    if (screen !== 'studio') { uni.setActive(null); uni.setBusy(false); uni.setPanelRect(null); }
    if (screen !== 'login') uni.onBodyClick = null;
  }, [uni, screen, resultMode, festival]);
  useEffect(() => { if (screen !== 'studio') setResultMode(false); }, [screen]);
  const universeVisible = (!reducedMotion && screen === 'login') || (screen === 'studio' && !resultMode);
  const fanScreen = ['login', 'clips', 'upload', 'studio', 'result', 'perks'].includes(screen);
  useEffect(() => {
    if (!uni) return;
    if (universeVisible && !coreOn) uni.resume(); else uni.pause();
  }, [uni, universeVisible, coreOn]);

  return (
    <div className="e-root" data-fan={fanScreen ? '1' : undefined} data-universe={universeVisible ? '1' : undefined} data-skin={skinOf(festival)} data-screen={screen} data-choir={route.choir || screen === 'staff' && route.param === 'choir' ? '1' : undefined} data-result={screen === 'result' || resultMode ? '1' : undefined} data-core={coreOn ? '1' : undefined}>
      <div className="e-stage"><canvas ref={canvas} /><div className="e-labels" ref={labels} /></div>
      <div className="core-stage" aria-hidden={!coreOn}><canvas ref={coreCanvas} /><div className="core-labels" ref={coreLabels} /></div>
      <div className="e-vignette" />
      <Ctx.Provider value={uni}><CoreCtx.Provider value={core}>
        {user && !termsFirst && screen !== 'login' && screen !== 'reset' && screen !== 'boot' && <TopBar screen={screen} page={route.param} />}
        <main className="e-screen" key={screen === 'terms' ? screen : screen + (route.param ?? '')}>
          {screen === 'login' && <Login />}
          {screen === 'reset' && <ResetPassword token={route.param} />}
          {screen === 'terms' && <Terms gate={termsFirst} />}
          {screen === 'clips' && <Clips />}
          {screen === 'upload' && <Upload />}
          {(screen === 'studio' || screen === 'result') && <Studio clipId={route.param ?? 'fan_01'} startInResult={screen === 'result'} onResult={setResultMode} onCore={setCoreOn} />}
          {screen === 'crew' && <Crew crewId={route.param} />}
          {screen === 'join' && <Join code={route.param} />}
          {screen === 'perks' && <Perks perkId={route.param} />}
          {screen === 'staff' && route.param === 'insights' && <Insights />}
          {screen === 'staff' && route.param === 'choir' && <Choir />}
          {screen === 'staff' && route.param === 'events' && <Events />}
          {screen === 'staff' && route.param === 'clips' && <Queue />}
          {screen === 'staff' && route.param === 'redeem' && <Redeem />}
        </main>
        <TikTokReturn />
        <CelebrationHost userId={user?.role === 'fan' && CELEBRATE_ON.has(screen) ? user.id : null} />
      </CoreCtx.Provider></Ctx.Provider>
    </div>
  );
}

export function SkinSwitch() {
  const festival = useStore((s) => s.festival);
  const isBp = festival === 'beachplease';
  const opts: { id: FestivalId; label: string; mark: ReactNode }[] = [
    { id: 'beachplease', label: 'Beach, Please!', mark: <svg width="10" height="9" viewBox="0 0 11 10"><polygon points="0,0 11,0 5.5,10" fill="currentColor" /></svg> },
    { id: 'galaxia', label: 'NIBIRU', mark: <i className="mk-planet" /> },
  ];
  return (
    <div className="skin" role="tablist" aria-label="Festival">
      {opts.map((o) => (
        <button key={o.id} role="tab" aria-selected={(o.id === 'beachplease') === isBp} onClick={() => setState({ festival: o.id })}>{o.mark}<span>{o.label}</span></button>
      ))}
    </div>
  );
}

const STAFF_NAV = [['clips', 'De revizuit'], ['redeem', 'Validează perk'], ['insights', 'Ce funcționează'], ['events', 'Evenimente'], ['choir', 'CHOIR']] as const;

function TopBar({ screen, page }: { screen: string; page?: string }) {
  const [accountOpen, setAccountOpen] = useState(false);
  const festival = useStore((s) => s.festival);
  const user = useStore((s) => s.user);
  const demo = useStore((s) => s.demo);
  const leave = () => signOut(demo).then(() => go('/login'), () => go('/login'));
  const nav = useRef<HTMLElement>(null);
  // On a narrow screen the nav scrolls sideways: bring the current page's item into view (only the nav moves).
  useEffect(() => {
    const el = nav.current, on = el?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!el || !on) return;
    const box = el.getBoundingClientRect(), item = on.getBoundingClientRect();
    if (item.left < box.left) el.scrollLeft -= box.left - item.left;
    else if (item.right > box.left + el.clientWidth) el.scrollLeft += item.right - box.left - el.clientWidth;
  }, [screen, page, user?.role]);
  return (
    <header className="bar">
      <button className="brand" onClick={() => go('/clips')} aria-label="GLOW, clipurile mele">
        <span className="brand-star" />
        <span className="brand-word">GLOW</span>
        <span className="brand-sub">{festival === 'beachplease' ? 'Beach, Please! 2027' : 'NIBIRU 2027'}</span>
      </button>
      <nav ref={nav} className="nav" aria-label="Navigare principală">
        {user?.role === 'staff'
          ? STAFF_NAV.map(([k, l]) => <button key={k} className={page === k ? 'on' : ''} aria-current={page === k ? 'page' : undefined} onClick={() => go(`/staff/${k}`)}>{l}</button>)
          : ([['clips', 'Clipurile mele', '/clips'], ['upload', 'Clip nou', '/upload'], ['crew', 'Crew', '/crew'], ['perks', 'Perks', '/perks'], ['studio', 'Studio', '/studio/fan_01']] as const).map(([k, l, p]) => {
            const on = screen === k || (k === 'studio' && screen === 'result');
            return <button key={k} className={on ? 'on' : ''} aria-current={on ? 'page' : undefined} onClick={() => go(p)}>{l}</button>;
          })}
      </nav>
      <button className="account-toggle" aria-expanded={accountOpen} aria-controls="account-controls" onClick={() => setAccountOpen((open) => !open)}>Cont și festival</button>
      <div id="account-controls" className="bar-right" data-open={accountOpen ? '1' : undefined}>
        <SkinSwitch />
        {demo && <SimulatedBadge />}
        <TikTokControl />
        {!!user?.badges?.length && (
          <button className="badge-chip" title={user.badges.map((b) => b.title).join(', ')} aria-label={`Insignele tale: ${user.badges.map((b) => b.title).join(', ')}`} onClick={() => go('/perks')}>★ {user.badges.length}</button>
        )}
        {!demo && <a className="bar-terms" href="#/terms" aria-current={screen === 'terms' ? 'page' : undefined}>Termeni</a>}
        <button className="avatar" title="Ieși" aria-label="Ieși din cont" onClick={leave}>{user && initialsOf(user)}</button>
      </div>
    </header>
  );
}

/** A HUD frame: thin border, corner brackets, a mono header with a code on the right. */
export function Hud({ title, code, children, className = '', style }: { title?: string; code?: string; children: ReactNode; className?: string; style?: CSSProperties }) {
  return (
    <section className={`hud ${className}`} style={style}>
      <i className="c tl" /><i className="c tr" /><i className="c bl" /><i className="c br" />
      {title && <header className="hud-h"><span>{title}</span>{code && <em>{code}</em>}</header>}
      {children}
    </section>
  );
}
