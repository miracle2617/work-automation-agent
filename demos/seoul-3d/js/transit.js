// Rail and air traffic: subway lines 1-9 on their real station sequence (underground, at grade,
// on viaducts and river bridges), trains that brake into every station and dwell, KTX on the
// mainline, the Namsan cable car, planes on the approach to Gimpo, helicopters and birds.
import * as THREE from 'three';
import { LINES, P, WATER } from './geo.js';
import { profileLine, deckGeometry } from './roads.js';
import { catmull, resample, offsetLine, rightNormal, Path3, frameMatrix, paint, merge, rng, clamp, lerp, smooth, TAU } from './util.js';
import { lightPoints, pointCloud } from './fxmat.js';

const CAR = 20; // metres per car including the gap
const LV = { u: 'under', e: 'elev', g: 'ground' };
const TRACK = 2.1; // half distance between the two tracks

const MAINLINE = {
  id: 'KTX', name: 'KTX·경부선', color: '#1f4aa0', cars: 14, vmax: 30, main: true,
  st: [['서울역', 126.9702, 37.5562, 'g'], ['남영', 126.9722, 37.5410, 'g'], ['용산', 126.9658, 37.5298, 'g'], ['노량진', 126.9431, 37.5142, 'g'], ['영등포', 126.9082, 37.5165, 'g'], ['구로', 126.8826, 37.5038, 'g'], ['가산', 126.8878, 37.4800, 'g'], ['석수', 126.8960, 37.4420, 'g']],
  stops: [0, 2, 4, 7],
};

// ---------- line geometry ----------
function prepLine(L, terrain, water) {
  const st = L.st.map(([name, lon, lat, lv]) => ({ name, lv, xz: P(lon, lat) }));
  const ctrl = st.map((s) => s.xz);
  let flat = resample(catmull(L.loop ? [...ctrl, ctrl[0]] : ctrl, 20), 15);
  if (L.loop) flat.pop();
  if (L.main) flat = offsetLine(flat, 9);
  const n = flat.length;
  const idx = [];
  let from = 0;
  for (const s of st) {
    let best = from, bd = Infinity;
    const lim = Math.min(n, from + 600);
    for (let i = from; i < lim; i++) {
      const d = (flat[i][0] - s.xz[0]) ** 2 + (flat[i][1] - s.xz[1]) ** 2;
      if (d < bd) { bd = d; best = i; }
    }
    idx.push(best);
    from = best;
  }
  const level = new Array(n).fill('ground');
  const dry = new Uint8Array(n);
  const segs = L.loop ? st.length : st.length - 1;
  for (let k = 0; k < segs; k++) {
    const a = st[k], b = st[(k + 1) % st.length];
    const ia = idx[k], ib = k + 1 < st.length ? idx[k + 1] : n;
    for (let i = ia; i < ib; i++) {
      const f = (i - ia) / Math.max(1, ib - ia);
      let lv;
      if (a.lv === b.lv) lv = a.lv;
      else if (a.lv === 'e' || b.lv === 'e') lv = (a.lv === 'e' ? f < 0.62 : f > 0.38) ? 'e' : a.lv === 'e' ? b.lv : a.lv;
      else lv = (a.lv === 'g' ? f < 0.5 : f > 0.5) ? 'g' : 'u';
      level[i] = LV[lv];
      dry[i] = a.lv === 'u' && b.lv === 'u' ? 1 : 0;
    }
  }
  for (let i = 0; i < idx[0]; i++) { level[i] = LV[st[0].lv]; dry[i] = st[0].lv === 'u' ? 1 : 0; }
  if (!L.loop) for (let i = idx[idx.length - 1]; i < n; i++) { level[i] = LV[st[st.length - 1].lv]; dry[i] = st[st.length - 1].lv === 'u' ? 1 : 0; }
  const prof = profileLine(flat, terrain, water, { level: (i) => level[i], elev: 10.5, under: -18, deckMain: 15.5, deckSmall: 9, grade: 0.035, lift: 0.6, dry: (i) => dry[i] });
  return { L, st, idx, flat, prof, level, n, color: new THREE.Color(L.color) };
}

function quad(pos, col, a, b, c, d, rgb) {
  pos.push(...a, ...b, ...c, ...a, ...c, ...d);
  for (let k = 0; k < 6; k++) col.push(...rgb);
}

