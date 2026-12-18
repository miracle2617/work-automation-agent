// Terrain: river geometry, water raster and distance field, heights, ground painting, mesh.
import * as THREE from 'three';
import { BOUNDS, SIZE, P, HAN, TRIBS, ISLANDS, LAKES, MOUNTAINS, OPEN, ROADS, WATER } from './geo.js';
import { catmull, offsetLine, resample, fbm, smooth, clamp, lerp } from './util.js';

const X0 = BOUNDS.x0, Z0 = BOUNDS.z0;

// ---------- River ----------
export function buildRiver() {
  const pts = HAN.map(([lon, lat, w]) => [...P(lon, lat), w]);
  const center = catmull(pts, 40);
  const north = offsetLine(center, (i, p) => -p[2] / 2);
  const south = offsetLine(center, (i, p) => p[2] / 2);
  const northPark = resample(offsetLine(center, (i, p) => -(p[2] / 2 + 44)), 30);
  const southPark = resample(offsetLine(center, (i, p) => p[2] / 2 + 44), 30);
  const tribs = TRIBS.map((t) => ({ ...t, line: catmull(t.pts.map((q) => P(...q)), 30) }));
  const lakes = LAKES.map((l) => (l.kind === 'line'
    ? { ...l, line: catmull(l.pts.map((q) => P(...q)), 20) }
    : { ...l, c: P(...l.c) }));
  return { center, north, south, northPark, southPark, tribs, lakes };
}

// Ellipse / rect helpers on a 2D canvas in world metres.
function shape(ctx, kind, x, z, hx, hz, rotDeg) {
  ctx.beginPath();
  if (kind === 'ell') {
    ctx.ellipse(x, z, hx, hz, (rotDeg * Math.PI) / 180, 0, Math.PI * 2);
  } else {
    const r = (rotDeg * Math.PI) / 180, c = Math.cos(r), s = Math.sin(r);
    const corners = [[-hx, -hz], [hx, -hz], [hx, hz], [-hx, hz]];
    corners.forEach(([u, v], i) => {
      const px = x + u * c - v * s, pz = z + u * s + v * c;
      i ? ctx.lineTo(px, pz) : ctx.moveTo(px, pz);
    });
    ctx.closePath();
  }
}

function worldCanvas(n) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = n;
  const ctx = cv.getContext('2d', { willReadFrequently: false });
  ctx.setTransform(n / SIZE, 0, 0, n / SIZE, (-X0 * n) / SIZE, (-Z0 * n) / SIZE);
  return { cv, ctx, n };
}

function line(ctx, pts) {
  ctx.beginPath();
  pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
}

// River polygon (north bank forward, south bank back).
function riverPath(ctx, river) {
  ctx.beginPath();
  river.north.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
  for (let i = river.south.length - 1; i >= 0; i--) ctx.lineTo(river.south[i][0], river.south[i][1]);
  ctx.closePath();
}

export function drawRiverWater(ctx, river, style, islandStyle) {
  ctx.fillStyle = style;
  riverPath(ctx, river);
  ctx.fill();
  ctx.strokeStyle = style;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  for (const t of river.tribs) {
    ctx.lineWidth = t.w;
    line(ctx, t.line);
    ctx.stroke();
  }
  if (islandStyle) {
    ctx.fillStyle = islandStyle;
    for (const [lon, lat, hx, hz, rot] of ISLANDS) {
      const [x, z] = P(lon, lat);
      shape(ctx, 'ell', x, z, hx, hz, rot);
      ctx.fill();
    }
  }
}

function drawLakes(ctx, river, style, grow = 0) {
  ctx.fillStyle = style;
  ctx.strokeStyle = style;
  ctx.lineCap = 'round';
  for (const l of river.lakes) {
    if (l.kind === 'line') {
      ctx.lineWidth = l.w + grow * 2;
      line(ctx, l.line);
      ctx.stroke();
    } else {
      shape(ctx, 'ell', l.c[0], l.c[1], l.rx + grow, l.rz + grow, l.rot);
      ctx.fill();
    }
  }
}

