import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

import { makeEnvelope, makeLens, makePaper, makePassport, type Paper } from './objects';
import {
  envelopeSheet,
  form1042sSheet,
  FORM_FIELDS,
  formSheet,
  i20Sheet,
  i94Sheet,
  passportSheet,
  valueTexture,
  w2Anchor,
  w2Sheet,
} from './textures';

/**
 * The story as one continuous scene. Progress runs from 0 to 5, one whole number
 * per chapter: papers, gathered, read, form filled, envelopes, money back.
 */

const { clamp, lerp, smoothstep } = THREE.MathUtils;

/** at, x, y, z, rotX, rotY, rotZ, scale, curl */
type Key = [number, number, number, number, number, number, number, number, number];

function pose(keys: Key[], p: number): Key {
  if (p <= keys[0][0]) return keys[0];
  for (let i = 1; i < keys.length; i++) {
    if (p > keys[i][0]) continue;
    const [a, b] = [keys[i - 1], keys[i]];
    const t = smoothstep(p, a[0], b[0]);
    return a.map((v, k) => lerp(v, b[k], t)) as Key;
  }
  return keys[keys.length - 1];
}

const DOCS: Record<'passport' | 'i94' | 'i20' | 's1042' | 'w2', Key[]> = {
  passport: [
    [0, -1.3, 1.12, 0.85, 0.22, 0.5, 0.26, 1, 0],
    [0.85, -1.42, -0.3, 1.0, 0.02, 0.42, 0.06, 1.12, 0],
    [1.2, -1.42, -0.3, 1.0, 0.02, 0.42, 0.06, 1.12, 0],
    [1.65, -2.6, 4.2, -0.4, -0.5, 0.7, 0.5, 1, 0],
  ],
  i94: [
    [0, 1.42, 1.02, -0.45, -0.12, -0.42, -0.24, 0.95, 0.85],
    [0.85, -0.72, 0.78, 0.35, 0.02, 0.36, 0.04, 1, 0.12],
    [1.24, -0.72, 0.78, 0.35, 0.02, 0.36, 0.04, 1, 0.12],
    [1.69, -1.1, 4.4, -0.7, -0.5, 0.4, 0.3, 1, 0.8],
  ],
  i20: [
    [0, -1.18, -1.15, -0.4, 0.12, 0.42, 0.2, 0.9, 0.9],
    [0.85, 0.1, 0.34, 0.65, 0.02, 0.3, 0.01, 1, 0.12],
    [1.28, 0.1, 0.34, 0.65, 0.02, 0.3, 0.01, 1, 0.12],
    [1.73, 0.3, 4.5, -0.6, -0.5, 0.2, 0.1, 1, 0.8],
  ],
  s1042: [
    [0, 1.12, -1.42, 0.5, 0.2, -0.36, -0.16, 0.86, 0.8],
    [0.85, 0.74, 0.12, 0.95, 0.02, 0.24, -0.02, 0.86, 0.1],
    [1.32, 0.74, 0.12, 0.95, 0.02, 0.24, -0.02, 0.86, 0.1],
    [1.77, 1.7, 4.4, -0.5, -0.5, -0.1, -0.2, 0.9, 0.8],
  ],
  w2: [
    [0, 0.1, 0.05, 0.75, -0.08, -0.4, 0.1, 1.05, 0.55],
    [0.85, 0.3, -0.98, 1.3, 0.02, 0.18, -0.03, 0.9, 0.08],
    [1.2, 0.3, -0.98, 1.3, 0.02, 0.18, -0.03, 0.9, 0.08],
    [1.65, 0.05, 0.02, 1.1, -0.12, -0.2, 0.02, 1.34, 0],
    [2.4, 0.05, 0.02, 1.1, -0.1, -0.14, 0.01, 1.34, 0],
    [2.75, -0.85, 1.42, -0.1, -0.12, 0.3, 0.07, 0.86, 0],
    [3.2, -0.85, 1.42, -0.1, -0.12, 0.3, 0.07, 0.86, 0],
    [3.5, -1.7, 4.4, -0.8, -0.5, 0.5, 0.3, 0.8, 0.7],
  ],
};