// Ballast, rails, viaducts, river trusses and the stations that are above ground.
function trackGeometry(T, terrain) {
  const pts = T.prof.pts, g = T.prof.ground, n = pts.length;
  const pos = [], col = [];
  const above = (i) => pts[i][1] > g[i] - 1.2;
  const ballast = [0.36, 0.34, 0.31], rail = [0.55, 0.56, 0.58], sleeper = [0.42, 0.38, 0.33];
  const last = T.L.loop ? n : n - 1;
  for (let i = 0; i < last; i++) {
    const j = (i + 1) % n;
    if (!above(i) || !above(j)) continue;
    const a = pts[i], b = pts[j];
    const [nx, nz] = rightNormal(b[0] - a[0], b[2] - a[2]);
    const P3 = (p, off, dy) => [p[0] + nx * off, p[1] + dy, p[2] + nz * off];
    quad(pos, col, P3(a, -4.3, 0.12), P3(b, -4.3, 0.12), P3(b, 4.3, 0.12), P3(a, 4.3, 0.12), ballast);
    for (const t of [-TRACK, TRACK]) {
      quad(pos, col, P3(a, t - 1.25, 0.2), P3(b, t - 1.25, 0.2), P3(b, t + 1.25, 0.2), P3(a, t + 1.25, 0.2), sleeper);
      for (const r of [-0.72, 0.72]) quad(pos, col, P3(a, t + r - 0.08, 0.34), P3(b, t + r - 0.08, 0.34), P3(b, t + r + 0.08, 0.34), P3(a, t + r + 0.08, 0.34), rail);
    }
  }
  const bed = new THREE.BufferGeometry();
  bed.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  bed.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  bed.setAttribute('normal', new THREE.Float32BufferAttribute(new Float32Array(pos.length).map((v, k) => (k % 3 === 1 ? 1 : 0)), 3));
  const solids = deckGeometry(T.prof, 9.6, { pierEvery: 30, wall: 0.9, depth: 1.8, color: 0xbab6ad, pier: 2.2 });
  // steel trusses over the long river crossings of the heavy rail lines
  if (T.L.main || T.L.id === 1 || T.L.id === 2) {
    for (let i = 0; i < n;) {
      if (T.prof.deck[i] < 14) { i++; continue; }
      let j = i;
      while (j < n && T.prof.deck[j] >= 14) j++;
      if (j - i > 18) {
        for (const side of [-1, 1]) {
          for (let k = i; k < j - 1; k++) {
            const a = pts[k], b = pts[k + 1];
            const [nx, nz] = rightNormal(b[0] - a[0], b[2] - a[2]);
            const o = side * 5.2;
            const A = [a[0] + nx * o, a[1], a[2] + nz * o], B = [b[0] + nx * o, b[1], b[2] + nz * o];
            const up = 9;
            const seg = (p, q, r) => {
              const v = new THREE.Vector3(q[0] - p[0], q[1] - p[1], q[2] - p[2]);
              const L = v.length();
              const m = new THREE.Matrix4().lookAt(new THREE.Vector3(), v, new THREE.Vector3(0, 1, 0).applyAxisAngle(new THREE.Vector3(1, 0, 0), Math.abs(v.y) > L * 0.95 ? Math.PI / 2 : 0));
              const gg = new THREE.BoxGeometry(r, r, L).applyMatrix4(m).translate((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2);
              solids.push(paint(gg, 0x6b7f8f));
            };
            seg([A[0], A[1] + up, A[2]], [B[0], B[1] + up, B[2]], 0.7);
            if (k % 2 === 0) seg(A, [B[0], B[1] + up, B[2]], 0.45);
            else seg([A[0], A[1] + up, A[2]], B, 0.45);
            seg(A, [A[0], A[1] + up, A[2]], 0.4);
          }
        }
      }
      i = j;
    }
  }
  // stations above ground: platforms and canopies
  T.st.forEach((s, k) => {
    if (s.lv === 'u') return;
    const i = T.idx[k];
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(n - 1, i + 1)], p = pts[i];
    const ang = Math.atan2(b[2] - a[2], b[0] - a[0]);
    const len = Math.min(220, T.L.cars * CAR + 10);
    const plat = merge([
      paint(new THREE.BoxGeometry(len, 1.1, 3.4).translate(0, 0.55, 5.5), 0xc9c6bf),
      paint(new THREE.BoxGeometry(len, 1.1, 3.4).translate(0, 0.55, -5.5), 0xc9c6bf),
      paint(new THREE.BoxGeometry(len, 0.5, 16).translate(0, 6.4, 0), 0x77828a),
      paint(new THREE.BoxGeometry(len * 0.98, 0.25, 0.3).translate(0, 5.9, 7.6), T.L.color),
      paint(new THREE.BoxGeometry(len * 0.98, 0.25, 0.3).translate(0, 5.9, -7.6), T.L.color),
      ...[-0.4, -0.13, 0.13, 0.4].flatMap((f) => [-6.6, 6.6].map((z) => paint(new THREE.BoxGeometry(0.4, 5.4, 0.4).translate(len * f, 3.6, z), 0x8d969c))),
    ]);
    plat.rotateY(-ang).translate(p[0], p[1], p[2]);
    solids.push(plat);
    if (p[1] - g[i] > 4) {
      const h = p[1] - g[i] - 1.8;
      solids.push(paint(new THREE.BoxGeometry(len * 0.7, 3.2, 17).rotateY(-ang).translate(p[0], p[1] - 3.4, p[2]), 0xd6d3cb));
      solids.push(paint(new THREE.BoxGeometry(28, h, 14).rotateY(-ang).translate(p[0], g[i] + h / 2, p[2]), 0xc9c5bd));
    }
  });
  return { bed, solids };
}

