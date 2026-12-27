"""지붕 위 출입구 배치 (config → 평면 영역·지상 구간). 입력·규칙은 roofexit_spec 설명 참고.

- 평면은 정거장 (s, t) 에서 사다리꼴 영역 연산(helper.trap_region)으로, 부재 = 세계 좌표 PlanPrism (하면은 정거장 종단을 따르고
  지표·출구 높이는 절대 표고)
- 중층 = 층수 + 1 (`StationParameters.upper`, UpperFloor(roof=True)): 최상층에서 시작하는 에스컬레이터·계단이 그 높이로 도착.
  천장 슬래브 개구부는 부재 하면이 천장 슬래브 상면 위로 올라오는 곳까지(각 배치), 중층 슬래브 개구부는 같은 시작 ~ 도착 끝(`mid_open`)
- 지상 구간 = 출입구 모양 배치(EntranceLayout, 박스 없음) → 출입구 엔진이 계단·에스컬레이터를 그대로 출력
"""
import dataclasses
import math
from dataclasses import dataclass, field
from types import SimpleNamespace

from config.layout_cache import cached_layout
from config.station_above import UpperFloor
from helper import trap_region as TR
from helper.plan_prism import make_prism
from roofexits.roofexit_spec import (ESCALATOR, MARGIN, RoofExitSpec, check_roof_exit_spec, leg_names,
                                     resolve_roof_exit_names)

MID_NAME = "중층"
SKY = 100.0                      # 중층 위는 하늘 (머리 높이 제한 없음)
STEP = 2.0                       # 곡선 선형: 조각의 s 길이 상한
_EPS = 1e-6


@dataclass
class RoofExitPart:
    code: str
    kind: str                    # WALL / MID / SUPPORT / LANDING / LANDWALL / PAVE / FLOOR / LEAN
    pieces: list
    thick: float


@dataclass
class RoofExitLayout:
    name: str
    spec: RoofExitSpec
    ground: float
    exit_level: float
    parts: list
    legs: list                   # EntranceLayout
    inner: list                  # 외곽 벽 안쪽 면 다각형 (반시계, 정거장 s·t)
    outer: list
    mid_region: list = field(default_factory=list)     # 중층 슬래브 사다리꼴
    host_s: float = 0.0

    def pieces(self) -> list:
        return [q for p in self.parts for q in p.pieces]


# ====================================================================== 중층 = 층수 + 1
def set_upper(cfg):
    """개착 정거장의 station.upper (검증 맨 앞). 입력 형식도 여기서 검사"""
    specs = getattr(cfg, "roof_exits", None) or []
    st = cfg.station
    if st.section == "shaft":
        if specs:
            raise ValueError("지붕 위 출입구는 원형 수직구 정거장에 둘 수 없습니다 (위 개착 정거장에 넣으세요)")
        if cfg.above is None:
            st.upper = None                                # 지상 출구(rooftowers.set_surface)가 다시 채움
        return
    st.upper = None
    if not specs:
        return
    if st.section != "box":
        raise ValueError("지붕 위 출입구는 개착 박스 정거장에만 둘 수 있습니다")
    for i, sp in enumerate(specs, start=1):
        if not isinstance(sp, RoofExitSpec):
            raise ValueError(f"지붕 위 출입구 {i}: 제원 형식이 올바르지 않습니다 ({sp!r})")
    for name, sp in zip(resolve_roof_exit_names(specs), specs):
        check_roof_exit_spec(sp, name)
    if len({round(sp.mid_h, 6) for sp in specs}) > 1:
        raise ValueError("지붕 위 출입구: 중층 높이는 모든 출입구가 같아야 합니다 (최상층 설비의 도착 높이)")
    st.upper = UpperFloor(slab_t=specs[0].mid_h, clear_h=SKY, over_t=0.0, name=MID_NAME, roof=True)
    top = st.top_stop
    for what, items in (("엘리베이터", cfg.elevators), ("U자 계단", cfg.ustairs)):
        for x in items:
            if x.upper_floor == top:
                raise ValueError(f"{what} {x.name}".rstrip() + ": 지붕 위 출입구 중층까지는 직선 계단·에스컬레이터만 오를 수 있습니다"
                                 + (" (지상까지는 외부 엘리베이터 '정거장 안')" if what == "엘리베이터" else ""))


