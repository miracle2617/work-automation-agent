// Small math, random and polyline helpers shared by every module.
import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

export const TAU = Math.PI * 2;
export const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
export const lerp = (a, b, t) => a + (b - a) * t;
export function smooth(e0, e1, x) {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
}

// Seeded random so the city is the same on every visit.
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function hash2(x, z) {
  let h = Math.imul(x | 0, 374761393) + Math.imul(z | 0, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

export function vnoise(x, z) {
  const ix = Math.floor(x), iz = Math.floor(z);
  const fx = x - ix, fz = z - iz;
  const ux = fx * fx * (3 - 2 * fx), uz = fz * fz * (3 - 2 * fz);
  const a = hash2(ix, iz), b = hash2(ix + 1, iz), c = hash2(ix, iz + 1), d = hash2(ix + 1, iz + 1);
  return lerp(lerp(a, b, ux), lerp(c, d, ux), uz);
}

export function fbm(x, z, oct = 4) {
  let s = 0, a = 0.5, f = 1, n = 0;
  for (let i = 0; i < oct; i++) {
    s += a * vnoise(x * f + i * 17.3, z * f - i * 9.1);
    n += a;
    a *= 0.5;
    f *= 2.03;
  }
  return s / n;
}

export const pick = (r, arr) => arr[Math.floor(r() * arr.length) % arr.length];

// ---------- 2D polylines: arrays of [x, z, ...extra] ----------

export function polyLen(pts) {
  let L = 0;
  for (let i = 1; i < pts.length; i++) L += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  return L;
}

// Catmull-Rom densify. Extra components after x,z are interpolated linearly.
export function catmull(pts, step = 30) {
  const out = [];
  const n = pts.length;
  if (n < 2) return pts.map((p) => p.slice());
  for (let i = 0; i < n - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(n - 1, i + 2)];
    const segs = Math.max(1, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / step));
    for (let k = 0; k < segs; k++) {
      const t = k / segs, t2 = t * t, t3 = t2 * t;
      const q = [];
      for (let c = 0; c < 2; c++) {
        q.push(0.5 * (2 * p1[c] + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2 + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3));
      }
      for (let c = 2; c < p1.length; c++) q.push(lerp(p1[c], p2[c], t));
      out.push(q);
    }
  }
  out.push(pts[n - 1].slice());
  return out;
}

// Linear resample at a fixed step. Extra components are interpolated.
export function resample(pts, step) {
  const out = [pts[0].slice()];
  let carry = 0;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
    let d = step - carry;
    while (d <= L) {
      const t = d / L;
      out.push(a.map((v, c) => lerp(v, b[c], t)));
      d += step;
    }
    carry = L - (d - step);
  }
  const last = pts[pts.length - 1];
  const prev = out[out.length - 1];
  if (Math.hypot(last[0] - prev[0], last[1] - prev[1]) > step * 0.3) out.push(last.slice());
  else out[out.length - 1] = last.slice();
  return out;
}

// Right-hand normal of direction (dx, dz) in x-east / z-south coordinates.
export function rightNormal(dx, dz) {
  const L = Math.hypot(dx, dz) || 1;
  return [-dz / L, dx / L];
}

// Offset a polyline sideways. d may be a number or a function(i, point) -> number.
export function offsetLine(pts, d, closed = false) {
  const n = pts.length;
  return pts.map((p, i) => {
    let a = pts[i - 1], b = pts[i + 1];
    if (closed) {
      a = pts[(i - 1 + n) % n];
      b = pts[(i + 1) % n];
    }
    a = a || p;
    b = b || p;
    const [nx, nz] = rightNormal(b[0] - a[0], b[1] - a[1]);
    const off = typeof d === 'function' ? d(i, p) : d;
    const q = p.slice();
    q[0] = p[0] + nx * off;
    q[1] = p[1] + nz * off;
    return q;
  });
}

export function distToSegment(px, pz, ax, az, bx, bz) {
  const dx = bx - ax, dz = bz - az;
  const L2 = dx * dx + dz * dz || 1;
  const t = clamp(((px - ax) * dx + (pz - az) * dz) / L2, 0, 1);
  return Math.hypot(px - ax - dx * t, pz - az - dz * t);
}

// ---------- 3D path for anything that moves along a line ----------

