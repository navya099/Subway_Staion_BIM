"""U자 꺾임 계단(특별피난계단)의 층별 배치 (두 런 + 반층 계단참, 계단실 전체 자동 오프닝) + 검사.

직선 계단 띠 계산(stair_layout.stair_part_strips)을 런마다 그대로 쓰고, 결과는 직선 계단 배치(StairLayout)와 같은 모양의
UStairLayout(층마다 1개)이라 계단 엔진이 3D·2D·IFC 를 함께 만든다. 띠·걷는 면 좌표는 이미 정거장 s (s_at = 그대로).

층 k (lower ≤ k < upper):
- A 줄(첫 런): s_start 에서 direction 으로 nA 단 → 반층 계단참 높이, 마지막 디딤판 끝(s_start + d·nA·g)에서 계단참
- 계단실 계단참: s_start + d·nA·g ~ + 계단참 길이, 계단실 폭 전체 (상면 = 반층, 연직 두께 = 런과 같음)
- B 줄(둘째 런): 반대 방향으로 nB 단 → 위층 바닥, 위층 도착 = s_start (nA > nB 면 B 줄 첫 챌판 앞 한 칸은 계단참 높이)
- 여러 바퀴(flight_rise_max, 사용자 지정 — 통합환기수직구처럼 층이 높은 곳): 위 두 런을 m 번 되풀이. 바퀴 사이에는 첫 챌판 앞에
  공중 층 계단참(길이 = front, 계단실 폭 전체) — 슬래브 k 의 오프닝은 그대로
- 오프닝: 슬래브 k 에 s_start ~ 계단참 끝 × 계단실 폭. 그래서 위층(k+1) 첫 런은 바닥 없이 매달림(하면 = 디딤판 선 − 연직 두께),
  최하층 첫 런만 바닥 위에서 잘림 (직선 계단과 같음).
"""
import math
from dataclasses import dataclass, field
from types import SimpleNamespace

from config.layout_cache import cached_layout
from config.widening import clear_contains_rect, has_pockets
from helper import prism_member as PM
from openings.decompose import overlap_area
from openings.opening_check import slab_label
from openings.opening_kind import OpeningKind
from openings.opening_spec import OpeningSpec
from stairs.stair_layout import PartLayout, base_level, riser_count, stair_part_strips
from stairs.stair_shape import StairStrip
from stairs.stair_type import StairPartKind
from stairs.ustair_railing import extend_lines, lane_lines, layout_ustair_railing
from stairs.ustair_spec import POST_D, STAIRWELL_USE, UStairSpec, resolve_ustair_names

FAMILY = "콘크리트-U자계단"
_EPS = 1e-6
_NO_FLOOR = -1e9
DOOR_LEAF = 0.05                                            # 방화문 문짝 두께 (rooms.door_parts — 여닫는 자리 여유)


@dataclass
class UStairLayout:
    """U자 계단 한 층 (직선 계단 StairLayout 과 같은 속성 — 계단 엔진·검사 공용)"""
    name: str                        # '{이름}_{층}'
    group: str                       # U자 계단 이름
    spec: object                     # UStairSpec
    lower_floor: int
    on_platform: bool
    base_level: float
    n_risers: int
    riser: float
    flight_risers: list              # [nA, nB] × 바퀴 수
    run: float
    length: float
    s_range: tuple
    t_range: tuple
    parts: list                      # PartLayout (A 런, 계단참, B 런) — 띠·걷는 면 모두 s 좌표
    opening: OpeningSpec
    finish: list = field(default_factory=list)
    finish_base: float = None
    railing: list = field(default_factory=list)      # ustair_railing.RailPart (가운데 난간·벽 핸드레일)
    block_range: tuple = None        # 위로 막힌 s 범위 (여러 바퀴면 바퀴 사이 층 계단참 포함) — 벽·ESC·EV 겹침 검사
    family: str = FAMILY

    @property
    def landings(self) -> int:
        return len(self.flight_risers) - 1

    def s_at(self, u: float) -> float:
        return u

    @property
    def arrive_s(self) -> float:
        """위층 도착 선 (= 첫 챌판 s) — 오프닝 둘레 마감에서 도착 쪽 가장자리"""
        return self.spec.s_start


