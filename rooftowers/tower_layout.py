"""지붕 위 구조물 배치: 환기탑(RoofTowerSpec) + U자 계단 지상 출구 둘레 벽(UStairSpec.surface).

- 구조물마다 높이 띠(Band: 외곽 사각형 − 속 칸들)를 쌓음. 맨 아래 띠 하면 = 천장 슬래브 상면(종단을 따름), 그 위 경계는 절대 표고
- 벽을 함께 쓰는 자리: 앞 구조물(환기탑 입력 순서 → 계단)의 외곽 자리를 뒤 구조물 벽에서 뺌. 두께 변화 쐐기는 다른 모든 구조물에 자리를
  내줌. 그래서 뒤 구조물의 속을 앞 구조물 벽 바깥면에 맞대어 놓으면 한 벽을 함께 쓰고, 앞 구조물이 얇아지거나 끝나는 높이부터는
  뒤 구조물 벽이 이어받음 (겹침·틈 없음). 속끼리·속과 남의 벽이 겹치면 오류
- 부재 = 세계 좌표 PlanPrism (곡선 선형은 2m 조각)
"""
import math
from dataclasses import dataclass, field

from config.layout_cache import cached_layout
from helper import trap_region as TR
from helper.plan_prism import make_prism
from openings.opening_kind import OpeningKind
from openings.opening_spec import OpeningSpec
from rooftowers.tower_spec import check_tower_spec, check_wall, resolve_tower_names

STEP = 2.0
LOW = -1e9
VENT, STAIR = "VENT", "STAIR"
_EPS = 1e-6


@dataclass
class TowerPart:
    code: str
    kind: str                    # WALL / ROOF (아래 방 지붕) / LANDING (계단 도착 슬래브) / GRILL
    pieces: list
    thick: float


@dataclass
class Band:
    """높이 띠: 외곽 사각형 outer 안의 칸 cells 를 뺀 자리가 콘크리트 (z0 None = 천장 슬래브 상면)"""
    code: str
    kind: str
    z0: float
    z1: float
    outer: tuple                 # (s0, s1, t0, t1)
    cells: list
    thick: float
    cuts: list = field(default_factory=list)      # 출구 등 더 비우는 사각형 [(사각형, 하단 표고)]


@dataclass
class _Body:
    name: str
    kind: str
    label: str
    bands: list
    taper: tuple = None          # (z0, z1, 얇은 외곽, 두꺼운 외곽)
    slabs: list = field(default_factory=list)     # [(코드, 사각형, z0, z1)]
    grills: list = field(default_factory=list)    # 칸 사각형 (환기탑)
    openings: tuple = ()         # 자기 개구부 이름


@dataclass
class RoofTowerLayout:
    name: str
    kind: str                    # VENT 환기탑 / STAIR 계단 지상 출구
    ground: float
    top: float                   # 윗면 표고
    parts: list
    cells: list                  # 탑 칸 (정거장 s·t 사각형)
    outer: tuple                 # 맨 아래 띠 외곽
    host_s: float
    label: str
    openings: tuple = ()         # 이 구조물이 쓰는 천장 슬래브 개구부 이름

    def pieces(self) -> list:
        return [q for p in self.parts for q in p.pieces]


