/**
 * Every line Glow says, and which mood the crab shows for what happens in the app (FE-18, US-19).
 *
 * Glow is GLOW's mascot: Pica's 3D crab (web/src/e/mascot/). The card's moods were written for a firefly; the crab
 * shows them with its three: happy and celebrating hop (`celebrate`); thinking, sleepy and pointing stand (`idle`);
 * anything else roams (`walk`). Pure data and functions (no React, no three.js), so tests and copy reviews are easy.
 *
 * Voice: short Romanian lines, at most 80 characters, friendly and never pushy. Glow never presents simulated
 * numbers as real, never promises views, and never points at a feature that is not built yet (US-19 guardrails).
 */

/** The crab's moods, as web/src/e/mascot/stage.ts plays them (same values as its `MascotMood`). */
export type CrabMood = 'walk' | 'idle' | 'celebrate';

/** The moods on the card (US-19). `simulat`: Glow holds up the "simulat" sign while it talks about simulated numbers. */
export type CardMood = 'idle' | 'happy' | 'celebrating' | 'thinking' | 'sleepy' | 'pointing' | 'simulat';

/** What happened in the app, i.e. why Glow is talking. */
export type MascotEvent =
  | 'around'             // nothing to say: Glow is just there
  | 'hello'              // Glow greets the fan (Perks, where its light shows the glow level)
  | 'first-run-tip'      // a tip the first time a screen opens
  | 'edit-ready'         // a GLOW edit just finished
  | 'edit-running'       // the agents are working on a clip
  | 'perk-unlocked'      // FE-19: a perk unlocked since the last visit
  | 'nothing-yet'        // an empty state: no clips, perks or crew yet
  | 'perks-soon'         // FE-07: the festival has no perks catalogue yet
  | 'link-post'          // US-04: a hint to link the TikTok post (only once that action exists)
  | 'numbers-simulated'; // the numbers on screen are simulated

/** The card's mood for every event. */
export const EVENT_MOOD: Record<MascotEvent, CardMood> = {
  'around': 'idle',
  'hello': 'happy',
  'first-run-tip': 'pointing',
  'edit-ready': 'happy',
  'edit-running': 'thinking',
  'perk-unlocked': 'celebrating',
  'nothing-yet': 'sleepy',
  'perks-soon': 'idle',
  'link-post': 'pointing',
  'numbers-simulated': 'simulat',
};

/** The card's mood, shown with the crab's three. */
export function crabMood(mood: CardMood): CrabMood {
  if (mood === 'happy' || mood === 'celebrating') return 'celebrate';
  if (mood === 'thinking' || mood === 'sleepy' || mood === 'pointing') return 'idle';
  return 'walk';
}

/** The crab's mood for something that happened in the app. */
export function moodFor(event: MascotEvent): CrabMood {
  return crabMood(EVENT_MOOD[event]);
}

/** While a line shows, the crab stands next to its bubble: it may hop in place, but it never walks away. */
export function moodWhileSpeaking(mood: CrabMood): CrabMood {
  return mood === 'walk' ? 'idle' : mood;
}

export const MAX_LINE_CHARS = 80;

export interface MascotLine {
  id: string;
  event: MascotEvent;
  /** Romanian, at most MAX_LINE_CHARS characters */
  text: string;
  /** the line is about simulated numbers: the bubble shows a visible "simulat" label */
  simulated?: boolean;
}

const line = (id: string, event: MascotEvent, text: string, simulated?: boolean): MascotLine =>
  simulated ? { id, event, text, simulated } : { id, event, text };

