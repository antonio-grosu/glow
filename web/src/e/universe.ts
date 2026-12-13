/**
 * Concept E, "GLOW UNIVERSE": one persistent, navigable Three.js solar system behind every screen.
 * GLOW is the star at the centre. Every festival is its own art-directed planet on its own orbit
 * (Beach, Please! obsidian with a neon ▼ core; the NIBIRU pink marbled planet and its sub-festivals).
 * The agents are probes that travel between planets, leaving trails. The camera flies between shots.
 */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { NOISE } from './glsl';
import { AGENTS, CLIPS, type AgentId, type Clip } from '../shared/data';

export type Shot = 'overview' | 'login' | 'clips' | 'upload' | 'upload-focus' | 'studio' | 'core' | 'result';
export type BodyId = 'beachplease' | 'nibiru' | 'galaxia' | 'nebulax' | 'rockdays' | 'stardust' | 'zilelemarii' | 'retrograde' | 'kpopdays';
type Style = 'bp' | 'nibiru' | 'galaxia' | 'nebulax' | 'rockdays' | 'stardust' | 'zilelemarii' | 'retrograde' | 'kpopdays';

interface BodyDef { id: BodyId; name: string; sub: string; r: number; orbit: number; phase: number; incl: number; atm: string; ring?: { inner: number; outer: number; color: string; grid?: boolean }; family: 'bp' | 'nibiru' }
export const BODIES: BodyDef[] = [
  { id: 'beachplease', name: 'Beach, Please!', sub: '7–11 iul 2027 · Costinești', r: 1.15, orbit: 7.6, phase: 0.55, incl: 0.02, atm: '#19ff3c', family: 'bp' },
  { id: 'nibiru', name: 'NIBIRU', sub: 'Festival City · iun – aug 2027', r: 1.5, orbit: 11.6, phase: 2.55, incl: -0.03, atm: '#ff7cc8', family: 'nibiru' },
  { id: 'galaxia', name: 'Galaxia', sub: '15–18 iul', r: 0.6, orbit: 15.2, phase: 1.55, incl: 0.05, atm: '#7cc8ff', family: 'nibiru' },
  { id: 'nebulax', name: 'Nebula X', sub: '22–25 iul', r: 0.56, orbit: 16.9, phase: 4.45, incl: -0.04, atm: '#b06bff', ring: { inner: 1.35, outer: 1.75, color: '#ff3348' }, family: 'nibiru' },
  { id: 'rockdays', name: 'Rock Days', sub: '31 iul – 1 aug', r: 0.55, orbit: 18.5, phase: 0.05, incl: 0.03, atm: '#ffc21a', family: 'nibiru' },
  { id: 'stardust', name: 'Stardust', sub: '13–15 aug', r: 0.6, orbit: 20.1, phase: 3.35, incl: -0.02, atm: '#ff9a2e', family: 'nibiru' },
  { id: 'zilelemarii', name: 'Zilele Mării', sub: '14–26 aug', r: 0.58, orbit: 21.7, phase: 5.45, incl: 0.04, atm: '#ff8fd0', ring: { inner: 1.4, outer: 2.05, color: '#3ee6ff' }, family: 'nibiru' },
  { id: 'retrograde', name: 'Retrograde', sub: '27–29 aug', r: 0.6, orbit: 23.3, phase: 2.2, incl: -0.05, atm: '#c35bff', ring: { inner: 1.35, outer: 1.95, color: '#3be8ff', grid: true }, family: 'nibiru' },
  { id: 'kpopdays', name: 'KPOP Days', sub: 'vara 2027', r: 0.5, orbit: 24.9, phase: 4.0, incl: 0.03, atm: '#ffc3df', family: 'nibiru' },
];

