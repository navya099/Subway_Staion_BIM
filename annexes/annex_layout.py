"""부속 박스 배치: 위치 기준 풀기 → 박스 좌표계(곧은 선형) + 작은 정거장 설정(sub) + 개구부.

박스 좌표 = 박스 내공 시작(s = 0)에서 붙는 면을 따라 s, 붙는 면에서 멀어지는 쪽이 +t (붙는 면 = −t 쪽 벽).
sub = StationProjectConfig (직선 선형 HeadingAlignment, 표고 = 박스 최하층 바닥 상면, 승강장·기둥 없음, 층 이름 = 붙는 층부터의 본체 층 이름)
— 벽·슬래브·실·문·마감·천장 기구 엔진을 그대로 돌린다. 박스 벽의 출입 개구부는 sub.extra_wall_openings, 본체 측벽 개구부는
cfg.wall_openings() (종류 'ANNEX', 위치 기준 'wall' 만).
"""
import dataclasses
import math
from types import SimpleNamespace

from annexes.annex_spec import AnnexSpec, annex_names, check_annex
from config.layout_cache import cached_layout

_EPS = 1e-6
KIND = "ANNEX"


def _frame(H, u, wall_t, width, length, shift):
    """붙는 면 위 개구부 중심 H, 박스 s 방향 u → (박스 s = 0 의 선형 원점, 방향각)"""
    ux, uy = u
    lx, ly = -uy, ux                                              # 박스 +t (붙는 면에서 멀어지는 쪽)
    d = wall_t + width / 2.0
    cx, cy = H[0] + lx * d + ux * shift, H[1] + ly * d + uy * shift
    return (cx - ux * length / 2.0, cy - uy * length / 2.0), math.atan2(uy, ux)


