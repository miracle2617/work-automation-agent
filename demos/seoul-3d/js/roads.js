// Roads: network data, height profiles with bridges and viaducts, ribbons, decks, piers,
// street and bridge lights, and the traffic that drives on them.
import * as THREE from 'three';
import { ROADS, P, WATER, BOUNDS } from './geo.js';
import { catmull, offsetLine, resample, rightNormal, Path3, frameMatrix, paint, merge, rng, clamp, lerp } from './util.js';
import { lightPoints, pointCloud } from './fxmat.js';

export const LANE = 3.3;

export function roadWidth(t, l) {
  return l * 2 * LANE + (t === 'art' ? 2 : 4) + 2;
}

// Road list in metres, including the two riverside expressways.
export function prepRoads(river) {
  const list = ROADS.map((r) => ({ ...r, flat: resample(catmull(r.p.map((q) => P(...q)), 25), 20) }));
  const inside = (p) => p[0] > BOUNDS.x0 + 200 && p[0] < BOUNDS.x1 - 200 && p[1] > BOUNDS.z0 + 200 && p[1] < BOUNDS.z1 - 200;
  const side = (sign) => resample(offsetLine(river.center, (i, p) => sign * (p[2] / 2 + 75)), 20).filter(inside).map((p) => [p[0], p[1]]);
  list.push({ n: '강변북로', t: 'exp', l: 4, flat: side(-1), riverside: true });
  list.push({ n: '올림픽대로', t: 'exp', l: 4, flat: side(1), riverside: true });
  for (const r of list) r.width = roadWidth(r.t, r.l);
  return list;
}

// Heights along a line: bridges over water, elevated sections, linear ramps.
// level(i) -> 'ground' | 'elev' | 'under'
export function profileLine(flat, terrain, water, { lift = 0.3, elev = 12, under = -24, level = () => 'ground', deckMain = 18, deckSmall = 10.5, grade = 0.045, dry = null } = {}) {
  const n = flat.length;
  const s = new Float64Array(n);
  for (let i = 1; i < n; i++) s[i] = s[i - 1] + Math.hypot(flat[i][0] - flat[i - 1][0], flat[i][1] - flat[i - 1][1]);
  const g = new Float32Array(n), wet = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    g[i] = terrain.heightAt(flat[i][0], flat[i][1]);
    wet[i] = dry && dry(i) ? 0 : water.sample(flat[i][0], flat[i][1]) < 20 ? 1 : 0;
  }
  // decks per contiguous wet run
  const deck = new Float32Array(n).fill(-1e9);
  for (let i = 0; i < n;) {
    if (!wet[i]) { i++; continue; }
    let j = i;
    while (j < n && wet[j]) j++;
    const L = s[Math.min(j, n - 1)] - s[i];
    const D = L > 260 ? deckMain : deckSmall;
    for (let k = i; k < j; k++) deck[k] = D;
    i = j;
  }
  const target = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const lv = level(i);
    if (deck[i] > -1e8) target[i] = deck[i];
    else if (lv === 'elev') target[i] = g[i] + elev;
    else if (lv === 'under') target[i] = g[i] + under;
    else target[i] = g[i] + lift;
  }
  // ramps away from decks and elevated parts (never dipping below target)
  const y = Float32Array.from(target);
  let last = -1e9, lastS = 0;
  for (let i = 0; i < n; i++) {
    const r = last - grade * (s[i] - lastS);
    if (r > y[i] && level(i) !== 'under') y[i] = r;
    if (deck[i] > -1e8 || level(i) === 'elev') { last = y[i]; lastS = s[i]; }
  }
  last = -1e9; lastS = s[n - 1];
  for (let i = n - 1; i >= 0; i--) {
    const r = last - grade * (lastS - s[i]);
    if (r > y[i] && level(i) !== 'under') y[i] = r;
    if (deck[i] > -1e8 || level(i) === 'elev') { last = y[i]; lastS = s[i]; }
  }
  // underground transitions: ramp down from surface
  let surf = -1e9; lastS = 0;
  for (let i = 0; i < n; i++) {
    if (level(i) !== 'under') { surf = y[i]; lastS = s[i]; continue; }
    y[i] = Math.max(y[i], surf - grade * 1.3 * (s[i] - lastS));
  }
  surf = -1e9; lastS = s[n - 1];
  for (let i = n - 1; i >= 0; i--) {
    if (level(i) !== 'under') { surf = y[i]; lastS = s[i]; continue; }
    y[i] = Math.max(y[i], surf - grade * 1.3 * (lastS - s[i]));
  }
  // soften kinks
  for (let pass = 0; pass < 3; pass++) {
    const c = Float32Array.from(y);
    for (let i = 1; i < n - 1; i++) {
      if (deck[i] > -1e8) continue;
      y[i] = Math.max(level(i) === 'under' ? -1e9 : target[i], (c[i - 1] + c[i] * 2 + c[i + 1]) / 4);
    }
  }
  return { pts: flat.map((p, i) => [p[0], y[i], p[1]]), ground: g, wet, deck, s };
}

