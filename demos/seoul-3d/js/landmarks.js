// Landmarks: hand-modelled versions of Seoul's best-known structures, placed at their real
// positions. Everything is merged into one mesh whose shader adds windows, night lighting,
// coloured LED bands, floodlit palaces and a media facade, driven by shared uniforms.
import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { P, WATER } from './geo.js';
import { koreanRoof } from './buildings.js';
import { BRIDGE_LIGHTS } from './roads.js';
import { paint, merge, rng, rightNormal, TAU } from './util.js';
import { lightPoints, pointCloud } from './fxmat.js';

// Surface kinds understood by the landmark shader (aWin.x).
// office/hotel: windows lit by occupancy (aWin.y floor height, aWin.z column width)
// glass: reflective panes, never lit; glow: vertex colour glows at night (aWin.y strength)
// hue: slowly cycling colour at night; flood: warm floodlight from below (aWin.y base, aWin.z height)
// media: animated LED facade; stadium: glows while the stadium is in use
const K = { plain: 0, office: 1, hotel: 2, glass: 3, glow: 4, hue: 5, flood: 6, media: 7, stadium: 8 };
const ATTRS = ['position', 'normal', 'color', 'aUvm', 'aWin'];
const D2R = Math.PI / 180;
const box = (w, h, d) => new THREE.BoxGeometry(w, h, d);

// ---------- rings and lofts ----------
function circle(r, M, cx = 0, cz = 0) {
  const p = [];
  for (let i = 0; i < M; i++) {
    const a = (i / M) * TAU;
    p.push([cx + Math.cos(a) * r, cz + Math.sin(a) * r]);
  }
  return p;
}

function xform(local, rot, cx, cz) {
  const c = Math.cos(rot), s = Math.sin(rot);
  return local.map(([x, z, y]) => (y === undefined ? [cx + x * c - z * s, cz + x * s + z * c] : [cx + x * c - z * s, cz + x * s + z * c, y]));
}

function superRing(hx, hz, p, M, rot = 0, cx = 0, cz = 0) {
  const out = [], e = 2 / p;
  for (let i = 0; i < M; i++) {
    const a = (i / M) * TAU, ca = Math.cos(a), sa = Math.sin(a);
    out.push([hx * Math.sign(ca) * Math.pow(Math.abs(ca), e), hz * Math.sign(sa) * Math.pow(Math.abs(sa), e)]);
  }
  return xform(out, rot, cx, cz);
}

const ellipse = (rx, rz, M, rot, cx, cz) => superRing(rx, rz, 2, M, rot, cx, cz);
const rect = (hx, hz) => [[hx, -hz], [hx, hz], [-hx, hz], [-hx, -hz]];
const chamfer = (hx, hz, ch) => [[hx, -hz + ch], [hx, hz - ch], [hx - ch, hz], [-hx + ch, hz], [-hx, hz - ch], [-hx, -hz + ch], [-hx + ch, -hz], [hx - ch, -hz]];

// Surface through a sequence of rings (each { y, pts: [[x, z(, y)]] }, counter-clockwise seen
// with +z down, same point count). aUvm = (perimeter metres, height) for window patterns.
function loft(rings, { cap = true } = {}) {
  const pos = [], uv = [];
  const M = rings[0].pts.length;
  const per = rings.map((r) => {
    const u = [0];
    for (let i = 1; i <= M; i++) {
      const a = r.pts[i - 1], b = r.pts[i % M];
      u.push(u[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1]));
    }
    return u;
  });
  const V = (r, i) => [r.pts[i % M][0], r.pts[i % M][2] ?? r.y, r.pts[i % M][1]];
  for (let k = 0; k < rings.length - 1; k++) {
    const A = rings[k], B = rings[k + 1];
    for (let i = 0; i < M; i++) {
      const a = V(A, i), b = V(B, i), c = V(A, i + 1), d = V(B, i + 1);
      const ua = per[k][i], uc = per[k][i + 1], ub = per[k + 1][i], ud = per[k + 1][i + 1];
      pos.push(...a, ...b, ...c, ...c, ...b, ...d);
      uv.push(ua, a[1], ub, b[1], uc, c[1], uc, c[1], ub, b[1], ud, d[1]);
    }
  }
  if (cap) {
    const R = rings[rings.length - 1];
    let cx = 0, cy = 0, cz = 0;
    for (let i = 0; i < M; i++) {
      const v = V(R, i);
      cx += v[0] / M; cy += v[1] / M; cz += v[2] / M;
    }
    for (let i = 0; i < M; i++) {
      const p = V(R, i), q = V(R, i + 1);
      pos.push(cx, cy, cz, ...q, ...p);
      uv.push(cx, cz, q[0], q[2], p[0], p[2]);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('aUvm', new THREE.Float32BufferAttribute(uv, 2));
  g.computeVertexNormals();
  return g;
}

// Straight prism with the given footprint ring from y0 to y1.
const prism = (pts, y0, y1, cap = true) => loft([{ y: y0, pts }, { y: y1, pts }], { cap });

// A thin tube between two points.
function rod(a, b, r = 0.5, seg = 5) {
  return new THREE.TubeGeometry(new THREE.LineCurve3(new THREE.Vector3(...a), new THREE.Vector3(...b)), 1, r, seg, false);
}

// Bring any geometry to the landmark attribute set.
function prep(geo, color, win) {
  const g = geo.index ? geo.toNonIndexed() : geo;
  if (color != null) paint(g, color);
  else if (!g.attributes.color) paint(g, 0xffffff);
  if (!g.attributes.normal) g.computeVertexNormals();
  const p = g.attributes.position.array, n = p.length / 3;
  if (!g.attributes.aUvm) {
    const uv = new Float32Array(n * 2);
    for (let t = 0; t + 2 < n; t += 3) {
      const i = t * 3;
      const ux = p[i + 3] - p[i], uy = p[i + 4] - p[i + 1], uz = p[i + 5] - p[i + 2];
      const vx = p[i + 6] - p[i], vy = p[i + 7] - p[i + 1], vz = p[i + 8] - p[i + 2];
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const L = Math.hypot(nx, ny, nz) || 1;
      nx /= L; ny /= L; nz /= L;
      const wall = Math.abs(ny) < 0.6;
      const hl = Math.hypot(nx, nz) || 1;
      const tx = -nz / hl, tz = nx / hl;
      for (let k = 0; k < 3; k++) {
        const j = (t + k) * 3;
        uv[(t + k) * 2] = wall ? p[j] * tx + p[j + 2] * tz : p[j];
        uv[(t + k) * 2 + 1] = wall ? p[j + 1] : p[j + 2];
      }
    }
    g.setAttribute('aUvm', new THREE.BufferAttribute(uv, 2));
  }
  const w = new Float32Array(n * 4);
  for (let i = 0; i < n; i++) w.set(win, i * 4);
  g.setAttribute('aWin', new THREE.BufferAttribute(w, 4));
  for (const k of Object.keys(g.attributes)) if (!ATTRS.includes(k)) g.deleteAttribute(k);
  return g;
}

// ---------- material ----------
export function landmarkMaterial(U) {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.72, metalness: 0.05, side: THREE.DoubleSide });
  m.onBeforeCompile = (sh) => {
    for (const k of ['uNight', 'uOccHome', 'uOccOffice', 'uTime', 'uSnow', 'uWet', 'uStadium', 'uHue']) sh.uniforms[k] = U[k];
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', `#include <common>
attribute vec4 aWin;
attribute vec2 aUvm;
varying vec4 vWin;
varying vec2 vUvm;
varying vec3 vWN;
varying float vWY;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vWin = aWin; vUvm = aUvm; vWN = normal; vWY = (modelMatrix * vec4(transformed, 1.0)).y;`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
uniform float uNight, uOccHome, uOccOffice, uTime, uSnow, uWet, uStadium, uHue;
varying vec4 vWin;
varying vec2 vUvm;
varying vec3 vWN;
varying float vWY;
float lmHash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
vec3 lmHue(float h) { return clamp(abs(fract(h + vec3(0.0, 0.6667, 0.3333)) * 6.0 - 3.0) - 1.0, 0.0, 1.0); }`)
      .replace('#include <color_fragment>', /* glsl */ `#include <color_fragment>
float lmKind = floor(vWin.x + 0.5);
float lmGlass = 0.0;
vec3 lmEmit = vec3(0.0);
bool lmWall = abs(vWN.y) < 0.6;
if ((lmKind == 1.0 || lmKind == 2.0 || lmKind == 3.0 || lmKind == 7.0) && lmWall) {
  vec2 cell = vec2(vUvm.x / vWin.z, vUvm.y / vWin.y);
  vec2 fw = fwidth(cell);
  float far = smoothstep(0.25, 0.7, max(fw.x, fw.y));
  vec2 f = fract(cell);
  vec2 id = floor(cell);
  vec2 b = vec2(0.07, 0.16);
  vec2 e = smoothstep(b, b + fw, f) * smoothstep(b, b + fw, 1.0 - f);
  float avg = (1.0 - 2.0 * b.x) * (1.0 - 2.0 * b.y);
  float pane = mix(e.x * e.y, avg, far);
  lmGlass = pane;
  diffuseColor.rgb *= mix(1.1, 0.88, pane);
  if (lmKind < 2.5) {
    float occ = lmKind == 2.0 ? uOccHome : uOccOffice;
    float r = lmHash(id + vWin.w * 91.0);
    float on = mix(step(r, occ), occ, far) * pane;
    vec3 wc = mix(vec3(1.0, 0.78, 0.5), vec3(0.85, 0.92, 1.0), step(0.55, lmHash(id.yx + 3.1)) * (lmKind == 1.0 ? 1.0 : 0.2));
    lmEmit += wc * on * uNight * 1.35;
  } else if (lmKind == 7.0) {
    float t = uTime * 0.07;
    vec3 c = lmHue(fract(t + vUvm.x * 0.004 + sin(vUvm.y * 0.05 + t * 5.0) * 0.12));
    float wave = 0.5 + 0.5 * sin(vUvm.x * 0.09 - uTime * 1.2 + vUvm.y * 0.07);
    lmEmit += c * (0.25 + wave) * pane * uNight * 1.8;
  }
}
if (lmKind == 4.0) lmEmit += vColor.rgb * vWin.y * uNight;
if (lmKind == 5.0) lmEmit += lmHue(fract(uHue + vWY * 0.0008)) * vWin.y * uNight;
if (lmKind == 6.0) {
  float hh = clamp((vWY - vWin.y) / max(vWin.z, 1.0), 0.0, 1.0);
  lmEmit += diffuseColor.rgb * vec3(1.0, 0.8, 0.55) * uNight * (0.7 - 0.45 * hh);
}
if (lmKind == 8.0) lmEmit += vColor.rgb * vWin.y * uStadium;
float lmUp = smoothstep(0.6, 0.9, vWN.y);
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.92, 0.94, 0.97), uSnow * lmUp * (1.0 - lmGlass) * 0.85);`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
roughnessFactor = mix(roughnessFactor, 0.12, lmGlass);
roughnessFactor = mix(roughnessFactor, 0.25, uWet * lmUp);`)
      .replace('#include <metalnessmap_fragment>', `#include <metalnessmap_fragment>
metalnessFactor = mix(metalnessFactor, 0.6, lmGlass);`)
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
totalEmissiveRadiance += lmEmit;`);
  };
  return m;
}

