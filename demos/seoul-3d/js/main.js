// Seoul 3D: builds the city step by step behind a progress bar, then runs the day.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { P, BOUNDS, LANDMARKS, DISTRICTS, PLACES } from './geo.js';
import { Clock, RHYTHM, SEASONS, seasonOf, seoulNow, fmtMin } from './sim.js';
import { buildRiver, waterField, Terrain, occupancy, paintGround, outerLand } from './terrain.js';
import { prepRoads, buildRoads, Traffic } from './roads.js';
import { generateCity, streetTrees } from './city.js';
import { buildBuildings, buildHanoks, buildTrees } from './buildings.js';
import { buildLandmarks } from './landmarks.js';
import { Sky } from './sky.js';
import { buildWater, buildReflections, Boats } from './water.js';
import { Rail, CableCar, Air } from './transit.js';
import { People } from './people.js';
import { Fireworks, Fountain, Precip } from './effects.js';
import { UI, Labels } from './ui.js';
import { nextFrame, clamp, lerp, smooth, TAU } from './util.js';

const $ = (id) => document.getElementById(id);
const D2R = Math.PI / 180;

const QUALITY = {
  low: { pixelRatio: 1, res: 384, canvas: 2048, shadows: 0, shadowsMoving: false, bloom: false, vehicles: 1500, lotScale: 1.25, blockScale: 1.15, fillKeep: 0.5, treeScale: 0.4, trainScale: 0.7, people: 0.4, birds: 0.5, fx: 0.6, treeDist: 3500 },
  medium: { pixelRatio: 1.5, res: 512, canvas: 4096, shadows: 2048, shadowsMoving: false, bloom: true, vehicles: 3000, lotScale: 1, blockScale: 1, fillKeep: 0.8, treeScale: 0.7, trainScale: 1, people: 0.8, birds: 1, fx: 1, treeDist: 6000 },
  high: { pixelRatio: 2, res: 640, canvas: 4096, shadows: 4096, shadowsMoving: true, bloom: true, vehicles: 5200, lotScale: 0.9, blockScale: 1, fillKeep: 1, treeScale: 1, trainScale: 1.25, people: 1.2, birds: 1.2, fx: 1, treeDist: 9000 },
};

const SEASON_LOOK = {
  spring: { forest: '#5b8a43', park: [1.0, 1.08, 0.9], snow: 0 },
  summer: { forest: '#3b6a32', park: [0.86, 1.03, 0.8], snow: 0 },
  autumn: { forest: '#8a6233', park: [1.12, 0.95, 0.7], snow: 0 },
  winter: { forest: '#68624b', park: [1.02, 0.9, 0.78], snow: 0.1 },
};

const WEATHER = {
  clear: { overcast: 0, haze: 0.25, cover: 0.25, rain: 0, snow: 0 },
  cloudy: { overcast: 0.65, haze: 0.5, cover: 0.85, rain: 0, snow: 0 },
  rain: { overcast: 0.95, haze: 0.8, cover: 1, rain: 1, snow: 0 },
  snow: { overcast: 0.85, haze: 0.9, cover: 0.95, rain: 0, snow: 1 },
};

// Quality is remembered in this browser; a plain #name in the address picks a place (or a quality, for testing).
const hashName = () => decodeURIComponent(location.hash.slice(1));
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage may be unavailable */ } },
};
const mobile = /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) || Math.min(screen.width, screen.height) < 600;
const qName = QUALITY[hashName()] ? hashName() : QUALITY[store.get('seoul3d.quality')] ? store.get('seoul3d.quality') : mobile ? 'low' : 'medium';
const q = QUALITY[qName];
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