// Ribbon along a 3D line.
function ribbon(pts, W, attrs, out) {
  const n = pts.length;
  let v = 0;
  for (let i = 0; i < n; i++) {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(n - 1, i + 1)];
    const [nx, nz] = rightNormal(b[0] - a[0], b[2] - a[2]);
    if (i) v += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][2] - pts[i - 1][2]);
    const p = pts[i];
    out.pos.push(p[0] - nx * W / 2, p[1], p[2] - nz * W / 2, p[0] + nx * W / 2, p[1], p[2] + nz * W / 2);
    out.uv.push(0, v, 1, v);
    out.rd.push(...attrs, ...attrs);
    if (i) {
      const k = out.vtx;
      out.idx.push(k - 2, k, k - 1, k - 1, k, k + 1);
    }
    out.vtx += 2;
  }
}

// Deck sides, underside and piers where a line is lifted above the ground.
export function deckGeometry(prof, W, { pierEvery = 70, wall = 1.1, depth = 2.4, color = 0xb9b6ae, pier = 2.6 } = {}) {
  const { pts, ground } = prof;
  const geos = [];
  const n = pts.length;
  const lifted = (i) => pts[i][1] - ground[i] > 3 || prof.deck[i] > -1e8;
  const quads = [];
  for (let i = 1; i < n; i++) {
    if (!lifted(i) && !lifted(i - 1)) continue;
    const a = pts[i - 1], b = pts[i];
    const [nx, nz] = rightNormal(b[0] - a[0], b[2] - a[2]);
    for (const side of [-1, 1]) {
      const ox = nx * side * W / 2, oz = nz * side * W / 2;
      quads.push([[a[0] + ox, a[1] + wall, a[2] + oz], [b[0] + ox, b[1] + wall, b[2] + oz], [b[0] + ox, b[1] - depth, b[2] + oz], [a[0] + ox, a[1] - depth, a[2] + oz]]);
    }
    quads.push([[a[0] - nx * W / 2, a[1] - depth, a[2] - nz * W / 2], [b[0] - nx * W / 2, b[1] - depth, b[2] - nz * W / 2], [b[0] + nx * W / 2, b[1] - depth, b[2] + nz * W / 2], [a[0] + nx * W / 2, a[1] - depth, a[2] + nz * W / 2]]);
  }
  if (quads.length) {
    const pos = [];
    for (const [a, b, c, d] of quads) pos.push(...a, ...b, ...c, ...a, ...c, ...d);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.computeVertexNormals();
    geos.push(paint(g, color));
  }
  // piers
  let acc = 0;
  for (let i = 1; i < n; i++) {
    acc += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][2] - pts[i - 1][2]);
    if (acc < pierEvery || !lifted(i)) continue;
    acc = 0;
    const p = pts[i];
    const bottom = prof.wet[i] ? WATER - 3 : ground[i] - 1;
    const h = p[1] - depth - bottom;
    if (h < 1) continue;
    const a = pts[i - 1];
    const ang = Math.atan2(p[2] - a[2], p[0] - a[0]);
    const pg = new THREE.BoxGeometry(pier, h, W * 0.55).translate(0, h / 2, 0).rotateY(-ang).translate(p[0], bottom, p[2]);
    geos.push(paint(pg, color));
    const cap = new THREE.BoxGeometry(pier * 1.3, 1.4, W * 0.92).translate(0, -0.7, 0).rotateY(-ang).translate(p[0], p[1] - depth + 0.01, p[2]);
    geos.push(paint(cap, color));
  }
  return geos;
}

