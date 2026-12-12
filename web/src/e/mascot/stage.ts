/**
 * The GLOW crab's little world: a transparent three.js strip along the bottom of the screen in which the crab
 * scuttles sideways (always facing the viewer), stops to idle, and celebrates. React lives in Mascot.tsx; this
 * file owns the renderer, the animation mixer and the crab's behaviour, like the core's world.ts.
 *
 * The model and its three actions come from art/mascot/build_crab.py. Its glow_* extras say how fast the crab
 * moves at 1x (so the feet never slide) and how tall it is (so `size` is its height in CSS px).
 */
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

export type MascotMood = 'walk' | 'idle' | 'celebrate';
type ActionName = 'walk' | 'idle' | 'celebrate';
type State = 'walk' | 'pause' | 'idle' | 'celebrate';

const asset = (file: string) => `${import.meta.env.BASE_URL}mascot/${file}`;
export const CRAB_GLB = asset('glow-crab.glb');
export const CRAB_PNG = asset('glow-crab.png');

const INK = new THREE.Color('#140C26');
const CYAN = new THREE.Color('#5CF0FF');
const FLASH = new THREE.Color('#FFF7E6');
const LIME = new THREE.Color('#B6FF3B');
const WHITE = new THREE.Color('#FFFFFF');

const PITCH = 0.2;          // the camera looks down a little, so the shell's top and the fan of legs show
const STEP_YAW = 0.14;      // a slight turn towards where it is going; it always faces the viewer
const OUTLINE_PX = 1.3;     // night-ink outline, keeps it readable on light screens
/** The ground line above the strip's bottom: room for the glow puddle and the near feet (the ground is tilted). */
export const groundPx = (size: number) => Math.round(6 + 0.12 * size);
/** The crab keeps EDGE_PX from the strip's ends, and walks only with at least WALK_ROOM_PX between them. */
export const EDGE_PX = 6;
export const WALK_ROOM_PX = 24;
const CELEBRATE_STILL_S = 31 / 30; // reduced motion: the frame just after landing, claws still up

/** How the sea glow (Licu's tail light) shines at each FE-19 glow level, 0 Scânteie to 3 Supernova. Level 1 is the
 *  look the crab was designed with, and the default: `dim` scales the glow's colour, `white` heats it towards white,
 *  `puddle` scales the light on the sand (its opacity, and a tenth as much its size, so it stays inside a narrow strip). */
export const GLOW_LIGHT = [
  { dim: 0.45, white: 0, puddle: 0.35 },
  { dim: 1, white: 0, puddle: 1 },
  { dim: 1, white: 0.25, puddle: 1.6 },
  { dim: 1, white: 0.5, puddle: 2.2 },
] as const;
export const glowLight = (level: number) => GLOW_LIGHT[Math.min(3, Math.max(0, Math.round(level) || 0))];
/** The level of the crab as designed: what it shows when no level is given. */
export const DESIGNED_GLOW = 1;

interface Extras { glow_walk_speed: number; glow_height: number; glow_stride: number; glow_feet?: string }
const DEFAULT_EXTRAS: Extras = { glow_walk_speed: 0.55, glow_height: 1, glow_stride: 0.24 };

export interface StageOptions {
  /** the crab's height in CSS px */
  size: number;
  src?: string;
  /** an element over the crab that takes taps (the strip itself never does); moved every frame */
  hit?: HTMLElement | null;
  onReady?: () => void;
  onError?: (err: unknown) => void;
}

const rand = (a: number, b: number) => a + Math.random() * (b - a);
const smooth = (a: number, b: number, x: number) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

function radialTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 64;
  const g = c.getContext('2d');
  if (g) {
    const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.35, 'rgba(255,255,255,.55)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function toonRamp() {
  const t = new THREE.DataTexture(new Uint8Array([158, 214, 255]), 3, 1, THREE.RedFormat);
  t.minFilter = t.magFilter = THREE.NearestFilter; t.generateMipmaps = false; t.needsUpdate = true;
  return t;
}