// ---------- train geometry ----------
function carGeo() {
  const parts = [
    paint(new THREE.BoxGeometry(19.3, 3.0, 3.05).translate(0, 2.0, 0), 0xe3e5e7),
    paint(new THREE.BoxGeometry(18.9, 0.35, 2.6).translate(0, 3.65, 0), 0xb7bcc1),
    paint(new THREE.BoxGeometry(19.3, 0.5, 2.85).translate(0, 0.65, 0), 0x45484d),
  ];
  for (const x of [-6.8, 6.8]) parts.push(paint(new THREE.BoxGeometry(2.6, 0.6, 2.4).translate(x, 0.45, 0), 0x2a2c30));
  return merge(parts);
}
const stripeGeo = () => merge([new THREE.BoxGeometry(19.32, 0.42, 3.09).translate(0, 1.32, 0)]);
const winGeo = () => merge([new THREE.BoxGeometry(17.8, 1.0, 3.09).translate(0, 2.55, 0)]);

// One loop per running direction; stops are arc-length positions.
function loopsFor(T) {
  const pts = T.prof.pts, n = pts.length;
  const flat3 = pts.map((p) => [p[0], p[2], p[1]]);
  const mk = (arr, closed = true) => new Path3(arr.map((p) => [p[0], p[2] + 0.35, p[1]]), closed);
  const stopIdx = T.L.main ? T.L.stops.map((k) => T.idx[k]) : T.idx;
  if (T.L.loop) {
    const outer = mk(offsetLine(flat3, TRACK, true));
    const inner = mk(offsetLine(flat3, -TRACK, true).reverse());
    return [
      { path: outer, stops: stopIdx.map((i) => outer.cum[i]).sort((a, b) => a - b), ends: [] },
      { path: inner, stops: stopIdx.map((i) => inner.cum[n - 1 - i]).sort((a, b) => a - b), ends: [] },
    ];
  }
  const fwd = offsetLine(flat3, TRACK), back = offsetLine(flat3, -TRACK).reverse();
  const path = mk([...fwd, ...back]);
  const stops = [...stopIdx.map((i) => path.cum[i]), ...stopIdx.map((i) => path.cum[2 * n - 1 - i])].sort((a, b) => a - b);
  return [{ path, stops, ends: [path.cum[n - 1], path.cum[2 * n - 1]] }];
}