// ---------- kit: collects geometry, lights and reserved sites ----------
class Kit {
  constructor(terrain) {
    this.terrain = terrain;
    this.geos = [];
    this.r = rng(3131);
    this.L = { P: [], C: [], S: [], B: [] }; // night lights
    this.A = { P: [], C: [], S: [], B: [] }; // aviation beacons
    this.F = { P: [], C: [], S: [], B: [] }; // stadium floodlights
    this.refl = []; // lights over the river, for reflections
    this.sites = []; // footprints kept free of generated buildings
  }

  add(geo, color, win = [0, 0, 0]) {
    const w = [win[0] || 0, win[1] || 0, win[2] || 0, win[3] ?? this.r()];
    this.geos.push(prep(geo, color, w));
  }

  light(set, x, y, z, rgb, size, blink = 0) {
    const S = this[set];
    S.P.push(x, y, z);
    S.C.push(...rgb);
    S.S.push(size);
    S.B.push(blink);
  }

  beacon(x, y, z) {
    this.light('A', x, y, z, [4, 0.3, 0.2], 5, this.r() + 0.01);
  }

  site(x, z, hw, hd, rot = 0) {
    this.sites.push({ x, z, hw, hd, rot });
  }

  // lowest ground under a footprint
  y(x, z, hw = 0, hd = 0, rot = 0) {
    const c = Math.cos(rot), s = Math.sin(rot);
    let m = this.terrain.heightAt(x, z);
    for (const [u, v] of [[hw, hd], [-hw, hd], [hw, -hd], [-hw, -hd]]) m = Math.min(m, this.terrain.heightAt(x + u * c - v * s, z + u * s + v * c));
    return m - 0.4;
  }
}

const W = (kind, a = 0, b = 0) => [kind, a, b];
// Place a geometry: rotate (x toward +z by rot) then move.
const at = (g, x, y, z, rot = 0) => g.rotateY(-rot).translate(x, y, z);

// ---------- Korean palace pieces ----------
function hallGeo(Wd, Dp, { wallH = 5.5, roofH = 6, base = 1.2, double = false, platform = 0, stone = '#bdb6a8' } = {}) {
  const parts = [];
  let y = 0;
  if (platform) {
    parts.push(paint(box(Wd + 18, platform * 0.5, Dp + 16).translate(0, platform * 0.25, 0), stone));
    parts.push(paint(box(Wd + 10, platform * 0.5, Dp + 9).translate(0, platform * 0.75, 0), stone));
    y += platform;
  }
  if (base) {
    parts.push(paint(box(Wd + 3, base, Dp + 3).translate(0, y + base / 2, 0), stone));
    y += base;
  }
  const story = (w, d, h) => {
    parts.push(paint(box(w, h, d).translate(0, y + h / 2, 0), '#a8402d'));
    parts.push(paint(box(w * 0.9, h * 0.6, d + 0.16).translate(0, y + h * 0.4, 0), '#d8c9a6'));
    parts.push(paint(box(w + 0.5, h * 0.2, d + 0.5).translate(0, y + h * 0.9, 0), '#2e6d62'));
    y += h;
  };
  story(Wd, Dp, wallH);
  if (double) {
    parts.push(koreanRoof(Wd + 1, Dp + 1, roofH * 0.42, { over: 2.6, ridge: 0.94, curve: 0.2, sag: 0.04 }).translate(0, y - 0.4, 0));
    y += roofH * 0.28;
    story(Wd * 0.8, Dp * 0.7, wallH * 0.66);
    parts.push(koreanRoof(Wd * 0.8, Dp * 0.7, roofH, { over: Math.max(1.6, Dp * 0.17), curve: 0.32 }).translate(0, y - 0.3, 0));
  } else {
    parts.push(koreanRoof(Wd, Dp, roofH, { over: Math.max(1.3, Dp * 0.17), curve: 0.3 }).translate(0, y - 0.3, 0));
  }
  return { g: merge(parts), h: y + roofH };
}

function hall(kit, x, z, rot, Wd, Dp, opt = {}) {
  const y = opt.y ?? kit.y(x, z, Wd / 2 + 2, Dp / 2 + 2, rot);
  const { g, h } = hallGeo(Wd, Dp, opt);
  kit.add(at(g, x, y, z, rot), null, W(K.flood, y, h));
  kit.site(x, z, Wd / 2 + 4 + (opt.platform ? 6 : 0), Dp / 2 + 4 + (opt.platform ? 6 : 0), rot);
  return y + h;
}

// Stone gate with arched openings and a pavilion on top.
function gate(kit, x, z, rot, { Wd = 32, Dp = 13, H = 9, arches = [[0, 5.6, 7]], pavW = 20, pavD = 9, double = true } = {}) {
  const y = kit.y(x, z, Wd / 2, Dp / 2, rot);
  const parts = [paint(box(Wd, H, Dp).translate(0, H / 2, 0), '#c4bdaf')];
  for (let k = 1; k < 4; k++) parts.push(paint(box(Wd + 0.1, 0.14, Dp + 0.1).translate(0, (k * H) / 4, 0), '#a39c8e'));
  for (const [ax, aw, ah] of arches) {
    const sh = ah - aw / 2;
    parts.push(paint(box(aw, sh, Dp + 0.3).translate(ax, sh / 2, 0), '#221e1b'));
    parts.push(paint(new THREE.CylinderGeometry(aw / 2, aw / 2, Dp + 0.3, 14, 1, false, Math.PI / 2, Math.PI).rotateX(Math.PI / 2).translate(ax, sh, 0), '#221e1b'));
  }
  for (const s of [-1, 1]) parts.push(paint(box(Wd, 1.1, 0.8).translate(0, H + 0.55, s * (Dp / 2 - 0.4)), '#b5ad9e'));
  const { g, h } = hallGeo(pavW, pavD, { double, base: 0.5, wallH: 4.2, roofH: 5.2 });
  parts.push(g.translate(0, H, 0));
  kit.add(at(merge(parts), x, y, z, rot), null, W(K.flood, y, H + h));
  kit.site(x, z, Wd / 2 + 3, Dp / 2 + 3, rot);
  return y;
}

// Tiled wall following the ground between points.
function wall(kit, pts, h = 4.5, t = 1.6, color = '#b7a48d') {
  for (let i = 1; i < pts.length; i++) {
    const [ax, az] = pts[i - 1], [bx, bz] = pts[i];
    const L = Math.hypot(bx - ax, bz - az);
    const n = Math.max(1, Math.ceil(L / 30));
    const ang = Math.atan2(bz - az, bx - ax);
    for (let k = 0; k < n; k++) {
      const f = (k + 0.5) / n, len = L / n;
      const x = ax + (bx - ax) * f, z = az + (bz - az) * f;
      const y = kit.terrain.heightAt(x, z) - 0.8;
      const g = merge([
        paint(box(len + 0.2, h, t).translate(0, h / 2, 0), color),
        paint(box(len + 0.2, 0.6, t + 1.1).translate(0, h + 0.2, 0), '#3d3f44'),
        paint(box(len + 0.2, 0.3, 0.5).translate(0, h + 0.65, 0), '#2f3034'),
      ]);
      kit.add(at(g, x, y, z, ang), null, W(K.flood, y, h * 2));
      kit.site(x, z, len / 2 + 1, t / 2 + 2, ang);
    }
  }
}

// Long low corridor buildings (haenggak) around a courtyard.
function corridors(kit, cx, cz, hx, hz, rot, { d = 8, wallH = 3.6, roofH = 3.4, gapS = 0 } = {}) {
  const sides = [
    [0, -hz, hx * 2, 0],
    [0, hz, hx * 2, 0],
    [-hx, 0, hz * 2 - d, Math.PI / 2],
    [hx, 0, hz * 2 - d, Math.PI / 2],
  ];
  sides.forEach(([ox, oz, L, r], i) => {
    const parts = [];
    const segs = i === 1 && gapS ? [[-(L / 4 + gapS / 4), L / 2 - gapS / 2], [L / 4 + gapS / 4, L / 2 - gapS / 2]] : [[0, L]];
    for (const [o, len] of segs) {
      parts.push(paint(box(len, wallH, d).translate(o, wallH / 2 + 0.5, 0), '#a8402d'));
      parts.push(paint(box(len + 0.4, wallH * 0.22, d + 0.4).translate(o, wallH * 0.9 + 0.5, 0), '#2e6d62'));
      parts.push(paint(box(len + 1, 0.5, d + 1).translate(o, 0.25, 0), '#bdb6a8'));
      parts.push(koreanRoof(len, d, roofH, { over: 1.2, curve: 0.18, ridge: 0.97 }).translate(o, wallH + 0.3, 0));
    }
    const c = Math.cos(rot), s = Math.sin(rot);
    const x = cx + ox * c - oz * s, z = cz + ox * s + oz * c;
    const y = kit.y(x, z, L / 2, d / 2, rot + r);
    kit.add(at(merge(parts), x, y, z, rot + r), null, W(K.flood, y, wallH + roofH));
    kit.site(x, z, L / 2 + 1, d / 2 + 1, rot + r);
  });
}