export const BRIDGE_LIGHTS = {
  '반포대로·반포대교': [0.6, 0.85, 3.2],
  '올림픽대교': [3.0, 2.2, 1.0],
  '세종대로·한강대로': [3.0, 2.5, 1.6],
  '동작대로·동작대교': [1.0, 1.9, 3.2],
  '마포대로': [3.0, 2.6, 1.8],
  '성수대교·언주로': [2.6, 1.2, 3.0],
  '한남대로·강남대로': [1.2, 2.6, 3.2],
  '영동대로': [3.2, 1.0, 2.2],
  '잠실대교·송파대로': [3.2, 2.8, 2.0],
  '서강대교': [3.2, 1.0, 0.8],
  '가양대교': [1.0, 2.8, 2.6],
  '원효로·원효대교': [2.2, 1.0, 3.2],
  '동호로·압구정로': [2.8, 2.8, 3.2],
  '새문안로·신촌로·양화로': [1.8, 3.2, 1.6],
  '성산대교·서부간선': [3.2, 2.0, 0.6],
  '천호대로': [2.4, 1.2, 3.2],
};

// Build road surfaces, decks, lights. Returns { group, lanes, bridges }.
export function buildRoads(roads, terrain, water, U, q) {
  const out = { pos: [], uv: [], rd: [], idx: [], vtx: 0 };
  const deckGeos = [];
  const lamp = { P: [], C: [], S: [], B: [] };
  const bridges = [];
  for (const r of roads) {
    const prof = profileLine(r.flat, terrain, water, { level: () => (r.t === 'elev' ? 'elev' : 'ground'), elev: 12, lift: r.riverside ? 0.6 : 0.35 });
    r.prof = prof;
    r.pts = prof.pts;
    const typeId = r.t === 'art' ? 0 : 1;
    ribbon(prof.pts, r.width, [r.width, r.l, r.t === 'art' ? 1 : 2, typeId], out);
    deckGeos.push(...deckGeometry(prof, r.width, { pierEvery: r.t === 'elev' ? 34 : 70 }));
    // bridges: contiguous main-river decks
    const n = prof.pts.length;
    for (let i = 0; i < n;) {
      if (prof.deck[i] < 15) { i++; continue; }
      let j = i;
      while (j < n && prof.deck[j] >= 15) j++;
      const mid = prof.pts[(i + j) >> 1];
      const a = prof.pts[i], b = prof.pts[Math.min(j, n - 1)];
      bridges.push({ name: r.n, i0: i, i1: j, mid, dir: [b[0] - a[0], b[2] - a[2]], len: Math.hypot(b[0] - a[0], b[2] - a[2]), road: r });
      const col = BRIDGE_LIGHTS[r.n] || [2.6, 2.4, 2.0];
      for (let k = i; k < j; k += 2) {
        const p = prof.pts[k], pn = prof.pts[Math.min(n - 1, k + 1)];
        const [nx, nz] = rightNormal(pn[0] - p[0], pn[2] - p[2]);
        for (const side of [-1, 1]) {
          lamp.P.push(p[0] + nx * side * (r.width / 2 + 0.3), p[1] + 1.4, p[2] + nz * side * (r.width / 2 + 0.3));
          lamp.C.push(...col);
          lamp.S.push(2.2);
          lamp.B.push(0);
          // light washing the pier side, lower
          if (k % 8 === 0) {
            lamp.P.push(p[0] + nx * side * (r.width / 2 + 0.5), p[1] - 2.6, p[2] + nz * side * (r.width / 2 + 0.5));
            lamp.C.push(col[0] * 0.7, col[1] * 0.7, col[2] * 0.7);
            lamp.S.push(4.5);
            lamp.B.push(0);
          }
        }
      }
      i = j;
    }
    // street lamps
    const step = r.t === 'art' ? 2 : 2;
    for (let k = 0; k < n; k += step) {
      if (prof.deck[k] > -1e8) continue;
      const p = prof.pts[k], pn = prof.pts[Math.min(n - 1, k + 1)];
      const [nx, nz] = rightNormal(pn[0] - p[0], pn[2] - p[2]);
      const side = (k / step) % 2 ? 1 : -1;
      const off = r.t === 'art' ? side * (r.width / 2 + 0.8) : 0;
      lamp.P.push(p[0] + nx * off, p[1] + 10, p[2] + nz * off);
      if (r.t === 'art') lamp.C.push(3.0, 2.3, 1.5);
      else lamp.C.push(3.2, 2.0, 0.9);
      lamp.S.push(1.6);
      lamp.B.push(0);
    }
  }

  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(out.pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(out.uv, 2));
  g.setAttribute('aRd', new THREE.Float32BufferAttribute(out.rd, 4));
  g.setIndex(out.idx);
  g.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({ color: 0x2f3236, roughness: 0.9, metalness: 0, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4 });
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.uWet = U.uWet;
    sh.uniforms.uSnow = U.uSnow;
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec4 aRd;\nvarying vec4 vRd;\nvarying vec2 vRUv;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvRd = aRd; vRUv = uv;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform float uWet, uSnow;\nvarying vec4 vRd;\nvarying vec2 vRUv;\nfloat rh(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}')
      .replace('#include <color_fragment>', /* glsl */ `#include <color_fragment>
float W = vRd.x, lanes = vRd.y, med = vRd.z;
float a = (vRUv.x - 0.5) * W;
float d = abs(a) - med;
float fwA = fwidth(a) * 1.2;
float mark = 0.0;
vec3 mc = vec3(0.9);
float far = smoothstep(0.25, 0.9, fwA);
if (vRd.w < 0.5) {
  float cl = 1.0 - smoothstep(0.08, 0.08 + fwA, abs(abs(a) - 0.2));
  mark = max(mark, cl);
  if (cl > 0.5) mc = vec3(0.95, 0.72, 0.12);
} else {
  float bar = 1.0 - smoothstep(med - 0.2, med - 0.2 + fwA, abs(a));
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.62, 0.62, 0.6), bar);
}
if (d > 0.0) {
  float lane = d / ${LANE.toFixed(1)};
  float k = floor(lane + 0.5);
  float near = 1.0 - smoothstep(0.06, 0.06 + fwA / ${LANE.toFixed(1)}, abs(lane - k));
  float dash = step(fract(vRUv.y / 14.0), 0.45);
  if (k >= 1.0 && k < lanes - 0.5) mark = max(mark, near * dash);
  if (abs(k - lanes) < 0.5) mark = max(mark, near);
}
mark *= 1.0 - far;
float grain = rh(floor(vRUv * vec2(W, 1.0) * 0.5));
diffuseColor.rgb *= 0.9 + 0.16 * grain;
diffuseColor.rgb = mix(diffuseColor.rgb, mc, mark * 0.9);
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.85, 0.87, 0.9), uSnow * 0.35);`)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.18, uWet);');
  };
  const surface = new THREE.Mesh(g, mat);
  surface.receiveShadow = true;
  surface.name = 'roads';

  const group = new THREE.Group();
  group.add(surface);
  if (deckGeos.length) {
    const dg = merge(deckGeos);
    const dm = new THREE.Mesh(dg, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, side: THREE.DoubleSide }));
    dm.castShadow = true;
    dm.receiveShadow = true;
    dm.name = 'decks';
    group.add(dm);
  }
  const lights = pointCloud(new Float32Array(lamp.P), new Float32Array(lamp.C), new Float32Array(lamp.S), new Float32Array(lamp.B), lightPoints(U, { minPx: 1.3, maxPx: 22 }));
  lights.name = 'street-lights';
  group.add(lights);
  return { group, bridges };
}

