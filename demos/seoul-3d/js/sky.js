// Sky dome, sun and moon, stars, clouds, lights, fog, exposure and environment lighting.
import * as THREE from 'three';
import { SKY_GLSL } from './fxmat.js';
import { sunPosition, moonPosition } from './sim.js';
import { clamp, lerp, smooth, rng } from './util.js';
import { BOUNDS, SIZE } from './geo.js';

const KEYS = [-18, -10, -4, 0, 4, 10, 25, 60];
const ZEN = ['#02040b', '#070c20', '#1a2a52', '#2c4b84', '#3e68a6', '#4a7fc3', '#4f8ad0', '#4886cf'];
const HOR = ['#090d18', '#1a1e30', '#5e4c62', '#de875a', '#eeb07c', '#c6d2da', '#bfd3e4', '#c6dbee'];
const GLOW = ['#000000', '#0c0606', '#8a4230', '#ff7a38', '#ffa35c', '#a89a80', '#4a4440', '#2e2824'];

function keyed(table, el) {
  const cols = table.map((h) => new THREE.Color(h));
  if (el <= KEYS[0]) return cols[0].clone();
  for (let i = 1; i < KEYS.length; i++) {
    if (el <= KEYS[i]) return cols[i - 1].clone().lerp(cols[i], (el - KEYS[i - 1]) / (KEYS[i] - KEYS[i - 1]));
  }
  return cols[cols.length - 1].clone();
}

function skyMaterial(U, stars) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uSunDir: U.uSunDir, uMoonDir: U.uMoonDir, uZenith: U.uZenith, uHorizon: U.uHorizon, uGlow: U.uGlow, uCityGlow: U.uCityGlow,
      uSunVis: U.uSunVis, uMoonVis: U.uMoonVis, uStars: stars ? U.uStars : { value: 0 }, uFogCol: U.uFogCol, uTime: U.uTime, uSunCol: U.uSunCol, uOvercast: U.uOvercast,
    },
    vertexShader: `varying vec3 vDir; void main(){ vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: SKY_GLSL + /* glsl */ `
      uniform float uMoonVis, uStars, uTime, uOvercast;
      uniform vec3 uSunCol, uFogCol;
      varying vec3 vDir;
      float sh(vec3 p){ return fract(sin(dot(p, vec3(12.989, 78.233, 37.719))) * 43758.5453); }
      void main() {
        vec3 d = normalize(vDir);
        vec3 col = skyColor(d);
        float sd = dot(d, uSunDir);
        col += uSunCol * smoothstep(0.99988, 0.99995, sd) * uSunVis * 40.0 * (1.0 - uOvercast);
        float md = dot(d, uMoonDir);
        col += vec3(0.85, 0.9, 1.0) * smoothstep(0.99982, 0.9999, md) * uMoonVis * 4.0 * (1.0 - uOvercast);
        col += vec3(0.35, 0.42, 0.6) * pow(max(md, 0.0), 600.0) * uMoonVis * 0.35;
        if (uStars > 0.001 && d.y > 0.02) {
          vec3 p = d * 260.0;
          vec3 i = floor(p);
          float h = sh(i);
          if (h > 0.9965) {
            vec3 f = fract(p) - 0.5;
            float s = smoothstep(0.32, 0.0, length(f));
            float tw = 0.55 + 0.45 * sin(uTime * (1.5 + h * 3.0) + h * 400.0);
            col += vec3(1.0, 0.94, 0.86) * s * tw * uStars * smoothstep(0.02, 0.3, d.y) * 1.6 * (1.0 - uOvercast);
          }
        }
        vec3 grey = vec3(dot(col, vec3(0.3, 0.5, 0.2)));
        col = mix(col, grey * 0.85, uOvercast * 0.75);
        col = mix(col, uFogCol, (1.0 - smoothstep(-0.03, 0.07, d.y)) * 0.9);
        gl_FragColor = vec4(col, 1.0);
      }`,
    side: THREE.BackSide,
    depthWrite: false,
    fog: false,
  });
}

// Soft puffy cloud sprites in a 2x2 atlas.
function cloudTexture() {
  const N = 512;
  const cv = document.createElement('canvas');
  cv.width = cv.height = N;
  const ctx = cv.getContext('2d');
  const r = rng(11);
  for (let t = 0; t < 4; t++) {
    const ox = (t % 2) * 256, oy = Math.floor(t / 2) * 256;
    for (let k = 0; k < 26; k++) {
      const x = ox + 128 + (r() - 0.5) * 150, y = oy + 140 + (r() - 0.5) * 50 - Math.abs(r() - 0.5) * 40;
      const rad = 28 + r() * 46;
      const g = ctx.createRadialGradient(x, y, 0, x, y, rad);
      g.addColorStop(0, 'rgba(255,255,255,0.55)');
      g.addColorStop(0.6, 'rgba(255,255,255,0.22)');
      g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(x, y, rad, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

function buildClouds(U, count = 160) {
  const r = rng(31);
  const geo = new THREE.PlaneGeometry(1, 1);
  const info = new Float32Array(count * 4);
  const mesh = new THREE.InstancedMesh(geo, null, count);
  const m4 = new THREE.Matrix4();
  for (let i = 0; i < count; i++) {
    m4.makeTranslation(BOUNDS.x0 + r() * SIZE * 1.6 - SIZE * 0.3, 1300 + r() * 1500, BOUNDS.z0 + r() * SIZE * 1.6 - SIZE * 0.3);
    mesh.setMatrixAt(i, m4);
    info[i * 4] = 1400 + r() * 2600;
    info[i * 4 + 1] = Math.floor(r() * 4);
    info[i * 4 + 2] = r();
    info[i * 4 + 3] = r();
  }
  geo.setAttribute('aCloud', new THREE.InstancedBufferAttribute(info, 4));
  mesh.material = new THREE.ShaderMaterial({
    uniforms: {
      uTex: { value: cloudTexture() }, uTime: U.uTime, uCover: U.uCloudCover, uSunCol: U.uSunCol, uAmb: U.uCloudAmb, uFog: U.uFogDensity, uFogCol: U.uFogCol, uSunDir: U.uSunDir,
    },
    vertexShader: /* glsl */ `
      attribute vec4 aCloud;
      uniform float uTime, uCover;
      varying vec2 vUv; varying float vA; varying float vFog; varying float vSun;
      uniform float uFog; uniform vec3 uSunDir;
      void main() {
        vec3 c = (instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
        c.x = mod(c.x + uTime * 6.0 - ${(BOUNDS.x0 - SIZE * 0.3).toFixed(1)}, ${(SIZE * 1.6).toFixed(1)}) + ${(BOUNDS.x0 - SIZE * 0.3).toFixed(1)};
        vec3 right = vec3(viewMatrix[0][0], viewMatrix[1][0], viewMatrix[2][0]);
        vec3 up = vec3(0.0, 1.0, 0.0);
        float s = aCloud.x;
        vec3 wp = c + right * position.x * s + up * position.y * s * 0.5;
        float t = aCloud.y;
        vUv = (uv + vec2(mod(t, 2.0), floor(t / 2.0))) * 0.5;
        vA = smoothstep(aCloud.z - 0.15, aCloud.z + 0.05, uCover);
        vec4 mv = viewMatrix * vec4(wp, 1.0);
        float dist = -mv.z;
        // seen from above, sprite clouds read as smudges on the map: fade them out, and fade very near ones
        vA *= (1.0 - smoothstep(c.y - 900.0, c.y + 300.0, cameraPosition.y)) * smoothstep(700.0, 2600.0, dist);
        vFog = 1.0 - exp(-uFog * uFog * dist * dist * 0.5);
        vSun = 0.6 + 0.4 * dot(normalize(vec3(right.x, 0.3, right.z)) * sign(position.x), uSunDir);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D uTex; uniform vec3 uSunCol, uAmb, uFogCol;
      varying vec2 vUv; varying float vA; varying float vFog; varying float vSun;
      void main() {
        vec4 t = texture2D(uTex, vUv);
        float a = t.a * vA;
        if (a < 0.01) discard;
        float shade = mix(0.75, 1.1, vUv.y * 2.0 - floor(vUv.y * 2.0));
        vec3 col = uAmb + uSunCol * 0.55 * shade * vSun;
        col = mix(col, uFogCol, vFog * 0.8);
        gl_FragColor = vec4(col * a, a);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor,
    blendDst: THREE.OneMinusSrcAlphaFactor,
  });
  mesh.frustumCulled = false;
  mesh.renderOrder = 5;
  mesh.name = 'clouds';
  return mesh;
}