# ====================================================================== 다각형
def signed_area(poly) -> float:
    x0, y0 = poly[0]
    return sum((a[0] - x0) * (b[1] - y0) - (a[1] - y0) * (b[0] - x0) for a, b in zip(poly, poly[1:] + poly[:1])) / 2.0


def ccw(poly) -> list:
    poly = [tuple(map(float, p)) for p in poly]
    return poly if signed_area(poly) > 0 else poly[::-1]


def poly_traps(poly) -> list:
    """단순 다각형(오목 가능) → 사다리꼴 조각 (꼭짓점 s 마다 자르고 변을 t 순으로 짝지음)"""
    n = len(poly)
    edges = [tuple(sorted((poly[i], poly[(i + 1) % n]))) for i in range(n)]
    edges = [e for e in edges if e[1][0] - e[0][0] > 1e-9]
    line = lambda e, s: e[0][1] + (e[1][1] - e[0][1]) * (s - e[0][0]) / (e[1][0] - e[0][0])
    ss = []
    for s in sorted(p[0] for p in poly):
        if not ss or s - ss[-1] > 1e-9:
            ss.append(s)
    out = []
    for a, b in zip(ss, ss[1:]):
        m = (a + b) / 2.0
        cov = sorted((e for e in edges if e[0][0] <= m <= e[1][0]), key=lambda e: line(e, m))
        for lo, hi in zip(cov[::2], cov[1::2]):
            out.append((a, b, line(lo, a), line(hi, a), line(lo, b), line(hi, b)))
    return TR.merge(out)


def offset_poly(poly, d: float) -> list:
    """반시계 다각형을 바깥으로 d 띄움 (연귀)"""
    n, out = len(poly), []
    for i in range(n):
        p, q, r = poly[i - 1], poly[i], poly[(i + 1) % n]
        a, b = _unit(p, q), _unit(q, r)
        na, nb = (a[1], -a[0]), (b[1], -b[0])                  # 바깥 법선 (반시계의 오른쪽)
        k = 1.0 + na[0] * nb[0] + na[1] * nb[1]
        if k < 0.05:
            raise ValueError("외곽 꼭짓점의 각이 너무 뾰족합니다")
        out.append((q[0] + d * (na[0] + nb[0]) / k, q[1] + d * (na[1] + nb[1]) / k))
    return out


def _unit(p, q):
    ln = math.hypot(q[0] - p[0], q[1] - p[1])
    return (q[0] - p[0]) / ln, (q[1] - p[1]) / ln


def _outside(poly_pts, region) -> float:
    """볼록 다각형 중 region 밖 넓이"""
    return TR.area(TR.subtract(TR.polygon(ccw(poly_pts)), region))


def _meet(a, b) -> float:
    """두 볼록 다각형이 겹치는 넓이"""
    return TR.area(TR.intersect(TR.polygon(ccw(a)), TR.polygon(ccw(b))))


def _rect_poly(s0, s1, t0, t1) -> list:
    return [(s0, t0), (s1, t0), (s1, t1), (s0, t1)]


# ====================================================================== 배치
def lower_members(cfg) -> list:
    """최상층에서 중층으로 오르는 설비 [(이름표, 배치)]"""
    n = cfg.station.floors
    return ([("에스컬레이터", x) for x in cfg.escalator_layouts() if x.lower_floor == n]
            + [("계단", x) for x in cfg.stair_layouts() if x.lower_floor == n])