// ---------- Palaces ----------
function gyeongbokgung(kit) {
  const [cx, cz] = P(126.9768, 37.5810);
  const hx = 285, hz = 560;
  const [ax] = P(126.9769, 37.58);
  const Z = (lat) => P(126.9769, lat)[1];
  // outer wall with gaps for the four gates
  const s = cz + hz, n = cz - hz, w = cx - hx, e = cx + hx;
  wall(kit, [[w, s], [ax - 22, s]], 5.2);
  wall(kit, [[ax + 22, s], [e, s], [e, Z(37.5802) + 10]], 5.2);
  wall(kit, [[e, Z(37.5802) - 10], [e, n], [ax + 12, n]], 5.2);
  wall(kit, [[ax - 12, n], [w, n], [w, Z(37.5796) - 10]], 5.2);
  wall(kit, [[w, Z(37.5796) + 10], [w, s]], 5.2);
  gate(kit, ax, s, 0, { Wd: 36, Dp: 14, H: 9.5, arches: [[0, 5.6, 7.2], [-10, 4.4, 6], [10, 4.4, 6]], pavW: 22, pavD: 9.5, double: true });
  gate(kit, e, Z(37.5802), Math.PI / 2, { Wd: 22, Dp: 11, H: 7, arches: [[0, 4.6, 6]], pavW: 13, pavD: 7, double: false });
  gate(kit, w, Z(37.5796), Math.PI / 2, { Wd: 22, Dp: 11, H: 7, arches: [[0, 4.6, 6]], pavW: 13, pavD: 7, double: false });
  gate(kit, ax, n, 0, { Wd: 22, Dp: 11, H: 7, arches: [[0, 4.6, 6]], pavW: 13, pavD: 7, double: false });
  // main axis
  hall(kit, ax, Z(37.5772), 0, 24, 10, { wallH: 4.5, roofH: 5.5, base: 1, double: true });
  corridors(kit, ax, Z(37.5772), 62, 42, 0, { gapS: 26 });
  hall(kit, ax, Z(37.5781), 0, 20, 9, { wallH: 4.5, roofH: 5.2, base: 1.2, double: true });
  corridors(kit, ax, Z(37.5789), 52, 76, 0, { gapS: 24 });
  hall(kit, ax, Z(37.5791), 0, 30, 21, { wallH: 7, roofH: 9.5, base: 1.0, double: true, platform: 3 });
  hall(kit, ax, Z(37.5802), 0, 20, 12, { wallH: 5, roofH: 6 });
  corridors(kit, ax, Z(37.5806), 46, 22, 0, { d: 7, gapS: 18 });
  hall(kit, ax, Z(37.5808), 0, 32, 12, { wallH: 4.8, roofH: 5.5, base: 1.5 });
  hall(kit, ax, Z(37.5815), 0, 28, 12, { wallH: 4.8, roofH: 5.5, base: 1.5 });
  hall(kit, ax - 70, Z(37.5806), 0, 18, 10, { wallH: 4.2, roofH: 4.8 });
  hall(kit, ax + 70, Z(37.5806), 0, 18, 10, { wallH: 4.2, roofH: 4.8 });
  hall(kit, ax + 120, Z(37.5790), Math.PI / 2, 20, 10, { wallH: 4.2, roofH: 4.8 });
  hall(kit, ax + 125, Z(37.5772), 0, 26, 10, { wallH: 4.2, roofH: 4.8 });
  // the courts beyond the main axis: crown prince's quarters, Sujeongjeon, queen dowager's hall,
  // Heungbokjeon, Geoncheonggung, Taewonjeon, Jibokjae and the royal kitchens
  const courts = [
    [95, 37.5790, 20, 10, 40, 28], [95, 37.5800, 16, 9, 0, 0], [-130, 37.5786, 34, 12, 0, 0], [72, 37.5817, 24, 11, 46, 30],
    [-62, 37.5822, 26, 11, 44, 26], [20, 37.5826, 18, 9, 0, 0], [24, 37.5845, 22, 10, 60, 40], [-150, 37.5846, 24, 11, 70, 58],
    [-62, 37.5851, 24, 10, 0, 0], [118, 37.5808, 18, 9, 32, 24], [-205, 37.5776, 18, 9, 0, 0], [-40, 37.5838, 14, 8, 0, 0],
  ];
  for (const [dx, lat, hw, hd, cwx, cwz] of courts) {
    const x = ax + dx, z = Z(lat);
    hall(kit, x, z - (cwz ? cwz * 0.18 : 0), 0, hw, hd, { wallH: 4, roofH: 4.6, base: 0.8 });
    if (cwx) corridors(kit, x, z, cwx / 2, cwz / 2, 0, { d: 6, wallH: 3.2, roofH: 3, gapS: 12 });
  }
  // Gyeonghoeru on its island
  const [gx, gz] = P(126.9752, 37.58);
  const gy = kit.terrain.heightAt(gx, gz) - 0.2;
  const parts = [paint(box(64, 1.6, 50).translate(0, 0.8, 0), '#b9b2a3')];
  for (let i = 0; i < 8; i++) for (let j = 0; j < 6; j++) parts.push(paint(box(1.2, 5.6, 1.2).translate(-15.5 + i * 4.43, 1.6 + 2.8, -11 + j * 4.4), '#cfc7b5'));
  parts.push(paint(box(36, 0.7, 28).translate(0, 7.5, 0), '#7a4b34'));
  parts.push(paint(box(34, 3.6, 26).translate(0, 9.6, 0), '#a8402d'));
  parts.push(paint(box(33, 2.6, 25.2).translate(0, 9.3, 0), '#c9b994'));
  parts.push(paint(box(34.6, 0.9, 26.6).translate(0, 11.4, 0), '#2e6d62'));
  parts.push(koreanRoof(34, 26, 9, { over: 3.2, curve: 0.3, ridge: 0.6 }).translate(0, 11.6, 0));
  parts.push(paint(box(4, 0.8, 30).translate(30, 1.6, -36), '#b9b2a3'));
  kit.add(at(merge(parts), gx, gy, gz, 0), null, W(K.flood, gy, 24));
  kit.light('L', gx, gy + 11, gz, [3.2, 2.2, 1.2], 14);
  kit.refl.push({ x: gx, y: gy + 8, z: gz, w: 30, r: 1.4, g: 0.9, b: 0.5 });
  // Hyangwonjeong: hexagonal pavilion and its bridge
  const [hxp, hzp] = P(126.9772, 37.5832);
  const hy = kit.terrain.heightAt(hxp, hzp) - 0.2;
  const hp = [
    paint(new THREE.CylinderGeometry(9, 9.5, 1.6, 6).translate(0, 0.8, 0), '#aaa293'),
    paint(new THREE.CylinderGeometry(3.6, 3.6, 4, 6).translate(0, 3.6, 0), '#a8402d'),
    paint(new THREE.ConeGeometry(5.6, 2.2, 6).translate(0, 6.6, 0), '#3d3f44'),
    paint(new THREE.CylinderGeometry(2.7, 2.7, 3, 6).translate(0, 8.6, 0), '#a8402d'),
    paint(new THREE.ConeGeometry(4.6, 3.4, 6).translate(0, 11.5, 0), '#3d3f44'),
    paint(box(1.6, 0.6, 26).translate(0, 1.2, 20), '#7a4b34'),
  ];
  kit.add(at(merge(hp), hxp, hy, hzp, 0), null, W(K.flood, hy, 13));
  kit.light('L', hxp, hy + 5, hzp, [3, 2, 1.1], 8);
  // National Folk Museum pagoda
  const [px, pz] = P(126.9797, 37.5822);
  const py = kit.y(px, pz, 40, 25);
  const pp = [paint(box(80, 12, 46).translate(0, 6, 0), '#d6d0c2')];
  let yy = 12;
  for (let k = 0; k < 5; k++) {
    const s0 = 22 - k * 3.6;
    pp.push(paint(box(s0, 4.2, s0).translate(0, yy + 2.1, 0), '#ded8ca'));
    pp.push(koreanRoof(s0, s0, 3.2, { over: 2.6, ridge: 0.2, curve: 0.35 }).translate(0, yy + 4, 0));
    yy += 6.4;
  }
  pp.push(paint(new THREE.CylinderGeometry(0.4, 0.8, 9, 8).translate(0, yy + 4.5, 0), '#8c8678'));
  kit.add(at(merge(pp), px, py, pz, 0), null, W(K.flood, py, yy));
  kit.site(px, pz, 42, 26, 0);
}