export class Rail {
  constructor(terrain, water, U, q) {
    this.terrain = terrain;
    const r = rng(9090);
    const defs = [...LINES, MAINLINE];
    this.lines = defs.map((L) => prepLine(L, terrain, water));
    this.group = new THREE.Group();
    // static track
    const beds = [], solids = [];
    for (const T of this.lines) {
      const { bed, solids: s } = trackGeometry(T, terrain);
      beds.push(bed);
      solids.push(...s);
    }
    const bedMesh = new THREE.Mesh(merge(beds), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.95, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2 }));
    bedMesh.receiveShadow = true;
    bedMesh.name = 'rail-bed';
    const solidMesh = new THREE.Mesh(merge(solids), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.8, side: THREE.DoubleSide }));
    solidMesh.castShadow = true;
    solidMesh.receiveShadow = true;
    solidMesh.name = 'rail-structures';
    this.group.add(bedMesh, solidMesh);

    // trains
    this.trains = [];
    this.loops = [];
    let cars = 0;
    for (const T of this.lines) {
      for (const lp of loopsFor(T)) {
        lp.T = T;
        const spacing = (T.L.main ? 7000 : 2500) / q.trainScale;
        const count = clamp(Math.round(lp.path.len / spacing), 1, 40);
        for (let k = 0; k < count; k++) {
          const s = (k / count) * lp.path.len + r() * 200;
          const next = lp.stops.findIndex((x) => x > s);
          const tr = { lp, s, v: 0, dwell: 0, next: next < 0 ? 0 : next, th: (k + 0.5) / count, cars: T.L.cars, hints: new Int32Array(T.L.cars), c0: cars, vmax: T.L.vmax || 22 };
          cars += T.L.cars;
          this.trains.push(tr);
        }
        this.loops.push(lp);
      }
    }
    this.carCount = cars;
    const bodyMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.35, metalness: 0.45 });
    const stripeMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.4, metalness: 0.2 });
    this.winMat = new THREE.MeshStandardMaterial({ color: 0x1a2128, roughness: 0.15, metalness: 0.5, emissive: 0xfff2d6, emissiveIntensity: 0 });
    this.body = new THREE.InstancedMesh(carGeo(), bodyMat, cars);
    this.stripe = new THREE.InstancedMesh(stripeGeo(), stripeMat, cars);
    this.win = new THREE.InstancedMesh(winGeo(), this.winMat, cars);
    this.stripe.instanceMatrix = this.body.instanceMatrix;
    this.win.instanceMatrix = this.body.instanceMatrix;
    this.body.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    for (const m of [this.body, this.stripe, this.win]) {
      m.frustumCulled = false;
      this.group.add(m);
    }
    this.body.castShadow = q.shadowsMoving;
    // x-ray view: every car as a dot in its line colour, seen through the ground
    this.xp = new Float32Array(cars * 3);
    const xc = new Float32Array(cars * 3), xs = new Float32Array(cars);
    for (const tr of this.trains) {
      const c = tr.lp.T.color;
      for (let k = 0; k < tr.cars; k++) {
        this.stripe.setColorAt(tr.c0 + k, c);
        xc.set([c.r * 3, c.g * 3, c.b * 3], (tr.c0 + k) * 3);
      }
    }
    this.xs = xs;
    this.xray = pointCloud(this.xp, xc, xs, null, lightPoints({ uScale: U.uScale, uTime: U.uTime, uFogDensity: { value: 0 }, uOne: { value: 1 } }, { gain: 'uOne', minPx: 2.5, maxPx: 12, depthTest: false }));
    this.xray.renderOrder = 20;
    this.xray.visible = false;
    this.group.add(this.xray);
    this.xrayLines = this.buildXrayLines(U);
    this.xrayLines.visible = false;
    this.group.add(this.xrayLines);
    // head and tail lights
    this.lp = new Float32Array(this.trains.length * 6);
    const lc = new Float32Array(this.trains.length * 6);
    this.ls = new Float32Array(this.trains.length * 2);
    for (let i = 0; i < this.trains.length; i++) lc.set([3.2, 3.1, 2.8, 3.4, 0.3, 0.2], i * 6);
    this.lights = pointCloud(this.lp, lc, this.ls, null, lightPoints(U, { minPx: 1.3, maxPx: 14 }));
    this.group.add(this.lights);
    this.m4 = new THREE.Matrix4();
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.o = new Float64Array(6);
    this.running = 0;
    this.visibleCars = 0;
  }

  // Glowing ribbons along every line, drawn on top of everything in subway view.
  buildXrayLines(U) {
    const pos = [], col = [];
    const stP = [], stC = [], stS = [];
    for (const T of this.lines) {
      const pts = T.prof.pts, g = T.prof.ground, n = pts.length;
      const c = [T.color.r, T.color.g, T.color.b];
      const last = T.L.loop ? n : n - 1;
      for (let i = 0; i < last; i++) {
        const a = pts[i], b = pts[(i + 1) % n];
        const [nx, nz] = rightNormal(b[0] - a[0], b[2] - a[2]);
        const ya = Math.max(a[1], g[i]) + 3, yb = Math.max(b[1], g[(i + 1) % n]) + 3, w = 7;
        quad(pos, col, [a[0] - nx * w, ya, a[2] - nz * w], [b[0] - nx * w, yb, b[2] - nz * w], [b[0] + nx * w, yb, b[2] + nz * w], [a[0] + nx * w, ya, a[2] + nz * w], c);
      }
      T.idx.forEach((i) => {
        stP.push(pts[i][0], Math.max(pts[i][1], g[i]) + 6, pts[i][2]);
        stC.push(2.6, 2.6, 2.6);
        stS.push(26);
      });
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    const mat = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.75, depthTest: false, depthWrite: false, side: THREE.DoubleSide, fog: false });
    const mesh = new THREE.Mesh(g, mat);
    mesh.renderOrder = 18;
    mesh.frustumCulled = false;
    const grp = new THREE.Group();
    grp.add(mesh);
    const dots = pointCloud(new Float32Array(stP), new Float32Array(stC), new Float32Array(stS), null, lightPoints({ uScale: U.uScale, uTime: U.uTime, uFogDensity: { value: 0 }, uOne: { value: 1 } }, { gain: 'uOne', minPx: 3, maxPx: 16, depthTest: false }));
    dots.renderOrder = 19;
    grp.add(dots);
    return grp;
  }

  setXray(on) {
    this.xray.visible = on;
    this.xrayLines.visible = on;
  }

  // Station list for labels.
  stations() {
    const out = [];
    const seen = new Set();
    for (const T of this.lines) {
      if (T.L.main) continue;
      T.st.forEach((s, k) => {
        if (seen.has(s.name)) return;
        seen.add(s.name);
        const p = T.prof.pts[T.idx[k]];
        out.push({ name: s.name, x: p[0], y: Math.max(p[1], T.prof.ground[T.idx[k]]) + 8, z: p[2], color: T.L.color });
      });
    }
    return out;
  }

  update(dt, service, xray) {
    const o = this.o, m4 = this.m4, body = this.body, terrain = this.terrain;
    const ACC = 1.0, DEC = 1.1;
    let running = 0, vis = 0;
    for (let ti = 0; ti < this.trains.length; ti++) {
      const tr = this.trains[ti];
      const lp = tr.lp, path = lp.path, len = path.len, stops = lp.stops;
      // motion: accelerate, cruise, brake into the next stop, dwell
      if (tr.dwell > 0) {
        tr.dwell -= dt;
        if (tr.dwell <= 0) tr.next = (tr.next + 1) % stops.length;
      } else {
        let d = stops[tr.next] - tr.s;
        if (d < -0.5) d += len;
        const vt = Math.min(tr.vmax, Math.sqrt(2 * DEC * Math.max(0, d - 0.3)));
        tr.v = tr.v < vt ? Math.min(vt, tr.v + ACC * dt) : vt;
        const step = Math.min(tr.v * dt, Math.max(0, d));
        tr.s += step;
        if (tr.s >= len) tr.s -= len;
        if (d - step < 0.35) {
          tr.v = 0;
          const end = lp.ends.some((e) => Math.abs(e - stops[tr.next]) < 1);
          tr.dwell = end ? 40 : 16 + (ti % 5) * 2;
        }
      }
      const on = tr.th < service;
      if (on) running++;
      let headAbove = false;
      for (let k = 0; k < tr.cars; k++) {
        const c = tr.c0 + k;
        tr.hints[k] = path.at(tr.s - (k + 0.5) * CAR, o, tr.hints[k]);
        const above = on && o[1] > terrain.heightAt(o[0], o[2]) - 2.5;
        if (above) {
          frameMatrix(m4, o[0], o[1], o[2], o[3], o[4], o[5]);
          body.setMatrixAt(c, m4);
          vis++;
        } else body.setMatrixAt(c, this.zero);
        if (k === 0) {
          headAbove = above;
          this.lp[ti * 6] = o[0] + o[3] * 10; this.lp[ti * 6 + 1] = o[1] + 1.6; this.lp[ti * 6 + 2] = o[2] + o[5] * 10;
        }
        if (k === tr.cars - 1) { this.lp[ti * 6 + 3] = o[0] - o[3] * 10; this.lp[ti * 6 + 4] = o[1] + 1.6; this.lp[ti * 6 + 5] = o[2] - o[5] * 10; }
        if (xray) {
          this.xp[c * 3] = o[0];
          this.xp[c * 3 + 1] = Math.max(o[1], terrain.heightAt(o[0], o[2])) + 5;
          this.xp[c * 3 + 2] = o[2];
          this.xs[c] = on ? 15 : 0;
        }
      }
      this.ls[ti * 2] = headAbove ? 2.4 : 0;
      this.ls[ti * 2 + 1] = headAbove ? 1.6 : 0;
    }
    body.instanceMatrix.needsUpdate = true;
    this.lights.geometry.attributes.position.needsUpdate = true;
    this.lights.geometry.attributes.size.needsUpdate = true;
    if (xray) {
      this.xray.geometry.attributes.position.needsUpdate = true;
      this.xray.geometry.attributes.size.needsUpdate = true;
    }
    this.running = running;
    this.visibleCars = vis;
  }

  // A running train's head position for follow mode.
  follow(i, out) {
    const tr = this.trains[i % this.trains.length];
    tr.lp.path.at(tr.s - CAR * 2, out);
    return tr;
  }
}

