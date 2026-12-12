import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { FESTIVAL, FESTIVALS, type FestivalId } from '../../shared/data';
import { codeCopy, errorCopy } from '../../shared/errors';
import { asFollowed, fetchFollowed, followTikTok, unfollow, withFollowedPage, type FollowedPost } from '../../shared/followed';
import { fmtViews } from '../../shared/format';
import { tiktokLinkIn } from '../../shared/posts';
import { useStore } from '../../shared/store';
import type { Snapshot } from '../../shared/stats';
import { PostStats } from './PostStats';

export type Followed =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; posts: FollowedPost[]; next: string | null };

/** The TikToks the fan follows without GLOW, loaded with "Clipurile mele" so the filter can show how many. */
export function useFollowed() {
  const [followed, setFollowed] = useState<Followed>({ kind: 'loading' });
  const load = useCallback(async () => {
    setFollowed({ kind: 'loading' });
    try {
      const page = await fetchFollowed();
      setFollowed({ kind: 'ready', posts: page.posts, next: page.next });
    } catch (error) {
      setFollowed({ kind: 'error', message: errorCopy(error) });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return { followed, setFollowed, load };
}

/** "Postări fără GLOW": follow a festival TikTok made without GLOW, see its numbers, stop following it. */
export function FollowedView({ followed, setFollowed, load }: ReturnType<typeof useFollowed>) {
  const [openId, setOpenId] = useState<string | null>(null);
  const [more, setMore] = useState<'idle' | 'loading' | string>('idle');
  const posts = followed.kind === 'ready' ? followed.posts : [];
  const open = posts.find((p) => p.id === openId) ?? null;

  const added = (post: FollowedPost) => {
    setFollowed((f) => (f.kind === 'ready' ? { ...f, posts: [post, ...f.posts] } : f));
    setOpenId(post.id);
  };
  const numbers = useCallback((id: string, latest: Snapshot | null) => {
    if (!latest) return;
    setFollowed((f) => (f.kind === 'ready' ? { ...f, posts: f.posts.map((p) => (p.id === id ? { ...p, latest, source: latest.source } : p)) } : f));
  }, [setFollowed]);
  const removed = (id: string) => {
    setFollowed((f) => (f.kind === 'ready' ? { ...f, posts: f.posts.filter((p) => p.id !== id) } : f));
    setOpenId(null);
  };
  const loadMore = async () => {
    if (followed.kind !== 'ready' || !followed.next) return;
    setMore('loading');
    try {
      const page = await fetchFollowed(followed.next);
      setFollowed((f) => (f.kind === 'ready' ? { kind: 'ready', posts: withFollowedPage(f.posts, page.posts), next: page.next } : f));
      setMore('idle');
    } catch (error) {
      setMore(errorCopy(error));
    }
  };

  return (
    <div className="followed">
      <FollowForm onAdded={added} />
      {followed.kind === 'loading' && <p className="clips-state" role="status">Se încarcă postările…</p>}
      {followed.kind === 'error' && (
        <div className="clips-state" role="alert">
          <p>Nu am putut încărca postările. {followed.message}</p>
          <button className="btn-o" onClick={() => void load()}>Încearcă din nou</button>
        </div>
      )}
      {followed.kind === 'ready' && !posts.length && <p className="crew-empty">Nu urmărești încă nicio postare fără GLOW.</p>}
      {open && <FollowedDetail key={open.id} post={open} onNumbers={numbers} onRemoved={() => removed(open.id)} />}
      {posts.length > 0 && (
        <ul className="followed-list">
          {posts.map((post) => (
            <li key={post.id}>
              <button className={post.id === openId ? 'on' : ''} aria-current={post.id === openId} onClick={() => setOpenId(post.id)}>
                {post.thumbnail_url ? <img src={post.thumbnail_url} alt="" /> : <span className="card-blank" />}
                <span className="followed-info">
                  <em className="post-tag">fără GLOW</em>
                  <b>{post.author_name ? `@${post.author_name}` : 'Postare TikTok'}</b>
                  <span>{FESTIVAL[post.festival]?.name ?? post.festival}</span>
                  <span>{post.latest ? `${fmtViews(post.latest.views)} vizualizări · ${fmtViews(post.latest.shares)} distribuiri` : 'fără cifre încă'}{post.latest?.source === 'simulated' && <em> simulat</em>}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {followed.kind === 'ready' && followed.next && (
        <div className="clips-more">
          <button className="btn-o" disabled={more === 'loading'} onClick={() => void loadMore()}>{more === 'loading' ? 'Se încarcă…' : 'Mai multe'}</button>
          {more !== 'idle' && more !== 'loading' && <span role="alert">{more}</span>}
        </div>
      )}
    </div>
  );
}

function FollowForm({ onAdded }: { onAdded: (post: FollowedPost) => void }) {
  const current = useStore((s) => s.festival);
  const [text, setText] = useState('');
  const [festival, setFestival] = useState<FestivalId>(current);
  const [state, setState] = useState<'idle' | 'sending' | string>('idle');
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!tiktokLinkIn(text)) return setState(codeCopy('not_a_tiktok_video') ?? 'Nu e un link de video TikTok.');
    setState('sending');
    try {
      onAdded(asFollowed(await followTikTok(text, festival)));
      setText('');
      setState('idle');
    } catch (error) {
      setState(errorCopy(error));
    }
  };
  return (
    <form className="crew-form followed-form" onSubmit={(e) => void submit(e)}>
      <label htmlFor="follow-url">Urmărește un TikTok postat fără GLOW</label>
      <input id="follow-url" value={text} placeholder="https://www.tiktok.com/@…/video/…" autoComplete="off" onChange={(e) => { setText(e.target.value); setState('idle'); }} />
      <label htmlFor="follow-festival">Festivalul</label>
      <select id="follow-festival" className="up-select" value={festival} onChange={(e) => setFestival(e.target.value as FestivalId)}>
        {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
      </select>
      <button className="btn-o" type="submit" disabled={state === 'sending' || !text.trim()}>{state === 'sending' ? 'Se verifică…' : 'Urmărește'}</button>
      <p className="post-note">Doar pentru statistici: postările fără GLOW nu contează la perks.</p>
      {state !== 'idle' && state !== 'sending' && <p className="post-error" role="alert">{state}</p>}
    </form>
  );
}

function FollowedDetail({ post, onNumbers, onRemoved }: { post: FollowedPost; onNumbers: (id: string, latest: Snapshot | null) => void; onRemoved: () => void }) {
  const onLatest = useCallback((latest: Snapshot | null) => onNumbers(post.id, latest), [onNumbers, post.id]);
  const [leaving, setLeaving] = useState<'idle' | 'confirm' | 'sending' | string>('idle');
  const stop = async () => {
    setLeaving('sending');
    try {
      await unfollow(post.id);
      onRemoved();
    } catch (error) {
      setLeaving(errorCopy(error));
    }
  };
  return (
    <section className="followed-detail" aria-label="Postarea urmărită">
      <PostStats clipId={null} post={post} onLatest={onLatest} />
      <div className="crew-actions">
        <a className="lnk" href={post.url} target="_blank" rel="noopener noreferrer">Deschide pe TikTok</a>
        {leaving === 'idle' && <button className="lnk" onClick={() => setLeaving('confirm')}>Nu mai urmări</button>}
      </div>
      {leaving !== 'idle' && (
        <div className="post-confirm" role="alertdialog" aria-label="Nu mai urmări">
          <span>Nu mai urmărești postarea? GLOW nu-i mai ia cifrele.</span>
          <button className="btn-o" disabled={leaving === 'sending'} onClick={() => void stop()}>{leaving === 'sending' ? 'Se oprește…' : 'Da, nu mai urmări'}</button>
          <button className="lnk" onClick={() => setLeaving('idle')}>Renunță</button>
          {leaving !== 'confirm' && leaving !== 'sending' && <span className="post-error" role="alert">{leaving}</span>}
        </div>
      )}
    </section>
  );
}