function otherPalaces(kit) {
  // Changdeokgung and Changgyeonggung
  const [ix, iz] = P(126.9915, 37.5795);
  corridors(kit, ix, iz + 4, 46, 40, 0, { gapS: 20 });
  hall(kit, ix, iz - 8, 0, 28, 15, { double: true, wallH: 5.5, roofH: 7.5, platform: 2 });
  const [dx, dz] = P(126.9908, 37.5768);
  hall(kit, dx, dz, 0, 24, 10, { double: true, wallH: 4.6, roofH: 5.5, base: 1 });
  const [mx, mz] = P(126.995, 37.5788);
  hall(kit, mx, mz, -Math.PI / 2, 18, 12, { wallH: 5, roofH: 6, platform: 1.6 });
  hall(kit, ix + 70, iz - 40, 0, 20, 10, { wallH: 4.2, roofH: 4.8 });
  hall(kit, ix - 40, iz - 70, 0, 22, 10, { wallH: 4.2, roofH: 4.8 });
  // Daeonsil greenhouse
  const [gx, gz] = P(126.9953, 37.5806);
  const gy = kit.y(gx, gz, 22, 8);
  const gh = [paint(box(40, 6, 12).translate(0, 3, 0), '#f4f4f0')];
  gh.push(paint(new THREE.CylinderGeometry(6, 6, 40, 16, 1, false, 0, Math.PI).rotateZ(Math.PI / 2).translate(0, 6, 0), '#f4f4f0'));
  kit.add(at(merge(gh), gx, gy, gz, 0), null, W(K.glass, 2, 1.4));
  kit.site(gx, gz, 22, 8, 0);
  // Jongmyo Jeongjeon: the very long royal shrine
  const [jx, jz] = P(126.9941, 37.575);
  const jy = kit.y(jx, jz, 60, 40);
  kit.add(at(paint(box(118, 1.4, 76), '#b4ad9f').translate(0, 0.7, 30), jx, jy, jz), null, W(K.flood, jy, 2));
  hall(kit, jx, jz, 0, 101, 14, { wallH: 5, roofH: 6.5, base: 1.2, y: jy + 1.2 });
  corridors(kit, jx, jz + 26, 64, 46, 0, { d: 6, wallH: 3, roofH: 2.6, gapS: 20 });
  // Deoksugung
  const [ex, ez] = P(126.9763, 37.5658);
  hall(kit, ex, ez, Math.PI / 2, 18, 9, { wallH: 4.4, roofH: 5.2, base: 0.8 });
  const [hx, hz] = P(126.975, 37.5655);
  hall(kit, hx, hz, 0, 22, 14, { double: true, wallH: 5, roofH: 6.5, platform: 2 });
  const [sx, sz] = P(126.9744, 37.5667);
  const sy = kit.y(sx, sz, 28, 16);
  const sj = [paint(box(54, 17, 30).translate(0, 8.5, 0), '#e4ddcd'), paint(box(56, 1.2, 32).translate(0, 17.6, 0), '#cfc8b8')];
  for (let i = 0; i < 12; i++) sj.push(paint(new THREE.CylinderGeometry(0.8, 0.9, 12, 10).translate(-22 + i * 4, 4 + 6, 17.5), '#efe9dc'));
  sj.push(paint(box(50, 3, 6).translate(0, 1.5, 19), '#cfc8b8'));
  const ped = new THREE.BufferGeometry();
  ped.setAttribute('position', new THREE.Float32BufferAttribute([-26, 18.2, 15, 26, 18.2, 15, 0, 24, 15, 26, 18.2, 15, -26, 18.2, 15, 0, 24, 15, -26, 18.2, -15, 0, 24, 15, -26, 18.2, 15, 26, 18.2, -15, 26, 18.2, 15, 0, 24, 15, -26, 18.2, -15, 26, 18.2, -15, 0, 24, 15], 3));
  ped.computeVertexNormals();
  sj.push(paint(ped, '#d8d1c1'));
  kit.add(at(merge(sj), sx, sy, sz, Math.PI), null, W(K.flood, sy, 25));
  kit.site(sx, sz, 30, 20, 0);
}

function cityGates(kit) {
  const [sx, sz] = P(126.9753, 37.56);
  gate(kit, sx, sz, 0, { Wd: 30, Dp: 12, H: 8.5, arches: [[0, 5.4, 7]], pavW: 19, pavD: 8.5, double: true });
  wall(kit, [[sx - 15, sz], [sx - 40, sz + 2]], 6, 5, '#bfb7a8');
  wall(kit, [[sx + 15, sz], [sx + 40, sz - 2]], 6, 5, '#bfb7a8');
  const [hx, hz] = P(127.0095, 37.5714);
  gate(kit, hx, hz, Math.PI / 2, { Wd: 28, Dp: 12, H: 8, arches: [[0, 5.2, 6.8]], pavW: 18, pavD: 8.5, double: true });
  const arc = [];
  for (let k = 0; k <= 12; k++) {
    const a = -Math.PI / 2 + (k / 12) * Math.PI;
    arc.push([hx + 6 + Math.cos(a) * 28, hz + Math.sin(a) * 28]);
  }
  wall(kit, arc, 6, 4, '#bfb7a8');
  kit.site(hx + 18, hz, 18, 30, 0);
}

// ---------- Modern towers ----------
function namsanTower(kit) {
  const [x, z] = P(126.9882, 37.5512);
  const y0 = kit.y(x, z, 14, 14) - 0.5;
  const lathe = (prof, color, win, M = 32, cap = false) => kit.add(loft(prof.map(([r, y]) => ({ y: y0 + y, pts: circle(r, M, x, z) })), { cap }), color, win);
  lathe([[30, -3], [30, 8], [26, 10], [9, 10]], '#d9d5cc', W(K.flood, y0, 30), 40);
  lathe([[9, 10], [7.4, 20], [5.8, 80], [5.1, 118]], '#ebe9e3', W(K.hue, 0.45));
  lathe([[5.1, 118], [9.5, 121], [14, 124], [15.5, 126.6]], '#d6d4ce', W(K.flood, 118, 40));
  lathe([[15.6, 126.6], [15.6, 127.4]], '#ffffff', W(K.hue, 2.6));
  lathe([[15.5, 127.4], [15.5, 135]], '#3d4b56', W(K.hotel, 3.8, 2.2));
  lathe([[15.5, 135], [13, 137.5], [13, 139]], '#d6d4ce', W(K.flood, 130, 30));
  lathe([[13, 139], [14.5, 140.5], [14.5, 146]], '#3d4b56', W(K.hotel, 3.6, 2.2));
  lathe([[14.6, 146], [14.6, 146.8]], '#ffffff', W(K.hue, 2.2));
  lathe([[14.5, 146.8], [11, 149], [6, 151], [4.5, 154], [3.6, 160], [3.0, 168]], '#e2e0da', W(K.flood, 140, 40));
  let r = 2.7;
  for (let k = 0; k < 8; k++) {
    const yA = 168 + k * 8.5, r2 = r - 0.2;
    lathe([[r, yA], [r2, yA + 8.5]], k % 2 ? '#f2f0ec' : '#c8352b', W(K.flood, 168, 80), 12, k === 7);
    r = r2;
  }
  for (let i = 0; i < 28; i++) {
    const a = (i / 28) * TAU;
    kit.light('L', x + Math.cos(a) * 16.2, y0 + 131, z + Math.sin(a) * 16.2, [2.6, 2.4, 2.2], 2.2);
  }
  kit.beacon(x, y0 + 237, z);
  kit.beacon(x, y0 + 200, z);
  kit.site(x, z, 32, 32, 0);
}

function lotteTower(kit) {
  const [x, z] = P(127.1025, 37.5126);
  const y0 = kit.y(x, z, 36, 36) - 0.5;
  const ROT = -12 * D2R, H = 555, crown = 468, M = 64;
  const half = (y) => 35 - 26 * Math.pow(y / H, 1.6);
  const pw = (y) => 3.6 - 1.5 * (y / H);
  const ring = (y, s = 1) => ({ y: y0 + y, pts: superRing(half(y) * s, half(y) * s, pw(y), M, ROT, x, z) });
  const body = [];
  for (let k = 0; k <= 40; k++) body.push(ring((crown * k) / 40));
  kit.add(loft(body, { cap: false }), '#b8c6ce', W(K.office, 4.2, 1.6));
  const top = [];
  for (let k = 0; k <= 8; k++) top.push(ring(crown + ((H - crown) * k) / 8));
  top.push(ring(H, 0.8));
  top.push({ ...ring(H, 0.8), y: y0 + H - 16 });
  kit.add(loft(top, { cap: true }), '#dde4e8', W(K.glow, 0.9));
  // seam running down the north-west corner
  const pos = [];
  const seam = (y) => {
    const a = 1.25 * Math.PI, e = 2 / pw(y), s = half(y) + 0.35;
    const lx = s * Math.sign(Math.cos(a)) * Math.pow(Math.abs(Math.cos(a)), e), lz = s * Math.sign(Math.sin(a)) * Math.pow(Math.abs(Math.sin(a)), e);
    const [p] = xform([[lx, lz]], ROT, x, z);
    const [t] = xform([[0.707, -0.707]], ROT, 0, 0);
    return [p, t];
  };
  for (let k = 0; k < 40; k++) {
    const ya = 60 + ((H - 60) * k) / 40, yb = 60 + ((H - 60) * (k + 1)) / 40;
    const [pa, ta] = seam(ya), [pb, tb] = seam(yb);
    const w = 1.3;
    const A0 = [pa[0] - ta[0] * w, y0 + ya, pa[1] - ta[1] * w], A1 = [pa[0] + ta[0] * w, y0 + ya, pa[1] + ta[1] * w];
    const B0 = [pb[0] - tb[0] * w, y0 + yb, pb[1] - tb[1] * w], B1 = [pb[0] + tb[0] * w, y0 + yb, pb[1] + tb[1] * w];
    pos.push(...A0, ...B0, ...A1, ...A1, ...B0, ...B1);
  }
  const sg = new THREE.BufferGeometry();
  sg.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  sg.computeVertexNormals();
  kit.add(sg, '#e8f0f6', W(K.glow, 1.6));
  // crown lights
  for (let k = 0; k < 6; k++) {
    const y = crown + 6 + k * 14;
    const pts = superRing(half(y) + 0.6, half(y) + 0.6, pw(y), 28, ROT, x, z);
    for (const [px, pz] of pts) kit.light('L', px, y0 + y, pz, [2.3, 2.5, 3.0], 2.6);
  }
  kit.beacon(x, y0 + H + 1, z);
  kit.beacon(x + 6, y0 + H - 60, z);
  kit.site(x, z, 40, 40, ROT);
  // Lotte World Mall podium
  const pod = (ox, oz, hx, hz, h, color, kind) => {
    const [px, pz] = xform([[ox, oz]], 0, x, z)[0];
    const py = kit.y(px, pz, hx, hz);
    kit.add(prism(xform(chamfer(hx, hz, Math.min(hx, hz) * 0.25), 0, px, pz), py, py + h), color, kind);
    kit.site(px, pz, hx + 2, hz + 2, 0);
  };
  pod(-130, 0, 80, 46, 30, '#cbc6bb', W(K.flood, y0, 40));
  pod(-48, -62, 34, 22, 48, '#8fa4af', W(K.glass, 4.5, 2.2));
  pod(-200, 30, 30, 28, 38, '#d2ccbf', W(K.flood, y0, 40));
  // Lotte World: hotel, store, glass dome, Magic Island castle
  const [lx, lz] = P(127.098, 37.511);
  const ly = kit.y(lx, lz, 90, 70);
  kit.add(prism(xform(rect(36, 13), 0, lx + 70, lz - 55), ly, ly + 142), '#cbbfad', W(K.hotel, 3.3, 2.4));
  kit.add(prism(xform(rect(78, 52), 0, lx - 40, lz - 30), ly, ly + 42), '#d4cdbf', W(K.flood, ly, 45));
  kit.add(at(new THREE.CylinderGeometry(38, 38, 110, 24, 1, false, 0, Math.PI).rotateZ(Math.PI / 2), lx - 40, ly + 30, lz + 55), '#a7c4d6', W(K.glass, 3, 3));
  kit.add(prism(xform(rect(55, 38), 0, lx - 40, lz + 55), ly, ly + 30), '#d9d2c4', W(K.flood, ly, 30));
  kit.site(lx, lz, 120, 100, 0);
  const [mx, mz] = P(127.0993, 37.5101);
  const my = kit.terrain.heightAt(mx, mz) - 1.2;
  const cs = [paint(new THREE.CylinderGeometry(40, 42, 2.4, 28).translate(0, 1.2, 0), '#9f9a8c')];
  const tower = (tx, tz, r, h) => {
    cs.push(paint(new THREE.CylinderGeometry(r, r * 1.05, h, 12).translate(tx, 2.4 + h / 2, tz), '#f3e8ef'));
    cs.push(paint(new THREE.ConeGeometry(r * 1.35, r * 3.2, 12).translate(tx, 2.4 + h + r * 1.6, tz), '#3d6ed6'));
  };
  cs.push(paint(box(22, 12, 16).translate(0, 8.4, 0), '#f3e8ef'));
  tower(0, 0, 4.2, 26);
  for (let k = 0; k < 6; k++) tower(Math.cos(k * 1.05) * 11, Math.sin(k * 1.05) * 8, 2.2, 13 + (k % 3) * 3);
  kit.add(at(merge(cs), mx, my, mz), null, W(K.glow, 0.0));
  for (let k = 0; k < 18; k++) {
    const a = (k / 18) * TAU;
    kit.light('L', mx + Math.cos(a) * 13, my + 14 + (k % 3) * 4, mz + Math.sin(a) * 10, k % 2 ? [3, 1.2, 2.6] : [2, 1.6, 3.2], 2.2);
  }
}

