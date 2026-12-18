// Instanced buildings with procedural windows that light up at night, hanok houses, trees,
// and red aviation lights on tall roofs.
import * as THREE from 'three';
import { paint, merge, placed, rng } from './util.js';
import { lightPoints, pointCloud } from './fxmat.js';

// Unit box, base at y = 0, no bottom face.
function unitBox() {
  const g = new THREE.BoxGeometry(1, 1, 1);
  g.translate(0, 0.5, 0);
  // drop the -y face (group 3 in BoxGeometry: px, nx, py, ny, pz, nz)
  const idx = g.index.array;
  const keep = [];
  for (const grp of g.groups) {
    if (grp.materialIndex === 3) continue;
    for (let i = grp.start; i < grp.start + grp.count; i++) keep.push(idx[i]);
  }
  g.setIndex(keep);
  g.clearGroups();
  return g;
}


// ---------- spatial tiles: each tile is its own instanced mesh, so the renderer can skip
// tiles outside the view and the app can drop or simplify far ones ----------
const TILE = 2400;
function byTile(list) {
  const m = new Map();
  for (const it of list) {
    const k = `${Math.floor(it.x / TILE)},${Math.floor(it.z / TILE)}`;
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(it);
  }
  return [...m.values()];
}
// Geometry that shares the base buffers but can carry its own instance attributes.
function shareGeo(base) {
  const g = new THREE.BufferGeometry();
  if (base.index) g.setIndex(base.index);
  for (const k in base.attributes) g.setAttribute(k, base.attributes[k]);
  return g;
}
function tileBox(set) {
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const b of set) {
    x0 = Math.min(x0, b.x); x1 = Math.max(x1, b.x);
    z0 = Math.min(z0, b.z); z1 = Math.max(z1, b.z);
    y0 = Math.min(y0, b.y); y1 = Math.max(y1, b.y + (b.h || 10));
  }
  return { x0, x1, z0, z1, y0, y1 };
}
// Distance from a point to a tile's box.
function boxDist(bx, p) {
  const dx = Math.max(bx.x0 - p.x, 0, p.x - bx.x1), dz = Math.max(bx.z0 - p.z, 0, p.z - bx.z1), dy = Math.max(bx.y0 - p.y, 0, p.y - bx.y1);
  return Math.hypot(dx, dy, dz);
}

const FACADE_COMMON = /* glsl */ `
uniform float uNight, uOccHome, uOccOffice, uOccShop, uSnow, uWet, uTime;
varying vec3 vLoc; varying vec3 vLN; varying vec4 vInfo; varying vec3 vSc;
float bh(vec2 p) { return fract(sin(dot(p, vec2(41.31, 289.17))) * 43758.5453); }
`;

export function buildingMaterial(U, cyl = false) {
  const m = new THREE.MeshStandardMaterial({ roughness: 0.82, metalness: 0.0 });
  if (cyl) m.defines = { CYL: '' };
  m.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, {
      uNight: U.uNight, uOccHome: U.uOccHome, uOccOffice: U.uOccOffice, uOccShop: U.uOccShop, uSnow: U.uSnow, uWet: U.uWet, uTime: U.uTime,
    });
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec4 aInfo;\nvarying vec3 vLoc; varying vec3 vLN; varying vec4 vInfo; varying vec3 vSc;')
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vSc = vec3(length(instanceMatrix[0].xyz), length(instanceMatrix[1].xyz), length(instanceMatrix[2].xyz));
vLoc = position * vSc; vLN = normal; vInfo = aInfo;`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\n' + FACADE_COMMON)
      .replace('#include <color_fragment>', /* glsl */ `#include <color_fragment>