# ====================================================================== 지상까지 오르는 U자 계단: 층수 + 1 = 지상
def set_surface(cfg):
    """UStairSpec.surface 가 있으면 끝 층 = 층수 + 1 로 맞추고 station.upper = 지상 (검증에서 선형 범위 검사 뒤, 배치 전)"""
    import dataclasses

    from config.station_above import UpperFloor
    from roofexits.roofexit_layout import SKY
    from stairs.ustair_spec import SurfaceExit, resolve_ustair_names
    st = cfg.station
    if not any(getattr(sp, "surface", None) is not None for sp in cfg.ustairs):
        return
    names = resolve_ustair_names(cfg.ustairs)
    mine = [(n, sp) for n, sp in zip(names, cfg.ustairs) if sp.surface is not None]
    what = f"U자 계단 {mine[0][0]}"
    _roof_ok(cfg, what)
    if getattr(cfg, "roof_exits", None):
        raise ValueError(f"{what}: 지붕 위 출입구가 있는 정거장에서는 U자 계단을 지상까지 올릴 수 없습니다")
    F, top = st.floors + 1, []
    for name, sp in mine:
        w, x = f"U자 계단 {name}", sp.surface
        if not isinstance(x, SurfaceExit):
            raise ValueError(f"{w}: 지상 출구 제원 형식이 올바르지 않습니다 ({x!r})")
        check_wall(w, x.wall_t, x.top_wall_t, x.thin_depth, x.taper_h)
        if not x.slab_t > 0:
            raise ValueError(f"{w}: 도착 슬래브 두께는 0보다 커야 합니다 ({x.slab_t})")
        if x.wall_dz < x.arrive_dz - _EPS:
            raise ValueError(f"{w}: 둘레 벽 윗면(지표 위 {x.wall_dz:g}m)이 도착 바닥(지표 위 {x.arrive_dz:g}m)보다 낮습니다")
        if not 0 <= x.exit_w <= sp.well_width + _EPS:
            raise ValueError(f"{w}: 출구 폭({x.exit_w:g}m)은 0 ~ 계단실 폭({sp.well_width:g}m) 이어야 합니다")
        G = ground_of(cfg, None, w)
        up = G + x.arrive_dz - (cfg.lv(sp.s_start) - st.offset + st.height)
        if up < x.slab_t - _EPS:
            raise ValueError(f"{w}: 지상 도착 바닥(EL {G + x.arrive_dz:.3f})이 천장 슬래브 상면보다 도착 슬래브 두께({x.slab_t:g}m) 이상 "
                             "높아야 합니다 (지표 EL 확인)")
        top.append(up)
    if max(top) - min(top) > 1e-3:
        raise ValueError(f"{what}: 지상까지 오르는 U자 계단들의 도착 높이(천장 슬래브 상면 기준)가 서로 다릅니다 "
                         f"({min(top):.3f} ~ {max(top):.3f}m)")
    others = ([("계단", s.name) for s in cfg.stairs if s.lower_floor == st.floors]
              + [("에스컬레이터", s.name) for s in cfg.escalators if s.lower_floor == st.floors]
              + [("엘리베이터", s.name) for s in cfg.elevators if s.upper_floor == F]
              + [("U자 계단", s.name) for s in cfg.ustairs if s.surface is None and s.upper_floor == F])
    if others:
        raise ValueError(f"{others[0][0]} {others[0][1]}".rstrip() + ": 지상까지는 지상 출구를 켠 U자 계단만 오를 수 있습니다")
    cfg.ustairs = [dataclasses.replace(sp, upper_floor=F) if sp.surface is not None and sp.upper_floor != F else sp for sp in cfg.ustairs]
    st.upper = UpperFloor(slab_t=top[0], clear_h=SKY, over_t=0.0, name="지상", roof=True)


def is_surface(cfg) -> bool:
    return any(getattr(sp, "surface", None) is not None for sp in getattr(cfg, "ustairs", None) or [])


def has_towers(cfg) -> bool:
    return bool(getattr(cfg, "roof_towers", None)) or is_surface(cfg)


def ground_of(cfg, own, what: str) -> float:
    G = own if own is not None else cfg.station.ground_el
    if G is None:
        raise ValueError(f"{what}: 지표 EL 을 입력하세요 (1.선형 탭 지표 EL)")
    return G


def _roof_ok(cfg, what: str):
    st = cfg.station
    if st.section == "tunnel":
        raise ValueError(f"{what}: 터널 단면 정거장의 지붕 위에는 놓을 수 없습니다")
    if getattr(cfg, "above", None) is not None:
        raise ValueError(f"{what}: 위에 다른 정거장이 얹혀 있어 지붕 위에 놓을 수 없습니다")
    if not st.roof_t > 0:
        raise ValueError(f"{what}: 본체 천장 슬래브가 없습니다 (천장 슬래브 두께를 입력하세요)")


# ====================================================================== 칸 · 개구부
def _spans(sizes, part, center) -> list:
    a = center - (sum(sizes) + part * (len(sizes) - 1)) / 2.0
    out = []
    for w in sizes:
        out.append((a, a + w))
        a += w + part
    return out


