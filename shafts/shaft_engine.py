"""원형 수직구 정거장 본체 부재 (shafts/shaft_layout.py): 원형 라이닝 · 박스 벽.

슬래브(원형 구간은 원 밖을 뺀 조각)는 SlabEngine 이, 개착 측벽·마감벽은 만들지 않음 (WallEngine 빈 목록).
부재 조각 = 정거장 로컬 평면 다각형 (s, t) × FL 기준 높이 z0 ~ z1 (수직구 선형은 수평 직선 — 세계 좌표는 강체 변환) —
3D·횡단(s 일정 연직면)·종단(t 일정)·평면(수평면)·IFC(면 집합) 모두 이 조각에서.
- 라이닝 SHAFT_LINING: 원 다각형 변마다 안·바깥 원 사이 고리 사각형 (바닥 슬래브 상면 ~ 전환 높이), 연결통로 개구부 자리는
  현 비율 조각마다 통로 높이를 뺌 (shaft_layout.sector_cut)
- 박스 벽 WALL_{층}_SHAFT: 전환 높이 위, 층마다 내공 정사각 바깥 그 층 외벽 두께 (측벽 2 + 단부벽 2), 환기구 칸 개구부 자리를 뺌
"""
from dataclasses import dataclass, field

from bim_data.common_bim_data import CommonBIMData
from helper.box_piece import polygon_area
from helper.view_item import ViewItem
from openings.decompose import subtract_rects
from shafts.shaft_layout import angles, is_shaft, local_pt, radii, sector_cut, wall_top, z_switch

_EPS = 1e-9


@dataclass
class ShaftPiece:
    """평면 볼록 다각형 [(s, t)] (반시계) × FL 기준 높이 z0 ~ z1"""
    poly: list
    z0: float
    z1: float

    @property
    def volume(self) -> float:
        return abs(polygon_area(self.poly)) * (self.z1 - self.z0)

    def world_faces(self, cfg) -> list:
        base = cfg.lv(cfg.station.length / 2.0) - cfg.station.offset
        p = [cfg.to_world(s, t) for s, t in self.poly]
        if polygon_area(p) < 0:
            p = p[::-1]
        n = len(p)
        za, zb = base + self.z0, base + self.z1
        out = [((p[i][0], p[i][1], za), (p[(i + 1) % n][0], p[(i + 1) % n][1], za),
                (p[(i + 1) % n][0], p[(i + 1) % n][1], zb), (p[i][0], p[i][1], zb)) for i in range(n)]
        out.append(tuple((x, y, zb) for x, y in p))
        out.append(tuple((x, y, za) for x, y in reversed(p)))
        return out

    def _cuts(self, axis: int, v: float) -> list:
        """축 값 v 인 직선(axis 0 = s 일정, 1 = t 일정)이 다각형을 지나는 다른 축 구간 [(a, b)] (볼록 — 하나 이하)"""
        o = 1 - axis
        xs = []
        n = len(self.poly)
        for i in range(n):
            p, q = self.poly[i], self.poly[(i + 1) % n]
            if (p[axis] <= v < q[axis]) or (q[axis] <= v < p[axis]):
                xs.append(p[o] + (v - p[axis]) * (q[o] - p[o]) / (q[axis] - p[axis]))
        return [(min(xs), max(xs))] if len(xs) >= 2 and max(xs) - min(xs) > 1e-9 else []


def _rect(s0, s1, t0, t1) -> list:
    return [(s0, t0), (s1, t0), (s1, t1), (s0, t1)]


def lining_pieces(cfg) -> list:
    """라이닝 고리 조각 [ShaftPiece] (바닥 슬래브 상면 ~ 전환 높이, 연결통로 개구부 자리를 뺌)"""
    zs = z_switch(cfg)
    if zs <= _EPS:
        return []
    ri, ro = radii(cfg)
    ang = angles(cfg)
    out = []
    for a0, a1 in zip(ang, ang[1:] + [ang[0]]):
        pi0, pi1, po0, po1 = local_pt(cfg, ri, a0), local_pt(cfg, ri, a1), local_pt(cfg, ro, a0), local_pt(cfg, ro, a1)
        sl = sector_cut(cfg, a0, a1)
        if not sl:
            out.append(ShaftPiece([pi0, po0, po1, pi1], 0.0, zs))
            continue
        fs = sorted({0.0, 1.0, *(f for f0, f1, *_ in sl for f in (f0, f1) if 0.0 < f < 1.0)})

        def lerp(p, q, f):
            return p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
        for f0, f1 in zip(fs, fs[1:]):
            if f1 - f0 <= _EPS:
                continue
            fm = (f0 + f1) / 2.0
            quad = [lerp(pi0, pi1, f0), lerp(po0, po1, f0), lerp(po0, po1, f1), lerp(pi0, pi1, f1)]
            cut = [(z0, z1) for g0, g1, z0, z1 in sl if g0 <= fm <= g1]
            spans = [(0.0, zs)]
            for z0, z1 in cut:                                   # 통로 높이 구간을 뺌
                spans = [x for a, b in spans for x in ((a, min(b, z0)), (max(a, z1), b)) if x[1] - x[0] > 1e-6]
            out += [ShaftPiece(quad, a, b) for a, b in spans]
    return out


