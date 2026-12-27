"""나란한 에스컬레이터의 슬래브 개구부 합치기 (사용자 지정: 두 대 사이 좁은 슬래브 띠는 시공하지 않음 — 피트·위층 모두).

- 대상: 같은 층에서 같은 방향으로 오르고, 두 개구부의 t 간격이 두 피트 벽 두께 합보다 작은 이웃 (피트 박스를 합치는 거리와 같음)
- 개구부 s 범위가 같으면(1mm) 하나의 오프닝(`이름1·이름2`, 피트는 `…_PIT`)을 함께 씀 → 유리난간·제연경계벽·둘레 거더·마감이 한 묶음 둘레
- 다르면 각자 오프닝은 그대로 두고 두 s 범위가 겹치는 구간의 사이 띠만 오프닝(`…_GAP`)을 더함 (어긋난 부분의 바닥은 남김)
- 덮개판: 바닥 마감면 높이에서 두 트러스 사이 틈을 막는 금속판 (승강구 바닥판과 같은 두께·재질) — 아래층은 피트가 겹치는 구간 전체,
  위층은 어느 한 대라도 승강구인 구간 (그 앞 경사부 위는 난간 사이 열린 공간)
"""
from dataclasses import dataclass

from escalators.escalator_spec import LANDING_PLATE_T
from escalators.escalator_type import EscalatorPartKind
from openings.opening_spec import OpeningSpec

_SAME = 1e-3             # 같은 s 로 보는 차이
_EPS = 1e-6


@dataclass
class GapCoverLayout:
    """두 트러스 사이 덮개판: end = 'L'(아래층)|'U'(위층), floor = 판이 놓이는 층, rect = (s0, s1, t0, t1), z0 ~ z1 = 본체 FL 기준"""
    name: str
    end: str
    floor: int
    rect: tuple
    z0: float
    z1: float


def _spec(kind, s0, s1, t0, t1, slabs, name) -> OpeningSpec:
    return OpeningSpec(kind=kind, s_start=s0, length=s1 - s0, t_center=(t0 + t1) / 2.0, width=t1 - t0, slabs=list(slabs), name=name)


def _join(names) -> str:
    return "·".join(names)


def _share(items):
    """items = [(배치, (s0, s1, t0, t1))] t 순 → ([(배치 목록, 사각형)] 합친 묶음, [(배치 둘, 사각형)] 사이 띠)"""
    groups, gaps = [], []
    for lay, r in items:
        if groups:
            mates, q = groups[-1]
            prev, limit = mates[-1], mates[-1].spec.pit_wall_t + lay.spec.pit_wall_t
            if lay.t_range[0] >= prev.t_range[1] - _EPS and r[2] - q[3] < limit - _EPS:
                if abs(r[0] - q[0]) < _SAME and abs(r[1] - q[1]) < _SAME:
                    groups[-1] = (mates + [lay], (min(q[0], r[0]), max(q[1], r[1]), min(q[2], r[2]), max(q[3], r[3])))
                    continue
                s0, s1 = max(q[0], r[0]), min(q[1], r[1])
                if s1 - s0 > _SAME and r[2] - q[3] > _SAME:
                    gaps.append(([prev, lay], (s0, s1, q[3], r[2])))
        groups.append(([lay], r))
    return groups, gaps


def _rect(op) -> tuple:
    return op.s_start, op.s_end, op.t_lo, op.t_hi


def _landing(lay) -> tuple:
    """위층 승강구 바깥 덮개판 s 범위 (없으면 None)"""
    up = lay.spec.direction
    mid = lay.s_at(lay.run / 2.0)
    ss = [x for p in lay.parts if p.kind == EscalatorPartKind.OUTER_PLATE for x in p.strips if up * ((x.s0 + x.s1) / 2.0 - mid) > 0]
    return (min(x.s0 for x in ss), max(x.s1 for x in ss)) if ss else None


