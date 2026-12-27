"""직선 계단의 배치 계산 (단수, 런/계단참 분할, 단면 띠, 자동 오프닝).

설정(StationProjectConfig)의 선형 접점(lv, curvature 등)만 사용하는 순수 계산이라, 검증 단계(config.validate)와
엔진(StairEngine · SlabEngine) 이 같은 결과를 공유한다 (단일 데이터 원천).

진행 좌표 u: 첫 챌판 = 0, 오르는 방향 +.  s = s_start + direction * u.
표고는 절대 표고. 디딤판·계단참 상면은 수평이고, 실제 단높이 = (위층 슬래브와 맞닿는 점의 바닥 표고 − 시작면 표고) / 단수 로
종단구배까지 반영해 모든 단이 같다. 계단은 마지막 챌판 위 위층 바닥 높이 디딤판 1개까지 포함한다 (길이 = run + 단너비).
"""
import math
from dataclasses import dataclass, field

from config.widening import platform_ranges
from helper import prism_member as PM
from finishes.finish_layout import ceiling_bottom_under
from openings.opening_kind import OpeningKind
from openings.opening_spec import OpeningSpec
from stairs.stair_shape import StairStrip
from stairs.stair_type import StairPartKind

TOL = 1e-9
_MAX_ITER = 500


@dataclass
class PartLayout:
    kind: StairPartKind
    strips: list                     # StairStrip, s 오름차순
    n_risers: int = 0
    surfaces: list = field(default_factory=list)   # 걷는 면 [(u0, u1, 상면 표고)] (디딤판 / 계단참)
    t_range: tuple = None                          # 구조 t 범위 (None = 계단 폭 전체, 계단 옆면 마감이 있으면 그만큼 좁음)


@dataclass
class StairLayout:
    name: str
    spec: object                     # StairSpec (입력)
    lower_floor: int
    on_platform: bool
    base_level: float                # 시작면 높이 (바닥 슬래브 상면 기준: FL 또는 승강장 상면)
    n_risers: int
    riser: float
    flight_risers: list              # 런별 챌판 수
    run: float                       # 첫 챌판 ~ 마지막 챌판(위층 바닥으로 오르는 챌판) 수평 거리 (u)
    length: float                    # 계단 평면 길이 = run + 단너비 (위층 바닥 높이 디딤판 끝에서 슬래브와 맞닿음)
    s_range: tuple
    t_range: tuple
    parts: list                      # PartLayout (아래 → 위)
    opening: OpeningSpec
    finish: list = field(default_factory=list)     # 계단 마감 FinishPart (stairs.stair_finish, 마감을 켜고 계단 마감을 쓸 때)
    finish_base: float = None        # 마감을 쓰면 아래층 바닥 마감면 높이 (base_level 기준 FL 상대, 디딤판 높이 기준)
    mid_open: tuple = None           # 지붕 위 출입구 중층 슬래브 개구부 (s0, s1) — 중층으로 오르는 계단만

    @property
    def landings(self) -> int:
        return len(self.flight_risers) - 1

    def s_at(self, u: float) -> float:
        """진행 좌표 u (첫 챌판 = 0) → 정거장 로컬 s"""
        return self.spec.s_start + self.spec.direction * u


def riser_count(height: float, riser_max: float) -> int:
    """단높이 상한을 넘지 않는 최소 단수"""
    return max(1, math.ceil(height / riser_max - 1e-9))