export class Sky {
  constructor(renderer, scene, U, q) {
    this.renderer = renderer;
    this.scene = scene;
    this.U = U;
    this.dome = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 24), skyMaterial(U, true));
    this.dome.scale.setScalar(60000);
    this.dome.frustumCulled = false;
    this.dome.renderOrder = -10;
    scene.add(this.dome);
    this.clouds = buildClouds(U);
    scene.add(this.clouds);

    this.sun = new THREE.DirectionalLight(0xffffff, 3);
    this.sun.castShadow = q.shadows > 0;
    if (q.shadows) {
      this.sun.shadow.mapSize.set(q.shadows, q.shadows);
      this.sun.shadow.bias = -0.0004;
      this.sun.shadow.normalBias = 1.2;
      const cam = this.sun.shadow.camera;
      cam.near = 10;
      cam.far = 30000;
    }
    scene.add(this.sun, this.sun.target);
    this.hemi = new THREE.HemisphereLight(0x8899bb, 0x443c30, 0.4);
    scene.add(this.hemi);
    scene.fog = new THREE.FogExp2(0x9fb3c8, 0.00004);

    this.envScene = new THREE.Scene();
    const envDome = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 16), skyMaterial(U, false));
    envDome.scale.setScalar(100);
    this.envScene.add(envDome);
    this.pmrem = new THREE.PMREMGenerator(renderer);
    this.envRT = null;
    this.lastEnvEl = 999;
    this.lastEnvT = -99;
    this.state = {};
  }

  // Updates everything that depends on the clock. Returns a state summary.
  update(clock, camera, target, t, weather) {
    const U = this.U;
    const sun = sunPosition(clock.doy, clock.minutes);
    const moon = moonPosition(clock.ms, sun);
    const el = (sun.el * 180) / Math.PI;
    U.uSunDir.value.set(...sun.dir);
    U.uMoonDir.value.set(...moon.dir);
    const over = weather.overcast;
    U.uOvercast.value = over;
    U.uZenith.value.copy(keyed(ZEN, el));
    U.uHorizon.value.copy(keyed(HOR, el));
    U.uGlow.value.copy(keyed(GLOW, el)).multiplyScalar(1 - over * 0.8);
    const day = smooth(-6, 8, el);
    const night = 1 - smooth(-7, 1.5, el);
    U.uDay.value = day;
    U.uNight.value = night;
    U.uBeacon.value = 0.35 + 0.65 * night;
    U.uSunVis.value = smooth(-1.5, 0.5, el);
    U.uMoonVis.value = smooth(-2, 4, (moon.el * 180) / Math.PI) * (0.3 + 0.7 * moon.illum) * night;
    U.uStars.value = smooth(-8, -14, el) * 0.8 + smooth(-4, -9, el) * 0.2;
    U.uCityGlow.value.setRGB(0.16, 0.1, 0.07).multiplyScalar(night * (1 + over * 1.5));

    // key light: the sun, or the moon at night
    const sunCol = el < 0 ? new THREE.Color('#ff9a5a') : new THREE.Color().lerpColors(new THREE.Color('#ffa66a'), new THREE.Color('#fff4e4'), smooth(0, 22, el));
    U.uSunCol.value.copy(sunCol);
    const sunI = smooth(-2, 6, el) * (0.6 + 2.6 * smooth(0, 35, el)) * (1 - over * 0.75);
    const moonI = night * (0.06 + 0.22 * moon.illum) * smooth(-2, 10, (moon.el * 180) / Math.PI) * (1 - over * 0.7);
    const useMoon = sunI < moonI;
    const dir = useMoon ? moon.dir : sun.dir;
    this.sun.color.copy(useMoon ? new THREE.Color('#9fb2e6') : sunCol);
    this.sun.intensity = Math.max(sunI, moonI);
    const dist = camera.position.distanceTo(target);
    const half = clamp(dist * 0.85, 250, 5200);
    this.sun.position.set(target.x + dir[0] * 12000, target.y + Math.max(dir[1], 0.05) * 12000, target.z + dir[2] * 12000);
    this.sun.target.position.copy(target);
    if (this.sun.castShadow) {
      const c = this.sun.shadow.camera;
      if (Math.abs(c.right - half) > half * 0.15) {
        c.left = -half; c.right = half; c.top = half; c.bottom = -half;
        c.updateProjectionMatrix();
      }
    }
    this.hemi.color.copy(U.uZenith.value).lerp(new THREE.Color('#b8c8dc'), 0.4 * day);
    this.hemi.groundColor.set(day > 0.3 ? '#5a5244' : '#2a2018');
    this.hemi.intensity = 0.2 + 0.35 * day + 0.25 * night;

    // fog and exposure
    const fogCol = U.uHorizon.value.clone().lerp(U.uZenith.value, 0.32).multiplyScalar(0.92).add(U.uCityGlow.value.clone().multiplyScalar(0.5));
    const grey = (fogCol.r + fogCol.g + fogCol.b) / 3;
    // haze over the ground is paler than the sunrise sky it reflects
    fogCol.lerp(new THREE.Color(grey, grey, grey), 0.35 + over * 0.45);
    this.scene.fog.color.copy(fogCol);
    const dens = (0.000026 + weather.haze * 0.00005 + over * 0.000024) * (weather.rain ? 1.5 : 1);
    this.scene.fog.density = dens;
    U.uFogDensity.value = dens;
    U.uFogCol.value.copy(fogCol);
    U.uCloudAmb.value.copy(U.uHorizon.value).multiplyScalar(0.55).add(U.uCityGlow.value.clone().multiplyScalar(0.8));
    U.uCloudCover.value = weather.cover;
    this.renderer.toneMappingExposure = lerp(1.3, 0.82, smooth(-8, 12, el)) * (1 + over * 0.25);
    this.scene.environmentIntensity = 0.25 + 0.4 * day;

    // follow the camera
    this.dome.position.copy(camera.position);

    // refresh environment light when the sky changed enough
    if (Math.abs(el - this.lastEnvEl) > 0.8 || (t - this.lastEnvT > 3 && Math.abs(el - this.lastEnvEl) > 0.05) || Math.abs((this.lastOver ?? -1) - over) > 0.06) {
      this.lastEnvEl = el;
      this.lastEnvT = t;
      this.lastOver = over;
      const rt = this.pmrem.fromScene(this.envScene, 0, 0.1, 1000);
      if (this.envRT) this.envRT.dispose();
      this.envRT = rt;
      this.scene.environment = rt.texture;
    }
    this.state = { el, day, night, moon, sun };
    return this.state;
  }
}