vec3 bEmit = vec3(0.0);
float bGlass = 0.0;
float bT = floor(vInfo.y + 0.5);
{
  float fh = vInfo.z, sd = vInfo.x, vr = floor(vInfo.w + 0.5);
  float roof = step(0.7, vLN.y);
#ifdef CYL
  float ang = atan(vLoc.z, vLoc.x);
  float u = ang * vSc.x * 0.5;
  float face = floor((ang + 3.1416) / 1.5708);
#else
  float u = abs(vLN.x) > 0.5 ? vLoc.z : vLoc.x;
  float face = vLN.x > 0.5 ? 1.0 : (vLN.x < -0.5 ? 2.0 : (vLN.z > 0.5 ? 3.0 : 4.0));
#endif
  float v = vLoc.y;
  float H = vSc.y;
  if (roof > 0.5) {
    vec3 rc = vec3(0.42, 0.43, 0.45);
    if (bT == 1.0) rc = vr > 0.5 ? vec3(0.30, 0.50, 0.38) : vec3(0.56, 0.54, 0.51);
    if (bT == 2.0) rc = vec3(0.50, 0.53, 0.53);
    if (bT == 5.0) rc = vec3(0.45, 0.51, 0.56);
    float rn = bh(floor(vLoc.xz * 0.4) + sd * 31.0);
    diffuseColor.rgb = rc * (0.86 + 0.2 * rn);
    diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.93, 0.95, 0.98), uSnow * 0.92);
  } else if (bT > 0.5) {
    float colW = 3.2, ww = 0.42, wh = 0.46;
    vec3 tint = vec3(1.0, 0.72, 0.42);
    float occ = uOccHome;
    if (bT == 2.0) { colW = 3.0; ww = 0.7; wh = 0.5; }
    else if (bT == 3.0) { colW = 1.55; ww = 0.86; wh = 0.74; occ = uOccOffice; tint = vec3(0.86, 0.93, 1.0); }
    else if (bT == 4.0) { colW = 2.6; ww = 0.66; wh = 0.55; occ = mix(uOccShop, uOccOffice, 0.5); tint = vec3(1.0, 0.86, 0.66); }
    else if (bT == 5.0) { colW = 7.0; ww = 0.55; wh = 0.22; occ = uOccOffice * 0.45; tint = vec3(0.9, 0.95, 1.0); }
    else if (bT == 6.0) { colW = 1.9; ww = 0.82; wh = 0.62; tint = vec3(1.0, 0.8, 0.58); }
    occ = clamp(occ + (fract(sd * 13.7) - 0.5) * 0.35, 0.0, 1.0);
    vec2 cell = vec2(u / colW, v / fh);
    vec2 id = floor(cell), f = fract(cell);
    vec2 fw = fwidth(cell);
    float far = smoothstep(0.2, 0.55, max(fw.x, fw.y));
    float wx = smoothstep(0.5 - ww * 0.5 - fw.x, 0.5 - ww * 0.5 + fw.x, f.x) - smoothstep(0.5 + ww * 0.5 - fw.x, 0.5 + ww * 0.5 + fw.x, f.x);
    float wy = smoothstep(0.45 - wh * 0.5 - fw.y, 0.45 - wh * 0.5 + fw.y, f.y) - smoothstep(0.45 + wh * 0.5 - fw.y, 0.45 + wh * 0.5 + fw.y, f.y);
    float win = mix(clamp(wx * wy, 0.0, 1.0), ww * wh, far);
    win *= step(v, H - 1.3) * step(0.7, v);
    if (bT == 2.0) {
      float band = smoothstep(0.88, 0.93, f.y) * (1.0 - far);
      diffuseColor.rgb *= 1.0 - band * 0.22;
#ifndef CYL
      if (abs(vLN.x) > 0.5) {
        win *= 0.12;
        vec3 acc = vr < 0.5 ? vec3(0.13, 0.45, 0.52) : vr < 1.5 ? vec3(0.78, 0.36, 0.17) : vr < 2.5 ? vec3(0.17, 0.32, 0.62) : vec3(0.32, 0.52, 0.22);
        float stripe = step(H * 0.72, v) * step(v, H * 0.9) * step(abs(u), vSc.z * 0.32);
        diffuseColor.rgb = mix(diffuseColor.rgb, acc, stripe);
      }
#endif
    }
    float rnd = bh(id + vec2(face * 7.13, sd * 113.0));
    float lit = mix(step(rnd, occ), occ, far);
    float warm = bh(id.yx + sd * 57.0);
    vec3 lc = tint * mix(0.75, 1.2, warm);
    if (bT != 3.0 && warm > 0.86) lc = vec3(0.72, 0.84, 1.0) * (0.8 + 0.4 * sin(uTime * 3.0 + rnd * 40.0) * step(0.93, warm));
    float curtain = (bT == 3.0 || bT == 6.0) ? 1.0 : 0.0;
    vec3 glass = mix(vec3(0.09, 0.12, 0.15), diffuseColor.rgb * 0.55, 0.25 + 0.2 * curtain);
    diffuseColor.rgb = mix(diffuseColor.rgb, glass, win);
    bGlass = max(win, curtain * 0.6);
    // far away the windows blur into the wall: keep the average glow low so walls stay dark
    bEmit += lc * win * lit * uNight * mix(1.6, 0.42, far);
    if ((bT == 3.0 || bT == 4.0) && v < 4.3) {
      float sf = (1.0 - far * 0.6) * smoothstep(0.5, 0.9, v) * (1.0 - smoothstep(3.6, 4.2, v));
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.1, 0.11, 0.12), sf * 0.75);
      bEmit += vec3(1.0, 0.85, 0.6) * sf * uOccShop * uNight * 3.2;
    }
    if (bT == 4.0) {
      float sc = floor(u / 4.3);
      float sh = bh(vec2(sc, face * 3.0 + sd * 33.0));
      float topS = 4.0 + fh * (2.0 + floor(sh * 25.0));
      if (sh < 0.26 && v > 4.4 && v < min(topS, H - 2.0)) {
        float fx = fract(u / 4.3);
        float panel = step(0.36, fx) * step(fx, 0.64);
        vec3 hue = 0.55 + 0.45 * cos(6.2831 * (sh * 3.7 + vec3(0.0, 0.33, 0.67)));
        diffuseColor.rgb = mix(diffuseColor.rgb, hue * 0.85, panel);
        bEmit += hue * panel * (0.15 + uNight * 2.4) * uOccShop;
        bGlass *= 1.0 - panel;
      }
    }
    diffuseColor.rgb *= mix(0.72, 1.0, smoothstep(0.0, 9.0, v));
  } else {
    diffuseColor.rgb *= mix(0.8, 1.0, smoothstep(0.0, 3.0, v));
  }
}`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
roughnessFactor = mix(roughnessFactor, 0.14, bGlass);
roughnessFactor *= 1.0 - 0.45 * uWet;`)
      .replace('#include <metalnessmap_fragment>', `#include <metalnessmap_fragment>
metalnessFactor = mix(metalnessFactor, (bT == 3.0 || bT == 6.0) ? 0.55 : 0.25, bGlass);`)
      .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\ntotalEmissiveRadiance += bEmit;');
  };
  return m;
}

