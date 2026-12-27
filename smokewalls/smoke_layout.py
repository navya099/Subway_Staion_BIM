"""제연경계벽 배치: 계단(항상)·ESC(설정) 자동 오프닝마다 입구 쪽 가장자리(오르기 시작하는 쪽, 도착 쪽의 반대) 아래층 천장에서
깊이 depth 만큼 내려온 유리벽 — 오프닝 t 폭 전체, 진행방향 두께 frame_d 를 오프닝 가장자리 바깥(아래층 쪽)에 둠.
위 = 그 자리 아래층 실의 천장판 하면 (천장이 없거나 마감을 끄면 위 슬래브 하면). 조각 (s0, s1, t0, t1, z0, z1) 본체 FL 기준

U자 계단(사용자 지정): 계단실 벽(enclose)이 있으면 벽·방화문이 막으므로 없음, 없으면 계단실 오프닝의 열린 변 모두(ring_barrier).
"""
from config.layout_cache import cached_layout
from dataclasses import dataclass, field

from openings.decompose import subtract_rects

FRAME, GLASS = "FRAME", "GLASS"
_EPS = 1e-6


@dataclass
class SmokeBarrierLayout:
    name: str                        # SB_{오프닝 이름}
    opening: str
    floor: int                       # 경계벽이 매달린 층 (계단·ESC 시작 층)
    top: float                       # 윗면 (천장판 하면 또는 슬래브 하면, 본체 FL 기준)
    parts: dict = field(default_factory=dict)        # FRAME / GLASS → [조각] (FRAME 은 위 프레임들 → 같은 수의 아래 프레임들)


def _top(cfg, n: int, rect) -> float:
    """rect 자리 경계벽 윗면: 천장판 하면(없으면 위 슬래브 하면), 겹치는 거더가 있으면 그 하면"""
    from finishes.finish_layout import ceiling_bottom_under
    from girders.girder_layout import girder_rects
    from rooms.room_layout import ceiling_rel
    ceil, slab = ceiling_bottom_under(cfg, n, rect), ceiling_rel(cfg.station, n)
    top = slab if ceil is None else min(slab, ceil)
    for r, gz in girder_rects(cfg, n):
        if _hit(rect, r):
            top = min(top, gz)
    return top


def _hit(a, b) -> bool:
    return min(a[1], b[1]) - max(a[0], b[0]) > _EPS and min(a[3], b[3]) - max(a[2], b[2]) > _EPS


def _cut(rect, holes) -> list:
    hs = [(max(rect[0], h[0]), min(rect[1], h[1]), max(rect[2], h[2]), min(rect[3], h[3])) for h in holes if _hit(rect, h)]
    return [r for r in subtract_rects(rect, hs) if r[1] - r[0] > 1e-4 and r[3] - r[2] > 1e-4] if hs else [rect]


def _in_stairwell(cfg, lay) -> bool:
    """U자 계단이 직접 입력한 계단실(용도 '특별피난계단' 실 — 수직구 콘크리트 내벽 등) 안에 있음"""
    from stairs.ustair_spec import STAIRWELL_USE
    s, t = (lay.s_range[0] + lay.s_range[1]) / 2.0, (lay.t_range[0] + lay.t_range[1]) / 2.0
    return any(r.use == STAIRWELL_USE and r.contains(s, t) for fl in cfg.room_layouts() if fl.floor == lay.lower_floor for r in fl.rooms)


def ring_edges(cfg, sb, n: int, op) -> dict:
    """오프닝 둘레의 열린 변 {변: (프레임 평면, 유리 평면)}. 모서리는 s 방향 변(T0·T1)이 차지.
    벽 마감 표면(원형 층은 라이닝)에 붙어 경계벽이 설 자리가 없는 변은 뺌"""
    from finishes.finish_clear import room_finish_at
    from stairs.ustair_layout import inside_clear
    S0, S1, T0, T1 = op.s_start, op.s_end, op.t_lo, op.t_hi
    f, g = sb.frame_d, sb.glass_t / 2.0
    strips = {"S0": (S0 - f, S0, T0, T1), "S1": (S1, S1 + f, T0, T1), "T0": (S0, S1, T0 - f, T0), "T1": (S0, S1, T1, T1 + f)}

    def is_open(k):
        a, b, c, d = strips[k]
        ft = room_finish_at(cfg, n, (a + b) / 2.0, (c + d) / 2.0)
        w = ft.face if ft is not None and ft.wall_t > _EPS else 0.0
        grown = {"S0": (a - w, b, c, d), "S1": (a, b + w, c, d), "T0": (a, b, c - w, d), "T1": (a, b, c, d + w)}[k]
        return inside_clear(cfg, n, grown)
    on = {k for k in strips if is_open(k)}
    out = {}
    m = f / 2.0
    for k in ("S0", "S1", "T0", "T1"):
        if k not in on:
            continue
        if k[0] == "S":
            c = S0 - m if k == "S0" else S1 + m
            glass = (c - g, c + g, T0 - (m - g if "T0" in on else 0.0), T1 + (m - g if "T1" in on else 0.0))
            out[k] = (strips[k], glass)
        else:
            c = T0 - m if k == "T0" else T1 + m
            lo, hi = "S0" in on, "S1" in on
            _, _, c0, c1 = strips[k]
            out[k] = ((S0 - (f if lo else 0.0), S1 + (f if hi else 0.0), c0, c1),
                      (S0 - (m + g if lo else 0.0), S1 + (m + g if hi else 0.0), c - g, c + g))
    return out