export class Path3 {
  // pts: array of [x, y, z]; closed paths wrap around.
  constructor(pts, closed = true) {
    const P = closed ? [...pts, pts[0]] : pts;
    const n = P.length;
    this.n = n;
    this.closed = closed;
    this.x = new Float32Array(n);
    this.y = new Float32Array(n);
    this.z = new Float32Array(n);
    this.cum = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      this.x[i] = P[i][0];
      this.y[i] = P[i][1];
      this.z[i] = P[i][2];
      if (i) this.cum[i] = this.cum[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1], P[i][2] - P[i - 1][2]);
    }
    this.len = this.cum[n - 1];
  }

  wrap(s) {
    const L = this.len;
    if (!this.closed) return clamp(s, 0, L);
    return ((s % L) + L) % L;
  }

  // Segment index for arc length s; hint speeds up monotonic walks.
  locate(s, hint = 0) {
    const c = this.cum;
    let i = hint;
    if (i < 0 || i >= this.n - 1 || c[i] > s) {
      let lo = 0, hi = this.n - 2;
      while (lo < hi) {
        const m = (lo + hi + 1) >> 1;
        if (c[m] <= s) lo = m;
        else hi = m - 1;
      }
      return lo;
    }
    while (i < this.n - 2 && c[i + 1] < s) i++;
    return i;
  }

  // Writes position into out[0..2] and unit tangent into out[3..5]; returns segment index.
  at(s, out, hint = 0) {
    s = this.wrap(s);
    const i = this.locate(s, hint);
    const segL = this.cum[i + 1] - this.cum[i] || 1;
    const t = (s - this.cum[i]) / segL;
    const dx = this.x[i + 1] - this.x[i], dy = this.y[i + 1] - this.y[i], dz = this.z[i + 1] - this.z[i];
    out[0] = this.x[i] + dx * t;
    out[1] = this.y[i] + dy * t;
    out[2] = this.z[i] + dz * t;
    const L = Math.hypot(dx, dy, dz) || 1;
    out[3] = dx / L;
    out[4] = dy / L;
    out[5] = dz / L;
    return i;
  }
}

// Matrix for an object whose local +x points along f (unit), y up. Writes into m (Matrix4).
const _up = new THREE.Vector3();
export function frameMatrix(m, px, py, pz, fx, fy, fz, sx = 1, sy = 1, sz = 1) {
  // right-handed basis: X = f, Z = f x up, Y = Z x X
  let zx = -fz, zz = fx; // f x (0,1,0) = (-fz, 0, fx)
  let zl = Math.hypot(zx, zz);
  if (zl < 1e-6) { zx = 0; zz = 1; zl = 1; }
  zx /= zl; zz /= zl;
  // Y = Z x X
  const yx = 0 * fz - zz * fy;
  const yy = zz * fx - zx * fz;
  const yz = zx * fy - 0 * fx;
  const e = m.elements;
  e[0] = fx * sx; e[1] = fy * sx; e[2] = fz * sx; e[3] = 0;
  e[4] = yx * sy; e[5] = yy * sy; e[6] = yz * sy; e[7] = 0;
  e[8] = zx * sz; e[9] = 0; e[10] = zz * sz; e[11] = 0;
  e[12] = px; e[13] = py; e[14] = pz; e[15] = 1;
  _up.set(0, 1, 0);
  return m;
}

// ---------- geometry helpers ----------

export function paint(geo, color) {
  const c = new THREE.Color(color);
  const n = geo.attributes.position.count;
  const a = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    a[i * 3] = c.r;
    a[i * 3 + 1] = c.g;
    a[i * 3 + 2] = c.b;
  }
  geo.setAttribute('color', new THREE.BufferAttribute(a, 3));
  return geo;
}

// Merge geometries after normalising them to non-indexed position/normal/color(/uv dropped).
export function merge(geos, keep = ['position', 'normal', 'color']) {
  const list = geos.map((g) => {
    let h = g.index ? g.toNonIndexed() : g;
    if (!h.attributes.color && keep.includes('color')) paint(h, 0xffffff);
    if (!h.attributes.normal) h.computeVertexNormals();
    for (const k of Object.keys(h.attributes)) if (!keep.includes(k)) h.deleteAttribute(k);
    return h;
  });
  return mergeGeometries(list, false);
}

export function placed(geo, x, y, z, ry = 0, sx = 1, sy = 1, sz = 1, rx = 0, rz = 0) {
  const m = new THREE.Matrix4().compose(
    new THREE.Vector3(x, y, z),
    new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'YXZ')),
    new THREE.Vector3(sx, sy, sz),
  );
  return geo.clone().applyMatrix4(m);
}

export const nextFrame = () => new Promise((r) => requestAnimationFrame(() => r()));
