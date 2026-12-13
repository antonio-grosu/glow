/** Shared, design-independent data for every GLOW UI concept. All numbers marked `simulated` are fake (demo). */

export type AgentId = 'glow' | 'sync' | 'sent' | 'pow' | 'hook' | 'crew' | 'choir' | 'director' | 'echo';

export interface Agent {
  id: AgentId;
  name: string;
  title: string;        // short role, Romanian
  does: string;         // one line: what it does
  color: string;        // default accent (concepts may re-skin)
  pipeline: boolean;    // part of the main SYNC -> SENT -> POW -> HOOK run
  ambient: string[];    // what it is doing when no clip is being edited (agents are always alive); simulated:
                        // the sign-in labels these lines with one SimulatedBadge (Login.tsx, .ambient-sim)
  stat: { label: string; value: string; simulated?: boolean };
}

export const AGENTS: Agent[] = [
  { id: 'glow', name: 'GLOW', title: 'Orchestratorul', does: 'Coordonează agenții și scrie lista de montaj.', color: '#f4f1ea', pipeline: true,
    ambient: ['Coordonează 8 agenți', 'Coada serii: 1.214 clipuri', 'Timp mediu: 74 s / clip'], stat: { label: 'clipuri azi', value: '3.412', simulated: true } },
  { id: 'sync', name: 'SYNC', title: 'Sincronizare', does: 'Găsește piesa, secțiunea și secunda exactă din concert.', color: '#4be3ff', pipeline: true,
    ambient: ['Ascultă setul Yeat · Main Stage', 'Amprentă audio: 96 piese din set', 'Precizie medie ±40 ms'], stat: { label: 'precizie', value: '±40 ms', simulated: true } },
  { id: 'sent', name: 'SENT', title: 'Emoție', does: 'Simte țipetele, refrenul cântat și energia. Nu adaugă nimic fals.', color: '#ff4fa3', pipeline: true,
    ambient: ['Cel mai tare țipăt al serii: 98%', 'Refrenul «Talk» cântat de 41.000', 'Atenuează vorba din jur, nu adaugă nimic'], stat: { label: 'vârfuri azi', value: '9.870', simulated: true } },
  { id: 'pow', name: 'POW', title: 'Unghi', does: 'Taie la camera de scenă sau la dronă doar când merită. Tu rămâi vedeta.', color: '#19ff3c', pipeline: true,
    ambient: ['3 camere oficiale live', 'Dronă deasupra mulțimii', 'Regula: fanul ≥ 60% din clip'], stat: { label: 'unghiuri', value: '3 live' } },
  { id: 'hook', name: 'HOOK', title: 'Deschidere', does: 'Pune cea mai tare secundă la început și scrie textul.', color: '#ffb321', pipeline: true,
    ambient: ['Învață din 4.148 postări oficiale', 'Stil: „POV: …” + emoția', 'Primele 1,5 s decid tot'], stat: { label: 'stiluri', value: '12' } },
  { id: 'crew', name: 'CREW', title: 'Prietenii', does: 'Unește unghiurile prietenilor într-un singur clip.', color: '#a77bff', pipeline: false,
    ambient: ['4 grupuri de prieteni în zona ta', 'Leagă clipurile filmate împreună'], stat: { label: 'grupuri', value: '612', simulated: true } },
  { id: 'choir', name: 'CHOIR', title: 'Corul', does: 'Un singur clip din mii de telefoane, la același refren.', color: '#3d7bff', pipeline: false,
    ambient: ['214 telefoane la refrenul «Talk»', 'Mozaic gata pentru contul festivalului'], stat: { label: 'telefoane', value: '214', simulated: true } },
  { id: 'director', name: 'DIRECTOR', title: 'Regizorul', does: 'Taie highlight-uri din camerele oficiale.', color: '#ff5a3c', pipeline: false,
    ambient: ['Bibliotecă: 38 de momente oficiale', 'Pyro la 00:26:08 · dronă'], stat: { label: 'momente', value: '38', simulated: true } },
  { id: 'echo', name: 'ECHO', title: 'Ecou', does: 'Învață ce stil de montaj aduce vizualizări. (date simulate)', color: '#2ee6c5', pipeline: false,
    ambient: ['Hook cu țipăt: +38% vizualizări', 'Tăieturi de 1,6 s merg cel mai bine'], stat: { label: 'învățat din', value: '12,4K clipuri', simulated: true } },
];
export const AGENT = Object.fromEntries(AGENTS.map((a) => [a.id, a])) as Record<AgentId, Agent>;
export const PIPELINE: AgentId[] = ['sync', 'sent', 'pow', 'hook'];