def grid(sp, s, t) -> list:
    """칸 사각형 (s 순 → t 순)"""
    return [(*a, *b) for a in _spans(sp.cells_s, sp.part_t, s) for b in _spans(sp.cells_t, sp.part_t, t)]


def tower_center(sp) -> tuple:
    return (sp.s + sp.shift, sp.t) if sp.shift_axis == "s" else (sp.s, sp.t + sp.shift)


def tower_openings(cfg) -> list:
    """환기탑 칸마다 천장 슬래브 개구부"""
    specs = getattr(cfg, "roof_towers", None) or []
    out = []
    for name, sp in zip(resolve_tower_names(specs), specs):
        check_tower_spec(sp, name)
        for k, (a, b, c, d) in enumerate(grid(sp, sp.s, sp.t), start=1):
            out.append(OpeningSpec(OpeningKind.VENT, a, b - a, (c + d) / 2.0, d - c, [cfg.station.floors], f"{name}_{k}"))
    return out


def _box(cells) -> tuple:
    return min(c[0] for c in cells), max(c[1] for c in cells), min(c[2] for c in cells), max(c[3] for c in cells)


def _grow(r, d) -> tuple:
    return r[0] - d, r[1] + d, r[2] - d, r[3] + d


def _trap(r) -> list:
    a, b, c, d = r
    return [(a, b, c, d, c, d)] if b - a > _EPS and d - c > _EPS else []


def _walls(cells, z_base, z_low, z_top, G, sp):
    """둘레 벽 띠 [아래 두꺼운 띠, 위 얇은 띠] 와 쐐기. z_base None = 천장 슬래브 상면(가장 높은 곳 z_low)"""
    box, wt, tt = _box(cells), sp.wall_t, sp.top_wall_t
    if tt is None or tt >= wt - 1e-9:
        return [Band("WALL", "WALL", z_base, z_top, _grow(box, wt), cells, wt)], None
    z1 = min(G - sp.thin_depth, z_top)
    z0 = z1 - sp.taper_h
    if z0 <= z_low + _EPS:                                  # 토피가 얕음: 처음부터 얇은 벽
        return [Band("WALL", "WALL", z_base, z_top, _grow(box, tt), cells, tt)], None
    bands = [Band("WALL_1", "WALL", z_base, z0, _grow(box, wt), cells, wt), Band("WALL_2", "WALL", z0, z_top, _grow(box, tt), cells, tt)]
    return bands, (z0, z1, _grow(box, tt), _grow(box, wt)) if sp.taper_h > _EPS else None


# ====================================================================== 배치
def _vent_body(cfg, name, sp, roof) -> _Body:
    what = f"환기탑 {name}"
    G = ground_of(cfg, sp.ground_el, what)
    top, opens = G + sp.rise, grid(sp, sp.s, sp.t)
    names = tuple(f"{name}_{k}" for k in range(1, len(opens) + 1))
    r = _box(opens)
    z_low = max(roof(r[0] - sp.wall_t), roof(r[1] + sp.wall_t))
    if abs(sp.shift) <= 1e-9:
        if top - z_low < (sp.grill_t if sp.grill else 0.0) + 0.1:
            raise ValueError(f"{what}: 윗면(EL {top:.3f})이 천장 슬래브 상면(EL {z_low:.3f})보다 높아야 합니다 (지표 EL 확인)")
        bands, taper = _walls(opens, None, z_low, top, G, sp)
        return _Body(name, VENT, what, bands, taper, [], opens if sp.grill else [], names)
    cells = grid(sp, *tower_center(sp))
    along_s = sp.shift_axis == "s"
    a, b = _box(opens), _box(cells)
    room = (min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3]))
    if along_s:                                            # 칸 사이 벽은 옮기는 방향으로 이어짐
        rooms = [(room[0], room[1], *c) for c in _spans(sp.cells_t, sp.part_t, sp.t)]
    else:
        rooms = [(*c, room[2], room[3]) for c in _spans(sp.cells_s, sp.part_t, sp.s)]
    z_low = max(roof(room[0] - sp.wall_t), roof(room[1] + sp.wall_t))
    z0 = z_low + sp.chamber_h
    z1 = z0 + sp.chamber_roof_t
    if top - z1 < (sp.grill_t if sp.grill else 0.0) + 0.1:
        raise ValueError(f"{what}: 윗면(EL {top:.3f})이 아래 방 지붕(EL {z1:.3f})보다 높아야 합니다 (아래 방 높이·지표 EL 확인)")
    out = _grow(room, sp.wall_t)
    bands, taper = _walls(cells, z1, z1, top, G, sp)
    return _Body(name, VENT, what, [Band("CHAMBER_WALL", "WALL", None, z0, out, rooms, sp.wall_t),
                                   Band("CHAMBER_ROOF", "ROOF", z0, z1, out, cells, sp.chamber_roof_t)] + bands,
                 taper, [], cells if sp.grill else [], names)