@cached_layout("roof_exits")
def layout_roof_exits(cfg) -> list:
    specs = getattr(cfg, "roof_exits", None) or []
    if not specs:
        return []
    names = resolve_roof_exit_names(specs)
    lower = [(what, x.name, _rect_poly(*x.mid_open, x.opening.t_lo, x.opening.t_hi), x) for what, x in lower_members(cfg)]
    # 나란한 대의 사이 띠: 두 대의 중층 개구부가 겹치는 s 구간도 뚫음
    gaps, seen = [], set()
    escs = [x for w, _, _, x in lower if w == "에스컬레이터"]
    for i, a in enumerate(escs):
        for b in escs[i + 1:]:
            for g in a.gap_openings:
                if any(g is h for h in b.gap_openings) and id(g) not in seen:
                    seen.add(id(g))
                    gaps.append(_rect_poly(max(a.mid_open[0], b.mid_open[0]), min(a.mid_open[1], b.mid_open[1]), g.t_lo, g.t_hi))
    evs = [x for x in cfg.ext_ev_layouts() if x.host == "inside"]
    ev_polys = [(x.name, [cfg.to_station(*x.frame.to_world(u, t), extend=True)
                          for u, t in _rect_poly(*x.outer)]) for x in evs]
    out, homes = [], [[] for _ in lower]
    for name, sp in zip(names, specs):
        inner = ccw(sp.outline)
        region = poly_traps(inner)
        for i, (what, nm, poly, x) in enumerate(lower):
            if _outside(poly, region) < 1e-6:
                homes[i].append(name)
        mine = [poly for i, (_, _, poly, _) in enumerate(lower) if name in homes[i]]
        out.append(_layout(cfg, sp, name, inner, region, mine + [g for g in gaps if _outside(g, region) < 1e-6], ev_polys))
    for (what, nm, poly, _), h in zip(lower, homes):
        if not h:
            raise ValueError(f"{what} {nm}: 중층까지 오르는 자리가 지붕 위 출입구 외곽({', '.join(names)}) 안에 들어가지 않습니다 "
                             f"(필요 s {poly[0][0]:.2f} ~ {poly[2][0]:.2f}, t {poly[0][1]:.2f} ~ {poly[2][1]:.2f}) — 외곽을 넓히거나 설비 위치·방향을 옮기세요")
    for i, a in enumerate(out):
        for b in out[i + 1:]:
            if TR.area(TR.intersect(poly_traps(a.outer), poly_traps(b.outer))) > 1e-6:
                raise ValueError(f"지붕 위 출입구 {a.name} 와 {b.name} 의 외곽이 겹칩니다")
    dup = [leg.name for x in out for leg in x.legs]
    dup = sorted({n for n in dup if dup.count(n) > 1})
    if dup:
        raise ValueError(f"지붕 위 출입구: 지상 구간 이름이 중복됩니다: {', '.join(dup)}")
    return out