function uniforms() {
  const f = (v) => ({ value: v });
  const c = () => ({ value: new THREE.Color() });
  return {
    uTime: f(0), uScale: f(800), uSunDir: f(new THREE.Vector3(0, 1, 0)), uMoonDir: f(new THREE.Vector3(0, -1, 0)),
    uZenith: c(), uHorizon: c(), uGlow: c(), uCityGlow: c(), uSunCol: c(), uFogCol: c(), uCloudAmb: c(),
    uSunVis: f(1), uMoonVis: f(0), uStars: f(0), uOvercast: f(0), uDay: f(1), uNight: f(0), uBeacon: f(0.5),
    uFogDensity: f(0.00004), uCloudCover: f(0.3), uOccHome: f(0.3), uOccOffice: f(0.5), uOccShop: f(0.5),
    uSnow: f(0), uWet: f(0), uRain: f(0), uForest: { value: new THREE.Color('#3b6a32') }, uParkTint: { value: new THREE.Vector3(1, 1, 1) },
    uStadium: f(0), uHue: f(0),
  };
}

// Lights near the river from tall waterfront buildings, for reflections.
function riversideLights(buildings, water) {
  const out = [];
  for (const b of buildings) {
    if (b.h < 45) continue;
    const d = water.sample(b.x, b.z);
    if (d < 0 || d > 650) continue;
    const warm = b.t === 3 || b.t === 6 ? [0.9, 0.95, 1.1] : [1.2, 0.85, 0.5];
    out.push({ x: b.x, y: b.y + b.h * 0.55, z: b.z, w: Math.min(30, b.w * 0.5), r: warm[0] * 0.45, g: warm[1] * 0.45, b: warm[2] * 0.45 });
  }
  return out;
}