def _stair_body(cfg, lay, roof) -> _Body:
    sp, x = lay.spec, lay.spec.surface
    name, what = f"{lay.group}_지상", f"U자 계단 {lay.group} 지상 출구"
    G = ground_of(cfg, None, what)
    op = lay.opening
    well = (op.s_start, op.s_end, op.t_lo, op.t_hi)
    z_low = max(roof(well[0] - x.wall_t), roof(well[1] + x.wall_t))
    top, arrive = G + x.wall_dz, G + x.arrive_dz
    if top - z_low < 0.05:
        raise ValueError(f"{what}: 둘레 벽 윗면(EL {top:.3f})이 천장 슬래브 상면(EL {z_low:.3f})보다 높아야 합니다")
    bands, taper = _walls([well], None, z_low, top, G, x)
    d, s0 = sp.direction, sp.s_start
    if x.exit_w > _EPS:                                    # 앞 벽(첫 챌판 쪽) 가운데 출구: 도착 바닥부터 위로 비움
        f = s0 - d * sp.front
        a, b = sorted((f, f - d * (x.wall_t + 1.0)))
        cut = ((a, b, sp.t_center - x.exit_w / 2.0, sp.t_center + x.exit_w / 2.0), arrive)
        for q in bands:
            q.cuts.append(cut)
    fa, fb = sorted((s0, s0 - d * sp.front))
    return _Body(name, STAIR, what, bands, taper, [("LANDING", (fa, fb, sp.t_lo, sp.t_hi), arrive - x.slab_t, arrive)], [], (op.name,))


@cached_layout("roof_towers")
def layout_roof_towers(cfg) -> list:
    if not has_towers(cfg):
        return []
    st = cfg.station
    specs = getattr(cfg, "roof_towers", None) or []
    roof = lambda s: cfg.lv(min(max(s, -st.max_wall_t), st.length + st.max_wall_t)) - st.offset + st.height
    bodies = []
    for name, sp in zip(resolve_tower_names(specs), specs):
        check_tower_spec(sp, name)
        _roof_ok(cfg, f"환기탑 {name}")
        bodies.append(_vent_body(cfg, name, sp, roof))
    bodies += [_stair_body(cfg, x, roof) for x in cfg.ustair_layouts() if x.spec.surface is not None and x.lower_floor == st.floors]
    dup = [b.name for b in bodies]
    dup = sorted({n for n in dup if dup.count(n) > 1})
    if dup:
        raise ValueError(f"지붕 위 구조물 이름이 중복됩니다: {', '.join(dup)}")
    for b in bodies:
        _inside_roof(cfg, b)
    _check_pairs(bodies)
    return [_build(cfg, bodies, i, roof) for i in range(len(bodies))]


def _z0(q) -> float:
    return LOW if q.z0 is None else q.z0


def _inside_roof(cfg, body):
    st = cfg.station
    n = st.floors
    r = body.bands[0].outer
    a, b = st.s_outer(n)
    half = st.width / 2.0 + st.wall_t_at(n)
    ok = r[0] >= a - _EPS and r[1] <= b + _EPS and r[2] >= -half - _EPS and r[3] <= half + _EPS
    where = f"s {a:.2f} ~ {b:.2f}, t ±{half:.2f}"
    if ok and st.section == "shaft":
        from shafts import shaft_layout as SL
        if SL.z_switch(cfg) >= SL.wall_top(cfg) - _EPS:              # 꼭대기까지 원형: 라이닝 바깥 원 안
            (cs, ct), ro = SL.center(cfg), SL.radii(cfg)[1] * math.cos(math.pi / SL.ARC_N)
            ok = all(math.hypot(s - cs, t - ct) <= ro + _EPS for s in r[:2] for t in r[2:])
            where = f"원 바깥 반지름 {ro:.2f}"
    if not ok:
        raise ValueError(f"{body.label}: 벽 바깥면(s {r[0]:.3f} ~ {r[1]:.3f}, t {r[2]:.3f} ~ {r[3]:.3f})이 천장 슬래브({where}) 밖입니다")


