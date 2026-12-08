"""단면 스윕 부재: (t, z) 단순 다각형 단면을 선형을 따라 s 구간으로 밀어낸 부재 (터널 라이닝·단부 막이·슬래브 날개).

z = 본체 FL 기준 높이 — 측점 s 에서 절대 표고 = lv(s) − offset + z (선형 종단을 따름, 각기둥 부재와 같음).
직선 선형이면 표본 측점 2개(한 덩어리), 곡선이면 표본 측점마다 단면을 이음. 단면은 반시계(t 왼쪽 +, z 위)이고
(s, t, z) 가 오른손 좌표계라 면이 모두 바깥 법선: 옆면 = 단면 변마다 사각형, 양 끝 마개 = 귀 자르기 삼각 분할.
"""
from dataclasses import dataclass, field

from helper import prism_member as PM
from helper.view_item import ViewItem


def signed_area(poly) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]))


def centroid(poly) -> tuple:
    a = signed_area(poly)
    cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        c = x0 * y1 - x1 * y0
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    return cx / (6.0 * a), cy / (6.0 * a)


def triangulate(poly) -> list:
    """반시계 단순 다각형의 귀 자르기 삼각 분할 → 꼭짓점 번호 삼각형 목록 (반시계)"""
    idx = list(range(len(poly)))
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def inside(p, a, b, c):
        return cross(a, b, p) >= -1e-12 and cross(b, c, p) >= -1e-12 and cross(c, a, p) >= -1e-12

    guard = 0
    while len(idx) > 3 and guard < 10 * len(poly) * len(poly):
        guard += 1
        n = len(idx)
        for k in range(n):
            i0, i1, i2 = idx[(k - 1) % n], idx[k], idx[(k + 1) % n]
            a, b, c = poly[i0], poly[i1], poly[i2]
            if cross(a, b, c) <= 1e-14:                       # 오목(또는 일직선) 꼭짓점
                continue
            if any(inside(poly[j], a, b, c) for j in idx if j not in (i0, i1, i2)):
                continue
            tris.append((i0, i1, i2))
            idx.pop(k)
            break
        else:                                                # 남은 것이 일직선 등 — 부채꼴로 마무리
            break
    if len(idx) >= 3:
        tris += [(idx[0], idx[j], idx[j + 1]) for j in range(1, len(idx) - 1)]
    return tris