/** Every line Glow says, by id. */
export const LINES = {
  // Clipurile mele, the first time this browser opens it
  tipClipsHere: line('tip-clips-here', 'first-run-tip', 'Salut, sunt Glow! Aici stau clipurile pe care le filmezi la festival.'),
  tipNewClip: line('tip-new-clip', 'first-run-tip', 'Apasă «Clip nou» și agenții GLOW îl editează în stilul festivalului.'),
  tipViewsSimulated: line('tip-views-simulated', 'numbers-simulated', 'Vizualizările de aici sunt simulate, nu reale. De-aia scrie «simulat».', true),

  // the result screen (before / after)
  editReady: line('edit-ready', 'edit-ready', 'Gata! Apasă pe un telefon ca să auzi înainte și după.'),
  runSimulated: line('run-simulated', 'numbers-simulated', 'Asta e o reluare simulată, nu editarea clipului tău de acum.', true),
  echoSimulated: line('echo-simulated', 'numbers-simulated', 'Estimarea ECHO e simulată: nu sunt vizualizări reale.', true),

  // Perks: a hello. The crab's light shows the glow level (FE-19), which changes at 1, 3 and 6 real unlocks, not
  // with every star (DEMO ones never count): so it grows with each new level
  perksHello: line('perks-hello', 'hello', 'Salut! Lumina mea arată nivelul tău: crește la fiecare nivel nou.'),

  // the empty states (Clipurile mele, Perks, Crew); noPerks and linkPost talk about linking a TikTok post (FE-04):
  // say them only where that action exists (linkPost: the third tip where the numbers are real)
  noClips: line('no-clips', 'nothing-yet', 'Încă niciun clip. Filmează un moment și apasă «Clip nou».'),
  noPerks: line('no-perks', 'nothing-yet', 'Încă niciun perk. Prima stea se aprinde la prima postare legată.'),
  noCrew: line('no-crew', 'nothing-yet', 'Încă n-ai un crew. Apasă «Crew nou» și trimite invitația prietenilor.'),
  perksSoon: line('perks-soon', 'perks-soon', 'Perks în curând. Până atunci, filmează ce simți.'),
  perkUnlocked: line('perk-unlocked', 'perk-unlocked', 'Ai aprins o stea nouă! Uite ce ai primit.'),
  editRunning: line('edit-running', 'edit-running', 'Agenții lucrează la clipul tău. Între timp, uită-te prin rest.'),
  linkPost: line('link-post', 'link-post', 'Leagă postarea; vizualizările sunt simulate până conectezi TikTok.', true),
} as const satisfies Record<string, MascotLine>;

/**
 * Clipurile mele: three first-run tips. The last one is about the numbers on that screen: where they are labelled
 * "simulat" (the demo, placeholder clips, stats before TikTok is connected), that they are simulated; where they
 * are real, how to get them (linking the post, FE-04), still saying they stay simulated until TikTok is connected.
 */
export function clipsScript(viewsSimulated: boolean): readonly MascotLine[] {
  return [LINES.tipClipsHere, LINES.tipNewClip, viewsSimulated ? LINES.tipViewsSimulated : LINES.linkPost];
}

/** The result screen. Its ECHO numbers are always simulated; a replayed (simulated) run says so first. */
export function resultScript(runSimulated: boolean): readonly MascotLine[] {
  return [runSimulated ? LINES.runSimulated : LINES.editReady, LINES.echoSimulated];
}

/** Problems with a line, in plain words (empty when it is fine). The tests run it over every line. */
export function lineProblems(l: MascotLine): string[] {
  const out: string[] = [];
  const n = [...l.text].length;
  if (n > MAX_LINE_CHARS) out.push(`${l.id}: ${n} characters, at most ${MAX_LINE_CHARS}`);
  if (!l.text.trim()) out.push(`${l.id}: empty`);
  if (/[şţŞŢ]/.test(l.text)) out.push(`${l.id}: cedilla ş/ţ, use comma-below ș/ț`);
  const saysSimulated = /simulat/i.test(l.text);
  if (saysSimulated !== Boolean(l.simulated)) out.push(`${l.id}: talks about simulated numbers but has no "simulat" label, or the other way round`);
  if (l.simulated && moodFor(l.event) === 'celebrate') out.push(`${l.id}: never celebrate simulated numbers`);
  return out;
}