const FORM: Key[] = [
  [2.3, 0.7, -4.9, 0.5, -0.9, -0.3, 0.14, 1.1, 0.7],
  [2.72, 0.42, -0.42, 0.4, -0.2, -0.24, 0.02, 1.12, 0.08],
  [3.05, 0.2, -0.3, 0.55, -0.12, -0.16, 0.01, 1.2, 0.03],
  [3.4, 0.05, -0.08, 0.6, -0.08, -0.1, 0, 1.24, 0],
];
const HANDOFF = 3.8; // the form becomes the first page of the federal packet

const LENS: Key[] = [
  [0, 0.62, 0.08, 1.75, -0.1, -0.34, 0.3, 0.9, 0],
  [0.55, 3.9, 1.1, 1.8, 0.1, 0.5, -0.4, 0.9, 0],
  [1.35, 3.9, 0, 2.05, -0.05, -0.2, 0.06, 1.1, 0],
  [1.72, 2.05, 0, 2.05, -0.05, -0.2, 0.06, 1.1, 0],
  [2.28, -1.7, 0.02, 2.0, -0.05, -0.1, 0.02, 1.1, 0],
  [2.6, -1.9, 4.4, 1.6, -0.3, 0.2, -0.2, 1, 0],
];

// Opening side faces the viewer until the flip; then rotY gains half a turn.
const ENVELOPES: Key[][] = [
  [
    [3.3, -1.3, -4.4, 0.4, -0.2, 0.16, 0, 0.94, 0],
    [3.75, -1.3, -0.72, 0.4, -0.1, 0.16, 0, 0.94, 0],
    [4.4, -1.3, -0.72, 0.4, -0.1, 0.16, 0, 0.94, 0],
    [4.85, -1.05, 0.8, 0.1, -0.05, Math.PI - 0.16, -0.07, 1.16, 0],
  ],
  [
    [3.36, 0, -4.6, 0.4, -0.2, 0, 0, 0.94, 0],
    [3.81, 0, -0.72, 0.4, -0.1, 0, 0, 0.94, 0],
    [4.46, 0, -0.72, 0.4, -0.1, 0, 0, 0.94, 0],
    [4.91, -0.06, 0.02, 0.55, -0.05, Math.PI - 0.16, 0.03, 1.16, 0],
  ],
  [
    [3.42, 1.3, -4.8, 0.4, -0.2, -0.16, 0, 0.94, 0],
    [3.87, 1.3, -0.72, 0.4, -0.1, -0.16, 0, 0.94, 0],
    [4.52, 1.3, -0.72, 0.4, -0.1, -0.16, 0, 0.94, 0],
    [4.97, 0.9, -0.76, 1.0, -0.05, Math.PI - 0.16, -0.04, 1.16, 0],
  ],
];

/** Values that leave a box on the W-2 and land on the form: [W-2 box, form field, as printed]. */
const FLIGHTS: [string, number][] = [
  ['a  ', 2],
  ['1  ', FORM_FIELDS.findIndex((f) => f.right && f.text === '25000')],
  ['f  ', 3],
  ['e  ', 1],
  ['e  ', 0],
];

const loadImage = (name: string) =>
  new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = `/story/${name}.webp`;
  });

function place(object: THREE.Object3D, k: Key) {
  object.position.set(k[1], k[2], k[3]);
  object.rotation.set(k[4], k[5], k[6]);
  object.scale.setScalar(k[7]);
}

