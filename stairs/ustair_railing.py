"""U자 계단(특별피난계단) 난간: 두 줄 사이 틈의 가운데 난간 + 계단실 벽 핸드레일 (사용자 지정).

층마다(UStairLayout) 줄(런)마다:
- 코 선(pitch): 디딤판 앞 코를 잇는 선 — A 줄 = 첫 코 ~ 계단참 높이(마지막 디딤판), 계단참 앞에서 수평,
  B 줄 = 계단참 끝 ~ (B 첫 챌판 앞 계단참 높이 칸은 수평) ~ 위층 도착(수평). 핸드레일 윗면 = 코 선 + rail_h.
- 가운데 난간(GUARD_A/B, 틈 쪽 런 옆면 바깥 = 틈 안): 기둥 POST(POST_D 정사각, 간격 ≤ POST_SPACING, 코 선 − POST_DROP ~
  핸드레일 하면), 핸드레일 RAIL·하부 레일 BOTTOM(RAIL_D, 기둥 자리 끊김), 살대 BAR(BAR_D, 빈 간격 ≤ BAR_GAP, 하부 레일 ~ 핸드레일),
  두 줄 핸드레일을 잇는 CROSS(틈 가로)
- 두 줄 잇기(사용자 지정): 층 도착부(아래층 배치의 B 끝 ↔ 위층 배치의 A 시작)와 두 런 단수가 같은 계단참에서는 코 선이 한 단
  어긋나므로 두 줄을 바닥·계단참 쪽으로 한 디딤판 연장(extend_lines) — 높은 쪽은 경사 그대로 내려와 같은 높이에서 만남
- 맨 위층(이을 위층 A 가 없음): A 줄 쪽 오프닝 끝을 첫 챌판 선 바깥 바닥 위의 가로 난간 GUARD_TOP 으로 막음
- 벽 핸드레일(WALL_A/B, 계단실 벽이 있을 때 런 바깥쪽): 벽 마감 표면(= 계단실 변)에서 WALL_GAP 띄운 핸드레일 WALL_RAIL +
  받침 BRACKET (벽 ~ 핸드레일, 간격 ≤ POST_SPACING)
부재 = s 방향 띠(Strip)를 t 범위로 편 각기둥 (계단 마감 부재와 같은 꼴) — 서로 겹치지 않음.
"""
import math
from dataclasses import dataclass, field

from stairs.stair_shape import StairStrip
from stairs.ustair_spec import (BAR_D, BAR_GAP, BOTTOM_UP, BRACKET_D, POST_D, POST_DROP, POST_SPACING, RAIL_D,
                                WALL_GAP)

MATERIAL = "스테인리스"
CODES = {"POST": "난간 기둥", "RAIL": "핸드레일", "BOTTOM": "하부 레일", "BAR": "난간 살대", "CROSS": "핸드레일 꺾임",
         "WALL_RAIL": "벽 핸드레일", "BRACKET": "벽 핸드레일 받침"}
_EPS = 1e-9


@dataclass
class RailPart:
    """난간 부재 1종 (같은 t 범위의 띠 묶음). group: GUARD_A / GUARD_B (가운데 난간) · GUARD_TOP (맨 위층 가로 난간) ·
    WALL_A / WALL_B (벽 핸드레일). tag = 같은 묶음·종류가 여러 개일 때 이름 뒤 번호"""
    code: str
    group: str
    t_range: tuple
    strips: list = field(default_factory=list)
    material: str = MATERIAL
    tag: str = ""
    mid: bool = False                # 층 바닥이 아니라 바퀴 사이 층 계단참(공중) 쪽 난간