const TYPE_TO_FH = [3, 2.9, 2.8, 3.9, 3.4, 6, 3];

export function buildBuildings(list, U) {
  const group = new THREE.Group();
  const bases = [unitBox(), new THREE.CylinderGeometry(0.5, 0.5, 1, 20, 1).translate(0, 0.5, 0)];
  const mats = [buildingMaterial(U, false), buildingMaterial(U, true)];
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), pos = new THREE.Vector3(), scl = new THREE.Vector3(), axis = new THREE.Vector3(0, 1, 0), col = new THREE.Color();
  const meshes = [];
  const tiles = [];
  for (const tile of byTile(list)) {
    const box = tileBox(tile);
    const parts = [];
    [tile.filter((b) => !b.cyl), tile.filter((b) => b.cyl)].forEach((set, k) => {
      if (!set.length) return;
      const geo = shareGeo(bases[k]);
      const info = new Float32Array(set.length * 4);
      const mesh = new THREE.InstancedMesh(geo, mats[k], set.length);
      set.forEach((b, i) => {
        q.setFromAxisAngle(axis, -b.rot);
        pos.set(b.x, b.y, b.z);
        scl.set(b.w, b.h + 0.6, b.d);
        m4.compose(pos, q, scl);
        mesh.setMatrixAt(i, m4);
        col.set(b.color);
        mesh.setColorAt(i, col);
        info[i * 4] = b.seed;
        info[i * 4 + 1] = b.t;
        info[i * 4 + 2] = b.fh || TYPE_TO_FH[b.t];
        info[i * 4 + 3] = b.v || 0;
      });
      geo.setAttribute('aInfo', new THREE.InstancedBufferAttribute(info, 4));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.computeBoundingSphere();
      mesh.name = k ? 'towers-round' : 'buildings';
      group.add(mesh);
      meshes.push(mesh);
      parts.push(mesh);
    });
    tiles.push({ box, parts });
  }
  // the shadow map only needs nearby buildings
  const lod = (cam, shadowDist = 6000) => {
    for (const t of tiles) {
      const d = boxDist(t.box, cam);
      for (const m of t.parts) m.castShadow = d < shadowDist;
    }
  };

  // aviation lights on tall roofs
  const tall = list.filter((b) => b.h > 75 && b.t !== 0);
  const n = tall.length * 2;
  const P = new Float32Array(n * 3), C = new Float32Array(n * 3), S = new Float32Array(n), B = new Float32Array(n);
  tall.forEach((b, i) => {
    const c = Math.cos(b.rot), s = Math.sin(b.rot);
    for (let k = 0; k < 2; k++) {
      const u = (k ? 0.45 : -0.45) * b.w, v = (k ? -0.45 : 0.45) * b.d;
      const j = i * 2 + k;
      P[j * 3] = b.x + u * c - v * s;
      P[j * 3 + 1] = b.y + b.h + 1.5;
      P[j * 3 + 2] = b.z + u * s + v * c;
      C[j * 3] = 6; C[j * 3 + 1] = 0.25; C[j * 3 + 2] = 0.15;
      S[j] = 4;
      B[j] = (b.seed * 7) % 1 + 0.001;
    }
  });
  const av = pointCloud(P, C, S, B, lightPoints(U, { gain: 'uBeacon', minPx: 1.8, maxPx: 14, blinkRate: 0.6 }));
  av.name = 'aviation';
  group.add(av);
  return { group, meshes, lod };
}