const STYLE_GLSL: Record<Style, string> = {
  bp: `
    float n = snoise(p*2.0);
    float mask = smoothstep(0.05, 0.55, snoise(p*1.1 + 7.0));
    float cr = (ridge(snoise(p*2.6 + vec3(0.0, uTime*0.02, 0.0)), 48.0) + 0.4*ridge(snoise(p*6.1 + 3.0), 70.0)) * mask;
    base = vec3(0.016, 0.018, 0.022) + vec3(0.014)*n;
    spec = 0.42; gloss = 90.0; atmK = 0.16;
    emis = uBpG * cr * (0.42 + 0.22*sin(uTime*1.7 + p.x*4.0)) * (1.0 + uLevel*2.2);
    // the ▼ core, always facing the viewer like a hologram inside the obsidian
    vec2 q = vNV.xy;
    float t = triDown(q - vec2(0.0, 0.05), 0.46);
    emis += uBpG * (smoothstep(0.03, 0.0, abs(t))*1.35 + smoothstep(0.02, -0.25, t)*0.1) * (1.0 + uLevel*1.5) * smoothstep(0.0, 0.4, vNV.z);
  `,
  nibiru: `
    float w = snoise(p*1.2 + uTime*0.015);
    float m = 0.6*snoise(p*1.35 + vec3(w*1.6, 0.0, uTime*0.01)) + 0.3*snoise(p*2.8 + w);
    base = mix(vec3(0.74,0.13,0.42), vec3(0.98,0.64,0.83), smoothstep(-0.25, 0.55, m));
    base = mix(base, vec3(1.0,0.9,0.96), smoothstep(0.55, 0.9, m)*0.5);
    base *= 0.82;
    base = mix(base, vec3(0.46,0.05,0.25), smoothstep(-0.4, -0.75, m)*0.6);
  `,
  galaxia: `
    float lat = p.y + 0.22*snoise(p*1.6 + vec3(uTime*0.02, 0.0, 0.0));
    vec3 sky = mix(vec3(0.12,0.5,1.0), vec3(0.72,0.9,1.0), smoothstep(-1.0, 1.0, p.y));
    float bands = smoothstep(0.25, 0.85, sin(lat*8.0)*0.5 + 0.5);
    base = mix(sky, vec3(1.0,0.43,0.72), bands*0.7);
    float cl = smoothstep(0.3, 0.85, snoise(p*2.4 + vec3(uTime*0.05, 0.0, 0.0)));
    base = mix(base, vec3(1.0), cl*0.65);
  `,
  nebulax: `
    float s = snoise(p*1.8 + vec3(0.0, uTime*0.03, 0.0));
    base = mix(vec3(0.07,0.03,0.17), vec3(0.32,0.12,0.55), smoothstep(-0.6, 0.8, s));
    emis = vec3(1.0,0.2,0.3) * ridge(snoise(p*4.0 + 9.0), 30.0) * 0.5;
  `,
  rockdays: `
    float n = snoise(p*3.0) + 0.5*snoise(p*7.0);
    base = vec3(0.13,0.12,0.11) + vec3(0.07)*n;
    float d1 = abs(dot(p, normalize(vec3(0.35, 1.0, 0.2)))) + 0.03*snoise(p*18.0);
    float d2 = abs(dot(p, normalize(vec3(-0.8, 0.5, 0.6)))) + 0.03*snoise(p*16.0 + 4.0);
    float tape = max(smoothstep(0.2, 0.17, d1), smoothstep(0.11, 0.085, d2));
    base = mix(base, vec3(1.0,0.76,0.1)*(0.85 + 0.15*snoise(p*30.0)), tape);
  `,
  stardust: `
    float y = p.y;
    base = mix(vec3(1.0,0.28,0.38), vec3(1.0,0.56,0.12), smoothstep(-0.9, 0.0, y));
    base = mix(base, vec3(1.0,0.88,0.3), smoothstep(0.0, 0.9, y));
    float cut = step(0.5, fract(y*7.0 + uTime*0.05)) * smoothstep(0.05, -0.15, y);
    base = mix(base, vec3(0.16,0.07,0.32), cut*0.85);
    emis = base * 0.35;
  `,
  zilelemarii: `
    float cloud = snoise(p*1.9 + vec3(uTime*0.03, 0.0, 0.0));
    base = mix(vec3(0.98,0.45,0.75), vec3(1.0,0.86,0.94), smoothstep(-0.2, 0.7, cloud));
  `,
  retrograde: `
    base = mix(vec3(0.32,0.06,0.62), vec3(1.0,0.25,0.82), smoothstep(-1.0, 0.9, p.y));
    float st = step(0.55, fract(p.y*9.0)) * smoothstep(0.1, -0.2, p.y);
    base = mix(base, vec3(0.07,0.02,0.16), st*0.8);
    emis = vec3(0.23,0.9,1.0) * smoothstep(0.03, 0.0, abs(fract(p.y*9.0) - 0.55)) * smoothstep(0.1, -0.2, p.y) * 0.5;
  `,
  kpopdays: `
    float s = snoise(p*1.3 + vec3(0.0, uTime*0.02, 0.0));
    base = mix(vec3(1.0,0.7,0.85), vec3(1.0,0.97,0.99), smoothstep(-0.5, 0.6, s));
    spec = 0.5; gloss = 24.0;
  `,
};

interface Body { def: BodyDef; group: THREE.Group; mesh: THREE.Mesh; mat: THREE.ShaderMaterial; label: HTMLElement; pos: THREE.Vector3; hover: number }
interface Probe { id: AgentId; mesh: THREE.Mesh; halo: THREE.Sprite; trail: THREE.Line; trailPos: Float32Array; color: THREE.Color; label: HTMLElement; from: number; to: number; t: number; dur: number; lift: number; pos: THREE.Vector3; boost: number; dock: THREE.Vector3 | null }
interface Moon { clip: Clip; mesh: THREE.Mesh; halo: THREE.Sprite; r: number; speed: number; phase: number; tilt: number; node: number; label: HTMLElement; hover: number }

const PIPE: AgentId[] = ['sync', 'sent', 'pow', 'hook'];
const STATUS_COL: Record<Clip['status'], string> = { posted: '#19ff3c', ready: '#ffd36b', raw: '#f3f1ea', processing: '#4be3ff', choir: '#6f9bff' };

