// River and lake surfaces, reflections of lights on the water, and Han River boats.
import * as THREE from 'three';
import { SKY_GLSL, lightPoints, pointCloud } from './fxmat.js';
import { WATER, BOUNDS, SIZE, P } from './geo.js';
import { offsetLine, resample, Path3, frameMatrix, paint, merge, rng } from './util.js';

export function waterMaterial(U) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uSunDir: U.uSunDir, uMoonDir: U.uMoonDir, uZenith: U.uZenith, uHorizon: U.uHorizon, uGlow: U.uGlow, uCityGlow: U.uCityGlow,
      uSunVis: U.uSunVis, uMoonVis: U.uMoonVis, uTime: U.uTime, uDay: U.uDay, uNight: U.uNight, uSunCol: U.uSunCol, uFog: U.uFogDensity, uFogCol: U.uFogCol,
      uRain: U.uRain, uOvercast: U.uOvercast,
    },
    vertexShader: /* glsl */ `
      varying vec3 vWP;
      void main() {
        vec4 w = modelMatrix * vec4(position, 1.0);
        vWP = w.xyz;
        gl_Position = projectionMatrix * viewMatrix * w;
      }`,
    fragmentShader: SKY_GLSL + /* glsl */ `
      uniform float uTime, uDay, uNight, uMoonVis, uFog, uRain, uOvercast;
      uniform vec3 uSunCol, uFogCol;
      varying vec3 vWP;
      float wh(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
      float wn(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
        return mix(mix(wh(i), wh(i+vec2(1,0)), f.x), mix(wh(i+vec2(0,1)), wh(i+vec2(1,1)), f.x), f.y); }
      void main() {
        vec3 toCam = cameraPosition - vWP;
        float dist = length(toCam);
        vec3 V = toCam / dist;
        vec2 p = vWP.xz;
        float t = uTime;
        vec2 g = vec2(0.0);
        g += vec2(0.80, 0.60) * 0.050 * cos(dot(vec2(0.80, 0.60), p) * 0.050 + t * 0.9);
        g += vec2(-0.6, 0.80) * 0.040 * cos(dot(vec2(-0.6, 0.80), p) * 0.090 + t * 1.3);
        g += vec2(0.20, -0.98) * 0.035 * cos(dot(vec2(0.20, -0.98), p) * 0.170 + t * 1.9);
        g += vec2(-0.9, -0.40) * 0.030 * cos(dot(vec2(-0.9, -0.40), p) * 0.310 + t * 2.6);
        g += vec2(0.5, 0.86) * 0.022 * cos(dot(vec2(0.5, 0.86), p) * 0.62 + t * 3.4);
        float fade = 1.0 / (1.0 + dist / 2500.0);
        vec2 nz = vec2(wn(p * 0.35 + t * 0.3) - 0.5, wn(p * 0.35 - t * 0.27 + 7.0) - 0.5) * 0.35;
        nz += vec2(wn(p * 1.7 + t), wn(p * 1.7 - t + 3.0)) * uRain * 0.6 - 0.3 * uRain;
        vec3 n = normalize(vec3(-(g.x + nz.x) * fade, 1.0, -(g.y + nz.y) * fade));
        vec3 R = reflect(-V, n);
        R.y = abs(R.y);
        vec3 refl = skyColor(R);
        float fres = 0.02 + 0.98 * pow(1.0 - max(dot(n, V), 0.0), 5.0);
        vec3 body = mix(vec3(0.010, 0.022, 0.03), vec3(0.06, 0.15, 0.16), uDay);
        vec3 col = mix(body, refl, fres);
        float spec = pow(max(dot(R, uSunDir), 0.0), 700.0) * uSunVis * (1.0 - uOvercast);
        col += uSunCol * spec * 30.0;
        col += uSunCol * pow(max(dot(R, uSunDir), 0.0), 40.0) * uSunVis * 0.25 * (1.0 - uOvercast);
        col += vec3(0.7, 0.8, 1.0) * pow(max(dot(R, uMoonDir), 0.0), 300.0) * uMoonVis * 3.0;
        float f = 1.0 - exp(-uFog * uFog * dist * dist);
        col = mix(col, uFogCol, f);
        gl_FragColor = vec4(col, 1.0);
      }`,
  });
}