// ---------- Korean tiled roof (hip-and-gable look with upturned eaves) ----------
export function koreanRoof(W, D, H, { over = 1, curve = 0.3, ridge = 0.62, sag = 0.12, N = 10, M = 6 } = {}) {
  const ex = W / 2 + over, ez = D / 2 + over, rx = ex * ridge;
  const pos = [];
  const eaveY = (t) => curve * H * Math.pow(Math.abs(t), 2.6);
  const face = (E0, E1, R0, R1) => {
    const grid = [];
    for (let i = 0; i <= N; i++) {
      const t = -1 + (2 * i) / N, a = i / N;
      const E = [E0[0] + (E1[0] - E0[0]) * a, eaveY(t), E0[1] + (E1[1] - E0[1]) * a];
      const R = [R0[0] + (R1[0] - R0[0]) * a, H, R0[1] + (R1[1] - R0[1]) * a];
      const col = [];
      for (let j = 0; j <= M; j++) {
        const s = j / M;
        col.push([E[0] + (R[0] - E[0]) * s, E[1] + (R[1] - E[1]) * s - sag * H * Math.sin(Math.PI * s), E[2] + (R[2] - E[2]) * s]);
      }
      grid.push(col);
    }
    const tri = [];
    for (let i = 0; i < N; i++) {
      for (let j = 0; j < M; j++) {
        const a = grid[i][j], b = grid[i + 1][j], c = grid[i][j + 1], d = grid[i + 1][j + 1];
        tri.push(a, b, c, b, d, c);
      }
    }
    // orient upward
    const [a, b, c] = tri;
    const ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]);
    if (ny < 0) for (let k = 0; k < tri.length; k += 3) [tri[k + 1], tri[k + 2]] = [tri[k + 2], tri[k + 1]];
    for (const p of tri) pos.push(...p);
  };
  face([-ex, ez], [ex, ez], [-rx, 0], [rx, 0]);
  face([ex, -ez], [-ex, -ez], [rx, 0], [-rx, 0]);
  face([-ex, -ez], [-ex, ez], [-rx, 0], [-rx, 0]);
  face([ex, ez], [ex, -ez], [rx, 0], [rx, 0]);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.computeVertexNormals();
  const ridgeCap = new THREE.BoxGeometry(rx * 2 + H * 0.3, H * 0.12, H * 0.14).translate(0, H + H * 0.02, 0);
  return merge([paint(g, 0x3b3d42), paint(ridgeCap, 0x2c2d31)]);
}

