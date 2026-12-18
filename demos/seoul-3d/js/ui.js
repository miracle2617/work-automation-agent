// Page chrome: clock, time bar, side panel, live counts, map labels and the loading screen.
import * as THREE from 'three';
import { PLACES } from './geo.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

export const SPEEDS = [1, 60, 180, 600, 1800];
const SEASON_BTNS = [['spring', '봄'], ['summer', '여름'], ['autumn', '가을'], ['winter', '겨울']];
const WEATHER_BTNS = [['clear', '맑음'], ['cloudy', '흐림'], ['rain', '비'], ['snow', '눈']];
const QUALITY_BTNS = [['low', '가볍게'], ['medium', '보통'], ['high', '선명하게']];
const FOLLOW_BTNS = [['metro', '열차'], ['bus', '버스'], ['boat', '유람선'], ['plane', '비행기'], ['cable', '케이블카']];
const LAYER_BTNS = [['labels', '이름표', true], ['xray', '지하철 노선 투시', false], ['moving', '사람·차량', true]];

export class UI {
  constructor(h) {
    this.h = h;
    $('places').innerHTML = PLACES.map((p) => `<button id="place-${p.id}" type="button">${esc(p.name)}</button>`).join('') + '<button id="tour" type="button" class="wide">자동 둘러보기</button>';
    $('layers').innerHTML = LAYER_BTNS.map(([id, name, on]) => `<button id="layer-${id}" type="button" class="tog" aria-pressed="${on}">${esc(name)}</button>`).join('');
    $('follow').innerHTML = FOLLOW_BTNS.map(([id, name]) => `<button id="follow-${id}" type="button">${esc(name)}</button>`).join('');
    $('seasons').innerHTML = SEASON_BTNS.map(([id, name]) => `<button id="season-${id}" type="button">${esc(name)}</button>`).join('');
    $('weather').innerHTML = WEATHER_BTNS.map(([id, name]) => `<button id="wx-${id}" type="button">${esc(name)}</button>`).join('');
    $('quality').innerHTML = QUALITY_BTNS.map(([id, name]) => `<button id="q-${id}" type="button">${esc(name)}</button>`).join('');
    $('speeds').innerHTML = SPEEDS.map((s) => `<button id="speed-${s}" type="button" title="${s === 1 ? '실제 속도' : `1초에 ${s / 60}분`}">${s}×</button>`).join('');

    PLACES.forEach((p) => $(`place-${p.id}`).addEventListener('click', () => h.place(p.id)));
    $('tour').addEventListener('click', () => h.tour());
    LAYER_BTNS.forEach(([id]) => $(`layer-${id}`).addEventListener('click', (e) => {
      const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
      e.currentTarget.setAttribute('aria-pressed', on);
      h.layer(id, on);
    }));
    FOLLOW_BTNS.forEach(([id]) => $(`follow-${id}`).addEventListener('click', () => h.follow(id)));
    SEASON_BTNS.forEach(([id]) => $(`season-${id}`).addEventListener('click', () => h.season(id)));
    WEATHER_BTNS.forEach(([id]) => $(`wx-${id}`).addEventListener('click', () => h.weather(id)));
    QUALITY_BTNS.forEach(([id]) => $(`q-${id}`).addEventListener('click', () => h.quality(id)));
    SPEEDS.forEach((s) => $(`speed-${s}`).addEventListener('click', () => h.speed(s)));
    $('play').addEventListener('click', () => h.play());
    $('now').addEventListener('click', () => h.now());
    $('time').addEventListener('input', (e) => h.time(+e.target.value));
    $('ev-fireworks').addEventListener('click', () => h.fireworks());
    $('ev-fountain').addEventListener('click', () => h.fountain());
    $('menu').addEventListener('click', () => this.panel(!document.body.classList.contains('open')));
    $('close').addEventListener('click', () => this.panel(false));
    if (matchMedia('(min-width: 1000px)').matches) this.panel(true);
    setTimeout(() => $('hint').classList.add('gone'), 9000);
  }

  panel(open) {
    document.body.classList.toggle('open', open);
    $('menu').setAttribute('aria-expanded', open);
  }

