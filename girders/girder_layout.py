"""보강 거더 배치: 직접 입력 + 계단·에스컬레이터 자동 오프닝 둘레 자동 거더 → GirderLayout (평면 사각형 × FL 기준 높이).

자동 거더 (오프닝 사각형 S0..S1 × T0..T1, 폭 w): ±t 가장자리 = s 방향 보 (S0 − w ~ S1 + w, 모서리 포함), ±s 가장자리 = t 방향 보
(T0 ~ T1, 사이) — 서로 겹치지 않음. 그 층 내공 밖(벽 쪽 가장자리)·다른 오프닝 위·앞서 놓인 거더와 겹치는 보는 만들지 않음.
높이 = 슬래브 하면(ceiling_rel) − 깊이 ~ 슬래브 하면 (각기둥 하면이 종단을 따름).
"""
from dataclasses import dataclass

from config.layout_cache import cached_layout

_EPS = 1e-6


@dataclass
class GirderLayout:
    name: str
    slab: int                    # 매달린 슬래브 번호 = 그 아래 층 번호
    rect: tuple                  # (s0, s1, t0, t1)
    z0: float                    # 하면 (본체 FL 기준)
    z1: float                    # 상면 = 슬래브 하면
    axis: str                    # "s" | "t" (보 길이 방향)
    auto: str = ""               # 자동이면 오프닝 이름

    @property
    def width(self) -> float:
        s0, s1, t0, t1 = self.rect
        return (t1 - t0) if self.axis == "s" else (s1 - s0)

    @property
    def depth(self) -> float:
        return self.z1 - self.z0


def _overlap(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[2], b[2]))


def resolve_girder_names(specs) -> list:
    names = [sp.name.strip() or f"G{i}" for i, sp in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"거더 이름이 중복됩니다: {', '.join(dup)}")
    return names


@cached_layout("girders")
def layout_girders(cfg) -> list:
    from config.widening import clear_contains_rect
    from girders.girder_spec import GirderSpec
    from rooms.room_layout import ceiling_rel
    st = cfg.station
    specs = list(getattr(cfg, "girders", []) or [])
    out = []
    pits = [(lay.pit_floor, lay.pit_box[0][1:5], lay.name) for lay in cfg.escalator_layouts() if lay.pit_box]
    ops = cfg.all_openings() if (specs or getattr(getattr(cfg, "girder_settings", None), "auto", False)) else []
    for name, sp in zip(resolve_girder_names(specs), specs):
        where = f"거더 {name}"
        if not isinstance(sp, GirderSpec):
            raise ValueError(f"{where}: 형식이 올바르지 않습니다 ({sp!r})")
        if not isinstance(sp.slab, int) or isinstance(sp.slab, bool) or not 1 <= sp.slab <= st.floors:
            raise ValueError(f"{where}: 슬래브 번호 {sp.slab!r} 이(가) 범위(1 ~ {st.floors})를 벗어납니다 (바닥 슬래브 아래는 불가)")
        if not (sp.width > 0 and sp.depth > 0):
            raise ValueError(f"{where}: 폭·깊이는 0 보다 커야 합니다 ({sp.width:g} × {sp.depth:g})")
        hw = sp.width / 2.0
        if abs(sp.t1 - sp.t0) < _EPS and abs(sp.s1 - sp.s0) > _EPS:
            axis, rect = "s", (min(sp.s0, sp.s1), max(sp.s0, sp.s1), sp.t0 - hw, sp.t0 + hw)
        elif abs(sp.s1 - sp.s0) < _EPS and abs(sp.t1 - sp.t0) > _EPS:
            axis, rect = "t", (sp.s0 - hw, sp.s0 + hw, min(sp.t0, sp.t1), max(sp.t0, sp.t1))
        else:
            raise ValueError(f"{where}: 축선은 s 방향(두 점 t 같음) 또는 t 방향(두 점 STA 같음)이어야 하고 길이가 0 보다 커야 합니다")
        for n, r, esc in pits:
            if n == sp.slab and _overlap(rect, r) > 1e-9:
                raise ValueError(f"{where}: 에스컬레이터 {esc} 의 매단 피트 박스와 겹칩니다")
        out.append(_place(cfg, name, sp.slab, rect, sp.depth, axis, "", ceiling_rel, clear_contains_rect, ops, strict=True))
    gs = getattr(cfg, "girder_settings", None)
    if gs is not None and gs.auto:
        gs.check()
        items = ([lay.opening for lay in cfg.stair_layouts()] if gs.stairs else []) + \
                ([lay.opening for lay in cfg.escalator_layouts()] if gs.escalators else [])
        from escalators.escalator_share import unique
        w = gs.width
        for op in unique(items):
            k = op.slabs[0]
            S0, S1, T0, T1 = op.s_start, op.s_end, op.t_lo, op.t_hi
            edges = (("N", (S0 - w, S1 + w, T0 - w, T0), "s"), ("P", (S0 - w, S1 + w, T1, T1 + w), "s"),
                     ("S0", (S0 - w, S0, T0, T1), "t"), ("S1", (S1, S1 + w, T0, T1), "t"))
            for code, rect, axis in edges:
                if not clear_contains_rect(cfg, k, rect, _EPS):
                    continue                                 # 벽 쪽 가장자리 (보가 벽 속)
                if any(k in o.slabs and _overlap(rect, (o.s_start, o.s_end, o.t_lo, o.t_hi)) > 1e-9 for o in ops):
                    continue                                 # 다른 오프닝 위
                if any(g.slab == k and _overlap(rect, g.rect) > 1e-9 for g in out):
                    continue                                 # 앞서 놓인 거더
                if any(n == k and _overlap(rect, r) > 1e-9 for n, r, _ in pits):
                    continue                                 # 매단 피트 박스 자리
                out.append(_place(cfg, f"G_{op.name}_{code}", k, rect, gs.depth, axis, op.name, ceiling_rel,
                                  clear_contains_rect, ops))
    return out


def _place(cfg, name, k, rect, depth, axis, auto, ceiling_rel, clear_contains_rect, ops, strict=False):
    st = cfg.station
    z1 = ceiling_rel(st, k)
    z0 = z1 - depth
    if strict:
        if not clear_contains_rect(cfg, k, rect, _EPS):
            raise ValueError(f"거더 {name}: 평면(s {rect[0]:.3f} ~ {rect[1]:.3f}, t {rect[2]:.3f} ~ {rect[3]:.3f}) 이(가) "
                             f"{st.level_name(k)} 내공을 벗어납니다")
        for o in ops:
            if k in o.slabs and _overlap(rect, (o.s_start, o.s_end, o.t_lo, o.t_hi)) > 1e-9:
                raise ValueError(f"거더 {name}: 슬래브 오프닝 {o.name or o.kind.label} 아래에 놓입니다")
    floor = st.floor_level(k)
    if z0 - floor < 2.1 - 1e-9:
        raise ValueError(f"거더 {name}: 거더 하면이 {st.level_name(k)} 바닥에서 {z0 - floor:.3f}m 로 낮습니다 (2.1m 이상)")
    return GirderLayout(name=name, slab=k, rect=tuple(rect), z0=z0, z1=z1, axis=axis, auto=auto)


def girder_rects(cfg, slab: int) -> list:
    """슬래브 아래 거더 [(rect, 하면)] — 천장 마감·제연경계벽이 피함"""
    return [(g.rect, g.z0) for g in layout_girders(cfg) if g.slab == slab]