def place(cfg, spec: AnnexSpec, name: str) -> SimpleNamespace:
    """위치 기준 → origin(박스 s = 0, t = 0 세계 평면), heading, fl(박스 최하층 바닥 상면 절대 표고), floor(붙는 본체 층),
    open(박스 개구부 s0, s1, 높이), hole(본체 측벽 개구부 (s0, s1, z0, z1) 또는 None), side, s(붙는 측점 — 도면 이름표·종단 쪽)"""
    w = f"부속 박스 {name}"
    st = cfg.station
    if spec.host == "wall":
        from config.widening import outer_at
        n, sd, s = spec.floor, spec.side, spec.s
        if not 1 <= n <= st.floors:
            raise ValueError(f"{w}: 층이 1 ~ {st.floors} 범위가 아닙니다 ({n})")
        half = spec.open_w / 2.0
        if s - half < -_EPS or s + half > st.length + _EPS:
            raise ValueError(f"{w}: 개구부(s {s - half:.2f} ~ {s + half:.2f})가 본체 길이(0 ~ {st.length:g}m)를 벗어납니다")
        outs = [outer_at(cfg, n, sd, v) for v in (s - half, s, s + half)]
        if max(outs) - min(outs) > _EPS:
            raise ValueError(f"{w}: 그 자리 본체 측벽이 곧지 않습니다 (구조물 확폭 사선 전이부·계단) — 위치를 옮기세요")
        z0, z1 = st.floor_level(n) - spec.floor_t, st.floor_level(n) + sum(spec.heights)
        for k in range(1, st.floors + 1):                         # 박스 높이 구간에 걸치는 다른 층 벽이 더 두꺼우면 박스와 겹침
            lo, hi = (-st.floor_t if k == 1 else st.floor_level(k)), st.floor_level(k + 1)
            if k != n and min(hi, z1) - max(lo, z0) > _EPS and outer_at(cfg, k, sd, s) > outs[1] + _EPS:
                raise ValueError(f"{w}: {st.level_name(k)} 외벽이 {st.level_name(n)} 보다 {outer_at(cfg, k, sd, s) - outs[1]:.2f}m 두꺼워 "
                                 f"박스와 겹칩니다 (박스 높이 구간이 그 층에 걸침 — 층 높이·슬래브 두께를 줄이거나 다른 층에)")
        th = cfg.theta_at(s)
        u = (math.cos(th), math.sin(th)) if sd > 0 else (-math.cos(th), -math.sin(th))
        H = cfg.to_world(s, sd * outs[1])
        fl = cfg.lv(s) - st.offset + st.floor_level(n)
        clear = st.clear_height(n)
        if spec.open_h > clear - _EPS or spec.open_h > spec.heights[0] - (spec.mid_t if spec.floors > 1 else spec.roof_t) - _EPS:
            raise ValueError(f"{w}: 개구부 높이({spec.open_h:g}m)가 본체·박스 층 내공 높이보다 큽니다")
        slack = abs(cfg.lv(min(s + half, st.length)) - cfg.lv(max(s - half, 0.0))) / 2.0
        hole = (s - half, s + half, st.floor_level(n), min(st.floor_level(n) + spec.open_h + slack, st.floor_level(n) + clear))
        ow, oh, floor = spec.open_w, spec.open_h, n
    else:
        lays = cfg.passage_layouts()
        cand = [p for p in lays if not spec.host_name or p.name == spec.host_name]
        if not cand or (not spec.host_name and len(lays) > 1):
            raise ValueError(f"{w}: 붙일 출구통로 '{spec.host_name}' 을(를) 찾을 수 없습니다" if spec.host_name
                             else f"{w}: 출구통로가 {'없습니다' if not lays else '여럿이라 이름을 골라야 합니다'}")
        pl = cand[0]
        if pl.spec.close_end:
            raise ValueError(f"{w}: 출구통로 {pl.name} 은(는) 끝 폐합이라 박스를 붙일 수 없습니다")
        if any(e.passage == pl.name for e in getattr(cfg, "entrances", [])):
            raise ValueError(f"{w}: 출구통로 {pl.name} 끝에 출입구가 붙어 있습니다")
        sg = pl.segments[-1]
        if abs(sg.slope) > 1e-9:
            raise ValueError(f"{w}: 출구통로 {pl.name} 의 마지막 구간이 수평이어야 합니다")
        H = (sg.x + sg.ux * sg.length, sg.y + sg.uy * sg.length)
        u = (sg.uy, -sg.ux)                                       # 통로 방향을 오른쪽으로 90° → 박스 +t = 통로 방향
        fl = sg.z
        ow, oh, floor, hole, sd, s = 2.0 * pl.spec.half_in, pl.spec.clear_height, pl.floor, None, None, pl.vertices[0].s
        if oh > spec.heights[0] - (spec.mid_t if spec.floors > 1 else spec.roof_t) + _EPS:
            raise ValueError(f"{w}: 통로 내공 높이({oh:g}m)가 박스 최하층 내공 높이보다 큽니다")
    if floor + spec.floors - 1 > st.floors:
        raise ValueError(f"{w}: 박스 층({spec.floors}개)이 정거장 맨 위층을 넘습니다 (붙는 층 {st.level_name(floor)})")
    c = spec.length / 2.0 - spec.shift                            # 박스 s 의 개구부 중심
    if c - ow / 2.0 < spec.wall_t * 0 - _EPS or c + ow / 2.0 > spec.length + _EPS:
        raise ValueError(f"{w}: 개구부(폭 {ow:g}m)가 박스 내공 길이({spec.length:g}m) 밖으로 나갑니다 (치우침 {spec.shift:g})")
    origin, heading = _frame(H, u, spec.wall_t, spec.width, spec.length, spec.shift)
    return SimpleNamespace(origin=origin, heading=heading, fl=fl, floor=floor, open=(c - ow / 2.0, c + ow / 2.0, oh), hole=hole,
                           side=sd, s=s if spec.host == "wall" else s, host_name=None if spec.host == "wall" else pl.name, H=H, u=u)


