// People: pedestrians on the sidewalks of busy streets, crowds in squares and plazas, walkers
// and cyclists along the Han River parks, people resting on the grass in the evening.
// Positions are a pure function of time (s = s0 + v t), so only groups near the camera are
// updated each frame; legs and arms swing in the vertex shader.
import * as THREE from 'three';
import { P } from './geo.js';
import { offsetLine, resample, Path3, frameMatrix, paint, merge, rng, clamp, smooth, TAU } from './util.js';

// Busy places: lon, lat, radius m, weight
const HOT = [
  ['명동', 126.985, 37.5625, 380, 1], ['종로', 126.989, 37.57, 650, 0.7], ['광화문', 126.9768, 37.572, 420, 0.8], ['시청', 126.978, 37.5655, 320, 0.7],
  ['강남역', 127.0276, 37.4985, 520, 1], ['홍대', 126.9235, 37.556, 520, 1], ['신촌', 126.9369, 37.5552, 420, 0.75], ['이태원', 126.9943, 37.5345, 380, 0.6],
  ['성수', 127.0559, 37.5446, 480, 0.65], ['잠실', 127.1001, 37.5133, 520, 0.8], ['여의도', 126.925, 37.524, 520, 0.6], ['동대문', 127.0092, 37.569, 480, 0.85],
  ['건대', 127.0692, 37.5404, 380, 0.65], ['가로수길', 127.023, 37.52, 320, 0.55], ['압구정', 127.0285, 37.5272, 320, 0.45], ['코엑스', 127.059, 37.5115, 420, 0.65],
  ['용산', 126.9648, 37.5298, 320, 0.5], ['영등포', 126.9076, 37.5157, 420, 0.65], ['노원', 127.0616, 37.6556, 380, 0.45], ['사당', 126.9815, 37.4765, 320, 0.45],
  ['신림', 126.9297, 37.4842, 320, 0.45], ['왕십리', 127.0371, 37.5612, 320, 0.45], ['서울역', 126.9715, 37.555, 320, 0.6], ['혜화', 127.0018, 37.5822, 320, 0.55],
  ['인사동', 126.985, 37.574, 260, 0.6], ['북촌', 126.985, 37.582, 320, 0.4], ['을지로', 126.991, 37.5663, 380, 0.6], ['합정', 126.9139, 37.5496, 300, 0.5],
  ['청량리', 127.047, 37.5801, 300, 0.45], ['천호', 127.1236, 37.5386, 300, 0.4], ['목동', 126.8751, 37.5245, 320, 0.4], ['마곡', 126.8355, 37.5600, 350, 0.35],
];

// Open places with crowds: lon, lat, half x, half z, rotation deg, walkers, standing
const PLAZAS = [
  ['광화문광장', 126.9766, 37.5729, 32, 250, 0, 150, 60], ['서울광장', 126.9781, 37.5654, 50, 34, 0, 80, 50], ['명동거리', 126.9855, 37.5627, 160, 110, 0, 260, 60],
  ['홍대거리', 126.9235, 37.5545, 190, 110, 20, 220, 70], ['강남대로', 127.0276, 37.499, 40, 260, 10, 160, 30], ['근정전 마당', 126.9769, 37.5787, 36, 50, 0, 60, 20],
  ['롯데월드타워 광장', 127.1012, 37.5122, 110, 40, 0, 90, 30], ['DDP', 127.0094, 37.5658, 130, 26, 0, 90, 20], ['코엑스 광장', 127.0585, 37.5108, 90, 30, -21, 80, 20],
  ['서울숲', 127.039, 37.544, 260, 220, 0, 110, 30], ['올림픽공원', 127.1215, 37.5207, 420, 380, 0, 120, 20], ['남산 정상', 126.9882, 37.5515, 60, 50, 0, 70, 30],
  ['인사동길', 126.9855, 37.5735, 25, 200, 30, 90, 15], ['성수 카페거리', 127.0559, 37.5446, 150, 100, 0, 110, 20], ['이태원로', 126.9943, 37.5345, 220, 25, 0, 90, 15],
];

