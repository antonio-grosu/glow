/**
 * Synthetic concert scene used to render PLACEHOLDER footage (fan phones + official cams).
 * One deterministic master timeline (timeline.json); every camera sees the same show, so the
 * clips are truly in sync, like the real mini-event the team will film.
 * Driven offline by make_media.py: window.__renderFrame(t) -> JPEG data URL.
 */
import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import '@fontsource/anton';
import TL from './timeline.json';

type Cam = { kind: string; w: number; h: number; start: number; end: number; pos: number[]; pos2?: number[]; look: number[]; fov: number; shake: number; seed: number; blocked?: number[] };

const params = new URLSearchParams(location.search);
const camName = params.get('cam') || 'fan_01';
const CAM = (TL.cams as Record<string, Cam>)[camName];
const W = CAM.w, H = CAM.h;
const BEAT = 60 / TL.bpm;
const GREEN = new THREE.Color('#19ff3c');

// ---------------------------------------------------------------- helpers
function mulberry32(seed: number) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const smooth = (a: number, b: number, x: number) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const inR = (t: number, r: number[]) => t >= r[0] && t < r[1];

/** Show state at master time t: everything the lights, crowd and cameras react to. */
function show(t: number) {
  const beatPos = t / BEAT;
  const phase = beatPos - Math.floor(beatPos);
  const inDrop = (t >= TL.drop && t < TL.chorus[0]) || (t >= TL.drop2 && t < TL.outro);
  const inChorus = inR(t, TL.chorus);
  const inBreak = inR(t, TL.break);
  let energy = 0.35 + 0.3 * smooth(0, TL.drop, t);
  if (inDrop) energy = 1.0;
  if (inChorus) energy = 0.78;
  if (inBreak) energy = 0.12;
  if (t >= TL.outro) energy = 1.0 - 0.7 * smooth(TL.outro, TL.duration, t);
  const riser = smooth(TL.drop - 2.4, TL.drop, t) * (t < TL.drop ? 1 : 0) + smooth(TL.break[0], TL.drop2, t) * (inBreak ? 1 : 0);
  const kick = Math.exp(-phase * 7) * (inDrop ? 1 : inBreak ? 0 : 0.55);
  // strobe: 8ths in drops, accelerating during the riser
  let strobe = 0;
  if (inDrop) { const p8 = (beatPos * 2) % 1; strobe = p8 < 0.18 ? 1 : 0; }
  if (riser > 0) { const rate = 2 + 14 * riser; const p = (t * rate) % 1; strobe = Math.max(strobe, p < 0.25 ? riser : 0); }
  const sinceDrop = Math.min(t - TL.drop >= 0 ? t - TL.drop : 99, t - TL.drop2 >= 0 ? t - TL.drop2 : 99);
  const dropHit = Math.exp(-Math.max(0, sinceDrop) * 1.6) * (sinceDrop < 6 ? 1 : 0);
  const jump = inDrop ? Math.abs(Math.sin(Math.PI * phase)) * 0.32 : inChorus ? Math.abs(Math.sin(Math.PI * phase)) * 0.06 : 0.02;
  const armsUp = inDrop ? 0.72 : inChorus ? 0.45 : inBreak ? 0.6 : 0.12 + 0.2 * riser;
  const phonesUp = inChorus ? 0.8 : inDrop ? 0.4 : inBreak ? 0.85 : 0.18 + 0.1 * smooth(0, 10, t);
  let pyro = 0;
  for (const w of TL.pyro) if (t >= w[0] && t < w[1] + 1.2) pyro = Math.max(pyro, Math.exp(-((t - w[0]) % (BEAT * 2)) * 2.2));
  return { t, beatPos, phase, inDrop, inChorus, inBreak, energy, riser, kick, strobe, dropHit, jump, armsUp, phonesUp, pyro };
}
type Show = ReturnType<typeof show>;

// ---------------------------------------------------------------- renderer
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1);
renderer.setSize(W, H);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 0.92;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const FOG = new THREE.Color('#05070d');
scene.background = FOG.clone();
const camera = new THREE.PerspectiveCamera(CAM.fov, W / H, 0.05, 1400);

const shared = {
  uTime: { value: 0 }, uEnergy: { value: 0 }, uKick: { value: 0 }, uStrobe: { value: 0 }, uPyro: { value: 0 },
  uJump: { value: 0 }, uPhase: { value: 0 }, uArms: { value: 0 }, uPhones: { value: 0 }, uChorus: { value: 0 },
  uFogDensity: { value: 0.0105 }, uFogColor: { value: FOG },
  uStage: { value: new THREE.Vector3(0, 8, -44) },
};

const FOG_GLSL = /* glsl */`
  uniform float uFogDensity; uniform vec3 uFogColor;
  vec3 applyFog(vec3 c, float d){ float f = 1.0 - exp(-uFogDensity*uFogDensity*d*d); return mix(c, uFogColor, clamp(f,0.0,1.0)); }
`;