// ---------- Traffic ----------
function laneLoops(r) {
  const pts = r.pts;
  const loops = [];
  const med = r.t === 'art' ? 1 : 2;
  for (let li = 0; li < r.l; li++) {
    const off = med + (li + 0.5) * LANE;
    const flat = pts.map((p) => [p[0], p[2], p[1]]);
    const fwd = offsetLine(flat, off);
    const back = offsetLine(flat, -off).reverse();
    // half circle from A (one side) to the opposite side, bulging along direction f
    const turn = (A, C, fx, fz) => {
      const out = [];
      const L = Math.hypot(fx, fz) || 1;
      for (let k = 1; k < 6; k++) {
        const t = (k / 6) * Math.PI;
        out.push([C[0] + Math.cos(t) * (A[0] - C[0]) + Math.sin(t) * (fx / L) * off, C[1] + Math.cos(t) * (A[1] - C[1]) + Math.sin(t) * (fz / L) * off, C[2]]);
      }
      return out;
    };
    const last = flat[flat.length - 1], first = flat[0];
    const m = flat.length;
    const fEnd = [last[0] - flat[m - 2][0], last[1] - flat[m - 2][1]];
    const fStart = [first[0] - flat[1][0], first[1] - flat[1][1]];
    const loop = [...fwd, ...turn(fwd[fwd.length - 1], last, fEnd[0], fEnd[1]), ...back, ...turn(back[back.length - 1], first, fStart[0], fStart[1])];
    loops.push({ path: new Path3(loop.map((p) => [p[0], p[2] + 0.12, p[1]]), true), li });
  }
  return loops;
}