def _overlap(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[2], b[2]))


def _check_pairs(bodies):
    for i, a in enumerate(bodies):
        for j, b in enumerate(bodies):
            if i == j:
                continue
            for p in a.bands:
                for q in b.bands:
                    if min(p.z1, q.z1) - max(_z0(p), _z0(q)) > _EPS and any(_overlap(c, q.outer) > 1e-6 for c in p.cells):
                        raise ValueError(f"{a.label} 의 속 공간이 {b.label} 와(과) 겹칩니다 (벽을 함께 쓰려면 속을 상대 벽 바깥면에 맞대세요)")


def _build(cfg, bodies, i, roof) -> RoofTowerLayout:
    me = bodies[i]

    def prisms(traps, zb, zt) -> list:
        out = []
        for a, b, lo0, hi0, lo1, hi1 in traps:
            f = lambda x, p, q: p + (q - p) * (x - a) / (b - a)
            cuts = [a, b] if cfg.align.is_straight else _cuts(a, b)
            for x0, x1 in zip(cuts, cuts[1:]):
                plan = [(x0, f(x0, lo0, lo1)), (x1, f(x1, lo0, lo1)), (x1, f(x1, hi0, hi1)), (x0, f(x0, hi0, hi1))]
                pr = make_prism([cfg.to_world(*q) for q in plan], [zb(*q) for q in plan], [zt(*q) for q in plan])
                if pr is not None:
                    out.append(pr)
        return out

    flat = lambda z: (lambda s, t: z)
    parts = []
    for q in me.bands:
        pcs = []
        zs = {q.z1}
        for b in bodies[:i]:
            zs |= {z for p in b.bands for z in (_z0(p), p.z1) if _z0(q) + _EPS < z < q.z1 - _EPS}
        zs |= {z for _, z in q.cuts if _z0(q) + _EPS < z < q.z1 - _EPS}
        lo = q.z0
        for z in sorted(zs):
            m = (z - 1e-4 if lo is None else (lo + z) / 2.0)
            reg = _trap(q.outer)
            holes = list(q.cells) + [p.outer for b in bodies[:i] for p in b.bands if _z0(p) < m < p.z1] + [r for r, zc in q.cuts if m > zc]
            for h in holes:
                reg = TR.subtract(reg, _trap(h))
            pcs += prisms(reg, (lambda s, t: roof(s)) if lo is None else flat(lo), flat(z))
            lo = z
        parts.append(TowerPart(q.code, q.kind, pcs, q.thick))
    if me.taper is not None:
        parts.append(TowerPart("TAPER", "WALL", _wedge(bodies, i, prisms), me.bands[-1].thick))
    for code, r, z0, z1 in me.slabs:
        parts.append(TowerPart(code, "LANDING", prisms(_trap(r), flat(z0), flat(z1)), z1 - z0))
    top = me.bands[-1].z1
    if me.grills:
        sp = cfg.roof_towers[i]
        parts += [TowerPart(f"GRILL{k}", "GRILL", [p for r in _grill(sp, c) for p in prisms(_trap(r), flat(top - sp.grill_t), flat(top))],
                            sp.grill_t) for k, c in enumerate(me.grills, start=1)]
    box = me.bands[0].outer
    ground = ground_of(cfg, cfg.roof_towers[i].ground_el if me.kind == VENT else None, me.label)
    return RoofTowerLayout(name=me.name, kind=me.kind, ground=ground, top=top, parts=[p for p in parts if p.pieces],
                           cells=me.bands[-1].cells, outer=box, host_s=(box[0] + box[1]) / 2.0, label=me.label, openings=me.openings)


def _cuts(a, b) -> list:
    n = max(1, math.ceil((b - a) / STEP - 1e-9))
    return [a + (b - a) * k / n for k in range(n + 1)]