export function buildWater(river, terrain, U) {
  const group = new THREE.Group();
  const mat = waterMaterial(U);
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(SIZE, SIZE).rotateX(-Math.PI / 2), mat);
  plane.position.set(BOUNDS.x0 + SIZE / 2, WATER, BOUNDS.z0 + SIZE / 2);
  plane.name = 'river';
  group.add(plane);
  for (const l of river.lakes) {
    let geo, y;
    if (l.kind === 'line') {
      const pts = l.line;
      const pos = [], idx = [];
      for (let i = 0; i < pts.length; i++) {
        const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
        const dx = b[0] - a[0], dz = b[1] - a[1], L = Math.hypot(dx, dz) || 1;
        const nx = -dz / L, nz = dx / L, w = l.w / 2 + 6;
        const yy = terrain.heightAt(pts[i][0], pts[i][1]) - 2.2;
        pos.push(pts[i][0] - nx * w, yy, pts[i][1] - nz * w, pts[i][0] + nx * w, yy, pts[i][1] + nz * w);
        if (i) idx.push(i * 2 - 2, i * 2, i * 2 - 1, i * 2 - 1, i * 2, i * 2 + 1);
      }
      geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
      geo.setIndex(idx);
      y = 0;
    } else {
      geo = new THREE.CircleGeometry(1, 40).rotateX(-Math.PI / 2).scale(l.rx + 10, 1, l.rz + 10).rotateY((-l.rot * Math.PI) / 180).translate(l.c[0], 0, l.c[1]);
      y = terrain.heightAt(l.c[0], l.c[1]) - 1.2;
    }
    const m = new THREE.Mesh(geo, mat);
    m.position.y = y;
    group.add(m);
  }
  return group;
}

// Streaks of light reflected on the water, stretched toward the camera.
export function buildReflections(lights, mask, U) {
  const n = lights.length;
  const geo = new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0);
  const a = new Float32Array(n * 4), c = new Float32Array(n * 3);
  lights.forEach((l, i) => {
    a.set([l.x, l.y, l.z, l.w || 5], i * 4);
    c.set([l.r, l.g, l.b], i * 3);
  });
  geo.setAttribute('aL', new THREE.InstancedBufferAttribute(a, 4));
  geo.setAttribute('aC', new THREE.InstancedBufferAttribute(c, 3));
  const mat = new THREE.ShaderMaterial({
    uniforms: { uMask: { value: mask }, uTime: U.uTime, uNight: U.uNight, uFog: U.uFogDensity },
    vertexShader: /* glsl */ `
      attribute vec4 aL; attribute vec3 aC;
      varying vec2 vUv; varying vec3 vC; varying vec2 vMap; varying float vFog;
      uniform float uFog;
      void main() {
        vec2 base = aL.xz;
        vec2 toCam = cameraPosition.xz - base;
        float dc = length(toCam);
        vec2 dir = toCam / max(dc, 1.0);
        vec2 perp = vec2(-dir.y, dir.x);
        // streaks stretch toward a low camera and shrink when seen from above
        float tanEl = max(cameraPosition.y - ${WATER.toFixed(1)}, 1.0) / max(dc, 1.0);
        float len = min(dc * 0.85, min(1100.0, (aL.y - ${WATER.toFixed(1)} + 10.0) * (1.6 + 1.2 / max(tanEl, 0.06))));
        float w = aL.w * (1.0 + dc / 9000.0);
        vec2 xz = base + dir * position.y * len + perp * position.x * w;
        vec3 wp = vec3(xz.x, ${(WATER + 0.06).toFixed(2)}, xz.y);
        vUv = vec2(position.x, position.y);
        vC = aC;
        vMap = (xz - vec2(${BOUNDS.x0.toFixed(1)}, ${BOUNDS.z0.toFixed(1)})) / ${SIZE.toFixed(1)};
        vec4 mv = viewMatrix * vec4(wp, 1.0);
        vFog = exp(-uFog * uFog * mv.z * mv.z * 0.6);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D uMask; uniform float uTime, uNight;
      varying vec2 vUv; varying vec3 vC; varying vec2 vMap; varying float vFog;
      float h1(float x){ return fract(sin(x * 91.7) * 4375.85); }
      void main() {
        float wet = texture2D(uMask, vMap).b;
        if (wet < 0.5) discard;
        float along = vUv.y;
        float across = exp(-vUv.x * vUv.x * 9.0);
        float k = floor(along * 70.0 + uTime * 3.0);
        float shimmer = 0.35 + 0.65 * h1(k + floor(uTime * 6.0) * 0.37);
        float fall = exp(-along * 2.2) * smoothstep(0.0, 0.04, along);
        gl_FragColor = vec4(min(vC, vec3(1.2)) * across * fall * shimmer * uNight * vFog * 0.42, 1.0);
      }`,
    blending: THREE.AdditiveBlending,
    transparent: true,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -4,
    polygonOffsetUnits: -8,
  });
  const mesh = new THREE.InstancedMesh(geo, mat, Math.max(1, n));
  mesh.count = n;
  mesh.frustumCulled = false;
  mesh.renderOrder = 3;
  mesh.name = 'reflections';
  return mesh;
}