// Riverside spots where people gather on summer evenings
const PICNIC = [[126.932, 37.5285], [126.9965, 37.5112], [127.067, 37.5298], [126.8965, 37.5535], [127.0185, 37.5185], [127.075, 37.5195], [126.948, 37.5168]];

function personGeo() {
  const parts = [];
  const add = (g, color, leg, tint) => {
    const p = paint(g, color);
    const n = p.attributes.position.count;
    p.setAttribute('aLeg', new THREE.BufferAttribute(new Float32Array(n).fill(leg), 1));
    p.setAttribute('aTint', new THREE.BufferAttribute(new Float32Array(n).fill(tint), 1));
    parts.push(p);
  };
  add(new THREE.BoxGeometry(0.14, 0.82, 0.15).translate(0, 0.41, 0.1), 0x2c3038, 1, 0);
  add(new THREE.BoxGeometry(0.14, 0.82, 0.15).translate(0, 0.41, -0.1), 0x2c3038, -1, 0);
  add(new THREE.BoxGeometry(0.26, 0.62, 0.42).translate(0, 1.12, 0), 0xffffff, 0, 1);
  add(new THREE.BoxGeometry(0.11, 0.58, 0.11).translate(0, 1.13, 0.27), 0xffffff, -2, 1);
  add(new THREE.BoxGeometry(0.11, 0.58, 0.11).translate(0, 1.13, -0.27), 0xffffff, 2, 1);
  add(new THREE.SphereGeometry(0.115, 8, 6).translate(0.01, 1.58, 0), 0xd9b08c, 0, 0);
  add(new THREE.SphereGeometry(0.118, 8, 4, 0, TAU, 0, Math.PI / 2).translate(-0.01, 1.6, 0), 0x231d1a, 0, 0);
  return merge(parts, ['position', 'normal', 'color', 'aLeg', 'aTint']);
}

function cyclistGeo() {
  const parts = [];
  const add = (g, color, tint) => {
    const p = paint(g, color);
    const n = p.attributes.position.count;
    p.setAttribute('aLeg', new THREE.BufferAttribute(new Float32Array(n), 1));
    p.setAttribute('aTint', new THREE.BufferAttribute(new Float32Array(n).fill(tint), 1));
    parts.push(p);
  };
  for (const x of [-0.55, 0.55]) add(new THREE.TorusGeometry(0.34, 0.035, 4, 14).translate(x, 0.36, 0), 0x222222, 0);
  add(new THREE.BoxGeometry(1.1, 0.06, 0.06).translate(0, 0.62, 0), 0x6bbf3a, 0);
  add(new THREE.BoxGeometry(0.06, 0.5, 0.06).translate(-0.15, 0.65, 0), 0x6bbf3a, 0);
  add(new THREE.BoxGeometry(0.28, 0.6, 0.38).rotateZ(-0.45).translate(0.0, 1.22, 0), 0xffffff, 1);
  add(new THREE.BoxGeometry(0.12, 0.62, 0.12).rotateZ(0.5).translate(-0.05, 0.75, 0.1), 0x2c3038, 0);
  add(new THREE.BoxGeometry(0.12, 0.62, 0.12).rotateZ(-0.3).translate(0.05, 0.75, -0.1), 0x2c3038, 0);
  add(new THREE.SphereGeometry(0.12, 8, 6).translate(0.22, 1.6, 0), 0xd9b08c, 0);
  add(new THREE.SphereGeometry(0.14, 8, 4, 0, TAU, 0, Math.PI / 2).translate(0.2, 1.62, 0), 0xf0f0f0, 0);
  return merge(parts, ['position', 'normal', 'color', 'aLeg', 'aTint']);
}