// ---------------------------------------------------------------- sky, stars, sea, ground
{
  const sky = new THREE.Mesh(new THREE.SphereGeometry(1000, 32, 16), new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false,
    uniforms: { uTime: shared.uTime },
    vertexShader: `varying vec3 vDir; void main(){ vDir = normalize(position); gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
    fragmentShader: `varying vec3 vDir;
      float h(vec3 p){ return fract(sin(dot(p, vec3(12.9898,78.233,45.164)))*43758.5453); }
      void main(){
        float y = vDir.y;
        vec3 top = vec3(0.004,0.006,0.016), hor = vec3(0.035,0.03,0.07);
        vec3 c = mix(hor, top, smoothstep(-0.02, 0.45, y));
        // moon glow over the sea, behind the stage
        vec3 moonDir = normalize(vec3(0.35, 0.16, -1.0));
        float md = max(dot(vDir, moonDir), 0.0);
        c += vec3(0.6,0.65,0.8) * pow(md, 2400.0) * 3.0 + vec3(0.06,0.07,0.12)*pow(md, 40.0);
        // stars
        vec3 g = floor(vDir*420.0);
        float s = step(0.9965, h(g)) * smoothstep(0.02, 0.3, y);
        c += vec3(0.8,0.85,1.0)*s*0.9;
        gl_FragColor = vec4(c,1.0);
      }`,
  }));
  scene.add(sky);

  // Black Sea behind the stage: dark water with the moon's reflection
  const sea = new THREE.Mesh(new THREE.PlaneGeometry(2400, 1200, 1, 1), new THREE.ShaderMaterial({
    uniforms: { ...shared },
    vertexShader: `varying vec3 vW; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; gl_Position = projectionMatrix*viewMatrix*w; }`,
    fragmentShader: `varying vec3 vW; uniform float uTime; ${FOG_GLSL}
      float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)))*43758.5453); }
      void main(){
        vec3 c = vec3(0.006,0.01,0.02);
        float streak = exp(-abs(vW.x - 0.35*(-vW.z) - 20.0)*0.02) ;
        float sparkle = step(0.985, h(floor(vW.xz*vec2(0.6,0.25) + vec2(0.0, uTime*0.7))));
        c += vec3(0.35,0.38,0.5)*streak*(0.15 + 0.85*sparkle)*0.45;
        float d = length(vW - cameraPosition);
        gl_FragColor = vec4(applyFog(c, d*0.35), 1.0);
      }`,
  }));
  sea.rotation.x = -Math.PI / 2; sea.position.set(0, -0.2, -660); scene.add(sea);

  const sand = new THREE.Mesh(new THREE.PlaneGeometry(400, 160), new THREE.ShaderMaterial({
    uniforms: { ...shared },
    vertexShader: `varying vec3 vW; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; gl_Position = projectionMatrix*viewMatrix*w; }`,
    fragmentShader: `varying vec3 vW; uniform float uEnergy; uniform float uStrobe; uniform vec3 uStage; ${FOG_GLSL}
      void main(){
        float near = exp(-length(vW.xz - vec2(0.0,-30.0))*0.03);
        vec3 c = vec3(0.012,0.011,0.01) + vec3(0.004,0.016,0.006)*near*(0.4+uEnergy) + vec3(0.012)*uStrobe*near;
        gl_FragColor = vec4(applyFog(c, length(vW-cameraPosition)), 1.0);
      }`,
  }));
  sand.rotation.x = -Math.PI / 2; sand.position.set(0, 0, 0); scene.add(sand);

  // distant coast lights (Costinești / Tuzla)
  const rnd = mulberry32(99);
  const pts: number[] = []; const cols: number[] = [];
  for (let i = 0; i < 900; i++) {
    const side = rnd() < 0.5 ? -1 : 1;
    const x = side * (140 + rnd() * 420);
    const z = -60 - rnd() * 260 + Math.abs(x) * 0.25;
    pts.push(x, 0.5 + rnd() * 6, z);
    const warm = rnd();
    cols.push(1.0, 0.75 + 0.2 * warm, 0.45 + 0.3 * warm);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(cols, 3));
  scene.add(new THREE.Points(g, new THREE.PointsMaterial({ size: 1.6, vertexColors: true, sizeAttenuation: false, transparent: true, opacity: 0.75 })));
}

// ---------------------------------------------------------------- stage structure
const stage = new THREE.Group(); scene.add(stage);
{
  const dark = new THREE.MeshBasicMaterial({ color: '#07080a' });
  const deck = new THREE.Mesh(new THREE.BoxGeometry(44, 1.6, 12), dark);
  deck.position.set(0, 0.8, -40); stage.add(deck);
  const trussMat = new THREE.MeshBasicMaterial({ color: '#15171c' });
  const tube = (w: number, h: number, d: number, x: number, y: number, z: number) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), trussMat); m.position.set(x, y, z); stage.add(m); };
  tube(48, 0.8, 0.8, 0, 17.5, -38.5); // front roof truss
  tube(48, 0.8, 0.8, 0, 17.5, -45);
  for (const x of [-23.5, 23.5]) { tube(0.9, 17.5, 0.9, x, 8.75, -38.5); tube(0.9, 17.5, 0.9, x, 8.75, -45); }
  // PA hangs
  for (const x of [-19.5, 19.5]) tube(1.6, 7, 1.6, x, 12.5, -38);
  // barrier
  const barrier = new THREE.Mesh(new THREE.BoxGeometry(46, 1.15, 0.15), new THREE.MeshBasicMaterial({ color: '#202329' }));
  barrier.position.set(0, 0.58, -32.6); stage.add(barrier);
  // FOH tent
  const foh = new THREE.Mesh(new THREE.BoxGeometry(6, 3, 4), dark); foh.position.set(0, 1.5, 9); scene.add(foh);
}

// LED wall: the festival's ▼, artist name, strobes, pixel grid
const nameTex = (() => {
  const c = document.createElement('canvas'); c.width = 2048; c.height = 768;
  const g = c.getContext('2d')!;
  g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = '#fff'; g.font = '560px Anton'; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText('YEAT', c.width / 2, c.height / 2 + 30);
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  return { tex, redraw: () => { g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height); g.fillStyle = '#fff'; g.font = '560px Anton'; g.fillText('YEAT', c.width / 2, c.height / 2 + 30); tex.needsUpdate = true; } };
})();
const ledMat = new THREE.ShaderMaterial({
  uniforms: { ...shared, uName: { value: nameTex.tex }, uGreen: { value: GREEN }, uRes: { value: new THREE.Vector2(190, 72) }, uSide: { value: 0 } },
  vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
  fragmentShader: `varying vec2 vUv; uniform float uTime,uEnergy,uKick,uStrobe,uChorus,uSide; uniform sampler2D uName; uniform vec3 uGreen; uniform vec2 uRes;
    float tri(vec2 p, float s){ // inverted triangle SDF-ish, centred
      p.y = -p.y; p /= s; const float k = 1.7320508; p.x = abs(p.x) - 1.0; p.y = p.y + 1.0/k;
      if (p.x + k*p.y > 0.0) p = vec2(p.x - k*p.y, -k*p.x - p.y)/2.0; p.x -= clamp(p.x, -2.0, 0.0); return -length(p)*sign(p.y)*s; }
    void main(){
      vec2 uv = vUv; vec2 p = (uv - 0.5) * vec2(uRes.x/uRes.y, 1.0);
      vec3 c = vec3(0.0);
      // moving bands
      float bands = smoothstep(0.35, 0.5, sin((uv.y*7.0 - uTime*1.6) ) * 0.5 + 0.5);
      c += uGreen * bands * 0.16 * (0.4 + uEnergy);
      // nested triangles tunnel, zooming with the kick
      float z = fract(uTime*0.45 + uKick*0.08);
      for (int i=0;i<5;i++){
        float s = 0.18 + (float(i)+z)*0.26;
        float d = abs(tri(p, s));
        c += uGreen * smoothstep(0.022, 0.0, d) * (0.3 + uEnergy*0.8) * (1.0 - float(i)*0.17);
      }
      float core = tri(p, 0.28 + uKick*0.05);
      c += uGreen * smoothstep(0.02, -0.02, core) * (0.25 + 0.75*uKick) * (1.0-uChorus*0.7);
      // artist name in the chorus
      if (uSide < 0.5) {
        vec2 nuv = vec2(uv.x, uv.y*0.98+0.01);
        float n = texture2D(uName, nuv).r;
        c = mix(c, vec3(0.62)*(0.85+0.25*uKick), n*uChorus);
        c += uGreen*0.08*uChorus;
      }
      // strobe
      c = mix(c, vec3(1.0, 1.0, 1.0), uStrobe*0.5);
      // LED pixel grid
      vec2 g = fract(uv*uRes);
      float px = smoothstep(0.0, 0.18, g.x)*smoothstep(1.0, 0.82, g.x)*smoothstep(0.0, 0.18, g.y)*smoothstep(1.0, 0.82, g.y);
      c *= 0.35 + 0.65*px;
      gl_FragColor = vec4(c*0.9, 1.0);
    }`,
});
{
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(36, 13.6), ledMat);
  wall.position.set(0, 9.2, -44.4); stage.add(wall);
  for (const x of [-27.5, 27.5]) {
    const m = ledMat.clone(); m.uniforms = { ...ledMat.uniforms, uRes: { value: new THREE.Vector2(40, 72) }, uSide: { value: 1 } };
    const side = new THREE.Mesh(new THREE.PlaneGeometry(6.5, 11.5), m); side.position.set(x, 9.5, -39.5); side.rotation.y = -Math.sign(x) * 0.18; stage.add(side);
  }
}

// ---------------------------------------------------------------- people
function personGeometry() {
  const body = new THREE.CapsuleGeometry(0.21, 0.72, 3, 8); body.translate(0, 0.95, 0);
  const head = new THREE.SphereGeometry(0.12, 10, 8); head.translate(0, 1.6, 0);
  const sh = new THREE.CapsuleGeometry(0.1, 0.36, 2, 6); sh.rotateZ(Math.PI / 2); sh.translate(0, 1.36, 0);
  return mergeGeometries([body.toNonIndexed(), head.toNonIndexed(), sh.toNonIndexed()])!;
}
function armsGeometry() {
  const a = new THREE.CapsuleGeometry(0.034, 0.58, 2, 6); a.translate(0, 0.29, 0); a.rotateZ(-0.3); a.translate(0.2, 1.38, 0);
  const ha = new THREE.SphereGeometry(0.055, 6, 5); ha.translate(0.2 + Math.sin(0.3) * 0.62, 1.38 + Math.cos(0.3) * 0.62, 0);
  const hb = ha.clone(); hb.translate(-2 * (0.2 + Math.sin(0.3) * 0.62), 0, 0);
  const b = new THREE.CapsuleGeometry(0.034, 0.58, 2, 6); b.translate(0, 0.29, 0); b.rotateZ(0.3); b.translate(-0.2, 1.38, 0);
  return mergeGeometries([a.toNonIndexed(), b.toNonIndexed(), ha.toNonIndexed(), hb.toNonIndexed()])!;
}

const CROWD_VS = /* glsl */`
  attribute float aRand; attribute float aRand2;
  uniform float uTime, uJump, uPhase, uArms; uniform float uIsArms;
  varying vec3 vN; varying vec3 vW; varying float vR;
  void main(){
    vec3 p = position;
    float lift = uJump * abs(sin(3.14159*(uPhase + aRand*0.35))) * (0.5 + aRand2);
    float sway = 0.04*sin(uTime*2.1 + aRand*40.0);
    if (uIsArms > 0.5) { float up = smoothstep(aRand2 - 0.08, aRand2, uArms); p *= up; p.y -= (1.0-up)*2.0; }
    vec4 w = modelMatrix * instanceMatrix * vec4(p, 1.0);
    w.y += lift; w.x += sway;
    vW = w.xyz; vR = aRand;
    vN = normalize(mat3(modelMatrix * instanceMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;
const CROWD_FS = /* glsl */`
  uniform float uEnergy, uStrobe, uPyro, uKick, uTime; uniform vec3 uStage; ${FOG_GLSL}
  varying vec3 vN; varying vec3 vW; varying float vR;
  void main(){
    vec3 toStage = normalize(uStage - vW);
    float rim = pow(max(dot(vN, toStage), 0.0), 2.0);
    float dist = length(vW.xz - vec2(0.0, -40.0));
    float atten = 1.0/(1.0 + dist*dist*0.0016);
    vec3 green = vec3(0.1, 1.0, 0.24);
    float hgt = smoothstep(0.9, 1.8, vW.y);           // faces and shoulders catch the light, legs stay dark
    float var = 0.55 + 0.9*fract(vR*13.7);              // every person a little different
    float lit = rim * atten * hgt * var;
    vec3 vd = normalize(cameraPosition - vW);
    float camD = length(cameraPosition - vW);
    float edge = pow(1.0 - abs(dot(vN, vd)), 3.0) * max(dot(toStage, -vd), 0.0) * atten * 2.2 * smoothstep(1.2, 7.0, camD);   // back-lit edge; people right at the lens stay black
    vec3 c = vec3(0.004, 0.005, 0.007) + green * edge * (0.12 + 0.2*uEnergy) * hgt + vec3(0.9,1.0,0.9) * edge * uStrobe * 0.15;
    c += mix(green, vec3(0.8,0.9,0.85), 0.35) * lit * (0.25 + 0.55*uEnergy + 0.45*uKick) * 0.13;
    c += vec3(1.0) * lit * uStrobe * 0.3;
    c += vec3(1.0, 0.45, 0.12) * lit * uPyro * 0.8;
    // beam sweeps grazing the crowd from above
    float sweep = pow(0.5+0.5*sin(vW.x*0.22 + vW.z*0.08 + uTime*1.3), 12.0);
    c += vec3(0.5, 0.75, 1.0) * sweep * max(vN.y, 0.0) * 0.18 * uEnergy;
    gl_FragColor = vec4(applyFog(c, length(vW - cameraPosition)), 1.0);
  }`;

const crowdPositions: THREE.Vector3[] = [];
{
  const rnd = mulberry32(2027);
  const N = 9000;
  const body = new THREE.InstancedMesh(personGeometry(), new THREE.ShaderMaterial({ uniforms: { ...shared, uIsArms: { value: 0 } }, vertexShader: CROWD_VS, fragmentShader: CROWD_FS }), N);
  const arms = new THREE.InstancedMesh(armsGeometry(), new THREE.ShaderMaterial({ uniforms: { ...shared, uIsArms: { value: 1 } }, vertexShader: CROWD_VS, fragmentShader: CROWD_FS }), N);
  const r1 = new Float32Array(N), r2 = new Float32Array(N);
  const m = new THREE.Matrix4(); const q = new THREE.Quaternion(); const s = new THREE.Vector3(); const e = new THREE.Euler();
  const keepOut = (x: number, z: number) => {
    for (const c of Object.values(TL.cams as Record<string, Cam>)) if (c.kind === 'fan' && Math.hypot(x - c.pos[0], z - c.pos[2]) < 0.55) return true;
    return Math.abs(x) < 3.5 && z > 6.5 && z < 11.5; // FOH
  };
  let i = 0;
  while (i < N) {
    const z = -32.2 + Math.pow(rnd(), 1.35) * 66;
    const width = 34 - Math.max(0, z - 10) * 0.18;
    const x = (rnd() * 2 - 1) * width;
    if (keepOut(x, z)) continue;
    const hs = 0.9 + rnd() * 0.2;
    e.set(0, (rnd() - 0.5) * 0.9, 0); q.setFromEuler(e); s.set(1, hs, 1);
    m.compose(new THREE.Vector3(x, 0, z), q, s);
    body.setMatrixAt(i, m); arms.setMatrixAt(i, m);
    r1[i] = rnd(); r2[i] = rnd();
    crowdPositions.push(new THREE.Vector3(x, 1.95 * hs + 0.15, z));
    i++;
  }
  for (const mesh of [body, arms]) {
    mesh.geometry.setAttribute('aRand', new THREE.InstancedBufferAttribute(r1, 1));
    mesh.geometry.setAttribute('aRand2', new THREE.InstancedBufferAttribute(r2, 1));
    mesh.frustumCulled = false; scene.add(mesh);
  }

  // phone lights: screens / flashlights held up above heads
  const P = crowdPositions.length;
  const pos = new Float32Array(P * 3), rr = new Float32Array(P), ph = new Float32Array(P);
  crowdPositions.forEach((v, k) => { pos[k * 3] = v.x + 0.12; pos[k * 3 + 1] = v.y + 0.12; pos[k * 3 + 2] = v.z; rr[k] = r2[k]; ph[k] = r1[k]; });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('aRand', new THREE.BufferAttribute(rr, 1));
  g.setAttribute('aPh', new THREE.BufferAttribute(ph, 1));
  const phones = new THREE.Points(g, new THREE.ShaderMaterial({
    uniforms: { ...shared, uPx: { value: H / 1280 } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    vertexShader: `attribute float aRand; attribute float aPh; uniform float uPhones, uJump, uPhase, uTime, uPx; varying float vA;
      void main(){
        float on = smoothstep(aRand - 0.05, aRand, uPhones);
        vec3 p = position; p.y += uJump * abs(sin(3.14159*(uPhase + aPh*0.35))) * (0.5 + aRand);
        p.x += 0.04*sin(uTime*2.1 + aPh*40.0);
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        float d = -mv.z;
        vA = on * (0.75 + 0.25*sin(uTime*3.0 + aPh*30.0)) * clamp(1.4 - d*0.004, 0.25, 1.0);
        gl_PointSize = clamp(260.0 / d, 1.4, 22.0) * uPx * on;
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `varying float vA; void main(){ vec2 c = gl_PointCoord - 0.5; float r = length(c);
      float a = smoothstep(0.5, 0.0, r); a = pow(a, 2.2);
      gl_FragColor = vec4(vec3(0.85, 0.92, 1.0) * a * vA * 1.6, 1.0); }`,
  }));
  phones.frustumCulled = false; scene.add(phones);
}

// ---------------------------------------------------------------- artist (back-lit silhouette)
const artist = new THREE.Group();
const artistMat = new THREE.ShaderMaterial({
  uniforms: { ...shared, uSpot: { value: 0 } },
  vertexShader: `varying vec3 vN; varying vec3 vW; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; vN = normalize(mat3(modelMatrix)*normal); gl_Position = projectionMatrix*viewMatrix*w; }`,
  fragmentShader: `varying vec3 vN; varying vec3 vW; uniform float uKick, uStrobe, uSpot, uPyro;
    void main(){ vec3 v = normalize(cameraPosition - vW); float rim = pow(1.0 - abs(dot(vN, v)), 2.5);
      vec3 c = vec3(0.012) + vec3(0.1,1.0,0.25)*rim*(0.6+uKick*0.8) + vec3(1.0)*rim*uStrobe*0.8;
      c += vec3(0.75,0.72,0.7)*uSpot*max(dot(vN, normalize(vec3(0.2,0.5,1.0))),0.0)*0.55;
      c += vec3(1.0,0.5,0.15)*uPyro*0.4*max(vN.z,0.0);
      gl_FragColor = vec4(c,1.0); }`,
});
const limbs: Record<string, THREE.Mesh> = {};
{
  const cap = (r: number, l: number) => { const g = new THREE.CapsuleGeometry(r, l, 4, 10); g.translate(0, -l / 2 - r, 0); return g; };
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.26, 0.62, 4, 12), artistMat); torso.position.y = 1.28; artist.add(torso);
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.15, 16, 12), artistMat); head.position.y = 1.86; artist.add(head);
  for (const [k, x] of [['legL', -0.12], ['legR', 0.12]] as const) { const l = new THREE.Mesh(cap(0.09, 0.78), artistMat); l.position.set(x, 0.95, 0); artist.add(l); limbs[k] = l; }
  for (const [k, x] of [['armL', -0.33], ['armR', 0.33]] as const) { const a = new THREE.Mesh(cap(0.065, 0.6), artistMat); a.position.set(x, 1.6, 0); artist.add(a); limbs[k] = a; }
  const mic = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 0.2), artistMat); mic.position.set(0, -0.7, 0.05); limbs.armR.add(mic);
  artist.position.set(0, 1.6, -36.6); scene.add(artist);
}

// ---------------------------------------------------------------- moving-head beams + lasers
type Beam = { mesh: THREE.Mesh; base: THREE.Vector3; seed: number; mat: THREE.ShaderMaterial };
const beams: Beam[] = [];
const beamGeo = (() => { const g = new THREE.CylinderGeometry(0.15, 4.2, 48, 32, 12, true); g.translate(0, -24, 0); return g; })();
const BEAM_VS = `varying float vAlong; varying vec3 vN; varying vec3 vW; void main(){ vAlong = -position.y/48.0; vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; vN = normalize(mat3(modelMatrix)*normal); gl_Position = projectionMatrix*viewMatrix*w; }`;
const BEAM_FS = `varying float vAlong; varying vec3 vN; varying vec3 vW; uniform vec3 uColor; uniform float uInt;
  void main(){ vec3 v = normalize(cameraPosition - vW); float edge = pow(abs(dot(vN, v)), 1.6);
    float a = pow(1.0 - vAlong, 1.7) * edge * uInt; gl_FragColor = vec4(uColor * a * 0.065, 1.0); }`;
for (let i = 0; i < 12; i++) {
  const mat = new THREE.ShaderMaterial({ uniforms: { uColor: { value: new THREE.Color('#9fffb4') }, uInt: { value: 1 } }, vertexShader: BEAM_VS, fragmentShader: BEAM_FS, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
  const mesh = new THREE.Mesh(beamGeo, mat);
  const base = new THREE.Vector3(-21 + (i * 42) / 11, 17.0, -38.2);
  mesh.position.copy(base); scene.add(mesh);
  beams.push({ mesh, base, seed: i * 1.37, mat });
}
const lasers: { mesh: THREE.Mesh; a: number; mat: THREE.MeshBasicMaterial }[] = [];
{
  const g = new THREE.CylinderGeometry(0.035, 0.035, 90, 6, 1, true); g.translate(0, -45, 0);
  for (let i = 0; i < 20; i++) {
    const mat = new THREE.MeshBasicMaterial({ color: GREEN, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false });
    const mesh = new THREE.Mesh(g, mat); mesh.position.set(0, 12.5, -43); scene.add(mesh);
    lasers.push({ mesh, a: (i / 19 - 0.5) * 1.6, mat });
  }
}

// ---------------------------------------------------------------- pyro (flame columns at the stage edge)
const PYRO_EMITTERS = [-17, -11, -5, 5, 11, 17];
const PER = 160;
const pyroGeo = new THREE.BufferGeometry();
const pyroPos = new Float32Array(PYRO_EMITTERS.length * PER * 3), pyroLife = new Float32Array(PYRO_EMITTERS.length * PER);
pyroGeo.setAttribute('position', new THREE.BufferAttribute(pyroPos, 3));
pyroGeo.setAttribute('aLife', new THREE.BufferAttribute(pyroLife, 1));
const pyroRnd = (() => { const r = mulberry32(7); return Array.from({ length: PYRO_EMITTERS.length * PER }, () => [r(), r(), r(), r()]); })();
const pyro = new THREE.Points(pyroGeo, new THREE.ShaderMaterial({
  uniforms: { uPx: { value: H / 1280 } }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  vertexShader: `attribute float aLife; uniform float uPx; varying float vL; void main(){ vL = aLife; vec4 mv = modelViewMatrix*vec4(position,1.0);
    gl_PointSize = (aLife > 0.0 ? (120.0 + 380.0*aLife) / -mv.z : 0.0) * uPx; gl_Position = projectionMatrix*mv; }`,
  fragmentShader: `varying float vL; void main(){ float r = length(gl_PointCoord-0.5); float a = smoothstep(0.5,0.0,r);
    vec3 hot = vec3(1.0,0.95,0.7), mid = vec3(1.0,0.45,0.08), cool = vec3(0.35,0.08,0.02);
    vec3 c = vL < 0.35 ? mix(hot, mid, vL/0.35) : mix(mid, cool, (vL-0.35)/0.65);
    gl_FragColor = vec4(c * a * (1.0 - vL) * 1.4, 1.0); }`,
}));
pyro.frustumCulled = false; scene.add(pyro);
function updatePyro(t: number) {
  const bursts: number[] = [];
  for (const w of TL.pyro) for (let b = w[0]; b < w[1]; b += BEAT * 2) bursts.push(b);
  let k = 0;
  for (let e = 0; e < PYRO_EMITTERS.length; e++) {
    for (let j = 0; j < PER; j++, k++) {
      const r = pyroRnd[k];
      let life = -1; let bs = 0;
      for (const b of bursts) { const age = t - b - r[0] * 0.5; if (age >= 0 && age < 1.1 + r[1] * 0.4) { life = age / (1.1 + r[1] * 0.4); bs = b; } }
      if (life < 0) { pyroLife[k] = -1; pyroPos[k * 3 + 1] = -100; continue; }
      const age = t - bs - r[0] * 0.5;
      pyroLife[k] = life;
      pyroPos[k * 3] = PYRO_EMITTERS[e] + (r[2] - 0.5) * 0.6 + Math.sin(age * 9 + r[3] * 20) * 0.25 * age;
      pyroPos[k * 3 + 1] = 1.6 + 12 * age - 3.0 * age * age;
      pyroPos[k * 3 + 2] = -34.6 + (r[3] - 0.5) * 0.6;
    }
  }
  pyroGeo.attributes.position.needsUpdate = true; pyroGeo.attributes.aLife.needsUpdate = true;
}

// close occluder (someone's head/arm crossing the lens) for the "unusable footage" moment
const occluder = new THREE.Mesh(new THREE.SphereGeometry(0.16, 20, 14), new THREE.MeshBasicMaterial({ color: '#030303' }));
occluder.visible = false; scene.add(occluder);

// ---------------------------------------------------------------- post: bloom + camera look
const composer = new EffectComposer(renderer);
composer.setPixelRatio(1); composer.setSize(W, H);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(W, H), 0.7, 0.42, 0.62);
composer.addPass(bloom);
const isFan = CAM.kind === 'fan';
const look = new ShaderPass({
  uniforms: { tDiffuse: { value: null }, uTime: { value: 0 }, uFan: { value: isFan ? 1 : 0 }, uExposure: { value: 1 }, uRes: { value: new THREE.Vector2(W, H) } },
  vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
  fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime, uFan, uExposure; uniform vec2 uRes; varying vec2 vUv;
    float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)) + uTime*61.0)*43758.5453); }
    void main(){
      vec2 uv = vUv; vec2 d = uv - 0.5;
      float ca = 0.0018 + 0.0025*uFan;
      vec3 c; c.r = texture2D(tDiffuse, uv + d*ca).r; c.g = texture2D(tDiffuse, uv).g; c.b = texture2D(tDiffuse, uv - d*ca).b;
      c *= uExposure;
      float vig = smoothstep(0.95, 0.25, length(d*vec2(1.0, uRes.y/uRes.x*0.6)));
      c *= mix(1.0, vig, 0.55 + 0.25*uFan);
      float n = h(uv*uRes) - 0.5;
      c += n * (0.018 + 0.05*uFan) * (0.4 + (1.0 - dot(c, vec3(0.33))));
      if (uFan > 0.5) { c = pow(max(c, 0.0), vec3(1.12)); c = mix(vec3(dot(c, vec3(0.3,0.59,0.11))), c, 1.1); }
      gl_FragColor = vec4(c, 1.0);
    }`,
});
composer.addPass(look);
composer.addPass(new OutputPass());

// ---------------------------------------------------------------- per-frame update
const camRnd = mulberry32(CAM.seed);
const shakeSeeds = Array.from({ length: 12 }, () => camRnd() * 100);
function handheld(t: number, s: Show) {
  const k = CAM.shake;
  const ns = (i: number, f: number) => Math.sin(t * f + shakeSeeds[i]);
  let yaw = k * (0.012 * ns(0, 1.3) + 0.007 * ns(1, 2.9) + 0.0035 * ns(2, 7.3));
  let pitch = k * (0.01 * ns(3, 1.1) + 0.006 * ns(4, 3.7) + 0.003 * ns(5, 8.1));
  let roll = k * (0.02 * ns(6, 0.9) + 0.01 * ns(7, 2.3));
  let dy = 0;
  if (isFan) {
    const jumpAmt = s.inDrop ? Math.abs(Math.sin(Math.PI * s.phase)) : 0;
    dy = jumpAmt * 0.22 * k;
    pitch += jumpAmt * 0.035 * k * Math.sin(t * 13 + shakeSeeds[8]);
    roll += s.dropHit * 0.06 * k * Math.sin(t * 17 + shakeSeeds[9]);
    yaw += s.dropHit * 0.04 * k * Math.sin(t * 11 + shakeSeeds[10]);
  }
  return { yaw, pitch, roll, dy };
}

function update(t: number) {
  const s = show(t);
  shared.uTime.value = t; shared.uEnergy.value = s.energy; shared.uKick.value = s.kick; shared.uStrobe.value = s.strobe;
  shared.uPyro.value = s.pyro; shared.uJump.value = s.jump; shared.uPhase.value = s.phase; shared.uArms.value = s.armsUp;
  shared.uPhones.value = s.phonesUp; shared.uChorus.value = s.inChorus ? smooth(TL.chorus[0], TL.chorus[0] + 0.6, t) : 0;
  artistMat.uniforms.uSpot.value = s.inChorus ? 0.22 : 0.05;

  // artist
  const bounce = Math.abs(Math.sin(Math.PI * s.phase)) * (s.inDrop ? 0.28 : 0.08);
  artist.position.y = 1.6 + bounce;
  artist.position.x = Math.sin(t * 0.35) * 2.2;
  artist.rotation.y = Math.sin(t * 0.5) * 0.35;
  limbs.armR.rotation.z = s.inDrop ? 2.6 + 0.3 * Math.sin(t * 6) : 0.9 + 0.2 * Math.sin(t * 2);
  limbs.armR.rotation.x = -0.4;
  limbs.armL.rotation.z = s.inDrop ? -2.3 - 0.4 * Math.sin(t * 5) : -0.35 - 0.15 * Math.sin(t * 2.5);
  limbs.legL.rotation.z = 0.08 + bounce * 0.4; limbs.legR.rotation.z = -0.08 - bounce * 0.4;

  // beams
  const beamCol = s.inChorus ? new THREE.Color('#fff1d6') : s.inDrop ? new THREE.Color('#8dffa8') : new THREE.Color('#7fb4ff');
  beams.forEach((b, i) => {
    const sweep = s.inDrop ? 1.6 : 0.55;
    const pan = Math.sin(t * sweep + b.seed) * 0.55 + (i % 2 ? 0.12 : -0.12);
    const tilt = 0.75 + Math.sin(t * sweep * 0.7 + b.seed * 2.0) * 0.32;
    b.mesh.rotation.set(-tilt, 0, pan);
    b.mat.uniforms.uColor.value.copy(beamCol);
    const flick = s.inDrop ? (((s.beatPos * 2 + i * 0.5) % 1) < 0.5 ? 1.25 : 0.5) : 1;
    b.mat.uniforms.uInt.value = (0.35 + 0.9 * s.energy) * flick * (s.inBreak ? 0.08 : 1) + s.strobe * 0.6;
  });
  // lasers only in drops
  lasers.forEach((l, i) => {
    const on = s.inDrop ? (((s.beatPos * 4 + i * 0.25) % 1) < 0.7 ? 1 : 0) : 0;
    l.mat.opacity = on * 0.5;
    const fan = l.a + Math.sin(t * 2.2 + i) * 0.12;
    l.mesh.rotation.set(-1.35 - 0.12 * Math.sin(t * 1.7 + i * 0.3), 0, fan);
  });
  updatePyro(t);

  // camera
  const base = new THREE.Vector3(...(CAM.pos as [number, number, number]));
  if (CAM.pos2) { const u = smooth(0, TL.duration, t); base.lerp(new THREE.Vector3(...(CAM.pos2 as [number, number, number])), u); }
  const h = handheld(t, s);
  camera.position.copy(base); camera.position.y += h.dy;
  camera.lookAt(new THREE.Vector3(...(CAM.look as [number, number, number])));
  camera.rotateY(h.yaw); camera.rotateX(h.pitch); camera.rotateZ(h.roll);
  if (isFan) { camera.fov = CAM.fov * (1 - 0.06 * smooth(TL.chorus[0], TL.chorus[0] + 2, t)); camera.updateProjectionMatrix(); }

  // occluder pass for fan_01
  if (CAM.blocked && t >= CAM.blocked[0] && t < CAM.blocked[1]) {
    const u = (t - CAM.blocked[0]) / (CAM.blocked[1] - CAM.blocked[0]);
    const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd);
    const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize();
    occluder.position.copy(camera.position).addScaledVector(fwd, 0.32).addScaledVector(right, (u - 0.5) * 0.55).add(new THREE.Vector3(0, -0.05, 0));
    occluder.scale.setScalar(0.62 + Math.sin(u * Math.PI) * 0.35);
    occluder.visible = true;
  } else occluder.visible = false;

  // phone auto-exposure pumping on strobes
  (look.uniforms.uExposure as { value: number }).value = isFan ? 1.0 - s.strobe * 0.35 + (s.inBreak ? 0.25 : 0) : 1.0 - s.strobe * 0.1;
  (look.uniforms.uTime as { value: number }).value = t;
  bloom.strength = isFan ? 0.85 : 0.6;
}

declare global { interface Window { __renderFrame: (t: number) => string; __ready: boolean; } }
window.__renderFrame = (t: number) => { update(t); composer.render(); return renderer.domElement.toDataURL('image/jpeg', 0.92); };
document.fonts.load('560px Anton').then(() => { nameTex.redraw(); window.__ready = true; });
if (params.get('preview')) {
  const t0 = performance.now(); const start = +(params.get('t') || CAM.start);
  const loop = () => { update(start + (performance.now() - t0) / 1000); composer.render(); requestAnimationFrame(loop); };
  loop();
}