// ---------- Boats ----------
function hull(len, beam, h, col) {
  const s = new THREE.Shape();
  s.moveTo(-len / 2, -beam / 2);
  s.lineTo(len * 0.3, -beam / 2);
  s.quadraticCurveTo(len / 2, -beam * 0.3, len / 2, 0);
  s.quadraticCurveTo(len / 2, beam * 0.3, len * 0.3, beam / 2);
  s.lineTo(-len / 2, beam / 2);
  s.closePath();
  const g = new THREE.ExtrudeGeometry(s, { depth: h, bevelEnabled: false });
  g.rotateX(-Math.PI / 2);
  return paint(g.translate(0, -h * 0.35, 0), col);
}

function cruiseGeo() {
  return merge([
    hull(62, 13, 3.2, 0xf2f2f0),
    paint(new THREE.BoxGeometry(44, 2.8, 11).translate(-4, 3.4, 0), 0xf7f7f5),
    paint(new THREE.BoxGeometry(32, 2.6, 9.5).translate(-6, 6.1, 0), 0xf7f7f5),
    paint(new THREE.BoxGeometry(8, 2.2, 6).translate(6, 8.5, 0), 0xe8e8e8),
    paint(new THREE.BoxGeometry(62.2, 0.5, 13.2).translate(0, 1.4, 0), 0x1f4f8a),
  ]);
}
function cruiseWin() {
  return merge([new THREE.BoxGeometry(42, 1.2, 11.1).translate(-4, 3.6, 0), new THREE.BoxGeometry(30, 1.1, 9.6).translate(-6, 6.2, 0)]);
}
function taxiBoatGeo() {
  return merge([hull(14, 4, 1.8, 0xf4c430), paint(new THREE.BoxGeometry(6, 1.8, 3.4).translate(-1, 2.0, 0), 0xffffff)]);
}
function taxiBoatWin() {
  return merge([new THREE.BoxGeometry(5.6, 0.8, 3.45).translate(-1, 2.2, 0)]);
}
function ferryGeo() {
  return merge([hull(34, 8, 2.6, 0xe9ecef), paint(new THREE.BoxGeometry(22, 2.6, 7).translate(-2, 2.8, 0), 0xf4f4f2), paint(new THREE.BoxGeometry(34.2, 0.4, 8.2).translate(0, 1.1, 0), 0xc23a2f)]);
}
function ferryWin() {
  return merge([new THREE.BoxGeometry(21, 1.1, 7.1).translate(-2, 3.0, 0)]);
}
function wakeGeo(len, width) {
  const g = new THREE.PlaneGeometry(len, width, 1, 1).rotateX(-Math.PI / 2).translate(-len / 2, 0.15, 0);
  return g;
}