def share_openings(lays: list) -> None:
    """배치 목록의 opening / pit_opening / platform_hole 을 합치고 gap_openings·gap_holes·gap_covers 를 채움 (모두 제자리)"""
    order = {id(x): i for i, x in enumerate(lays)}

    def names(mates):
        return _join(x.name for x in sorted(mates, key=lambda x: order[id(x)]))

    for key in sorted({(x.lower_floor, x.spec.direction, x.on_platform) for x in lays}):
        row = sorted((x for x in lays if (x.lower_floor, x.spec.direction, x.on_platform) == key), key=lambda x: x.t_range[0])
        # 위층 슬래브
        groups, gaps = _share([(x, _rect(x.opening)) for x in row])
        for mates, r in groups:
            if len(mates) > 1:
                op = _spec(mates[0].opening.kind, *r, mates[0].opening.slabs, names(mates))
                for x in mates:
                    x.opening = op
        for pair, r in gaps:
            op = _spec(pair[0].opening.kind, *r, pair[0].opening.slabs, names(pair) + "_GAP")
            for x in pair:
                x.gap_openings.append(op)
        # 아래층 피트 (승강장 위면 승강장 슬래브 구멍)
        hole = key[2]
        groups, gaps = _share([(x, x.platform_hole[1:] if hole else _rect(x.pit_opening)) for x in row])
        for mates, r in groups:
            if len(mates) > 1:
                nm = names(mates) + "_PIT"
                op = (nm, *r) if hole else _spec(mates[0].pit_opening.kind, *r, mates[0].pit_opening.slabs, nm)
                for x in mates:
                    if hole:
                        x.platform_hole = op
                    else:
                        x.pit_opening = op
        for pair, r in gaps:
            nm = names(pair) + "_PIT_GAP"
            op = (nm, *r) if hole else _spec(pair[0].pit_opening.kind, *r, pair[0].pit_opening.slabs, nm)
            for x in pair:
                if hole:
                    x.gap_holes.append(op)
                else:
                    x.gap_pits.append(op)
        for a, b in zip(row, row[1:]):
            _covers(a, b, names([a, b]))


def _covers(a, b, name):
    """이웃 두 대(t 순)의 사이 띠가 뚫렸으면 덮개판을 a 에 더함"""
    t0, t1 = a.t_range[1], b.t_range[0]
    if t1 - t0 <= _SAME:
        return

    def add(end, floor, s0, s1, z):
        if s1 - s0 > _SAME:
            a.gap_covers.append(GapCoverLayout(f"{name}_COVER_{end}", end, floor, (s0, s1, t0, t1), z - LANDING_PLATE_T, z))

    def between(shared, gaps_a, gaps_b, rect):
        if shared:
            return rect[0], rect[1]
        g = next((x for x in gaps_a if any(x is y for y in gaps_b)), None)
        if g is None:
            return None
        return (g[1], g[2]) if isinstance(g, tuple) else (g.s_start, g.s_end)

    if a.on_platform:
        iv = between(a.platform_hole is b.platform_hole, a.gap_holes, b.gap_holes, a.platform_hole[1:3])
    else:
        iv = between(a.pit_opening is b.pit_opening, a.gap_pits, b.gap_pits, _rect(a.pit_opening))
    if iv:
        add("L", a.lower_floor, *iv, min(a.finish_levels[0], b.finish_levels[0]))
    iv = between(a.opening is b.opening, a.gap_openings, b.gap_openings, _rect(a.opening))
    if iv and a.mid_open and b.mid_open:                     # 지붕 위 출입구: 위쪽 개구부 = 중층 슬래브 개구부
        iv = (max(a.mid_open[0], b.mid_open[0]), min(a.mid_open[1], b.mid_open[1]))
    la, lb = _landing(a), _landing(b)
    if iv and la and lb:
        add("U", a.lower_floor + 1, max(iv[0], min(la[0], lb[0])), min(iv[1], max(la[1], lb[1])), min(a.finish_levels[1], b.finish_levels[1]))


def unique(items) -> list:
    """같은 객체를 한 번만 (여러 대가 함께 쓰는 오프닝)"""
    out, seen = [], set()
    for x in items:
        if id(x) not in seen:
            seen.add(id(x))
            out.append(x)
    return out


def covers_at(cfg, floor: int) -> list:
    """그 층 바닥의 덮개판 평면 (바닥 마감이 피함)"""
    return [c.rect for x in cfg.escalator_layouts() for c in x.gap_covers if c.floor == floor]