@dataclass
class SectionSweep:
    """(t, z) 단면 poly(반시계) × s 구간 [s0, s1]"""
    name: str
    poly: list
    s0: float
    s1: float
    _tris: list = field(default=None, repr=False)

    @property
    def area(self) -> float:
        return signed_area(self.poly)

    @property
    def tris(self) -> list:
        if self._tris is None:
            self._tris = triangulate(self.poly)
        return self._tris

    def t_range(self) -> tuple:
        ts = [p[0] for p in self.poly]
        return min(ts), max(ts)

    def z_range(self) -> tuple:
        zs = [p[1] for p in self.poly]
        return min(zs), max(zs)

    # ---------- 체적 ----------
    def volume(self, cfg) -> float:
        """면적 × 길이 × 곡선 보정 (단면 도심 t 기준 (1/L)∫(1 − κ·t)ds)"""
        return self.area * (self.s1 - self.s0) * PM.curve_factor(cfg, self.s0, self.s1, centroid(self.poly)[0])

    # ---------- 3D ----------
    def _ring(self, cfg, s) -> list:
        base = cfg.lv(s) - cfg.station.offset
        out = []
        for t, z in self.poly:
            x, y = cfg.to_world(s, t)
            out.append((x, y, base + z))
        return out

    def faces(self, cfg) -> list:
        """바깥 법선 면 (사각형 옆면 + 삼각형 마개, 3DFACE 꼭짓점 4개 이하)"""
        rs = [self._ring(cfg, s) for s in cfg.sample_s(self.s0, self.s1)]
        n = len(self.poly)
        out = []
        for r0, r1 in zip(rs, rs[1:]):
            for i in range(n):
                j = (i + 1) % n
                out.append((r0[i], r0[j], r1[j], r1[i]))
        out += [(rs[-1][a], rs[-1][b], rs[-1][c]) for a, b, c in self.tris]       # s1 끝 = +s 쪽: 반시계 그대로
        out += [(rs[0][c], rs[0][b], rs[0][a]) for a, b, c in self.tris]          # s0 끝 = −s 쪽: 뒤집음
        return out

    def convex_chunks(self, cfg, step: float = 0.0) -> list:
        """볼록 조각 면 목록 (단면 삼각형 × 측점 표본 사이, step > 0 이면 조각 길이 ≤ step) — 붙은 정거장 2D 절단용"""
        import math
        ss = cfg.sample_s(self.s0, self.s1)
        if step > 0:
            fine = []
            for a, b in zip(ss, ss[1:]):
                k = max(1, int(math.ceil((b - a) / step - 1e-9)))
                fine += [a + (b - a) * i / k for i in range(k)]
            ss = fine + [ss[-1]]
        rs = [self._ring(cfg, s) for s in ss]
        out = []
        for r0, r1 in zip(rs, rs[1:]):
            for a, b, c in self.tris:
                out.append([(r0[a], r0[b], r1[b], r1[a]), (r0[b], r0[c], r1[c], r1[b]), (r0[c], r0[a], r1[a], r1[c]),
                            (r1[a], r1[b], r1[c]), (r0[c], r0[b], r0[a])])
        return out

    # ---------- 2D ----------
    def section_item(self, cfg, sta, layer="SEC_CONCRETE", hatch="SEC_HATCH"):
        """측점 sta 횡단면 (t, 절대 표고) 다각형 또는 None"""
        if not (self.s0 - 1e-9 <= sta <= self.s1 + 1e-9):
            return None
        base = cfg.lv(sta) - cfg.station.offset
        pts = [(t, base + z) for t, z in self.poly]
        t0, t1 = self.t_range()
        return ViewItem(self.name, layer, u0=t0, u1=t1, pts=pts, hatch_layer=hatch)

    @staticmethod
    def _cuts(poly, axis: int, v: float) -> list:
        """축 값 v 인 직선(axis 0 = t 일정, 1 = z 일정)이 다각형을 지나는 다른 축 구간 목록 [(a, b)]"""
        o = 1 - axis
        xs = []
        n = len(poly)
        for i in range(n):
            p, q = poly[i], poly[(i + 1) % n]
            if (p[axis] <= v < q[axis]) or (q[axis] <= v < p[axis]):
                xs.append(p[o] + (v - p[axis]) * (q[o] - p[o]) / (q[axis] - p[axis]))
        xs.sort()
        return [(xs[k], xs[k + 1]) for k in range(0, len(xs) - 1, 2) if xs[k + 1] - xs[k] > 1e-9]

    def profile_items(self, cfg, t_cut, layer="PROF_CONCRETE", hatch="PROF_HATCH") -> list:
        """종단면(t = t_cut 연직면)이 자르는 z 구간마다 선형 표고를 따르는 띠"""
        out = []
        xs = cfg.sample_s(self.s0, self.s1)
        for k, (za, zb) in enumerate(self._cuts(self.poly, 0, t_cut)):
            bot = [(s, cfg.lv(s) - cfg.station.offset + za) for s in xs]
            top = [(s, cfg.lv(s) - cfg.station.offset + zb) for s in reversed(xs)]
            out.append(ViewItem(f"{self.name}_{k}" if k else self.name, layer, u0=xs[0], u1=xs[-1], pts=bot + top,
                                hatch_layer=hatch))
        return out

    def plan_items(self, cut_h, layer="PLAN_OUTLINE") -> list:
        """평면(본체 FL 기준 높이 cut_h 수평면)이 자르는 t 구간마다 사각형 (s, t)"""
        return [ViewItem.rect(f"{self.name}_{k}" if k else self.name, layer, self.s0, self.s1, a, b)
                for k, (a, b) in enumerate(self._cuts(self.poly, 1, cut_h))]
