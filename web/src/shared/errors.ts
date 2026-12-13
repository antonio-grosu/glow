/** Romanian copy for every API error code (ApiError.code), in one place so every screen says the same thing. */
import { ApiError } from './api';

const COPY: Record<string, string> = {
  bad_part: 'Alege o parte din concert sau un interval valid din înregistrare.',
  invalid_request: 'Cererea nu e validă. Încearcă din nou.',
  not_enough_phones: 'Mai puțin de două telefoane pot fi folosite pentru această parte.',
  choir_run_in_progress: 'Un clip CHOIR este deja în lucru pentru acest eveniment.',
  forbidden: 'Doar echipa festivalului are acces aici.',
  bad_event: 'Verifică datele evenimentului.',
  unknown_festival: 'Festivalul ăsta nu există.',
  event_overlap: 'Pe scena asta există deja un eveniment care se suprapune cu acest interval.',
  bad_type: 'Tipul fișierului nu e acceptat.',
  needs_audio: 'Fișierul nu are sunet. GLOW sincronizează clipurile după sunet.',
  too_large: 'Fișierul e prea mare.',
  invalid_email: 'Adresa de email nu e validă.',
  'weak_password.too_short': 'Parola trebuie să aibă cel puțin 8 caractere.',
  'weak_password.too_long': 'Parola poate avea cel mult 128 de caractere.',
  'weak_password.too_common': 'Parola asta e printre cele mai folosite. Alege alta.',
  weak_password: 'Parola nu e destul de sigură.',
  reset_link_expired: 'Linkul a expirat · cere altul',
  not_current_version: 'Termenii s-au schimbat între timp. Citește versiunea nouă și acceptă-o.',
  terms_not_accepted: 'Acceptă termenii GLOW ca să poți încărca clipuri.',
  not_signed_in: 'Sesiunea ta s-a încheiat. Intră din nou în cont.',
  email_taken: 'Există deja un cont cu acest email.',
  bad_credentials: 'Email sau parolă greșită.',
  too_many_attempts: 'Prea multe încercări.',
  duplicate_clip: 'Videoclipul e deja în crew.',
  group_clip_limit: 'Un crew are cel mult 20 de videoclipuri.',
  cannot_combine: 'Videoclipurile nu pot fi combinate încă.',
  not_yours: 'Doar cine a adăugat videoclipul îl poate șterge.',
  no_reference: 'Nu avem încă înregistrarea oficială pentru acest moment · încearcă mai târziu',
  bad_recorded_at: 'Ora la care ai filmat nu e validă.',
  empty_upload: 'Fișierul e gol.',
  unreadable_video: 'Fișierul nu e un video pe care GLOW îl poate citi. Alege alt clip.',
  needs_audio_and_video: 'Clipul trebuie să aibă și imagine, și sunet. Alege alt clip.',
  too_many_in_progress: 'Ai deja 3 clipuri în lucru. Așteaptă să fie gata unul.',
  not_failed: 'Clipul nu a eșuat, nu trebuie trimis din nou.',
  not_finished: 'Clipul nu e gata încă.',
  bad_invite: 'Codul nu e valid.',
  invalid_code: 'Cod invalid.',
  already_used: 'Codul a fost deja folosit.',
  demo_code: 'Cod DEMO · nu se acordă.',
  too_many_checks: 'Prea multe verificări · așteaptă un minut.',
  not_a_tiktok_video: 'Nu e un link de video TikTok.',
  tiktok_video_unavailable: 'TikTok nu găsește video-ul. E public?',
  already_linked: 'Video-ul e deja legat de un clip.',
  already_tracked: 'Urmărești deja această postare.',
  external_post_limit: 'Poți urmări cel mult 50 de postări fără GLOW.',
  use_clip_unlink: 'Postarea e legată de un clip GLOW: dezleag-o din clip.',
  tiktok_unreachable: 'TikTok nu răspunde, încearcă din nou.',
  clip_not_finished: 'Clipul nu e gata încă.',
  bad_status: 'Filtrul de stare nu e valid.',
  bad_review_status: 'Alege aprobat sau respins.',
  bad_note: 'Nota trebuie să fie text.',
  note_too_long: 'Nota poate avea cel mult 500 de caractere.',
  group_full: 'Crew-ul e plin (8/8).',
  bad_name: 'Numele crew-ului are între 1 și 40 de caractere.',
  not_enough_data: 'ECHO nu are încă destule date pentru o propunere: fiecare grup comparat are nevoie de cel puțin 5 clipuri.',
  nothing_to_revert: 'Sunt active regulile de azi: nu există o versiune anterioară la care să revii.',
  version_not_active: 'Altcineva din echipă a schimbat deja setările: reîncarcă pagina și verifică versiunea activă.',
  not_found: 'Nu am găsit ce cauți.',
};
const FALLBACK = 'Ceva n-a mers. Încearcă din nou.';

export const codeCopy = (code: string | null): string | null => (code && COPY[code]) || null;

export function errorCopy(error: unknown): string {
  if (!(error instanceof ApiError)) return FALLBACK;
  const reason = typeof error.extra.reason === 'string' ? `${error.code}.${error.extra.reason}` : null;
  return codeCopy(reason) ?? codeCopy(error.code) ?? FALLBACK;
}