class _Line:
    """s 의 조각 선형 함수: 구간 [(s0, s1, z0, z1)] (s 오름차순, 경계에서 값이 뛸 수 있음 — 구간 가운데로 찾음)"""

    def __init__(self, segs):
        self.segs = sorted(segs)
        self.breaks = sorted({x for a, b, _, _ in self.segs for x in (a, b)})

    @property
    def lo(self):
        return self.segs[0][0]

    @property
    def hi(self):
        return self.segs[-1][1]

    def _seg(self, s):
        for a, b, z0, z1 in self.segs:
            if a - _EPS <= s <= b + _EPS:
                return a, b, z0, z1
        raise ValueError(f"난간 코 선 밖 s {s}")

    def at(self, s, mid=None):
        a, b, z0, z1 = self._seg(s if mid is None else mid)
        return z0 if b - a <= _EPS else z0 + (z1 - z0) * (s - a) / (b - a)

    def pieces(self, a, b):
        """[a, b] 를 꺾임점에서 나눈 구간"""
        xs = [a] + [x for x in self.breaks if a + _EPS < x < b - _EPS] + [b]
        return list(zip(xs[:-1], xs[1:]))


def _strips(line, a, b, bot, top, cf):
    """[a, b] 를 꺾임점에서 나눠 하면 = line + bot(또는 고정값), 상면 = line + top 인 띠. bot/top: ('rel', dz) | ('abs', z)"""
    out = []
    for x, y in line.pieces(a, b):
        m = (x + y) / 2.0

        def z(v, s):
            return v[1] if v[0] == "abs" else line.at(s, m) + v[1]
        zb0, zb1, zt0, zt1 = z(bot, x), z(bot, y), z(top, x), z(top, y)
        if y - x > _EPS:
            out.append(StairStrip(x, y, zb0, zb1, zt0, curve_factor=cf(x, y), zt1=zt1))
    return out


def _even(a, b, w, spacing):
    """[a, b] 양 끝(안쪽으로 w/2)과 그 사이를 간격 ≤ spacing 으로 고르게 — 중심 목록"""
    lo, hi = a + w / 2.0, b - w / 2.0
    if hi - lo <= _EPS:
        return [(a + b) / 2.0]
    n = max(1, math.ceil((hi - lo) / spacing - 1e-9))
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def lane_lines(spec, e_base, e_land, upper, r, na, nb):
    """줄마다 코 선 (A, B) — s 구간·높이"""
    g, d, s0 = spec.tread, spec.direction, spec.s_start

    def seg(u0, u1, z0, z1, origin, sign):
        a, b = origin + sign * u0, origin + sign * u1
        return (a, b, z0, z1) if a <= b else (b, a, z1, z0)
    a_line = _Line([seg(0.0, (na - 1) * g, e_base + r, e_land, s0, d),
                    seg((na - 1) * g, na * g, e_land, e_land, s0, d)])
    sb0 = s0 + d * nb * g
    segs = [seg(0.0, (nb - 1) * g, e_land + r, upper, sb0, -d), seg((nb - 1) * g, nb * g, upper, upper, sb0, -d)]
    if na > nb:                                            # B 첫 챌판 앞 계단참 높이 칸 (수평)
        segs.append(seg((nb - na) * g, 0.0, e_land, e_land, sb0, -d))
    return a_line, _Line(segs)


def extend_lines(spec, lines, e_base, e_land, upper, r, na, nb, lowest, top):
    """두 줄 핸드레일이 같은 높이에서 만나도록 한 디딤판씩 늘린 가운데 난간 코 선 (A, B).
    층 도착부: A 는 첫 코에서 경사 그대로 내려가 층 바닥 높이, B 는 위층 바닥 높이 수평. 계단참(단수가 같을 때): A 수평, B 경사"""
    g, d, s0 = spec.tread, spec.direction, spec.s_start

    def seg(u0, u1, z0, z1):                               # u = 첫 챌판 선에서 오르는(A 줄) 방향 거리
        a, b = s0 + d * u0, s0 + d * u1
        return (a, b, z0, z1) if a <= b else (b, a, z1, z0)
    sa, sb = list(lines[0].segs), list(lines[1].segs)
    if not lowest:
        sa.append(seg(-g, 0.0, e_base, e_base + r))
    if not top:
        sb.append(seg(-g, 0.0, upper, upper))
    if na == nb:
        sa.append(seg(na * g, (na + 1) * g, e_land, e_land))
        sb.append(seg(na * g, (na + 1) * g, e_land + r, e_land))
    return _Line(sa), _Line(sb)