async function boot() {
  const app = {};
  const handlers = {};
  const ui = new UI(handlers);
  const canvas = $('view');
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: !q.bloom, powerPreference: 'high-performance' });
    if (!renderer.capabilities.isWebGL2) throw new Error('webgl2');
  } catch (e) {
    ui.fail('이 브라우저에서는 3D 그래픽(WebGL2)을 쓸 수 없어 서울을 그릴 수 없습니다.');
    return;
  }
  renderer.setPixelRatio(Math.min(devicePixelRatio, q.pixelRatio));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = q.shadows > 0;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = true;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 5, 62000);
  const U = uniforms();
  const clock = new Clock();
  let season = seasonOf(clock.m);

  // ---------- build the city ----------
  const step = async (f, msg) => {
    ui.progress(f, msg);
    await nextFrame();
  };
  await step(0.02, '한강과 지형을 만드는 중');
  const river = buildRiver();
  const water = waterField(river, 1024);
  const terrain = new Terrain(water, q.res);
  await step(0.1, '도로망을 까는 중');
  const roads = prepRoads(river);
  const occ = occupancy(river, roads, 2048);
  const roadOut = buildRoads(roads, terrain, water, U, q);
  await step(0.18, '랜드마크를 세우는 중');
  const lm = buildLandmarks({ terrain, water, river, bridges: roadOut.bridges, U });
  await step(0.25, '건물을 짓는 중');
  const city = await generateCity({ terrain, occ, q, reserve: lm.sites, progress: (f, msg) => ui.progress(0.25 + f * 0.3, msg) });
  streetTrees(roads, river, city, terrain, occ, q);
  await step(0.57, '땅과 공원을 칠하는 중');
  const ground = paintGround(river, roads, city.blocks, q.canvas, season);
  const terrainMesh = terrain.mesh(ground.albedo, ground.mask, U);
  const outer = outerLand(terrain, river, U);
  await step(0.66, `건물 ${city.buildings.length.toLocaleString()}채를 올리는 중`);
  const bld = buildBuildings(city.buildings, U);
  const hanok = buildHanoks(city.hanoks);
  const trees = buildTrees(city.trees);
  trees.setSeason(season);
  await step(0.74, '한강에 물을 채우는 중');
  const waterMesh = buildWater(river, terrain, U);
  const refl = buildReflections([...lm.refl, ...riversideLights(city.buildings, water)], ground.mask, U);
  await step(0.8, '차량과 지하철을 배치하는 중');
  const traffic = new Traffic(roads, U, q);
  const rail = new Rail(terrain, water, U, q);
  const cable = new CableCar(terrain, U);
  const boats = new Boats(river, U);
  const air = new Air(U, q);
  await step(0.88, '사람들을 거리로 부르는 중');
  const people = new People({ roads, river, terrain, skywalk: lm.skywalk, U, q });
  await step(0.93, '하늘을 칠하는 중');
  const sky = new Sky(renderer, scene, U, q);
  const fireworks = new Fireworks(U, q);
  const fountain = new Fountain(lm.banpo, U, q);
  const precip = new Precip(U);

  scene.add(terrainMesh, outer, roadOut.group, lm.group, bld.group, trees.group, waterMesh, refl, traffic.group, rail.group, cable.group, boats.group, air.group, people.group, fireworks.group, fountain.group, precip.group);
  scene.add(hanok.group);
  const movers = [traffic.group, people.group, boats.group, air.group, cable.group];

  // ---------- camera and controls ----------
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = 87 * D2R;
  controls.minDistance = 25;
  controls.maxDistance = 32000;
  controls.zoomToCursor = true;
  controls.screenSpacePanning = false;
  controls.autoRotateSpeed = 0.35;
  const groundAt = (x, z) => terrain.heightAt(x, z);

  const pose = (p) => {
    const [x, z] = P(...p.ll);
    const ty = Math.max(p.y, groundAt(x, z) + 4);
    const az = p.az * D2R, el = p.el * D2R;
    return { t: new THREE.Vector3(x, ty, z), d: p.d, az, el };
  };
  const current = () => {
    const off = camera.position.clone().sub(controls.target);
    const d = off.length();
    return { t: controls.target.clone(), d, az: Math.atan2(off.x, off.z), el: Math.asin(clamp(off.y / d, -1, 1)) };
  };
  const apply = (s) => {
    controls.target.copy(s.t);
    camera.position.set(s.t.x + s.d * Math.cos(s.el) * Math.sin(s.az), s.t.y + s.d * Math.sin(s.el), s.t.z + s.d * Math.cos(s.el) * Math.cos(s.az));
    camera.lookAt(s.t);
  };
  let flight = null;
  const flyTo = (to, secs = 3.2) => {
    const from = current();
    let daz = to.az - from.az;
    daz = ((daz + Math.PI) % TAU + TAU) % TAU - Math.PI;
    if (reduced || secs <= 0) {
      apply(to);
      flight = null;
      return;
    }
    flight = { from, to: { ...to, az: from.az + daz }, t: 0, secs };
  };
  const stepFlight = (dt) => {
    if (!flight) return;
    flight.t += dt / flight.secs;
    const k = flight.t >= 1 ? 1 : flight.t < 0.5 ? 4 * flight.t ** 3 : 1 - (-2 * flight.t + 2) ** 3 / 2;
    const a = flight.from, b = flight.to;
    // rise up mid-way on long trips so the city stays in view
    const far = a.t.distanceTo(b.t);
    const lift = Math.sin(Math.PI * k) * Math.min(far * 0.35, 4000);
    apply({ t: a.t.clone().lerp(b.t, k), d: Math.exp(lerp(Math.log(a.d), Math.log(b.d), k)) + lift, az: lerp(a.az, b.az, k), el: lerp(a.el, b.el, k) });
    if (flight.t >= 1) flight = null;
  };

  let tour = null;
  let follow = null;
  const stopTour = () => {
    if (!tour) return;
    tour = null;
    controls.autoRotate = false;
    ui.setTour(false);
  };
  const stopFollow = () => {
    follow = null;
    ui.setFollow(null);
  };
  canvas.addEventListener('pointerdown', () => {
    flight = null;
    stopTour();
  });
  canvas.addEventListener('wheel', () => {
    flight = null;
  }, { passive: true });

  // ---------- state handled by the UI ----------
  const state = { labels: true, xray: false, moving: true, weather: 'clear', wx: { ...WEATHER.clear } };
  const setSeason = (id, moveDate) => {
    season = id;
    const L = SEASON_LOOK[id];
    U.uForest.value.set(L.forest);
    U.uParkTint.value.set(...L.park);
    trees.setSeason(id);
    if (moveDate) {
      const s = SEASONS.find((x) => x.id === id);
      clock.setDate(clock.y, s.date[0], s.date[1]);
      daylight();
    }
    ui.pick('seasons', id);
  };
  const daylight = () => {
    const st = clock.sunTimes();
    app.sun = st;
    ui.setDaylight(st.rise, st.set);
  };
  const setWeather = (id) => {
    state.weather = id;
    ui.pick('weather', id);
  };
  Object.assign(handlers, {
    place: (id) => {
      stopTour();
      stopFollow();
      const p = PLACES.find((x) => x.id === id);
      flyTo(pose(p));
      try { history.replaceState(null, '', `#${id}`); } catch (e) { /* the frame may not allow it */ }
      if (innerWidth < 1000) ui.panel(false);
    },
    tour: () => {
      if (tour) return stopTour();
      stopFollow();
      tour = { i: 0, t: 0 };
      ui.setTour(true);
      if (innerWidth < 1000) ui.panel(false);
    },
    layer: (id, on) => {
      state[id] = on;
      if (id === 'xray') rail.setXray(on);
      if (id === 'moving') for (const g of movers) g.visible = on;
    },
    follow: (id) => {
      stopTour();
      if (follow && follow.id === id) return stopFollow();
      follow = { id, k: Math.floor(Math.random() * 1000), started: false };
      ui.setFollow(id);
      if (innerWidth < 1000) ui.panel(false);
    },
    season: (id) => setSeason(id, true),
    weather: setWeather,
    quality: (id) => {
      store.set('seoul3d.quality', id);
      if (QUALITY[hashName()]) try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* ignore */ }
      location.reload();
    },
    speed: (s) => {
      clock.speed = s;
      clock.playing = true;
      ui.setSpeed(s, true);
    },
    play: () => {
      clock.playing = !clock.playing;
      ui.setSpeed(clock.speed, clock.playing);
    },
    now: () => {
      const n = seoulNow();
      clock.setDate(n.y, n.m, n.d);
      clock.minutes = n.minutes;
      clock.speed = 1;
      clock.playing = true;
      ui.setSpeed(1, true);
      setSeason(seasonOf(n.m), false);
      daylight();
      ui.note('지금 서울 시각으로 맞췄습니다. 실제 속도로 흐릅니다.');
    },
    time: (m) => {
      clock.minutes = m;
    },
    fireworks: () => {
      fireworks.start(app.t, 75);
      flyTo(pose({ ll: [126.9395, 37.5195], y: 160, d: 2300, az: 10, el: 9 }), 3);
      ui.note('여의도 한강 위로 불꽃이 오릅니다.');
    },
    fountain: () => {
      fountain.start(app.t, 150);
      flyTo(pose({ ll: [126.9958, 37.5148], y: 10, d: 900, az: 240, el: 10 }), 3);
      ui.note('반포대교 달빛무지개분수가 켜졌습니다.');
    },
  });

  // ---------- labels ----------
  const labels = new Labels($('labels'));
  labels.add(LANDMARKS.map((l) => {
    const [x, z] = P(...l.ll);
    return { name: l.name, x, y: Math.max(l.h, groundAt(x, z) + 20), z, far: l.h > 400 ? 40000 : 9000, pri: l.h > 400 ? 0 : 1 };
  }), 'place');
  labels.add(DISTRICTS.map(([name, lon, lat]) => {
    const [x, z] = P(lon, lat);
    return { name, x, y: groundAt(x, z) + 60, z, near: 6500, pri: 2 };
  }), 'district');
  labels.add(rail.stations().map((s) => ({ ...s, far: 7000, pri: 3 })), 'station');

  // ---------- sizing ----------
  let composer = null, bloom = null;
  const resize = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    U.uScale.value = renderer.domElement.height / (2 * Math.tan((camera.fov * D2R) / 2));
    if (composer) {
      composer.setSize(w, h);
      composer.setPixelRatio(renderer.getPixelRatio());
    }
    app.w = w;
    app.h = h;
  };
  if (q.bloom) {
    const rt = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
    composer = new EffectComposer(renderer, rt);
    composer.addPass(new RenderPass(scene, camera));
    bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.4, 0.55, 0.92);
    composer.addPass(bloom);
    composer.addPass(new OutputPass());
  }
  new ResizeObserver(resize).observe(canvas);
  resize();

  // ---------- start ----------
  setSeason(season, false);
  daylight();
  ui.setSpeed(clock.speed, clock.playing);
  setWeather('clear');
  ui.pick('quality', qName);
  const startPlace = PLACES.find((p) => p.id === hashName()) || PLACES[0];
  addEventListener('hashchange', () => {
    const p = PLACES.find((x) => x.id === hashName());
    if (p && !flight) handlers.place(p.id);
  });
  apply(pose(startPlace));
  const intro = pose(startPlace);
  apply({ ...intro, d: intro.d * 1.35, az: intro.az - 0.5, el: Math.min(1.2, intro.el + 0.15) });
  flyTo(intro, 4.5);

  await step(0.97, '그래픽을 준비하는 중');
  sky.update(clock, camera, controls.target, 0, { ...state.wx, rain: false });
  bld.lod(camera.position);
  hanok.lod({ x: 0, y: 0, z: 0 }, 1e9, 2e9);
  trees.lod({ x: 0, y: 0, z: 0 }, 1e9);
  try {
    await renderer.compileAsync(scene, camera);
  } catch (e) {
    /* compile lazily if the driver cannot */
  }
  ui.ready();
  // handle for checking the scene from the browser console
  window.__seoul = { THREE, clock, camera, controls, handlers, renderer, scene, U, state, rail, traffic, people, boats, air, go: (id) => flyTo(pose(PLACES.find((x) => x.id === id)), 0), info: () => renderer.info,
    tris: () => { const out = []; scene.traverse((o) => { if (!o.geometry || !o.visible) return; const g = o.geometry; const n = (g.index ? g.index.count : g.attributes.position.count) / (o.isPoints ? 1 : 3); const k = o.isInstancedMesh ? o.count : g.isInstancedBufferGeometry ? g.instanceCount : 1; out.push([o.name || o.parent?.name || o.type, Math.round(n), k, Math.round(n * (isFinite(k) ? k : 1))]); }); return out.sort((a, b) => b[3] - a[3]).slice(0, 25); } };

  // Picks something to follow and keeps it until it leaves service. Returns [x,y,z,fx,fy,fz] or null.
  const fpos = new Float64Array(6);
  const rand = (list) => (list.length ? list[Math.floor(Math.random() * list.length)] : null);
  const followTarget = (f, h, metro) => {
    if (!state.moving && f.id !== 'metro') return null;
    if (f.id === 'metro') {
      if (!f.pick || !(f.pick.th < metro)) {
        const ok = rail.trains.filter((tr) => tr.th < metro && (tr.lp.T.L.main || tr.lp.T.L.id === 2 || tr.lp.T.L.id === 1));
        const above = ok.filter((tr) => {
          tr.lp.path.at(tr.s, fpos);
          return fpos[1] > groundAt(fpos[0], fpos[2]) - 1;
        });
        f.pick = rand(above.length ? above : ok);
      }
      if (!f.pick) return null;
      f.pick.lp.path.at(f.pick.s - 30, fpos);
      fpos[1] = Math.max(fpos[1], groundAt(fpos[0], fpos[2]) + 2);
      return fpos;
    }
    if (f.id === 'bus') {
      const bd = RHYTHM.bus(h);
      if (!f.pick || !(f.pick.v.th < bd)) {
        const list = [];
        for (const l of traffic.lanes) for (const v of l.veh) if (v.kind === 'bus' && v.th < bd) list.push({ l, v });
        f.pick = rand(list);
      }
      if (!f.pick) return null;
      f.pick.l.path.at(f.pick.v.s, fpos, f.pick.v.hint);
      return fpos;
    }
    if (f.id === 'boat') {
      const svc = RHYTHM.boat(h) * (1 - state.wx.rain * 0.5);
      if (f.pick == null || !(boats.boats[f.pick].th < svc)) f.pick = rand(boats.boats.map((b, i) => (b.th < svc ? i : -1)).filter((i) => i >= 0));
      if (f.pick == null) return null;
      return boats.positionOf(f.pick, fpos);
    }
    if (f.id === 'plane') return air.sample(fpos) ? fpos : null;
    if (f.id === 'cable') {
      if (h < 10 || h > 23) return null;
      const e = cable.cabins.instanceMatrix.array;
      fpos[0] = e[12]; fpos[1] = e[13] - 3; fpos[2] = e[14];
      fpos[3] = e[0]; fpos[4] = 0; fpos[5] = e[2];
      return fpos;
    }
    return null;
  };

  // ---------- the loop ----------
  app.t = 0;
  let last = performance.now();
  let frameNo = 0, lodT = 0, statT = 0, peopleEst = 0, estT = -10, prevMin = clock.minutes, prevDay = clock.d;
  const o6 = new Float64Array(6);
  const tmpV = new THREE.Vector3();
  const crossed = (a, b, m) => (b >= a ? a < m && b >= m : a < m || b >= m);

  const frame = (now) => {
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    app.t += dt;
    const t = app.t;
    U.uTime.value = t;
    U.uHue.value = (t * 0.015) % 1;
    clock.advance(dt);
    if (clock.d !== prevDay) {
      prevDay = clock.d;
      daylight();
      if (seasonOf(clock.m) !== season) setSeason(seasonOf(clock.m), false);
    }
    const h = clock.hours;
    const wd = clock.weekday();
    const weekend = wd === '토' || wd === '일';

    // weather drifts toward the chosen state
    const W = WEATHER[state.weather];
    const k = Math.min(1, dt * 0.6);
    for (const key of ['overcast', 'haze', 'cover', 'rain', 'snow']) state.wx[key] += (W[key] - state.wx[key]) * k;
    U.uRain.value = state.wx.rain;
    U.uWet.value += ((state.wx.rain > 0.3 ? 1 : 0) - U.uWet.value) * Math.min(1, dt * (state.wx.rain > 0.3 ? 0.25 : 0.03));
    const snowTarget = Math.max(SEASON_LOOK[season].snow, state.wx.snow > 0.5 ? 0.85 : 0);
    U.uSnow.value += (snowTarget - U.uSnow.value) * Math.min(1, dt * (snowTarget > U.uSnow.value ? 0.05 : 0.02));

    // sky, sun, fog, exposure
    const sk = sky.update(clock, camera, controls.target, t, { overcast: state.wx.overcast, haze: state.wx.haze, cover: state.wx.cover, rain: state.wx.rain > 0.3 });
    sky.dome.scale.setScalar(camera.far * 0.92);
    if (bloom) {
      bloom.strength = lerp(0.12, 0.62, sk.night);
      bloom.threshold = lerp(1.1, 0.82, sk.night);
    }

    // the city's daily rhythm
    const rain = state.wx.rain, cold = season === 'winter' ? 0.75 : 1;
    U.uOccHome.value = RHYTHM.home(h);
    U.uOccOffice.value = RHYTHM.office(h) * (weekend ? 0.4 : 1);
    U.uOccShop.value = RHYTHM.shop(h);
    const stadiumOn = sk.night > 0.3 && h > 18.3 && h < 22 && clock.m >= 3 && clock.m <= 11;
    U.uStadium.value += ((stadiumOn ? 1 : 0) - U.uStadium.value) * Math.min(1, dt * 0.8);
    const dens = RHYTHM.traffic(h) * (weekend ? 0.85 : 1) * (1 - rain * 0.1);
    const walk = RHYTHM.walk(h) * (1 - rain * 0.55) * cold * (weekend ? 1.1 : 1);
    const ride = RHYTHM.ride(h) * (1 - rain * 0.9) * (season === 'winter' ? 0.35 : 1) * (weekend ? 1.4 : 1);
    const picnic = (season === 'winter' ? 0.05 : season === 'summer' ? 1 : 0.7) * smooth(16.5, 19, h) * (1 - smooth(22, 23.5, h)) * (1 - rain);
    const metro = RHYTHM.metro(h);

    // events on the schedule: fountain shows (Apr-Oct) and Saturday-night fireworks
    const m = clock.minutes;
    if (clock.playing) {
      const showLen = Math.max(45, (20 * 60) / clock.speed);
      if (clock.m >= 4 && clock.m <= 10) for (const st of [720, 1170, 1200, 1230, 1260]) if (crossed(prevMin, m, st)) fountain.start(t, showLen);
      if (wd === '토' && crossed(prevMin, m, 1200)) fireworks.start(t, 75);
    }
    prevMin = m;

    // moving things
    if (state.moving) {
      traffic.update(dt, clamp(dens, 0, 1), RHYTHM.bus(h));
      traffic.winMat.emissiveIntensity = sk.night * 1.2;
      boats.update(dt, t, RHYTHM.boat(h) * (1 - rain * 0.5));
      boats.winMat.emissiveIntensity = sk.night * 1.4;
      air.update(dt, t, RHYTHM.air(h), sk.night, sk.day);
      cable.update(t, smooth(9.5, 10, h) * (1 - smooth(23, 23.5, h)));
      people.update(t, camera.position, walk, ride, picnic);
    }
    rail.update(dt, metro, state.xray);
    rail.winMat.emissiveIntensity = sk.night * 1.3;
    fireworks.update(t);
    fountain.update(t, dt);
    const camDist = camera.position.distanceTo(controls.target);
    precip.update(state.wx.rain > 0.5 ? 'rain' : state.wx.snow > 0.5 ? 'snow' : null, camera.position, camDist);

    // camera: flights, tour, follow, limits
    stepFlight(dt);
    if (tour && !flight) {
      tour.t += dt;
      controls.autoRotate = !reduced;
      if (tour.t > 14) {
        tour.t = 0;
        tour.i = (tour.i + 1) % (PLACES.length - 1);
        controls.autoRotate = false;
        flyTo(pose(PLACES[tour.i + 1]), 4);
      }
    }
    if (follow) {
      const pos = followTarget(follow, h, metro);
      if (!pos) {
        if (!follow.warned) {
          ui.note(follow.id === 'plane' ? '지금 서울 하늘을 나는 비행기가 없습니다.' : follow.id === 'cable' ? '남산 케이블카는 오전 10시부터 밤 11시까지 다닙니다.' : '지금 따라갈 수 있는 것이 없습니다.');
          follow.warned = true;
        }
        follow.pick = null;
      } else {
        tmpV.set(pos[0], pos[1], pos[2]);
        if (!follow.started) {
          follow.started = true;
          const d = { metro: 300, bus: 120, boat: 360, plane: 900, cable: 150 }[follow.id];
          const behind = Math.atan2(-pos[3], -pos[5]) + 0.5;
          flyTo({ t: tmpV.clone(), d, az: behind, el: (follow.id === 'plane' ? 8 : 20) * D2R }, 2);
        } else if (!flight) {
          const delta = tmpV.clone().sub(controls.target);
          controls.target.add(delta);
          camera.position.add(delta);
        } else flight.to.t.copy(tmpV);
      }
    }
    if (!flight) controls.update();
    // keep the view inside the map and above the ground
    const tg = controls.target;
    tg.x = clamp(tg.x, BOUNDS.x0 + 400, BOUNDS.x1 - 400);
    tg.z = clamp(tg.z, BOUNDS.z0 + 400, BOUNDS.z1 - 400);
    const gT = groundAt(tg.x, tg.z);
    if (!follow && !flight) tg.y += (gT + 2 - tg.y) * Math.min(1, dt * 1.5) * (tg.y < gT + 2 || camDist > 1500 ? 1 : 0);
    const gC = groundAt(camera.position.x, camera.position.z);
    if (camera.position.y < gC + 12) camera.position.y = gC + 12;
    const near = clamp(Math.min(camDist, camera.position.y - gC) * 0.004, 0.3, 40);
    if (Math.abs(near - camera.near) > camera.near * 0.15) {
      camera.near = near;
      camera.updateProjectionMatrix();
    }

    // level of detail for the static city, a few times a second
    lodT -= dt;
    if (lodT <= 0) {
      lodT = 0.25;
      const cp = camera.position;
      bld.lod(cp, 5000);
      hanok.lod(cp);
      trees.lod(cp, q.treeDist, 2500);
    }

    // labels and readouts
    frameNo++;
    if (frameNo % 2 === 0) labels.update(camera, app.w, app.h, { place: state.labels, district: state.labels, station: state.labels && state.xray });
    statT -= dt;
    if (statT <= 0) {
      statT = 0.5;
      const label = clock.label();
      const el = sk.el;
      const phase = el > 8 ? '낮' : el > -0.8 ? (h < 12 ? '해 뜰 무렵' : '해 질 무렵') : el > -12 ? (h < 12 ? '새벽' : '저녁 어스름') : '밤';
      ui.setClock(label, m, phase, `일출 ${fmtMin(app.sun.rise)} · 일몰 ${fmtMin(app.sun.set)}`);
      if (t - estT > 3) {
        estT = t;
        peopleEst = people.estimate(walk, ride, picnic);
      }
      const bk = traffic.byKind;
      ui.setStats([
        ['자동차', state.moving ? (traffic.visible - (bk.bus || 0)).toLocaleString() : '숨김'],
        ['버스', state.moving ? (bk.bus || 0).toLocaleString() : '숨김'],
        ['지하철·KTX 편성', rail.trains.filter((tr) => tr.th < metro).length.toLocaleString()],
        ['걷고 달리는 사람', state.moving ? peopleEst.toLocaleString() : '숨김'],
        ['한강 배', state.moving ? boats.active.toLocaleString() : '숨김'],
        ['하늘의 항공기', state.moving ? air.flying.toLocaleString() : '숨김'],
      ]);
    }

    if (composer) composer.render();
    else renderer.render(scene, camera);
  };
  renderer.setAnimationLoop(frame);
  addEventListener('keydown', (e) => {
    if (e.target.closest('input,button,select,textarea')) return;
    if (e.code === 'Space') {
      e.preventDefault();
      handlers.play();
    }
  });
}

addEventListener('error', (e) => {
  const m = $('loadmsg');
  if (m && $('load')) {
    m.textContent = `오류가 났습니다: ${e.message}`;
    $('load').classList.add('failed');
  }
});
boot().catch((e) => {
  console.error(e);
  const m = $('loadmsg');
  if (m) m.textContent = `오류가 났습니다: ${e.message}`;
  $('load')?.classList.add('failed');
});