// ---------- Water raster + signed distance (metres) ----------
export function waterField(river, n = 1024) {
  const { cv, ctx } = worldCanvas(n);
  ctx.fillStyle = '#000';
  ctx.fillRect(X0, Z0, SIZE, SIZE);
  drawRiverWater(ctx, river, '#fff', '#000');
  const img = ctx.getImageData(0, 0, n, n).data;
  const wet = new Uint8Array(n * n);
  for (let i = 0; i < n * n; i++) wet[i] = img[i * 4] > 90 ? 1 : 0;
  const px = SIZE / n;
  const dOut = chamfer(wet, n, 1); // distance from water for land cells
  const dIn = chamfer(wet, n, 0); // distance from land for water cells
  const dist = new Float32Array(n * n);
  for (let i = 0; i < n * n; i++) dist[i] = wet[i] ? -dIn[i] * px : dOut[i] * px;
  cv.width = 1;
  return {
    n, wet, dist,
    sample(x, z) {
      const fx = clamp(((x - X0) / SIZE) * n - 0.5, 0, n - 1.001), fz = clamp(((z - Z0) / SIZE) * n - 0.5, 0, n - 1.001);
      const ix = fx | 0, iz = fz | 0, tx = fx - ix, tz = fz - iz;
      const a = dist[iz * n + ix], b = dist[iz * n + ix + 1], c = dist[(iz + 1) * n + ix], d = dist[(iz + 1) * n + ix + 1];
      return lerp(lerp(a, b, tx), lerp(c, d, tx), tz);
    },
    isWater(x, z) {
      return this.sample(x, z) < 0;
    },
  };
}

// Two-pass chamfer distance (in pixels) to the nearest cell whose wet value equals `target`.
function chamfer(wet, n, target) {
  const INF = 1e9;
  const d = new Float32Array(n * n);
  for (let i = 0; i < n * n; i++) d[i] = wet[i] === target ? 0 : INF;
  const A = 1, B = 1.4142;
  for (let z = 0; z < n; z++) {
    for (let x = 0; x < n; x++) {
      const i = z * n + x;
      let v = d[i];
      if (v === 0) continue;
      if (x > 0) v = Math.min(v, d[i - 1] + A);
      if (z > 0) {
        v = Math.min(v, d[i - n] + A);
        if (x > 0) v = Math.min(v, d[i - n - 1] + B);
        if (x < n - 1) v = Math.min(v, d[i - n + 1] + B);
      }
      d[i] = v;
    }
  }
  for (let z = n - 1; z >= 0; z--) {
    for (let x = n - 1; x >= 0; x--) {
      const i = z * n + x;
      let v = d[i];
      if (v === 0) continue;
      if (x < n - 1) v = Math.min(v, d[i + 1] + A);
      if (z < n - 1) {
        v = Math.min(v, d[i + n] + A);
        if (x < n - 1) v = Math.min(v, d[i + n + 1] + B);
        if (x > 0) v = Math.min(v, d[i + n - 1] + B);
      }
      d[i] = v;
    }
  }
  return d;
}

// ---------- Heights ----------
const MTN = MOUNTAINS.map(([lon, lat, h, rx, rz, rot, rock]) => {
  const [x, z] = P(lon, lat);
  const r = (rot * Math.PI) / 180;
  return { x, z, h, rx, rz, c: Math.cos(r), s: Math.sin(r), rock, reach: Math.max(rx, rz) * 2.6 };
});

