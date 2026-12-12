import { useEffect, useState } from 'react';
import { Hud } from '../App';
import { ApiError } from '../../shared/api';
import { FESTIVAL } from '../../shared/data';
import { errorCopy } from '../../shared/errors';
import { go } from '../../shared/router';
import { joinCrew, MEMBER_LIMIT, normalizeCode, previewInvite, showCode, type InvitePreview } from '../../shared/crews';

type Invite = { kind: 'loading' } | { kind: 'invalid' } | { kind: 'error'; message: string } | { kind: 'ready'; preview: InvitePreview };

/** Opens the crew when the 409 says the fan is already in it; otherwise the error's copy. */
async function joinOrOpen(code: string): Promise<string | null> {
  try {
    go(`/crew/${(await joinCrew(code)).id}`);
    return null;
  } catch (error) {
    if (error instanceof ApiError && error.code === 'already_member' && typeof error.extra.group_id === 'string') {
      go(`/crew/${error.extra.group_id}`);
      return null;
    }
    return errorCopy(error);
  }
}

/** The invite link #/join/<code>: what the crew is, what joining means, "Intră în crew". */
export function Join({ code: raw }: { code?: string }) {
  const code = normalizeCode(raw ?? '');
  const [invite, setInvite] = useState<Invite>({ kind: 'loading' });
  const [joining, setJoining] = useState<'idle' | 'sending' | string>('idle');

  useEffect(() => {
    if (!code) return setInvite({ kind: 'invalid' });
    let active = true;
    previewInvite(code).then(
      (preview) => {
        if (!active) return;
        if (preview.is_member) void joinOrOpen(code).then((message) => { if (message && active) setInvite({ kind: 'error', message }); });
        else setInvite({ kind: 'ready', preview });
      },
      (error: unknown) => {
        if (!active) return;
        setInvite(error instanceof ApiError && error.code === 'bad_invite' ? { kind: 'invalid' } : { kind: 'error', message: errorCopy(error) });
      },
    );
    return () => { active = false; };
  }, [code]);

  const join = async () => {
    if (!code) return;
    setJoining('sending');
    setJoining((await joinOrOpen(code)) ?? 'idle');
  };

  return (
    <Hud title="Invitație în crew" code={code ? showCode(code) : '—'} className="crew-join">
      {invite.kind === 'loading' && <p role="status">Se încarcă invitația…</p>}
      {invite.kind === 'invalid' && <h2 className="title-m" role="alert">Codul nu e valid.</h2>}
      {invite.kind === 'error' && <p role="alert">Nu am putut încărca invitația. {invite.message}</p>}
      {invite.kind === 'ready' && (
        <>
          <h2 className="title-m">{invite.preview.name}</h2>
          <p>{FESTIVAL[invite.preview.festival]?.name ?? invite.preview.festival} · {invite.preview.member_count}/{MEMBER_LIMIT} membri</p>
          {invite.preview.member_count >= MEMBER_LIMIT ? <p className="crew-error" role="alert">Crew-ul e plin ({MEMBER_LIMIT}/{MEMBER_LIMIT}).</p> : (
            <>
              <p className="crew-consent">Videoclipurile din crew sunt văzute de membri.</p>
              <button className="btn" disabled={joining === 'sending'} onClick={() => void join()}>{joining === 'sending' ? 'Se intră…' : 'Intră în crew'}</button>
            </>
          )}
          {joining !== 'idle' && joining !== 'sending' && <p className="crew-error" role="alert">{joining}</p>}
        </>
      )}
      <button className="lnk" onClick={() => go('/crew')}>Crew-urile mele</button>
    </Hud>
  );
}