function carGeo() {
  const body = paint(new THREE.BoxGeometry(4.5, 0.72, 1.82).translate(0, 0.66, 0), 0xffffff);
  const cabin = paint(new THREE.BoxGeometry(2.3, 0.62, 1.62).translate(-0.25, 1.32, 0), 0x2a3036);
  const roof = paint(new THREE.BoxGeometry(2.0, 0.06, 1.5).translate(-0.3, 1.65, 0), 0xffffff);
  const wheels = [];
  for (const x of [-1.45, 1.45]) for (const z of [-0.82, 0.82]) wheels.push(paint(new THREE.CylinderGeometry(0.34, 0.34, 0.26, 10).rotateX(Math.PI / 2).translate(x, 0.34, z), 0x151515));
  const lights = paint(new THREE.BoxGeometry(0.06, 0.16, 1.5).translate(2.25, 0.82, 0), 0xfff4d8);
  return merge([body, cabin, roof, lights, ...wheels]);
}

function taxiGeo() {
  const sign = paint(new THREE.BoxGeometry(0.5, 0.26, 0.34).translate(-0.3, 1.82, 0), 0xffffff);
  return merge([carGeo(), sign]);
}

function busGeo() {
  const body = paint(new THREE.BoxGeometry(11, 2.85, 2.5).translate(0, 1.75, 0), 0xffffff);
  const skirt = paint(new THREE.BoxGeometry(11.02, 0.5, 2.52).translate(0, 0.55, 0), 0x2b2b2b);
  const wheels = [];
  for (const x of [-3.5, 3.6]) for (const z of [-1.1, 1.1]) wheels.push(paint(new THREE.CylinderGeometry(0.5, 0.5, 0.3, 10).rotateX(Math.PI / 2).translate(x, 0.5, z), 0x151515));
  return merge([body, skirt, ...wheels]);
}

function busWindowGeo() {
  return merge([new THREE.BoxGeometry(10.4, 1.15, 2.54).translate(-0.1, 2.2, 0), new THREE.BoxGeometry(0.05, 1.3, 2.2).translate(5.51, 2.0, 0)]);
}

function truckGeo() {
  const cab = paint(new THREE.BoxGeometry(2.0, 2.3, 2.3).translate(2.6, 1.55, 0), 0xffffff);
  const glass = paint(new THREE.BoxGeometry(0.06, 0.9, 2.0).translate(3.62, 2.0, 0), 0x2a3036);
  const box = paint(new THREE.BoxGeometry(5.2, 2.6, 2.4).translate(-1.2, 1.75, 0), 0xf2f2f2);
  const wheels = [];
  for (const x of [-2.6, -1.4, 2.6]) for (const z of [-1.05, 1.05]) wheels.push(paint(new THREE.CylinderGeometry(0.45, 0.45, 0.3, 10).rotateX(Math.PI / 2).translate(x, 0.45, z), 0x151515));
  return merge([cab, glass, box, ...wheels]);
}

