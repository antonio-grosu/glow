/**
 * GLOW's core, the place where clips are edited (from concept A, "the planet that feels").
 * Lives in its own canvas above the festival universe and only runs during the studio.
 * GLOW is a living planet (a re-imagining of the IRVO orb: plasma-vein shell, filament network,
 * nucleus, aura); the child agents are moons on their orbits. The planet reacts to the fan's real
 * audio, turns pink and marbled for NIBIRU, and eats / gives back the video as particles.
 */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { NOISE } from './glsl';
import { AGENTS, type AgentId } from '../../shared/data';

export type Layout = 'login' | 'clips' | 'upload' | 'studio' | 'result';
export type Skin = 'bp' | 'nibiru';

const SKINS: Record<Skin, { vein: string; hot: string; core: string; rim: string; node: string; marble: number }> = {
  bp: { vein: '#19ff3c', hot: '#d8ffe0', core: '#06380f', rim: '#57ff73', node: '#e9ffee', marble: 0 },
  nibiru: { vein: '#ff5fb7', hot: '#fff0fa', core: '#5a0f3a', rim: '#ff9fd6', node: '#fff2fb', marble: 1 },
};

const ORBITS: Partial<Record<AgentId, { r: number; tilt: number; node: number; speed: number; size: number; phase: number }>> = {
  sync: { r: 1.62, tilt: 0.42, node: 0.2, speed: 0.33, size: 0.062, phase: 0.2 },
  sent: { r: 1.86, tilt: -0.32, node: 1.4, speed: 0.27, size: 0.07, phase: 2.1 },
  pow: { r: 2.1, tilt: 0.18, node: 2.6, speed: 0.22, size: 0.066, phase: 4.0 },
  hook: { r: 2.34, tilt: -0.5, node: 0.9, speed: 0.19, size: 0.06, phase: 5.2 },
  crew: { r: 2.58, tilt: 0.62, node: 3.6, speed: 0.15, size: 0.05, phase: 1.1 },
  choir: { r: 2.82, tilt: -0.14, node: 4.4, speed: 0.13, size: 0.058, phase: 3.3 },
  director: { r: 3.06, tilt: 0.3, node: 5.4, speed: 0.11, size: 0.052, phase: 0.6 },
  echo: { r: 3.3, tilt: -0.38, node: 2.0, speed: 0.095, size: 0.048, phase: 2.8 },
};

interface Moon { id: AgentId; mesh: THREE.Mesh; halo: THREE.Sprite; orbit: THREE.LineLoop; o: NonNullable<(typeof ORBITS)[AgentId]>; color: THREE.Color; label: HTMLElement; boost: number }

function haloTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d')!; const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.18, 'rgba(255,255,255,.55)'); gr.addColorStop(0.5, 'rgba(255,255,255,.08)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

export class CoreWorld {
  renderer: THREE.WebGLRenderer;
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(32, 1, 0.1, 200);
  composer: EffectComposer;
  bloom: UnrealBloomPass;
  planet = new THREE.Group();
  system = new THREE.Group();     // planet + moons, moved per layout
  moons: Moon[] = [];
  u = {
    uTime: { value: 0 }, uLevel: { value: 0 }, uFlare: { value: 0 }, uMarble: { value: 0 }, uBusy: { value: 0 },
    uVein: { value: new THREE.Color(SKINS.bp.vein) }, uHot: { value: new THREE.Color(SKINS.bp.hot) }, uCore: { value: new THREE.Color(SKINS.bp.core) },
    uRim: { value: new THREE.Color(SKINS.bp.rim) }, uNode: { value: new THREE.Color(SKINS.bp.node) }, uTint: { value: new THREE.Color('#ffffff') }, uTintAmt: { value: 0 },
  };
  private skinTarget = SKINS.bp;
  private layout: Layout = 'login';
  private target = { x: 0, y: 0, s: 1 };
  private cur = { x: 0, y: 0.2, s: 0.2 };
  private active: AgentId | null = null;
  private hovered: AgentId | null = null;
  private level = 0;
  private flare = 0;
  private beam: THREE.Mesh;
  private particles: THREE.Points | null = null;
  private pState = { mode: 0, p: 0, dur: 2.6, onDone: null as null | (() => void), running: false };
  private timer = new THREE.Timer();
  private raf = 0;
  private labelLayer: HTMLElement;
  private mouse = new THREE.Vector2(0, 0);
  private ro: ResizeObserver;
  levelSource: (() => number) | null = null;
  private paused = false;