// ---------- Namsan cable car ----------
export class CableCar {
  constructor(terrain, U) {
    const [ax, az] = P(126.9829, 37.5577), [bx, bz] = P(126.9868, 37.5531);
    const ya = terrain.heightAt(ax, az) + 11, yb = terrain.heightAt(bx, bz) + 11;
    const dx = bx - ax, dz = bz - az, L = Math.hypot(dx, dz);
    const [nx, nz] = rightNormal(dx, dz);
    this.group = new THREE.Group();
    this.paths = [];
    const linePts = [];
    for (const side of [-1, 1]) {
      const pts = [];
      for (let k = 0; k <= 40; k++) {
        const t = k / 40;
        pts.push([ax + dx * t + nx * side * 4, lerp(ya, yb, t) - 22 * 4 * t * (1 - t) * 0.5, az + dz * t + nz * side * 4]);
      }
      this.paths.push(new Path3(pts, false));
      for (let k = 0; k < 40; k++) linePts.push(...pts[k], ...pts[k + 1]);
    }
    const lg = new THREE.BufferGeometry();
    lg.setAttribute('position', new THREE.Float32BufferAttribute(linePts, 3));
    this.group.add(new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: 0x2b2b2b })));
    const ang = Math.atan2(dz, dx);
    const stn = (x, z, y) => paint(new THREE.BoxGeometry(18, 9, 14).translate(0, 4.5, 0).rotateY(-ang).translate(x, y - 11, z), 0xd8d3c8);
    const sg = merge([stn(ax, az, ya), stn(bx, bz, yb)]);
    const sm = new THREE.Mesh(sg, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.8 }));
    sm.castShadow = true;
    this.group.add(sm);
    const cabin = merge([
      paint(new THREE.BoxGeometry(4.6, 2.6, 2.8).translate(0, -3.4, 0), 0xffffff),
      paint(new THREE.BoxGeometry(4.0, 0.9, 2.85).translate(0, -3.0, 0), 0x1e252c),
      paint(new THREE.BoxGeometry(0.2, 2.2, 0.2).translate(0, -1.1, 0), 0x333333),
      paint(new THREE.BoxGeometry(1.6, 0.5, 0.6), 0x555555),
    ]);
    this.cabins = new THREE.InstancedMesh(cabin, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.5 }), 2);
    this.cabins.setColorAt(0, new THREE.Color('#d8342c'));
    this.cabins.setColorAt(1, new THREE.Color('#f0b323'));
    this.cabins.frustumCulled = false;
    this.cabins.castShadow = true;
    this.group.add(this.cabins);
    this.lp = new Float32Array(6);
    this.lights = pointCloud(this.lp, new Float32Array([3, 2.6, 2, 3, 2.6, 2]), new Float32Array([2, 2]), null, lightPoints(U, { minPx: 1.4, maxPx: 10 }));
    this.group.add(this.lights);
    this.m4 = new THREE.Matrix4();
    this.o = new Float64Array(6);
    this.len = L;
  }

  update(t, service) {
    // 150 s cycle: 15 s in the station, 60 s across, 15 s, 60 s back
    const c = (t % 150) / 150;
    const travel = (x) => smooth(0, 1, x);
    let f = 0;
    if (c < 0.1) f = 0;
    else if (c < 0.5) f = travel((c - 0.1) / 0.4);
    else if (c < 0.6) f = 1;
    else f = 1 - travel((c - 0.6) / 0.4);
    if (service < 0.05) f = 0;
    const fs = [f, 1 - f];
    for (let i = 0; i < 2; i++) {
      const p = this.paths[i];
      p.at(fs[i] * p.len, this.o);
      frameMatrix(this.m4, this.o[0], this.o[1], this.o[2], this.o[3], 0, this.o[5]);
      this.cabins.setMatrixAt(i, this.m4);
      this.lp.set([this.o[0], this.o[1] - 3.2, this.o[2]], i * 3);
    }
    this.cabins.instanceMatrix.needsUpdate = true;
    this.lights.geometry.attributes.position.needsUpdate = true;
  }
}