function peopleMaterial(U, walk) {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85 });
  const uWalk = { value: walk };
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = U.uTime;
    sh.uniforms.uWalk = uWalk;
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute float aLeg;\nattribute float aTint;\nuniform float uTime, uWalk;')
      .replace('#include <color_vertex>', `vColor = vec3(1.0);
vColor *= color;
#ifdef USE_INSTANCING_COLOR
vColor *= mix(vec3(1.0), instanceColor.rgb, aTint);
#endif`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
if (aLeg != 0.0 && uWalk > 0.0) {
  // stride phase follows the distance walked, so legs stop when people stop
  vec2 fwd = normalize(instanceMatrix[0].xz + 1e-5);
  float sw = sin(dot(instanceMatrix[3].xz, fwd) * 4.4);
  bool arm = abs(aLeg) > 1.5;
  float pivot = arm ? 1.4 : 0.82;
  float ang = sign(aLeg) * sw * (arm ? 0.42 : 0.5) * uWalk;
  vec2 d = vec2(transformed.x, transformed.y - pivot);
  transformed.x = d.x * cos(ang) - d.y * sin(ang);
  transformed.y = pivot + d.x * sin(ang) + d.y * cos(ang);
}`);
  };
  return m;
}

const CLOTHES = ['#2d3a4f', '#1f1f22', '#f2f2f0', '#8c2f39', '#3e5c76', '#c9b79c', '#5d6b4a', '#b8b8b8', '#d97b48', '#6f4e7c', '#e8d4b8', '#2f6f73', '#c94f4f', '#e3c34a', '#4a4a4a'];

export class People {
  constructor({ roads, river, terrain, skywalk, U, q }) {
    const r = rng(1234);
    this.terrain = terrain;
    this.groups = []; // { cx, cz, R, mesh, i0, n, items: [{ path, s0, v, th, kind }] }
    const walkers = [], standers = [], riders = [];
    const hy = (x, z) => terrain.heightAt(x, z) + 0.03;
    const busy = (x, z) => {
      let w = 0;
      for (const h of HOT) {
        const [hx, hz] = P(h[1], h[2]);
        const d = Math.hypot(x - hx, z - hz);
        w = Math.max(w, h[4] * smooth(h[3] * 1.7, h[3] * 0.35, d));
      }
      return w;
    };
    const group = (cx, cz, R, items, list) => {
      if (!items.length) return;
      list.push({ cx, cz, R, items });
    };

    // sidewalks along arterials: chunks of ~500 m, density from nearby busy places
    for (const rd of roads) {
      if (rd.t !== 'art' || !rd.pts) continue;
      const flat = rd.pts.map((p) => [p[0], p[2], p[1]]);
      for (const side of [-1, 1]) {
        const line = offsetLine(flat, side * (rd.width / 2 + 2.4));
        for (let i0 = 0; i0 < line.length - 2; i0 += 25) {
          const seg = line.slice(i0, Math.min(line.length, i0 + 26));
          if (seg.some((p, k) => rd.prof.deck[i0 + k] > -1e8 || Math.abs(p[2] - rd.prof.ground[i0 + k]) > 3)) continue;
          const mid = seg[seg.length >> 1];
          const w = busy(mid[0], mid[1]);
          const dc = Math.hypot(mid[0], mid[1]);
          const base = dc < 9000 ? 0.12 : 0.05;
          const weight = Math.max(base, w);
          const pts3 = seg.map((p) => [p[0], hy(p[0], p[1]), p[1]]);
          const back = offsetLine(seg, 1.1).reverse().map((p) => [p[0], hy(p[0], p[1]), p[1]]);
          const path = new Path3([...pts3, ...back], true);
          const n = Math.round((path.len / (110 - 92 * weight)) * q.people);
          const items = [];
          for (let k = 0; k < n; k++) items.push({ path, s0: r() * path.len, v: 1.05 + r() * 0.55, th: r() / Math.max(0.3, weight), hint: 0 });
          group(mid[0], mid[1], 300, items, walkers);
        }
      }
    }

    // plazas: people crossing in all directions, plus people standing around
    for (const [name, lon, lat, hx, hz, rot, nw, ns] of PLAZAS) {
      const [cx, cz] = P(lon, lat);
      const a = (rot * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
      const pt = () => {
        const u = (r() * 2 - 1) * hx, v = (r() * 2 - 1) * hz;
        const x = cx + u * c - v * s, z = cz + u * s + v * c;
        return [x, hy(x, z), z];
      };
      const items = [];
      for (let k = 0; k < Math.round(nw * q.people); k++) {
        const A = pt(), B = pt();
        if (Math.hypot(A[0] - B[0], A[2] - B[2]) < 12) continue;
        const path = new Path3([A, B], true);
        items.push({ path, s0: r() * path.len, v: 0.9 + r() * 0.6, th: r(), hint: 0 });
      }
      group(cx, cz, Math.max(hx, hz) + 200, items, walkers);
      const st = [];
      for (let k = 0; k < Math.round(ns * q.people); k++) {
        const p = pt();
        st.push({ x: p[0], y: p[1], z: p[2], rot: r() * TAU, th: r() });
        if (r() < 0.6) st.push({ x: p[0] + 0.7, y: p[1], z: p[2] + 0.3, rot: r() * TAU, th: st[st.length - 1].th });
      }
      group(cx, cz, Math.max(hx, hz) + 200, st, standers);
    }

    // Seoullo skywalk
    if (skywalk && skywalk.length > 2) {
      const items = [];
      const there = skywalk.map((p) => [p[0], p[1], p[2]]);
      const back = offsetLine(skywalk.map((p) => [p[0], p[2], p[1]]), 2.2).reverse().map((p) => [p[0], p[2], p[1]]);
      const path = new Path3([...there, ...back], true);
      for (let k = 0; k < Math.round(90 * q.people); k++) items.push({ path, s0: r() * path.len, v: 0.9 + r() * 0.5, th: r(), hint: 0 });
      const m = skywalk[skywalk.length >> 1];
      group(m[0], m[2], 700, items, walkers);
    }

    // Cheonggyecheon: walkways on both sides of the stream
    for (const l of river.lakes) {
      if (l.kind !== 'line') continue;
      const line = resample(l.line, 10);
      for (const side of [-1, 1]) {
        const w = offsetLine(line, side * 11).map((p) => [p[0], hy(p[0], p[1]), p[1]]);
        const path = new Path3([...w, ...w.slice().reverse()], true);
        const items = [];
        for (let k = 0; k < Math.round((path.len / 18) * q.people); k++) items.push({ path, s0: r() * path.len, v: 0.8 + r() * 0.5, th: r(), hint: 0 });
        for (let i0 = 0; i0 < items.length; i0 += 60) {
          const part = items.slice(i0, i0 + 60);
          const p = w[Math.floor(w.length / 2)];
          group(p[0], p[2], path.len / 2 + 300, part, walkers);
        }
      }
    }

    // Han River parks: walkers on the park path, cyclists on the bike path
    const parkLines = [river.northPark, river.southPark];
    for (const [k, line] of parkLines.entries()) {
      const side = k === 0 ? -1 : 1;
      const bike = resample(offsetLine(river.center, (i, p) => side * (p[2] / 2 + 26)), 25);
      for (let i0 = 0; i0 < line.length - 2; i0 += 34) {
        const seg = line.slice(i0, i0 + 35);
        if (seg.length < 3) continue;
        const pts = seg.map((p) => [p[0], hy(p[0], p[1]), p[1]]);
        const back = offsetLine(seg, 1.4).reverse().map((p) => [p[0], hy(p[0], p[1]), p[1]]);
        const path = new Path3([...pts, ...back], true);
        const items = [];
        for (let j = 0; j < Math.round((path.len / 45) * q.people); j++) items.push({ path, s0: r() * path.len, v: 0.9 + r() * 0.9, th: r(), hint: 0, run: r() < 0.25 });
        const mid = seg[seg.length >> 1];
        group(mid[0], mid[1], 900, items, walkers);
      }
      for (let i0 = 0; i0 < bike.length - 2; i0 += 60) {
        const seg = bike.slice(i0, i0 + 61);
        if (seg.length < 3) continue;
        const fwd = offsetLine(seg, 0.9).map((p) => [p[0], hy(p[0], p[1]), p[1]]);
        const back = offsetLine(seg, -0.9).reverse().map((p) => [p[0], hy(p[0], p[1]), p[1]]);
        const path = new Path3([...fwd, ...back], true);
        const items = [];
        for (let j = 0; j < Math.round((path.len / 70) * q.people); j++) items.push({ path, s0: r() * path.len, v: 4 + r() * 3.5, th: r(), hint: 0 });
        const mid = seg[seg.length >> 1];
        group(mid[0], mid[1], 1200, items, riders);
      }
    }

    // evening picnics on the grass
    for (const [lon, lat] of PICNIC) {
      const [cx, cz] = P(lon, lat);
      const st = [];
      for (let k = 0; k < Math.round(70 * q.people); k++) {
        const x = cx + (r() - 0.5) * 380, z = cz + (r() - 0.5) * 70;
        const n = 2 + Math.floor(r() * 3);
        const th = r();
        for (let j = 0; j < n; j++) {
          const a = (j / n) * TAU;
          st.push({ x: x + Math.cos(a) * 0.9, y: hy(x, z) - 0.55, z: z + Math.sin(a) * 0.9, rot: a + Math.PI, th, picnic: true });
        }
      }
      group(cx, cz, 900, st, standers);
    }

    this.walkMesh = this.makeMesh(personGeo(), peopleMaterial(U, 1), walkers, r);
    this.standMesh = this.makeMesh(personGeo(), peopleMaterial(U, 0), standers, r);
    this.rideMesh = this.makeMesh(cyclistGeo(), peopleMaterial(U, 0), riders, r);
    this.sets = [
      { mesh: this.walkMesh, groups: walkers, moving: true },
      { mesh: this.standMesh, groups: standers, moving: false },
      { mesh: this.rideMesh, groups: riders, moving: true },
    ];
    this.group = new THREE.Group();
    for (const s of this.sets) this.group.add(s.mesh);
    this.total = this.sets.reduce((a, s) => a + s.mesh.userData.capacity, 0);
    this.m4 = new THREE.Matrix4();
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.o = new Float64Array(6);
    this.active = { walk: 0, stand: 0, ride: 0 };
  }

  makeMesh(geo, mat, groups, r) {
    let n = 0;
    const col = new THREE.Color();
    for (const g of groups) {
      n += g.items.length;
      for (const it of g.items) it.c = col.set(CLOTHES[Math.floor(r() * CLOTHES.length)]).toArray();
    }
    const mesh = new THREE.InstancedMesh(geo, mat, Math.max(1, n));
    mesh.count = 0;
    mesh.frustumCulled = false;
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.setColorAt(0, col);
    mesh.instanceColor.setUsage(THREE.DynamicDrawUsage);
    mesh.userData.capacity = n;
    return mesh;
  }

  // Only people in groups near the camera are written, packed at the front of the buffers.
  // walk: share of people out on foot (0..1); ride: leisure riders; picnic: evening factor
  update(t, cam, walk, ride, picnic) {
    const o = this.o, m4 = this.m4;
    const R2 = 2600;
    const counts = [0, 0, 0];
    this.sets.forEach((set, si) => {
      const mesh = set.mesh, cols = mesh.instanceColor.array;
      let c = 0;
      for (const g of set.groups) {
        if (Math.hypot(cam.x - g.cx, cam.z - g.cz) - g.R > R2) continue;
        for (const it of g.items) {
          const share = si === 2 ? ride : it.picnic ? picnic : walk;
          if (it.th > share) continue;
          if (set.moving) {
            const v = it.run ? it.v * 2.4 : it.v;
            it.hint = it.path.at(it.s0 + v * t, o, it.hint);
            frameMatrix(m4, o[0], o[1], o[2], o[3], 0, o[5]);
          } else {
            frameMatrix(m4, it.x, it.y, it.z, Math.cos(it.rot), 0, Math.sin(it.rot));
          }
          mesh.setMatrixAt(c, m4);
          cols[c * 3] = it.c[0];
          cols[c * 3 + 1] = it.c[1];
          cols[c * 3 + 2] = it.c[2];
          c++;
        }
      }
      mesh.count = c;
      counts[si] = c;
      mesh.instanceMatrix.needsUpdate = true;
      mesh.instanceColor.needsUpdate = true;
    });
    this.active = { walk: counts[0], stand: counts[1], ride: counts[2] };
  }

  // Estimated number of people out right now across the whole city (shown in the UI).
  estimate(walk, ride, picnic) {
    let n = 0;
    for (const set of this.sets) {
      for (const g of set.groups) {
        for (const it of g.items) {
          const share = set.moving ? (set === this.sets[2] ? ride : walk) : it.picnic ? picnic : walk;
          if (it.th <= share) n++;
        }
      }
    }
    return n;
  }
}
