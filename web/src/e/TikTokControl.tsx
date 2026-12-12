import { useEffect, useState } from 'react';
import { errorCopy } from '../shared/errors';
import { getState, setState, useStore } from '../shared/store';
import { disconnectTikTok, returnNote, startConnect, type ReturnNote } from '../shared/tiktok';
import { hashQuery } from '../shared/router';

/** The fan's TikTok connection in the top bar: connect, reconnect when it expired, or see it and disconnect. */
export function TikTokControl() {
  const connection = useStore((s) => (s.user?.role === 'fan' ? s.user.tiktok ?? null : null));
  const [open, setOpen] = useState(false);
  const [leaving, setLeaving] = useState<'idle' | 'confirm' | 'sending' | string>('idle');
  if (!connection?.available) return null;
  if (!connection.connected) return <button className="tiktok-chip" onClick={startConnect}>Conectează TikTok</button>;
  if (connection.status === 'expired') return <button className="tiktok-chip warn" onClick={startConnect}>Reconectează TikTok</button>;

  const disconnect = async () => {
    setLeaving('sending');
    try {
      await disconnectTikTok();
      const user = getState().user;
      if (user?.tiktok) setState({ user: { ...user, tiktok: { ...user.tiktok, connected: false, display_name: null, status: null } } });
      setOpen(false);
      setLeaving('idle');
    } catch (error) {
      setLeaving(errorCopy(error));
    }
  };
  return (
    <div className="tiktok-wrap">
      <button className="tiktok-chip on" aria-expanded={open} title={`TikTok: ${connection.display_name ?? ''}`} aria-label={`TikTok conectat ca ${connection.display_name ?? ''}${connection.demo ? ', DEMO' : ''}`}
        onClick={() => { setOpen(!open); setLeaving('idle'); }}>
        ♪ TikTok{connection.demo && <em>DEMO</em>}
      </button>
      {open && (
        <div className="tiktok-menu" role="dialog" aria-label="Contul TikTok">
          <p>TikTok conectat ca <b>{connection.display_name}</b>.{connection.demo && ' Conectare DEMO: postările tale apar „verificat · DEMO”, dar nu sunt verificate cu adevărat, iar cifrele rămân simulate.'}</p>
          {leaving === 'idle' && <button className="btn-o" onClick={() => setLeaving('confirm')}>Deconectează TikTok</button>}
          {leaving !== 'idle' && (
            <>
              <p>Deconectezi TikTok? Postările tale rămân legate, dar neverificate.</p>
              <button className="btn-o" disabled={leaving === 'sending'} onClick={() => void disconnect()}>{leaving === 'sending' ? 'Se deconectează…' : 'Da, deconectează'}</button>
              <button className="lnk" onClick={() => setLeaving('idle')}>Renunță</button>
              {leaving !== 'confirm' && leaving !== 'sending' && <p className="post-error" role="alert">{leaving}</p>}
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** The message on coming back from "Conectează TikTok", shown once; the ?tiktok=… is then taken off the address. */
export function TikTokReturn() {
  const connection = useStore((s) => s.user?.tiktok ?? null);
  const authChecked = useStore((s) => s.authChecked);
  const [note, setNote] = useState<ReturnNote | null>(null);
  useEffect(() => {
    if (!authChecked) return;
    const found = returnNote(hashQuery(location.hash), connection);
    if (!found) return;
    setNote(found);
    history.replaceState(null, '', `${location.pathname}${location.search}${location.hash.split('?')[0]}`);
  }, [authChecked, connection]);
  useEffect(() => {
    if (!note) return;
    const id = window.setTimeout(() => setNote(null), 6000);
    return () => window.clearTimeout(id);
  }, [note]);
  if (!note) return null;
  return (
    <div className={`toast ${note.kind}`} role="status">
      <span>{note.text}</span>
      <button className="lnk" aria-label="Închide" onClick={() => setNote(null)}>×</button>
    </div>
  );
}
