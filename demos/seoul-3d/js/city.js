// Procedural blocks, buildings and trees placed around the real land-use zones.
import { ZONES, OPEN, P, BOUNDS, SIZE } from './geo.js';
import { rng, clamp, lerp, smooth, hash2, pick, nextFrame } from './util.js';

export const BT = { plain: 0, villa: 1, apt: 2, office: 3, shop: 4, ind: 5, tower: 6 };

const TYPES = {
  cbd: { bw: [90, 125], bd: [70, 95], st: 16, lot: [174, 170, 163], glow: 75 },
  office: { bw: [90, 120], bd: [70, 90], st: 16, lot: [171, 167, 159], glow: 60 },
  mixed: { bw: [72, 96], bd: [46, 60], st: 9, lot: [162, 157, 149], glow: 90 },
  low: { bw: [70, 100], bd: [46, 60], st: 7, lot: [158, 151, 141], glow: 28 },
  apt: { bw: [220, 300], bd: [170, 240], st: 22, lot: [139, 150, 128], glow: 22 },
  aptnew: { bw: [200, 250], bd: [160, 210], st: 22, lot: [136, 148, 128], glow: 30 },
  ind: { bw: [120, 170], bd: [90, 120], st: 14, lot: [161, 159, 153], glow: 18 },
  hanok: { bw: [45, 60], bd: [36, 46], st: 5, lot: [166, 157, 142], glow: 32 },
};

const PAL = {
  villa: ['#d9d0c3', '#c9b8a6', '#b98d66', '#e3ded5', '#a9735b', '#cfc7b8', '#a28f7c', '#dcd5c9', '#bfae98'],
  shop: ['#cfcac2', '#b9bcbf', '#d8d1c4', '#a9adb1', '#c7b9a5', '#e0dbd2', '#9ea7ad'],
  apt: ['#ebe8e1', '#ede5d5', '#e3e4df', '#f0eadc', '#e6dfd2', '#dfe3e3'],
  office: ['#6e8796', '#7b8f9c', '#8796a0', '#5d7382', '#9aa6ad', '#6c7c74', '#8a8f94', '#a7b0b5', '#4f6575'],
  tower: ['#6f8796', '#7d8d99', '#8c9aa3', '#5e7484', '#a1adb4'],
  ind: ['#b8b6ae', '#9fa5a8', '#c2b49b', '#8f9b8f', '#aab0b0'],
};

const X0 = BOUNDS.x0, Z0 = BOUNDS.z0;

class Grid {
  constructor(cell = 8) {
    this.cell = cell;
    this.n = Math.ceil(SIZE / cell);
    this.d = new Uint8Array(this.n * this.n);
  }

  // Returns false if any covered cell is taken; otherwise marks the footprint.
  take(x, z, hw, hd, rot, margin = 0) {
    const c = Math.cos(rot), s = Math.sin(rot), cell = this.cell, n = this.n;
    const ex = Math.abs(hw * c) + Math.abs(hd * s), ez = Math.abs(hw * s) + Math.abs(hd * c);
    const i0 = Math.max(0, Math.floor((x - ex - X0) / cell)), i1 = Math.min(n - 1, Math.floor((x + ex - X0) / cell));
    const j0 = Math.max(0, Math.floor((z - ez - Z0) / cell)), j1 = Math.min(n - 1, Math.floor((z + ez - Z0) / cell));
    const H = hw + margin, D = hd + margin;
    for (let pass = 0; pass < 2; pass++) {
      for (let j = j0; j <= j1; j++) {
        const cz = Z0 + (j + 0.5) * cell - z;
        for (let i = i0; i <= i1; i++) {
          const cx = X0 + (i + 0.5) * cell - x;
          const u = cx * c + cz * s, v = -cx * s + cz * c;
          if (Math.abs(u) <= H && Math.abs(v) <= D) {
            const k = j * n + i;
            if (pass === 0 && this.d[k]) return false;
            if (pass === 1) this.d[k] = 1;
          }
        }
      }
    }
    return true;
  }