export class MascotStage {
  private canvas = document.createElement('canvas');
  private renderer: THREE.WebGLRenderer | null = null;
  private scene = new THREE.Scene();
  private camera = new THREE.OrthographicCamera(0, 1, 1, 0, -2000, 2000);
  private world = new THREE.Group();   // the ground, tilted towards the camera
  private holder = new THREE.Group();  // the crab: moved, turned a little, scaled to px
  private model: THREE.Object3D | null = null;
  private rootBone: THREE.Object3D | null = null;
  private mixer: THREE.AnimationMixer | null = null;
  private actions: Partial<Record<ActionName, THREE.AnimationAction>> = {};
  private current: THREE.AnimationAction | null = null;
  private extras: Extras = DEFAULT_EXTRAS;
  private ramp = toonRamp();
  private radial = radialTexture();
  private glowMat = new THREE.MeshBasicMaterial({ color: CYAN.clone() });
  private outline = { value: 0.02 };
  private outlineMat = new THREE.MeshBasicMaterial({ color: INK, side: THREE.BackSide });
  // the sea glow on the sand under the crab
  private puddle = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: this.radial, color: CYAN, transparent: true, depthWrite: false, opacity: 0.3 }));
  private halo: THREE.Sprite | null = null;
  // lime sparkles for the celebration
  private sparks = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ color: LIME, size: 6, sizeAttenuation: false, transparent: true, opacity: 0, depthWrite: false, depthTest: false }));
  private sparkVel = new Float32Array(14 * 3);
  private sparkT = 0;
  // glowing footprints: one small cyan dot per planted foot, fading out (additive, one draw call)
  private prints = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: this.radial, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }), 24);
  private printAge = new Float32Array(24).fill(9);
  private printNext = 0;
  private feet: { x: number; z: number; set: number }[] = [];
  private lastPhase = -1;
  private light: (typeof GLOW_LIGHT)[number] = GLOW_LIGHT[DESIGNED_GLOW];

  private size: number;
  private scale = 1;          // px per model unit
  private halfWidth = 60;     // half the crab's width in px
  private halfWidthUnits = 0.75;
  private w = 1;
  private h = 1;
  private mood: MascotMood = 'walk';
  private state: State = 'pause';
  private timeLeft = 0;       // pause: seconds left; walk: seconds before the next rest
  private flip = false;       // turn back when the pause ends
  private x = -1;
  private dir: 1 | -1 = Math.random() < 0.5 ? 1 : -1;
  private yaw = 0;
  private yawTarget = 0;
  private clock = 0;
  private ready = false;
  private disposed = false;
  private visible = true;     // tab visible and strip on screen
  private contextLost = false;
  private reduced: MediaQueryList;
  private raf = 0;
  private last = 0;
  private acc = 0;
  private ro: ResizeObserver | null = null;
  private io: IntersectionObserver | null = null;

  constructor(private host: HTMLElement, private opts: StageOptions) {
    this.size = opts.size;
    this.reduced = matchMedia('(prefers-reduced-motion: reduce)');
    Object.assign(this.canvas.style, { width: '100%', height: '100%', display: 'block', opacity: '0', transition: 'opacity .4s' });
    this.canvas.setAttribute('aria-hidden', 'true');
    host.appendChild(this.canvas);
    try {
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true, powerPreference: 'low-power' });
    } catch (err) {
      queueMicrotask(() => opts.onError?.(err));   // no WebGL: Mascot shows the PNG instead
      return;
    }
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.setClearColor(0x000000, 0);
    this.canvas.addEventListener('webglcontextlost', this.onLost);
    this.canvas.addEventListener('webglcontextrestored', this.onRestored);

    this.camera.position.z = 1000;
    this.world.rotation.x = PITCH;
    this.scene.add(this.world);
    this.world.add(this.holder);
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x6a6690, 1.0));
    const key = new THREE.DirectionalLight(0xffffff, 2.3);
    key.position.set(-0.5, 1, 0.9);
    this.scene.add(key);

    this.puddle.rotation.x = -Math.PI / 2;
    this.puddle.renderOrder = -1;
    this.world.add(this.puddle);
    this.sparks.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(this.sparkVel.length), 3));
    this.sparks.visible = false;
    this.world.add(this.sparks);
    this.prints.renderOrder = -1;
    this.prints.frustumCulled = false;
    this.prints.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    for (let i = 0; i < this.printAge.length; i++) this.prints.setColorAt(i, new THREE.Color(0, 0, 0));
    this.world.add(this.prints);

    this.outlineMat.onBeforeCompile = (sh) => {
      sh.uniforms.uOutline = this.outline;
      sh.vertexShader = 'uniform float uOutline;\n' + sh.vertexShader
        .replace('#include <beginnormal_vertex>', '#include <beginnormal_vertex>\nvec3 outlineNormal = objectNormal;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\ntransformed += normalize(outlineNormal) * uOutline;');
    };

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.io = new IntersectionObserver(([e]) => { this.visible = e.isIntersecting && !document.hidden; this.sync(); });
    this.io.observe(host);
    document.addEventListener('visibilitychange', this.onVisibility);
    this.reduced.addEventListener('change', this.onReducedChange);
    this.resize();

    new GLTFLoader().load(opts.src ?? CRAB_GLB, (gltf) => {
      if (this.disposed) { disposeTree(gltf.scene); return; }
      try { this.setup(gltf.scene, gltf.animations); } catch (err) { opts.onError?.(err); }
    }, undefined, (err) => { if (!this.disposed) opts.onError?.(err); });

    if (import.meta.env.DEV) (window as unknown as { __glowMascot?: MascotStage }).__glowMascot = this;
  }

  // ------------------------------------------------------------------ public
  setMood(mood: MascotMood) {
    this.mood = mood;
    if (!this.ready) return;
    if (this.reduced.matches) { this.still(); return; }
    if (this.state !== 'celebrate') this.followMood();  // a hop in progress finishes first
  }

  /** One celebration (a tap on the crab), then back to the current mood. */
  celebrate() {
    if (!this.ready || this.reduced.matches || this.state === 'celebrate') return;
    this.startCelebrate();
  }

  /** The fan's glow level (0..3, clamped): how bright the sea glow and its puddle shine. */
  setGlow(level: number) {
    this.light = glowLight(level);
    if (this.ready && this.reduced.matches) this.still();   // the still pose, at the new brightness
  }

  setSize(size: number) {
    this.size = size;
    this.applyScale();
    this.resize();
  }

  /** Show one frame of an action and stop there (used for reduced motion; handy for screenshots). */
  showPose(name: ActionName, time: number) {
    if (!this.mixer || !this.renderer) return;
    this.mixer.stopAllAction();
    const a = this.actions[name]!;
    a.reset().setEffectiveWeight(1).play();
    a.paused = true;
    a.time = time;
    this.current = a;
    this.mixer.update(0);
    this.updateEffects(0);
    this.renderer.render(this.scene, this.camera);
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.ro?.disconnect();
    this.io?.disconnect();
    document.removeEventListener('visibilitychange', this.onVisibility);
    this.reduced.removeEventListener('change', this.onReducedChange);
    this.canvas.removeEventListener('webglcontextlost', this.onLost);
    this.canvas.removeEventListener('webglcontextrestored', this.onRestored);
    if (this.mixer) {
      this.mixer.removeEventListener('finished', this.onFinished);
      this.mixer.stopAllAction();
      if (this.model) this.mixer.uncacheRoot(this.model);
    }
    disposeTree(this.scene);
    this.ramp.dispose();
    this.radial.dispose();
    this.outlineMat.dispose();
    this.glowMat.dispose();
    if (this.renderer) { this.renderer.dispose(); this.renderer.forceContextLoss(); }
    this.canvas.remove();
    const w = window as unknown as { __glowMascot?: MascotStage };
    if (w.__glowMascot === this) delete w.__glowMascot;
  }

  // ------------------------------------------------------------------ setup
  private setup(model: THREE.Object3D, clips: THREE.AnimationClip[]) {
    model.traverse((o) => {
      const ud = o.userData as Partial<Extras>;
      if (typeof ud.glow_walk_speed === 'number') this.extras = { ...DEFAULT_EXTRAS, ...ud } as Extras;
    });
    this.rootBone = model.getObjectByName('root') ?? null;
    try {
      const feet = JSON.parse(this.extras.glow_feet ?? '{}') as Record<string, [number, number, number]>;
      this.feet = Object.values(feet).map(([x, z, set]) => ({ x, z, set }));
    } catch { this.feet = []; }

    // flat toon colours, an unlit sea glow and flash, and a night-ink outline (inverted hull)
    const meshes: THREE.SkinnedMesh[] = [];
    model.traverse((o) => { if ((o as THREE.SkinnedMesh).isSkinnedMesh) meshes.push(o as THREE.SkinnedMesh); });
    for (const mesh of meshes) {
      const old = mesh.material as THREE.MeshStandardMaterial;
      mesh.material = old.name === 'glow' ? this.glowMat
        : old.name === 'flash' ? new THREE.MeshBasicMaterial({ color: FLASH, name: 'flash' })
        : new THREE.MeshToonMaterial({ color: old.color, gradientMap: this.ramp, name: old.name });
      old.dispose();
      mesh.frustumCulled = false;
      const hull = new THREE.SkinnedMesh(mesh.geometry, this.outlineMat);
      hull.bind(mesh.skeleton, mesh.bindMatrix);
      hull.position.copy(mesh.position); hull.quaternion.copy(mesh.quaternion); hull.scale.copy(mesh.scale);
      hull.frustumCulled = false;
      mesh.parent!.add(hull);
    }

    // the flashlight's soft halo rides on the flash bone (which the Celebrate action scales up)
    const flash = model.getObjectByName('flash');
    if (flash) {
      this.halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.radial, color: FLASH, transparent: true, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending }));
      this.halo.scale.setScalar(0.17);
      this.halo.renderOrder = 10;
      flash.add(this.halo);
    }

    model.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(model);       // in model units: the model is not placed yet
    this.halfWidthUnits = Math.max(Math.abs(box.min.x), Math.abs(box.max.x));
    this.model = model;
    this.holder.add(model);
    this.mixer = new THREE.AnimationMixer(model);
    const clip = (n: string) => {
      const c = THREE.AnimationClip.findByName(clips, n);
      if (!c) throw new Error(`glow-crab.glb has no ${n} action`);
      return c;
    };
    this.actions = { walk: this.mixer.clipAction(clip('Walk')), idle: this.mixer.clipAction(clip('Idle')), celebrate: this.mixer.clipAction(clip('Celebrate')) };
    this.actions.celebrate!.setLoop(THREE.LoopOnce, 1);
    this.actions.celebrate!.clampWhenFinished = true;
    this.mixer.addEventListener('finished', this.onFinished);

    this.applyScale();
    this.resize();
    this.ready = true;
    this.x = this.minX + Math.random() * Math.max(0, this.maxX - this.minX);
    if (this.reduced.matches) this.still();
    else this.followMood();
    this.canvas.style.opacity = '1';
    if (this.opts.hit) this.opts.hit.style.visibility = this.reduced.matches ? 'hidden' : 'visible';
    this.sync();
    this.opts.onReady?.();
  }

  private applyScale() {
    this.scale = this.size / this.extras.glow_height;
    this.holder.scale.setScalar(this.scale);
    this.outline.value = OUTLINE_PX / this.scale;
    this.halfWidth = this.halfWidthUnits * this.scale;
    const hit = this.opts.hit;
    if (hit) { hit.style.width = `${Math.round(this.halfWidth * 1.4)}px`; hit.style.height = `${Math.round(this.size * 1.05)}px`; }
  }

  // ------------------------------------------------------------------ behaviour
  private get minX() { return this.halfWidth + EDGE_PX; }
  private get maxX() { return this.w - this.halfWidth - EDGE_PX; }

  private followMood() {
    if (this.mood === 'celebrate') this.startCelebrate();
    else if (this.mood === 'idle') this.enter('idle');
    else this.enter('walk');
  }

  private enter(state: 'walk' | 'pause' | 'idle', seconds = 0) {
    this.state = state;
    if (state === 'walk') {
      if (this.maxX - this.minX < WALK_ROOM_PX) { this.enter('idle'); return; }   // no room to walk
      this.timeLeft = rand(4, 9);
      this.actions.walk!.timeScale = this.dir;                            // the same walk, backwards, goes left
      this.play('walk', 0.25);
      this.yawTarget = this.dir * STEP_YAW;
    } else {
      this.timeLeft = seconds;
      this.play('idle', 0.3);
      this.yawTarget = 0;
    }
  }

  private startCelebrate() {
    this.state = 'celebrate';
    this.yawTarget = 0;
    this.play('celebrate', 0.15);
    this.burst();
  }

  private onFinished = (e: { action: THREE.AnimationAction }) => {
    if (e.action !== this.actions.celebrate) return;
    this.flip = false;
    if (this.mood === 'celebrate') this.enter('pause', 0.6);   // then hop again
    else if (this.mood === 'idle') this.enter('idle');
    else this.enter('pause', 0.5);
  };

  private tick(dt: number) {
    if (this.state === 'walk') {
      const walk = this.actions.walk!;
      this.x += this.dir * this.extras.glow_walk_speed * this.scale * walk.getEffectiveWeight() * dt;
      if ((this.dir > 0 && this.x >= this.maxX) || (this.dir < 0 && this.x <= this.minX)) {
        this.x = Math.min(this.maxX, Math.max(this.minX, this.x));
        this.flip = true;
        this.enter('pause', rand(0.35, 0.9));
      } else if ((this.timeLeft -= dt) <= 0) {
        this.flip = Math.random() < 0.35;
        this.enter('pause', rand(1.6, 3.6));
      }
    } else if (this.state === 'pause' && (this.timeLeft -= dt) <= 0) {
      if (this.mood === 'celebrate') { this.startCelebrate(); return; }
      if (this.mood === 'idle') { this.enter('idle'); return; }
      if (this.flip) this.dir = this.dir > 0 ? -1 : 1;
      this.flip = false;
      this.enter('walk');
    }
  }

  private play(name: ActionName, fade: number) {
    const next = this.actions[name];
    if (!next) return;
    if (next === this.current) { if (name === 'celebrate') next.reset().play(); return; }
    next.reset().setEffectiveWeight(1).play();
    if (this.current) next.crossFadeFrom(this.current, fade, false);
    else next.fadeIn(fade);
    this.current = next;
  }

  /** Reduced motion: no walking, no hopping. One still frame, redrawn only when something changes. */
  private still() {
    cancelAnimationFrame(this.raf); this.raf = 0;
    this.x = this.maxX;
    this.yaw = this.yawTarget = 0;
    this.holder.position.x = this.x;
    this.holder.rotation.y = 0;
    this.sparks.visible = false;
    if (this.mood === 'celebrate') this.showPose('celebrate', CELEBRATE_STILL_S);
    else this.showPose('idle', 0);
    if (this.opts.hit) this.opts.hit.style.visibility = 'hidden';
  }

  // ------------------------------------------------------------------ frame loop
  private sync() {
    const run = this.ready && this.visible && !this.contextLost && !this.disposed && !this.reduced.matches;
    if (run && !this.raf) { this.last = performance.now(); this.raf = requestAnimationFrame(this.frame); }
    if (!run && this.raf) { cancelAnimationFrame(this.raf); this.raf = 0; }
  }

  private frame = (now: number) => {
    this.raf = requestAnimationFrame(this.frame);
    this.acc += Math.min(0.05, (now - this.last) / 1000);
    this.last = now;
    if (this.state === 'idle' && this.acc < 1 / 30) return;   // standing still: 30 fps is plenty
    const dt = Math.min(0.05, this.acc);
    this.acc = 0;
    this.tick(dt);
    this.yaw += (this.yawTarget - this.yaw) * (1 - Math.exp(-dt * 6));
    this.holder.position.x = this.x;
    this.holder.rotation.y = this.yaw;
    this.mixer!.update(dt);
    this.updateEffects(dt);
    this.renderer!.render(this.scene, this.camera);
  };

  private hopUnits() { return this.rootBone ? Math.max(0, this.rootBone.position.y) : 0; }

  /** Sea glow, flash halo, puddle, sparkles and the tap target, all from the actions' state. */
  private updateEffects(dt: number) {
    this.clock += dt;
    const idle = this.actions.idle, cel = this.actions.celebrate;
    let k = 0.85;
    if (idle && idle.getEffectiveWeight() > 0.5) k = 0.74 + 0.18 * Math.sin((idle.time / idle.getClip().duration) * Math.PI * 2);
    let flare = 0;
    if (cel && cel.enabled && cel.getEffectiveWeight() > 0) flare = (smooth(0.33, 0.5, cel.time) - smooth(0.85, 1.15, cel.time)) * cel.getEffectiveWeight();
    k = Math.max(k, 0.85 + 0.75 * flare);
    const light = this.light;
    this.glowMat.color.copy(CYAN).multiplyScalar(Math.min(1, 0.45 + 0.55 * k) * light.dim).lerp(WHITE, Math.min(1, Math.max(0, k - 1) * 0.8 + light.white));

    const hop = this.hopUnits();
    const pw = this.halfWidth * 2.1 * (1 - Math.min(0.5, hop * 1.2)) * (1 + (light.puddle - 1) / 10);
    this.puddle.scale.set(pw, pw * 0.42, 1);
    this.puddle.position.set(this.x, 0.5, 0);
    this.puddle.material.opacity = Math.min(0.9, (0.16 + 0.2 * k) * (1 - Math.min(0.6, hop * 1.5)) * light.puddle);

    if (this.halo) {
      const m = this.halo.material;
      m.opacity = 0.42 + 0.08 * Math.sin(this.clock * 7) + 0.5 * flare;
    }
    this.updateSparks(dt);
    this.updatePrints(dt);

    const hit = this.opts.hit;
    if (hit) hit.style.transform = `translate3d(${(this.x - this.halfWidth * 0.7).toFixed(1)}px, ${(-(groundPx(this.size) + hop * this.scale)).toFixed(1)}px, 0)`;
  }

  /** Each beat one set of three feet lands (frame 0 and the middle of the walk). Forwards, set 0 lands at the
   *  loop's start; played backwards (walking left) it lands mid-loop. A foot lands half a stride ahead. */
  private updatePrints(dt: number) {
    const walk = this.actions.walk;
    let dirty = false;
    if (walk && this.feet.length && walk.getEffectiveWeight() > 0.5 && this.state === 'walk') {
      const p = walk.time / walk.getClip().duration;
      if (this.lastPhase >= 0) {
        const wrapped = Math.abs(p - this.lastPhase) > 0.5;
        const half = !wrapped && (this.lastPhase - 0.5) * (p - 0.5) < 0;
        if (wrapped || half) {
          const set = (wrapped ? 0 : 1) ^ (this.dir > 0 ? 0 : 1);
          for (const f of this.feet) if (f.set === set) this.print(this.x + (f.x + this.dir * this.extras.glow_stride / 2) * this.scale, f.z * this.scale);
          dirty = true;
        }
      }
      this.lastPhase = p;
    } else this.lastPhase = -1;
    const m = new THREE.Matrix4(), c = new THREE.Color();
    for (let i = 0; i < this.printAge.length; i++) {
      if (this.printAge[i] > 1.2) continue;
      this.printAge[i] += dt;
      const fade = Math.max(0, 1 - this.printAge[i] / 1.1);
      this.prints.setColorAt(i, c.copy(CYAN).multiplyScalar(fade));
      if (fade === 0) { this.prints.getMatrixAt(i, m); m.scale(new THREE.Vector3(0, 0, 0)); this.prints.setMatrixAt(i, m); }
      dirty = true;
    }
    if (dirty) { this.prints.instanceMatrix.needsUpdate = true; if (this.prints.instanceColor) this.prints.instanceColor.needsUpdate = true; }
  }

  private print(x: number, z: number) {
    const i = this.printNext; this.printNext = (i + 1) % this.printAge.length;
    const d = this.size * 0.16;   // an oval of light facing the camera (flat on the tilted sand it would be a line)
    const m = new THREE.Matrix4().compose(new THREE.Vector3(x, d * 0.1, z), new THREE.Quaternion(), new THREE.Vector3(d, d * 0.42, 1));
    this.prints.setMatrixAt(i, m);
    this.printAge[i] = 0;
  }

  private burst() {
    this.sparkT = -0.5;   // they burst out above the crab at the top of the hop
    this.sparks.visible = true;
    this.sparks.material.opacity = 0;
  }

  private updateSparks(dt: number) {
    if (!this.sparks.visible) return;
    const before = this.sparkT;
    const t = (this.sparkT += dt);
    if (t < 0) return;
    const pos = this.sparks.geometry.getAttribute('position') as THREE.BufferAttribute;
    if (before < 0) {
      const y = this.size * 1.05 + this.hopUnits() * this.scale;
      for (let i = 0; i < pos.count; i++) {
        const a = (i / pos.count) * Math.PI * 2 + rand(-0.2, 0.2);
        pos.setXYZ(i, this.x + Math.cos(a) * this.size * 0.15, y, 40);
        this.sparkVel.set([Math.cos(a) * rand(90, 190), Math.sin(a) * rand(60, 150) + 110, 0], i * 3);
      }
    }
    for (let i = 0; i < pos.count; i++) {
      const v = this.sparkVel;
      v[i * 3 + 1] -= 420 * dt;
      pos.setXYZ(i, pos.getX(i) + v[i * 3] * dt, pos.getY(i) + v[i * 3 + 1] * dt, pos.getZ(i) + v[i * 3 + 2] * dt);
    }
    pos.needsUpdate = true;
    this.sparks.material.opacity = Math.max(0, 1 - t / 0.9);
    if (t > 0.9) this.sparks.visible = false;
  }

  // ------------------------------------------------------------------ events
  private resize() {
    if (!this.renderer) return;
    const r = this.host.getBoundingClientRect();
    this.w = Math.max(1, Math.round(r.width));
    this.h = Math.max(1, Math.round(r.height));
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));   // phones: never more than 2x
    this.renderer.setSize(this.w, this.h, false);
    this.camera.right = this.w;
    this.camera.top = this.h;
    this.camera.updateProjectionMatrix();
    this.world.position.y = groundPx(this.size);
    if (this.ready) {
      this.x = Math.min(Math.max(this.x, this.minX), Math.max(this.minX, this.maxX));
      if (this.reduced.matches) this.still();
      else if (!this.raf) { this.holder.position.x = this.x; this.renderer.render(this.scene, this.camera); }
    }
  }

  private onVisibility = () => { this.visible = !document.hidden; this.sync(); };
  private onReducedChange = () => {
    if (!this.ready) return;
    if (this.reduced.matches) this.still();
    else { if (this.opts.hit) this.opts.hit.style.visibility = 'visible'; this.mixer!.stopAllAction(); this.current = null; this.followMood(); }
    this.sync();
  };
  private onLost = (e: Event) => { e.preventDefault(); this.contextLost = true; this.sync(); };
  private onRestored = () => { this.contextLost = false; this.sync(); };
}

function disposeTree(root: THREE.Object3D) {
  root.traverse((o) => {
    if ((o as THREE.Sprite).isSprite) { (o as THREE.Sprite).material.dispose(); return; }
    const m = o as THREE.Mesh;
    if (m.geometry) m.geometry.dispose();
    const mats = m.material ? (Array.isArray(m.material) ? m.material : [m.material]) : [];
    for (const mat of mats) mat.dispose();
  });
}