// ---------- aircraft and birds ----------
function planeGeo() {
  const fus = new THREE.CylinderGeometry(1.95, 1.95, 30, 12).rotateZ(Math.PI / 2);
  const nose = new THREE.SphereGeometry(1.95, 12, 8, 0, TAU, 0, Math.PI / 2).rotateZ(-Math.PI / 2).scale(1.8, 1, 1).translate(15, 0, 0);
  const tail = new THREE.ConeGeometry(1.95, 9, 12).rotateZ(Math.PI / 2).translate(-19.5, 0.4, 0);
  const wing = new THREE.BoxGeometry(6, 0.35, 34).translate(-1, -0.8, 0);
  const stab = new THREE.BoxGeometry(3, 0.25, 12).translate(-21, 0.8, 0);
  const engines = [-6.5, 6.5].map((z) => new THREE.CylinderGeometry(0.95, 0.95, 4, 10).rotateZ(Math.PI / 2).translate(1.2, -1.9, z));
  return merge([fus, nose, tail, wing, stab, ...engines].map((g) => paint(g, 0xf1f2f3)));
}
const finGeo = () => merge([new THREE.BoxGeometry(4.5, 7, 0.35).translate(-20.5, 4.5, 0)]);

function heliGeo() {
  return merge([
    paint(new THREE.SphereGeometry(1.6, 12, 8).scale(1.5, 1, 1).translate(0, 1.6, 0), 0xffffff),
    paint(new THREE.BoxGeometry(6, 0.4, 0.4).translate(-4.5, 1.9, 0), 0xffffff),
    paint(new THREE.BoxGeometry(1.2, 1.4, 0.2).translate(-7.4, 2.4, 0), 0xffffff),
    paint(new THREE.BoxGeometry(3.4, 0.15, 0.15).translate(0, 0.1, 1), 0x333333),
    paint(new THREE.BoxGeometry(3.4, 0.15, 0.15).translate(0, 0.1, -1), 0x333333),
  ]);
}
const rotorGeo = () => merge([paint(new THREE.BoxGeometry(10.5, 0.08, 0.35), 0x2a2a2a), paint(new THREE.BoxGeometry(0.35, 0.08, 10.5), 0x2a2a2a)]);