function scooterGeo() {
  const bike = paint(new THREE.BoxGeometry(1.7, 0.6, 0.4).translate(0, 0.55, 0), 0x333333);
  const box = paint(new THREE.BoxGeometry(0.5, 0.45, 0.45).translate(-0.6, 1.05, 0), 0xffffff);
  const rider = paint(new THREE.BoxGeometry(0.4, 0.75, 0.45).translate(0.05, 1.25, 0), 0x2c3440);
  const head = paint(new THREE.SphereGeometry(0.17, 8, 6).translate(0.1, 1.8, 0), 0xffffff);
  return merge([bike, box, rider, head]);
}

const CAR_COLS = ['#f4f4f2', '#f4f4f2', '#f4f4f2', '#1d1f22', '#1d1f22', '#9da2a7', '#7d8186', '#c3c7cb', '#3b4a5c', '#6b1d1d', '#2f3a33', '#c9c0ad'];
const BUS_COLS = ['#2d5fb0', '#2d5fb0', '#2d5fb0', '#4aa43a', '#4aa43a', '#4aa43a', '#4aa43a', '#d8332a', '#f0b323'];
const TAXI_COLS = ['#f1772a', '#f1772a', '#e9eaec', '#e9eaec', '#d7d9dc', '#2b2d31'];
const TRUCK_COLS = ['#2f63b5', '#f2f2f2', '#d8d8d8', '#3a7c4a', '#e0c23c'];

