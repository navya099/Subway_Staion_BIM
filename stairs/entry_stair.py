"""통로 진입 계단: 시작이 층 바닥보다 높은 통로(PassageSpec.start_dz)의 측벽 개구부까지 실 안에서 오르는 곧은 계단 + 계단참 + 계단실
(특별피난계단 지상 구간 — 대합실 바닥 → 개구부 → 통로 → 계단만 있는 출입구).

모두 통로 시작점(첫 꼭짓점)에서 자동, 입력은 EntryStairSpec(passages.passage_spec): 오르는 방향·폭·단 규칙·계단실.
- 평면: 본체 측벽 벽 마감 표면에 붙어 s 방향으로 오름. 도착 = 개구부의 계단 쪽 끝, 거기서 개구부 앞 계단참(landing_len, 폭 = 계단 폭)
- 높이: 첫 챌판 자리 바닥(마감면) ~ 개구부 바닥(통로 바닥 마감면)을 같은 단높이로. 슬래브 개구부 없음 (층 안에서만 오름)
- 계단참은 본체 벽 마감이 차지하는 자리(벽 마감 표면 ~ 구조 벽 면)를 지나 통로 마감 개구부 폭으로 벽까지 이어짐 (그 자리 실 벽 마감은
  passage_finish.room_wall_hole 이 비움)
- 계단실(enclose): 자동 실(RoomSpec.auto = 'EST:통로 이름', 용도 특별피난계단) = 첫 챌판 앞 front_len ~ 계단참 끝 × 계단 폭, 본체 벽 쪽은
  본체 벽, 앞 벽 가운데 방화문. 위 측벽 개구부에는 문 없음
배치는 직선 계단 배치(StairLayout)와 같은 모양이라 계단 엔진이 3D·2D·IFC 를 함께 만든다 (opening = None).
"""
import math
from dataclasses import dataclass

from config.layout_cache import cached_layout
from helper import prism_member as PM
from openings.decompose import overlap_area
from openings.opening_check import slab_label
from passages.passage_spec import EntryStairSpec
from stairs.stair_layout import PartLayout, StairLayout, base_level, plan_risers, stair_part_strips
from stairs.stair_shape import StairStrip
from stairs.stair_spec import StairSpec
from stairs.stair_type import StairPartKind
from stairs.ustair_spec import STAIRWELL_USE

FAMILY = "콘크리트-통로진입계단"
_EPS = 1e-6


@dataclass
class EntryStairLayout(StairLayout):
    """통로 진입 계단 1개 (StairLayout 과 같은 속성 + 통로). s_range = 첫 챌판 ~ 계단참 끝"""
    passage: str = ""
    entry: object = None             # EntryStairSpec
    side: int = 1                    # 붙은 본체 측벽 (+1 = +t)
    landing_end: float = 0.0         # 계단참 끝 s
    soffit_rel: float = 0.0          # 계단참 구조 하면 높이 (본체 FL 기준, 개구부 가운데)
    family: str = FAMILY


def check_entry_spec(spec, name: str, branch: bool = False):
    """입력 검사 (passage_check 가 부름)"""
    es, what = spec.entry_stair, f"출구통로 {name} 진입 계단"
    if not isinstance(es, EntryStairSpec):
        raise ValueError(f"{what}: 형식이 올바르지 않습니다 ({es!r})")
    if branch or not spec.start_dz > 0:
        raise ValueError(f"{what}: 본체 측벽에서 시작 높이(층 바닥 위)를 두고 시작하는 통로에만 쓸 수 있습니다")
    if es.direction not in (1, -1):
        raise ValueError(f"{what}: 오르는 방향은 +1 (종점 방향) 또는 −1 (시점 방향) 이어야 합니다 ({es.direction!r})")
    vals = [("단높이 상한", es.riser_max), ("단너비", es.tread), ("런 높이 상한", es.flight_rise_max), ("슬래브 두께", es.waist_t),
            ("머리 높이", es.headroom)]
    vals += [(lb, v) for lb, v in (("폭", es.width), ("계단참 길이", es.landing_len)) if v is not None]
    if es.enclose:
        vals += [("방화문 폭", es.door_w), ("방화문 높이", es.door_h)]
        if es.front_len is not None:
            vals.append(("계단실 앞 길이", es.front_len))
    for label, v in vals:
        if not (math.isfinite(v) and v > 0):
            raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
    if es.flight_rise_max < 2 * es.riser_max - _EPS:
        raise ValueError(f"{what}: 런 높이 상한은 단높이 상한의 2배 이상이어야 합니다")
    jw = spec.joint_open(spec.start_joint)[0]
    if es.landing_len is not None and es.landing_len < 2 * jw - _EPS:
        raise ValueError(f"{what}: 계단참 길이({es.landing_len:g}m)가 측벽 개구부 폭({2 * jw:g}m)보다 짧습니다")
    if (es.landing_len or 2 * jw) < es.tread - _EPS:
        raise ValueError(f"{what}: 계단참 길이는 단너비 이상이어야 합니다")
    width = es.width if es.width is not None else spec.inner_width
    if es.enclose and width < es.door_w + 0.1:
        raise ValueError(f"{what}: 계단 폭({width:g}m)이 방화문({es.door_w:g}m)에 비해 좁습니다")


