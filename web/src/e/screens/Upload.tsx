import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { GALLERY, SET } from '../../shared/data';
import { mediaUrl, posterUrl } from '../../shared/media';
import { go } from '../../shared/router';
import { setState, useStore } from '../../shared/store';
import { fmtDur } from '../../shared/format';

const DUR: Record<string, number> = { fan_01: 24, fan_02: 20, fan_03: 10.4, fan_04: 10.4, fan_05: 10.4, fan_06: 10.4 };
const TIME: Record<string, string> = { fan_01: '00:41', fan_02: '00:42', fan_03: '00:44', fan_04: '00:44', fan_05: '00:44', fan_06: '00:44' };

/** Launch a clip: GLOW reads the phone's time + the stage schedule and flies to the festival planet where it was filmed. */
export function Upload() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const [sel, setSel] = useState<string | null>(null);
  const [local, setLocal] = useState<{ url: string; name: string } | null>(null);
  const [drag, setDrag] = useState(false);
  const [tag, setTag] = useState({ x: -999, y: -999 });
  const [blur, setBlur] = useState(true);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => { uni?.setShot(sel ? 'upload-focus' : 'upload'); }, [uni, sel, festival]);
  useEffect(() => {
    if (!sel || !uni) return;
    let raf = 0; const f = () => { const s = uni.screenOf(uni.home); setTag({ x: s.x, y: s.y }); raf = requestAnimationFrame(f); };
    f(); return () => cancelAnimationFrame(raf);
  }, [sel, uni]);

  const pick = (id: string) => { setSel(id); setLocal(null); uni?.pulse(0.7); };
  const onFile = (f?: File | null) => { if (!f) return; setLocal({ url: URL.createObjectURL(f), name: f.name }); setSel('fan_01'); uni?.pulse(0.9); };
  const start = () => { if (!sel) return; setState({ selected: sel, localFile: local?.url ?? null, localName: local?.name ?? null }); go(`/studio/${sel}`); };

  return (
    <div className={`upload ${sel ? 'has-sel' : ''} ${drag ? 'drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={(e) => { e.preventDefault(); setDrag(false); onFile(e.dataTransfer.files?.[0]); }}>
      {!sel ? (
        <>
          <div className="up-title">
            <span className="kicker">Clip nou</span>
            <h1 className="title-l">Lansează un clip în univers.</h1>
            <p>GLOW îl duce singur la planeta unde l-ai filmat: ora din telefon + programul scenelor.</p>
          </div>
          <div className="drop-hint" onClick={() => file.current?.click()}>
            <span className="ring" /><b>Trage un video oriunde pe ecran</b><u>sau caută în fișiere</u>
          </div>
          <Hud title="Galeria telefonului · azi noapte" code="6 video" className="gallery">
            <div className="gal-row">
              {GALLERY.map((id, i) => (
                <button key={id} className="gal" onClick={() => pick(id)} style={{ animationDelay: `${0.1 + i * 0.05}s` }}>
                  <img src={posterUrl(id)} alt="" /><span className="g-t">{TIME[id]}</span><span className="g-d">{fmtDur(DUR[id])}</span>
                </button>
              ))}
            </div>
          </Hud>
        </>
      ) : (
        <>
          <div className="detected" style={{ left: tag.x, top: tag.y }}>
            <span className="d-line" />
            <span className="d-chip"><i />DETECTAT · {festival === 'beachplease' ? 'Beach, Please!' : 'NIBIRU'} · {SET.night} · {SET.stage}</span>
          </div>
          <div className="sel-clip">
            <div className="holo-mini">{local ? <video src={local.url} muted autoPlay loop playsInline /> : <video src={mediaUrl(sel)} poster={posterUrl(sel)} muted autoPlay loop playsInline />}</div>
            <span className="fname">{local ? local.name : `VID_2027_0710_${TIME[sel].replace(':', '')}.mp4`}</span>
          </div>
          <Hud title="Ce știe deja GLOW" code="SYNC · pre-scan" className="found">
            <dl>
              <div><dt>Filmat</dt><dd>10 iulie 2027 · {TIME[sel]}</dd></div>
              <div><dt>Unde</dt><dd>Costinești · {SET.stage}</dd></div>
              <div><dt>Planeta</dt><dd>{festival === 'beachplease' ? 'Beach, Please!' : 'NIBIRU'} · {SET.night}</dd></div>
              <div><dt>Pe scenă</dt><dd>{SET.artist} <small>din program · SYNC confirmă la montaj</small></dd></div>
              <div><dt>Durată</dt><dd>{fmtDur(DUR[sel])} · vertical</dd></div>
            </dl>
            <label className="tg"><input type="checkbox" checked={blur} onChange={(e) => setBlur(e.target.checked)} /><span />Estompează fețele străinilor<small>în curând</small></label>
            <label className="tg"><input type="checkbox" checked readOnly /><span />Sunetul rămâne al tău<small>nimic fals</small></label>
          </Hud>
          <div className="launch">
            <button className="lnk" onClick={() => { setSel(null); setLocal(null); }}>Alt clip</button>
            <button className="btn launch-btn" onClick={start}>GLOW it</button>
            <span className="kicker">~25 s · 4 sonde</span>
          </div>
        </>
      )}
      <input ref={file} type="file" accept="video/*" hidden onChange={(e) => onFile(e.target.files?.[0])} />
    </div>
  );
}
