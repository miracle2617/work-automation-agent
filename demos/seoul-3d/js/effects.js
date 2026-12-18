// Effects: fireworks over Yeouido, the Banpo Bridge Moonlight Rainbow Fountain, rain and snow.
// Particles are computed in the vertex shader from a few per-particle constants and the time.
import * as THREE from 'three';
import { P, WATER } from './geo.js';
import { rng, TAU, smooth } from './util.js';

const glowFrag = /* glsl */ `
  varying vec3 vC;
  varying float vA;
  void main() {
    vec2 c = gl_PointCoord * 2.0 - 1.0;
    float d = dot(c, c);
    if (d > 1.0) discard;
    float g = exp(-d * 3.0) + 0.4 * exp(-d * 16.0);
    gl_FragColor = vec4(vC * g * vA, 1.0);
  }`;

// ---------- fireworks ----------
export class Fireworks {
  constructor(U, q) {
    this.U = U;
    this.slots = 18;
    this.per = Math.round(260 * (q.fx ?? 1));
    const n = this.slots * this.per;
    const r = rng(2024);
    const dir = new Float32Array(n * 3), seed = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      // even spread on a sphere with a little randomness in speed
      const u = r() * 2 - 1, a = r() * TAU, s = Math.sqrt(1 - u * u);
      const sp = 0.82 + r() * 0.18;
      dir.set([s * Math.cos(a) * sp, u * sp, s * Math.sin(a) * sp], i * 3);
      seed[i] = r();
    }
    this.origin = new Float32Array(n * 3);
    this.t0 = new Float32Array(n).fill(-1000);
    this.col = new Float32Array(n * 3);
    this.kind = new Float32Array(n);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(this.origin, 3));
    g.setAttribute('dir', new THREE.BufferAttribute(dir, 3));
    g.setAttribute('seed', new THREE.BufferAttribute(seed, 1));
    g.setAttribute('t0', new THREE.BufferAttribute(this.t0, 1));
    g.setAttribute('pcol', new THREE.BufferAttribute(this.col, 3));
    g.setAttribute('kind', new THREE.BufferAttribute(this.kind, 1));
    this.geo = g;
    const mat = new THREE.ShaderMaterial({
      uniforms: { uTime: U.uTime, uScale: U.uScale, uFog: U.uFogDensity },
      vertexShader: /* glsl */ `
        attribute vec3 dir; attribute float seed; attribute float t0; attribute vec3 pcol; attribute float kind;
        uniform float uTime, uScale, uFog;
        varying vec3 vC; varying float vA;
        void main() {
          float age = uTime - t0;
          vec3 p = position;
          float a = 0.0;
          float size = 0.0;
          if (age >= 0.0) {
            if (age < 1.6) {
              // rocket going up with a faint trail
              float k = age / 1.6;
              p.y -= (1.0 - k * (2.0 - k)) * 170.0;
              p += dir * 2.0 * seed;
              a = seed < 0.05 ? 1.0 : 0.0;
              size = 2.2;
              vC = vec3(1.0, 0.8, 0.5) * 2.0;
            } else {
              float b = age - 1.6;
              float speed = kind > 0.5 ? 38.0 : 52.0;
              float drag = 1.0 - exp(-b * 1.15);
              p += dir * speed * drag / 1.15;
              p.y -= 4.9 * b * b * 0.55;
              float life = 2.6 + seed * 1.2;
              a = (1.0 - smoothstep(life * 0.45, life, b));
              float sparkle = kind > 1.5 ? (0.5 + 0.5 * step(0.5, fract(uTime * 9.0 + seed * 7.0))) : 1.0;
              a *= sparkle;
              vec3 c = pcol;
              if (kind > 0.5 && kind < 1.5) c = mix(pcol, vec3(1.0, 0.85, 0.5), smoothstep(0.6, 1.6, b));
              vC = c * (2.4 + 3.0 * exp(-b * 3.0));
              size = 3.0 + 3.0 * exp(-b * 2.5);
            }
          }
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          float dist = -mv.z;
          vA = a * exp(-uFog * uFog * dist * dist * 0.4);
          gl_PointSize = a > 0.001 ? clamp(size * uScale / max(dist, 1.0), 1.5, 40.0) : 0.0;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: glowFrag,
      blending: THREE.AdditiveBlending,
      transparent: true,
      depthWrite: false,
    });
    this.points = new THREE.Points(g, mat);
    this.points.frustumCulled = false;
    this.group = this.points;
    // launch sites: barges in front of Yeouido Hangang Park
    this.sites = [P(126.9345, 37.5258), P(126.9385, 37.5236), P(126.9425, 37.5214)];
    this.next = 0;
    this.r = rng(77);
    this.showUntil = -1;
    this.nextBurst = 0;
  }

  start(t, seconds = 75) {
    this.showUntil = t + seconds;
    this.nextBurst = t;
  }

  get active() {
    return this.showUntil > 0;
  }

  update(t) {
    const r = this.r;
    if (this.showUntil > 0 && t < this.showUntil && t >= this.nextBurst) {
      const finale = this.showUntil - t < 12;
      const count = finale ? 3 : 1;
      for (let c = 0; c < count; c++) this.burst(t + c * 0.18);
      this.nextBurst = t + (finale ? 0.35 : 0.7 + r() * 1.1);
    }
    if (this.showUntil > 0 && t > this.showUntil + 6) this.showUntil = -1;
  }

  burst(t) {
    const r = this.r;
    const s = this.slots, per = this.per;
    const slot = this.next++ % s;
    const [sx, sz] = this.sites[Math.floor(r() * this.sites.length)];
    const x = sx + (r() - 0.5) * 120, z = sz + (r() - 0.5) * 60, y = WATER + 230 + r() * 160;
    const pal = [[1, 0.25, 0.3], [0.3, 0.6, 1], [1, 0.8, 0.3], [0.5, 1, 0.45], [1, 0.45, 0.95], [1, 1, 1], [1, 0.55, 0.15]];
    const c1 = pal[Math.floor(r() * pal.length)], c2 = pal[Math.floor(r() * pal.length)];
    const kind = r() < 0.3 ? 1 : r() < 0.5 ? 2 : 0;
    const i0 = slot * per;
    for (let i = i0; i < i0 + per; i++) {
      this.origin.set([x, y, z], i * 3);
      this.t0[i] = t;
      const c = (i - i0) % 3 === 0 ? c2 : c1;
      this.col.set(c, i * 3);
      this.kind[i] = kind;
    }
    for (const k of ['position', 't0', 'pcol', 'kind']) {
      const a = this.geo.attributes[k];
      a.addUpdateRange(i0 * a.itemSize, per * a.itemSize);
      a.needsUpdate = true;
    }
  }
}

// ---------- Banpo Bridge Moonlight Rainbow Fountain ----------
export class Fountain {
  constructor(run, U, q) {
    this.on = 0;
    this.group = new THREE.Group();
    if (!run) return;
    const per = Math.round(14 * (q.fx ?? 1));
    const nozzles = [];
    const n = Math.max(40, Math.round(run.L / 6));
    for (let k = 1; k < n; k++) {
      const a = run.at(k / n);
      for (const side of [-1, 1]) nozzles.push({ p: [a.p[0] + a.n[0] * side * (run.W / 2 + 0.5), a.p[1] - 1.2, a.p[2] + a.n[1] * side * (run.W / 2 + 0.5)], d: [a.n[0] * side, a.n[1] * side], k: k / n });
    }
    const N = nozzles.length * per;
    const pos = new Float32Array(N * 3), dir = new Float32Array(N * 2), ph = new Float32Array(N), u = new Float32Array(N);
    const r = rng(5);
    nozzles.forEach((nz, i) => {
      for (let j = 0; j < per; j++) {
        const m = i * per + j;
        pos.set(nz.p, m * 3);
        dir.set(nz.d, m * 2);
        ph[m] = (j + r() * 0.6) / per;
        u[m] = nz.k;
      }
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('dir', new THREE.BufferAttribute(dir, 2));
    g.setAttribute('ph', new THREE.BufferAttribute(ph, 1));
    g.setAttribute('u', new THREE.BufferAttribute(u, 1));
    this.uOn = { value: 0 };
    const mat = new THREE.ShaderMaterial({
      uniforms: { uTime: U.uTime, uScale: U.uScale, uNight: U.uNight, uFog: U.uFogDensity, uOn: this.uOn, uWater: { value: WATER } },
      vertexShader: /* glsl */ `
        attribute vec2 dir; attribute float ph; attribute float u;
        uniform float uTime, uScale, uNight, uFog, uOn, uWater;
        varying vec3 vC; varying float vA;
        vec3 hue(float h) { return clamp(abs(fract(h + vec3(0.0, 0.6667, 0.3333)) * 6.0 - 3.0) - 1.0, 0.0, 1.0); }
        void main() {
          // the arc reaches out 20-45 m and swings in slow waves along the bridge
          float wave = 0.5 + 0.5 * sin(uTime * 0.9 - u * 40.0) * sin(uTime * 0.23 + u * 7.0);
          float reach = mix(16.0, 44.0, wave);
          float T = 2.2;
          float t = fract(uTime / T + ph) * T;
          float vy = 9.81 * T * 0.5 * 0.92;
          vec3 p = position;
          float h = (reach / T) * t;
          p.x += dir.x * h;
          p.z += dir.y * h;
          p.y += vy * t - 4.905 * t * t;
          float alive = step(uWater, p.y) * uOn;
          vec3 day = vec3(0.85, 0.9, 0.95) * 0.9;
          vec3 night = hue(fract(u * 3.0 + uTime * 0.05)) * 2.6 + 0.2;
          vC = mix(day, night, uNight);
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          float dist = -mv.z;
          vA = alive * (0.35 + 0.65 * uNight) * exp(-uFog * uFog * dist * dist * 0.5);
          gl_PointSize = alive > 0.0 ? clamp(2.6 * uScale / max(dist, 1.0), 1.0, 28.0) : 0.0;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: glowFrag,
      blending: THREE.AdditiveBlending,
      transparent: true,
      depthWrite: false,
    });
    const pts = new THREE.Points(g, mat);
    pts.frustumCulled = false;
    this.group.add(pts);
    this.until = -1;
  }

  start(t, seconds = 120) {
    this.until = t + seconds;
  }

  update(t, dt) {
    const target = this.until > t ? 1 : 0;
    this.on += (target - this.on) * Math.min(1, dt * 1.5);
    if (this.uOn) this.uOn.value = this.on;
  }
}