def _layout(cfg, sp, name, inner, region, low_holes, ev_polys) -> RoofExitLayout:
    st, what = cfg.station, f"지붕 위 출입구 {name}"
    G = sp.ground_el if sp.ground_el is not None else st.ground_el
    if G is None:
        raise ValueError(f"{what}: 지표 EL 을 입력하세요 (1.선형 탭 지표 EL 또는 이 출입구)")
    try:
        outer = offset_poly(inner, sp.wall_t)
    except ValueError as e:
        raise ValueError(f"{what}: {e}") from None
    n = st.floors
    w = st.wall_t_at(n)
    s0, s1 = st.s_outer(n)
    half = st.width / 2.0 + w
    for s, t in outer:
        if s < s0 - _EPS or s > s1 + _EPS or abs(t) > half + _EPS:
            raise ValueError(f"{what}: 외곽 벽(바깥면 s {s:.3f}, t {t:.3f})이 천장 슬래브(s {s0:.3f} ~ {s1:.3f}, t ±{half:.3f}) 밖입니다")
    base = lambda s: cfg.lv(s) - st.offset
    roof, mid = st.height, st.height + sp.mid_h               # FL 기준 천장 슬래브 상면 / 중층 상면
    exit_z = G + sp.top_h
    top = G + sp.parapet
    ss = [s for s, _ in inner]
    hi_mid = max(base(s) for s in (min(ss), max(ss))) + mid
    if exit_z - hi_mid < 0.3:
        raise ValueError(f"{what}: 출구 바닥(EL {exit_z:.3f})이 중층(EL {hi_mid:.3f})보다 0.3m 이상 높아야 합니다 "
                         "(지표 EL·중층 높이를 확인하세요)")

    ground = lambda z: (lambda s: z)
    rel = lambda z: (lambda s: base(s) + z)

    def prisms(traps, zb, zt) -> list:
        out = []
        for a, b, lo0, hi0, lo1, hi1 in traps:
            cuts = cfg.sample_s(a, b, STEP)
            for x0, x1 in zip(cuts, cuts[1:]):
                f = lambda x, p, q: p + (q - p) * (x - a) / (b - a)
                plan = [(x0, f(x0, lo0, lo1)), (x1, f(x1, lo0, lo1)), (x1, f(x1, hi0, hi1)), (x0, f(x0, hi0, hi1))]
                pr = make_prism([cfg.to_world(*q) for q in plan], [zb(q[0]) for q in plan], [zt(q[0]) for q in plan])
                if pr is not None:
                    out.append(pr)
        return out

    # ---------- 지상 구간
    legs, landings, gaps, fore = [], [], [], []
    holes = list(low_holes) + [q for _, q in ev_polys if _meet_region(q, region) > 1e-9]
    prints = [("아래쪽 설비 개구부", q) for q in low_holes] + [(f"외부 엘리베이터 {m}", q) for m, q in ev_polys]
    for g, gname in zip(sp.legs, leg_names(name, sp)):
        lay, info = _leg(cfg, sp, g, gname, inner, outer, mid, exit_z)
        if _outside(info.foot, region) > 1e-6:
            raise ValueError(f"{what}: 지상 구간 {gname} 이(가) 외곽 벽 안에 들어가지 않습니다")
        for other, q in prints:
            if _meet(info.foot, q) > 1e-6:
                raise ValueError(f"{what}: 지상 구간 {gname} 이(가) {other} 와(과) 평면에서 겹칩니다")
        prints.append((f"지상 구간 {gname}", info.foot))
        legs.append(lay)
        landings.append((gname, info))
        gaps.append((info.edge, info.gap))
        if info.pit is not None:
            holes.append(info.pit)
        if g.forecourt:
            fore.append((gname, info.forecourt))
    hole_traps = [TR.polygon(ccw(q)) for q in holes]

    # ---------- 외곽 벽 (변마다), 중층 슬래브, 받침벽
    parts, m = [], len(inner)
    for i in range(m):
        j = (i + 1) % m
        reg = TR.polygon(ccw([inner[i], inner[j], outer[j], outer[i]]))
        pcs, low = [], []
        for e, gp in gaps:
            if e == i:
                gt = TR.polygon(ccw(gp))
                low += TR.intersect(reg, gt)
                reg = TR.subtract(reg, gt)
        pcs += prisms(reg, rel(roof), ground(top)) + prisms(low, rel(roof), ground(exit_z))
        parts.append(RoofExitPart(f"WALL_{i + 1}", "WALL", pcs, sp.wall_t))
    mid_region, support_cut = list(region), []
    for h in hole_traps:
        mid_region = TR.subtract(mid_region, h)
    parts.append(RoofExitPart("MID", "MID", prisms(mid_region, rel(mid - sp.mid_t), rel(mid)), sp.mid_t))
    for k, wl in enumerate(sp.supports, start=1):
        d = _unit((wl.s0, wl.t0), (wl.s1, wl.t1))
        nx, ny = -d[1] * wl.thick / 2.0, d[0] * wl.thick / 2.0
        reg = TR.intersect(TR.polygon(ccw([(wl.s0 - nx, wl.t0 - ny), (wl.s1 - nx, wl.t1 - ny), (wl.s1 + nx, wl.t1 + ny),
                                           (wl.s0 + nx, wl.t0 + ny)])), region)
        for h in hole_traps + support_cut:                     # 개구부·앞 받침벽 자리는 비움
            reg = TR.subtract(reg, h)
        if not reg:
            raise ValueError(f"{what}: 받침벽 {k} 이(가) 외곽 밖이거나 개구부 안에 있습니다")
        support_cut.append(reg)
        parts.append(RoofExitPart(f"SUPPORT_{k}", "SUPPORT", prisms(reg, rel(roof), rel(mid - sp.mid_t)), wl.thick))
    for gname, info in landings:
        land = TR.polygon(ccw(info.landing))
        if TR.area(land) > 1e-6:
            parts.append(RoofExitPart(f"{gname}_LANDING", "LANDING", prisms(land, ground(exit_z - sp.landing_t), ground(exit_z)),
                                      sp.landing_t))
            edge = TR.intersect(land, TR.polygon(ccw(info.front)))
            parts.append(RoofExitPart(f"{gname}_LANDWALL", "LANDWALL", prisms(edge, rel(mid), ground(exit_z - sp.landing_t)),
                                      sp.landing_t))
    for gname, items in fore:
        parts += [RoofExitPart(f"{gname}_{code}", kind, pcs, thick) for code, kind, pcs, thick in items]
    parts = [p for p in parts if p.pieces]
    return RoofExitLayout(name=name, spec=sp, ground=G, exit_level=exit_z, parts=parts, legs=legs, inner=inner, outer=outer,
                          mid_region=mid_region, host_s=(min(ss) + max(ss)) / 2.0)