def sub_config(cfg, spec: AnnexSpec, name: str, pl):
    """박스 = 작은 정거장 설정 (검사는 하지 않음)"""
    from columns.column_params import ColumnParameters, FloorColumnSpec
    from config.alignment import HeadingAlignment
    from config.master_config import StationProjectConfig
    from config.station_config import StationParameters
    from platforms.platform_params import PlatformParameters
    st = cfg.station
    n = spec.floors
    names = [st.level_name(pl.floor + k) for k in range(n)]
    sst = StationParameters(start_station=0.0, length=spec.length, width=spec.width, offset=0.0, floor_heights=list(spec.heights),
                            wall_ts=[spec.wall_t] * n, floor_t=spec.floor_t, mid_t=spec.mid_t, roof_t=spec.roof_t, level_names=names)
    span = spec.length + 4.0 * spec.wall_t + 10.0
    al = HeadingAlignment(bp_station=-span / 2.0 + spec.length / 2.0, bp_x=0.0, bp_y=0.0, bp_z=pl.fl, heading_deg=math.degrees(pl.heading),
                          length=span)
    k = (al.bp_station)
    al.bp_x, al.bp_y = pl.origin[0] + k * math.cos(pl.heading), pl.origin[1] + k * math.sin(pl.heading)
    rs = dataclasses.replace(cfg.room_settings, default_uses={f: spec.default_use for f in range(1, n + 1)})
    rooms = []
    for r in spec.rooms:                                          # 실 층 = 본체 층 번호 → 박스 층
        k = r.floor - pl.floor + 1
        if not 1 <= k <= n:
            raise ValueError(f"부속 박스 {name}: 실 {r.name or r.use} 의 층({st.level_name(r.floor)})이 박스 층({', '.join(names)}) 밖입니다")
        rooms.append(dataclasses.replace(r, floor=k, floor_to=None if r.floor_to is None else r.floor_to - pl.floor + 1))
    sub = StationProjectConfig(station=sst, platform=PlatformParameters(plat_thick=0.0),
                               column=ColumnParameters(floors={f: FloorColumnSpec(rows=[]) for f in range(1, n + 1)}), align=al,
                               rooms=rooms, room_settings=rs, finish_settings=cfg.finish_settings,
                               extra_wall_openings=[(f"{name}_OPEN", 1, -1, pl.open[0], pl.open[1], 0.0, pl.open[2], KIND)])
    sub.annex_of = name
    sub.annex_holes = {}
    if spec.host == "passage":                                    # 통로 마감이 박스 안까지 들어옴 → 박스 벽 마감은 통로 마감 개구부만 비움
        from passages.passage_finish import ceiling_fit, passage_finish_type
        pls = cfg.passage_layouts()
        pg = next(p for p in pls if p.name == pl.host_name)
        ft = passage_finish_type(cfg, pg.spec)
        if ft is not None:
            u0, u1, h = pl.open
            gap = ft.face - ft.wall_t if ft.wall_t > 0 else 0.0
            top = ft.ffl + ft.ceiling_h if ft.ceiling and ceiling_fit(pg.spec, ft)[0] else h
            holes = [(u0 + gap, u1 - gap, 0.0, top)]
            if ft.has_skirt:
                front = ft.skirt_span(ft.face)[1]
                holes.append((u0 + front, u1 - front, 0.0, ft.ffl + ft.skirt_h))
            sub.annex_holes[f"{name}_OPEN"] = holes
    return sub


@cached_layout("annexes")
def layout_annexes(cfg) -> list:
    """부속 박스마다 SimpleNamespace(name, spec, place, sub)"""
    out = []
    specs = getattr(cfg, "annexes", []) or []
    for i, sp in enumerate(specs, start=1):
        if not isinstance(sp, AnnexSpec):
            raise ValueError(f"부속 박스 {i}: 제원 형식이 올바르지 않습니다 ({sp!r})")
    names = annex_names(specs)
    dup = sorted({x for x in names if names.count(x) > 1})
    if dup:
        raise ValueError(f"부속 박스 이름이 중복됩니다: {', '.join(dup)}")
    for name, sp in zip(names, specs):
        check_annex(sp, name)
        pl = place(cfg, sp, name)
        out.append(SimpleNamespace(name=name, spec=sp, place=pl, sub=sub_config(cfg, sp, name, pl)))
    return out