// ---------- rain and snow around the camera ----------
export class Precip {
  constructor(U) {
    const r = rng(9);
    const N = 9000;
    const seed = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) seed.set([r(), r(), r()], i * 3);
    // rain: short streaks as line segments (two vertices per drop)
    const rp = new Float32Array(N * 2 * 3), rs = new Float32Array(N * 2 * 3), re = new Float32Array(N * 2);
    for (let i = 0; i < N; i++) {
      rs.set([seed[i * 3], seed[i * 3 + 1], seed[i * 3 + 2], seed[i * 3], seed[i * 3 + 1], seed[i * 3 + 2]], i * 6);
      re[i * 2 + 1] = 1;
    }
    const rg = new THREE.BufferGeometry();
    rg.setAttribute('position', new THREE.BufferAttribute(rp, 3));
    rg.setAttribute('seed', new THREE.BufferAttribute(rs, 3));
    rg.setAttribute('end', new THREE.BufferAttribute(re, 1));
    this.uniforms = { uTime: U.uTime, uCam: { value: new THREE.Vector3() }, uAmt: { value: 0 }, uSize: { value: 260 }, uDay: U.uDay };
    this.rain = new THREE.LineSegments(rg, new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      vertexShader: /* glsl */ `
        attribute vec3 seed; attribute float end;
        uniform float uTime, uAmt, uSize; uniform vec3 uCam;
        varying float vA;
        void main() {
          vec3 p = seed * uSize - uSize * 0.5;
          p.y = fract(seed.y - uTime * 9.0 * (0.9 + seed.x * 0.2) / uSize) * uSize - uSize * 0.5;
          p.xz = mod(p.xz - uCam.xz + uSize * 0.5, uSize) - uSize * 0.5;
          vec3 w = uCam + p;
          w.y += end * 1.6;
          w.x += end * 0.25;
          vA = step(seed.z, uAmt) * (0.25 + 0.3 * end);
          gl_Position = projectionMatrix * viewMatrix * vec4(w, 1.0);
        }`,
      fragmentShader: 'varying float vA; uniform float uDay; void main(){ gl_FragColor = vec4(vec3(0.75, 0.8, 0.88) * (0.35 + 0.65 * uDay), vA); }',
      transparent: true,
      depthWrite: false,
    }));
    this.rain.frustumCulled = false;
    // snow: soft flakes drifting down
    const sg = new THREE.BufferGeometry();
    sg.setAttribute('position', new THREE.BufferAttribute(new Float32Array(N * 3), 3));
    sg.setAttribute('seed', new THREE.BufferAttribute(seed, 3));
    this.snow = new THREE.Points(sg, new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      vertexShader: /* glsl */ `
        attribute vec3 seed;
        uniform float uTime, uAmt, uSize; uniform vec3 uCam;
        varying float vA;
        void main() {
          vec3 p = seed * uSize - uSize * 0.5;
          p.y = fract(seed.y - uTime * 1.1 * (0.8 + seed.x * 0.4) / uSize) * uSize - uSize * 0.5;
          p.x += sin(uTime * 0.7 + seed.z * 30.0) * 1.5;
          p.z += cos(uTime * 0.5 + seed.x * 30.0) * 1.5;
          p.xz = mod(p.xz - uCam.xz + uSize * 0.5, uSize) - uSize * 0.5;
          vec4 mv = viewMatrix * vec4(uCam + p, 1.0);
          vA = step(seed.z, uAmt);
          gl_PointSize = vA > 0.0 ? clamp(260.0 / max(-mv.z, 1.0), 1.0, 9.0) : 0.0;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: 'varying float vA; uniform float uDay; void main(){ vec2 c = gl_PointCoord * 2.0 - 1.0; float d = dot(c,c); if (d > 1.0) discard; gl_FragColor = vec4(vec3(0.95) * (0.45 + 0.55 * uDay), vA * (1.0 - d) * 0.9); }',
      transparent: true,
      depthWrite: false,
    }));
    this.snow.frustumCulled = false;
    this.group = new THREE.Group();
    this.group.add(this.rain, this.snow);
  }

  // kind: 'rain' | 'snow' | null; camera position; distance to the ground target scales the volume
  update(kind, cam, dist) {
    this.uniforms.uCam.value.copy(cam);
    const size = Math.min(900, Math.max(120, dist * 0.35));
    this.uniforms.uSize.value = size;
    const amt = kind ? smooth(3000, 400, dist) * 0.9 + 0.1 : 0;
    this.uniforms.uAmt.value = amt;
    this.rain.visible = kind === 'rain' && amt > 0.01;
    this.snow.visible = kind === 'snow' && amt > 0.01;
  }
}