// Unit hanok: footprint 1 x 1, height 1 (walls ~45%, roof the rest).
export function hanokGeometry() {
  const base = paint(new THREE.BoxGeometry(1.02, 0.08, 1.02).translate(0, 0.04, 0), 0x9b968c);
  const walls = paint(new THREE.BoxGeometry(0.86, 0.36, 0.7).translate(0, 0.08 + 0.18, 0), 0xe9e1d0);
  const beams = paint(new THREE.BoxGeometry(0.9, 0.06, 0.74).translate(0, 0.44, 0), 0x6b4a33);
  const roof = koreanRoof(0.86, 0.7, 0.42, { over: 0.14, curve: 0.22, ridge: 0.55 }).translate(0, 0.46, 0);
  return merge([base, walls, beams, roof]);
}

// Far version: walls and a plain hipped roof.
function hanokFarGeometry() {
  const walls = paint(new THREE.BoxGeometry(0.9, 0.44, 0.74).translate(0, 0.22, 0), 0xe1d8c6);
  const roof = new THREE.CylinderGeometry(0.0001, 0.62, 0.42, 4, 1).rotateY(Math.PI / 4).scale(1.25, 1, 1).translate(0, 0.65, 0);
  roof.deleteAttribute('uv');
  return merge([walls, paint(roof.toNonIndexed(), 0x3b3d42)]);
}

export function buildHanoks(list) {
  const group = new THREE.Group();
  if (!list.length) return { group, lod: () => {} };
  const near = hanokGeometry(), far = hanokFarGeometry();
  const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, side: THREE.DoubleSide });
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), axis = new THREE.Vector3(0, 1, 0);
  const tiles = byTile(list).map((set) => {
    const make = (geo, name) => {
      const mesh = new THREE.InstancedMesh(geo, mat, set.length);
      set.forEach((h, i) => {
        q.setFromAxisAngle(axis, -h.rot);
        m4.compose(new THREE.Vector3(h.x, h.y, h.z), q, new THREE.Vector3(h.w, h.w * 0.62, h.d));
        mesh.setMatrixAt(i, m4);
      });
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.computeBoundingSphere();
      mesh.name = name;
      group.add(mesh);
      return mesh;
    };
    return { box: tileBox(set.map((h) => ({ ...h, h: h.w }))), near: make(near, 'hanok'), far: make(far, 'hanok-far') };
  });
  const lod = (cam, nearDist = 1800, farDist = 14000) => {
    for (const t of tiles) {
      const d = boxDist(t.box, cam);
      t.near.visible = d < nearDist;
      t.far.visible = d >= nearDist && d < farDist;
    }
  };
  lod({ x: 0, y: 1e6, z: 0 });
  return { group, lod };
}

// ---------- Trees ----------
const SEASON_COL = {
  spring: { leaf: ['#8fbf5a', '#9ccc66', '#7fb24f'], ginkgo: ['#a3c862'], cherry: ['#f4c6d6', '#f7d4e0', '#efb6c9'], pine: ['#2f5233', '#36593a'], scale: 1 },
  summer: { leaf: ['#4d7d34', '#3f6f2d', '#5a8a3c'], ginkgo: ['#5d8c3a'], cherry: ['#4f7c37'], pine: ['#2c4f30', '#335637'], scale: 1 },
  autumn: { leaf: ['#c97a2e', '#d9a33b', '#a8432a', '#8f8a3a', '#b9602c'], ginkgo: ['#ecc53a', '#f2cf4a'], cherry: ['#b8562e', '#c46a35'], pine: ['#2f4f31', '#3a5834'], scale: 1 },
  winter: { leaf: ['#7a6b5a', '#857463', '#6d6152'], ginkgo: ['#7d705f'], cherry: ['#76675a'], pine: ['#2a4630', '#30502f'], scale: 0.72 },
};