export class Boats {
  constructor(river, U) {
    const r = rng(808);
    const center = river.center;
    // route segment: Yeouido to Jamsil, laterally offset
    const routes = [];
    const kinds = [
      { k: 'cruise', n: 5, speed: 4.5, geo: cruiseGeo(), win: cruiseWin(), len: 62, beam: 13 },
      { k: 'ferry', n: 4, speed: 6, geo: ferryGeo(), win: ferryWin(), len: 34, beam: 8 },
      { k: 'taxi', n: 7, speed: 10, geo: taxiBoatGeo(), win: taxiBoatWin(), len: 14, beam: 4 },
    ];
    const winMat = new THREE.MeshStandardMaterial({ color: 0x1b232b, roughness: 0.2, metalness: 0.3, emissive: 0xffe6b8, emissiveIntensity: 0 });
    const bodyMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.5, metalness: 0.1 });
    const wakeMat = new THREE.ShaderMaterial({
      uniforms: { uTime: U.uTime, uDay: U.uDay },
      vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }',
      fragmentShader: /* glsl */ `varying vec2 vUv; uniform float uTime, uDay;
        void main(){
          float x = 1.0 - vUv.x; // 0 at stern, 1 far behind
          float y = abs(vUv.y - 0.5) * 2.0;
          float edge = exp(-pow((y - x * 0.9) * 9.0, 2.0)) * (1.0 - x);
          float core = exp(-y * y * 40.0) * (1.0 - x) * (1.0 - x);
          float a = (edge * 0.7 + core * 0.8) * (0.7 + 0.3 * sin(x * 60.0 - uTime * 4.0));
          gl_FragColor = vec4(vec3(0.85, 0.9, 0.92) * a * (0.25 + 0.75 * uDay), a * 0.8);
        }`,
      transparent: true,
      depthWrite: false,
    });
    this.group = new THREE.Group();
    this.boats = [];
    const i0 = Math.floor(center.length * 0.22), i1 = Math.floor(center.length * 0.8);
    const seg = center.slice(i0, i1);
    for (const K of kinds) {
      const body = new THREE.InstancedMesh(K.geo, bodyMat, K.n);
      const win = new THREE.InstancedMesh(K.win, winMat, K.n);
      win.instanceMatrix = body.instanceMatrix;
      const wake = new THREE.InstancedMesh(wakeGeo(K.len * 4, K.beam * 6), wakeMat, K.n);
      wake.instanceMatrix = body.instanceMatrix;
      for (const m of [body, win, wake]) {
        m.frustumCulled = false;
        this.group.add(m);
      }
      body.castShadow = true;
      wake.renderOrder = 2;
      for (let i = 0; i < K.n; i++) {
        const off = (r() < 0.5 ? -1 : 1) * (80 + r() * 200);
        const a = offsetLine(seg, off);
        const b = offsetLine(seg, -off).reverse();
        const loop = resample([...a, ...b], 15).map((p) => [p[0], WATER, p[1]]);
        const path = new Path3(loop, true);
        this.boats.push({ body, i, path, s: r() * path.len, speed: K.speed * (0.85 + r() * 0.3), hint: 0, kind: K.k, th: r() });
      }
    }
    this.winMat = winMat;
    // navigation lights: 3 per boat
    const n = this.boats.length * 3;
    this.lp = new Float32Array(n * 3);
    const lc = new Float32Array(n * 3), ls = new Float32Array(n), lb = new Float32Array(n);
    for (let i = 0; i < this.boats.length; i++) {
      lc.set([3, 3, 3, 3.2, 0.2, 0.2, 0.2, 3.2, 0.5], i * 9);
      ls.set([1.6, 1.4, 1.4], i * 3);
    }
    this.lights = pointCloud(this.lp, lc, ls, lb, lightPoints(U, { minPx: 1.2, maxPx: 10 }));
    this.lights.geometry.attributes.position.setUsage(THREE.DynamicDrawUsage);
    this.group.add(this.lights);
    this.m4 = new THREE.Matrix4();
    this.o = new Float64Array(6);
    this.zero = new THREE.Matrix4().makeScale(0, 0, 0);
    this.active = 0;
  }

  update(dt, t, service) {
    const o = this.o;
    let active = 0;
    for (let k = 0; k < this.boats.length; k++) {
      const b = this.boats[k];
      const on = b.th < service;
      if (!on) {
        b.body.setMatrixAt(b.i, this.zero);
        b.body.instanceMatrix.needsUpdate = true;
        this.lights.geometry.attributes.size.array.fill(0, k * 3, k * 3 + 3);
        continue;
      }
      active++;
      b.s += b.speed * dt;
      b.hint = b.path.at(b.s, o, b.hint);
      const bob = Math.sin(t * 1.3 + k) * 0.15;
      frameMatrix(this.m4, o[0], WATER + bob, o[2], o[3], 0, o[5]);
      b.body.setMatrixAt(b.i, this.m4);
      b.body.instanceMatrix.needsUpdate = true;
      const lp = this.lp, j = k * 9;
      const sx = -o[5], sz = o[3];
      lp[j] = o[0]; lp[j + 1] = WATER + 10; lp[j + 2] = o[2];
      lp[j + 3] = o[0] - sx * 4; lp[j + 4] = WATER + 4; lp[j + 5] = o[2] - sz * 4;
      lp[j + 6] = o[0] + sx * 4; lp[j + 7] = WATER + 4; lp[j + 8] = o[2] + sz * 4;
      this.lights.geometry.attributes.size.array.set([1.6, 1.4, 1.4], k * 3);
    }
    this.lights.geometry.attributes.position.needsUpdate = true;
    this.lights.geometry.attributes.size.needsUpdate = true;
    this.active = active;
  }

  positionOf(k, out) {
    const b = this.boats[k];
    b.path.at(b.s, out, b.hint);
    return out;
  }
}