// Height of mountains alone, and how rocky they are.
export function mountainAt(x, z, out) {
  let h = 0, rock = 0, ridge = -1;
  for (const m of MTN) {
    const dx = x - m.x, dz = z - m.z;
    if (Math.abs(dx) > m.reach || Math.abs(dz) > m.reach) continue;
    const u = (dx * m.c + dz * m.s) / m.rx, v = (-dx * m.s + dz * m.c) / m.rz;
    const g = Math.exp(-(u * u + v * v) * 1.5);
    if (g < 0.002) continue;
    if (ridge < 0) ridge = 1 - Math.abs(2 * fbm(x / 900, z / 900, 4) - 1);
    const hh = m.h * Math.pow(g, 1.05) * (0.72 + 0.5 * ridge);
    h += hh;
    rock = Math.max(rock, m.rock * smooth(0.35, 0.8, g) * ridge);
  }
  if (out) out.rock = rock;
  return h;
}

export function plainAt(x, z, dRiver) {
  const north = clamp(-z / 9000, 0, 1) * 18;
  return 13 + 16 * fbm(x / 5200 + 3.1, z / 5200 - 1.7, 3) + 11 * smooth(0, 2600, dRiver) + north;
}

export class Terrain {
  constructor(water, res) {
    this.water = water;
    this.res = res;
    this.cell = SIZE / res;
    const n = res + 1;
    this.h = new Float32Array(n * n);
    this.forest = new Float32Array(n * n);
    this.rock = new Float32Array(n * n);
    const tmp = {};
    for (let j = 0; j < n; j++) {
      const z = Z0 + j * this.cell;
      for (let i = 0; i < n; i++) {
        const x = X0 + i * this.cell;
        const d = water.sample(x, z);
        const m = mountainAt(x, z, tmp);
        let h = plainAt(x, z, Math.max(d, 0)) + m;
        if (d < 0) h = WATER - 3 - 5 * smooth(0, 220, -d);
        else h = lerp(WATER + 1.6, h, smooth(0, 240, d));
        const k = j * n + i;
        this.h[k] = h;
        this.forest[k] = smooth(10, 45, m) * (d > 60 ? 1 : 0);
        this.rock[k] = tmp.rock * smooth(260, 520, h);
      }
    }
  }

  // Height on the triangulated mesh (matches what is drawn).
  heightAt(x, z) {
    const n = this.res + 1;
    const fx = clamp((x - X0) / this.cell, 0, this.res - 1e-4), fz = clamp((z - Z0) / this.cell, 0, this.res - 1e-4);
    const i = fx | 0, j = fz | 0, tx = fx - i, tz = fz - j;
    const a = this.h[j * n + i], b = this.h[j * n + i + 1], c = this.h[(j + 1) * n + i], d = this.h[(j + 1) * n + i + 1];
    if (tx + tz <= 1) return a + (b - a) * tx + (c - a) * tz;
    return d + (c - d) * (1 - tx) + (b - d) * (1 - tz);
  }

  forestAt(x, z) {
    const n = this.res + 1;
    const i = clamp(Math.round((x - X0) / this.cell), 0, this.res), j = clamp(Math.round((z - Z0) / this.cell), 0, this.res);
    return this.forest[j * n + i];
  }

  slopeAt(x, z) {
    const e = this.cell;
    return Math.hypot(this.heightAt(x + e, z) - this.heightAt(x - e, z), this.heightAt(x, z + e) - this.heightAt(x, z - e)) / (2 * e);
  }