  constructor(private canvas: HTMLCanvasElement, labelLayer: HTMLElement) {
    this.labelLayer = labelLayer;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    this.renderer.setClearColor('#030407');
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    canvas.addEventListener('webglcontextlost', (e) => e.preventDefault());
    this.camera.position.set(0, 0, 9);
    this.scene.add(this.system);
    this.system.add(this.planet);
    this.buildBackground();
    this.buildPlanet();
    this.buildMoons();
    this.beam = this.buildBeam();
    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.75, 0.5, 0.16);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas.parentElement ?? canvas);
    this.resize();
    addEventListener('pointermove', this.onMove);
    this.loop();
  }

  // ------------------------------------------------------------------ build
  private buildBackground() {
    // star field + faint nebula dust in the skin colour
    const n = 3200; const pos = new Float32Array(n * 3); const sz = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const r = 40 + Math.random() * 60; const th = Math.random() * Math.PI * 2; const ph = Math.acos(2 * Math.random() - 1);
      pos.set([r * Math.sin(ph) * Math.cos(th), r * Math.sin(ph) * Math.sin(th), -Math.abs(r * Math.cos(ph)) - 10], i * 3);
      sz[i] = Math.random() < 0.04 ? 2.6 : 0.6 + Math.random() * 1.2;
    }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aSize', new THREE.BufferAttribute(sz, 1));
    const stars = new THREE.Points(g, new THREE.ShaderMaterial({
      uniforms: { uTime: this.u.uTime, uPx: { value: this.renderer.getPixelRatio() } }, transparent: true, depthWrite: false,
      vertexShader: `attribute float aSize; uniform float uTime, uPx; varying float vA; void main(){ vec4 mv = modelViewMatrix*vec4(position,1.0);
        vA = 0.55 + 0.45*sin(uTime*1.3 + position.x*12.0); gl_PointSize = aSize*uPx; gl_Position = projectionMatrix*mv; }`,
      fragmentShader: `varying float vA; void main(){ float d = length(gl_PointCoord-0.5); gl_FragColor = vec4(vec3(0.85,0.9,1.0)*smoothstep(0.5,0.0,d)*vA*0.7, 1.0); }`,
      blending: THREE.AdditiveBlending,
    }));
    this.scene.add(stars);
    const neb = new THREE.Mesh(new THREE.PlaneGeometry(90, 60), new THREE.ShaderMaterial({
      uniforms: { ...this.u }, depthWrite: false, transparent: true, blending: THREE.AdditiveBlending,
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
      fragmentShader: `varying vec2 vUv; uniform float uTime; uniform vec3 uVein, uCore;
        void main(){ vec2 p = (vUv-0.5)*vec2(3.0,2.0);
          float m = exp(-dot(p-vec2(0.9,0.25), p-vec2(0.9,0.25))*1.6) + 0.6*exp(-dot(p-vec2(-1.1,-0.5), p-vec2(-1.1,-0.5))*2.2);
          vec3 c = mix(uCore, uVein, 0.25) * m * 0.05; gl_FragColor = vec4(c, 1.0); }`,
    }));
    neb.position.z = -30; this.scene.add(neb);
  }

  private buildPlanet() {
    const u = this.u;
    // aura (back-side halo, torn by noise)
    const aura = new THREE.Mesh(new THREE.SphereGeometry(1.32, 96, 64), new THREE.ShaderMaterial({
      uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.BackSide,
      vertexShader: `varying vec3 vN; varying vec3 vV; varying vec3 vO; void main(){ vO = position; vec4 w = modelMatrix*vec4(position,1.0); vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
      fragmentShader: `${NOISE} varying vec3 vN; varying vec3 vV; varying vec3 vO; uniform float uTime, uLevel, uFlare, uMarble; uniform vec3 uVein, uRim;
        void main(){ float f = clamp(1.0 - abs(dot(vN, vV)), 0.0, 1.0); float halo = pow(f, 3.2);
          vec3 ap = vO*2.2 + vec3(0.0, uTime*0.12, uTime*0.05); float tear = smoothstep(-0.1, 0.7, 0.6*snoise(ap) + 0.3*snoise(ap*2.1));
          float a = halo * (0.35 + 0.65*tear) * (0.55 + uLevel*1.4 + uFlare*1.6);
          gl_FragColor = vec4(mix(uVein, uRim, 0.4) * a * mix(0.55, 0.45, uMarble), 1.0); }`,
    }));
    this.planet.add(aura);

    // nucleus: deep saturated core, holed by voronoi walls
    const core = new THREE.Mesh(new THREE.IcosahedronGeometry(0.42, 24), new THREE.ShaderMaterial({
      uniforms: u,
      vertexShader: `${NOISE} uniform float uTime, uLevel; varying vec3 vN; varying vec3 vV; varying vec3 vO;
        void main(){ vec3 p = position; float d = snoise(p*2.4 + vec3(uTime*0.3)) * (0.16 + uLevel*0.22); p += normal*d; vO = p;
          vec4 w = modelMatrix*vec4(p,1.0); vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
      fragmentShader: `${NOISE} varying vec3 vN; varying vec3 vV; varying vec3 vO; uniform float uTime, uLevel, uFlare, uMarble; uniform vec3 uVein, uCore, uHot;
        void main(){ float f = clamp(abs(dot(vN, vV)), 0.0, 1.0);
          float walls = pow(clamp(1.0 - abs(snoise(vO*4.2 + vec3(uTime*0.35))), 0.0, 1.0), 9.0);
          vec3 c = uCore*(0.6 + 0.8*f) + uVein*walls*(0.8 + uLevel*2.5 + uFlare*3.0) + uHot*pow(f,6.0)*(0.25+uFlare);
          c *= smoothstep(0.0, 0.45, f);
          gl_FragColor = vec4(c*mix(1.0, 0.0, uMarble*0.85), 1.0); }`,
    }));
    this.planet.add(core);

    // filament network: Fibonacci hubs, nearest-neighbour threads, data pulses running along them
    const hubs: THREE.Vector3[] = [];
    const N = 170;
    for (let i = 0; i < N; i++) {
      const y = 1 - (i / (N - 1)) * 2; const r = Math.sqrt(1 - y * y); const th = i * 2.399963;
      const rad = 0.78 + Math.random() * 0.17;
      hubs.push(new THREE.Vector3(Math.cos(th) * r, y, Math.sin(th) * r).multiplyScalar(rad));
    }
    const lp: number[] = []; const la: number[] = []; const ls: number[] = [];
    const addEdge = (a: THREE.Vector3, b: THREE.Vector3) => { const s = Math.random(); lp.push(a.x, a.y, a.z, b.x, b.y, b.z); la.push(0, 1); ls.push(s, s); };
    hubs.forEach((h, i) => {
      const near = hubs.map((o, j) => ({ j, d: h.distanceToSquared(o) })).filter((x) => x.j !== i).sort((a, b) => a.d - b.d).slice(0, 3);
      near.forEach(({ j }) => { if (j > i) addEdge(h, hubs[j]); });
    });
    for (let k = 0; k < 46; k++) addEdge(hubs[(Math.random() * N) | 0], hubs[(Math.random() * N) | 0]);
    const lg = new THREE.BufferGeometry();
    lg.setAttribute('position', new THREE.Float32BufferAttribute(lp, 3)); lg.setAttribute('aT', new THREE.Float32BufferAttribute(la, 1)); lg.setAttribute('aS', new THREE.Float32BufferAttribute(ls, 1));
    const lines = new THREE.LineSegments(lg, new THREE.ShaderMaterial({
      uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `attribute float aT; attribute float aS; varying float vT; varying float vS; varying float vLimb; varying float vR;
        void main(){ vT = aT; vS = aS; vR = length(position); vec4 mv = modelViewMatrix*vec4(position,1.0); vec3 c = (modelViewMatrix*vec4(0.0,0.0,0.0,1.0)).xyz;
          vLimb = clamp(length(mv.xy - c.xy)/1.0, 0.0, 1.0); gl_Position = projectionMatrix*mv; }`,
      fragmentShader: `varying float vT; varying float vS; varying float vLimb; varying float vR; uniform float uTime, uLevel, uBusy, uMarble, uTintAmt; uniform vec3 uVein, uNode, uTint;
        void main(){ float pulse = smoothstep(0.08, 0.0, abs(fract(uTime*(0.35 + uBusy*0.9) + vS) - vT));
          float fade = smoothstep(0.55, 0.95, vR) * (0.25 + 0.75*vLimb);
          vec3 col = mix(uVein, uTint, uTintAmt*0.7);
          vec3 c = col*0.22*fade + mix(uNode, uTint, uTintAmt)*pulse*(0.9 + uBusy*1.5 + uLevel*2.0)*fade;
          gl_FragColor = vec4(c*(1.0 - uMarble*0.75), 1.0); }`,
    }));
    this.planet.add(lines);
    const hp = new Float32Array(hubs.flatMap((h) => [h.x, h.y, h.z]));
    const hg = new THREE.BufferGeometry(); hg.setAttribute('position', new THREE.BufferAttribute(hp, 3));
    const nodes = new THREE.Points(hg, new THREE.ShaderMaterial({
      uniforms: { ...u, uPx: { value: this.renderer.getPixelRatio() } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `uniform float uPx, uTime; varying float vLimb; void main(){ vec4 mv = modelViewMatrix*vec4(position,1.0); vec3 c = (modelViewMatrix*vec4(0.0,0.0,0.0,1.0)).xyz;
        vLimb = clamp(length(mv.xy-c.xy), 0.0, 1.0); gl_PointSize = (3.0 + 1.5*sin(uTime*2.0+position.x*20.0))*uPx; gl_Position = projectionMatrix*mv; }`,
      fragmentShader: `varying float vLimb; uniform vec3 uNode; uniform float uMarble, uLevel; void main(){ float d = length(gl_PointCoord-0.5); gl_FragColor = vec4(uNode*smoothstep(0.5,0.0,d)*(0.4+0.8*vLimb)*(1.0+uLevel)*(1.0-uMarble*0.8), 1.0); }`,
    }));
    this.planet.add(nodes);

    // dust inside the shell
    const dn = 1800; const dp = new Float32Array(dn * 3);
    for (let i = 0; i < dn; i++) { const v = new THREE.Vector3().randomDirection().multiplyScalar(0.55 + Math.random() * 0.45); dp.set([v.x, v.y, v.z], i * 3); }
    const dg = new THREE.BufferGeometry(); dg.setAttribute('position', new THREE.BufferAttribute(dp, 3));
    const dust = new THREE.Points(dg, new THREE.ShaderMaterial({
      uniforms: { ...u, uPx: { value: this.renderer.getPixelRatio() } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `uniform float uPx, uTime; varying float vA; void main(){ vec3 p = position; float a = uTime*0.08*(1.0+p.y); p.xz = mat2(cos(a),-sin(a),sin(a),cos(a))*p.xz;
        vA = 0.5+0.5*sin(uTime*3.0 + position.z*40.0); vec4 mv = modelViewMatrix*vec4(p,1.0); gl_PointSize = 1.6*uPx; gl_Position = projectionMatrix*mv; }`,
      fragmentShader: `varying float vA; uniform vec3 uNode; uniform float uMarble; void main(){ gl_FragColor = vec4(uNode*vA*0.5*(1.0-uMarble), 1.0); }`,
    }));
    this.planet.add(dust);

    // shell: translucent glass with plasma veins (BP) or the marbled pink planet (NIBIRU)
    const shell = new THREE.Mesh(new THREE.SphereGeometry(1, 160, 120), new THREE.ShaderMaterial({
      uniforms: u, transparent: true, depthWrite: false,
      vertexShader: `${NOISE} uniform float uTime, uLevel, uFlare; varying vec3 vN; varying vec3 vV; varying vec3 vO; varying vec3 vW;
        void main(){ vec3 p = position; float d = snoise(p*1.6 + vec3(uTime*0.12)) * (0.018 + uLevel*0.05 + uFlare*0.06); p += normal*d; vO = p;
          vec4 w = modelMatrix*vec4(p,1.0); vW = w.xyz; vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
      fragmentShader: `${NOISE} varying vec3 vN; varying vec3 vV; varying vec3 vO; varying vec3 vW;
        uniform float uTime, uLevel, uFlare, uMarble, uBusy, uTintAmt; uniform vec3 uVein, uHot, uRim, uTint;
        void main(){
          float ndv = clamp(abs(dot(vN, vV)), 0.0, 1.0); float fres = pow(1.0 - ndv, 2.4);
          vec3 q = vO*2.3 + vec3(0.0, uTime*0.04, 0.0);
          q += 0.35*vec3(snoise(q*0.7 + uTime*0.07), snoise(q*0.7 + 7.1), 0.0);
          float n1 = snoise(q*1.15); float n2 = snoise(q*3.0 + 4.0);
          float veins = pow(clamp(1.0 - abs(n1), 0.0, 1.0), 16.0) + 0.5*pow(clamp(1.0 - abs(n2), 0.0, 1.0), 20.0);   // ridges read as plasma veins
          float patchm = smoothstep(-0.35, 0.55, snoise(q*0.45 + uTime*0.05));
          float energy = 0.35 + uLevel*2.4 + uFlare*3.2 + uBusy*0.5;
          float glow = veins*patchm*(0.12 + 2.2*fres)*energy*1.4;
          vec3 veinCol = mix(mix(uVein, uTint, uTintAmt), uHot, smoothstep(0.6, 2.2, glow));
          vec3 plasma = veinCol*glow + uRim*pow(fres, 1.6)*0.55;
          float aPlasma = clamp(pow(fres, 1.4)*0.6 + glow*0.55, 0.0, 1.0);
          vec3 c = plasma; float a = aPlasma;
          if (uMarble > 0.002) {
            // NIBIRU: an opaque marbled pink planet lit from the upper left, with a soft atmosphere rim
            vec3 mp = vO*1.35; float w = snoise(mp*1.1 + uTime*0.02);
            float m = 0.6*snoise(mp + vec3(w*1.6, 0.0, uTime*0.015)) + 0.3*snoise(mp*2.1 + w);
            vec3 marble = mix(vec3(0.72,0.12,0.4), vec3(0.98,0.62,0.82), smoothstep(-0.25, 0.55, m));
            marble = mix(marble, vec3(1.0,0.9,0.96), smoothstep(0.55, 0.9, m)*0.7);
            marble = mix(marble, vec3(0.45,0.05,0.24), smoothstep(-0.4, -0.75, m)*0.6);
            float lam = clamp(dot(vN, normalize(vec3(-0.55, 0.6, 0.6))), 0.001, 1.0);
            vec3 planet = marble*(0.1 + 0.85*pow(lam, 0.85)) + uRim*pow(fres, 1.8)*0.7 + veinCol*glow*0.12;
            c = mix(plasma, planet, uMarble); a = mix(aPlasma, 1.0, uMarble);
          }
          gl_FragColor = vec4(c, a);
        }`,
    }));
    shell.renderOrder = 2;
    this.planet.add(shell);
  }

  private buildMoons() {
    const tex = haloTexture();
    for (const a of AGENTS) {
      const o = ORBITS[a.id]; if (!o) continue;
      const color = new THREE.Color(a.color);
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(o.size, 32, 24), new THREE.ShaderMaterial({
        uniforms: { uColor: { value: color }, uBoost: { value: 0 } },
        vertexShader: `varying vec3 vN; varying vec3 vV; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vN = normalize(mat3(modelMatrix)*normal); vV = normalize(cameraPosition-w.xyz); gl_Position = projectionMatrix*viewMatrix*w; }`,
        fragmentShader: `varying vec3 vN; varying vec3 vV; uniform vec3 uColor; uniform float uBoost; void main(){ float f = clamp(abs(dot(vN,vV)), 0.0, 1.0);
          vec3 c = uColor*(0.35 + 0.9*pow(clamp(1.0-f, 0.0, 1.0), 1.5)) + vec3(1.0)*pow(clamp(f, 0.0, 1.0), 8.0)*0.6; gl_FragColor = vec4(c*(1.0+uBoost*1.8), 1.0); }`,
      }));
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.6 }));
      halo.scale.setScalar(o.size * 7);
      mesh.add(halo);
      const pts = new THREE.EllipseCurve(0, 0, o.r, o.r, 0, Math.PI * 2).getPoints(220).map((p) => new THREE.Vector3(p.x, 0, p.y));
      const orbit = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.12, depthWrite: false, blending: THREE.AdditiveBlending }));
      const pivot = new THREE.Group(); pivot.rotation.set(o.tilt, o.node, 0); pivot.add(orbit); pivot.add(mesh);
      this.system.add(pivot);
      const label = document.createElement('div');
      label.className = 'core-moon-label'; label.dataset.agent = a.id; label.style.setProperty('--c', a.color);
      label.innerHTML = `<span class="moon-dot"></span><span class="moon-name">${a.name}</span><span class="moon-title">${a.title}</span>`;
      this.labelLayer.appendChild(label);
      this.moons.push({ id: a.id, mesh, halo, orbit, o, color, label, boost: 0 });
    }
  }

  private buildBeam() {
    const g = new THREE.CylinderGeometry(0.012, 0.035, 1, 12, 1, true); g.translate(0, 0.5, 0); g.rotateX(Math.PI / 2);
    const m = new THREE.Mesh(g, new THREE.ShaderMaterial({
      uniforms: { uColor: { value: new THREE.Color('#ffffff') }, uTime: this.u.uTime, uOn: { value: 0 } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
      fragmentShader: `varying vec2 vUv; uniform vec3 uColor; uniform float uTime, uOn; void main(){ float pulses = 0.45 + 0.55*smoothstep(0.7, 1.0, sin((vUv.y*14.0 - uTime*9.0)));
        gl_FragColor = vec4(uColor * pulses * uOn * 1.6, 1.0); }`,
    }));
    m.visible = false; this.system.add(m);
    return m;
  }

  // ------------------------------------------------------------------ public API
  /** Stop rendering (the universe is on screen). */
  pause() { this.paused = true; }
  resume() { this.paused = false; this.timer.update(); }
  /** Arriving from the universe: the planet grows out of the star's light. */
  enter() { this.resize(); this.cur.x = this.target.x; this.cur.y = this.target.y; this.cur.s = this.target.s * 0.04; this.pulse(1.8); }
  setSkin(s: Skin) { this.skinTarget = SKINS[s]; }

  setLayout(l: Layout) { this.layout = l; this.resize(); }

  setActive(id: AgentId | null) {
    this.active = id;
    this.moons.forEach((m) => m.label.classList.toggle('is-active', m.id === id));
  }

  setHover(id: AgentId | null) { this.hovered = id; this.moons.forEach((m) => m.label.classList.toggle('is-hover', m.id === id)); }

  setBusy(b: number) { this.u.uBusy.value = b; }

  /** Pulse the planet (a scream peak, a successful step). */
  pulse(amount = 1) { this.flare = Math.max(this.flare, amount); }

  setLabelsVisible(v: boolean) { this.labelLayer.style.opacity = v ? '1' : '0'; }

  /** Screen-space rect of the planet (CSS px), for DOM layouts around it. */
  planetRect() {
    const c = this.toScreen(new THREE.Vector3(this.cur.x, this.cur.y, 0));
    const e = this.toScreen(new THREE.Vector3(this.cur.x + this.cur.s, this.cur.y, 0));
    return { x: c.x, y: c.y, r: Math.abs(e.x - c.x) };
  }

  /** Video -> particles -> into the planet. rect is the DOM rect of the video element. */
  dissolve(video: HTMLVideoElement, rect: DOMRect, onDone?: () => void) { this.startParticles(video, rect, 0, onDone); }
  /** Planet -> particles -> the finished video at rect. */
  assemble(video: HTMLVideoElement, rect: DOMRect, onDone?: () => void) { this.startParticles(video, rect, 1, onDone); }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    removeEventListener('pointermove', this.onMove);
    this.moons.forEach((m) => m.label.remove());
    this.renderer.dispose();
  }

  // ------------------------------------------------------------------ internals
  private onMove = (e: PointerEvent) => { this.mouse.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1); };

  private visible() {
    const h = 2 * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * this.camera.position.z;
    return { w: h * this.camera.aspect, h };
  }

  private toScreen(v: THREE.Vector3) {
    const p = v.clone().project(this.camera);
    const r = this.canvas.getBoundingClientRect();
    return { x: (p.x * 0.5 + 0.5) * r.width + r.left, y: (-p.y * 0.5 + 0.5) * r.height + r.top };
  }

  private toWorld(x: number, y: number) {
    const r = this.canvas.getBoundingClientRect(); const vis = this.visible();
    return new THREE.Vector3(((x - r.left) / r.width - 0.5) * vis.w, -((y - r.top) / r.height - 0.5) * vis.h, 0);
  }

  private resize() {
    const el = this.canvas.parentElement ?? this.canvas;
    const w = el.clientWidth, h = el.clientHeight;
    this.renderer.setSize(w, h, false);
    this.composer.setSize(w, h);
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
    const vis = this.visible();
    const pxPerWorld = h / vis.h;
    // where the planet sits on each screen (CSS px) and how far its outermost moon may reach
    const L: Record<Layout, { cx: number; cy: number; outer: number }> = {
      login: w > h * 1.25 ? { cx: w * 0.35, cy: h * 0.5, outer: Math.min(w * 0.29, h * 0.6) } : { cx: w * 0.5, cy: h * 0.36, outer: Math.min(w * 0.44, h * 0.36) },
      clips: w < h ? { cx: w * 0.5, cy: h * 0.3, outer: w * 0.4 } : { cx: w * 0.795, cy: h * 0.375, outer: Math.min(w * 0.19, h * 0.4) },
      upload: { cx: w * 0.5, cy: h * 0.475, outer: Math.min(w * 0.3, h * 0.37) },
      studio: { cx: w * 0.5, cy: h * 0.455, outer: Math.min(w * 0.32, h * 0.5) },
      result: { cx: w * 0.5, cy: h * 0.53, outer: Math.min(w * 0.5, h * 0.82) },
    };
    const o = L[this.layout];
    const c = new THREE.Vector3(((o.cx / w) - 0.5) * vis.w, -((o.cy / h) - 0.5) * vis.h, 0);
    this.target = { x: c.x, y: c.y, s: o.outer / (3.3 * pxPerWorld) };
  }

  private startParticles(video: HTMLVideoElement, rect: DOMRect, mode: 0 | 1, onDone?: () => void) {
    if (this.particles) { this.scene.remove(this.particles); this.particles.geometry.dispose(); }
    const cols = 132, rows = Math.round(cols * (rect.height / rect.width));
    const n = cols * rows; const uv = new Float32Array(n * 2); const seed = new Float32Array(n * 4);
    for (let j = 0, k = 0; j < rows; j++) for (let i = 0; i < cols; i++, k++) {
      uv[k * 2] = (i + 0.5) / cols; uv[k * 2 + 1] = 1 - (j + 0.5) / rows;
      seed.set([Math.random(), Math.random(), Math.random(), Math.random()], k * 4);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    g.setAttribute('aUv', new THREE.BufferAttribute(uv, 2)); g.setAttribute('aSeed', new THREE.BufferAttribute(seed, 4));
    const tl = this.toWorld(rect.left, rect.top), br = this.toWorld(rect.right, rect.bottom);
    const tex = new THREE.VideoTexture(video); tex.colorSpace = THREE.SRGBColorSpace;
    const pxPerWorld = (rect.width / (br.x - tl.x));
    const mat = new THREE.ShaderMaterial({
      uniforms: {
        uVideo: { value: tex }, uP: { value: 0 }, uMode: { value: mode }, uTL: { value: tl }, uBR: { value: br },
        uC: { value: new THREE.Vector3() }, uR: { value: 0.5 }, uSize: { value: (rect.width / cols) * 1.08 * this.renderer.getPixelRatio() }, uVein: this.u.uVein, uTime: this.u.uTime, uPxW: { value: pxPerWorld },
      },
      transparent: true, depthWrite: false, blending: THREE.NormalBlending,
      vertexShader: `${NOISE} attribute vec2 aUv; attribute vec4 aSeed; uniform sampler2D uVideo; uniform float uP, uMode, uSize, uTime; uniform vec3 uTL, uBR, uC; uniform float uR;
        varying vec3 vCol; varying float vK; varying float vA;
        void main(){
          vec3 start = vec3(mix(uTL.x, uBR.x, aUv.x), mix(uBR.y, uTL.y, aUv.y), 0.0);
          vec3 dir = normalize(vec3(aSeed.x-0.5, aSeed.y-0.5, aSeed.z-0.5)+1e-4);
          vec3 end = uC + dir*uR*(0.25 + 0.7*aSeed.w);
          float side = (uC.x > start.x) ? (1.0 - aUv.x) : aUv.x;
          float delay = side*0.42 + aSeed.w*0.2;
          float p = (uMode < 0.5) ? uP : 1.0 - uP;
          float k = clamp((p - delay)/0.42, 0.0, 1.0); k = k*k*(3.0-2.0*k);
          vec3 mid = mix(start, end, 0.5) + vec3(0.0, (aSeed.y-0.5)*1.4, (aSeed.x-0.3)*1.6) + dir*0.4;
          vec3 a = mix(start, mid, k); vec3 b = mix(mid, end, k); vec3 pos = mix(a, b, k);
          float sw = k*k*6.2831*(0.6+aSeed.z); vec3 rel = pos - uC; pos = uC + vec3(rel.x*cos(sw)-rel.z*sin(sw), rel.y, rel.x*sin(sw)+rel.z*cos(sw));
          pos += vec3(snoise(vec3(aUv*6.0, uTime*0.6)), snoise(vec3(aUv*6.0+3.0, uTime*0.6)), 0.0)*0.06*k*(1.0-k)*4.0;
          vCol = texture2D(uVideo, aUv).rgb; vK = k; vA = 1.0;
          vec4 mv = modelViewMatrix*vec4(pos,1.0);
          gl_PointSize = uSize*(1.0 - 0.75*k) * (9.0 / -mv.z);
          gl_Position = projectionMatrix*mv;
        }`,
      fragmentShader: `varying vec3 vCol; varying float vK; uniform vec3 uVein; void main(){ vec2 c = gl_PointCoord-0.5; float d = max(abs(c.x), abs(c.y));
          float sq = smoothstep(0.5, 0.38, d); float rd = smoothstep(0.5, 0.0, length(c)); float s = mix(sq, rd, vK);
          vec3 col = mix(vCol, uVein*1.4 + vCol*0.5, smoothstep(0.15, 0.85, vK));
          float a = s*(1.0 - smoothstep(0.85, 1.0, vK)*0.8);
          if (a < 0.02) discard;
          gl_FragColor = vec4(col, a); }`,
    });
    const pts = new THREE.Points(g, mat); pts.frustumCulled = false; pts.renderOrder = 5;
    this.particles = pts; this.scene.add(pts);
    this.pState = { mode, p: 0, dur: mode === 0 ? 2.9 : 2.4, onDone: onDone ?? null, running: true };
  }

  private loop = () => {
    this.raf = requestAnimationFrame(this.loop);
    this.timer.update();
    if (this.paused) return;
    const dt = Math.min(0.05, this.timer.getDelta());
    const t = this.timer.getElapsed();
    this.u.uTime.value = t;

    // skin crossfade
    const k = 1 - Math.exp(-dt * 3);
    const S = this.skinTarget;
    this.u.uVein.value.lerp(new THREE.Color(S.vein), k); this.u.uHot.value.lerp(new THREE.Color(S.hot), k); this.u.uCore.value.lerp(new THREE.Color(S.core), k);
    this.u.uRim.value.lerp(new THREE.Color(S.rim), k); this.u.uNode.value.lerp(new THREE.Color(S.node), k);
    this.u.uMarble.value += (S.marble - this.u.uMarble.value) * k;

    // audio reactivity
    let lvl = this.levelSource ? this.levelSource() : 0;
    if (!Number.isFinite(lvl)) lvl = 0;
    this.level += (lvl - this.level) * (lvl > this.level ? 0.5 : 0.08);
    this.flare *= Math.exp(-dt * 2.4);
    this.u.uLevel.value = this.level; this.u.uFlare.value = this.flare;

    // layout easing + gentle parallax
    const e = 1 - Math.exp(-dt * 2.2);
    this.cur.x += (this.target.x - this.cur.x) * e; this.cur.y += (this.target.y - this.cur.y) * e; this.cur.s += (this.target.s - this.cur.s) * e;
    this.system.position.set(this.cur.x, this.cur.y, 0);
    this.system.scale.setScalar(this.cur.s);
    this.system.rotation.x = 0.18 + this.mouse.y * 0.06;
    this.system.rotation.y = this.mouse.x * 0.08;
    this.planet.rotation.y = t * 0.06;
    this.camera.position.x = this.mouse.x * 0.12; this.camera.position.y = this.mouse.y * 0.08; this.camera.lookAt(0, 0, 0);

    // active agent tint
    const act = this.moons.find((m) => m.id === this.active);
    const tintTarget = act ? 1 : 0;
    this.u.uTintAmt.value += (tintTarget * 0.55 - this.u.uTintAmt.value) * k;
    if (act) this.u.uTint.value.lerp(act.color, k);

    // moons
    const rect = this.canvas.getBoundingClientRect();
    const wp = new THREE.Vector3();
    for (const m of this.moons) {
      const ang = m.o.phase + t * m.o.speed * (this.u.uBusy.value > 0.5 ? 1.6 : 1);
      m.mesh.position.set(Math.cos(ang) * m.o.r, 0, Math.sin(ang) * m.o.r);
      const dim = this.u.uBusy.value > 0.5 && !['sync', 'sent', 'pow', 'hook'].includes(m.id);
      const want = m.id === this.active ? 1 : m.id === this.hovered ? 0.6 : dim ? -0.55 : 0;
      m.boost += (want - m.boost) * k * 1.5;
      (m.mesh.material as THREE.ShaderMaterial).uniforms.uBoost.value = m.boost;
      m.mesh.scale.setScalar(Math.max(0.35, 1 + m.boost * 0.9));
      (m.halo.material as THREE.SpriteMaterial).opacity = Math.max(0.08, 0.45 + m.boost * 0.55);
      m.label.classList.toggle('is-dim', dim);
      (m.orbit.material as THREE.LineBasicMaterial).opacity = 0.1 + m.boost * 0.35;
      m.mesh.getWorldPosition(wp);
      const s = this.toScreen(wp);
      const behind = wp.z < -0.15 * this.cur.s && Math.hypot(wp.x - this.cur.x, wp.y - this.cur.y) < this.cur.s * 1.05;
      m.label.style.transform = `translate3d(${(s.x - rect.left).toFixed(1)}px, ${(s.y - rect.top).toFixed(1)}px, 0)`;
      m.label.classList.toggle('is-behind', behind);
    }

    // beam from the active moon into the planet
    if (act) {
      const from = act.mesh.getWorldPosition(new THREE.Vector3());
      const to = new THREE.Vector3(this.cur.x, this.cur.y, 0);
      const local = this.system.worldToLocal(from.clone()); const lto = this.system.worldToLocal(to.clone());
      this.beam.position.copy(local); this.beam.lookAt(this.system.localToWorld(lto.clone()));
      const len = local.distanceTo(lto) - 1.0;
      this.beam.scale.set(1, 1, Math.max(0.01, len));
      (this.beam.material as THREE.ShaderMaterial).uniforms.uColor.value.copy(act.color);
      (this.beam.material as THREE.ShaderMaterial).uniforms.uOn.value = 1;
      this.beam.visible = true;
    } else this.beam.visible = false;

    // particles
    if (this.particles && this.pState.running) {
      const ps = this.pState;
      ps.p = Math.min(1, ps.p + dt / ps.dur);
      const mu = (this.particles.material as THREE.ShaderMaterial).uniforms;
      mu.uP.value = ps.p; mu.uC.value.set(this.cur.x, this.cur.y, 0); mu.uR.value = this.cur.s * 0.9;
      if (ps.mode === 0 && ps.p > 0.55) this.flare = Math.max(this.flare, 0.6);
      if (ps.p >= 1) {
        ps.running = false;
        const cb = ps.onDone; ps.onDone = null;
        if (ps.mode === 0) { this.scene.remove(this.particles); this.pulse(1.2); }
        else setTimeout(() => { if (this.particles) this.scene.remove(this.particles); }, 250);
        cb?.();
      }
    }

    this.bloom.strength = (0.72 + this.level * 0.45 + this.flare * 0.35) * (1.0 - 0.5 * this.u.uMarble.value);
    this.composer.render();
  };
}
