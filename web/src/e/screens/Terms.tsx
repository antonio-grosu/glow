import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { Hud } from '../App';
import { setState, useStore } from '../../shared/store';
import { ApiError } from '../../shared/api';
import { signOut } from '../../shared/auth';
import { errorCopy } from '../../shared/errors';
import { parseMarkdown, type Block, type Inline } from '../../shared/markdown';
import { go } from '../../shared/router';
import { acceptTerms, loadTerms, versionLabel, type Terms as TermsText } from '../../shared/terms';
import './terms.css';

export interface TermsState { terms: TermsText | null; error: string | null; status: number | null; reload: () => void }

const LOAD_FAILED = 'Nu am putut încărca termenii.';

/** The current terms, read when `active` (the sign-up form reads them only in its sign-up mode). */
export function useTerms(active = true): TermsState {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Omit<TermsState, 'reload'>>({ terms: null, error: null, status: null });
  useEffect(() => {
    if (!active) return;
    let live = true;
    setLoaded({ terms: null, error: null, status: null });
    loadTerms().then(
      (terms) => live && setLoaded({ terms, error: null, status: null }),
      (e: unknown) => live && setLoaded({ terms: null, error: LOAD_FAILED, status: e instanceof ApiError ? e.status : null }),
    );
    return () => { live = false; };
  }, [active, attempt]);
  return { ...loaded, reload: () => setAttempt((n) => n + 1) };
}

/**
 * #/terms, open to everyone (US-17): the summary on top, then the full text, marked "ciornă" while it is a draft.
 * As the gate (`gate`), a fan who has not accepted the current version sees it before anything else, and accepts it
 * or leaves; App.tsx opens nothing else until then.
 */
export function Terms({ gate }: { gate: boolean }) {
  const user = useStore((s) => s.user);
  const demo = useStore((s) => s.demo);
  const { terms, error, status, reload } = useTerms();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (terms) title.current?.focus({ preventScroll: true }); }, [terms]);
  useEffect(() => { if (gate && status === 401) sessionEnded(); }, [gate, status]);

  const accept = async () => {
    if (!terms || busy) return;
    setBusy(true);
    setProblem(null);
    try {
      await acceptTerms(terms.version);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return sessionEnded();
      setBusy(false);
      setProblem(errorCopy(e));
      if (e instanceof ApiError && e.code === 'not_current_version') reload();
    }
  };
  const leave = () => signOut(demo).then(() => go('/login'), () => go('/login'));
  const acceptedThis = !gate && !!terms && user?.terms?.accepted_version === terms.version;

  return (
    <div className={`terms ${gate || !user ? 'bare' : ''}`}>
      <Hud title={gate ? 'Termeni · de acceptat' : 'Termeni'} code={terms ? `v · ${terms.version}` : undefined} className="terms-card">
        <div className="terms-body">
          {gate && <p className="terms-ask" id="terms-ask">{user?.terms?.accepted_version ? 'Termenii GLOW s-au schimbat. Citește versiunea nouă și acceptă-o ca să continui.' : 'Ca să continui, acceptă termenii GLOW.'}</p>}
          {!terms && !error && <p className="terms-note" role="status">Se încarcă termenii…</p>}
          {error && <p className="login-error" role="alert">{error} <button type="button" className="lnk" onClick={reload}>Încearcă din nou</button></p>}
          {terms && (
            <>
              {terms.draft && <DraftBanner />}
              <h1 className="terms-title" ref={title} tabIndex={-1} aria-describedby={gate ? 'terms-ask' : undefined}>{terms.title}</h1>
              <p className="terms-version">Versiunea din {versionLabel(terms.version)}{acceptedThis && ' · ai acceptat-o'}</p>
              <p className="terms-summary"><span className="kicker">Pe scurt</span>{terms.summary}</p>
              <div className="terms-text"><Markdown text={terms.text_md} /></div>
            </>
          )}
        </div>
        {gate ? (
          <footer className="terms-actions">
            {problem && <p className="login-error" role="alert">{problem}</p>}
            <button type="button" className="btn" onClick={accept} disabled={!terms || busy}>{busy ? 'Se salvează…' : 'Accept'}</button>
            <button type="button" className="btn-o" onClick={leave}>Ieși din cont</button>
          </footer>
        ) : !user && (
          <footer className="terms-actions"><a className="lnk" href="#/login">Înapoi la intrare</a></footer>
        )}
      </Hud>
    </div>
  );
}

/** The session ended (401): #/terms is a public route, so api.ts leaves the user signed in there. Sign out here. */
function sessionEnded() {
  setState({ user: null });
  go('/login');
}

function DraftBanner() {
  return <p className="terms-draft" role="note"><b>Ciornă</b> Text provizoriu, neverificat juridic. Textul final îl scrie festivalul.</p>;
}

/** The hint under the unticked box; the sign-up button points at it too, so its reason for being off is read out. */
export const TERMS_HINT_ID = 'terms-hint';

/** The sign-up form's part (Login.tsx): the summary, the "Accept termenii" box and a link to the full text. */
export function TermsConsent({ state, agreed, onAgree }: { state: TermsState; agreed: boolean; onAgree: (agreed: boolean) => void }) {
  const { terms, error, reload } = state;
  if (error) return <p className="login-error" role="alert">{error} <button type="button" className="lnk" onClick={reload}>Încearcă din nou</button></p>;
  if (!terms) return <p className="terms-consent-note" role="status">Se încarcă termenii…</p>;
  return (
    <div className="terms-consent">
      <p className="terms-consent-note" id="terms-summary">{terms.draft && <span className="terms-tag">Ciornă</span>}{terms.summary}</p>
      <div className="terms-consent-row">
        <label className="terms-check">
          <input type="checkbox" name="terms" checked={agreed} aria-describedby={agreed ? 'terms-summary' : `terms-summary ${TERMS_HINT_ID}`} onChange={(e) => onAgree(e.target.checked)} />
          Accept termenii
        </label>
        <a className="lnk" href="#/terms" target="_blank" rel="noopener">Citește termenii întregi (tab nou)</a>
      </div>
      {!agreed && <p className="terms-hint" id={TERMS_HINT_ID}>Bifează ca să poți crea contul</p>}
    </div>
  );
}

/** The terms' Markdown as React elements: every piece is text, so nothing in it can become HTML. */
export function Markdown({ text }: { text: string }) {
  const blocks = useMemo(() => parseMarkdown(text), [text]);
  return <>{blocks.map((block, i) => <MarkdownBlock key={i} block={block} />)}</>;
}

function MarkdownBlock({ block }: { block: Block }) {
  if (block.kind === 'heading') {
    const Heading = `h${Math.min(6, Math.max(2, block.level))}` as 'h2';
    return <Heading><Pieces inlines={block.inlines} /></Heading>;
  }
  if (block.kind === 'paragraph') return <p><Pieces inlines={block.inlines} /></p>;
  if (block.kind === 'quote') return <blockquote>{block.blocks.map((inner, i) => <MarkdownBlock key={i} block={inner} />)}</blockquote>;
  const List = block.ordered ? 'ol' : 'ul';
  return <List>{block.items.map((item, i) => <li key={i}><Pieces inlines={item} /></li>)}</List>;
}

const Pieces = ({ inlines }: { inlines: Inline[] }) => <>{inlines.map((piece, i) => (piece.bold ? <strong key={i}>{piece.text}</strong> : <Fragment key={i}>{piece.text}</Fragment>))}</>;