def _bars(a, b):
    """기둥 사이 [a, b] 살대 구간 (빈 간격 ≤ BAR_GAP)"""
    m = max(0, math.ceil((b - a - BAR_GAP) / (BAR_D + BAR_GAP) - 1e-9))
    gap = (b - a - m * BAR_D) / (m + 1)
    return [(a + gap * (i + 1) + BAR_D * i, a + gap * (i + 1) + BAR_D * (i + 1)) for i in range(m)]


def _top_guard(spec, upper, cf, floor_at):
    """맨 위층 가로 난간: 첫 챌판 선 바깥(바닥 쪽) POST_D 띠, B 줄 핸드레일 끝 ~ A 줄 바깥 변(계단실 벽 마감 표면)"""
    d, h = spec.direction, spec.rail_h
    hw, ta, tb = spec.width / 2.0, spec.lane_t("A"), spec.lane_t("B")
    t0, t1 = sorted((tb + (hw if ta > tb else -hw), ta + (hw if ta > tb else -hw)))
    s0, s1 = sorted((spec.s_start - d * POST_D, spec.s_start))
    sm = (s0 + s1) / 2.0
    grp, out = "GUARD_TOP", []

    def put(code, a, b, bot, top, tag="", s=(s0, s1)):
        out.append(RailPart(code, grp, (a, b), [StairStrip(*s, bot, bot, top, curve_factor=cf(*s, (a + b) / 2.0))], tag=tag))
    base = max(floor_at(s0), floor_at(s1))
    z_rail = upper + h - RAIL_D
    posts = [(p - POST_D / 2.0, p + POST_D / 2.0) for p in _even(t0, t1, POST_D, POST_SPACING)]
    for i, (a, b) in enumerate(posts, 1):
        put("POST", a, b, base, z_rail, str(i))
    put("RAIL", t0, t1, z_rail, upper + h)
    k = 0
    for i, ((_, a), (b, _)) in enumerate(zip(posts[:-1], posts[1:]), 1):
        put("BOTTOM", a, b, upper + BOTTOM_UP, upper + BOTTOM_UP + RAIL_D, str(i))
        for x, y in _bars(a, b):
            k += 1
            put("BAR", x, y, upper + BOTTOM_UP + RAIL_D, z_rail, str(k), (sm - BAR_D / 2.0, sm + BAR_D / 2.0))
    return out