export async function createStory(canvas: HTMLCanvasElement, still: boolean) {
  const [blank, ...pageImages] = await Promise.all([
    loadImage('1040nr-blank'),
    ...['1040nr-2', 'schedule-oi', '8843', 'it203', 'it203b', '843', '8316'].map(loadImage),
    document.fonts.ready,
  ]).then((all) => all.slice(0, -1) as HTMLImageElement[]);

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.VSMShadowMap;
  const small = Math.min(window.innerWidth, window.innerHeight) < 700;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#ffffff'); // glass can only bend what is drawn
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 60);

  const sun = new THREE.DirectionalLight('#ffffff', 1.35);
  sun.position.set(-1.9, 3.6, 10);
  sun.castShadow = true;
  sun.shadow.mapSize.setScalar(1024);
  sun.shadow.radius = 16;
  sun.shadow.blurSamples = 24;
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.02;
  Object.assign(sun.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 1, far: 22 });
  scene.add(sun, new THREE.HemisphereLight('#ffffff', '#dfe5f2', 1.98));

  const wall = new THREE.Mesh(
    new THREE.PlaneGeometry(60, 40),
    new THREE.ShadowMaterial({ color: '#1b2a66', opacity: 0.17 }),
  );
  wall.position.z = -1.3;
  wall.receiveShadow = true;
  scene.add(wall);

  const pmrem = new THREE.PMREMGenerator(renderer);
  const environment = pmrem.fromScene(new RoomEnvironment(), 0.03).texture;
  pmrem.dispose();

  const stage = new THREE.Group();
  scene.add(stage);

  // Papers
  const w2Art = w2Sheet();
  const papers = {
    i94: makePaper(1.7, 2.2, i94Sheet().texture),
    i20: makePaper(1.7, 2.2, i20Sheet().texture),
    s1042: makePaper(2.3, 1.249, form1042sSheet().texture),
    w2: makePaper(2.3, 1.511, w2Art.texture),
  };
  const passport = makePassport(passportSheet().texture);
  const formArt = formSheet(blank, small ? 1100 : 1500);
  const form = makePaper(2.2, 2.849, formArt.texture);
  const lens = makeLens(environment);
  stage.add(...Object.values(papers), passport, form, lens);

  const pages = pageImages.map((img) => {
    const texture = new THREE.Texture(img);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 8;
    texture.needsUpdate = true;
    return texture;
  });
  const [page2, scheduleOi, f8843, it203, it203b, f843, f8316] = pages;
  const envelopes = [
    makeEnvelope(
      envelopeSheet('Federal return', ['Department of the Treasury', 'Internal Revenue Service', 'Austin, TX 73301-0215']).texture,
      [formArt.texture, page2, scheduleOi, f8843],
    ),
    makeEnvelope(
      envelopeSheet('New York return', ['State Processing Center', 'PO Box 61000', 'Albany NY 12261-0001']).texture,
      [it203, it203b],
    ),
    makeEnvelope(
      envelopeSheet('Social Security refund claim', ['Department of the Treasury', 'Internal Revenue Service Center', 'Ogden, UT 84201-0038']).texture,
      [f843, f8316],
    ),
  ];
  stage.add(...envelopes);
  const firstPage = envelopes[0].children[4]; // body, front, pocket, flap, then pages

  const flights = FLIGHTS.map(([box, index], i) => {
    const field = FORM_FIELDS[index];
    const { texture, aspect } = valueTexture(field.text!);
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(aspect, 1),
      new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false }),
    );
    mesh.renderOrder = 5;
    stage.add(mesh);
    const [u, v] = w2Anchor(box);
    const height = field.box[3] * 0.86 * 1.5; // of the form's height, matching the drawn text
    const width = (height * 2.849 * aspect) / 2.2; // of the form's width
    const fu = field.right
      ? field.box[0] + field.box[2] - width / 2
      : field.box[0] + width / 2 - 0.004;
    return {
      mesh,
      index,
      start: 2.62 + i * 0.055,
      from: new THREE.Vector3((u - 0.5) * 2.3, (0.5 - v) * 1.511, 0.012),
      fromHeight: (43.5 / 920) * 1.511,
      to: new THREE.Vector3((fu - 0.5) * 2.2, (0.5 - field.box[1] - field.box[3] * 0.5) * 2.849, 0.012),
      toHeight: height * 2.849,
    };
  });
  const FLIGHT = 0.28;
  const FLIGHTS_DONE = 2.62 + (FLIGHTS.length - 1) * 0.055 + FLIGHT;

  // ── Frame ──────────────────────────────────────────────────────────────
  const pointer = { x: 0, y: 0 };
  const drift = { x: 0, y: 0 };
  const a = new THREE.Vector3();
  const b = new THREE.Vector3();
  const qa = new THREE.Quaternion();
  const qb = new THREE.Quaternion();
  const scaleTo = new THREE.Vector3();
  let target = 0;
  let current = 0;
  let wide = true;
  let view = 5; // visible height at the centre of the scene

  function toStage(object: THREE.Object3D, local: THREE.Vector3, out: THREE.Vector3) {
    return stage.worldToLocal(object.localToWorld(out.copy(local)));
  }

  function update(p: number, time: number) {
    const float = still ? 0 : lerp(1, 0.25, smoothstep(p, 0.4, 1));
    const bob = (o: THREE.Object3D, seed: number) => {
      o.position.y += Math.sin(time * 0.7 + seed * 1.7) * 0.05 * float;
      o.rotation.z += Math.sin(time * 0.5 + seed * 2.3) * 0.018 * float;
      o.rotation.x += Math.cos(time * 0.43 + seed) * 0.02 * float;
    };

    place(passport, pose(DOCS.passport, p));
    bob(passport, 1);
    (Object.keys(papers) as (keyof typeof papers)[]).forEach((name, i) => {
      const k = pose(DOCS[name], p);
      place(papers[name], k);
      papers[name].setCurl(k[8]);
      bob(papers[name], i + 2);
      papers[name].visible = p < DOCS[name].at(-1)![0]; // off screen, but still casting shadows
    });
    passport.visible = p < DOCS.passport.at(-1)![0];

    const lensKey = pose(LENS, p);
    place(lens, lensKey);
    bob(lens, 8);
    lens.visible = (p < 0.55 || p > 1.35) && p < 2.6;

    stage.updateWorldMatrix(true, true);
    if (p < 1.4) w2Art.setRead(0);
    else if (p > 2.3) w2Art.setRead(1);
    else {
      lens.getWorldPosition(a);
      papers.w2.worldToLocal(a);
      w2Art.setRead(clamp(0.5 - a.x / 2.3, 0, 1));
    }

    envelopes.forEach((envelope, i) => {
      place(envelope, pose(ENVELOPES[i], p));
      envelope.visible = p > 3.3;
      const lag = i * 0.05;
      envelope.pack(smoothstep(p, 3.86 + lag, 4.2 + lag), smoothstep(p, 4.16 + lag, 4.36 + lag));
    });

    // The form fills, then becomes the top page of the federal envelope.
    const formKey = pose(FORM, p);
    place(form, formKey);
    form.setCurl(formKey[8]);
    form.visible = p > 2.3 && p < HANDOFF;
    firstPage.visible = p >= HANDOFF;
    stage.updateWorldMatrix(true, true);
    if (p > 3.4 && p < HANDOFF) {
      const t = smoothstep(p, 3.4, HANDOFF);
      stage.worldToLocal(firstPage.getWorldPosition(a));
      qa.copy(form.quaternion);
      stage.getWorldQuaternion(qb).invert().multiply(firstPage.getWorldQuaternion(new THREE.Quaternion()));
      form.position.lerp(a, t);
      form.position.z += Math.sin(t * Math.PI) * 0.6;
      form.quaternion.copy(qa.slerp(qb, t));
      firstPage.getWorldScale(scaleTo).divide(stage.scale);
      form.scale.setScalar(lerp(form.scale.x, (scaleTo.x * 1.08) / 2.2, t));
    }

    const landed = new Set<number>();
    for (const f of flights) {
      const t = clamp((p - f.start) / FLIGHT, 0, 1);
      f.mesh.visible = t > 0 && t < 1;
      if (t >= 1) landed.add(f.index);
      if (!f.mesh.visible) continue;
      const eased = t * t * (3 - 2 * t);
      toStage(papers.w2, f.from, a);
      toStage(form, f.to, b);
      f.mesh.position.lerpVectors(a, b, eased);
      f.mesh.position.z += Math.sin(t * Math.PI) * 0.7;
      f.mesh.position.y += Math.sin(t * Math.PI) * (0.25 - (f.index % 4) * 0.16);
      f.mesh.quaternion.slerpQuaternions(papers.w2.quaternion, form.quaternion, eased);
      const size = lerp(f.fromHeight * papers.w2.scale.x, f.toHeight * form.scale.x, eased);
      f.mesh.scale.setScalar(size * (1 + Math.sin(t * Math.PI) * 1.1));
    }
    formArt.set(p < FLIGHTS_DONE ? 0 : ((p - FLIGHTS_DONE) / 0.36) * FORM_FIELDS.length, landed);
  }

  function layout() {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    wide = w / h > 1;
    // Wide: words left, scene right. Tall: scene above, words below.
    view = wide ? Math.max(5.1, 7.6 / camera.aspect) : Math.max(8.2, 4.1 / camera.aspect);
    camera.position.set(0, 0, view / 2 / Math.tan((camera.fov * Math.PI) / 360));
    camera.updateProjectionMatrix();
    stage.scale.setScalar(1);
  }

  function layStage(p: number) {
    if (wide) {
      stage.position.set(view * camera.aspect * 0.205, -0.12, 0);
      return;
    }
    // The last chapter has the most words, so on a phone the envelopes make room.
    const t = smoothstep(p, 4.3, 4.9);
    stage.position.set(0, view * lerp(0.2, 0.275, t), 0);
    stage.scale.setScalar(lerp(1, 0.66, t));
  }

  let frame = 0;
  let last = 0;
  let running = false;
  function tick(now: number) {
    const dt = Math.min(0.05, (now - last) / 1000 || 0);
    last = now;
    current = still ? target : lerp(target, current, Math.exp(-dt * 7));
    if (Math.abs(target - current) < 0.0004) current = target;
    layStage(current);
    drift.x = lerp(pointer.x, drift.x, Math.exp(-dt * 3));
    drift.y = lerp(pointer.y, drift.y, Math.exp(-dt * 3));
    stage.rotation.set(drift.y * 0.05, drift.x * 0.09, 0);
    update(current, now / 1000);
    renderer.render(scene, camera);
    if (running) frame = requestAnimationFrame(tick);
  }

  const onPointer = (e: PointerEvent) => {
    if (still || e.pointerType !== 'mouse') return;
    pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
    pointer.y = (e.clientY / window.innerHeight) * 2 - 1;
  };
  window.addEventListener('pointermove', onPointer, { passive: true });
  const resize = new ResizeObserver(() => {
    layout();
    if (!running) tick(performance.now());
  });
  layout();
  resize.observe(canvas);

  return {
    setProgress(p: number) {
      target = clamp(still ? Math.round(p) : p, 0, 5);
      if (still && !running) tick(performance.now());
    },
    /** Jump without easing, for the first frame. */
    settle() {
      current = target;
    },
    run(on: boolean) {
      if (on === running) return;
      running = on;
      cancelAnimationFrame(frame);
      if (on) {
        last = performance.now();
        frame = requestAnimationFrame(tick);
      }
    },
    dispose() {
      running = false;
      cancelAnimationFrame(frame);
      window.removeEventListener('pointermove', onPointer);
      resize.disconnect();
      scene.traverse((o) => {
        if (!(o instanceof THREE.Mesh)) return;
        o.geometry.dispose();
        for (const m of [o.material].flat() as THREE.MeshStandardMaterial[]) {
          m.map?.dispose();
          m.dispose();
        }
      });
      environment.dispose();
      renderer.dispose();
    },
  };
}
export type StoryScene = Awaited<ReturnType<typeof createStory>>;
export type { Paper };