function sixtyThree(kit) {
  const [x, z] = P(126.9403, 37.5197);
  const rot = 30 * D2R, H = 249;
  const y0 = kit.y(x, z, 30, 14, rot);
  const rings = [];
  for (let k = 0; k <= 14; k++) {
    const y = (H * k) / 14;
    const t = Math.max(0, (y - 115) / (H - 115));
    const hx = 29 - 12 * t * t, hz = 12.5 - 1.5 * t;
    rings.push({ y: y0 + y, pts: xform(chamfer(hx, hz, 2.5), rot, x, z) });
  }
  kit.add(loft(rings), '#c9a557', W(K.office, 3.9, 1.8));
  kit.add(prism(xform(rect(8, 6), rot, x, z), y0 + H, y0 + H + 6), '#9f8a5e');
  kit.add(rod([x, y0 + H + 6, z], [x, y0 + H + 22, z], 0.5), '#ddd');
  kit.add(prism(xform(chamfer(48, 34, 10), rot, x + 30, z + 30), y0, y0 + 14), '#d5ccbb', W(K.flood, y0, 14));
  kit.beacon(x, y0 + H + 23, z);
  kit.site(x + 15, z + 15, 60, 45, rot);
  kit.refl.push({ x, y: y0 + 120, z, w: 60, r: 1.4, g: 1.0, b: 0.45 });
}

function yeouidoTowers(kit) {
  const rot = 30 * D2R;
  const [cx, cz] = P(126.9258, 37.5252);
  const tower = (ox, oz, hx, hz, H, color, kind, slope = 0) => {
    const [px, pz] = xform([[ox, oz]], rot, cx, cz)[0];
    const y0 = kit.y(px, pz, hx, hz, rot);
    const base = xform(chamfer(hx, hz, 4), rot, px, pz);
    const topL = chamfer(hx, hz, 4).map(([u, v]) => [u, v, y0 + H + slope * (u / hx)]);
    kit.add(loft([{ y: y0, pts: base }, { y: y0 + H - Math.abs(slope), pts: base }, { y: 0, pts: xform(topL, rot, px, pz) }]), color, kind);
    kit.beacon(px, y0 + H + Math.abs(slope) + 1, pz);
    kit.site(px, pz, hx + 3, hz + 3, rot);
  };
  tower(-80, -40, 30, 22, 270, '#6f8f99', W(K.office, 4, 1.7), 12);
  tower(40, -60, 28, 19, 190, '#7b929c', W(K.hotel, 3.4, 2), 9);
  tower(-120, 55, 25, 19, 148, '#6f8f99', W(K.office, 4, 1.7), 7);
  tower(115, 40, 25, 19, 136, '#6f8f99', W(K.office, 4, 1.7), 7);
  const [mx, mz] = xform([[0, 40]], rot, cx, cz)[0];
  const my = kit.y(mx, mz, 70, 30, rot);
  kit.add(prism(xform(chamfer(70, 30, 12), rot, mx, mz), my, my + 13), '#9fb8c4', W(K.glass, 4.5, 3));
  kit.site(mx, mz, 72, 32, rot);
  // Parc.1 with its red mega-frames
  const [qx, qz] = P(126.9285, 37.5268);
  const parc = (ox, oz, hx, hz, H) => {
    const [px, pz] = xform([[ox, oz]], rot, qx, qz)[0];
    const y0 = kit.y(px, pz, hx, hz, rot);
    kit.add(prism(xform(rect(hx, hz), rot, px, pz), y0, y0 + H), '#4d5d68', W(K.office, 4.2, 1.6));
    for (const [u, v] of rect(hx + 1.2, hz + 1.2)) {
      const [cx2, cz2] = xform([[u, v]], rot, px, pz)[0];
      kit.add(prism(xform(rect(2, 2), rot, cx2, cz2), y0, y0 + H + 6), '#d22c25', W(K.glow, 0.55));
    }
    for (const f of [0.34, 0.67, 1.0]) {
      const yb = y0 + H * f - (f === 1 ? 0 : 3);
      const ringO = xform(rect(hx + 1.6, hz + 1.6), rot, px, pz), ringI = xform(rect(hx + 0.4, hz + 0.4), rot, px, pz);
      kit.add(loft([{ y: yb, pts: ringI }, { y: yb, pts: ringO }, { y: yb + 4, pts: ringO }, { y: yb + 4, pts: ringI }], { cap: false }), '#d22c25', W(K.glow, 0.55));
    }
    kit.beacon(px, y0 + H + 7, pz);
    kit.site(px, pz, hx + 4, hz + 4, rot);
  };
  parc(-60, 0, 27, 21, 333);
  parc(70, 10, 25, 19, 256);
  const [hx2, hz2] = xform([[5, 85]], rot, qx, qz)[0];
  const hy = kit.y(hx2, hz2, 21, 14, rot);
  kit.add(prism(xform(chamfer(21, 14, 3), rot, hx2, hz2), hy, hy + 180), '#7d8c95', W(K.hotel, 3.4, 2.1));
  kit.beacon(hx2, hy + 181, hz2);
  kit.site(hx2, hz2, 23, 16, rot);
  const [dx, dz] = xform([[0, -75]], rot, qx, qz)[0];
  const dy = kit.y(dx, dz, 65, 28, rot);
  kit.add(prism(xform(chamfer(65, 28, 8), rot, dx, dz), dy, dy + 32), '#d6d0c4', W(K.flood, dy, 32));
  kit.site(dx, dz, 67, 30, rot);
}

function assembly(kit) {
  const [x, z] = P(126.914, 37.5319);
  const rot = 30 * D2R;
  const y0 = kit.y(x, z, 75, 55, rot);
  const g = [
    paint(box(156, 4, 112).translate(0, 2, 0), '#cfcabe'),
    paint(box(122, 25, 82).translate(0, 4 + 12.5, 0), '#dedad1'),
    paint(box(132, 2, 92).translate(0, 4 + 25 + 1, 0), '#d2cdc2'),
    paint(new THREE.CylinderGeometry(30, 31, 7, 40).translate(0, 31 + 3.5, 0), '#d9d4c9'),
    paint(new THREE.SphereGeometry(33, 40, 14, 0, TAU, 0, Math.PI / 2).scale(1, 0.62, 1).translate(0, 38, 0), '#7c978b'),
    paint(new THREE.CylinderGeometry(1.5, 1.5, 3, 10).translate(0, 38 + 20.5 + 1.5, 0), '#7c978b'),
  ];
  for (let i = 0; i < 12; i++) for (const s of [-1, 1]) g.push(paint(new THREE.CylinderGeometry(1.4, 1.6, 25, 12).translate(-55 + i * 10, 4 + 12.5, s * 45), '#ece8df'));
  for (let j = 0; j < 8; j++) for (const s of [-1, 1]) g.push(paint(new THREE.CylinderGeometry(1.4, 1.6, 25, 12).translate(s * 65, 4 + 12.5, -35 + j * 10), '#ece8df'));
  kit.add(at(merge(g), x, y0, z, rot), null, W(K.flood, y0, 60));
  kit.site(x, z, 80, 58, rot);
}

