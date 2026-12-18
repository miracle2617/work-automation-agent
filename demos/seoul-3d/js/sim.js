// Clock, sun and moon for Seoul, and the daily rhythms of the city.
import { clamp, lerp } from './util.js';

export const LAT = 37.5663;
export const LON = 126.9779;
const RAD = Math.PI / 180;

export function dayOfYear(y, m, d) {
  return Math.round((Date.UTC(y, m - 1, d) - Date.UTC(y, 0, 0)) / 86400000);
}

// NOAA solar position. minutes = Korea Standard Time minutes after midnight.
export function sunPosition(doy, minutes) {
  const g = (2 * Math.PI / 365) * (doy - 1 + (minutes / 60 - 9 - 12) / 24);
  const eqt = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  const decl = 0.006918 - 0.399912 * Math.cos(g) + 0.070257 * Math.sin(g) - 0.006758 * Math.cos(2 * g) + 0.000907 * Math.sin(2 * g) - 0.002697 * Math.cos(3 * g) + 0.00148 * Math.sin(3 * g);
  const tst = minutes + eqt + 4 * LON - 60 * 9;
  const ha = (tst / 4 - 180) * RAD;
  return fromHourAngle(ha, decl);
}

export function fromHourAngle(ha, decl) {
  const phi = LAT * RAD;
  const sinEl = Math.sin(phi) * Math.sin(decl) + Math.cos(phi) * Math.cos(decl) * Math.cos(ha);
  const el = Math.asin(clamp(sinEl, -1, 1));
  // azimuth from north, clockwise
  const az = Math.atan2(Math.sin(ha), Math.cos(ha) * Math.sin(phi) - Math.tan(decl) * Math.cos(phi)) + Math.PI;
  return { el, az, ha, decl, dir: [Math.sin(az) * Math.cos(el), Math.sin(el), -Math.cos(az) * Math.cos(el)] };
}

// Moon: phase from a known new moon; placed relative to the sun by its age.
export function moonPosition(dateMs, sun) {
  const syn = 29.530588;
  const age = (((dateMs - Date.UTC(2000, 0, 6, 18, 14)) / 86400000) % syn + syn) % syn;
  const phase = age / syn; // 0 new, 0.5 full
  const ha = sun.ha - phase * 2 * Math.PI;
  const decl = sun.decl * Math.cos(phase * 2 * Math.PI);
  const p = fromHourAngle(ha, decl);
  p.phase = phase;
  p.illum = 0.5 - 0.5 * Math.cos(phase * 2 * Math.PI);
  return p;
}

// Piecewise-linear daily curves; keys are hours.
function curve(pairs) {
  return (h) => {
    h = ((h % 24) + 24) % 24;
    for (let i = 1; i < pairs.length; i++) {
      if (h <= pairs[i][0]) {
        const [h0, v0] = pairs[i - 1], [h1, v1] = pairs[i];
        return lerp(v0, v1, (h - h0) / (h1 - h0 || 1));
      }
    }
    return pairs[pairs.length - 1][1];
  };
}

export const RHYTHM = {
  home: curve([[0, 0.3], [1, 0.18], [2, 0.1], [4, 0.06], [5.5, 0.1], [6.5, 0.36], [8, 0.25], [9, 0.12], [12, 0.1], [16, 0.13], [18, 0.42], [19.5, 0.62], [21, 0.66], [22.5, 0.55], [23.5, 0.4], [24, 0.3]]),
  office: curve([[0, 0.1], [2, 0.05], [6, 0.06], [7.5, 0.35], [9, 0.78], [12, 0.72], [18, 0.72], [19, 0.58], [20.5, 0.38], [22, 0.24], [23, 0.16], [24, 0.1]]),
  shop: curve([[0, 0.38], [2, 0.16], [5, 0.05], [9, 0.3], [11, 0.8], [20, 0.92], [22, 0.78], [23, 0.58], [24, 0.38]]),
  traffic: curve([[0, 0.36], [1, 0.24], [3, 0.13], [5, 0.22], [6.5, 0.62], [8, 1], [9.5, 0.86], [12, 0.76], [15, 0.8], [18, 1], [19.5, 0.92], [21, 0.72], [23, 0.5], [24, 0.36]]),
  walk: curve([[0, 0.28], [2, 0.12], [5, 0.06], [7, 0.42], [8.5, 0.72], [12, 0.86], [15, 0.8], [18, 1], [21, 0.86], [23, 0.52], [24, 0.28]]),
  metro: curve([[0, 0.4], [0.6, 0], [5.4, 0], [5.6, 0.45], [7, 0.8], [8, 1], [9.5, 0.72], [17, 0.72], [18.5, 1], [20, 0.75], [23, 0.55], [24, 0.4]]),
  bus: curve([[0, 0.35], [1, 0.06], [4, 0.06], [4.6, 0.4], [7, 0.9], [8, 1], [12, 0.75], [18, 1], [21, 0.8], [23, 0.55], [24, 0.35]]),
  ride: curve([[0, 0.05], [5, 0.05], [7, 0.4], [10, 0.6], [13, 0.72], [17, 0.92], [20, 0.75], [22, 0.32], [24, 0.05]]),
  boat: curve([[0, 0], [9.5, 0], [10.5, 1], [21.5, 1], [22.5, 0], [24, 0]]),
  air: curve([[0, 0], [5.8, 0], [6.2, 1], [22.8, 1], [23.2, 0], [24, 0]]),
};