  // Marks a footprint as taken without checking it first.
  mark(x, z, hw, hd, rot) {
    const c = Math.cos(rot), s = Math.sin(rot), cell = this.cell, n = this.n;
    const ex = Math.abs(hw * c) + Math.abs(hd * s), ez = Math.abs(hw * s) + Math.abs(hd * c);
    const i0 = Math.max(0, Math.floor((x - ex - X0) / cell)), i1 = Math.min(n - 1, Math.floor((x + ex - X0) / cell));
    const j0 = Math.max(0, Math.floor((z - ez - Z0) / cell)), j1 = Math.min(n - 1, Math.floor((z + ez - Z0) / cell));
    for (let j = j0; j <= j1; j++) {
      const cz = Z0 + (j + 0.5) * cell - z;
      for (let i = i0; i <= i1; i++) {
        const cx = X0 + (i + 0.5) * cell - x;
        if (Math.abs(cx * c + cz * s) <= hw + cell * 0.5 && Math.abs(-cx * s + cz * c) <= hd + cell * 0.5) this.d[j * n + i] = 1;
      }
    }
  }

  has(x, z) {
    const i = Math.floor((x - X0) / this.cell), j = Math.floor((z - Z0) / this.cell);
    if (i < 0 || j < 0 || i >= this.n || j >= this.n) return true;
    return this.d[j * this.n + i] === 1;
  }
}