def _entry_specs(cfg) -> list:
    from passages.passage_spec import resolve_passage_names
    own = [(n, sp) for n, sp in zip(resolve_passage_names(cfg.passages), cfg.passages)]
    own += [(sp.name, sp) for sp in getattr(cfg, "transfer_passages", [])]
    return [(n, sp) for n, sp in own if getattr(sp, "entry_stair", None) is not None]


def layout_entry_stair(cfg, spec, pname: str) -> EntryStairLayout:
    from config.widening import inner_min
    from finishes.finish_clear import wall_surface
    from finishes.finish_layout import floor_ffl_at
    from passages.passage_finish import opening_finish_range, passage_finish_type
    from passages.passage_layout import resolve_vertices
    st, es, k = cfg.station, spec.entry_stair, spec.floor
    name, d = f"{pname}_계단", es.direction
    vs, side, e0 = resolve_vertices(cfg, spec, pname, "환승통로" if getattr(spec, "transfer", "") else "출구통로")
    sc = vs[0].s
    jw = spec.joint_open(spec.start_joint)[0]
    w = es.width if es.width is not None else spec.inner_width
    ll = es.landing_len if es.landing_len is not None else 2 * jw
    s_arr, s_end = sc - d * jw, sc - d * jw + d * ll        # 마지막 챌판 (개구부의 계단 쪽 끝), 계단참 끝

    fs = getattr(cfg, "finish_settings", None)
    on = fs is not None and fs.enabled
    fin = fs.stair_finish() if fs is not None else None
    own = fs.for_room(STAIRWELL_USE) if on and es.enclose else None      # 계단실 마감 (자동 실을 붙이기 전·후 같은 값)
    pft = passage_finish_type(cfg, spec)
    if fin is not None:
        fin.check()
    z_top = e0 + (pft.ffl if fin is not None and pft is not None else 0.0)      # 계단참 상면 = 통로 바닥 마감면

    def place(run):
        """수평 길이 run 일 때 (첫 챌판 s, t 범위, 벽 마감 표면 |t|, 구조 벽 면 |t|)"""
        s0 = s_arr - d * run
        rng = sorted((s0, s_end))
        inner = inner_min(cfg, k, side, max(0.0, rng[0]), min(st.length, rng[1]))
        if own is not None:
            surf = inner - (own.face if own.wall_t > _EPS else 0.0)
        else:
            surf = wall_surface(cfg, k, side, *rng)
        return s0, sorted((side * surf, side * (surf - w))), surf, inner

    def elev(s, z):
        return cfg.lv(s) - st.offset + z
    run, ffl_lo = 0.0, 0.0
    for _ in range(6):
        s0, (t0, t1), surf, inner = place(run)
        sp = StairSpec(lower_floor=k, s_start=s0, direction=d, t_center=(t0 + t1) / 2.0, width=t1 - t0, riser_max=es.riser_max,
                       tread=es.tread, flight_rise_max=es.flight_rise_max, landing_len=max(w, es.tread), waist_t=es.waist_t,
                       headroom=es.headroom, name=name)
        z_base, on_pf = base_level(cfg, sp, name, "진입 계단")
        if fin is not None:
            ffl_lo = own.ffl if own is not None else floor_ffl_at(cfg, k, s0 - d * 0.01, sp.t_center)
        rise = z_top - elev(s0, z_base + ffl_lo)
        if rise < 2 * _EPS + 0.05:
            raise ValueError(f"출구통로 {pname} 진입 계단: 시작 높이가 계단을 둘 만큼 높지 않습니다 ({rise:.3f}m)")
        n, r, counts, new = plan_risers(rise, sp, lambda x: z_top - elev(s_arr - d * x, z_base + ffl_lo))
        if abs(new - run) < 1e-9:
            break
        run = new
    z_fin = z_base + ffl_lo
    e_base = elev(s0, z_fin)
    s_at = lambda u: s0 + d * u
    cf = lambda sa, sb, t: PM.curve_factor(cfg, sa, sb, t)
    floor_fn = lambda x: elev(s_at(x), z_base)
    extra = ll - es.tread
    if fin is None:
        parts, finish = stair_part_strips(sp, counts, r, e_base, floor_fn, s_at, cf, top_extra=extra), []
    else:
        from stairs.stair_finish import finished_stair
        fin.check(r)
        open_t = 0.0 if es.enclose else fin.side_t          # 옆면 마감: 계단실 벽이 없을 때 실 쪽만
        finish_sides = (open_t, 0.0) if side > 0 else (0.0, open_t)
        parts, finish = finished_stair(sp, fin, counts, r, e_base, floor_fn, s_at, cf, finish_sides, top_extra=extra)
    for p in parts:
        p.t_range = (t0, t1)
    # 마지막 런의 도착 디딤판 뒤(같은 높이) = 개구부 앞 계단참 부재
    last, s_knee = parts[-1], s_at(run + es.tread)
    beyond = [x for x in last.strips if d * ((x.s0 + x.s1) / 2.0 - s_knee) > 0]
    band = es.waist_t * math.sqrt(1.0 + (r / es.tread) ** 2)
    if beyond:
        last.strips = [x for x in last.strips if x not in beyond]
        parts.append(PartLayout(StairPartKind.LANDING, beyond, surfaces=[(run, run + ll, z_top)], t_range=(t0, t1)))
    else:
        last.surfaces = last.surfaces + [(run, run + ll, z_top)]
    # 벽 마감 자리(표면 ~ 구조 벽 면)를 지나는 계단참 연장
    z_st = z_top - (fin.depth if fin is not None else 0.0)
    if inner - surf > _EPS:
        a, b = opening_finish_range(cfg, spec, sc - jw, sc + jw)
        a, b = max(a, min(s_arr, s_end)), min(b, max(s_arr, s_end))
        ta, tb = sorted((side * surf, side * inner))
        parts.append(PartLayout(StairPartKind.LANDING, [StairStrip(a, b, z_st - band, z_st - band, z_st, curve_factor=cf(a, b, (ta + tb) / 2.0))],
                                surfaces=[tuple(sorted((d * (a - s0), d * (b - s0)))) + (z_top,)], t_range=(ta, tb)))
        if fin is not None:
            from stairs.ustair_layout import _flat_finish
            finish = finish + _flat_finish(fin, sp, [(a, b, ta, tb, (0.0, 0.0))], z_st, z_top, cf)
    return EntryStairLayout(name=name, spec=sp, lower_floor=k, on_platform=on_pf, base_level=z_base, n_risers=n, riser=r,
                            flight_risers=counts, run=run, length=run + ll, s_range=tuple(sorted((s0, s_end))), t_range=(t0, t1),
                            parts=parts, opening=None, finish=finish, finish_base=z_fin if fin is not None else None,
                            passage=pname, entry=es, side=side, landing_end=s_end,
                            soffit_rel=z_st - band - (cfg.lv(sc) - st.offset))