function coexArea(kit) {
  const rot = -21 * D2R;
  const tw = (lon, lat, hx, hz, H, color, kind, crown = 0) => {
    const [x, z] = P(lon, lat);
    const y0 = kit.y(x, z, hx, hz, rot);
    const ch = Math.min(hx, hz) * 0.25;
    const rings = [{ y: y0, pts: xform(chamfer(hx, hz, ch), rot, x, z) }, { y: y0 + H, pts: xform(chamfer(hx, hz, ch), rot, x, z) }];
    if (crown) rings.push({ y: y0 + H + crown, pts: xform(chamfer(hx * 0.35, hz * 0.35, ch * 0.35), rot, x, z) });
    kit.add(loft(rings), color, kind);
    kit.beacon(x, y0 + H + crown + 1, z);
    kit.site(x, z, hx + 3, hz + 3, rot);
  };
  tw(127.0567, 37.5102, 27, 27, 212, '#6f8696', W(K.office, 4, 1.6), 18);
  tw(127.059, 37.5096, 22, 22, 160, '#7d93a1', W(K.office, 4, 1.6), 8);
  tw(127.0582, 37.5132, 36, 15, 128, '#a2a9ad', W(K.hotel, 3.3, 2.2));
  tw(127.0548, 37.5099, 30, 15, 115, '#90a0aa', W(K.hotel, 3.3, 2.2));
  const [cx, cz] = P(127.0603, 37.5118);
  const cy = kit.y(cx, cz, 130, 75, rot);
  kit.add(prism(xform(chamfer(130, 75, 20), rot, cx, cz), cy, cy + 24), '#c5ccd1', W(K.glass, 6, 4));
  kit.site(cx, cz, 132, 78, rot);
  // Bongeunsa temple and the Maitreya statue
  const [bx, bz] = P(127.0577, 37.515);
  hall(kit, bx, bz, rot, 24, 15, { wallH: 5.5, roofH: 7, platform: 1.5 });
  hall(kit, bx - 20, bz + 55, rot, 20, 9, { wallH: 4, roofH: 5, double: true });
  hall(kit, bx + 45, bz - 15, rot, 16, 9, { wallH: 4, roofH: 4.6 });
  const [mx, mz] = P(127.057, 37.5158);
  const my = kit.y(mx, mz, 6, 6);
  const st = [
    paint(box(10, 3, 10).translate(0, 1.5, 0), '#d8d2c6'),
    paint(new THREE.CylinderGeometry(2.4, 3.6, 16, 14).translate(0, 3 + 8, 0), '#e6e1d7'),
    paint(new THREE.SphereGeometry(2.2, 14, 10).translate(0, 3 + 16 + 2, 0), '#e6e1d7'),
    paint(new THREE.CylinderGeometry(1.1, 1.3, 2.2, 10).translate(0, 3 + 16 + 4.6, 0), '#d6d0c3'),
  ];
  kit.add(at(merge(st), mx, my, mz), null, W(K.flood, my, 26));
  kit.site(mx, mz, 7, 7);
}

function cityHall(kit) {
  const [ox, oz] = P(126.9783, 37.5662);
  const oy = kit.y(ox, oz, 30, 12);
  const old = [
    paint(box(58, 20, 22).translate(0, 10, 0), '#cdbfa5'),
    paint(box(60, 1.2, 24).translate(0, 20.6, 0), '#b8aa91'),
    paint(box(12, 12, 12).translate(0, 26, -2), '#cdbfa5'),
    paint(new THREE.CylinderGeometry(4.2, 5.2, 5, 4).rotateY(Math.PI / 4).translate(0, 34.5, -2), '#7c8d84'),
  ];
  kit.add(at(merge(old), ox, oy, oz), null, W(K.flood, oy, 35));
  kit.site(ox, oz, 31, 13, 0);
  // new City Hall: glass wave rising behind the old building and leaning over it
  const [nx, nz] = P(126.9784, 37.5670);
  const ny = kit.y(nx, nz, 55, 40);
  const prof = [[-40, 0], [-40, 50], [-10, 57], [15, 55], [30, 47], [35, 42], [27, 37], [15, 26], [8, 12], [6, 0]];
  const shape = new THREE.Shape(prof.map(([zz, yy]) => new THREE.Vector2(-zz, yy)));
  const g = new THREE.ExtrudeGeometry(shape, { depth: 110, bevelEnabled: false, curveSegments: 4 });
  g.rotateY(Math.PI / 2).translate(-55, 0, 0);
  kit.add(at(g, nx, ny, nz), '#a9c3cf', W(K.office, 4.2, 1.8));
  kit.site(nx, nz, 58, 42, 0);
}

function seoulStation(kit) {
  const [x, z] = P(126.9719, 37.5557);
  const y = kit.y(x, z, 40, 10, Math.PI / 2);
  const g = [paint(box(76, 15, 15).translate(0, 7.5, 0), '#9a4b39')];
  for (const h of [5, 10.5, 15]) g.push(paint(box(76.4, 0.7, 15.4).translate(0, h, 0), '#e8e1d3'));
  g.push(paint(new THREE.CylinderGeometry(7, 7.5, 5, 24).translate(0, 17.5, 0), '#9a4b39'));
  g.push(paint(new THREE.SphereGeometry(8, 24, 10, 0, TAU, 0, Math.PI / 2).translate(0, 20, 0), '#5d8f7d'));
  for (const s of [-1, 1]) {
    g.push(paint(box(9, 18, 10).translate(s * 31, 9, 0), '#9a4b39'));
    g.push(paint(new THREE.SphereGeometry(3.4, 14, 8, 0, TAU, 0, Math.PI / 2).translate(s * 31, 18, 0), '#5d8f7d'));
  }
  kit.add(at(merge(g), x, y, z, Math.PI / 2), null, W(K.flood, y, 28));
  kit.site(x, z, 40, 10, Math.PI / 2);
  const [nx, nz] = P(126.9702, 37.5544);
  const ny = kit.y(nx, nz, 80, 38);
  kit.add(prism(xform(chamfer(80, 36, 8), 0, nx, nz), ny, ny + 26), '#8fb0c2', W(K.glass, 4.5, 3));
  kit.add(prism(xform(rect(84, 40), 0, nx, nz), ny + 26, ny + 28), '#d0d4d6');
  kit.site(nx, nz, 84, 40, 0);
  // Seoul Square with its LED media facade on the west face
  const [qx, qz] = P(126.9737, 37.5557);
  const qy = kit.y(qx, qz, 50, 22, Math.PI / 2);
  kit.add(prism(xform(rect(50, 22), Math.PI / 2, qx, qz), qy, qy + 82), '#8a7f72', W(K.office, 3.6, 1.8));
  kit.add(at(box(96, 74, 0.6).translate(0, 37 + 6, 0), qx - 22.5, qy, qz, Math.PI / 2), '#2d3034', W(K.media, 3, 3));
  kit.site(qx, qz, 52, 24, Math.PI / 2);
}

function ddp(kit) {
  const [x, z] = P(127.0094, 37.5669);
  const y0 = kit.y(x, z, 140, 60, 0);
  const H = 30, rings = [];
  for (let k = 0; k <= 12; k++) {
    const t = k / 12, y = H * Math.sin((t * Math.PI) / 2);
    const s = Math.cos((t * Math.PI) / 2) * 0.35 + 0.65 * Math.sqrt(1 - t * t);
    const pts = superRing(142 * s, 60 * s, 2.6, 80, -8 * D2R, x, z).map(([px, pz], i) => {
      const a = (i / 80) * TAU;
      const wob = 1 + 0.1 * Math.sin(2 * a + 0.8) + 0.06 * Math.sin(3 * a);
      return [x + (px - x) * wob, z + (pz - z) * wob];
    });
    rings.push({ y: y0 + y * (1 - 0.12 * Math.sin(k)), pts });
  }
  kit.add(loft(rings), '#bfc4c9', W(K.glow, 0.16));
  const base = rings[0].pts;
  for (let i = 0; i < base.length; i += 2) kit.light('L', base[i][0], y0 + 2, base[i][1], [2.4, 2.6, 3.2], 1.6);
  kit.site(x, z, 150, 70, -8 * D2R);
}

function cathedral(kit) {
  const [x, z] = P(126.987, 37.5634);
  const rot = Math.PI / 2;
  const y = kit.y(x, z, 36, 10, rot);
  const nave = [paint(box(66, 17, 18).translate(0, 8.5, 0), '#8c4a39')];
  const roof = new THREE.CylinderGeometry(10.4, 10.4, 66, 3, 1).rotateZ(Math.PI / 2).rotateX(-Math.PI / 2).scale(1, 0.62, 1);
  nave.push(paint(roof.translate(0, 17 + 3.2, 0), '#4a4a4e'));
  nave.push(paint(box(11, 30, 11).translate(-36, 15, 0), '#8c4a39'));
  nave.push(paint(new THREE.ConeGeometry(7.4, 18, 4).rotateY(Math.PI / 4).translate(-36, 39, 0), '#4a5a5c'));
  kit.add(at(merge(nave), x, y, z, rot), null, W(K.flood, y, 48));
  kit.site(x, z, 44, 12, rot);
}

function squareStatues(kit) {
  const [x, z1] = P(126.9767, 37.571);
  const y1 = kit.y(x, z1, 4, 4);
  const yi = [
    paint(box(7, 10, 7).translate(0, 5, 0), '#d8d3c8'),
    paint(new THREE.CylinderGeometry(1.1, 1.6, 4.5, 10).translate(0, 12.2, 0), '#3e4a44'),
    paint(new THREE.SphereGeometry(0.75, 10, 8).translate(0, 15, 0), '#3e4a44'),
    paint(box(0.2, 4, 0.3).translate(1.2, 12.4, 0), '#3e4a44'),
  ];
  kit.add(at(merge(yi), x, y1, z1), null, W(K.flood, y1, 16));
  const [, z2] = P(126.9767, 37.5725);
  const y2 = kit.y(x, z2, 6, 5);
  const sj = [
    paint(box(11, 4, 9).translate(0, 2, 0), '#d8d3c8'),
    paint(box(5, 4.5, 4).translate(0, 6.2, 0), '#c9a34a'),
    paint(new THREE.SphereGeometry(1.1, 12, 8).translate(0, 9.4, 0), '#c9a34a'),
  ];
  kit.add(at(merge(sj), x, y2, z2), '#c9a34a', W(K.flood, y2, 10));
  // Cheonggyecheon 'Spring' sculpture
  const [sx, sz] = P(126.9787, 37.5692);
  const sy = kit.y(sx, sz, 4, 4);
  const pts = [];
  for (let k = 0; k <= 60; k++) {
    const t = k / 60, a = t * TAU * 3, r = 5 * (1 - t) + 0.4;
    pts.push(new THREE.Vector3(Math.cos(a) * r, t * 20, Math.sin(a) * r));
  }
  kit.add(at(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 90, 0.55, 6), sx, sy, sz), '#2f6fd0', W(K.glow, 0.6));
  kit.add(at(new THREE.ConeGeometry(4.6, 18, 18, 1, true).translate(0, 9, 0), sx, sy, sz), '#d23c3c', W(K.glow, 0.5));
}