export class Traffic {
  constructor(roads, U, q) {
    this.U = U;
    const r = rng(4242);
    this.lanes = [];
    let total = 0;
    for (const rd of roads) {
      for (const lp of laneLoops(rd)) {
        const fast = rd.t !== 'art';
        lp.speed = (fast ? 19 : 11) + (rd.l - lp.li) * (fast ? 1.6 : 0.9) + r() * 2;
        lp.road = rd;
        this.lanes.push(lp);
        total += lp.path.len;
      }
    }
    const budget = q.vehicles;
    const spacing = Math.max(16, total / budget);
    const kinds = { car: [], taxi: [], bus: [], truck: [], moto: [] };
    for (const lp of this.lanes) {
      const n = Math.max(1, Math.floor(lp.path.len / spacing));
      lp.veh = [];
      const art = lp.road.t === 'art';
      for (let k = 0; k < n; k++) {
        const u = r();
        let kind = 'car';
        if (art && lp.li === 0 && u < 0.2) kind = 'bus';
        else if (u < 0.2) kind = 'taxi';
        else if (u < (art ? 0.27 : 0.32)) kind = 'truck';
        else if (art && u < 0.33 && lp.li === lp.road.l - 1) kind = 'moto';
        const v = { s: (k + r() * 0.4) * (lp.path.len / n), kind, th: r(), hint: 0, idx: kinds[kind].length };
        kinds[kind].push(v);
        lp.veh.push(v);
      }
    }
    this.count = Object.values(kinds).reduce((a, b) => a + b.length, 0);
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.45, metalness: 0.35 });
    this.winMat = new THREE.MeshStandardMaterial({ color: 0x1d242b, roughness: 0.2, metalness: 0.4, emissive: 0xffe0a8, emissiveIntensity: 0 });
    const geos = { car: carGeo(), taxi: taxiGeo(), bus: busGeo(), truck: truckGeo(), moto: scooterGeo() };
    const pal = { car: CAR_COLS, taxi: TAXI_COLS, bus: BUS_COLS, truck: TRUCK_COLS, moto: ['#ffffff', '#e8d34a', '#d24a3a', '#3a7bd5'] };
    this.group = new THREE.Group();
    this.meshes = {};
    const col = new THREE.Color();
    for (const [k, list] of Object.entries(kinds)) {
      const m = new THREE.InstancedMesh(geos[k], mat, Math.max(1, list.length));
      m.count = list.length;
      m.frustumCulled = false;
      m.castShadow = q.shadowsMoving;
      m.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      list.forEach((v, i) => m.setColorAt(i, col.set(pal[k][Math.floor(r() * pal[k].length)])));
      this.meshes[k] = m;
      this.group.add(m);
      if (k === 'bus') {
        const w = new THREE.InstancedMesh(busWindowGeo(), this.winMat, Math.max(1, list.length));
        w.count = list.length;
        w.instanceMatrix = m.instanceMatrix;
        w.frustumCulled = false;
        this.group.add(w);
        this.busWin = w;
      }
    }
    this.kinds = kinds;
    // head / tail lights: 2 points per vehicle
    const N = this.count * 2;
    this.lp = new Float32Array(N * 3);
    const lc = new Float32Array(N * 3), ls = new Float32Array(N);
    for (let i = 0; i < this.count; i++) {
      lc.set([3.2, 3.0, 2.6], i * 6);
      lc.set([3.4, 0.2, 0.15], i * 6 + 3);
    }
    this.ls = ls;
    this.lights = pointCloud(this.lp, lc, ls, null, lightPoints(U, { minPx: 1.2, maxPx: 16 }));
    this.lights.geometry.attributes.position.setUsage(THREE.DynamicDrawUsage);
    this.group.add(this.lights);
    this.m4 = new THREE.Matrix4();
    this.tmp = new Float64Array(6);
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.visible = 0;
    this.byKind = {};
  }

  update(dt, density, busDensity) {
    const m4 = this.m4, o = this.tmp, lp = this.lp, ls = this.ls;
    const mul = 1.12 - 0.42 * density * density;
    let li = 0, vis = 0;
    const byKind = { car: 0, taxi: 0, bus: 0, truck: 0, moto: 0 };
    const lens = { car: 2.3, taxi: 2.3, bus: 5.6, truck: 3.6, moto: 0.9 };
    let vIndex = 0;
    for (const lane of this.lanes) {
      const adv = lane.speed * mul * dt;
      for (const v of lane.veh) {
        v.s += adv;
        if (v.s > lane.path.len) v.s -= lane.path.len;
        const mesh = this.meshes[v.kind];
        const show = v.kind === 'bus' ? v.th < busDensity : v.th < density;
        const base = vIndex * 6;
        vIndex++;
        if (!show) {
          mesh.setMatrixAt(v.idx, this.zero);
          ls[vIndex * 2 - 2] = 0;
          ls[vIndex * 2 - 1] = 0;
          continue;
        }
        v.hint = lane.path.at(v.s, o, v.hint);
        frameMatrix(m4, o[0], o[1], o[2], o[3], o[4], o[5]);
        mesh.setMatrixAt(v.idx, m4);
        const L = lens[v.kind];
        lp[base] = o[0] + o[3] * L; lp[base + 1] = o[1] + 0.8; lp[base + 2] = o[2] + o[5] * L;
        lp[base + 3] = o[0] - o[3] * L; lp[base + 4] = o[1] + 0.9; lp[base + 5] = o[2] - o[5] * L;
        ls[vIndex * 2 - 2] = v.kind === 'bus' ? 2.6 : 2.0;
        ls[vIndex * 2 - 1] = 1.5;
        vis++;
        byKind[v.kind]++;
      }
      li++;
    }
    for (const m of Object.values(this.meshes)) m.instanceMatrix.needsUpdate = true;
    this.lights.geometry.attributes.position.needsUpdate = true;
    this.lights.geometry.attributes.size.needsUpdate = true;
    this.visible = vis;
    this.byKind = byKind;
  }

  // Positions for follow mode.
  sample(kind) {
    const lanes = this.lanes.filter((l) => l.veh.some((v) => v.kind === kind));
    if (!lanes.length) return null;
    const lane = lanes[Math.floor(Math.random() * lanes.length)];
    const v = lane.veh.find((x) => x.kind === kind);
    return { lane, v };
  }
}