def ring_barrier(cfg, sb, lay, holes):
    """U자 계단 계단실 오프닝 둘레 경계벽 (열린 변이 없으면 None). holes: 칸막이벽·승강로·다른 오프닝 (그 자리는 비움)"""
    n, op = lay.lower_floor, lay.opening
    tops, bots, glass, top_all = [], [], [], None
    for frame, gl in ring_edges(cfg, sb, n, op).values():
        top = _top(cfg, n, frame)
        bot = top - sb.depth
        top_all = top if top_all is None else min(top_all, top)
        for r in _cut(frame, holes):
            tops.append((*r, top - sb.frame_h, top))
            bots.append((*r, bot, bot + sb.frame_h))
        glass += [(*r, bot + sb.frame_h, top - sb.frame_h) for r in _cut(gl, holes)]
    if not tops:
        return None
    return SmokeBarrierLayout(f"SB_{op.name}", op.name, n, top_all, {FRAME: tops + bots, GLASS: glass})


def _ring_holes(cfg, lay) -> list:
    n = lay.lower_floor
    fl = next((x for x in cfg.room_layouts() if x.floor == n), None)
    out = [tuple(p[:4]) for pw in (fl.partitions if fl else []) for p in pw.pieces]
    out += [e.outer_rect() for e in cfg.shaft_layouts() if e.lower_floor <= n <= e.upper_floor]
    out += [(o.s_start, o.s_end, o.t_lo, o.t_hi) for o in cfg.all_openings() if n in o.slabs and o.name != lay.opening.name]
    return out


@cached_layout("smokes")
def layout_smoke_barriers(cfg) -> list:
    sb = getattr(cfg, "smoke_settings", None)
    if sb is None or not sb.enabled:
        return []
    items = [(lay, lay.opening, lay.s_at(0.0)) for lay in cfg.stair_layouts()]
    if sb.escalators:
        items += [(lay, lay.opening, lay.s_at(lay.u_range[0])) for lay in cfg.escalator_layouts()]
    out, seen = [], set()
    for lay, op, start in items:
        if id(op) in seen:                                   # 나란한 에스컬레이터가 함께 쓰는 오프닝은 한 번만
            continue
        seen.add(id(op))
        n = lay.lower_floor
        S0, S1, T0, T1 = op.s_start, op.s_end, op.t_lo, op.t_hi
        # 입구 쪽 가장자리 = 오르기 시작하는 쪽에 가까운 가장자리, 경계벽은 그 바깥(아래층 쪽)
        if abs(start - S0) <= abs(start - S1):
            s0, s1 = S0 - sb.frame_d, S0
        else:
            s0, s1 = S1, S1 + sb.frame_d
        top = _top(cfg, n, (s0, s1, T0, T1))                 # 입구 쪽 거더가 있으면 그 하면에 매닮
        bot = top - sb.depth
        g0, g1 = (s0 + s1) / 2.0 - sb.glass_t / 2.0, (s0 + s1) / 2.0 + sb.glass_t / 2.0
        parts = {FRAME: [(s0, s1, T0, T1, top - sb.frame_h, top), (s0, s1, T0, T1, bot, bot + sb.frame_h)],
                 GLASS: [(g0, g1, T0, T1, bot + sb.frame_h, top - sb.frame_h)]}
        out.append(SmokeBarrierLayout(f"SB_{op.name}", op.name, n, top, parts))
    for lay in cfg.ustair_layouts():
        if not lay.spec.enclose and not _in_stairwell(cfg, lay):   # 계단실 벽이 있으면 벽·방화문이 막음
            ring = ring_barrier(cfg, sb, lay, _ring_holes(cfg, lay))
            if ring is not None:
                out.append(ring)
    return out


def check_smoke_barriers(cfg) -> None:
    sb = getattr(cfg, "smoke_settings", None)
    if sb is None or not sb.enabled:
        return
    sb.check()
    smokes = {x.opening: x for x in layout_smoke_barriers(cfg)}
    from finishes.finish_clear import room_finish_at
    st, pl = cfg.station, cfg.platform
    for lay in cfg.ustair_layouts():                         # 계단실은 넓힐 수 없으므로 경계벽 아래 머리 높이를 검사
        x = smokes.get(lay.opening.name)
        if x is None:
            continue
        sp, n = lay.spec, lay.lower_floor
        ft = room_finish_at(cfg, n, sp.s_start - sp.direction * sb.frame_d / 2.0, sp.t_center)
        floor = (pl.top_level if lay.on_platform else st.floor_level(n)) + (ft.ffl if ft is not None else 0.0)
        clear = min(p[4] for p in x.parts[FRAME]) - floor
        if clear < sp.headroom - 1e-6:
            raise ValueError(f"제연경계벽 {x.name}: {st.level_name(n)} 경계벽 아래 유효 높이 {clear:.3f}m 가 U자 계단 머리 높이"
                             f"({sp.headroom:g}m)보다 낮습니다 — 제연경계벽 깊이를 줄이거나 천장을 높이세요")