def _meet_region(poly, region) -> float:
    return TR.area(TR.intersect(TR.polygon(ccw(poly)), region))


def _hit(line, a, b):
    """반직선 (원점 o, 방향 d) 과 직선 a → b 의 교점 (거리, 변 위 매개변수)"""
    (ox, oy), (dx, dy) = line
    ex, ey = b[0] - a[0], b[1] - a[1]
    den = dx * ey - dy * ex
    if abs(den) < 1e-12:
        return None
    qx, qy = a[0] - ox, a[1] - oy
    return (qx * ey - qy * ex) / den, (qx * dy - qy * dx) / den


def _leg(cfg, sp, g, name, inner, outer, mid, exit_z):
    """지상 구간 1개 → (출입구 모양 배치, 평면 정보: foot 전체 발자국 · pit 중층 개구부 · landing · front · gap · edge · forecourt)"""
    from entrances.entrance_check import check_forecourt
    from entrances.entrance_layout import EntranceFrame, forecourt
    from passages.passage_stair import StairSegmentSpec, entrance_spec
    st, what = cfg.station, f"지붕 위 출입구 지상 구간 {name}"
    esc = g.kind == ESCALATOR
    from entrances.entrance_spec import EntranceSpec
    tw = EntranceSpec.esc_truss_width
    W = g.width if g.width is not None else (g.count * tw + 2 * MARGIN if esc else 1.75)
    seg = StairSegmentSpec(stair=not esc, escalator=esc, escalator_count=g.count if esc else 1, riser_max=g.riser_max, tread=g.tread,
                           flight_rise_max=g.flight_rise_max, landing_len=g.landing_len)
    E = entrance_spec(seg, SimpleNamespace(inner_width=W, wall_t=sp.wall_t, name="", finish=""), what)
    E = dataclasses.replace(E, name=name, top_rise=sp.top_h, fc_length=sp.fc_length)
    if g.forecourt:
        check_forecourt(E, name)
    x, y = cfg.to_world(g.s, g.t)
    th = cfg.theta_at(g.s) + math.radians(g.angle)
    fr = EntranceFrame(x, y, math.cos(th), math.sin(th))
    base = lambda s: cfg.lv(s) - st.offset
    st_of = lambda u, t: cfg.to_station(*fr.to_world(u, t), extend=True)
    floor = lambda u: base(st_of(u, 0.0)[0]) + mid             # 중층 상면 (정거장 종단을 따름)
    zl = floor(0.0)
    rise = exit_z - zl
    a = W / 2.0
    common = dict(name=name, spec=E, passage="", frame=fr, z_floor=zl, ground=exit_z, top_level=exit_z, roof_clear=0.0,
                  box_parts=[], haunches=[])
    if esc:
        lay, u0, u1, pit = _escalators(cfg, sp, E, what, zl, rise, floor, common)
        pit = [st_of(*q) for q in _rect_poly(pit[0], pit[1], -a, a)]
    else:
        lay, u0, u1 = _stair(cfg, E, zl, rise, floor, common)
        pit = None
    lay.roof_exit, lay.floor = True, st.floors

    # ---------- 끝에서 외곽 벽까지: 세 선(가운데·양 변)이 같은 변을 지나야 함 (세계 평면)
    W_in = [cfg.to_world(*q) for q in inner]
    W_out = [cfg.to_world(*q) for q in outer]
    m = len(inner)
    d = (fr.ux, fr.uy)
    first = []
    for v in (-a, 0.0, a):
        o = fr.to_world(u1, v)
        hits = []
        for i in range(m):
            h = _hit((o, d), W_in[i], W_in[(i + 1) % m])
            if h is not None and h[0] >= -_EPS and -1e-9 <= h[1] <= 1.0 + 1e-9:
                hits.append((h[0], i))
        if not hits:
            raise ValueError(f"{what}: 위 끝이 외곽 벽 밖입니다 — 위치를 옮기거나 외곽을 넓히세요")
        first.append(min(hits))
    i = first[1][1]
    if any(k != i for _, k in first):
        raise ValueError(f"{what}: 출구 폭({W:g}m)이 외곽 벽 한 변 안에 들어가지 않습니다 (모서리에 걸림) — 위치·각도를 바꾸세요")
    j = (i + 1) % m
    outs = []
    for v in (-a, 0.0, a):
        h = _hit((fr.to_world(u1, v), d), W_out[i], W_out[j])
        if h is None or not -1e-9 <= h[1] <= 1.0 + 1e-9:
            raise ValueError(f"{what}: 출구 폭({W:g}m)이 외곽 벽 한 변 안에 들어가지 않습니다 (모서리에 걸림) — 위치·각도를 바꾸세요")
        outs.append(u1 + h[0])
    ins = [u1 + max(h, 0.0) for h, _ in first]
    e = _unit(W_out[i], W_out[j])
    nrm = (e[1], -e[0])                                        # 바깥 법선 (세계, 외곽 = 반시계)
    cos = d[0] * nrm[0] + d[1] * nrm[1]
    pts = lambda qs: [st_of(*q) for q in qs]
    landing = pts([(u1, -a), (ins[0], -a), (ins[2], a), (u1, a)])
    ox, oy = fr.to_world(outs[1], 0.0)
    fc = []
    if g.forecourt:
        ff = EntranceFrame(ox, oy, *nrm)
        for code, kind, (t0, t1), strips, thick in forecourt(E, a / cos, 0.0, exit_z - sp.top_h, exit_z):
            pcs = [make_prism([ff.to_world(q.s0, t0), ff.to_world(q.s1, t0), ff.to_world(q.s1, t1), ff.to_world(q.s0, t1)],
                              [q.zb0, q.zb1, q.zb1, q.zb0], [q.zt, q.zt_end, q.zt_end, q.zt]) for q in strips]
            fc.append((code, kind, [q for q in pcs if q is not None], thick))
    info = SimpleNamespace(
        foot=pts([(u0, -a), (ins[0], -a), (ins[2], a), (u0, a)]), pit=pit, landing=landing,
        front=pts([(u1, -a), (u1 + sp.landing_t, -a), (u1 + sp.landing_t, a), (u1, a)]),
        gap=pts([(ins[0] - 0.0, -a), (outs[0], -a), (outs[2], a), (ins[2], a)]), edge=i, forecourt=fc)
    return lay, info


