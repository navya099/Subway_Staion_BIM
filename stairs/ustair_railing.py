"""U자 계단(특별피난계단) 난간: 두 줄 사이 틈의 가운데 난간 + 계단실 벽 핸드레일 (사용자 지정).

층마다(UStairLayout) 줄(런)마다:
- 코 선(pitch): 디딤판 앞 코를 잇는 선 — A 줄 = 첫 코 ~ 계단참 높이(마지막 디딤판), 계단참 앞에서 수평,
  B 줄 = 계단참 끝 ~ (B 첫 챌판 앞 계단참 높이 칸은 수평) ~ 위층 도착(수평). 핸드레일 윗면 = 코 선 + rail_h.
- 가운데 난간(GUARD_A/B, 틈 쪽 런 옆면 바깥 = 틈 안): 기둥 POST(POST_D 정사각, 간격 ≤ POST_SPACING, 코 선 − POST_DROP ~
  핸드레일 하면), 핸드레일 RAIL·하부 레일 BOTTOM(RAIL_D, 기둥 자리 끊김), 살대 BAR(BAR_D, 빈 간격 ≤ BAR_GAP, 하부 레일 ~ 핸드레일),
  계단참 앞에서 두 줄 핸드레일을 잇는 CROSS(틈 가로)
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
    """난간 부재 1종 (같은 t 범위의 띠 묶음). group: GUARD_A / GUARD_B (가운데 난간) · WALL_A / WALL_B (벽 핸드레일)"""
    code: str
    group: str
    t_range: tuple
    strips: list = field(default_factory=list)
    material: str = MATERIAL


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


def layout_ustair_railing(spec, lines, cf, floor_at=None) -> list:
    """층 한 개 난간 부재 (RailPart 목록). lines = (A 코 선, B 코 선), cf(s0, s1, t) = 곡선 체적 보정,
    floor_at(s) = A 줄 아래 바닥 마감면 높이 (최하층 — 기둥 아래 끝을 그 위로), None = 매달림"""
    if not spec.rail:
        return []
    hw, h = spec.width / 2.0, spec.rail_h
    ta, tb = spec.lane_t("A"), spec.lane_t("B")
    gs = 1.0 if ta < spec.t_center else -1.0              # A 줄에서 틈(계단실 가운데) 쪽
    out = []

    def rng(a, b):
        return (a, b) if a <= b else (b, a)
    for lane, line, tc, sign in (("A", lines[0], ta, gs), ("B", lines[1], tb, -gs)):
        e_gap = tc + sign * hw                             # 틈 쪽 런 옆면
        t_post = rng(e_gap, e_gap + sign * POST_D)
        mid_t = e_gap + sign * POST_D / 2.0
        t_bar = (mid_t - BAR_D / 2.0, mid_t + BAR_D / 2.0)

        def c(t):
            return lambda x, y: cf(x, y, t)
        lo, hi = line.lo, line.hi
        posts = [(p - POST_D / 2.0, p + POST_D / 2.0) for p in _even(lo, hi, POST_D, POST_SPACING)]
        grp = f"GUARD_{lane}"
        post_strips = []
        for a, b in posts:
            bot = line.at((a + b) / 2.0) - POST_DROP
            if lane == "A" and floor_at is not None:
                bot = max(bot, floor_at(a), floor_at(b))
            post_strips += _strips(line, a, b, ("abs", bot), ("rel", h - RAIL_D), c(mid_t))
        out.append(RailPart("POST", grp, t_post, post_strips))
        out.append(RailPart("RAIL", grp, t_post, _strips(line, lo, hi, ("rel", h - RAIL_D), ("rel", h), c(mid_t))))
        bottom, bars = [], []
        for (_, a), (b, _) in zip(posts[:-1], posts[1:]):  # 기둥 사이
            if b - a <= _EPS:
                continue
            bottom += _strips(line, a, b, ("rel", BOTTOM_UP), ("rel", BOTTOM_UP + RAIL_D), c(mid_t))
            m = max(0, math.ceil((b - a - BAR_GAP) / (BAR_D + BAR_GAP) - 1e-9))
            gap = (b - a - m * BAR_D) / (m + 1)
            for i in range(m):
                x = a + gap * (i + 1) + BAR_D * i
                bars += _strips(line, x, x + BAR_D, ("rel", BOTTOM_UP + RAIL_D), ("rel", h - RAIL_D), c(mid_t))
        out.append(RailPart("BOTTOM", grp, t_post, bottom))
        out.append(RailPart("BAR", grp, t_bar, bars))
        if spec.enclose and spec.wall_rail:                # 벽 핸드레일: 바깥 변(계단실 벽 마감 표면) 안쪽
            e_out = tc - sign * hw
            t_rail = rng(e_out + sign * WALL_GAP, e_out + sign * (WALL_GAP + RAIL_D))
            t_brk = rng(e_out, e_out + sign * WALL_GAP)
            wl = f"WALL_{lane}"
            tm = (t_rail[0] + t_rail[1]) / 2.0
            out.append(RailPart("WALL_RAIL", wl, t_rail, _strips(line, lo, hi, ("rel", h - RAIL_D), ("rel", h), c(tm))))
            brk = []
            for p in _even(lo, hi, BRACKET_D, POST_SPACING):
                brk += _strips(line, p - BRACKET_D / 2.0, p + BRACKET_D / 2.0, ("rel", h - RAIL_D - BRACKET_D),
                               ("rel", h - RAIL_D), c(sum(t_brk) / 2.0))
            out.append(RailPart("BRACKET", wl, t_brk, brk))
    # 계단참 앞 꺾임: 두 줄 핸드레일 사이 (틈 가로), A 줄 끝 높이
    a_line = lines[0]
    d = spec.direction
    s_turn = a_line.hi if d > 0 else a_line.lo
    sa, sb = rng(s_turn - d * RAIL_D, s_turn)
    e_a = ta + gs * (hw + POST_D)
    e_b = tb - gs * (hw + POST_D)
    if abs(e_b - e_a) > _EPS:
        z = a_line.at(s_turn) + h
        out.append(RailPart("CROSS", "GUARD_A", rng(e_a, e_b),
                            [StairStrip(sa, sb, z - RAIL_D, z - RAIL_D, z, curve_factor=cf(sa, sb, spec.t_center))]))
    return [p for p in out if p.strips]