def _surfaces(p, s_at):
    p.surfaces = [(*sorted((s_at(ua), s_at(ub))), zt) for ua, ub, zt in p.surfaces]


def layout_ustair_floor(cfg, spec, group: str, k: int) -> UStairLayout:
    st = cfg.station
    d, g, hw = spec.direction, spec.tread, spec.width / 2.0
    name = f"{group}_{st.level_name(k)}"
    s0 = spec.s_start
    lowest = k == spec.lower_floor
    if lowest:
        z_base, on_pf = base_level(cfg, SimpleNamespace(lower_floor=k, t_lo=spec.t_lo, t_hi=spec.t_hi), name, "U자 계단")
    else:
        z_base, on_pf = st.floor_level(k), False

    def elev(s, z):
        return cfg.lv(s) - st.offset + z

    fs = getattr(cfg, "finish_settings", None)
    fin = fs.stair_finish() if fs is not None else None
    ta, tb = spec.lane_t("A"), spec.lane_t("B")
    ffl_lo = ffl_hi = 0.0
    if fin is not None:
        fin.check()
        if spec.enclose and fs.enabled:                    # 계단실 자동 실 바닥 마감 (실을 붙이기 전·후 같은 값)
            ffl_lo = ffl_hi = fs.for_room(STAIRWELL_USE).ffl
            if k == st.floors and spec.surface is not None:   # 지상 도착 슬래브 (마감 없음)
                ffl_hi = 0.0
            elif k == st.floors and cfg.above is not None:   # 위 정거장 계단실은 그 정거장 마감표
                up = cfg.above.cfg.finish_settings
                ffl_hi = up.for_room(STAIRWELL_USE).ffl if up.enabled else 0.0
        else:
            from finishes.finish_layout import floor_ffl_at
            ffl_lo = floor_ffl_at(cfg, k, s0 - d * 0.01, ta)          # A 런 첫 챌판 앞
            ffl_hi = floor_ffl_at(cfg, k + 1, s0 - d * 0.01, tb)      # B 런 위층 도착 뒤
    z_fin = z_base + ffl_lo                                            # 디딤판 높이 기준 = 아래층 바닥 마감면
    e_base = elev(s0, z_fin)
    height = elev(s0, st.arrive_level(k + 1) + ffl_hi) - e_base     # 위층 도착 = 첫 챌판과 같은 s → 종단구배 무관
    m, n, na, nbs = turn_risers(spec, height, name)
    r = height / n
    cf = lambda sa, sb, t: PM.curve_factor(cfg, sa, sb, t)

    def s_a(u):
        return s0 + d * u
    band = spec.waist_t * math.sqrt(1.0 + (r / g) ** 2)
    sl0, sl1 = sorted((s_a(na * g), s_a(na * g + spec.landing_len)))
    sf0, sf1 = sorted((s0, s0 - d * spec.front))          # 공중 층 계단참 (여러 바퀴 도는 층의 바퀴 사이, 첫 챌판 앞)
    top_floor = k + 1 == spec.upper_floor
    z_up = st.arrive_level(k + 1) + ffl_hi
    if fin is not None:
        from stairs.stair_finish import finished_stair
        fin.check(r)
        sides = {lane: _lane_sides(cfg, spec, fin, k, lane, *sorted((s0, s_a(na * g)))) for lane in ("A", "B")}
    drop = fin.depth if fin is not None else 0.0           # 마감면 → 구조 상면
    parts, finish, railing, fronts = [], [], [], []

    def landing(z, a, b):
        """계단참 (계단실 폭 전체, 마감면 z) + 그 마감"""
        zs = z - drop
        parts.append(PartLayout(StairPartKind.LANDING, [StairStrip(a, b, zs - band, zs - band, zs, curve_factor=cf(a, b, spec.t_center))],
                                surfaces=[(a, b, z)], t_range=(spec.t_lo, spec.t_hi)))
        if fin is not None:
            finish.extend(_flat_finish(fin, spec, [(a, b, spec.t_lo, spec.t_hi, (0.0, 0.0))], zs, z, cf))

    e_lo = e_base
    for i, nb in enumerate(nbs):                            # 한 바퀴 = A 런 · 반층 계단참 · B 런
        ground, last = lowest and i == 0, i == m - 1
        e_land, e_up = e_lo + na * r, e_lo + (na + nb) * r
        floor_a = (lambda u: elev(s_a(u), z_base)) if ground else (lambda u: _NO_FLOOR)
        sb0 = s_a(nb * g)                                 # B 줄 첫 챌판 (위층 도착이 s_start 가 되게)

        def s_b(u, sb0=sb0):
            return sb0 - d * u
        pa, pb = sorted((sb0, s_a(na * g)))               # nA > nB: B 줄 첫 챌판 앞 한 칸 = 계단참 높이
        z_land = e_land - drop
        if fin is None:
            (fa,) = stair_part_strips(SimpleNamespace(tread=g, waist_t=spec.waist_t, t_center=ta), [na], r, e_lo, floor_a, s_a, cf)
            (fb,) = stair_part_strips(SimpleNamespace(tread=g, waist_t=spec.waist_t, t_center=tb), [nb], r, e_land,
                                      lambda u: _NO_FLOOR, s_b, cf)
        else:
            (fa,), fin_a = finished_stair(_lane(spec, ta), fin, [na], r, e_lo, floor_a, s_a, cf, sides["A"])
            (fb,), fin_b = finished_stair(_lane(spec, tb), fin, [nb], r, e_land, lambda u: _NO_FLOOR, s_b, cf, sides["B"])
            finish += fin_a + fin_b
        _surfaces(fa, s_a)
        fa.t_range = (ta - hw, ta + hw)
        parts.append(fa)
        landing(e_land, sl0, sl1)
        _surfaces(fb, s_b)
        if pb - pa > _EPS:
            fb.strips = sorted(fb.strips + [StairStrip(pa, pb, z_land - band, z_land - band, z_land, curve_factor=cf(pa, pb, tb))],
                               key=lambda x: x.s0)
            fb.surfaces.append((pa, pb, e_land))
            if fin is not None:
                finish += _flat_finish(fin, spec, [(pa, pb, tb - hw, tb + hw, sides["B"])], z_land, e_land, cf)
        fb.t_range = (tb - hw, tb + hw)
        parts.append(fb)
        if not last:                                      # 바퀴 사이 층 계단참 (공중)
            fronts.append(e_up)
            landing(e_up, sf0, sf1)

        top = top_floor and last
        lines = lane_lines(spec, e_lo, e_land, e_up, r, na, nb)
        guard = extend_lines(spec, lines, e_lo, e_land, e_up, r, na, nb, ground, top)

        def stand(floor_z, always, e_land=e_land):
            """난간 기둥이 서는 면 (s, m = 기둥 가운데): 첫 챌판 앞 = 층 바닥 마감면(공중이면 계단참), 두 런 뒤 = 계단참, 그 사이 = 없음(always 면 바닥)"""
            def f(s, mid):
                u = d * (mid - s0)
                if u > na * g:
                    return e_land
                return floor_z(s) if always or u < 0.0 else _NO_FLOOR
            return f
        low = (lambda s: elev(s, z_fin)) if i == 0 else (lambda s, z=e_lo: z)
        high = (lambda s: elev(s, z_up)) if last else (lambda s, z=e_up: z)
        rails = layout_ustair_railing(spec, lines, guard, cf, (stand(low, ground), stand(high, False)), e_up, top)
        for p in rails:
            p.mid = i > 0 if p.group in ("GUARD_A", "WALL_A") else not last
            if i > 0:
                p.tag += f"_R{i + 1}"
        railing += rails
        e_lo = e_up
    if fronts and fronts[0] - drop - band - e_base < spec.headroom - 1e-6:
        raise ValueError(f"U자 계단 {name}: 바퀴 사이 층 계단참 아래 유효 높이 {fronts[0] - drop - band - e_base:.3f}m 가 "
                         f"머리 높이({spec.headroom:g}m)보다 낮습니다 — 런 높이 상한을 키우세요")

    length = na * g + spec.landing_len
    s_lo, s_hi = sorted((s0, s_a(length)))
    o_lo, o_hi = (min(s_lo, sf0), max(s_hi, sf1)) if spec.surface is not None and k == st.floors else (s_lo, s_hi)   # 지상 출구: 층 계단참까지
    opening = OpeningSpec(kind=OpeningKind.STAIR, s_start=o_lo, length=o_hi - o_lo, t_center=spec.t_center,
                          width=spec.well_width, slabs=[k], name=name)
    return UStairLayout(name=name, group=group, spec=spec, lower_floor=k, on_platform=on_pf, base_level=z_base,
                        n_risers=n, riser=r, flight_risers=[x for nb in nbs for x in (na, nb)], run=length, length=length,
                        s_range=(s_lo, s_hi), t_range=(spec.t_lo, spec.t_hi), parts=parts, opening=opening,
                        finish=finish, finish_base=z_fin if fin is not None else None, railing=railing,
                        block_range=(min(s_lo, sf0), max(s_hi, sf1)) if fronts else (s_lo, s_hi))