def _escalators(cfg, sp, E, what, zl, rise, floor, common):
    from entrances.entrance_layout import EntranceLayout
    from escalators.escalator_check import check_escalator_shape
    from escalators.escalator_geom import NoseLine, layout_steps, step_range
    from escalators.escalator_layout import clear_from, escalator_part_strips
    esps = [E.escalator_spec(k) for k in range(E.n_escalators)]
    D = E.esc_truss_depth
    if sp.mid_h < D - _EPS:
        raise ValueError(f"{what}: 중층 높이({sp.mid_h:g}m)가 트러스 높이({D:g}m)보다 낮아 하부 피트가 천장 슬래브에 닿습니다")
    tan = math.tan(math.radians(E.esc_angle_deg))
    run = rise / tan
    zu = zl + rise
    lo, hi = -E.esc_lower_ext, run + E.esc_upper_ext
    nl = NoseLine(zl, run, tan, lambda x: zl, lambda x: zu, E.esc_lower_radius, E.esc_upper_radius)
    escs, us = [], []
    for esp in esps:
        check_escalator_shape(esp, what)
        s_lo, s_hi, _ = step_range(esp, nl)
        reach = esp.newel_ext + esp.newel_radius
        if s_lo - reach < lo - _EPS or s_hi + reach > hi + _EPS:
            raise ValueError(f"{what}: 에스컬레이터 스텝과 끝 뉴얼이 트러스보다 깁니다")
        parts, _, us = escalator_part_strips(esp, nl, zl, run, lambda x: x, lambda *_: 1.0, extra_us=nl.breakpoints(),
                                             steps_range=(s_lo, s_hi))
        escs.append(SimpleNamespace(parts=parts, run=run, rise=rise, spec=esp, steps=layout_steps(esp, nl), nose=nl, u_wp=0.0,
                                    finish_levels=(zl, zu)))
    f = [nl(x) - D - floor(x) for x in us]
    end = clear_from([(p, q, r, s) for p, q, r, s in zip(us, us[1:], f, f[1:])])      # 트러스 하면이 중층 위로 올라오는 곳
    lay = EntranceLayout(**common, stair=None, escalator=escs[0], escalators=escs,
                         u=dict(wp_lo=0.0, wp_hi=run, truss_lo=lo, truss_hi=hi, cross=0.0, stair0=0.0, arrive=hi, top=hi, end=hi,
                                roof_end=hi, roof_knee=0.0))
    return lay, lo, hi, (lo, end)


