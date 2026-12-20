"""U자 꺾임 계단(특별피난계단)의 층별 배치 (두 런 + 반층 계단참, 계단실 전체 자동 오프닝) + 검사.

직선 계단 띠 계산(stair_layout.stair_part_strips)을 런마다 그대로 쓰고, 결과는 직선 계단 배치(StairLayout)와 같은 모양의
UStairLayout(층마다 1개)이라 계단 엔진이 3D·2D·IFC 를 함께 만든다. 띠·걷는 면 좌표는 이미 정거장 s (s_at = 그대로).

층 k (lower ≤ k < upper):
- A 줄(첫 런): s_start 에서 direction 으로 nA 단 → 반층 계단참 높이, 마지막 디딤판 끝(s_start + d·nA·g)에서 계단참
- 계단실 계단참: s_start + d·nA·g ~ + 계단참 길이, 계단실 폭 전체 (상면 = 반층, 연직 두께 = 런과 같음)
- B 줄(둘째 런): 반대 방향으로 nB 단 → 위층 바닥, 위층 도착 = s_start (nA > nB 면 B 줄 첫 챌판 앞 한 칸은 계단참 높이)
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
from stairs.ustair_spec import UStairSpec, resolve_ustair_names

FAMILY = "콘크리트-U자계단"
_EPS = 1e-6
_NO_FLOOR = -1e9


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
    flight_risers: list              # [nA, nB]
    run: float
    length: float
    s_range: tuple
    t_range: tuple
    parts: list                      # PartLayout (A 런, 계단참, B 런) — 띠·걷는 면 모두 s 좌표
    opening: OpeningSpec
    finish: list = field(default_factory=list)
    finish_base: float = None
    family: str = FAMILY

    @property
    def landings(self) -> int:
        return 1

    def s_at(self, u: float) -> float:
        return u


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

    e_base = elev(s0, z_base)
    height = elev(s0, st.floor_level(k + 1)) - e_base      # 위층 도착 = 첫 챌판과 같은 s → 종단구배 무관
    n = riser_count(height, spec.riser_max)
    if n < 4:
        raise ValueError(f"U자 계단 {name}: 층 높이 {height:.3f}m 에 비해 단높이 상한이 커서 단수가 4 미만입니다")
    r = height / n
    na = (n + 1) // 2
    nb = n - na
    cf = lambda sa, sb, t: PM.curve_factor(cfg, sa, sb, t)
    ta, tb = spec.lane_t("A"), spec.lane_t("B")

    def s_a(u):
        return s0 + d * u
    floor_a = (lambda u: elev(s_a(u), z_base)) if lowest else (lambda u: _NO_FLOOR)
    (fa,) = stair_part_strips(SimpleNamespace(tread=g, waist_t=spec.waist_t, t_center=ta), [na], r, e_base, floor_a, s_a, cf)
    _surfaces(fa, s_a)
    fa.t_range = (ta - hw, ta + hw)

    e_land = e_base + na * r
    band = spec.waist_t * math.sqrt(1.0 + (r / g) ** 2)
    sl0, sl1 = sorted((s_a(na * g), s_a(na * g + spec.landing_len)))
    land = PartLayout(StairPartKind.LANDING, [StairStrip(sl0, sl1, e_land - band, e_land - band, e_land,
                                                          curve_factor=cf(sl0, sl1, spec.t_center))],
                      surfaces=[(sl0, sl1, e_land)], t_range=(spec.t_lo, spec.t_hi))

    sb0 = s_a(nb * g)                                     # B 줄 첫 챌판 (위층 도착이 s_start 가 되게)

    def s_b(u):
        return sb0 - d * u
    (fb,) = stair_part_strips(SimpleNamespace(tread=g, waist_t=spec.waist_t, t_center=tb), [nb], r, e_land,
                              lambda u: _NO_FLOOR, s_b, cf)
    _surfaces(fb, s_b)
    if na > nb:                                          # B 줄 첫 챌판 앞 한 칸 = 계단참 높이
        pa, pb = sorted((sb0, s_a(na * g)))
        fb.strips = sorted(fb.strips + [StairStrip(pa, pb, e_land - band, e_land - band, e_land, curve_factor=cf(pa, pb, tb))],
                           key=lambda x: x.s0)
        fb.surfaces.append((pa, pb, e_land))
    fb.t_range = (tb - hw, tb + hw)

    length = na * g + spec.landing_len
    s_lo, s_hi = sorted((s0, s_a(length)))
    opening = OpeningSpec(kind=OpeningKind.STAIR, s_start=s_lo, length=s_hi - s_lo, t_center=spec.t_center,
                          width=spec.well_width, slabs=[k], name=name)
    return UStairLayout(name=name, group=group, spec=spec, lower_floor=k, on_platform=on_pf, base_level=z_base,
                        n_risers=n, riser=r, flight_risers=[na, nb], run=length, length=length,
                        s_range=(s_lo, s_hi), t_range=(spec.t_lo, spec.t_hi), parts=[fa, land, fb], opening=opening)


def check_ustair_spec(station, spec, name: str):
    if not isinstance(spec, UStairSpec):
        raise ValueError(f"U자 계단 {name}: 제원 형식이 올바르지 않습니다 ({spec!r})")
    floors = station.floors
    lo, hi = spec.lower_floor, spec.upper_floor
    for v in (lo, hi):
        if not isinstance(v, int) or isinstance(v, bool):
            raise ValueError(f"U자 계단 {name}: 층 번호가 정수가 아닙니다 ({v!r})")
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
    if not spec.gap >= 0:
        raise ValueError(f"U자 계단 {name}: 두 줄 사이 폭은 0 이상이어야 합니다 ({spec.gap})")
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
        front = (*sorted((spec.s_start, spec.s_start - d * spec.width)), spec.t_lo, spec.t_hi)   # 층 계단참 (첫 챌판 앞)
        for n in range(spec.lower_floor, spec.upper_floor + 1):
            for what, rect in (("계단실", well), ("층 계단참(첫 챌판 앞 런 폭)", front)):
                if n == spec.upper_floor and what == "계단실":
                    continue
                if not _inside(cfg, n, rect):
                    raise ValueError(f"U자 계단 {group}: {what} (s {rect[0]:.3f} ~ {rect[1]:.3f}, t {rect[2]:.3f} ~ {rect[3]:.3f}) 이(가) "
                                     f"{st.level_name(n)} 내공(구조물 확폭 포함)을 벗어납니다")
        _check_headroom(cfg, spec, group, lays)
        out += lays
    return out


def _inside(cfg, n, rect) -> bool:
    st = cfg.station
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
        above = lays[i + 1] if i + 1 < len(lays) else None
        for p in lay.parts:
            for sa, sb, zt in p.surfaces:
                if above is not None:
                    for q in above.parts:
                        if min(p.t_range[1], q.t_range[1]) - max(p.t_range[0], q.t_range[0]) <= _EPS:
                            continue
                        for x in q.strips:
                            lo, hi = max(sa, x.s0), min(sb, x.s1)
                            if hi - lo <= _EPS:
                                continue
                            clear = min(x.zb_at(lo), x.zb_at(hi)) - zt
                            if clear < spec.headroom - 1e-6:
                                raise ValueError(f"U자 계단 {group}: {st.level_name(lay.lower_floor)} 계단 위 유효 높이 {clear:.3f}m 가 "
                                                 f"머리 높이({spec.headroom:g}m)보다 낮습니다 (위층 계단 하면 — 층 높이·계단 슬래브 두께를 확인)")
                else:
                    k = lay.lower_floor + 1
                    soffit = st.floor_level(k + 1) - st.slab_above_t(k)
                    for s in (sa, sb):
                        clear = cfg.lv(s) - st.offset + soffit - zt
                        if clear < spec.headroom - 1e-6:
                            raise ValueError(f"U자 계단 {group}: {st.level_name(lay.lower_floor)} 계단 위 유효 높이 {clear:.3f}m 가 "
                                             f"머리 높이({spec.headroom:g}m)보다 낮습니다 (위 슬래브 하면)")


def _rect(lay):
    return (*lay.s_range, *lay.t_range)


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
                    overlap_area(_rect(a), (op.s_start, op.s_end, op.t_lo, op.t_hi)) > 1e-9:
                raise ValueError(f"U자 계단 {a.name} 이(가) {slab_label(base, floors)} 의 오프닝 {op.name or op.kind.label} 위에 놓입니다")