def turn_risers(spec, height: float, name: str = "") -> tuple:
    """층 높이 → (바퀴 수 m, 단수 n, A 런 단수, 바퀴마다 B 런 단수). 런 높이 상한이 없으면 한 바퀴(두 런).
    위층 도착·계단참 자리가 바퀴마다 같도록 A 런은 모두 같은 단수, B 런은 같거나 한 단 적음 (안 맞으면 단수를 늘림)"""
    n0 = riser_count(height, spec.riser_max)
    lim = spec.flight_rise_max
    m = 1 if lim is None else max(1, math.ceil(height / (2.0 * lim) - 1e-9))
    while True:
        na = -(-n0 // (2 * m))
        n = max(n0, m * (2 * na - 1))
        if n < 4 * m:
            raise ValueError(f"U자 계단 {name}: 층 높이 {height:.3f}m 에 비해 단높이 상한이 커서 " +
                             ("단수가 4 미만입니다" if m == 1 else f"{m}바퀴를 돌 수 없습니다 (런 높이 상한 {lim:g}m 확인)"))
        if lim is None or na * height / n <= lim + 1e-9:
            break
        m += 1
    full = n - m * (2 * na - 1)
    return m, n, na, [na if i < full else na - 1 for i in range(m)]


def _lane(spec, tc):
    """한 줄(런)을 직선 계단처럼 (stair_finish.finished_stair 입력)"""
    hw = spec.width / 2.0
    return SimpleNamespace(tread=spec.tread, waist_t=spec.waist_t, t_center=tc, t_lo=tc - hw, t_hi=tc + hw, width=spec.width)


def _lane_sides(cfg, spec, fin, k, lane, s_lo, s_hi) -> tuple:
    """줄 옆면 마감 두께 (t 작은 쪽, 큰 쪽): 두 줄 사이 틈 쪽은 항상 (사용자 지정), 바깥쪽은 직선 계단처럼 벽에 붙지 않았을 때"""
    from stairs.stair_layout import _exposed_sides
    tc = spec.lane_t(lane)
    lo, hi = _exposed_sides(cfg, _lane(spec, tc), fin, k, s_lo, s_hi)
    if fin.side_t <= 1e-9:
        return lo, hi
    gap_hi = tc < spec.t_center                           # 틈 = 계단실 가운데 쪽
    return (lo, fin.side_t) if gap_hi else (fin.side_t, hi)


def _flat_finish(fin, spec, blocks, z_struct, z_top, cf) -> list:
    """수평 칸(계단참·B 줄 첫 챌판 앞 한 칸) 마감: 구조 상면 z_struct ~ 마감면 z_top 을 판석(계단참) 방식으로 — 채움 + 디딤판 판석
    (콘크리트 방식은 채움만). blocks = [(s0, s1, t0, t1, (t0 쪽 옆면, t1 쪽 옆면))]"""
    from finishes.finish_spec import STEP_CONCRETE
    from stairs.stair_finish import FinishPart
    fill_mat = "콘크리트" if fin.method == STEP_CONCRETE else fin.fill_material
    out = []
    for s0, s1, t0, t1, (w0, w1) in blocks:
        a0, a1 = t0 + w0, t1 - w1

        def put(code, mat, ta, tb, z0, z1):
            if z1 - z0 > 1e-9:
                out.append(FinishPart(code, mat, (ta, tb), [StairStrip(s0, s1, z0, z0, z1, curve_factor=cf(s0, s1, (ta + tb) / 2.0))],
                                      [(s0, s1, s0, a0, a1, True)]))
        if fin.method == STEP_CONCRETE:
            put("FILL", fill_mat, a0, a1, z_struct, z_top)
        else:
            put("FILL", fill_mat, a0, a1, z_struct, z_top - fin.tread_t)
            put("TREAD", fin.material, a0, a1, z_top - fin.tread_t, z_top)
        if w0 > 1e-9:
            put("SIDE", fin.side_material, t0, a0, z_struct, z_top)
        if w1 > 1e-9:
            put("SIDE", fin.side_material, a1, t1, z_struct, z_top)
    return out


def check_ustair_spec(station, spec, name: str):
    if not isinstance(spec, UStairSpec):
        raise ValueError(f"U자 계단 {name}: 제원 형식이 올바르지 않습니다 ({spec!r})")
    lo, hi = spec.lower_floor, spec.upper_floor
    for v in (lo, hi):
        if not isinstance(v, int) or isinstance(v, bool):
            raise ValueError(f"U자 계단 {name}: 층 번호가 정수가 아닙니다 ({v!r})")
    floors = station.top_stop
    if not 1 <= lo < hi <= floors:
        raise ValueError(f"U자 계단 {name}: 시작 층 {lo} ~ 끝 층 {hi} 이(가) 범위(1 ~ {floors}, 시작 < 끝)를 벗어납니다")
    if spec.direction not in (1, -1):
        raise ValueError(f"U자 계단 {name}: 오르는 방향은 +1 또는 -1 이어야 합니다 ({spec.direction!r})")
    if spec.turn not in (1, -1):
        raise ValueError(f"U자 계단 {name}: 둘째 런 쪽은 +1 (왼쪽) 또는 -1 (오른쪽) 이어야 합니다 ({spec.turn!r})")
    for label, v in (("런 폭", spec.width), ("단높이 상한", spec.riser_max), ("단너비", spec.tread),
                     ("계단참 길이", spec.landing_len), ("계단 슬래브 두께", spec.waist_t), ("머리 높이", spec.headroom)):
        if not v > 0:
            raise ValueError(f"U자 계단 {name}: {label}은(는) 0보다 커야 합니다 ({v})")
    if spec.flight_rise_max is not None and not spec.flight_rise_max > 0:
        raise ValueError(f"U자 계단 {name}: 런 높이 상한은 0보다 커야 합니다 ({spec.flight_rise_max})")
    if not spec.gap >= 0:
        raise ValueError(f"U자 계단 {name}: 두 줄 사이 폭은 0 이상이어야 합니다 ({spec.gap})")
    for label, v in (("방화문 폭", spec.door_w), ("방화문 높이", spec.door_h), ("핸드레일 높이", spec.rail_h)):
        if not v > 0:
            raise ValueError(f"U자 계단 {name}: {label}은(는) 0보다 커야 합니다 ({v})")
    if spec.front_len is not None and spec.front_len < spec.width - _EPS:
        raise ValueError(f"U자 계단 {name}: 층 계단참 길이({spec.front_len:g}m)는 런 폭({spec.width:g}m) 이상이어야 합니다")
    if not spec.vestibule_len >= 0:
        raise ValueError(f"U자 계단 {name}: 부속실 길이는 0 이상이어야 합니다 ({spec.vestibule_len})")
    if spec.rail and spec.gap < 2 * POST_D + 0.02 - _EPS:
        raise ValueError(f"U자 계단 {name}: 두 줄 사이 폭({spec.gap:g}m)이 가운데 난간(기둥 {POST_D:g}m × 2 + 0.02)보다 좁습니다")
    if spec.rail and spec.enclose and hi > lo + 1:         # 층 계단참으로 연장한 핸드레일 ↔ 안으로 열리는 방화문
        x = (spec.door_w - spec.gap) / 2.0                 # 경첩에서 틈 가장자리까지 (문 중심 = 틈 중심)
        need = math.sqrt(max(spec.door_w ** 2 - max(x, 0.0) ** 2, 0.0)) + DOOR_LEAF + spec.tread
        if spec.front < need - _EPS:
            raise ValueError(f"U자 계단 {name}: 방화문을 열면 층 계단참으로 연장한 핸드레일에 부딪칩니다 — "
                             f"층 계단참 길이를 {math.ceil(need * 100 - 1e-6) / 100:.2f}m 이상으로 하세요 (지금 {spec.front:g}m)")
    if spec.landing_len < spec.width - _EPS:
        raise ValueError(f"U자 계단 {name}: 계단참 길이({spec.landing_len:g}m)는 런 폭({spec.width:g}m) 이상이어야 합니다")


@cached_layout("ustairs")
def layout_ustairs(cfg) -> list:
    """U자 계단마다 층별 UStairLayout (아래층부터). 계단실·층 앞 계단참 자리가 내공 안, 층 사이 머리 높이 검사"""
    st = cfg.station
    out = []
    specs = list(getattr(cfg, "ustairs", []) or [])
    for group, spec in zip(resolve_ustair_names(specs), specs):
        check_ustair_spec(st, spec, group)
        lays = [layout_ustair_floor(cfg, spec, group, k) for k in range(spec.lower_floor, spec.upper_floor)]
        well = (*lays[0].s_range, spec.t_lo, spec.t_hi)
        d = spec.direction
        front = (*sorted((spec.s_start, spec.s_start - d * spec.front)), spec.t_lo, spec.t_hi)   # 층 계단참 (첫 챌판 앞)
        for n in range(spec.lower_floor, spec.upper_floor + 1):
            for what, rect in (("계단실", well), ("층 계단참(첫 챌판 앞)", front)):
                if n == spec.upper_floor and what == "계단실":
                    continue
                if not inside_clear(cfg, n, rect):
                    raise ValueError(f"U자 계단 {group}: {what} (s {rect[0]:.3f} ~ {rect[1]:.3f}, t {rect[2]:.3f} ~ {rect[3]:.3f}) 이(가) "
                                     f"{st.level_name(n)} 내공(구조물 확폭 포함)을 벗어납니다")
        _check_headroom(cfg, spec, group, lays)
        if spec.surface is not None:
            clear = st.arrive_level(st.floors + 1) - spec.surface.slab_t - st.floor_level(st.floors)
            if clear < spec.headroom - _EPS:
                raise ValueError(f"U자 계단 {group}: 지상 도착 슬래브 아래 유효 높이 {clear:.3f}m 가 머리 높이({spec.headroom:g}m)보다 낮습니다")
        out += lays
    return out


def inside_clear(cfg, n, rect) -> bool:
    st = cfg.station
    if n > st.floors and getattr(cfg, "above", None) is not None:
        return cfg.above.contains(rect, _EPS)
    n = min(n, st.floors)                                   # 지상 출구: 천장 슬래브 = 최상층 내공 안
    a, b = st.s_clear(n)
    if rect[0] < a - _EPS or rect[1] > b + _EPS:
        return False
    if has_pockets(cfg, n):
        return clear_contains_rect(cfg, n, rect, _EPS)
    hw = st.width_at(n) / 2.0
    return -hw - _EPS <= rect[2] and rect[3] <= hw + _EPS


def _check_headroom(cfg, spec, group, lays):
    """층마다 걷는 면 위 유효 높이: 위층 U자 계단 부재 하면까지 (맨 위층은 그 위 슬래브 하면까지) ≥ 머리 높이"""
    st = cfg.station
    for i, lay in enumerate(lays):
        higher = lay.parts + (lays[i + 1].parts if i + 1 < len(lays) else [])
        for p in lay.parts:
            for sa, sb, zt in p.surfaces:
                hit = False
                for q in higher:
                    if min(p.t_range[1], q.t_range[1]) - max(p.t_range[0], q.t_range[0]) <= _EPS:
                        continue
                    for x in q.strips:
                        lo, hi = max(sa, x.s0), min(sb, x.s1)
                        if hi - lo <= _EPS:
                            continue
                        clear = min(x.zb_at(lo), x.zb_at(hi)) - zt
                        if clear <= 0:                       # 자기 부재·아래 바퀴
                            continue
                        hit = True
                        if clear < spec.headroom - 1e-6:
                            raise ValueError(f"U자 계단 {group}: {st.level_name(lay.lower_floor)} 계단 위 유효 높이 {clear:.3f}m 가 "
                                             f"머리 높이({spec.headroom:g}m)보다 낮습니다 (위 계단 하면 — 층 높이·계단 슬래브 두께를 확인)")
                front = spec.direction * ((sa + sb) / 2.0 - spec.s_start) < 0          # 바퀴 사이 층 계단참 (그 층 위 슬래브 아래)
                if hit or (i + 1 < len(lays) and not front):
                    continue
                soffit = st.soffit_level(lay.lower_floor if front else lay.lower_floor + 1)
                if front and spec.surface is not None and lay.lower_floor == st.floors:      # 천장이 뚫림 → 지상 도착 슬래브 하면까지
                    soffit = st.arrive_level(st.floors + 1) - spec.surface.slab_t
                for s in (sa, sb):
                    clear = cfg.lv(s) - st.offset + soffit - zt
                    if clear < spec.headroom - 1e-6:
                        raise ValueError(f"U자 계단 {group}: {st.level_name(lay.lower_floor)} 계단 위 유효 높이 {clear:.3f}m 가 "
                                         f"머리 높이({spec.headroom:g}m)보다 낮습니다 (위 슬래브 하면)")


def _rect(lay):
    return (*lay.block_range, *lay.t_range)


def check_ustair_layouts(cfg, ulays: list, stairs: list, openings: list):
    """U자 계단 층마다: 같은 층 직선 계단·다른 U자 계단과 겹침, 서 있는 슬래브(층 − 1)의 다른 오프닝 위(자기 아래층 계단실 제외),
    그 위 오프닝(계단실) 위에 서는 직선 계단, 본체 측벽 벽 마감 표면"""
    from finishes.finish_clear import check_wall_clearance
    level = cfg.station.level_name
    floors = cfg.station.floors
    for i, a in enumerate(ulays):
        check_wall_clearance(cfg, "U자 계단", a.name, a.lower_floor, a.s_range, a.t_range)
        for b in ulays[i + 1:]:
            if b.group != a.group and a.lower_floor == b.lower_floor and overlap_area(_rect(a), _rect(b)) > 1e-9:
                raise ValueError(f"U자 계단 {a.group} 와 {b.group} 이(가) {level(a.lower_floor)} 에서 서로 겹칩니다")
        for s in stairs:
            if a.lower_floor == s.lower_floor and overlap_area(_rect(a), (*s.s_range, *s.t_range)) > 1e-9:
                raise ValueError(f"U자 계단 {a.name} 와 계단 {s.name} 이(가) {level(a.lower_floor)} 에서 서로 겹칩니다")
            if s.lower_floor == a.lower_floor + 1 and not s.on_platform and \
                    overlap_area((*s.s_range, *s.t_range), _rect(a)) > 1e-9:
                raise ValueError(f"계단 {s.name} 이(가) U자 계단 {a.name} 의 계단실 오프닝 위에 놓입니다")
        if a.on_platform:
            continue
        base = a.lower_floor - 1
        own = {u.name for u in ulays if u.group == a.group and u.lower_floor == base}
        for op in openings:
            if base in op.slabs and op.name not in own and \
                    overlap_area((*a.s_range, *a.t_range), (op.s_start, op.s_end, op.t_lo, op.t_hi)) > 1e-9:
                raise ValueError(f"U자 계단 {a.name} 이(가) {slab_label(base, floors)} 의 오프닝 {op.name or op.kind.label} 위에 놓입니다")