def _stair(cfg, E, zl, rise, floor, common):
    from entrances.entrance_layout import EntranceLayout
    from stairs.stair_layout import plan_risers, stair_part_strips
    ssp = E.stair_spec()
    n, r, counts, run = plan_risers(rise, ssp)
    fs = getattr(cfg, "finish_settings", None)
    fin = fs.stair_finish() if fs is not None else None
    if fin is None:
        parts, finish = stair_part_strips(ssp, counts, r, zl, floor, lambda x: x, lambda *_: 1.0), []
    else:
        from stairs.stair_finish import finished_stair
        fin.check(r)
        parts, finish = finished_stair(ssp, fin, counts, r, zl, floor, lambda x: x, lambda *_: 1.0, (fin.side_t, fin.side_t))
    end = run + ssp.tread
    stair = SimpleNamespace(parts=parts, n_risers=n, riser=r, flight_risers=counts, run=run, start=0.0, finish=finish,
                            finish_base=zl if fin is not None else None)
    lay = EntranceLayout(**common, stair=stair, escalator=None, spec_stair_finish=fin,
                         u=dict(wp_lo=0.0, wp_hi=end, truss_lo=0.0, truss_hi=end, cross=0.0, stair0=0.0, arrive=end, top=end,
                                end=end, roof_end=end, roof_knee=0.0))
    return lay, 0.0, end


# ====================================================================== 겹침 검사
def roof_exit_solids(lay) -> list:
    from elevators.ext_ev_overlap import Convex
    return [Convex(p.code, q.faces()) for p in lay.parts for q in p.pieces]


def check_roof_exit_overlaps(cfg):
    """다른 본체 밖 구조물(통로·출입구·환기구)과 입체 겹침 (외부 엘리베이터와는 외부 EV 검사가, 붙은 정거장은 정거장끼리 검사가 맡음)"""
    from elevators.ext_ev_overlap import Convex, _hit as hit, entrance_solids, passage_solids
    lays = layout_roof_exits(cfg)
    if not lays:
        return
    others = [(f"출구통로 {p.name}", passage_solids(p)) for p in cfg.passage_layouts()]
    others += [(f"출입구 {e.name}", entrance_solids(e)) for e in cfg.entrance_layouts()]
    others += [(f"환기구 {v.name}", [Convex("덕트", q.faces()) for q in v.pieces()]) for v in cfg.vent_layouts()]
    for i, x in enumerate(lays):
        mine = roof_exit_solids(x)
        fcs = [(g.name, [q for q in mine if q.label.startswith(f"{g.name}_FC_")]) for g in x.legs]     # 앞마당 ↔ 자기 외곽 벽·다른 앞마당
        walls = [q for q in mine if q.label.startswith("WALL_")]
        for k, (nm, fc) in enumerate(fcs):
            for what, sol in [("외곽 벽", walls)] + [(f"{m} 앞마당", q) for m, q in fcs[:k]]:
                if hit(fc, sol):
                    raise ValueError(f"지붕 위 출입구 {x.name}: 지상 구간 {nm} 의 앞마당이 {what} 와(과) 겹칩니다 — 위치·각도를 바꾸거나 앞마당 길이를 줄이세요")
        for what, sol in others:
            h = hit(mine, sol)
            if h:
                raise ValueError(f"지붕 위 출입구 {x.name}: {h[0]} 이(가) {what} ({h[1]}) 와(과) 겹칩니다")
        others.append((f"지붕 위 출입구 {x.name}", mine))      # 앞마당끼리·옆 출입구 벽