function haloTex() {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d')!; const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.2, 'rgba(255,255,255,.5)'); gr.addColorStop(0.55, 'rgba(255,255,255,.07)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

const easeIO = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

export class Universe {
  renderer: THREE.WebGLRenderer;
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(38, 1, 0.05, 900);
  composer: EffectComposer;
  bloom: UnrealBloomPass;
  bodies: Body[] = [];
  probes: Probe[] = [];
  moons: Moon[] = [];
  u = { uTime: { value: 0 }, uLevel: { value: 0 }, uAcc: { value: new THREE.Color('#19ff3c') }, uStar: { value: new THREE.Color('#d9ffe2') }, uVel: { value: new THREE.Vector3() } };
  levelSource: (() => number) | null = null;
  onBodyClick: ((id: BodyId) => void) | null = null;
  private shot: Shot = 'overview';
  private focus: BodyId = 'beachplease';
  private intro = { on: false, t: 0 };
  private camPos = new THREE.Vector3(0, 60, 190);
  private camLook = new THREE.Vector3();
  private prevCam = new THREE.Vector3();
  private star!: THREE.Mesh;
  private corona!: THREE.Sprite;
  private glowSprite!: THREE.Sprite;
  private beam: THREE.Mesh;
  private active: AgentId | null = null;
  private busy = false;
  private hoverClip: string | null = null;
  private hovered: BodyId | null = null;
  private panelRect: DOMRect | null = null;
  private anchor = new THREE.Vector3();
  private level = 0;
  private flare = 0;
  private raf = 0;
  private clock = new THREE.Clock();
  private ray = new THREE.Raycaster();
  private ndc = new THREE.Vector2(-9, -9);
  private ro: ResizeObserver;
  private skinTarget = new THREE.Color('#19ff3c');
  private lineTick = -1;
  private orbits: THREE.LineLoop[] = [];
  private starTarget = new THREE.Color('#d9ffe2');

  constructor(private canvas: HTMLCanvasElement, private labels: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    this.renderer.setClearColor('#04050b');
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    canvas.addEventListener('webglcontextlost', (e) => e.preventDefault());
    this.buildSpace();
    this.buildStar();
    this.buildBodies();
    this.buildProbes();
    this.buildMoons();
    this.beam = this.buildBeam();
    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.7, 0.5, 0.42);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas.parentElement ?? canvas);
    this.resize();
    canvas.parentElement?.addEventListener('pointermove', this.onMove);
    addEventListener('pointermove', this.onMove);
    addEventListener('click', this.onClick);
    this.prevCam.copy(this.camPos);
    this.loop();
  }

  // ------------------------------------------------------------------ build
  private buildSpace() {
    const n = 5200; const pos = new Float32Array(n * 3); const sz = new Float32Array(n); const tint = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const v = new THREE.Vector3().randomDirection().multiplyScalar(120 + Math.random() * 380);
      pos.set([v.x, v.y * 0.7, v.z], i * 3); sz[i] = Math.random() < 0.03 ? 2.8 : 0.6 + Math.random() * 1.3; tint[i] = Math.random();
    }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aSize', new THREE.BufferAttribute(sz, 1)); g.setAttribute('aTint', new THREE.BufferAttribute(tint, 1));
    const pts = new THREE.Points(g, new THREE.ShaderMaterial({
      uniforms: { uTime: this.u.uTime, uPx: { value: this.renderer.getPixelRatio() } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `attribute float aSize; attribute float aTint; uniform float uTime, uPx; varying float vA; varying float vT;
        void main(){ vT = aTint; vA = 0.55 + 0.45*sin(uTime*1.1 + position.x*7.0); vec4 mv = modelViewMatrix*vec4(position,1.0); gl_PointSize = aSize*uPx; gl_Position = projectionMatrix*mv; }`,
      fragmentShader: `varying float vA; varying float vT; void main(){ float d = length(gl_PointCoord-0.5); vec3 c = mix(vec3(0.75,0.82,1.0), vec3(1.0,0.86,0.78), vT);
        gl_FragColor = vec4(c*smoothstep(0.5,0.0,d)*vA*0.85, 1.0); }`,
    }));
    pts.frustumCulled = false; this.scene.add(pts);
    // warp streaks: each star is also a segment stretched along the camera velocity
    const m = 1600; const sp = new Float32Array(m * 6); const se = new Float32Array(m * 2);
    for (let i = 0; i < m; i++) {
      const v = new THREE.Vector3().randomDirection().multiplyScalar(30 + Math.random() * 160);
      sp.set([v.x, v.y, v.z, v.x, v.y, v.z], i * 6); se.set([0, 1], i * 2);
    }
    const sg = new THREE.BufferGeometry(); sg.setAttribute('position', new THREE.BufferAttribute(sp, 3)); sg.setAttribute('aEnd', new THREE.BufferAttribute(se, 1));
    const streaks = new THREE.LineSegments(sg, new THREE.ShaderMaterial({
      uniforms: { uVel: this.u.uVel }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `attribute float aEnd; uniform vec3 uVel; varying float vE; void main(){ vE = aEnd; vec3 p = position - uVel*aEnd; gl_Position = projectionMatrix*modelViewMatrix*vec4(p,1.0); }`,
      fragmentShader: `varying float vE; uniform vec3 uVel; void main(){ float s = clamp((length(uVel) - 0.08)*0.6, 0.0, 1.0); gl_FragColor = vec4(vec3(0.7,0.8,1.0)*(1.0-vE)*s*0.9, 1.0); }`,
    }));
    streaks.frustumCulled = false; this.scene.add(streaks);
    // a faint galactic band behind everything (two soft blobs, no full-screen noise)
    const neb = new THREE.Mesh(new THREE.SphereGeometry(600, 32, 16), new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, uniforms: { uAcc: this.u.uAcc },
      vertexShader: `varying vec3 vD; void main(){ vD = normalize(position); gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
      fragmentShader: `varying vec3 vD; uniform vec3 uAcc; void main(){ float bx = vD.y*3.2 + 0.4*vD.x; float band = exp(-bx*bx);
        float b2 = exp(-dot(vD - normalize(vec3(0.7,0.2,-0.6)), vD - normalize(vec3(0.7,0.2,-0.6)))*3.0);
        vec3 c = vec3(0.016,0.019,0.04)*band + mix(vec3(0.05,0.02,0.08), uAcc*0.06, 0.4)*b2; gl_FragColor = vec4(c, 1.0); }`,
    }));
    this.scene.add(neb);
  }

  private buildStar() {
    this.star = new THREE.Mesh(new THREE.SphereGeometry(1.7, 96, 64), new THREE.ShaderMaterial({
      uniforms: { uTime: this.u.uTime, uStar: this.u.uStar, uLevel: this.u.uLevel },
      vertexShader: `varying vec3 vN; varying vec3 vV; varying vec3 vO; void main(){ vO = position; vec4 w = modelMatrix*vec4(position,1.0); vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition-w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
      fragmentShader: `${NOISE} varying vec3 vN; varying vec3 vV; varying vec3 vO; uniform float uTime, uLevel; uniform vec3 uStar;
        void main(){ float f = clamp(abs(dot(vN, vV)), 0.0, 1.0);
          float g = snoise(vO*2.2 + vec3(0.0, uTime*0.25, 0.0))*0.5 + snoise(vO*5.5 - vec3(uTime*0.4))*0.25;
          vec3 hot = vec3(1.0, 0.98, 0.94);
          vec3 c = mix(uStar*1.05, hot*1.55, pow(clamp(f, 0.0, 1.0), 1.4)) * (0.85 + 0.25*g) * (1.0 + uLevel*0.6);
          gl_FragColor = vec4(c, 1.0); }`,
    }));
    this.scene.add(this.star);
    this.corona = new THREE.Sprite(new THREE.SpriteMaterial({ map: haloTex(), color: new THREE.Color('#d9ffe2'), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.9 }));
    this.corona.scale.setScalar(11); this.scene.add(this.corona);
    const gm = (this.corona.material as THREE.SpriteMaterial).clone(); gm.opacity = 0.12;
    this.glowSprite = new THREE.Sprite(gm); this.glowSprite.scale.setScalar(34); this.scene.add(this.glowSprite);
  }

  private buildBodies() {
    const tex = haloTex();
    for (const def of BODIES) {
      const style = (def.id === 'beachplease' ? 'bp' : def.id) as Style;
      const mat = new THREE.ShaderMaterial({
        uniforms: { uTime: this.u.uTime, uAcc: this.u.uAcc, uLevel: this.u.uLevel, uHover: { value: 0 }, uAtm: { value: new THREE.Color(def.atm) } },
        vertexShader: `varying vec3 vN; varying vec3 vNV; varying vec3 vV; varying vec3 vW; varying vec3 vO;
          void main(){ vO = position; vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; vN = normalize(mat3(modelMatrix)*normal); vNV = normalize(normalMatrix*normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
        fragmentShader: `${NOISE} varying vec3 vN; varying vec3 vNV; varying vec3 vV; varying vec3 vW; varying vec3 vO;
          uniform float uTime, uLevel, uHover; uniform vec3 uAcc, uAtm; const vec3 uBpG = vec3(0.1, 1.0, 0.235);
          void main(){
            float spin = uTime*0.05; vec3 p = normalize(vO); p.xz = mat2(cos(spin), -sin(spin), sin(spin), cos(spin))*p.xz;
            vec3 base = vec3(0.5); vec3 emis = vec3(0.0); float spec = 0.15; float gloss = 18.0; float atmK = 1.0;
            ${STYLE_GLSL[style]}
            vec3 L = normalize(-vW);
            float lam = clamp(dot(vN, L), 0.0, 1.0);
            float ndv = clamp(abs(dot(vN, vV)), 0.0, 1.0);
            float rim = pow(clamp(1.0 - ndv, 0.0, 1.0), 2.6);
            vec3 h = normalize(L + vV); float sp = pow(clamp(dot(vN, h), 0.0, 1.0), gloss)*spec;
            vec3 c = base*(0.2 + 0.95*lam) + vec3(sp) + uAtm*rim*(0.55 + 0.9*uHover)*atmK + emis;
            gl_FragColor = vec4(c, 1.0);
          }`,
      });
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(def.r, 72, 48), mat);
      const group = new THREE.Group(); group.add(mesh);
      // atmosphere
      const atm = new THREE.Mesh(new THREE.SphereGeometry(def.r * 1.16, 48, 32), new THREE.ShaderMaterial({
        uniforms: { uAtm: { value: new THREE.Color(def.atm) }, uHover: mat.uniforms.uHover }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.BackSide,
        vertexShader: `varying vec3 vN; varying vec3 vV; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition-w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
        fragmentShader: `varying vec3 vN; varying vec3 vV; uniform vec3 uAtm; uniform float uHover; void main(){ float f = clamp(abs(dot(vN, vV)), 0.0, 1.0); float a = f*f*f*smoothstep(0.0, 0.35, f);
          gl_FragColor = vec4(uAtm*a*(0.55 + 0.6*uHover), 1.0); }`,
      }));
      group.add(atm);
      if (def.ring) {
        const rg = new THREE.RingGeometry(def.r * def.ring.inner, def.r * def.ring.outer, 160, 1);
        const ring = new THREE.Mesh(rg, new THREE.ShaderMaterial({
          uniforms: { uCol: { value: new THREE.Color(def.ring.color) }, uIn: { value: def.r * def.ring.inner }, uOut: { value: def.r * def.ring.outer }, uGrid: { value: def.ring.grid ? 1 : 0 }, uTime: this.u.uTime },
          transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending,
          vertexShader: `varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
          fragmentShader: `varying vec2 vP; uniform vec3 uCol; uniform float uIn, uOut, uGrid, uTime; void main(){ float r = length(vP); float k = (r-uIn)/(uOut-uIn);
            float edge = smoothstep(0.0, 0.08, k)*smoothstep(1.0, 0.85, k);
            float bands = 0.55 + 0.45*sin(k*46.0);
            float a = edge*bands*0.55;
            if (uGrid > 0.5) { float ang = atan(vP.y, vP.x); float gl = smoothstep(0.06, 0.0, abs(fract(ang*18.0/6.2831 + uTime*0.02) - 0.5) - 0.44) + smoothstep(0.08, 0.0, abs(fract(k*6.0) - 0.5) - 0.42);
              a = edge*(0.12 + 0.8*clamp(gl, 0.0, 1.0)); }
            gl_FragColor = vec4(uCol*a*0.95, 1.0); }`,
        }));
        ring.rotation.x = -Math.PI / 2 + 0.42; ring.rotation.y = 0.25;
        group.add(ring);
      }
      group.rotation.z = def.incl * 4;
      this.scene.add(group);
      // orbit line
      const pts = new THREE.EllipseCurve(0, 0, def.orbit, def.orbit, 0, Math.PI * 2).getPoints(256).map((q) => new THREE.Vector3(q.x, 0, q.y));
      const og = new THREE.BufferGeometry().setFromPoints(pts);
      const orbit = new THREE.LineLoop(og, new THREE.LineDashedMaterial({ color: def.family === 'bp' ? '#19ff3c' : '#ff7cc8', transparent: true, opacity: def.family === 'bp' ? 0.28 : 0.13, dashSize: 0.5, gapSize: 0.45, depthWrite: false }));
      orbit.computeLineDistances(); orbit.rotation.z = def.incl; this.scene.add(orbit); this.orbits.push(orbit);
      const label = document.createElement('div');
      label.className = `body-label fam-${def.family}`; label.dataset.body = def.id;
      label.innerHTML = `<b>${def.name}</b><span>${def.sub}</span>`;
      this.labels.appendChild(label);
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color: new THREE.Color(def.atm), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.18 }));
      halo.scale.setScalar(def.r * 5.5); group.add(halo);
      this.bodies.push({ def, group, mesh, mat, label, pos: new THREE.Vector3(), hover: 0 });
    }
  }

  private buildProbes() {
    const tex = haloTex();
    AGENTS.filter((a) => a.id !== 'glow').forEach((a, i) => {
      const color = new THREE.Color(a.color);
      const mesh = new THREE.Mesh(new THREE.OctahedronGeometry(0.11, 0), new THREE.MeshBasicMaterial({ color: color.clone().multiplyScalar(1.6) }));
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.85 }));
      halo.scale.setScalar(0.9); mesh.add(halo);
      const N = 70; const trailPos = new Float32Array(N * 3); const tt = new Float32Array(N);
      for (let k = 0; k < N; k++) tt[k] = k / (N - 1);
      const tg = new THREE.BufferGeometry(); tg.setAttribute('position', new THREE.BufferAttribute(trailPos, 3)); tg.setAttribute('aT', new THREE.BufferAttribute(tt, 1));
      const trail = new THREE.Line(tg, new THREE.ShaderMaterial({
        uniforms: { uCol: { value: color }, uOn: { value: 1 } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
        vertexShader: `attribute float aT; varying float vT; void main(){ vT = aT; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
        fragmentShader: `varying float vT; uniform vec3 uCol; uniform float uOn; void main(){ gl_FragColor = vec4(uCol*pow(clamp(1.0 - vT, 0.0, 1.0), 1.6)*0.9*uOn, 1.0); }`,
      }));
      trail.frustumCulled = false;
      this.scene.add(mesh); this.scene.add(trail);
      const label = document.createElement('div');
      label.className = 'probe-label'; label.dataset.agent = a.id; label.style.setProperty('--c', a.color);
      label.innerHTML = `<b>${a.name}</b><span class="pl-line">${a.ambient[0]}</span>`;
      this.labels.appendChild(label);
      const from = i % BODIES.length; const to = (from + 3 + i) % BODIES.length;
      this.probes.push({ id: a.id, mesh, halo, trail, trailPos, color, label, from, to, t: Math.random() * 0.8, dur: 9 + Math.random() * 5, lift: 1.5 + Math.random() * 3, pos: new THREE.Vector3(), boost: 0, dock: null });
    });
  }

  private buildMoons() {
    const tex = haloTex();
    CLIPS.forEach((clip, i) => {
      const col = new THREE.Color(STATUS_COL[clip.status]);
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(clip.status === 'choir' ? 0.1 : 0.075, 20, 14), new THREE.MeshBasicMaterial({ color: col.clone().multiplyScalar(1.05) }));
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color: col, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.5 }));
      halo.scale.setScalar(0.6); mesh.add(halo); this.scene.add(mesh);
      const label = document.createElement('div'); label.className = 'moon-label'; label.style.setProperty('--c', STATUS_COL[clip.status]);
      label.innerHTML = `<b>${clip.title}</b><span>${clip.when}</span>`; this.labels.appendChild(label);
      this.moons.push({ clip, mesh, halo, r: 1.75 + i * 0.32, speed: 0.22 - i * 0.022, phase: i * 1.7, tilt: 0.35 + (i % 3) * 0.28, node: i * 0.9, label, hover: 0 });
    });
  }

  private buildBeam() {
    const g = new THREE.CylinderGeometry(0.014, 0.05, 1, 10, 1, true); g.translate(0, 0.5, 0); g.rotateX(Math.PI / 2);
    const m = new THREE.Mesh(g, new THREE.ShaderMaterial({
      uniforms: { uColor: { value: new THREE.Color('#fff') }, uTime: this.u.uTime }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
      fragmentShader: `varying vec2 vUv; uniform vec3 uColor; uniform float uTime; void main(){ float p = 0.4 + 0.6*smoothstep(0.6, 1.0, sin(vUv.y*18.0 - uTime*10.0)); gl_FragColor = vec4(uColor*p*1.8, 1.0); }`,
    }));
    m.visible = false; this.scene.add(m);
    return m;
  }

  // ------------------------------------------------------------------ API
  setSkin(s: 'bp' | 'nibiru') { this.skinTarget.set(s === 'bp' ? '#19ff3c' : '#ff5fb7'); this.starTarget.set(s === 'bp' ? '#c8ffd3' : '#ffd0ea'); this.home = s === 'bp' ? 'beachplease' : 'nibiru'; this.focus = this.home; }
  /** The festival planet the fan belongs to (follows the skin): their clips orbit it and the camera works there. */
  home: BodyId = 'beachplease';
  setShot(s: Shot, focus?: BodyId) { this.shot = s; this.focus = focus ?? this.home; }
  playIntro() { this.intro = { on: true, t: 0 }; this.camPos.set(-30, 70, 230); }
  /** Called once when the intro's camera dive has landed (Login shows its panels only then). */
  onIntroEnd: (() => void) | null = null;
  get introPlaying() { return this.intro.on; }
  setActive(id: AgentId | null) { this.active = id; this.probes.forEach((p) => p.label.classList.toggle('is-active', p.id === id)); }
  setBusy(b: boolean) { this.busy = b; }
  setHoverClip(id: string | null) { this.hoverClip = id; }
  setPanelRect(r: DOMRect | null) { this.panelRect = r; }
  pulse(a = 1) { this.flare = Math.max(this.flare, a); }
  setLabelMode(mode: 'all' | 'quiet' | 'none') { this.labels.dataset.mode = mode; }
  /** Screen position (CSS px) of a body, for DOM elements that point at it. */
  screenOf(id: BodyId) { const b = this.bodies.find((x) => x.def.id === id)!; return this.toScreen(b.pos); }

  dispose() {
    cancelAnimationFrame(this.raf); this.ro.disconnect();
    removeEventListener('pointermove', this.onMove); removeEventListener('click', this.onClick);
    this.labels.innerHTML = ''; this.renderer.dispose();
  }

  // ------------------------------------------------------------------ internals
  private onMove = (e: PointerEvent) => {
    const r = this.canvas.getBoundingClientRect();
    this.ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  };
  private onClick = (e: MouseEvent) => {
    if (!this.hovered || !this.onBodyClick) return;
    const el = e.target as HTMLElement;
    if (el.closest('button, input, a, .glass, .panel, .card, form, label')) return;
    this.onBodyClick(this.hovered);
  };

  private unproject(x: number, y: number) {
    const r = this.canvas.getBoundingClientRect();
    this.ray.setFromCamera(new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1), this.camera);
    const focusBody = this.bodies.find((b) => b.def.id === this.focus)!;
    return this.ray.ray.origin.clone().addScaledVector(this.ray.ray.direction, this.camera.position.distanceTo(focusBody.pos) * 0.78);
  }

  private toScreen(v: THREE.Vector3) {
    const p = v.clone().project(this.camera); const r = this.canvas.getBoundingClientRect();
    return { x: (p.x * 0.5 + 0.5) * r.width + r.left, y: (-p.y * 0.5 + 0.5) * r.height + r.top, z: p.z };
  }

  private resize() {
    const el = this.canvas.parentElement ?? this.canvas; const w = el.clientWidth, h = el.clientHeight;
    this.renderer.setSize(w, h, false); this.composer.setSize(w, h);
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
  }

  private bodyPos(def: BodyDef, t: number, out: THREE.Vector3) {
    const a = def.phase + t * (0.16 / Math.pow(def.orbit, 1.1));
    out.set(Math.cos(a) * def.orbit, 0, Math.sin(a) * def.orbit);
    out.applyAxisAngle(new THREE.Vector3(0, 0, 1), def.incl);
    return out;
  }

  /** Camera target for a "focus" shot: the body appears at (fx, fy) of the screen with radius = frac of the height. */
  private focusShot(id: BodyId, frac: number, fx: number, fy: number, az: number, elev: number) {
    const b = this.bodies.find((x) => x.def.id === id)!;
    const toStar = b.pos.clone().negate().setY(0).normalize();
    const dir = toStar.applyAxisAngle(new THREE.Vector3(0, 1, 0), az);
    const tanH = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const D = b.def.r / (2 * tanH * frac);
    const pos = b.pos.clone().addScaledVector(dir, D * Math.cos(elev)).add(new THREE.Vector3(0, D * Math.sin(elev), 0));
    const fwd = b.pos.clone().sub(pos).normalize();
    const right = new THREE.Vector3().crossVectors(fwd, new THREE.Vector3(0, 1, 0)).normalize();
    const up = new THREE.Vector3().crossVectors(right, fwd).normalize();
    const visH = 2 * D * tanH; const visW = visH * this.camera.aspect;
    const look = b.pos.clone().addScaledVector(right, (0.5 - fx) * visW).addScaledVector(up, (fy - 0.5) * visH);
    return { pos, look };
  }

  private shotTarget() {
    const asp = this.camera.aspect;
    const wide = asp > 1.25;
    switch (this.shot) {
      case 'login': {
        const k = wide ? 1 : 1.5;
        return { pos: new THREE.Vector3(-4, 15 * k, 35 * k), look: new THREE.Vector3(wide ? 8.5 : 0, -1.5, 0) };
      }
      case 'upload': return { pos: new THREE.Vector3(3, 27, 47), look: new THREE.Vector3(0, -3.5, -3) };
      case 'clips': return this.focusShot(this.home, 0.105 * (this.home === 'nibiru' ? 1.12 : 1), wide ? 0.31 : 0.5, wide ? 0.5 : 0.28, 0.85, 0.3);
      case 'upload-focus': return this.focusShot(this.focus, 0.17, 0.43, 0.47, 0.8, 0.22);
      case 'studio': return this.focusShot(this.focus, 0.16, 0.17, 0.52, 1.0, 0.18);
      case 'result': return this.focusShot(this.focus, 0.36, 0.5, 0.52, 0.65, 0.2);
      case 'core': return { pos: new THREE.Vector3(0.35, 0.45, 2.9), look: new THREE.Vector3(0, 0, 0) };   // into the GLOW star
      default: return { pos: new THREE.Vector3(0, 18, 40), look: new THREE.Vector3() };
    }
  }

  private paused = false;
  /** The core (studio) covers the screen: stop rendering the universe. */
  pause() { this.paused = true; }
  resume() { this.paused = false; this.clock.getDelta(); }

  private loop = () => {
    this.raf = requestAnimationFrame(this.loop);
    if (this.paused) return;
    const dt = Math.min(0.05, this.clock.getDelta());
    const t = this.clock.elapsedTime;
    this.u.uTime.value = t;
    const k = 1 - Math.exp(-dt * 3);
    this.u.uAcc.value.lerp(this.skinTarget, k); this.u.uStar.value.lerp(this.starTarget, k);
    (this.corona.material as THREE.SpriteMaterial).color.copy(this.u.uStar.value);
    (this.glowSprite.material as THREE.SpriteMaterial).color.copy(this.u.uStar.value);
    const near = this.shot !== 'login' && this.shot !== 'upload' && this.shot !== 'overview';
    const gmO = this.glowSprite.material as THREE.SpriteMaterial; gmO.opacity += ((near ? 0.035 : 0.12) - gmO.opacity) * k;

    let lvl = this.levelSource ? this.levelSource() : 0; if (!Number.isFinite(lvl)) lvl = 0;
    this.level += (lvl - this.level) * (lvl > this.level ? 0.5 : 0.08);
    this.flare *= Math.exp(-dt * 2.2);
    this.u.uLevel.value = Math.min(1.5, this.level + this.flare * 0.5);

    // bodies
    for (const b of this.bodies) {
      this.bodyPos(b.def, t, b.pos); b.group.position.copy(b.pos);
      const want = this.hovered === b.def.id ? 1 : 0; b.hover += (want - b.hover) * k * 2;
      b.mat.uniforms.uHover.value = b.hover;
    }

    // camera
    const T = this.shotTarget();
    if (this.intro.on) {
      this.intro.t = Math.min(1, this.intro.t + dt / 3.8);
      const e = easeIO(this.intro.t);
      const start = new THREE.Vector3(-30, 70, 230);
      this.camPos.copy(start).lerp(T.pos, e); this.camLook.lerp(T.look, Math.min(1, e * 1.4));
      if (this.intro.t >= 1) { this.intro.on = false; this.onIntroEnd?.(); }
    } else {
      const ce = 1 - Math.exp(-dt * 1.6);
      this.camPos.lerp(T.pos, ce); this.camLook.lerp(T.look, 1 - Math.exp(-dt * 2.2));
    }
    this.camera.position.copy(this.camPos);
    this.camera.lookAt(this.camLook);
    const vel = this.camPos.clone().sub(this.prevCam); this.prevCam.copy(this.camPos);
    this.u.uVel.value.copy(vel.multiplyScalar(this.intro.on ? 9 : 4));

    // hover raycast on planets
    this.ray.setFromCamera(this.ndc, this.camera);
    const hits = this.ray.intersectObjects(this.bodies.map((b) => b.mesh), false);
    const hb = hits.length ? this.bodies.find((b) => b.mesh === hits[0].object)!.def.id : null;
    if (hb !== this.hovered) { this.hovered = hb; this.canvas.style.cursor = hb && this.onBodyClick ? 'pointer' : ''; }

    // star
    const sp = 1 + this.level * 0.08 + this.flare * 0.05; this.star.scale.setScalar(sp);
    this.corona.scale.setScalar(11 * (1 + this.level * 0.25 + this.flare * 0.2));

    // studio anchor: the holographic panel's centre, pushed into the scene
    const focusBody = this.bodies.find((b) => b.def.id === this.focus)!;
    if (this.panelRect) {
      const r = this.canvas.getBoundingClientRect();
      const nx = ((this.panelRect.left + this.panelRect.width * 0.5 - r.left) / r.width) * 2 - 1;
      const ny = -((this.panelRect.top + this.panelRect.height * 0.5 - r.top) / r.height) * 2 + 1;
      this.ray.setFromCamera(new THREE.Vector2(nx, ny), this.camera);
      const d = this.camera.position.distanceTo(focusBody.pos) * 0.78;
      this.anchor.copy(this.ray.ray.origin).addScaledVector(this.ray.ray.direction, d);
    }

    // probes
    const rect = this.canvas.getBoundingClientRect();
    const docking = this.busy && this.panelRect;
    let pi = 0;
    for (const p of this.probes) {
      const isPipe = PIPE.includes(p.id);
      if (docking && isPipe && this.panelRect) {
        // docking ports along the hologram's left edge, in screen space, pushed into the scene
        const idx = PIPE.indexOf(p.id);
        const pr = this.panelRect;
        const sx = pr.left - (p.id === this.active ? 30 : 62);
        const sy = pr.top + pr.height * (0.2 + idx * 0.2) + Math.sin(t * 1.4 + idx) * 4;
        p.pos.lerp(this.unproject(sx, sy), 1 - Math.exp(-dt * 2.6));
      } else {
        p.t += dt / p.dur;
        if (p.t >= 1) { p.from = p.to; let n = p.from; while (n === p.from) n = (Math.random() * BODIES.length) | 0; p.to = n; p.t = 0; p.lift = 1.5 + Math.random() * 3.5; p.dur = 8 + Math.random() * 6; }
        const A = this.bodies[p.from].pos.clone().add(new THREE.Vector3(0, this.bodies[p.from].def.r * 1.6, 0));
        const B = this.bodies[p.to].pos.clone().add(new THREE.Vector3(0, this.bodies[p.to].def.r * 1.6, 0));
        const C = A.clone().add(B).multiplyScalar(0.5).add(new THREE.Vector3(0, p.lift, 0));
        const e = easeIO(p.t); const ab = A.clone().lerp(C, e); const bc = C.clone().lerp(B, e);
        const target = ab.lerp(bc, e);
        p.pos.lerp(target, docking ? 1 - Math.exp(-dt * 2) : 1);
      }
      p.mesh.position.copy(p.pos); p.mesh.rotation.set(t * 1.3 + pi, t * 0.9, 0);
      const want = p.id === this.active ? 1 : this.busy && !isPipe ? -0.6 : 0;
      p.boost += (want - p.boost) * k * 2;
      p.mesh.scale.setScalar(Math.max(0.35, 1 + p.boost * 0.45));
      (p.halo.material as THREE.SpriteMaterial).opacity = Math.max(0.1, 0.7 + p.boost * 0.15);
      // trail
      const tp = p.trailPos; tp.copyWithin(3, 0, tp.length - 3); tp[0] = p.pos.x; tp[1] = p.pos.y; tp[2] = p.pos.z;
      (p.trail.geometry.attributes.position as THREE.BufferAttribute).needsUpdate = true;
      (p.trail.material as THREE.ShaderMaterial).uniforms.uOn.value = Math.max(0.15, 1 + p.boost * 0.6);
      const s = this.toScreen(p.pos);
      p.label.style.transform = `translate3d(${(s.x - rect.left).toFixed(1)}px, ${(s.y - rect.top).toFixed(1)}px, 0)`;
      p.label.classList.toggle('is-off', s.z > 1 || !Number.isFinite(s.x) || s.x < rect.left + 8 || s.x > rect.right - 150 || s.y < rect.top + 70 || s.y > rect.bottom - 20);
      p.label.classList.toggle('is-dim', this.busy && !isPipe);
      pi++;
    }

    // rotate the probes' ambient lines
    const lt = Math.floor(t / 3.4);
    if (lt !== this.lineTick) {
      this.lineTick = lt;
      this.probes.forEach((p, i) => { const a = AGENTS.find((x) => x.id === p.id)!; const el = p.label.querySelector('.pl-line'); if (el) el.textContent = a.ambient[(lt + i) % a.ambient.length]; });
    }

    // beam from the active probe into the panel
    const act = this.probes.find((p) => p.id === this.active);
    if (act && this.busy && this.panelRect) {
      const idx = Math.max(0, PIPE.indexOf(act.id));
      const end = this.unproject(this.panelRect.left + 3, this.panelRect.top + this.panelRect.height * (0.2 + idx * 0.2));
      const len = act.pos.distanceTo(end);
      this.beam.position.copy(act.pos); this.beam.lookAt(end); this.beam.scale.set(1, 1, Math.max(0.001, len));
      (this.beam.material as THREE.ShaderMaterial).uniforms.uColor.value.copy(act.color);
      this.beam.visible = true;
    } else this.beam.visible = false;

    // clip moons around their festival
    const showMoons = this.shot === 'clips' || this.shot === 'upload' || this.shot === 'upload-focus' || this.shot === 'login';
    for (const m of this.moons) {
      const host = this.bodies.find((b) => b.def.id === this.home)!;
      const a = m.phase + t * m.speed;
      const v = new THREE.Vector3(Math.cos(a) * m.r, 0, Math.sin(a) * m.r).applyEuler(new THREE.Euler(m.tilt, m.node, 0)).multiplyScalar(host.def.r / 1.15);
      m.mesh.position.copy(host.pos).add(v);
      m.mesh.visible = showMoons;
      const want = this.hoverClip === m.clip.id ? 1 : 0; m.hover += (want - m.hover) * k * 2.5;
      m.mesh.scale.setScalar(1 + m.hover * 1.4); (m.halo.material as THREE.SpriteMaterial).opacity = 0.4 + m.hover * 0.55;
      const s = this.toScreen(m.mesh.position);
      m.label.style.transform = `translate3d(${(s.x - rect.left).toFixed(1)}px, ${(s.y - rect.top).toFixed(1)}px, 0)`;
      m.label.classList.toggle('is-on', showMoons && m.hover > 0.5);
    }

    // planet labels
    for (const b of this.bodies) {
      const s = this.toScreen(b.pos.clone().add(new THREE.Vector3(0, -b.def.r * 1.25, 0)));
      b.label.style.transform = `translate3d(${(s.x - rect.left).toFixed(1)}px, ${(s.y - rect.top).toFixed(1)}px, 0)`;
      b.label.classList.toggle('is-off', s.z > 1 || s.x < rect.left + 40 || s.x > rect.right - 40 || s.y > rect.bottom - 10 || s.y < rect.top + 72);
      b.label.classList.toggle('is-hover', this.hovered === b.def.id);
      b.label.classList.toggle('is-focus', b.def.id === this.focus && (this.shot === 'studio' || this.shot === 'upload-focus' || this.shot === 'clips'));
    }

    // orbit lines graze the camera in close shots: fade them there
    const close = this.shot === 'studio' || this.shot === 'result' || this.shot === 'upload-focus' || this.shot === 'clips';
    for (const o of this.orbits) { const m = o.material as THREE.LineDashedMaterial; const base = (m.userData.base ??= m.opacity) as number; m.opacity += ((close ? base * 0.18 : base) - m.opacity) * k; }
    this.bloom.strength = 0.66 + this.level * 0.3 + this.flare * 0.3;
    this.composer.render();
  };
}