def _wedge(bodies, i, prisms) -> list:
    """두께 변화 쐐기: 얇은 벽 바깥에 z0 에서 두꺼운 바깥면까지 나온 비스듬한 면 (모서리 연귀). 다른 구조물 자리·앞 구조물 쐐기 자리는 뺌"""
    z0, z1, (a, b, c, d), (A, B, C, D) = bodies[i].taper
    w = a - A
    zm = (z0 + z1) / 2.0
    holes = [p.outer for j, x in enumerate(bodies) if j != i for p in x.bands if min(p.z1, z1) - max(_z0(p), z0) > _EPS]
    holes += [x.taper[3] for x in bodies[:i] if x.taper is not None and min(x.taper[1], z1) - max(x.taper[0], z0) > _EPS]
    assert w > 0 and zm > z0
    up = lambda dist: z1 - (z1 - z0) * min(max(dist / w, 0.0), 1.0)          # dist = 얇은 바깥면에서 거리
    sides = [([(A, a, C, D, c, d)], lambda s, t: up(a - s)), ([(b, B, c, d, C, D)], lambda s, t: up(s - b)),
             ([(A, a, C, C, C, c), (a, b, C, c, C, c), (b, B, C, c, C, C)], lambda s, t: up(c - t)),
             ([(A, a, D, D, d, D), (a, b, d, D, d, D), (b, B, d, D, D, D)], lambda s, t: up(t - d))]
    out = []
    for reg, zt in sides:
        for h in holes:
            reg = TR.subtract(reg, _trap(h))
        out += prisms(reg, lambda s, t: z0, zt)
    return out


def _grill(sp, c) -> list:
    """칸 하나의 그릴 사각형 (테두리 + s 방향 살)"""
    from ventilations.vent_layout import _bars
    a, b, t0, t1 = c
    f = sp.grill_frame
    return [(a, b, t0, t0 + f), (a, b, t1 - f, t1), (a, a + f, t0 + f, t1 - f), (b - f, b, t0 + f, t1 - f)] + \
        [(a + f, b - f, x, y) for x, y in _bars(t0 + f, t1 - f, sp.grill_bar, sp.grill_gap)]


# ====================================================================== 검사
def tower_solids(lay) -> list:
    from elevators.ext_ev_overlap import Convex
    return [Convex(p.code, q.faces()) for p in lay.parts if p.kind != "GRILL" for q in p.pieces]


def check_roof_towers(cfg, openings: list):
    """벽 아래 천장 슬래브 개구부, 다른 본체 밖 구조물(통로·출입구·환기구·지붕 위 출입구)과 입체 겹침 (외부 엘리베이터는 외부 EV 검사가)"""
    lays = layout_roof_towers(cfg)
    if not lays:
        return
    from elevators.ext_ev_overlap import Convex, _hit, entrance_solids, passage_solids
    from roofexits.roofexit_layout import layout_roof_exits, roof_exit_solids
    n = cfg.station.floors
    ops = [(op.name, (op.s_start, op.s_end, op.t_lo, op.t_hi)) for op in openings if n in op.slabs]
    mine = {nm for x in lays for nm in x.openings}
    for x in lays:
        for nm, r in ops:
            if nm not in mine and _overlap(r, x.outer) > 1e-6:
                raise ValueError(f"{x.label}: 천장 슬래브 오프닝 {nm} 위에 놓입니다")
    others = [(f"출구통로 {p.name}", passage_solids(p)) for p in cfg.passage_layouts()]
    others += [(f"출입구 {e.name}", entrance_solids(e)) for e in cfg.entrance_layouts()]
    others += [(f"환기구 {v.name}", [Convex("덕트", q.faces()) for q in v.pieces()]) for v in cfg.vent_layouts()]
    others += [(f"지붕 위 출입구 {x.name}", roof_exit_solids(x)) for x in layout_roof_exits(cfg)]
    for x in lays:
        mine = tower_solids(x)
        for what, sol in others:
            h = _hit(mine, sol)
            if h:
                raise ValueError(f"{x.label}: {h[0]} 이(가) {what} ({h[1]}) 와(과) 겹칩니다")