@cached_layout("entry_stairs")
def layout_entry_stairs(cfg) -> list:
    """통로마다 진입 계단 배치 (입력 순서)"""
    from passages.passage_check import check_passage_spec
    out = []
    for name, spec in _entry_specs(cfg):
        check_passage_spec(cfg.station, spec, name)
        out.append(layout_entry_stair(cfg, spec, name))
    return out


def entry_rooms(cfg, lays: list) -> list:
    """진입 계단 계단실 = 자동 실 (stairs.ustair_enclosure 와 같은 규칙: 벽 마감 표면이 계단 변에 닿음)"""
    from config.widening import inner_min
    from rooms.room_spec import DoorSpec, RoomSpec
    fs, h = cfg.finish_settings, cfg.room_settings.partition_t / 2.0
    face = 0.0
    if fs.enabled:
        ft = fs.for_room(STAIRWELL_USE)
        face = ft.pface if ft.wall_t > _EPS else 0.0
    out = []
    for lay in lays:
        es = lay.entry
        if not es.enclose:
            continue
        d, k, L = lay.spec.direction, lay.lower_floor, cfg.station.length
        front = es.front_len if es.front_len is not None else lay.spec.width
        front_c = lay.spec.s_start - d * (front + face + h)
        back_c = lay.landing_end + d * (face + h)
        if back_c + d * h < _EPS or back_c + d * h > L - _EPS:             # 끝 벽이 설 자리가 없으면 본체 단부 벽
            back_c = 0.0 if d < 0 else L
        S0, S1 = sorted((front_c, back_c))
        inner = inner_min(cfg, k, lay.side, max(0.0, S0), min(L, S1))
        t_wall = lay.side * inner
        t_open = (lay.t_range[0] - face - h) if lay.side > 0 else (lay.t_range[1] + face + h)
        t0, t1 = sorted((t_wall, t_open))
        out.append(RoomSpec(floor=k, use=STAIRWELL_USE, s0=S0, s1=S1, t0=t0, t1=t1, name=f"{lay.passage}_계단실",
                            doors=[DoorSpec(side="-s" if d > 0 else "+s", center=lay.spec.t_center, width=es.door_w, height=es.door_h,
                                            kind="방화문", swing="in", name=f"{lay.passage}_D1")],
                            auto=f"EST:{lay.passage}"))
    return out