export class Air {
  constructor(U, q) {
    const r = rng(77);
    this.group = new THREE.Group();
    const [gx, gz] = P(126.7906, 37.5583);
    this.gimpo = [gx, gz];
    this.dirIn = [-Math.sin((40 * Math.PI) / 180), -Math.cos((40 * Math.PI) / 180)]; // heading 320°
    const tails = ['#1f4c9a', '#c8102e', '#2a9d8f', '#f2a900', '#5b2a86', '#e05a1c', '#0f6b4f'];
    this.planes = [];
    const N = 6;
    for (let i = 0; i < N; i++) this.planes.push({ t: -i * 95 - r() * 30, mode: i % 3 === 2 ? 'over' : 'land', off: (r() - 0.5) * 300, tail: tails[i % tails.length] });
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.35, metalness: 0.3 });
    this.body = new THREE.InstancedMesh(planeGeo(), mat, N);
    this.fin = new THREE.InstancedMesh(finGeo(), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.4 }), N);
    this.fin.instanceMatrix = this.body.instanceMatrix;
    this.planes.forEach((p, i) => this.fin.setColorAt(i, new THREE.Color(p.tail)));
    for (const m of [this.body, this.fin]) {
      m.frustumCulled = false;
      this.group.add(m);
    }
    // helicopters circling over the river
    this.helis = [
      { c: P(126.935, 37.5265), R: 900, h: 320, w: 0.05, ph: 0 },
      { c: P(127.085, 37.5245), R: 1100, h: 380, w: -0.042, ph: 2 },
    ];
    this.heli = new THREE.InstancedMesh(heliGeo(), mat, this.helis.length);
    this.rotor = new THREE.InstancedMesh(rotorGeo(), mat, this.helis.length);
    this.heli.setColorAt(0, new THREE.Color('#2c4f8a'));
    this.heli.setColorAt(1, new THREE.Color('#d6d8da'));
    this.rotor.setColorAt(0, new THREE.Color('#ffffff'));
    this.rotor.setColorAt(1, new THREE.Color('#ffffff'));
    for (const m of [this.heli, this.rotor]) {
      m.frustumCulled = false;
      this.group.add(m);
    }
    // lights: per plane red, green, strobe, landing; per heli beacon
    const n = N * 4 + this.helis.length;
    this.lp = new Float32Array(n * 3);
    const lc = new Float32Array(n * 3), lb = new Float32Array(n);
    this.ls = new Float32Array(n);
    for (let i = 0; i < N; i++) {
      lc.set([3.4, 0.3, 0.2, 0.3, 3.4, 0.6, 4, 4, 4, 4, 3.8, 3.4], i * 12);
      lb[i * 4 + 2] = 0.13 + i * 0.17;
    }
    for (let i = 0; i < this.helis.length; i++) {
      lc.set([3.6, 0.3, 0.2], (N * 4 + i) * 3);
      lb[N * 4 + i] = 0.4 + i * 0.3;
    }
    this.lights = pointCloud(this.lp, lc, this.ls, lb, lightPoints({ ...U, uOne: { value: 1 } }, { gain: 'uOne', minPx: 1.6, maxPx: 18, blinkRate: 1.1 }));
    this.group.add(this.lights);
    this.birds = new Birds(U, q);
    this.group.add(this.birds.mesh);
    this.m4 = new THREE.Matrix4();
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.q = new THREE.Quaternion();
    this.flying = 0;
  }

  update(dt, t, service, night, day) {
    const N = this.planes.length;
    const [gx, gz] = this.gimpo, [dx, dz] = this.dirIn;
    const lp = this.lp, ls = this.ls;
    let flying = 0;
    for (let i = 0; i < N; i++) {
      const p = this.planes[i];
      p.t += dt;
      let x, y, z, fx, fy, fz, show = service > 0.5;
      if (p.mode === 'land') {
        // 24 km straight-in approach at 3 degrees, ~75 m/s
        const L = 24000, v = 76;
        const dist = L - p.t * v;
        if (dist < 300) { p.t = -60 - (i % 3) * 40; show = false; }
        const dd = Math.max(dist, 0);
        x = gx - dx * dd + rightNormal(dx, dz)[0] * p.off * (dd / L);
        z = gz - dz * dd + rightNormal(dx, dz)[1] * p.off * (dd / L);
        y = Math.min(1250, 30 + dd * 0.0524);
        fx = dx; fz = dz; fy = dd * 0.0524 < 1220 ? -0.05 : 0;
        if (p.t < 0) show = false;
      } else {
        // departures from Incheon crossing high over the city towards the east
        const v = 160, L = 46000;
        const s = p.t * v;
        if (s > L) { p.t = -120 - i * 20; show = false; }
        x = -23000 + s;
        z = -6000 + i * 1300 - s * 0.12;
        y = 2600 + s * 0.035;
        fx = 0.993; fz = -0.12; fy = 0.035;
        if (p.t < 0) show = false;
      }
      if (show) {
        flying++;
        frameMatrix(this.m4, x, y, z, fx, fy, fz);
        this.body.setMatrixAt(i, this.m4);
        const [rx, rz] = rightNormal(fx, fz);
        lp.set([x - rx * 17, y - 0.8, z - rz * 17, x + rx * 17, y - 0.8, z + rz * 17, x - fx * 22, y + 4, z - fz * 22, x + fx * 20, y - 1.5, z + fz * 20], i * 12);
        ls[i * 4] = 3;
        ls[i * 4 + 1] = 3;
        ls[i * 4 + 2] = 6;
        ls[i * 4 + 3] = p.mode === 'land' ? 7 + night * 14 : 0;
      } else {
        this.body.setMatrixAt(i, this.zero);
        ls.fill(0, i * 4, i * 4 + 4);
      }
    }
    // helicopters
    this.helis.forEach((h, i) => {
      const a = h.ph + t * h.w;
      const x = h.c[0] + Math.cos(a) * h.R, z = h.c[1] + Math.sin(a) * h.R;
      const fx = -Math.sin(a) * Math.sign(h.w), fz = Math.cos(a) * Math.sign(h.w);
      const show = service > 0.5;
      if (show) {
        frameMatrix(this.m4, x, h.h, z, fx, 0, fz);
        this.heli.setMatrixAt(i, this.m4);
        this.q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), t * 30);
        this.m4.compose(new THREE.Vector3(x, h.h + 3.3, z), this.q, new THREE.Vector3(1, 1, 1));
        this.rotor.setMatrixAt(i, this.m4);
        lp.set([x, h.h + 3.6, z], (N * 4 + i) * 3);
        ls[N * 4 + i] = 3;
        flying++;
      } else {
        this.heli.setMatrixAt(i, this.zero);
        this.rotor.setMatrixAt(i, this.zero);
        ls[N * 4 + i] = 0;
      }
    });
    for (const m of [this.body, this.heli, this.rotor]) m.instanceMatrix.needsUpdate = true;
    this.lights.geometry.attributes.position.needsUpdate = true;
    this.lights.geometry.attributes.size.needsUpdate = true;
    this.birds.update(t, day);
    this.flying = flying;
  }

  // Position of the first visible plane for follow mode.
  sample(out) {
    for (let i = 0; i < this.planes.length; i++) {
      const e = new THREE.Matrix4();
      this.body.getMatrixAt(i, e);
      if (e.elements[0] !== 0 || e.elements[1] !== 0) {
        out[0] = e.elements[12]; out[1] = e.elements[13]; out[2] = e.elements[14];
        out[3] = e.elements[0]; out[4] = e.elements[1]; out[5] = e.elements[2];
        return true;
      }
    }
    return false;
  }
}

