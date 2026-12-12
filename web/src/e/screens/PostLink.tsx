import { useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../shared/api';
import { fetchClip } from '../../shared/clips';
import { codeCopy, errorCopy } from '../../shared/errors';
import { linkPost, tiktokLinkIn, unlinkPost, type Post } from '../../shared/posts';
import { useStore } from '../../shared/store';
import { verification } from '../../shared/tiktok';

type Linked = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; post: Post | null; poster: string | null };
type Sending = { kind: 'idle' } | { kind: 'sending' } | { kind: 'failed'; message: string; retry: boolean };

/** "Ai postat clipul?": the fan pastes the link of the TikTok post they made themselves. GLOW never posts (Q6). */
export function PostLink({ clipId, onPost }: { clipId: string; onPost: (post: Post | null) => void }) {
  const [linked, setLinked] = useState<Linked>({ kind: 'loading' });
  const post = linked.kind === 'ready' ? linked.post : null;
  useEffect(() => { onPost(post); }, [post, onPost]);
  useEffect(() => {
    let active = true;
    fetchClip(clipId).then(
      (clip) => { if (active) setLinked({ kind: 'ready', post: clip.posts[0] ?? null, poster: clip.poster_url }); },
      (error: unknown) => { if (active) setLinked({ kind: 'error', message: errorCopy(error) }); },
    );
    return () => { active = false; };
  }, [clipId]);

  if (linked.kind === 'loading') return <p className="post-note" role="status">Se verifică postarea…</p>;
  if (linked.kind === 'error') return <p className="post-note" role="alert">{linked.message}</p>;
  const set = (post: Post | null) => setLinked({ ...linked, post });
  return linked.post
    ? <LinkedPost clipId={clipId} post={linked.post} poster={linked.poster} onUnlinked={() => set(null)} />
    : <LinkForm clipId={clipId} onLinked={set} />;
}

function LinkForm({ clipId, onLinked }: { clipId: string; onLinked: (post: Post) => void }) {
  const [text, setText] = useState('');
  const [sending, setSending] = useState<Sending>({ kind: 'idle' });
  const send = async () => {
    if (!tiktokLinkIn(text)) return setSending({ kind: 'failed', message: codeCopy('not_a_tiktok_video')!, retry: false });
    setSending({ kind: 'sending' });
    try {
      onLinked(await linkPost(clipId, text));
    } catch (error) {
      setSending({ kind: 'failed', message: errorCopy(error), retry: error instanceof ApiError && error.code === 'tiktok_unreachable' });
    }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); void send(); };
  return (
    <form className="post-link" onSubmit={submit}>
      <label htmlFor="post-url">Ai postat clipul? Lipește linkul</label>
      <div className="post-row">
        <input id="post-url" value={text} placeholder="https://www.tiktok.com/@…/video/…" autoComplete="off" disabled={sending.kind === 'sending'}
          onChange={(e) => { setText(e.target.value); setSending({ kind: 'idle' }); }} />
        <button className="btn-o" type="submit" disabled={sending.kind === 'sending' || !text.trim()}>{sending.kind === 'sending' ? 'Se verifică…' : 'Leagă'}</button>
      </div>
      {sending.kind === 'failed' && (
        <p className="post-error" role="alert">
          {sending.message}
          {sending.retry && <button type="button" className="lnk" onClick={() => void send()}>Încearcă din nou</button>}
        </p>
      )}
    </form>
  );
}

function LinkedPost({ clipId, post, poster, onUnlinked }: { clipId: string; post: Post; poster: string | null; onUnlinked: () => void }) {
  const [thumbnailBroken, setThumbnailBroken] = useState(false);
  const [unlinking, setUnlinking] = useState<'idle' | 'confirm' | 'sending' | string>('idle');
  const thumbnail = post.thumbnail_url && !thumbnailBroken ? post.thumbnail_url : poster;
  const unlink = async () => {
    setUnlinking('sending');
    try {
      await unlinkPost(clipId, post.id);
      onUnlinked();
    } catch (error) {
      setUnlinking(errorCopy(error));
    }
  };
  return (
    <div className="post-card">
      {thumbnail && <img src={thumbnail} alt="Cadru din postarea TikTok" onError={() => setThumbnailBroken(true)} />}
      <div className="post-info">
        <b>{post.author_name ? `@${post.author_name}` : 'Postarea ta TikTok'}</b>
        {post.title && <span className="post-title">{post.title}</span>}
        <PostVerification post={post} />
        <a className="lnk" href={post.url} target="_blank" rel="noopener noreferrer">Deschide pe TikTok</a>
        {unlinking === 'idle' && <button className="lnk" onClick={() => setUnlinking('confirm')}>Dezleagă</button>}
        {unlinking !== 'idle' && (
          <div className="post-confirm" role="alertdialog" aria-label="Dezleagă postarea">
            <span>Dezlegi postarea de clip? Statisticile ei nu mai apar aici.</span>
            <button className="btn-o" disabled={unlinking === 'sending'} onClick={() => void unlink()}>{unlinking === 'sending' ? 'Se dezleagă…' : 'Da, dezleagă'}</button>
            <button className="lnk" onClick={() => setUnlinking('idle')}>Renunță</button>
            {unlinking !== 'confirm' && unlinking !== 'sending' && <span className="post-error" role="alert">{unlinking}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

function PostVerification({ post }: { post: Post }) {
  const connection = useStore((s) => s.user?.tiktok ?? null);
  const [tag, ...why] = verification(post, connection).split(' · ');
  return (
    <span className="post-verification">
      <em className={`post-tag ${post.verified ? 'ok' : ''}`}>{tag}</em>
      {why.length > 0 && <small>{why.join(' · ')}</small>}
    </span>
  );
}