export async function generateCity({ terrain, occ, q, progress, reserve = [] }) {
  const zones = ZONES.map(([type, lon, lat, r, ang], i) => {
    const [x, z] = P(lon, lat);
    return { type, x, z, r, ang: (ang * Math.PI) / 180, seed: 1000 + i * 77 };
  });
  const buildings = [], blocks = [], trees = [], hanoks = [];
  const grid = new Grid(8);
  for (const r of reserve) grid.mark(r.x, r.z, r.hw, r.hd, r.rot);
  const R = rng(20251218);

  const nearest = (x, z) => {
    let best = -1, bs = 1e9;
    for (let i = 0; i < zones.length; i++) {
      const Z = zones[i];
      const s = Math.hypot(x - Z.x, z - Z.z) / Z.r;
      if (s < bs) { bs = s; best = i; }
    }
    return { i: best, s: bs };
  };

  const siteOk = (x, z, hw, hd, rot) => {
    const c = Math.cos(rot), s = Math.sin(rot);
    const pts = [[0, 0], [hw, hd], [-hw, hd], [hw, -hd], [-hw, -hd], [hw, 0], [-hw, 0], [0, hd], [0, -hd]];
    for (const [u, v] of pts) {
      const px = x + u * c - v * s, pz = z + u * s + v * c;
      if (occ.at(px, pz)) return false;
      if (terrain.forestAt(px, pz) > 0.28) return false;
    }
    return terrain.slopeAt(x, z) < 0.22;
  };

  const groundY = (x, z, hw, hd, rot) => {
    const c = Math.cos(rot), s = Math.sin(rot);
    let m = terrain.heightAt(x, z);
    for (const [u, v] of [[hw, hd], [-hw, hd], [hw, -hd], [-hw, -hd]]) m = Math.min(m, terrain.heightAt(x + u * c - v * s, z + u * s + v * c));
    return m - 0.6;
  };

  // Building record: centre x,z; half sizes; height; rotation; type; floor height; colour; variant; base y offset
  const add = (x, z, hw, hd, h, rot, t, fh, color, opt = {}) => {
    if (hw < 2 || hd < 2 || h < 2) return false;
    if (!opt.onTop) {
      if (!siteOk(x, z, hw, hd, rot)) return false;
      if (!grid.take(x, z, hw, hd, rot, 0.5)) return false;
    }
    const y = opt.y ?? groundY(x, z, hw, hd, rot);
    buildings.push({ x, z, y, w: hw * 2, d: hd * 2, h, rot, t, fh, color, v: opt.v ?? 0, cyl: !!opt.cyl, seed: R() });
    return true;
  };

  const tree = (x, z, kind, h, needFree = true) => {
    if (needFree) {
      const o = occ.at(x, z);
      if (o & 5) return;
      if (grid.has(x, z)) return;
    }
    trees.push({ x, z, y: terrain.heightAt(x, z), h, kind });
  };

  // local frame helpers
  const L = (b, u, v) => {
    const c = Math.cos(b.rot), s = Math.sin(b.rot);
    return [b.x + u * c - v * s, b.z + u * s + v * c];
  };

  const fill = {
    low(b, r, k, Z) {
      const rows = b.hd * 2 >= 54 ? 3 : 2;
      const rowD = (b.hd * 2) / rows;
      const lotScale = q.lotScale;
      for (let row = 0; row < rows; row++) {
        let u = -b.hw;
        while (u < b.hw - 6) {
          const lw = Math.min(b.hw - u, (11 + r() * 7) * lotScale);
          if (r() > 0.07) {
            const w = lw * (0.78 + r() * 0.14), d = rowD * (0.72 + r() * 0.18);
            let floors = 3 + Math.floor(r() * 3.6);
            if (r() < 0.08) floors += 3 + Math.floor(r() * 5);
            const [x, z] = L(b, u + lw / 2, -b.hd + rowD * (row + 0.5));
            add(x, z, w / 2, d / 2, floors * 2.9 + 0.8, b.rot, BT.villa, 2.9, pick(r, PAL.villa), { v: r() < 0.45 ? 1 : 0 });
          }
          u += lw;
        }
      }
      if (r() < 0.25) {
        const [x, z] = L(b, (r() - 0.5) * b.hw, b.hd + b.st * 0.5);
        tree(x, z, 0, 7 + r() * 4);
      }
    },
    mixed(b, r, k, Z) {
      const rows = 2;
      const rowD = (b.hd * 2) / rows;
      for (let row = 0; row < rows; row++) {
        let u = -b.hw;
        while (u < b.hw - 8) {
          const lw = Math.min(b.hw - u, (15 + r() * 10) * q.lotScale);
          const w = lw * (0.82 + r() * 0.12), d = rowD * (0.75 + r() * 0.17);
          let floors = 4 + Math.floor(r() * 7);
          if (r() < 0.15 + k * 0.2) floors += 5 + Math.floor(r() * 9);
          const [x, z] = L(b, u + lw / 2, -b.hd + rowD * (row + 0.5));
          add(x, z, w / 2, d / 2, floors * 3.4 + 1, b.rot, BT.shop, 3.4, pick(r, PAL.shop));
          u += lw;
        }
      }
    },
    office(b, r, k, Z, cbd) {
      const nLots = b.hw * 2 > 100 && r() < 0.6 ? 2 : 1;
      const lotW = (b.hw * 2) / nLots;
      for (let l = 0; l < nLots; l++) {
        const cu = -b.hw + lotW * (l + 0.5);
        const fw = lotW * (0.5 + r() * 0.32), fd = b.hd * 2 * (0.48 + r() * 0.3);
        const tall = cbd ? 22 + 105 * Math.pow(r(), 1.4) * (0.45 + 0.55 * k) : 28 + 150 * Math.pow(r(), 1.7) * (0.4 + 0.6 * k);
        const h = r() < 0.05 ? 170 + r() * 70 : tall;
        const [x, z] = L(b, cu, (r() - 0.5) * 10);
        const cyl = r() < 0.07;
        const fh = 3.9;
        const color = pick(r, PAL.office);
        if (cyl) {
          const rad = Math.min(fw, fd) / 2;
          if (add(x, z, rad, rad, h, b.rot, BT.office, fh, color, { cyl: true })) {
            add(x, z, rad * 0.55, rad * 0.55, 6, b.rot, BT.plain, 3, '#8b8f93', { onTop: true, y: buildings[buildings.length - 1].y + h, cyl: true });
          }
          continue;
        }
        if (r() < 0.35 && h > 50) {
          // podium + tower
          const pw = lotW * 0.45, pd = b.hd * 0.9;
          if (add(x, z, pw, pd, 14 + r() * 8, b.rot, BT.shop, 4.5, pick(r, PAL.shop))) {
            const y = buildings[buildings.length - 1].y;
            add(x, z, fw / 2, fd / 2, h, b.rot, BT.office, fh, color, { onTop: true, y });
            add(x, z, fw * 0.3, fd * 0.3, 5 + r() * 4, b.rot, BT.plain, 3, '#8d9196', { onTop: true, y: y + h });
          }
          continue;
        }
        if (add(x, z, fw / 2, fd / 2, h, b.rot, BT.office, fh, color)) {
          const y = buildings[buildings.length - 1].y;
          if (r() < 0.6) add(x, z, fw * 0.28, fd * 0.3, 4 + r() * 5, b.rot, BT.plain, 3, '#8d9196', { onTop: true, y: y + h });
          if (h > 120 && r() < 0.5) add(x, z, fw * 0.36, fd * 0.36, 18 + r() * 20, b.rot, BT.office, fh, color, { onTop: true, y: y + h });
        }
      }
      // low frontage along the far side
      if (r() < 0.5) {
        let u = -b.hw;
        while (u < b.hw - 10) {
          const lw = 16 + r() * 10;
          const [x, z] = L(b, u + lw / 2, b.hd - 9);
          add(x, z, lw * 0.42, 7, (3 + Math.floor(r() * 6)) * 3.4, b.rot, BT.shop, 3.4, pick(r, PAL.shop));
          u += lw;
        }
      }
    },
    apt(b, r, k, Z, newTown) {
      const alongU = Math.abs(Math.cos(b.rot)) >= Math.abs(Math.sin(b.rot));
      const Lx = alongU ? b.hw * 2 : b.hd * 2;
      const Dz = alongU ? b.hd * 2 : b.hw * 2;
      const era = r();
      let floors = era < 0.42 ? 12 + Math.floor(r() * 4) : era < 0.84 ? 15 + Math.floor(r() * 10) : 25 + Math.floor(r() * 12);
      if (newTown) floors = 35 + Math.floor(r() * 30);
      const H = floors * 2.8 + 1.5;
      if (newTown || (era > 0.84 && r() < 0.5)) {
        // tower-type apartments
        const n = 2 + Math.floor(r() * 3);
        for (let i = 0; i < n; i++) {
          const a = (i / n) * Math.PI * 2 + r();
          const rr = Math.min(Lx, Dz) * 0.28;
          const uu = Math.cos(a) * rr * (alongU ? Lx / Dz : 1), vv = Math.sin(a) * rr;
          const [x, z] = L(b, alongU ? uu : vv, alongU ? vv : uu);
          const fw = 34 + r() * 12;
          const hh = H * (0.8 + r() * 0.35);
          const cyl = r() < 0.25;
          add(x, z, fw / 2, fw / 2, hh, b.rot + r() * 0.5, BT.tower, 3, pick(r, PAL.tower), { cyl });
        }
        for (let i = 0; i < 18; i++) {
          const [x, z] = L(b, (r() - 0.5) * b.hw * 1.8, (r() - 0.5) * b.hd * 1.8);
          tree(x, z, r() < 0.3 ? 1 : 0, 7 + r() * 5);
        }
        return;
      }
      const sl = (48 + r() * 36) * (q.lotScale > 1 ? 1.15 : 1), sd = 13 + r() * 2;
      const pitch = sd + Math.max(24, H * 0.72);
      const rows = Math.max(1, Math.floor((Dz - 18) / pitch));
      const cols = Math.max(1, Math.floor((Lx - 6) / (sl + 18)));
      const color = pick(r, PAL.apt);
      for (let ri = 0; ri < rows; ri++) {
        const vv = -((rows - 1) * pitch) / 2 + ri * pitch;
        for (let ci = 0; ci < cols; ci++) {
          if (r() < 0.04) continue;
          const uu = -((cols - 1) * (sl + 18)) / 2 + ci * (sl + 18) + (r() - 0.5) * 6;
          const hh = H + (Math.floor(r() * 5) - 2) * 2.8;
          const [x, z] = alongU ? L(b, uu, vv) : L(b, vv, uu);
          const rot = alongU ? b.rot : b.rot + Math.PI / 2;
          if (add(x, z, sl / 2, sd / 2, hh, rot, BT.apt, 2.8, color, { v: Math.floor(r() * 4) })) {
            const y = buildings[buildings.length - 1].y;
            add(x, z, 5, sd * 0.32, 4.5, rot, BT.plain, 3, '#c9c6bf', { onTop: true, y: y + hh });
            // trees in front (south side)
            for (let t = 0; t < 5; t++) {
              const tu = (r() - 0.5) * sl, tv = sd / 2 + 6 + r() * 10;
              const c = Math.cos(rot), s = Math.sin(rot);
              const sign = Math.sin(rot + Math.PI / 2) > 0 ? 1 : -1; // towards south
              tree(x + tu * c - tv * sign * s, z + tu * s + tv * sign * c, r() < 0.25 ? 1 : 0, 6 + r() * 5);
            }
          }
        }
      }
      if (r() < 0.7) {
        const [x, z] = L(b, (r() - 0.5) * b.hw, (r() - 0.5) * b.hd);
        add(x, z, 12, 9, 7, b.rot, BT.shop, 3.4, pick(r, PAL.shop));
      }
    },
    ind(b, r) {
      const n = 1 + Math.floor(r() * 3);
      for (let i = 0; i < n; i++) {
        const w = 30 + r() * 50, d = 22 + r() * 30;
        const [x, z] = L(b, (r() - 0.5) * (b.hw * 2 - w), (r() - 0.5) * (b.hd * 2 - d));
        add(x, z, w / 2, d / 2, 8 + r() * 16, b.rot, BT.ind, 6, pick(r, PAL.ind));
      }
      if (r() < 0.35) {
        const [x, z] = L(b, 0, 0);
        add(x, z, 18, 14, 30 + r() * 40, b.rot, BT.office, 3.8, pick(r, PAL.office));
      }
    },
    hanok(b, r) {
      const rows = 3, rowD = (b.hd * 2) / rows;
      for (let row = 0; row < rows; row++) {
        let u = -b.hw;
        while (u < b.hw - 6) {
          const lw = 11 + r() * 4;
          const [x, z] = L(b, u + lw / 2, -b.hd + rowD * (row + 0.5));
          const w = lw * 0.82, d = rowD * 0.78;
          if (siteOk(x, z, w / 2, d / 2, b.rot) && grid.take(x, z, w / 2, d / 2, b.rot, 0.3)) {
            // a house is wings around a small yard: ㄱ, ㄷ or a single hall with an outbuilding
            const y = groundY(x, z, w / 2, d / 2, b.rot);
            const uc = u + lw / 2, vc = -b.hd + rowD * (row + 0.5);
            const jit = (r() - 0.5) * 0.05;
            const wing = (du, dv, ww, dd, turn) => {
              const [wx, wz] = L(b, uc + du, vc + dv);
              hanoks.push({ x: wx, z: wz, y, w: turn ? dd : ww, d: turn ? ww : dd, rot: b.rot + jit + (turn ? Math.PI / 2 : 0) });
            };
            const back = r() < 0.5 ? -1 : 1, kind = r();
            wing(0, back * d * 0.27, w, d * 0.46, false);
            if (kind < 0.85) wing(-w * 0.32, -back * d * 0.2, w * 0.34, d * 0.56, true);
            if (kind > 0.45 && kind < 0.85) wing(w * 0.32, -back * d * 0.2, w * 0.34, d * 0.56, true);
            if (kind >= 0.85) wing(w * 0.18, -back * d * 0.3, w * 0.42, d * 0.32, false);
          }
          u += lw;
        }
      }
    },
  };

  const lotColor = (base, r) => {
    const j = (r() - 0.5) * 14;
    return `rgb(${clamp(base[0] + j, 0, 255) | 0},${clamp(base[1] + j, 0, 255) | 0},${clamp(base[2] + j * 0.8, 0, 255) | 0})`;
  };

  const doBlock = (type, b, r, k, Z) => {
    if (type === 'cbd') fill.office(b, r, k, Z, true);
    else if (type === 'office') fill.office(b, r, k, Z, false);
    else if (type === 'aptnew') fill.apt(b, r, k, Z, true);
    else fill[type](b, r, k, Z, false);
  };

  const runZone = (Z, zi, isDefault) => {
    const P0 = TYPES[Z.type];
    const r = rng(Z.seed);
    const bw = lerp(P0.bw[0], P0.bw[1], r()) * (Z.type === 'low' || Z.type === 'mixed' ? q.blockScale : 1);
    const bd = lerp(P0.bd[0], P0.bd[1], r()) * (Z.type === 'low' || Z.type === 'mixed' ? q.blockScale : 1);
    const st = P0.st;
    const pu = bw + st, pv = bd + st;
    const c = Math.cos(Z.ang), s = Math.sin(Z.ang);
    const ext = isDefault ? Z.r : Z.r * 1.3;
    const N = Math.ceil(ext / Math.min(pu, pv)) + 1;
    for (let j = -N; j <= N; j++) {
      for (let i = -N; i <= N; i++) {
        const cx = Z.x + (i * pu) * c - (j * pv) * s, cz = Z.z + (i * pu) * s + (j * pv) * c;
        if (isDefault) {
          if (Math.abs(cx - Z.x) > Z.r || Math.abs(cz - Z.z) > Z.r) continue;
          if (nearest(cx, cz).s <= 1.0) continue;
          if (r() > Z.keep) continue;
        } else {
          const d = Math.hypot(cx - Z.x, cz - Z.z);
          if (d > ext) continue;
          if (nearest(cx, cz).i !== zi) continue;
        }
        if (cx < X0 + 300 || cz < Z0 + 300 || cx > X0 + SIZE - 300 || cz > Z0 + SIZE - 300) continue;
        if (occ.at(cx, cz) & 6) continue;
        if (terrain.forestAt(cx, cz) > 0.3) continue;
        const b = { x: cx, z: cz, hw: bw / 2, hd: bd / 2, rot: Z.ang, st, color: lotColor(P0.lot, r), glow: P0.glow };
        blocks.push(b);
        const k = isDefault ? 0 : clamp(1 - Math.hypot(cx - Z.x, cz - Z.z) / Z.r, 0, 1);
        doBlock(Z.type, b, r, k, Z);
      }
    }
  };

  // Strong zones first so they claim their ground.
  const order = ['cbd', 'office', 'aptnew', 'hanok', 'mixed', 'ind', 'apt', 'low'];
  let done = 0;
  for (const t of order) {
    for (let zi = 0; zi < zones.length; zi++) {
      if (zones[zi].type !== t) continue;
      runZone(zones[zi], zi, false);
      done++;
      if (done % 6 === 0) {
        progress(0.1 + 0.55 * (done / zones.length), `건물 ${buildings.length.toLocaleString()}채`);
        await nextFrame();
      }
    }
  }

  // Everything else that is still urban: 1.8 km chunks of low-rise or apartments.
  const chunk = 1800;
  let ci = 0;
  for (let cz = Z0 + chunk / 2; cz < Z0 + SIZE; cz += chunk) {
    for (let cx = X0 + chunk / 2; cx < X0 + SIZE; cx += chunk) {
      const dist = Math.hypot(cx - 1500, cz + 1000);
      const keep = smooth(17500, 9000, dist) * q.fillKeep;
      if (keep < 0.05) continue;
      const nz = nearest(cx, cz);
      const h = hash2(cx | 0, cz | 0);
      const type = h < 0.27 ? 'apt' : h < 0.36 ? 'mixed' : 'low';
      const ang = (nz.i >= 0 ? zones[nz.i].ang : 0) + (hash2(cz | 0, cx | 0) - 0.5) * 0.35;
      runZone({ type, x: cx, z: cz, r: chunk / 2, ang, seed: 5000 + ci++, keep }, -1, true);
    }
    progress(0.65 + 0.15 * ((cz - Z0) / SIZE), `건물 ${buildings.length.toLocaleString()}채`);
    await nextFrame();
  }

  // ---------- trees ----------
  const tr = rng(77);
  // parks and palaces
  for (const [kind, lon, lat, hx, hz, rot, sh] of OPEN) {
    if (kind !== 'park' && kind !== 'palace') continue;
    const [x0, z0] = P(lon, lat);
    const area = Math.PI * hx * hz;
    const n = Math.floor((area / (kind === 'park' ? 650 : 1400)) * q.treeScale);
    const c = Math.cos((rot * Math.PI) / 180), s = Math.sin((rot * Math.PI) / 180);
    for (let i = 0; i < n; i++) {
      let u = (tr() * 2 - 1) * hx, v = (tr() * 2 - 1) * hz;
      if (sh === 'ell' && (u * u) / (hx * hx) + (v * v) / (hz * hz) > 1) continue;
      if (kind === 'palace' && u > -hx * 0.2) continue; // palace courtyards stay open
      const x = x0 + u * c - v * s, z = z0 + u * s + v * c;
      if (occ.at(x, z) & 5) continue;
      if (Math.abs(lon - 126.9769) < 0.001 && kind === 'park') continue; // 광화문광장
      tree(x, z, tr() < 0.3 ? 1 : tr() < 0.15 ? 3 : 0, 8 + tr() * 7, false);
    }
  }
  // mountains close to the centre
  const mtnN = Math.floor(14000 * q.treeScale);
  for (let i = 0, tries = 0; i < mtnN && tries < mtnN * 12; tries++) {
    const ang = tr() * Math.PI * 2, rad = Math.sqrt(tr()) * 9500;
    const x = 2000 + Math.cos(ang) * rad, z = -1500 + Math.sin(ang) * rad;
    const f = terrain.forestAt(x, z);
    if (f < 0.4 || tr() > f) continue;
    const y = terrain.heightAt(x, z);
    trees.push({ x, z, y, h: 9 + tr() * 8, kind: tr() < 0.45 ? 1 : 0 });
    i++;
  }
  progress(0.85, `나무 ${trees.length.toLocaleString()}그루`);
  await nextFrame();
  return { buildings, blocks, trees, hanoks, grid, tree };
}