def wall_openings(cfg) -> list:
    """본체 측벽에 붙는 박스의 측벽 개구부 [(이름, 층, side, s0, s1, z0, z1, 'ANNEX')]"""
    return [(a.name, a.place.floor, a.place.side, *a.place.hole, KIND) for a in layout_annexes(cfg) if a.place.hole is not None]


def box_faces(a) -> list:
    """박스 외곽 (바닥 슬래브 하면 ~ 천장 슬래브 상면, 벽 바깥면) 면 목록 — 겹침 검사"""
    sp, (ox, oy), h = a.spec, a.place.origin, a.place.heading
    c, s = math.cos(h), math.sin(h)
    w = sp.wall_t
    z0, z1 = a.place.fl - sp.floor_t, a.place.fl + sum(sp.heights)
    corner = lambda u, t, z: (ox + u * c - t * s, oy + u * s + t * c, z)
    p = [corner(u, t, z) for z in (z0, z1) for u, t in ((-w, -sp.width / 2 - w), (sp.length + w, -sp.width / 2 - w),
                                                        (sp.length + w, sp.width / 2 + w), (-w, sp.width / 2 + w))]
    return [(p[3], p[2], p[1], p[0]), (p[4], p[5], p[6], p[7]), (p[0], p[1], p[5], p[4]), (p[1], p[2], p[6], p[5]),
            (p[2], p[3], p[7], p[6]), (p[3], p[0], p[4], p[7])]


def check_annex_overlaps(cfg):
    """박스가 본체·통로·출입구·환기구·외부 EV·다른 박스와 입체로 겹치면 오류 (맞닿음 허용). 곡선 본체에 붙는 곧은 박스는 휨만큼 허용"""
    from elevators.ext_ev_overlap import TOL, Convex, _hit, entrance_solids, ev_solids, passage_solids, station_solids
    lays = layout_annexes(cfg)
    if not lays:
        return
    targets = [("정거장 본체", station_solids(cfg))]
    targets += [(f"출구통로 {p.name}", passage_solids(p)) for p in cfg.passage_layouts()]
    targets += [(f"출입구 {e.name}", entrance_solids(e)) for e in cfg.entrance_layouts()]
    targets += [(f"환기구 {v.name}", [Convex("덕트", q.faces()) for q in v.pieces()]) for v in cfg.vent_layouts()]
    targets += [(f"외부 엘리베이터 {x.name}", ev_solids(x)) for x in cfg.ext_ev_layouts()]
    mine = [(a, [Convex("박스", box_faces(a))]) for a in lays]
    for i, (a, solid) in enumerate(mine):
        tol = TOL
        if a.place.hole is not None and not cfg.align.is_straight:       # 곡선 본체 벽 휨 (박스 길이 현)
            k = max(abs(cfg.curvature_at(v)) for v in cfg.sample_s(max(a.spec.s - a.spec.length, 0.0), min(a.spec.s + a.spec.length, cfg.station.length), 1.0))
            tol += k * (a.spec.length / 2.0 + a.spec.wall_t + abs(a.spec.shift) + 5.0) ** 2 / 2.0 + 1e-3   # + 본체 조각(현) 길이
        for what, others in targets + [(f"부속 박스 {b.name}", s) for b, s in mine[:i]]:
            hit = _hit(solid, others, tol if what == "정거장 본체" else TOL)
            if hit:
                raise ValueError(f"부속 박스 {a.name}: {what} ({hit[1]}) 와(과) 겹칩니다")