export const SEASONS = [
  { id: 'spring', name: '봄', date: [4, 10] },
  { id: 'summer', name: '여름', date: [7, 20] },
  { id: 'autumn', name: '가을', date: [10, 28] },
  { id: 'winter', name: '겨울', date: [1, 15] },
];

export function seasonOf(month) {
  if (month >= 3 && month <= 5) return 'spring';
  if (month >= 6 && month <= 8) return 'summer';
  if (month >= 9 && month <= 11) return 'autumn';
  return 'winter';
}

// Seoul's calendar date right now (whatever the viewer's own time zone).
export function seoulNow() {
  const now = new Date();
  const kst = new Date(now.getTime() + (now.getTimezoneOffset() + 540) * 60000);
  return { y: kst.getFullYear(), m: kst.getMonth() + 1, d: kst.getDate(), minutes: kst.getHours() * 60 + kst.getMinutes() + kst.getSeconds() / 60 };
}

export class Clock {
  constructor() {
    const n = seoulNow();
    this.y = n.y;
    this.m = n.m;
    this.d = n.d;
    this.minutes = 16 * 60 + 25;
    this.speed = 180;
    this.playing = true;
  }

  get hours() {
    return this.minutes / 60;
  }

  get doy() {
    return dayOfYear(this.y, this.m, this.d);
  }

  get ms() {
    return Date.UTC(this.y, this.m - 1, this.d) + (this.minutes - 540) * 60000;
  }

  advance(dt) {
    if (!this.playing) return;
    this.minutes += (dt * this.speed) / 60;
    while (this.minutes >= 1440) {
      this.minutes -= 1440;
      this.shiftDay(1);
    }
    while (this.minutes < 0) {
      this.minutes += 1440;
      this.shiftDay(-1);
    }
  }

  shiftDay(n) {
    const t = new Date(Date.UTC(this.y, this.m - 1, this.d + n));
    this.y = t.getUTCFullYear();
    this.m = t.getUTCMonth() + 1;
    this.d = t.getUTCDate();
  }

  setDate(y, m, d) {
    this.y = y;
    this.m = m;
    this.d = d;
  }

  weekday() {
    return '일월화수목금토'[new Date(Date.UTC(this.y, this.m - 1, this.d)).getUTCDay()];
  }

  label() {
    const h = Math.floor(this.minutes / 60), mi = Math.floor(this.minutes % 60);
    const ap = h < 12 ? '오전' : '오후';
    const h12 = h % 12 === 0 ? 12 : h % 12;
    return { date: `${this.m}월 ${this.d}일 (${this.weekday()})`, time: `${ap} ${h12}:${String(mi).padStart(2, '0')}` };
  }

  // Sunrise and sunset in minutes for the current date (searching elevation -0.83°).
  sunTimes() {
    const doy = this.doy;
    const find = (a, b) => {
      for (let i = 0; i < 40; i++) {
        const m = (a + b) / 2;
        const el = sunPosition(doy, m).el / RAD;
        if ((el > -0.83) === (sunPosition(doy, a).el / RAD > -0.83)) a = m;
        else b = m;
      }
      return (a + b) / 2;
    };
    return { rise: find(240, 720), set: find(720, 1260) };
  }
}

export const fmtMin = (m) => `${Math.floor(m / 60)}:${String(Math.floor(m % 60)).padStart(2, '0')}`;