// Flocks of birds over the river and parks during the day. Wings flap in the vertex shader.
class Birds {
  constructor(U, q) {
    const r = rng(31);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute([0.35, 0, 0, -0.25, 0, 0.9, -0.1, 0, 0, 0.35, 0, 0, -0.1, 0, 0, -0.25, 0, -0.9], 3));
    g.computeVertexNormals();
    const mat = new THREE.MeshBasicMaterial({ color: 0x2a2a2c, side: THREE.DoubleSide });
    mat.onBeforeCompile = (sh) => {
      sh.uniforms.uTime = U.uTime;
      sh.vertexShader = sh.vertexShader
        .replace('#include <common>', '#include <common>\nuniform float uTime;')
        .replace('#include <begin_vertex>', `#include <begin_vertex>
float ph = fract(sin(float(gl_InstanceID) * 12.9898) * 43758.5453) * 6.28;
transformed.y += abs(position.z) * sin(uTime * 9.0 + ph) * 0.8;`);
    };
    this.centers = [[126.955, 37.522], [127.0, 37.517], [127.04, 37.533], [127.09, 37.523], [126.9, 37.545], [127.039, 37.544], [126.977, 37.584]].map((c) => P(...c));
    this.per = Math.round(26 * (q.birds ?? 1));
    const n = this.centers.length * this.per;
    this.mesh = new THREE.InstancedMesh(g, mat, n);
    this.mesh.frustumCulled = false;
    this.mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.off = Array.from({ length: n }, () => [(r() - 0.5) * 60, (r() - 0.5) * 16, (r() - 0.5) * 60, r() * 6.28]);
    this.m4 = new THREE.Matrix4();
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.count = 0;
  }

  update(t, day) {
    let k = 0, count = 0;
    const s = 1.6 * smooth(0.25, 0.6, day);
    this.centers.forEach(([cx, cz], f) => {
      const a = t * 0.06 + f * 1.7;
      const fx = cx + Math.cos(a) * 520 + Math.sin(a * 2.3) * 120, fz = cz + Math.sin(a) * 300;
      const vx = -Math.sin(a) * 520 + Math.cos(a * 2.3) * 276, vz = Math.cos(a) * 300;
      const vl = Math.hypot(vx, vz) || 1;
      for (let i = 0; i < this.per; i++, k++) {
        if (s < 0.05) { this.mesh.setMatrixAt(k, this.zero); continue; }
        const o = this.off[k];
        const w = Math.sin(t * 0.7 + o[3]);
        frameMatrix(this.m4, fx + o[0] + w * 6, 60 + f * 8 + o[1] + w * 3, fz + o[2], vx / vl, 0, vz / vl, s, s, s);
        this.mesh.setMatrixAt(k, this.m4);
        count++;
      }
    });
    this.mesh.instanceMatrix.needsUpdate = true;
    this.count = count;
  }
}