function stadium(kit, lon, lat, rot, { rx, rz, H, roofH = 0, roofIn = 0.66, masts = 0, wallCol = '#cdd1d5', seat = '#5a6d8c', roofCol = '#eef1f2', field = 'soccer', towers = 0 }) {
  const [x, z] = P(lon, lat);
  const y0 = kit.y(x, z, rx, rz, rot);
  const M = 72;
  const E = (a, b, y) => ({ y: y0 + y, pts: ellipse(a, b, M, rot, x, z) });
  kit.add(loft([E(rx + 4, rz + 4, -1), E(rx, rz, H), E(rx - 7, rz - 7, H)], { cap: false }), wallCol, W(K.flood, y0, H));
  kit.add(loft([E(rx - 7, rz - 7, H), E(rx * 0.56, rz * 0.5, 2)], { cap: true }), seat, W(K.stadium, 0.12));
  if (field === 'soccer') {
    const pitch = merge([paint(box(108, 0.4, 70).translate(0, 0.2, 0), '#3f8f3c')].concat([0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => paint(box(6, 0.42, 70).translate(-48 + i * 12, 0.21, 0), '#4a9b45'))));
    kit.add(at(pitch, x, y0 + 2.2, z, rot), null, W(K.stadium, 0.5));
  } else if (field === 'track') {
    kit.add(at(paint(new THREE.CylinderGeometry(1, 1, 0.4, 48).scale(rx * 0.5, 1, rz * 0.46), '#b0533c'), x, y0 + 2.2, z, rot), null, W(K.stadium, 0.4));
    kit.add(at(paint(box(100, 0.5, 64), '#3f8f3c'), x, y0 + 2.3, z, rot), null, W(K.stadium, 0.5));
  } else {
    kit.add(at(paint(new THREE.CylinderGeometry(rx * 0.55, rx * 0.55, 0.4, 40), '#3f8f3c'), x, y0 + 2.2, z, rot), null, W(K.stadium, 0.5));
    kit.add(at(paint(box(34, 0.42, 34).rotateY(Math.PI / 4), '#b9784a'), x - rx * 0.2, y0 + 2.25, z + rz * 0.2, rot), null, W(K.stadium, 0.4));
  }
  if (roofH) {
    const ro = loft([E(rx + 3, rz + 3, H + roofH), E(rx * roofIn, rz * roofIn, H + roofH - 5)], { cap: false });
    kit.add(ro, roofCol, W(K.stadium, 0.25));
    const inner = ellipse(rx * roofIn, rz * roofIn, 40, rot, x, z);
    for (const [px, pz] of inner) kit.light('F', px, y0 + H + roofH - 6, pz, [3.2, 3.2, 3.0], 7);
  }
  if (masts) {
    const top = ellipse(rx + 8, rz + 8, masts, rot, x, z);
    const inner = ellipse(rx * roofIn, rz * roofIn, masts, rot, x, z);
    top.forEach(([px, pz], i) => {
      kit.add(rod([px, y0, pz], [px, y0 + H + roofH + 30, pz], 1.1, 6), '#e7e9ea', W(K.flood, y0, 80));
      kit.add(rod([px, y0 + H + roofH + 28, pz], [inner[i][0], y0 + H + roofH - 5, inner[i][1]], 0.25, 3), '#d0d4d6');
      kit.beacon(px, y0 + H + roofH + 31, pz);
    });
  }
  if (towers) {
    const pts = ellipse(rx + 6, rz + 6, towers, rot, x, z);
    for (const [px, pz] of pts) {
      kit.add(rod([px, y0, pz], [px, y0 + 52, pz], 1, 6), '#c9cdd0');
      kit.add(at(box(12, 6, 1.5), px, y0 + 52, pz, Math.atan2(pz - z, px - x) + Math.PI / 2), '#e8eaeb', W(K.stadium, 1.2));
      for (let k = 0; k < 6; k++) kit.light('F', px + (k - 2.5) * 1.8 * Math.cos(Math.atan2(pz - z, px - x) + Math.PI / 2), y0 + 52 + (k % 2) * 2, pz + (k - 2.5) * 1.8 * Math.sin(Math.atan2(pz - z, px - x) + Math.PI / 2), [3.4, 3.4, 3.2], 9);
    }
  }
  kit.site(x, z, rx + 10, rz + 10, rot);
}

function peaceGate(kit) {
  const [x, z] = P(127.1149, 37.5199);
  const y = kit.y(x, z, 40, 20);
  const g = [];
  for (const s of [-1, 1]) for (const t of [-1, 1]) g.push(paint(box(3, 18, 3).translate(s * 22, 9, t * 10), '#cfc9bd'));
  g.push(koreanRoof(62, 30, 9, { over: 4, curve: 0.55, ridge: 0.85, sag: 0.18 }).translate(0, 18, 0));
  g.push(paint(box(66, 1.2, 34).translate(0, 18, 0), '#b2412f'));
  kit.add(at(merge(g), x, y, z, 20 * D2R), null, W(K.flood, y, 30));
  kit.site(x, z, 36, 20, 20 * D2R);
}

// ---------- Bridge features ----------
function deckRun(br) {
  const pts = br.road.prof.pts.slice(br.i0, Math.min(br.i1 + 1, br.road.prof.pts.length));
  const s = [0];
  for (let i = 1; i < pts.length; i++) s.push(s[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][2] - pts[i - 1][2]));
  const L = s[s.length - 1];
  const at2 = (f) => {
    const d = Math.min(L, Math.max(0, f * L));
    let i = 1;
    while (i < s.length - 1 && s[i] < d) i++;
    const a = pts[i - 1], b = pts[i], t = (d - s[i - 1]) / (s[i] - s[i - 1] || 1);
    const tx = b[0] - a[0], tz = b[2] - a[2], tl = Math.hypot(tx, tz) || 1;
    return { p: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t], t: [tx / tl, tz / tl], n: rightNormal(tx / tl, tz / tl) };
  };
  return { L, at: at2, W: br.road.width };
}

function arches(kit, br, spans, h, color, { r = 0.9, lit = [2.6, 2.6, 2.6] } = {}) {
  const run = deckRun(br);
  for (const [f0, f1] of spans) {
    for (const side of [-1, 1]) {
      const pts = [], hang = [];
      for (let k = 0; k <= 30; k++) {
        const t = k / 30, q = run.at(f0 + (f1 - f0) * t);
        const off = side * (run.W / 2 + 0.6);
        const p = [q.p[0] + q.n[0] * off, q.p[1] + 1 + h * Math.sin(Math.PI * t), q.p[2] + q.n[1] * off];
        pts.push(new THREE.Vector3(...p));
        if (k % 2 === 0 && k > 0 && k < 30) hang.push([p, q.p[1] + 0.8]);
        if (k % 3 === 0) {
          kit.light('L', p[0], p[1] + r + 0.4, p[2], lit, 2.4);
          if (k % 6 === 0) kit.refl.push({ x: p[0], y: p[1], z: p[2], w: 10, r: lit[0] * 0.5, g: lit[1] * 0.5, b: lit[2] * 0.5 });
        }
      }
      kit.add(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 40, r, 6), color, W(K.flood, pts[0].y - 2, h * 1.5));
      for (const [p, yb] of hang) kit.add(rod([p[0], yb, p[2]], p, 0.16, 3), color);
    }
  }
}

function truss(kit, br, f0, f1, h, color) {
  const run = deckRun(br);
  const len = (f1 - f0) * run.L, n = Math.max(4, Math.round(len / 14));
  for (const side of [-1, 1]) {
    const node = (k, up) => {
      const q = run.at(f0 + ((f1 - f0) * k) / n);
      const off = side * (run.W / 2 + 0.5);
      return [q.p[0] + q.n[0] * off, q.p[1] + 0.8 + (up ? h : 0), q.p[2] + q.n[1] * off];
    };
    const topPts = [];
    for (let k = 0; k <= n; k++) topPts.push(new THREE.Vector3(...node(k, 1)));
    kit.add(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(topPts), n * 2, 0.6, 4), color, W(K.flood, topPts[0].y - h, h * 2));
    for (let k = 0; k < n; k++) {
      kit.add(rod(node(k, 0), node(k, 1), 0.35, 4), color);
      kit.add(rod(k % 2 ? node(k, 1) : node(k, 0), k % 2 ? node(k + 1, 0) : node(k + 1, 1), 0.35, 4), color);
      if (k % 2 === 0) kit.light('L', ...node(k, 1), [2.4, 2.8, 3.2], 2);
    }
  }
}