def split_flights(n_risers: int, riser: float, flight_rise_max: float) -> list[int]:
    """n 단을 런 높이 상한 이하가 되는 가장 적은 수의 런으로 고르게 나눔 (앞쪽 런이 1단 많을 수 있음). 런마다 2단 이상"""
    for f in range(1, max(1, n_risers // 2) + 1):
        base, extra = divmod(n_risers, f)
        counts = [base + 1] * extra + [base] * (f - extra)
        if max(counts) * riser <= flight_rise_max + 1e-9:
            return counts
    raise ValueError(f"런 높이 상한({flight_rise_max:g}m)이 단높이({riser:.3f}m)에 비해 너무 작아 계단을 나눌 수 없습니다")


def run_length(counts: list[int], tread: float, landing_len: float) -> float:
    """런별 디딤판(챌판 − 1) 길이 + 중간 계단참 길이"""
    return sum(c - 1 for c in counts) * tread + (len(counts) - 1) * landing_len


def plan_risers(height: float, spec, rise_of_run=None):
    """(단수, 실제 단높이, 런별 단수, 수평 길이). rise_of_run(run) = 그 수평 길이일 때 실제 표고차 (없으면 height 고정).
    단높이가 상한을 넘으면 단수를 하나씩 늘린다"""
    rise_of_run = rise_of_run or (lambda run: height)
    n = riser_count(height, spec.riser_max)
    for _ in range(_MAX_ITER):
        r = height / n
        for _ in range(_MAX_ITER):
            counts = split_flights(n, r, spec.flight_rise_max)
            run = run_length(counts, spec.tread, spec.landing_len)
            r_new = rise_of_run(run) / n
            if abs(r_new - r) < 1e-12:
                break
            r = r_new
        else:
            raise ValueError("계단 단높이 계산이 수렴하지 않습니다 (종단구배를 확인하세요)")
        if r <= 0:
            raise ValueError("계단의 위층 도착 표고가 시작 표고보다 낮습니다 (종단구배를 확인하세요)")
        if r <= spec.riser_max + 1e-9:
            return n, r, counts, run
        n += 1
    raise ValueError("계단 단수를 정할 수 없습니다")


def base_level(cfg, spec, name: str, what: str = "계단") -> tuple[float, bool]:
    """계단·에스컬레이터 시작면 높이 (바닥 슬래브 상면 기준)와 승강장 위 여부 (spec: lower_floor, t_lo, t_hi).
    최하층에서 평면 폭이 승강장 슬래브 안에 완전히 들어가면 승강장 상면에서 시작, 걸치면 오류"""
    st, pl = cfg.station, cfg.platform
    if spec.lower_floor == 1 and pl.exists:
        for t0, t1 in platform_ranges(cfg):
            inside = t0 - 1e-6 <= spec.t_lo and spec.t_hi <= t1 + 1e-6
            overlap = min(t1, spec.t_hi) - max(t0, spec.t_lo) > 1e-6
            if inside:
                return pl.top_level, True
            if overlap:
                raise ValueError(f"{what} {name}: t {spec.t_lo:g} ~ {spec.t_hi:g} 이(가) 승강장 슬래브(t {t0:g} ~ {t1:g})에 "
                                 "걸쳐 있습니다. 승강장 안에 완전히 넣거나 승강장 밖으로 옮기세요")
    return st.floor_level(spec.lower_floor), False


def stair_part_strips(spec, counts: list, r: float, e_base: float, floor_fn, s_at, curve_factor,
                      top_extra: float = 0.0) -> list:
    """계단 런·계단참 띠 (정거장·출입구 공통 핵심 기하). 진행 좌표 u: 첫 챌판 = 0.
    counts: 런별 챌판 수, r: 단높이, e_base: 시작면 표고(첫 챌판 아래), floor_fn(u): 첫 런이 놓이는 바닥 표고(그 아래는 잘라냄),
    s_at(u): 진행 좌표 → 부재 s 좌표, curve_factor(sa, sb, t_center): 띠 체적 보정,
    top_extra: 마지막 바닥 높이 디딤판 뒤로 같은 높이·같은 하면 띠를 더 늘이는 길이 (출입구 상부 평탄부, 정거장은 0).

    구조 상면선(디딤판 안쪽 모서리를 잇는 선 / 계단참 상면)에서 연직으로 band 만큼 아래가 하면이다 (실무 도면 기준:
    경사 슬래브와 계단참 슬래브의 상·하면이 같은 s 에서 꺾임). 런 i 의 안쪽 모서리 선은 (u_i0, e_i0) 를 지나는 기울기 r/g 직선"""
    g, w = spec.tread, spec.waist_t
    slope = r / g
    band = w * math.sqrt(1.0 + slope * slope)          # 구조 띠의 연직 두께 = 허리 두께 / cos(경사각) (계단참도 같은 연직 두께)
    tc = spec.t_center

    def to_strip(ua, ub, zba, zbb, zt):
        sa, sb = s_at(ua), s_at(ub)
        if sa > sb:
            sa, sb, zba, zbb = sb, sa, zbb, zba
        return StairStrip(sa, sb, zba, zbb, zt, curve_factor=curve_factor(sa, sb, tc))

    def strips_over(ua, ub, zt, bottom, kinks=()):
        """[ua, ub] 구간 상면 zt 의 띠. 하면 bottom(u) 이 꺾이는 점(kinks)과 시작면과 만나는 점에서 나눔"""
        cuts = sorted({ua, ub, *(x for x in kinks if ua + TOL < x < ub - TOL)})
        out = []
        for a, b in zip(cuts, cuts[1:]):
            if b - a > TOL:
                out.append(to_strip(a, b, bottom(a), bottom(b), zt))
        return out

    parts, u, j0 = [], 0.0, 0
    for i, c in enumerate(counts):
        u_start, e_start = u, e_base + j0 * r

        def corner(x, u0=u_start, e0=e_start):
            return e0 + (x - u0) * slope

        if i == 0:                                       # 첫 런은 시작면(바닥 또는 승강장 상면) 위에 놓임: 그 아래는 잘라냄
            def floor_gap(x, cn=corner):
                return cn(x) - band - floor_fn(x)

            def bottom(x, cn=corner):
                return max(floor_fn(x), cn(x) - band)
        else:
            floor_gap = None

            def bottom(x, cn=corner):
                return cn(x) - band

        strips, surfaces = [], []
        for m in range(1, c):
            ua, ub = u_start + (m - 1) * g, u_start + m * g
            zt = e_start + m * r
            surfaces.append((ua, ub, zt))
            kinks = []
            if floor_gap is not None:
                fa, fb = floor_gap(ua), floor_gap(ub)
                if fa * fb < 0:                          # 하면이 시작면과 만나는 점에서 꺾임
                    kinks.append(ua + (ub - ua) * fa / (fa - fb))
            strips += strips_over(ua, ub, zt, bottom, kinks)
        u = u_start + (c - 1) * g                        # 이 런의 마지막 챌판 위치
        j0 += c
        top = e_base + j0 * r                            # 다음 걷는 면(계단참 또는 위층 바닥) 높이
        lower = lambda x, cn=corner, tp=top: min(cn(x), tp) - band   # 안쪽 모서리 선이 다음 면 높이에 닿을 때까지 경사, 그 뒤 수평
        knee = u + g                                     # 안쪽 모서리 선이 다음 면 높이에 닿는 점 = 마지막 챌판 + 단너비
        if i < len(counts) - 1:
            parts.append(PartLayout(StairPartKind.FLIGHT, sorted(strips, key=lambda s: s.s0), n_risers=c, surfaces=surfaces))
            land = strips_over(u, u + spec.landing_len, top, lower, [knee])
            parts.append(PartLayout(StairPartKind.LANDING, sorted(land, key=lambda s: s.s0),
                                    surfaces=[(u, u + spec.landing_len, top)]))
            u += spec.landing_len
        else:                                            # 위층 도착: 바닥 높이 디딤판 1개(+ top_extra)까지 계단에 포함
            strips += strips_over(u, knee + top_extra, top, lower, [knee])
            parts.append(PartLayout(StairPartKind.FLIGHT, sorted(strips, key=lambda s: s.s0), n_risers=c, surfaces=surfaces))
    return parts


def _exposed_sides(cfg, spec, fin, k: int, s_lo: float, s_hi: float) -> tuple:
    """계단 옆면 마감 두께 (t0 쪽, t1 쪽). 내공면(벽)에 붙은 쪽은 0 (벽 마감이 덮음)"""
    if fin is None or fin.side_t <= TOL:
        return 0.0, 0.0
    from finishes.finish_clear import wall_surface
    tol = 0.01                                           # 본체 벽 마감 표면에 붙은 쪽은 노출 아님 (이슈 #32)
    lo = fin.side_t if spec.t_lo > -wall_surface(cfg, k, -1, s_lo, s_hi) + tol else 0.0
    hi = fin.side_t if spec.t_hi < wall_surface(cfg, k, +1, s_lo, s_hi) - tol else 0.0
    if spec.width - lo - hi < 0.1:
        raise ValueError(f"계단 옆면 마감 두께({fin.side_t:g})가 계단 폭({spec.width:g})에 비해 너무 큽니다")
    return lo, hi


def layout_stair(cfg, spec, name: str) -> StairLayout:
    """계단 1개의 배치 (spec 의 기본 범위 검사는 stair_check.check_stair_spec 이 먼저 한다).
    마감을 켜고 계단 마감을 쓰면(FinishSettings.stair_finish) 디딤판 높이 = 아래층 ~ 위층 바닥 마감면을 같은 단높이로 나눈 값,
    구조 = 매끈한 경사 슬래브 + 그 위 계단석(stairs.stair_finish). 아니면 예전 일체형 계단"""
    st = cfg.station
    k, d, g = spec.lower_floor, spec.direction, spec.tread
    z_base, on_platform = base_level(cfg, spec, name)
    fs = getattr(cfg, "finish_settings", None)
    fin = fs.stair_finish() if fs is not None else None

    def s_at(u):
        return spec.s_start + d * u

    def elev(u, z_rel):
        return cfg.lv(s_at(u)) - st.offset + z_rel

    ffl_lo = ffl_hi = 0.0
    if fin is not None:
        fin.check()
        from finishes.finish_layout import floor_ffl_at
        ffl_lo = floor_ffl_at(cfg, k, s_at(-0.01), spec.t_center)
    z_fin = z_base + ffl_lo                              # 아래층 바닥 마감면 (마감 없으면 구조 시작면)
    e_base = elev(0.0, z_fin)
    # 위층 도착: 마지막 챌판(u = run) 위 디딤판 1개(u = run ~ run + g)가 위층 바닥(마감면) 높이이고, 그 끝에서 슬래브와 맞닿는다.
    # 맞닿는 점(run + g)의 바닥 높이와 같아지도록 표고차를 그 점에서 잰다. 마감을 쓰면 위층 마감 높이는 도착 지점의 실에서 찾음
    for _ in range(4):
        z_top = st.arrive_level(k + 1) + ffl_hi
        n, r, counts, run = plan_risers(z_top - z_fin, spec, lambda run: elev(run + g, z_top) - e_base)
        if fin is None:
            break
        new = floor_ffl_at(cfg, k + 1, s_at(run + g + 0.01), spec.t_center)
        if abs(new - ffl_hi) < 1e-9:
            break
        ffl_hi = new
    tc = spec.t_center
    t0, t1 = spec.t_lo, spec.t_hi
    finish = []
    if fin is None:
        parts = stair_part_strips(spec, counts, r, e_base, lambda x: elev(x, z_base), s_at,
                                  lambda sa, sb, t: PM.curve_factor(cfg, sa, sb, t))
    else:
        from stairs.stair_finish import finished_stair
        fin.check(r)
        sides = _exposed_sides(cfg, spec, fin, k, *sorted((s_at(0.0), s_at(run + g))))
        parts, finish = finished_stair(spec, fin, counts, r, e_base, lambda x: elev(x, z_base), s_at,
                                       lambda sa, sb, t: PM.curve_factor(cfg, sa, sb, t), sides)
    length = run + g                                     # 첫 챌판 ~ 위층 슬래브와 맞닿는 점

    # 자동 오프닝: 위층 슬래브(번호 k) 하면까지의 유효 높이가 headroom 보다 낮아지는 첫 걷는 면부터 슬래브와 맞닿는 점까지.
    # 아래층(k) 천장 마감이 슬래브 하면보다 낮으면 천장판 하면을 기준으로 (오프닝이 그만큼 길어짐)
    z_slab_bot = st.soffit_level(k)
    foot = (*sorted((s_at(0.0), s_at(length))), t0, t1)
    ceil = ceiling_bottom_under(cfg, k, foot)
    from girders.girder_spec import girder_drop
    z_gird = z_slab_bot - girder_drop(cfg, "stairs")      # 오프닝 둘레 자동 거더 하면 (입구 쪽 거더 아래도 머리 높이)
    z_head = z_gird if ceil is None else min(z_gird, ceil)
    from smokewalls.smoke_spec import head_drop
    z_head -= head_drop(cfg)                             # 입구 천장 제연경계벽 아래에서도 머리 높이 확보
    u_open = run
    for p in parts:
        for ua, ub, zt in p.surfaces:
            if min(elev(ua, z_head), elev(ub, z_head)) - zt < spec.headroom - 1e-9:
                u_open = min(u_open, ua)
    mid_open, u_shut = None, length
    if st.roof_climb(k):                                 # 지붕 위 출입구: 천장 슬래브 개구부는 계단 하면이 그 위로 올라오는 곳까지
        from escalators.escalator_layout import clear_from
        mid_open = tuple(sorted((s_at(u_open), s_at(length))))    # 중층 슬래브 개구부 = 같은 시작 ~ 도착 끝
        u_of = lambda s: d * (s - spec.s_start)
        gap = lambda s, z: z - (cfg.lv(s) - st.offset + st.slab_top(k))
        segs = [((x.s0, x.zb0), (x.s1, x.zb1))[::d] for p in parts for x in p.strips]
        u_shut = clear_from(sorted((u_of(a[0]), u_of(b[0]), gap(*a), gap(*b)) for a, b in segs))
    s_lo, s_hi = sorted((s_at(u_open), s_at(u_shut)))
    from finishes.finish_clear import shaft_opening_t
    o_lo, o_hi, _ = shaft_opening_t(cfg, k, s_lo, s_hi, tc - spec.width / 2.0, tc + spec.width / 2.0)
    o_lo, o_hi = min(o_lo, tc - spec.width / 2.0 - spec.side_clear), max(o_hi, tc + spec.width / 2.0 + spec.side_clear)
    opening = OpeningSpec(kind=OpeningKind.STAIR, s_start=s_lo, length=s_hi - s_lo, t_center=(o_lo + o_hi) / 2.0,
                          width=o_hi - o_lo, slabs=[k], name=name)
    return StairLayout(name=name, spec=spec, lower_floor=k, on_platform=on_platform, base_level=z_base, n_risers=n, riser=r,
                       flight_risers=counts, run=run, length=length, s_range=tuple(sorted((s_at(0.0), s_at(length)))),
                       t_range=(t0, t1), parts=parts, opening=opening, finish=finish,
                       finish_base=z_fin if fin is not None else None, mid_open=mid_open)