  progress(f, msg) {
    $('loadbar').style.width = `${Math.round(f * 100)}%`;
    if (msg) $('loadmsg').textContent = msg;
  }

  ready() {
    $('load').classList.add('done');
    setTimeout(() => $('load').remove(), 900);
  }

  fail(msg) {
    $('loadmsg').textContent = msg;
    $('load').classList.add('failed');
  }

  pick(group, id) {
    for (const b of $(group).querySelectorAll('button')) b.setAttribute('aria-pressed', b.id.endsWith(`-${id}`));
  }

  setSpeed(s, playing) {
    for (const v of SPEEDS) $(`speed-${v}`).setAttribute('aria-pressed', v === s);
    $('play').setAttribute('aria-label', playing ? '일시정지' : '재생');
    $('play').classList.toggle('paused', !playing);
  }

  setTour(on) {
    $('tour').setAttribute('aria-pressed', on);
  }

  setFollow(id) {
    for (const [k] of FOLLOW_BTNS) $(`follow-${k}`).setAttribute('aria-pressed', k === id);
  }

  setClock(label, minutes, phase, sunText) {
    $('clock-time').textContent = label.time;
    $('clock-date').textContent = label.date;
    $('clock-phase').textContent = phase;
    $('clock-sun').textContent = sunText;
    if (document.activeElement !== $('time')) $('time').value = Math.floor(minutes);
  }

  // Colour the time track by the real sunrise and sunset of the shown date.
  setDaylight(rise, set) {
    const p = (m) => `${((m / 1440) * 100).toFixed(1)}%`;
    const night = '#13233a', dawn = '#f0a06a', day = '#7fc4ef';
    $('time').style.setProperty('--track', `linear-gradient(90deg, ${night} 0%, ${night} ${p(rise - 50)}, ${dawn} ${p(rise)}, ${day} ${p(rise + 70)}, ${day} ${p(set - 70)}, ${dawn} ${p(set)}, ${night} ${p(set + 50)}, ${night} 100%)`);
  }

  setStats(rows) {
    $('stats').innerHTML = rows.map(([k, v]) => `<div><b>${esc(v)}</b><span>${esc(k)}</span></div>`).join('');
  }

  note(msg) {
    const el = $('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(this.toastT);
    this.toastT = setTimeout(() => el.classList.remove('show'), 3200);
  }
}

// HTML labels projected from 3D points, with overlap culling.
export class Labels {
  constructor(root) {
    this.root = root;
    this.items = [];
    this.v = new THREE.Vector3();
  }

  add(list, kind) {
    for (const it of list) {
      const el = document.createElement('div');
      el.className = `lbl ${kind}`;
      el.textContent = it.name;
      if (it.color) el.style.setProperty('--c', it.color);
      el.style.display = 'none';
      this.root.appendChild(el);
      this.items.push({ ...it, kind, el, shown: false });
    }
  }

  update(camera, w, h, show) {
    const placed = [];
    const camPos = camera.position;
    const list = this.items.map((it) => ({ it, d: camPos.distanceTo(this.v.set(it.x, it.y, it.z)) })).sort((a, b) => (a.it.pri ?? 1) - (b.it.pri ?? 1) || a.d - b.d);
    for (const { it, d } of list) {
      let vis = show[it.kind] && d < (it.far ?? 1e9) && d > (it.near ?? 0);
      let x = 0, y = 0;
      if (vis) {
        this.v.set(it.x, it.y, it.z).project(camera);
        vis = this.v.z < 1 && Math.abs(this.v.x) < 1.05 && Math.abs(this.v.y) < 1.05;
        x = (this.v.x * 0.5 + 0.5) * w;
        y = (-this.v.y * 0.5 + 0.5) * h;
      }
      if (vis) {
        const bw = it.name.length * (it.kind === 'district' ? 15 : 13) + 22, bh = 24;
        const r = [x - bw / 2, y - bh, x + bw / 2, y];
        if (placed.some((q) => r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1])) vis = false;
        else placed.push(r);
      }
      if (vis) {
        it.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
        if (!it.shown) it.el.style.display = '';
      } else if (it.shown) it.el.style.display = 'none';
      it.shown = vis;
    }
  }
}