// Street trees along roads and river-park trees; called once roads exist.
export function streetTrees(roads, river, city, terrain, occ, q) {
  const r = rng(99);
  const step = 26 / q.treeScale;
  for (const rd of roads) {
    if (rd.t !== 'art') continue;
    const pts = rd.flat;
    for (let i = 1; i < pts.length; i++) {
      const [ax, az] = pts[i - 1], [bx, bz] = pts[i];
      const L = Math.hypot(bx - ax, bz - az);
      const nx = -(bz - az) / L, nz = (bx - ax) / L;
      for (let d = r() * step; d < L; d += step) {
        for (const side of [-1, 1]) {
          const off = side * (rd.width / 2 + 3.5);
          const x = ax + ((bx - ax) * d) / L + nx * off, z = az + ((bz - az) * d) / L + nz * off;
          const o = occ.at(x, z);
          if (o & 4) continue;
          if (terrain.forestAt(x, z) > 0.3) continue;
          city.trees.push({ x, z, y: terrain.heightAt(x, z), h: 7 + r() * 4, kind: rd.n.includes('세종') || r() < 0.55 ? 2 : r() < 0.25 ? 3 : 0 });
        }
      }
    }
  }
  // river parks
  for (const line of [river.northPark, river.southPark]) {
    for (let i = 0; i < line.length; i += 1) {
      if (r() > 0.7 * q.treeScale) continue;
      const [x, z] = line[i];
      if (occ.at(x, z) & 1) continue;
      city.trees.push({ x: x + (r() - 0.5) * 16, z: z + (r() - 0.5) * 16, y: terrain.heightAt(x, z), h: 7 + r() * 5, kind: r() < 0.3 ? 3 : 0 });
    }
  }
}