def _rect(lay):
    return (*lay.s_range, *lay.t_range)


def check_entry_layouts(cfg, lays: list, stairs: list, openings: list):
    """내공 안, 머리 높이(위 슬래브 하면 / 천장판), 계단·U자 계단과 겹침, 바닥 슬래브 오프닝 위, 벽 마감 표면"""
    from finishes.finish_clear import check_wall_clearance
    from finishes.finish_layout import ceiling_bottom_under
    from stairs.ustair_layout import inside_clear
    st = cfg.station
    for i, lay in enumerate(lays):
        what, r, k = f"출구통로 {lay.passage} 진입 계단", _rect(lay), lay.lower_floor
        es, d = lay.entry, lay.spec.direction
        front = (es.front_len if es.front_len is not None else lay.spec.width) if es.enclose else 0.0
        full = (min(r[0], r[0] - d * front), max(r[1], r[1] - d * front), r[2], r[3])
        if not inside_clear(cfg, k, full):
            raise ValueError(f"{what}: 계단 범위 s {full[0]:.3f} ~ {full[1]:.3f}, t {r[2]:.3f} ~ {r[3]:.3f} (계단실 앞 포함) 이(가) "
                             f"{st.level_name(k)} 내공을 벗어납니다 — 오르는 방향을 바꾸거나 통로 시작 위치를 옮기세요")
        soffit = st.soffit_level(k)
        ceil = ceiling_bottom_under(cfg, k, r)
        top = soffit if ceil is None else min(soffit, ceil)
        from girders.girder_spec import girder_drop
        top = min(top, soffit - girder_drop(cfg, "stairs"))
        low = min((cfg.lv(lay.s_at(u)) - st.offset + top - zt, u) for p in lay.parts for ua, ub, zt in p.surfaces for u in (ua, ub))
        if low[0] < es.headroom - _EPS:
            raise ValueError(f"{what}: 유효 높이 {low[0]:.3f}m 가 머리 높이({es.headroom:g}m)보다 낮습니다 "
                             + ("(천장판 하면 — 계단실 벽을 켜면 천장이 없어짐)" if ceil is not None and top == ceil else "(위 슬래브 하면)"))
        check_wall_clearance(cfg, "통로 진입 계단", lay.passage, k, lay.s_range, lay.t_range)
        for o in list(stairs) + lays[i + 1:]:
            if o.lower_floor == k and overlap_area(r, _rect(o)) > 1e-9:
                raise ValueError(f"{what}: 계단 {o.name} 과(와) 겹칩니다")
        if not lay.on_platform:
            for op in openings:
                if k - 1 in op.slabs and overlap_area(r, (op.s_start, op.s_end, op.t_lo, op.t_hi)) > 1e-9:
                    raise ValueError(f"{what}: {slab_label(k - 1, st.floors)} 의 오프닝 {op.name or op.kind.label} 위에 놓입니다")