function olympicPylon(kit, br) {
  const run = deckRun(br);
  const q = run.at(0.5);
  const [x, y, z] = q.p;
  const top = [x, y + 88, z];
  for (const a of [-1, 1]) for (const b of [-1, 1]) kit.add(rod([x + q.t[0] * a * 9 + q.n[0] * b * 2, y, z + q.t[1] * a * 9 + q.n[1] * b * 2], [x, y + 80, z], 1.4, 6), '#e6e8ea', W(K.flood, y, 90));
  kit.add(at(new THREE.ConeGeometry(2.6, 12, 12).rotateX(Math.PI), x, y + 86, z), '#d8b24a', W(K.glow, 1.8));
  for (const dir of [-1, 1]) {
    for (let k = 1; k <= 10; k++) {
      const f = 0.5 + dir * k * 0.028;
      const d = run.at(f);
      for (const side of [-1, 1]) kit.add(rod([top[0], y + 60 + k * 2, top[2]], [d.p[0] + d.n[0] * side * (run.W / 2 - 0.5), d.p[1] + 1, d.p[2] + d.n[1] * side * (run.W / 2 - 0.5)], 0.18, 3), '#dfe3e6');
    }
  }
  for (let k = 0; k < 8; k++) kit.light('L', x, y + 10 + k * 10, z, [3, 2.4, 1.4], 4);
  kit.beacon(x, y + 93, z);
  kit.refl.push({ x, y: y + 60, z, w: 18, r: 1.5, g: 1.2, b: 0.6 });
}

// Low Jamsu bridge under Banpo and the Sebitseom floating islands.
function banpo(kit, br, river, water) {
  const run = deckRun(br);
  const n = Math.max(10, Math.round(run.L / 20));
  for (let k = 0; k < n; k++) {
    const a = run.at(k / n), b = run.at((k + 1) / n);
    const mx = (a.p[0] + b.p[0]) / 2, mz = (a.p[2] + b.p[2]) / 2, len = Math.hypot(b.p[0] - a.p[0], b.p[2] - a.p[2]);
    const ang = Math.atan2(b.p[2] - a.p[2], b.p[0] - a.p[0]);
    const wet = water.sample(mx, mz) < 0;
    const y = wet ? WATER + 6 : Math.max(WATER + 6, kit.terrain.heightAt(mx, mz) + 0.3);
    kit.add(at(box(len + 0.3, 1.4, 18), mx, y, mz, ang), '#b5b1a8');
    if (wet && k % 2 === 0) kit.add(at(box(2.4, 7, 12).translate(0, -3.5, 0), mx, y, mz, ang), '#a9a59c');
  }
  // Sebitseom: three islands just downstream of the south end
  const end = run.at(0).p[2] > run.at(1).p[2] ? run.at(0) : run.at(1);
  const flow = [-1, 0];
  const cols = [['#efe9f5', 1.0], ['#e8f3ec', 0.9], ['#f4ece0', 0.9]];
  const sizes = [[58, 13, 30], [40, 10, 22], [30, 9, 18]];
  for (let i = 0; i < 3; i++) {
    let x = end.p[0] + flow[0] * (130 + i * 110), z = end.p[2] - 40;
    for (let k = 0; k < 30 && water.sample(x, z) > -35; k++) z -= 10;
    const [sx, sy, sz] = sizes[i];
    const g = new THREE.SphereGeometry(1, 24, 12, 0, TAU, 0, Math.PI / 2).scale(sx, sy, sz);
    kit.add(at(g, x, WATER + 0.6, z, -0.2), cols[i][0], W(K.hue, cols[i][1]));
    kit.add(at(box(sx * 1.9, 1.2, sz * 1.9), x, WATER + 0.6, z, -0.2), '#9aa0a5');
    for (let k = 0; k < 10; k++) {
      const a = (k / 10) * TAU;
      kit.light('L', x + Math.cos(a) * sx * 0.95, WATER + 1.5, z + Math.sin(a) * sz * 0.95, [1.2 + i, 2.6 - i * 0.5, 3.2], 2.6);
    }
    kit.refl.push({ x, y: WATER + 6, z, w: sx * 1.4, r: 1.3, g: 0.7 + i * 0.3, b: 1.6 });
  }
  return run;
}

function seoullo(kit) {
  const pts = [[126.966, 37.556], [126.9688, 37.5566], [126.9712, 37.557], [126.9733, 37.5574], [126.9752, 37.5583]].map((q) => P(...q));
  const path = [];
  for (let i = 1; i < pts.length; i++) {
    const [ax, az] = pts[i - 1], [bx, bz] = pts[i];
    const L = Math.hypot(bx - ax, bz - az), n = Math.max(1, Math.round(L / 15));
    for (let k = 0; k < n; k++) {
      const f0 = k / n, f1 = (k + 1) / n;
      const x0 = ax + (bx - ax) * f0, z0 = az + (bz - az) * f0, x1 = ax + (bx - ax) * f1, z1 = az + (bz - az) * f1;
      const mx = (x0 + x1) / 2, mz = (z0 + z1) / 2;
      const g = kit.terrain.heightAt(mx, mz);
      const y = g + 17;
      const ang = Math.atan2(z1 - z0, x1 - x0);
      kit.add(at(box(L / n + 0.2, 1.6, 10), mx, y, mz, ang), '#c9c5bc');
      kit.add(at(box(L / n + 0.2, 1.2, 0.3).translate(0, 1.4, 4.9), mx, y, mz, ang), '#9fb8c8', W(K.glass, 1, 1));
      kit.add(at(box(L / n + 0.2, 1.2, 0.3).translate(0, 1.4, -4.9), mx, y, mz, ang), '#9fb8c8', W(K.glass, 1, 1));
      if (k % 3 === 0) kit.add(at(box(2.2, y - g, 2.2).translate(0, -(y - g) / 2, 0), mx, y, mz, ang), '#b9b5ac');
      if (k % 2 === 0) kit.add(at(new THREE.CylinderGeometry(1.3, 1.3, 1, 10).translate(0, 1.3, 0), mx, y, mz), '#d8d4cc');
      const [nx, nz] = rightNormal(Math.cos(ang), Math.sin(ang));
      for (const s of [-1, 1]) kit.light('L', mx + nx * s * 4.6, y + 1.1, mz + nz * s * 4.6, [0.5, 1.4, 3.4], 1.6);
      path.push([mx, y + 0.8, mz]);
    }
  }
  return path;
}

// ---------- entry point ----------
export function buildLandmarks({ terrain, water, river, bridges, U }) {
  const kit = new Kit(terrain);
  namsanTower(kit);
  lotteTower(kit);
  sixtyThree(kit);
  yeouidoTowers(kit);
  assembly(kit);
  coexArea(kit);
  cityHall(kit);
  seoulStation(kit);
  ddp(kit);
  cathedral(kit);
  squareStatues(kit);
  gyeongbokgung(kit);
  otherPalaces(kit);
  cityGates(kit);
  peaceGate(kit);
  stadium(kit, 126.8972, 37.5683, -10 * D2R, { rx: 118, rz: 98, H: 30, roofH: 16, roofIn: 0.64, masts: 16 });
  stadium(kit, 127.0733, 37.5158, 0, { rx: 140, rz: 108, H: 34, roofH: 9, roofIn: 0.74, field: 'track', wallCol: '#dcdcd6', roofCol: '#f4f4f0' });
  stadium(kit, 127.0719, 37.5124, 0, { rx: 106, rz: 100, H: 22, field: 'baseball', towers: 6, seat: '#3f6aa8' });
  const skywalk = seoullo(kit);

  // bridge features by road name; use the longest main-river run of each road
  const byName = {};
  for (const b of bridges) if (!byName[b.name] || b.len > byName[b.name].len) byName[b.name] = b;
  let banpoRun = null;
  if (byName['세종대로·한강대로']) arches(kit, byName['세종대로·한강대로'], [[0.08, 0.24], [0.24, 0.4], [0.4, 0.56], [0.56, 0.72]], 13, '#e7e6e1', { lit: [3, 2.5, 1.6] });
  if (byName['서강대교']) arches(kit, byName['서강대교'], [[0.36, 0.64]], 36, '#f0f0ec', { r: 1.5, lit: [3.2, 1.2, 1.0] });
  if (byName['동작대로·동작대교']) arches(kit, byName['동작대로·동작대교'], [[0.3, 0.5], [0.5, 0.7]], 20, '#d2dde6', { r: 1.1, lit: [1.2, 2.0, 3.2] });
  if (byName['성산대교·서부간선']) arches(kit, byName['성산대교·서부간선'], [[0.1, 0.3], [0.3, 0.5], [0.5, 0.7], [0.7, 0.9]], 9, '#b7c2ca', { r: 0.8, lit: [3.2, 2.0, 0.6] });
  if (byName['성수대교·언주로']) truss(kit, byName['성수대교·언주로'], 0.14, 0.86, 9, '#6f8ea8');
  if (byName['올림픽대교']) olympicPylon(kit, byName['올림픽대교']);
  if (byName['반포대로·반포대교']) banpoRun = banpo(kit, byName['반포대로·반포대교'], river, water);
  // reflections of every bridge's deck lights
  for (const b of Object.values(byName)) {
    const run = deckRun(b);
    const col = BRIDGE_LIGHTS[b.name] || [2.6, 2.4, 2.0];
    const n = Math.max(2, Math.floor(run.L / 45));
    for (let k = 1; k < n; k++) {
      const q = run.at(k / n);
      for (const s of [-1, 1]) kit.refl.push({ x: q.p[0] + q.n[0] * s * (run.W / 2), y: q.p[1], z: q.p[2] + q.n[1] * s * (run.W / 2), w: 7, r: col[0] * 0.45, g: col[1] * 0.45, b: col[2] * 0.45 });
    }
  }

  const geo = mergeGeometries(kit.geos, false);
  kit.geos.length = 0;
  const mesh = new THREE.Mesh(geo, landmarkMaterial(U));
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.name = 'landmarks';
  const group = new THREE.Group();
  group.add(mesh);
  const cloud = (S, mat) => pointCloud(new Float32Array(S.P), new Float32Array(S.C), new Float32Array(S.S), new Float32Array(S.B), mat);
  group.add(cloud(kit.L, lightPoints(U, { minPx: 1.4, maxPx: 26 })));
  group.add(cloud(kit.A, lightPoints(U, { gain: 'uBeacon', minPx: 2.2, maxPx: 14, blinkRate: 0.55 })));
  group.add(cloud(kit.F, lightPoints(U, { gain: 'uStadium', minPx: 1.8, maxPx: 40 })));
  return { group, sites: kit.sites, refl: kit.refl, skywalk, banpo: banpoRun };
}