  mesh(albedo, mask, U) {
    const res = this.res, n = res + 1;
    const pos = new Float32Array(n * n * 3), nor = new Float32Array(n * n * 3), uv = new Float32Array(n * n * 2), fr = new Float32Array(n * n * 2);
    for (let j = 0; j < n; j++) {
      for (let i = 0; i < n; i++) {
        const k = j * n + i;
        pos[k * 3] = X0 + i * this.cell;
        pos[k * 3 + 1] = this.h[k];
        pos[k * 3 + 2] = Z0 + j * this.cell;
        const hl = this.h[j * n + Math.max(0, i - 1)], hr = this.h[j * n + Math.min(res, i + 1)];
        const hu = this.h[Math.max(0, j - 1) * n + i], hd = this.h[Math.min(res, j + 1) * n + i];
        const nx = hl - hr, nz = hu - hd, ny = 2 * this.cell;
        const L = Math.hypot(nx, ny, nz);
        nor[k * 3] = nx / L;
        nor[k * 3 + 1] = ny / L;
        nor[k * 3 + 2] = nz / L;
        uv[k * 2] = i / res;
        uv[k * 2 + 1] = j / res;
        fr[k * 2] = this.forest[k];
        fr[k * 2 + 1] = this.rock[k];
      }
    }
    const idx = new Uint32Array(res * res * 6);
    let p = 0;
    for (let j = 0; j < res; j++) {
      for (let i = 0; i < res; i++) {
        const a = j * n + i, b = a + 1, c = a + n, d = c + 1;
        idx[p++] = a; idx[p++] = c; idx[p++] = b;
        idx[p++] = b; idx[p++] = c; idx[p++] = d;
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
    g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    g.setAttribute('aFR', new THREE.BufferAttribute(fr, 2));
    g.setIndex(new THREE.BufferAttribute(idx, 1));
    g.computeBoundingSphere();

    const mat = new THREE.MeshStandardMaterial({ map: albedo, roughness: 0.96, metalness: 0 });
    mat.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, {
        uMask: { value: mask }, uNight: U.uNight, uForest: U.uForest, uParkTint: U.uParkTint, uSnow: U.uSnow, uWet: U.uWet,
      });
      sh.vertexShader = sh.vertexShader
        .replace('#include <common>', '#include <common>\nattribute vec2 aFR;\nvarying vec2 vFR;\nvarying vec3 vWP;\nvarying float vUpN;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvFR = aFR;\nvWP = position;\nvUpN = normal.y;');
      sh.fragmentShader = sh.fragmentShader
        .replace('#include <common>', `#include <common>
uniform sampler2D uMask; uniform float uNight; uniform vec3 uForest; uniform vec3 uParkTint; uniform float uSnow; uniform float uWet;
varying vec2 vFR; varying vec3 vWP; varying float vUpN;
float th(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float tn(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(th(i), th(i+vec2(1,0)), f.x), mix(th(i+vec2(0,1)), th(i+vec2(1,1)), f.x), f.y); }`)
        .replace('#include <map_fragment>', `#include <map_fragment>
vec4 msk = texture2D(uMask, vMapUv);
if (max(msk.g, msk.b) > 0.5) discard;
float n1 = tn(vWP.xz * 0.012), n2 = tn(vWP.xz * 0.09), n3 = tn(vWP.xz * 0.55);
float green = clamp((diffuseColor.g - max(diffuseColor.r, diffuseColor.b)) * 9.0, 0.0, 1.0);
diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * uParkTint, green);
vec3 forest = uForest * (0.7 + 0.45 * n1) * (0.78 + 0.4 * n3);
vec3 rockc = vec3(0.56, 0.55, 0.52) * (0.75 + 0.45 * n2);
diffuseColor.rgb = mix(diffuseColor.rgb, forest, vFR.x * (1.0 - vFR.y * 0.2));
diffuseColor.rgb = mix(diffuseColor.rgb, rockc, clamp(vFR.y * 1.4, 0.0, 1.0));
diffuseColor.rgb *= 0.9 + 0.18 * n2;
float snow = uSnow * smoothstep(0.55, 0.85, vUpN) * (0.75 + 0.25 * n2);
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.93, 0.95, 0.98), clamp(snow, 0.0, 1.0));`)
        .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.35, uWet * (1.0 - vFR.x));')
        .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
float pools = 0.2 + 0.8 * smoothstep(0.4, 0.85, tn(vWP.xz * 0.045));
totalEmissiveRadiance += vec3(1.0, 0.64, 0.36) * msk.r * msk.r * uNight * pools * 0.15;`);
    };
    const m = new THREE.Mesh(g, mat);
    m.receiveShadow = true;
    m.name = 'terrain';
    return m;
  }
}

// ---------- Occupancy raster for placing buildings ----------
// R: roads, G: open space, B: water. 15.6 m pixels at n = 2048.
export function occupancy(river, roads, n = 2048) {
  const { cv, ctx } = worldCanvas(n);
  ctx.fillStyle = '#000';
  ctx.fillRect(X0, Z0, SIZE, SIZE);
  ctx.globalCompositeOperation = 'lighter';
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  // water (with a margin for river parks)
  ctx.fillStyle = '#0000ff';
  ctx.strokeStyle = '#0000ff';
  riverPath(ctx, river);
  ctx.fill();
  ctx.lineWidth = 280;
  line(ctx, river.north);
  ctx.stroke();
  line(ctx, river.south);
  ctx.stroke();
  for (const t of river.tribs) {
    ctx.lineWidth = t.w + 70;
    line(ctx, t.line);
    ctx.stroke();
  }
  drawLakes(ctx, river, '#0000ff', 14);
  // open space
  ctx.fillStyle = '#00ff00';
  for (const [, lon, lat, hx, hz, rot, kind] of OPEN) {
    const [x, z] = P(lon, lat);
    shape(ctx, kind, x, z, hx, hz, rot);
    ctx.fill();
  }
  // roads
  ctx.strokeStyle = '#ff0000';
  for (const r of roads) {
    ctx.lineWidth = r.width + 14;
    line(ctx, r.flat);
    ctx.stroke();
  }
  const img = ctx.getImageData(0, 0, n, n).data;
  cv.width = 1;
  const data = new Uint8Array(n * n);
  for (let i = 0; i < n * n; i++) {
    data[i] = (img[i * 4] > 100 ? 1 : 0) | (img[i * 4 + 1] > 100 ? 2 : 0) | (img[i * 4 + 2] > 100 ? 4 : 0);
  }
  return {
    n, data,
    at(x, z) {
      const i = Math.floor(((x - X0) / SIZE) * n), j = Math.floor(((z - Z0) / SIZE) * n);
      if (i < 0 || j < 0 || i >= n || j >= n) return 7;
      return data[j * n + i];
    },
  };
}

// ---------- Ground painting (albedo + light/water mask) ----------
export function paintGround(river, roads, blocks, n, season) {
  const A = worldCanvas(n);
  const M = worldCanvas(n);
  const a = A.ctx, m = M.ctx;
  a.lineCap = m.lineCap = 'round';
  a.lineJoin = m.lineJoin = 'round';

  a.fillStyle = '#9d998f';
  a.fillRect(X0, Z0, SIZE, SIZE);
  m.fillStyle = '#000';
  m.fillRect(X0, Z0, SIZE, SIZE);
  m.globalCompositeOperation = 'lighter';

  // blocks: street ring then lot
  for (const b of blocks) {
    a.fillStyle = '#56595d';
    shape(a, 'rect', b.x, b.z, b.hw + b.st, b.hd + b.st, b.rot);
    a.fill();
  }
  for (const b of blocks) {
    a.fillStyle = b.color;
    shape(a, 'rect', b.x, b.z, b.hw, b.hd, b.rot);
    a.fill();
    m.fillStyle = `rgb(${b.glow},0,0)`;
    m.strokeStyle = 'rgb(60,0,0)';
    m.lineWidth = b.st * 1.2;
    shape(m, 'rect', b.x, b.z, b.hw + b.st * 0.5, b.hd + b.st * 0.5, b.rot);
    m.stroke();
    if (b.glow) {
      shape(m, 'rect', b.x, b.z, b.hw, b.hd, b.rot);
      m.fill();
    }
  }

  // open spaces
  const openCol = { park: '#6e8a52', palace: '#c4b392', sport: '#8f918a', rail: '#756c61', base: '#7d8a63' };
  for (const [kind, lon, lat, hx, hz, rot, sh] of OPEN) {
    const [x, z] = P(lon, lat);
    a.fillStyle = openCol[kind];
    shape(a, sh, x, z, hx, hz, rot);
    a.fill();
    if (kind === 'palace') {
      a.fillStyle = '#7d9459';
      shape(a, sh, x - hx * 0.55, z + hz * 0.1, hx * 0.32, hz * 0.55, rot);
      a.fill();
    }
    m.fillStyle = kind === 'park' ? 'rgb(18,0,0)' : kind === 'sport' ? 'rgb(70,0,0)' : 'rgb(10,0,0)';
    shape(m, sh, x, z, hx, hz, rot);
    m.fill();
  }

  // river parks, bike paths
  a.strokeStyle = '#78935a';
  a.lineWidth = 300;
  line(a, river.north); a.stroke();
  line(a, river.south); a.stroke();
  for (const t of river.tribs) {
    a.lineWidth = t.w + 90;
    line(a, t.line);
    a.stroke();
  }
  a.strokeStyle = '#c9bea8';
  a.lineWidth = 5;
  for (const side of [-1, 1]) {
    const bank = offsetLine(river.center, (i, p) => side * (p[2] / 2 + 26));
    line(a, bank);
    a.stroke();
  }
  m.strokeStyle = 'rgb(40,0,0)';
  m.lineWidth = 120;
  line(m, river.north); m.stroke();
  line(m, river.south); m.stroke();

  // roads
  for (const r of roads) {
    a.strokeStyle = r.t === 'elev' ? '#4a4c50' : '#3b3e42';
    a.lineWidth = r.t === 'elev' ? r.width * 0.7 : r.width;
    line(a, r.flat);
    a.stroke();
    m.strokeStyle = r.t === 'art' ? 'rgb(210,0,0)' : 'rgb(255,0,0)';
    m.lineWidth = r.width + 14;
    line(m, r.flat);
    m.stroke();
  }

  // water: albedo shows a dark rim, mask marks it
  drawRiverWater(a, river, '#30474c', '#76905a');
  for (const [lon, lat, hx, hz, rot, kind] of ISLANDS) {
    const [x, z] = P(lon, lat);
    a.fillStyle = kind === 'park' ? '#7c9a5c' : '#5f7a48';
    shape(a, 'ell', x, z, hx * 0.9, hz * 0.8, rot);
    a.fill();
  }
  drawLakes(a, river, '#30474c', 4);
  // River water -> blue channel; islands cut out by drawing on a scratch canvas.
  const W = worldCanvas(n);
  W.ctx.fillStyle = '#000';
  W.ctx.fillRect(X0, Z0, SIZE, SIZE);
  W.ctx.lineCap = 'round';
  W.ctx.lineJoin = 'round';
  drawRiverWater(W.ctx, river, '#0000ff', '#000000');
  W.ctx.globalCompositeOperation = 'lighter';
  drawLakes(W.ctx, river, '#00ff00', 0);
  m.drawImage(W.cv, 0, 0, n, n, X0, Z0, SIZE, SIZE);
  W.cv.width = 1;

  const albedo = new THREE.CanvasTexture(A.cv);
  albedo.colorSpace = THREE.SRGBColorSpace;
  albedo.flipY = false;
  albedo.anisotropy = 8;
  albedo.generateMipmaps = true;
  albedo.minFilter = THREE.LinearMipmapLinearFilter;
  const mask = new THREE.CanvasTexture(M.cv);
  mask.flipY = false;
  mask.colorSpace = THREE.NoColorSpace;
  mask.anisotropy = 4;
  return { albedo, mask, maskCanvas: M.cv };
}

// Read the water channel of the mask canvas at lower resolution (for reflections and boats).
export function waterLookup(maskCanvas, n = 1024) {
  const c = document.createElement('canvas');
  c.width = c.height = n;
  const ctx = c.getContext('2d');
  ctx.drawImage(maskCanvas, 0, 0, n, n);
  const d = ctx.getImageData(0, 0, n, n).data;
  const w = new Uint8Array(n * n);
  for (let i = 0; i < n * n; i++) w[i] = Math.max(d[i * 4 + 1], d[i * 4 + 2]);
  c.width = 1;
  return (x, z) => {
    const i = Math.floor(((x - X0) / SIZE) * n), j = Math.floor(((z - Z0) / SIZE) * n);
    if (i < 0 || j < 0 || i >= n || j >= n) return 0;
    return w[j * n + i] / 255;
  };
}

export { shape, worldCanvas, line, riverPath, X0, Z0, ROADS };

// ---------- Land beyond the map: Gyeonggi hills, towns and the river running on ----------
// A ring of terrain from the map edge to the horizon, so the city never ends at a cliff.
export function outerLand(terrain, river, U) {
  const B = BOUNDS, R = 64000, IN = 250;
  // coordinates: fine near the map, coarser toward the horizon
  const axis = (a, b) => {
    const out = [];
    for (let v = a - 6000; v <= b + 6000 + 1e-6; v += IN) out.push(v);
    let step = IN, v = a - 6000;
    const lo = [];
    while (v > -R) { step = Math.min(step * 1.35, 4000); v -= step; lo.unshift(Math.max(v, -R)); }
    step = IN; v = b + 6000;
    const hi = [];
    while (v < R) { step = Math.min(step * 1.35, 4000); v += step; hi.push(Math.min(v, R)); }
    return [...lo, ...out, ...hi];
  };
  const xs = axis(B.x0, B.x1), zs = axis(B.z0, B.z1);
  const nx = xs.length, nz = zs.length;
  // the river beyond both ends of the map
  const c = river.center, n = c.length;
  const dirW = [c[0][0] - c[3][0], c[0][1] - c[3][1]], dirE = [c[n - 1][0] - c[n - 4][0], c[n - 1][1] - c[n - 4][1]];
  const norm = (d) => { const L = Math.hypot(d[0], d[1]); return [d[0] / L, d[1] / L]; };
  const W = norm(dirW), E = norm(dirE);
  const ext = (p, d, turn) => {
    const pts = [[p[0], p[1]]];
    let a = Math.atan2(d[1], d[0]);
    for (let k = 1; k <= 30; k++) {
      a += turn;
      const q = pts[k - 1];
      pts.push([q[0] + Math.cos(a) * 2000, q[1] + Math.sin(a) * 2000]);
    }
    return pts;
  };
  const westLine = ext(c[0], W, -0.012), eastLine = ext(c[n - 1], E, 0.03);
  const riverDist = (x, z) => {
    let best = 1e9, wid = 1000;
    for (const [line, w0, w1] of [[westLine, 1100, 2400], [eastLine, 1000, 800]]) {
      for (let i = 0; i < line.length - 1; i++) {
        const a = line[i], b = line[i + 1];
        const dx = b[0] - a[0], dz = b[1] - a[1];
        const t = clamp(((x - a[0]) * dx + (z - a[1]) * dz) / (dx * dx + dz * dz), 0, 1);
        const d = Math.hypot(x - a[0] - dx * t, z - a[1] - dz * t);
        if (d < best) { best = d; wid = lerp(w0, w1, (i + t) / (line.length - 1)); }
      }
    }
    return best - wid / 2;
  };
  const pos = new Float32Array(nx * nz * 3), info = new Float32Array(nx * nz * 3);
  const inside = (x, z) => x > B.x0 + 1 && x < B.x1 - 1 && z > B.z0 + 1 && z < B.z1 - 1;
  for (let j = 0; j < nz; j++) {
    for (let i = 0; i < nx; i++) {
      const x = xs[i], z = zs[j], k = j * nx + i;
      const cx = clamp(x, B.x0, B.x1), cz = clamp(z, B.z0, B.z1);
      const e = Math.hypot(x - cx, z - cz);
      let h, forest, urban = 0, water = 0;
      if (inside(x, z)) {
        h = terrain.heightAt(x, z) - 30;
        forest = 0;
      } else {
        const edgeH = terrain.heightAt(cx, cz) - 0.6;
        const ridge = fbm(x / 9000 + 7.3, z / 9000 - 2.1, 4);
        const hills = 18 + 30 * fbm(x / 3000, z / 3000, 3) + 520 * Math.pow(Math.max(0, ridge - 0.42) * 1.9, 1.5) * smooth(3000, 14000, e);
        const dr = riverDist(x, z);
        const w = smooth(0, 4500, e);
        h = lerp(edgeH, hills, w);
        forest = lerp(terrain.forestAt(cx, cz), smooth(70, 160, hills), w);
        urban = w * (1 - forest) * smooth(0.35, 0.6, fbm(x / 6000 - 4.2, z / 6000 + 8.8, 3)) * (1 - smooth(25000, 45000, e));
        if (dr < 0) {
          h = Math.min(h, WATER - 0.5);
          water = smooth(0, 60, -dr) * smooth(0, 300, e);
          forest *= 1 - water;
          urban *= 1 - water;
        } else h = lerp(Math.min(h, WATER + 3), h, smooth(0, 900, dr));
      }
      pos[k * 3] = x; pos[k * 3 + 1] = h; pos[k * 3 + 2] = z;
      info[k * 3] = forest; info[k * 3 + 1] = urban; info[k * 3 + 2] = water;
    }
  }
  const idx = [];
  const cellIn = (i, j) => xs[i] >= B.x0 + IN - 1 && xs[i + 1] <= B.x1 - IN + 1 && zs[j] >= B.z0 + IN - 1 && zs[j + 1] <= B.z1 - IN + 1;
  for (let j = 0; j < nz - 1; j++) {
    for (let i = 0; i < nx - 1; i++) {
      if (cellIn(i, j)) continue;
      const a = j * nx + i, b = a + 1, cc = a + nx, d = cc + 1;
      idx.push(a, cc, b, b, cc, d);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('aInfo', new THREE.BufferAttribute(info, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  g.computeBoundingSphere();
  const mat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.95 });
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, { uNight: U.uNight, uForest: U.uForest, uParkTint: U.uParkTint, uSnow: U.uSnow });
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec3 aInfo;\nvarying vec3 vInfo;\nvarying vec3 vWP;\nvarying float vUpN;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvInfo = aInfo;\nvWP = position;\nvUpN = normal.y;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
uniform float uNight, uSnow; uniform vec3 uForest, uParkTint;
varying vec3 vInfo; varying vec3 vWP; varying float vUpN;
float oh(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float on(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(oh(i), oh(i+vec2(1,0)), f.x), mix(oh(i+vec2(0,1)), oh(i+vec2(1,1)), f.x), f.y); }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
float n1 = on(vWP.xz * 0.0011), n2 = on(vWP.xz * 0.006), n3 = on(vWP.xz * 0.03);
vec3 fields = mix(vec3(0.50, 0.52, 0.38), vec3(0.58, 0.53, 0.42), n2) * uParkTint;
vec3 town = mix(vec3(0.55, 0.54, 0.52), vec3(0.47, 0.46, 0.45), n3);
vec3 col = mix(fields, town, clamp(vInfo.y * 1.6, 0.0, 1.0));
col = mix(col, uForest * (0.72 + 0.4 * n1) * (0.85 + 0.3 * n3), clamp(vInfo.x, 0.0, 1.0));
col = mix(col, vec3(0.19, 0.28, 0.31), vInfo.z);
float snow = uSnow * smoothstep(0.6, 0.9, vUpN) * (1.0 - vInfo.z);
col = mix(col, vec3(0.92, 0.94, 0.97), snow * 0.85);
diffuseColor.rgb = col;`)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.12, vInfo.z);')
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
float lights = smoothstep(0.55, 0.95, on(vWP.xz * 0.012)) * 0.6 + step(0.82, oh(floor(vWP.xz / 60.0))) * 0.9;
totalEmissiveRadiance += vec3(1.0, 0.72, 0.45) * vInfo.y * lights * uNight * 0.9;`);
  };
  const mesh = new THREE.Mesh(g, mat);
  mesh.name = 'outer-land';
  mesh.receiveShadow = false;
  return mesh;
}