def box_walls(cfg, n: int) -> list:
    """층 n 박스 벽 조각 (전환 높이 위 부분, 내공 정사각 바깥 그 층 외벽 두께) — 측벽이 s 방향 외곽 전체"""
    st = cfg.station
    zs, top = z_switch(cfg), wall_top(cfg)
    z0 = max(st.floor_level(n), zs)
    z1 = min(st.floor_level(n + 1), top) if n < st.floors else top
    if z1 - z0 <= 1e-6:
        return []
    L, hw, w = st.length, st.width / 2.0, st.wall_t_at(n)
    side = {sd: [o[3:7] for o in cfg.wall_openings() if o[1] == n and o[2] == sd] for sd in (-1, 1)}
    end = {e: [o[3:7] for o in cfg.end_openings() if o[1] == n and o[2] == e] for e in ("START", "END")}
    out = [ShaftPiece(_rect(a, b, *t), c, d) for t, sd in (((-hw - w, -hw), -1), ((hw, hw + w), 1))
           for a, b, c, d in subtract_rects((-w, L + w, z0, z1), side[sd])]
    return out + [ShaftPiece(_rect(*s, a, b), c, d) for s, e in (((-w, 0.0), "START"), ((L, L + w), "END"))
                  for a, b, c, d in subtract_rects((-hw, hw, z0, z1), end[e])]


@dataclass
class ShaftElementData(CommonBIMData):
    """kind: LINING(원형 라이닝) | WALL(박스 벽), pieces = ShaftPiece"""
    kind: str = "LINING"
    pieces: list = field(default_factory=list)
    floor_n: int = 1

    def volume(self, cfg=None) -> float:
        return sum(p.volume for p in self.pieces)


class ShaftEngine:
    def __init__(self, config):
        self.cfg = config
        self.elements: list[ShaftElementData] = []
        if not is_shaft(config):
            return
        st = config.station
        L = st.length
        sp = st.shaft
        pcs = lining_pieces(config)
        if pcs:
            self.elements.append(ShaftElementData(
                name="SHAFT_LINING", family_name="콘크리트-수직구 라이닝", type_name=f"{int(round(sp.lining_t * 1000))}mm",
                level=st.level_name(1), material="Concrete_C24", kind="LINING", pieces=pcs, floor_n=1, pos_x=L / 2.0))
        for n in range(1, st.floors + 1):
            pcs = box_walls(config, n)
            if pcs:
                lv = st.level_name(n)
                self.elements.append(ShaftElementData(
                    name=f"WALL_{lv}_SHAFT", family_name="콘크리트-수직구 벽", type_name=f"{int(round(st.wall_t_at(n) * 1000))}mm",
                    level=lv, material="Concrete_C24", kind="WALL", pieces=pcs, floor_n=n, pos_x=L / 2.0))

    def faces(self, x) -> list:
        return [f for p in x.pieces for f in p.world_faces(self.cfg)]

    # ---------- 3D ----------
    def add_shaft_mesh(self, msp):
        for x in self.elements:
            hs = []
            for f in self.faces(x):
                if len(f) <= 4:
                    hs.append(msp.add_3dface(f, dxfattribs={"layer": "STRUCT_WALL"}))
                else:                                            # 3DFACE 는 꼭짓점 4개까지: 부채꼴 삼각형
                    hs += [msp.add_3dface((f[0], f[j], f[j + 1]), dxfattribs={"layer": "STRUCT_WALL"}) for j in range(1, len(f) - 1)]
            x.source_element = hs

    # ---------- 2D ----------
    def _base(self, s):
        return self.cfg.lv(s) - self.cfg.station.offset

    def section_items(self, sta):
        """측점 sta 횡단면 (t, 절대 표고) — 조각마다 사각형 (층·조각 사이는 해치 merge)"""
        out = []
        base = self._base(sta)
        for x in self.elements:
            for k, p in enumerate(x.pieces):
                for a, b in p._cuts(0, sta):
                    out.append(ViewItem.rect(f"{x.name}_{k}", "SEC_CONCRETE", a, b, base + p.z0, base + p.z1,
                                             hatch_layer="SEC_HATCH", merge=True))
        return out

    def profile_items(self, t_cut=0.0):
        out = []
        for x in self.elements:
            for k, p in enumerate(x.pieces):
                for a, b in p._cuts(1, t_cut):
                    out.append(ViewItem.rect(f"{x.name}_{k}", "PROF_CONCRETE", a, b, self._base(a) + p.z0, self._base(a) + p.z1,
                                             hatch_layer="PROF_HATCH", merge=True))
        return out

    def plan_items(self, cut_h, floor=1):
        return [ViewItem(f"{x.name}_{k}", "PLAN_OUTLINE", min(q[0] for q in p.poly), max(q[0] for q in p.poly), pts=list(p.poly))
                for x in self.elements for k, p in enumerate(x.pieces) if p.z0 - 1e-9 <= cut_h <= p.z1 + 1e-9]