export type FestivalId = 'beachplease' | 'galaxia' | 'retrograde' | 'stardust' | 'rockdays' | 'kpopdays' | 'nebulax' | 'zilelemarii';
export interface Festival { id: FestivalId; name: string; family: 'Beach, Please!' | 'NIBIRU'; dates: string; music: string; colors: [string, string, string]; }
export const FESTIVALS: Festival[] = [
  { id: 'beachplease', name: 'Beach, Please!', family: 'Beach, Please!', dates: '7–11 iulie 2027', music: 'hip-hop · trap', colors: ['#19ff3c', '#0a0a0a', '#ffffff'] },
  { id: 'galaxia', name: 'Galaxia', family: 'NIBIRU', dates: '15–18 iulie 2027', music: 'pop · latin', colors: ['#ff6eb4', '#2aa7ff', '#ffffff'] },
  { id: 'nebulax', name: 'Nebula X', family: 'NIBIRU', dates: '22–25 iulie 2027', music: 'electronic', colors: ['#ff3348', '#1a1030', '#c8d4ff'] },
  { id: 'rockdays', name: 'Rock Days', family: 'NIBIRU', dates: '31 iul – 1 aug 2027', music: 'rock', colors: ['#ffc21a', '#111111', '#f2efe6'] },
  { id: 'stardust', name: 'Stardust', family: 'NIBIRU', dates: '13–15 aug 2027', music: 'eurodance 90s', colors: ['#ff8a1f', '#ffd23a', '#2a1a6e'] },
  { id: 'zilelemarii', name: 'Zilele Mării', family: 'NIBIRU', dates: '14–26 aug 2027', music: 'vara la mare', colors: ['#ff7cc8', '#3ee6ff', '#ffe3f3'] },
  { id: 'retrograde', name: 'Retrograde', family: 'NIBIRU', dates: '27–29 aug 2027', music: 'hiturile anilor 2000', colors: ['#b14bff', '#ff3fd2', '#3be8ff'] },
  { id: 'kpopdays', name: 'KPOP Days', family: 'NIBIRU', dates: 'vara 2027', music: 'k-pop', colors: ['#ffb3d6', '#111111', '#ffffff'] },
];
export const FESTIVAL = Object.fromEntries(FESTIVALS.map((f) => [f.id, f])) as Record<FestivalId, Festival>;

export type ClipStatus = 'posted' | 'ready' | 'raw' | 'processing' | 'choir';
export interface Clip {
  id: string;
  media: string;          // file in /media (synthetic placeholder footage)
  glow?: string;          // edited version, if any
  title: string;
  festival: FestivalId;
  where: string;
  when: string;
  duration: number;
  status: ClipStatus;
  views?: number;         // simulated
  completion?: number;    // simulated
  shares?: number;        // simulated
  rawViewsEstimate?: number; // simulated: what the raw clip would have done
}

export const USER = { name: 'Andra', handle: '@andra.cst', initials: 'AN', city: 'București' };

export const CLIPS: Clip[] = [
  { id: 'fan_01', media: 'fan_01', glow: 'glow_fan_01', title: 'Drop-ul la Yeat', festival: 'beachplease', where: 'Main Stage · Noaptea 4', when: '10 iul · 00:41', duration: 24, status: 'posted', views: 128400, completion: 0.71, shares: 3920, rawViewsEstimate: 24600 },
  { id: 'fan_02', media: 'fan_02', title: 'Lângă scenă, partea dreaptă', festival: 'beachplease', where: 'Main Stage · Noaptea 4', when: '10 iul · 00:42', duration: 20, status: 'ready' },
  { id: 'choir', media: 'choir', title: 'Refrenul «Talk» · 214 telefoane', festival: 'beachplease', where: 'CHOIR · contul festivalului', when: '10 iul · 00:44', duration: 7.6, status: 'choir', views: 1200000, shares: 41000 },
  { id: 'fan_03', media: 'fan_03', title: 'Refrenul cu toată lumea', festival: 'beachplease', where: 'Main Stage · Noaptea 4', when: '10 iul · 00:44', duration: 10.4, status: 'raw' },
  { id: 'fan_05', media: 'fan_05', title: 'Lasere peste mulțime', festival: 'beachplease', where: 'Main Stage · Noaptea 4', when: '10 iul · 00:44', duration: 10.4, status: 'raw' },
  { id: 'fan_06', media: 'fan_06', title: 'Rândul 1, la gard', festival: 'beachplease', where: 'Main Stage · Noaptea 4', when: '10 iul · 00:44', duration: 10.4, status: 'processing' },
];

/** The phone gallery shown on the upload screen (raw clips not yet given to GLOW). */
export const GALLERY = ['fan_01', 'fan_02', 'fan_03', 'fan_04', 'fan_05', 'fan_06'];

export const SET = { artist: 'Yeat', song: 'Talk', stage: 'Main Stage', night: 'Noaptea 4', setStart: '00:15', clipAt: '00:26:07' };
