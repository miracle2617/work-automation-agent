"""Linear-elastic 2D frame analysis (direct stiffness method, pure Python).

Used for portal frames (gable rafters + columns) and moment-resisting frame
lines. Units: kN, m, kN·m. Element releases model pinned beam ends.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Element:
    i: int
    j: int
    E: float  # kN/m^2
    A: float  # m^2
    I: float  # m^4
    hinge_i: bool = False
    hinge_j: bool = False
    tag: str = ""


@dataclass
class LoadCase:
    nodal: dict[int, tuple[float, float, float]] = field(default_factory=dict)
    # element uniform loads in GLOBAL axes, per unit element length: (qx, qy)
    element: dict[int, tuple[float, float]] = field(default_factory=dict)


@dataclass
class ElementResult:
    stations: list[float]  # 0..L (m)
    N: list[float]  # axial, tension +
    V: list[float]
    M: list[float]  # sagging + (tension on local -y side)

    @property
    def max_abs_m(self) -> float:
        return max(abs(m) for m in self.M)

    @property
    def max_abs_v(self) -> float:
        return max(abs(v) for v in self.V)


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[k]] for k, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("구조물이 불안정합니다(특이 강성행렬).")
        m[col], m[piv] = m[piv], m[col]
        inv = 1.0 / m[col][col]
        for r in range(col + 1, n):
            f = m[r][col] * inv
            if f:
                row_r, row_c = m[r], m[col]
                for c in range(col, n + 1):
                    row_r[c] -= f * row_c[c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))
        x[r] = s / m[r][r]
    return x


class Frame2D:
    def __init__(self) -> None:
        self.nodes: list[tuple[float, float]] = []
        self.supports: dict[int, tuple[bool, bool, bool]] = {}
        self.elements: list[Element] = []

    def node(self, x: float, y: float) -> int:
        self.nodes.append((x, y))
        return len(self.nodes) - 1

    def support(self, n: int, ux: bool = True, uy: bool = True, rz: bool = False) -> None:
        self.supports[n] = (ux, uy, rz)

    def element(self, i: int, j: int, E: float, A: float, I: float, **kw) -> int:
        self.elements.append(Element(i, j, E, A, I, **kw))
        return len(self.elements) - 1

    # ------------------------------------------------------------ internals
    def _geom(self, e: Element) -> tuple[float, float, float]:
        (x1, y1), (x2, y2) = self.nodes[e.i], self.nodes[e.j]
        L = math.hypot(x2 - x1, y2 - y1)
        return L, (x2 - x1) / L, (y2 - y1) / L

    @staticmethod
    def _k_local(e: Element, L: float) -> list[list[float]]:
        EA, EI = e.E * e.A / L, e.E * e.I
        k = [[0.0] * 6 for _ in range(6)]
        k[0][0] = k[3][3] = EA
        k[0][3] = k[3][0] = -EA
        a, b, c, d = 12 * EI / L**3, 6 * EI / L**2, 4 * EI / L, 2 * EI / L
        for (r, s), v in {
            (1, 1): a, (1, 2): b, (1, 4): -a, (1, 5): b,
            (2, 2): c, (2, 4): -b, (2, 5): d,
            (4, 4): a, (4, 5): -b, (5, 5): c,
        }.items():
            k[r][s] = k[s][r] = v
        return k

    @staticmethod
    def _fef(qx: float, qy: float, L: float) -> list[float]:
        return [-qx * L / 2, -qy * L / 2, -qy * L**2 / 12, -qx * L / 2, -qy * L / 2, qy * L**2 / 12]

    def _condensed(self, e: Element, L: float, fef: list[float]) -> tuple[list[list[float]], list[float]]:
        k = self._k_local(e, L)
        f = fef[:]
        released = [d for d, flag in ((2, e.hinge_i), (5, e.hinge_j)) if flag]
        for r in released:
            krr = k[r][r]
            if abs(krr) < 1e-12:
                continue
            col = [k[a][r] for a in range(6)]
            fr = f[r]
            for a in range(6):
                for b in range(6):
                    k[a][b] -= col[a] * col[b] / krr
                f[a] -= col[a] * fr / krr
            for a in range(6):
                k[a][r] = k[r][a] = 0.0
            f[r] = 0.0
        return k, f

    @staticmethod
    def _T(c: float, s: float) -> list[list[float]]:
        t = [[0.0] * 6 for _ in range(6)]
        for o in (0, 3):
            t[o][o], t[o][o + 1] = c, s
            t[o + 1][o], t[o + 1][o + 1] = -s, c
            t[o + 2][o + 2] = 1.0
        return t

    def solve(self, case: LoadCase) -> tuple[list[float], dict[int, ElementResult]]:
        ndof = 3 * len(self.nodes)
        K = [[0.0] * ndof for _ in range(ndof)]
        F = [0.0] * ndof
        cache = {}
        for idx, e in enumerate(self.elements):
            L, c, s = self._geom(e)
            qx, qy = case.element.get(idx, (0.0, 0.0))
            qlx, qly = qx * c + qy * s, -qx * s + qy * c
            k, fef = self._condensed(e, L, self._fef(qlx, qly, L))
            T = self._T(c, s)
            kg = [[sum(T[m][a] * k[m][n] * T[n][b] for m in range(6) for n in range(6)) for b in range(6)] for a in range(6)]
            fg = [sum(T[m][a] * fef[m] for m in range(6)) for a in range(6)]
            dofs = [3 * e.i, 3 * e.i + 1, 3 * e.i + 2, 3 * e.j, 3 * e.j + 1, 3 * e.j + 2]
            for a in range(6):
                F[dofs[a]] -= fg[a]
                for b in range(6):
                    K[dofs[a]][dofs[b]] += kg[a][b]
            cache[idx] = (L, c, s, k, fef, T, dofs, qlx, qly)
        for n, (fx, fy, mz) in case.nodal.items():
            F[3 * n] += fx
            F[3 * n + 1] += fy
            F[3 * n + 2] += mz
        fixed = set()
        for n, flags in self.supports.items():
            for d, flag in enumerate(flags):
                if flag:
                    fixed.add(3 * n + d)
        # rotational dofs with no stiffness (all elements hinged) are restrained
        for d in range(2, ndof, 3):
            if abs(K[d][d]) < 1e-9:
                fixed.add(d)
        free = [d for d in range(ndof) if d not in fixed]
        Kff = [[K[a][b] for b in free] for a in free]
        uf = _solve(Kff, [F[a] for a in free])
        U = [0.0] * ndof
        for k_, d in enumerate(free):
            U[d] = uf[k_]
        results: dict[int, ElementResult] = {}
        for idx, (L, c, s, k, fef, T, dofs, qlx, qly) in cache.items():
            ug = [U[d] for d in dofs]
            ul = [sum(T[a][b] * ug[b] for b in range(6)) for a in range(6)]
            fl = [sum(k[a][b] * ul[b] for b in range(6)) + fef[a] for a in range(6)]
            stations = [L * t / 10 for t in range(11)]
            N = [-fl[0] - qlx * x for x in stations]
            V = [fl[1] + qly * x for x in stations]
            M = [-fl[2] + fl[1] * x + qly * x * x / 2 for x in stations]
            results[idx] = ElementResult(stations, N, V, M)
        return U, results


def combine(results: list[tuple[float, dict[int, ElementResult]]]) -> dict[int, ElementResult]:
    """Linear superposition of factored load-case results."""
    out: dict[int, ElementResult] = {}
    first = results[0][1]
    for idx, base in first.items():
        n = len(base.stations)
        N = [sum(f * r[idx].N[k] for f, r in results) for k in range(n)]
        V = [sum(f * r[idx].V[k] for f, r in results) for k in range(n)]
        M = [sum(f * r[idx].M[k] for f, r in results) for k in range(n)]
        out[idx] = ElementResult(base.stations, N, V, M)
    return out