def layout_ustair_railing(spec, lines, guard, cf, floors, upper, top) -> list:
    """층 한 개 난간 부재 (RailPart 목록). lines = (A 코 선, B 코 선 — 계단 구간, 벽 핸드레일), guard = extend_lines (가운데 난간),
    cf(s0, s1, t) = 곡선 체적 보정, floors = 줄마다 floor_at(s) = 기둥이 서는 면 높이(없으면 −inf 에 가까운 값),
    upper = 위층 바닥 높이, top = 맨 위층 도착이면 True"""
    if not spec.rail:
        return []
    hw, h = spec.width / 2.0, spec.rail_h
    ta, tb = spec.lane_t("A"), spec.lane_t("B")
    gs = 1.0 if ta < spec.t_center else -1.0              # A 줄에서 틈(계단실 가운데) 쪽
    out = []

    def rng(a, b):
        return (a, b) if a <= b else (b, a)
    for lane, core, line, floor_at, tc, sign in (("A", lines[0], guard[0], floors[0], ta, gs),
                                                 ("B", lines[1], guard[1], floors[1], tb, -gs)):
        e_gap = tc + sign * hw                             # 틈 쪽 런 옆면
        t_post = rng(e_gap, e_gap + sign * POST_D)
        mid_t = e_gap + sign * POST_D / 2.0
        t_bar = (mid_t - BAR_D / 2.0, mid_t + BAR_D / 2.0)

        def c(t):
            return lambda x, y: cf(x, y, t)
        lo, hi = core.lo, core.hi
        posts = [(p - POST_D / 2.0, p + POST_D / 2.0) for p in _even(lo, hi, POST_D, POST_SPACING)]
        if line.lo < lo - _EPS:                            # 연장 끝 기둥 (층 바닥·계단참 위)
            posts.insert(0, (line.lo, line.lo + POST_D))
        if line.hi > hi + _EPS:
            posts.append((line.hi - POST_D, line.hi))
        grp = f"GUARD_{lane}"
        post_strips = []
        for a, b in posts:
            m = (a + b) / 2.0
            bot = max(line.at(m) - POST_DROP, floor_at(a, m), floor_at(b, m))
            post_strips += _strips(line, a, b, ("abs", bot), ("rel", h - RAIL_D), c(mid_t))
        out.append(RailPart("POST", grp, t_post, post_strips))
        out.append(RailPart("RAIL", grp, t_post, _strips(line, line.lo, line.hi, ("rel", h - RAIL_D), ("rel", h), c(mid_t))))
        bottom, bars = [], []
        for (_, a), (b, _) in zip(posts[:-1], posts[1:]):  # 기둥 사이
            if b - a <= _EPS:
                continue
            bottom += _strips(line, a, b, ("rel", BOTTOM_UP), ("rel", BOTTOM_UP + RAIL_D), c(mid_t))
            for x, y in _bars(a, b):
                bars += _strips(line, x, y, ("rel", BOTTOM_UP + RAIL_D), ("rel", h - RAIL_D), c(mid_t))
        out.append(RailPart("BOTTOM", grp, t_post, bottom))
        out.append(RailPart("BAR", grp, t_bar, bars))
        if spec.enclose and spec.wall_rail:                # 벽 핸드레일: 바깥 변(계단실 벽 마감 표면) 안쪽
            e_out = tc - sign * hw
            t_rail = rng(e_out + sign * WALL_GAP, e_out + sign * (WALL_GAP + RAIL_D))
            t_brk = rng(e_out, e_out + sign * WALL_GAP)
            wl = f"WALL_{lane}"
            tm = (t_rail[0] + t_rail[1]) / 2.0
            out.append(RailPart("WALL_RAIL", wl, t_rail, _strips(core, lo, hi, ("rel", h - RAIL_D), ("rel", h), c(tm))))
            brk = []
            for p in _even(lo, hi, BRACKET_D, POST_SPACING):
                brk += _strips(core, p - BRACKET_D / 2.0, p + BRACKET_D / 2.0, ("rel", h - RAIL_D - BRACKET_D),
                               ("rel", h - RAIL_D), c(sum(t_brk) / 2.0))
            out.append(RailPart("BRACKET", wl, t_brk, brk))
    # 두 줄 핸드레일 잇기 (틈 가로): 계단참 쪽 = A 줄 끝, 층 도착부 = B 줄 끝 (위층 배치의 A 줄 시작과 같은 자리·높이)
    d = spec.direction
    e_a, e_b = ta + gs * (hw + POST_D), tb - gs * (hw + POST_D)
    if abs(e_b - e_a) > _EPS:
        ends = [("GUARD_A", guard[0], 1)] + ([] if top else [("GUARD_B", guard[1], -1)])
        for grp, line, way in ends:
            s_end = line.hi if d * way > 0 else line.lo
            sa, sb = rng(s_end - d * way * RAIL_D, s_end)
            z = line.at(s_end) + h
            out.append(RailPart("CROSS", grp, rng(e_a, e_b),
                                [StairStrip(sa, sb, z - RAIL_D, z - RAIL_D, z, curve_factor=cf(sa, sb, spec.t_center))]))
    if top:
        out += _top_guard(spec, upper, cf, lambda s: floors[1](s, s - d * 1.0))
    return [p for p in out if p.strips]