// Round crown with smooth normals from few triangles.
function crown(r, y, detail) {
  const g = new THREE.IcosahedronGeometry(r, detail).scale(1, 0.92, 1).translate(0, y, 0);
  const p = g.attributes.position, n = g.attributes.normal;
  for (let i = 0; i < p.count; i++) {
    const v = new THREE.Vector3(p.getX(i), (p.getY(i) - y) / 0.92, p.getZ(i)).normalize();
    n.setXYZ(i, v.x, v.y, v.z);
  }
  g.deleteAttribute('uv');
  return g;
}

export function buildTrees(list) {
  const trunk = (h) => {
    const g = new THREE.CylinderGeometry(0.035, 0.05, h, 4, 1, true).translate(0, h / 2, 0);
    g.deleteAttribute('uv');
    return paint(g.toNonIndexed(), 0x5a4636);
  };
  const cone = (r, h, y) => {
    const g = new THREE.ConeGeometry(r, h, 6, 1, true).translate(0, y, 0);
    g.deleteAttribute('uv');
    return paint(g.toNonIndexed(), 0xffffff);
  };
  const decid = merge([trunk(0.42), paint(crown(0.3, 0.66, 0), 0xffffff)]);
  const conif = merge([trunk(0.3), cone(0.26, 0.55, 0.55), cone(0.19, 0.42, 0.8)]);
  const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 });
  const group = new THREE.Group();
  const tiles = byTile(list).map((tileSet) => {
    const box = tileBox(tileSet);
    const meshes = [tileSet.filter((t) => t.kind !== 1), tileSet.filter((t) => t.kind === 1)].filter((s) => s.length).map((set) => {
      const k = set[0].kind === 1 ? 1 : 0;
      const mesh = new THREE.InstancedMesh(k ? conif : decid, mat, set.length);
      mesh.userData.set = set;
      mesh.userData.k = k;
      mesh.castShadow = true;
      mesh.receiveShadow = false;
      mesh.name = k ? 'pines' : 'trees';
      group.add(mesh);
      return mesh;
    });
    return { box, meshes };
  });
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), axis = new THREE.Vector3(0, 1, 0), col = new THREE.Color();
  const setSeason = (season) => {
    const S = SEASON_COL[season];
    const r = rng(5);
    for (const t of tiles) {
      for (const mesh of t.meshes) {
        const k = mesh.userData.k;
        mesh.userData.set.forEach((tr, i) => {
          const pal = k ? S.pine : tr.kind === 2 ? S.ginkgo : tr.kind === 3 ? S.cherry : S.leaf;
          col.set(pal[Math.floor(r() * pal.length)]);
          col.offsetHSL(0, 0, (r() - 0.5) * 0.06);
          mesh.setColorAt(i, col);
          const sc = k ? 1 : S.scale;
          const w = tr.h * (k ? 0.55 : tr.kind === 2 ? 0.6 : 0.8) * sc;
          q.setFromAxisAngle(axis, r() * 6.28);
          m4.compose(new THREE.Vector3(tr.x, tr.y - 0.3, tr.z), q, new THREE.Vector3(w, tr.h * (k ? 1 : sc * 0.25 + 0.75), w));
          mesh.setMatrixAt(i, m4);
        });
        mesh.instanceMatrix.needsUpdate = true;
        if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
        mesh.computeBoundingSphere();
      }
    }
  };
  // Trees are only drawn near the camera; farther away the ground's green carries them.
  const lod = (cam, maxDist = 6000, shadowDist = 2500) => {
    for (const t of tiles) {
      const d = boxDist(t.box, cam);
      for (const m of t.meshes) {
        m.visible = d < maxDist;
        m.castShadow = d < shadowDist;
      }
    }
  };
  lod({ x: 0, y: 1e6, z: 0 });
  return { group, setSeason, lod };
}

export { unitBox, placed };
