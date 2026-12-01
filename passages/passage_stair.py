"""통로 안 계단 구간 (다중 정거장 4단계 B — 높이차가 큰 환승, 출구통로·환승통로 모두).

사용자 지정: 경로의 한 구간을 '계단 구간'으로 — 폭을 계단 · 칸막이벽 · 에스컬레이터 구역으로 나누고(ESC 는 켜고 끔),
박스는 출입구와 같은 규칙, 구역 폭은 통로 내공 폭에 맞춤(ESC 구역은 입력, 남는 폭 = 계단 폭).

계단 구간 = 꼭짓점 segment → segment + 1 사이 곧은 구간 (두 꼭짓점 높이가 다름). 오르는 쪽으로 구간 좌표 (u, t) 를 잡음
(원점 = 낮은 쪽 꼭짓점, u = 높은 쪽 방향, t = 왼쪽 +) — 출입구 좌표(EntranceFrame)와 같아 출입구 배치·엔진·출력을 그대로 씀:
- 걷는 면: 낮은 쪽 zl(+ 통로 바닥 마감) ~ 높은 쪽 zu(+ 마감). 계단 = 같은 단높이(계단 마감을 켜면 마감면 기준 계단석 분리 구조),
  에스컬레이터 = 정거장과 같은 상세 형상(곡선 전이·스텝·난간·뉴얼)
- 바닥: ESC 구역은 트러스 하면(양 끝 피트), 계단 구역은 하부 피트 끝까지 낮은 바닥 → 트러스 하면과 나란히 → 계단 도착 뒤 높은 바닥.
  하면 = 피트를 담은 구조 상면선을 바닥 두께만큼 직각으로 내린 선
- 천장 하면 = 위쪽 포락선: 낮은 쪽 통로 천장 · 스텝 코 선 + (통로 내공 − 바닥 마감) · 계단 피치선 + 같은 높이 (높은 쪽에서
  높은 쪽 통로 천장과 만남) — 통로 내공 − 바닥 마감 ≥ ESC·계단 머리 높이여야 함
- 측벽 = 바닥 상면 ~ 천장 하면, 칸막이벽 = 계단 구역 바닥 ~ 계단 슬래브 하면. 헌치 없음 (앞뒤 통로 구간의 헌치는 경계에서 끝남)
- 앞뒤 꼭짓점에서 꺾이지 않아야 함 (일직선 꼭짓점을 더 넣음), 첫 구간(본체·부모 접합부)은 계단 구간이 될 수 없음
남은 것: 계단 구간 안 실내 마감(바닥·벽·천장), 천장 기구
"""
import math
from dataclasses import dataclass

STAIR_MIN = 1.2            # 계단 최소 폭 (m)


@dataclass
class StairSegmentSpec:
    """통로 계단 구간 1개.
    segment: 구간 번호 (꼭짓점 segment → segment + 1, 1 부터), stair / escalator: 계단·에스컬레이터를 둘지,
    escalator_side: ESC 쪽 (+1 = 오르는 방향 왼쪽), escalator_zone: ESC 구역 폭 (벽·칸막이 쪽 여유 포함), partition_t: 칸막이벽,
    lower_margin / top_margin: 구간 시작 ~ 트러스 하단 끝 / 계단·ESC 위 끝 ~ 구간 끝 여유, 그 밖 = 출입구와 같은 계단·ESC 제원"""
    segment: int = 2
    stair: bool = True
    escalator: bool = True
    escalator_side: int = 1
    escalator_zone: float = 3.31
    partition_t: float = 0.2
    lower_margin: float = 1.0
    top_margin: float = 1.0
    riser_max: float = 0.18
    tread: float = 0.30
    flight_rise_max: float = 3.0
    landing_len: float = 1.0
    stair_slab_t: float = 0.2
    stair_headroom: float = 2.1
    esc_angle_deg: float = 30.0
    esc_headroom: float = 2.3


def entrance_spec(sp, pspec, name: str):
    """계단 구간 제원 → 출입구 제원 (구역·계단·ESC 규칙 재사용). 내공 폭 = 통로 내공 폭, 남는 폭 = 계단 폭"""
    from entrances.entrance_spec import EntranceSpec
    W = pspec.inner_width
    stair, esc = bool(sp.stair), bool(sp.escalator)
    if not (stair or esc):
        raise ValueError(f"{name}: 계단과 에스컬레이터 중 하나는 있어야 합니다")
    if esc and stair:
        sw = W - sp.partition_t - sp.escalator_zone
        if sw < STAIR_MIN - 1e-9:
            raise ValueError(f"{name}: 통로 내공 폭({W:g}m)이 에스컬레이터 구역({sp.escalator_zone:g}m) + 칸막이벽({sp.partition_t:g}m)"
                             f" + 계단 최소 폭({STAIR_MIN:g}m)보다 좁습니다")
        zone = sp.escalator_zone
    elif esc:
        sw, zone = 0.0, W
    else:
        sw, zone = W, sp.escalator_zone
    if sp.escalator_side not in (1, -1):
        raise ValueError(f"{name}: 에스컬레이터 쪽은 +1(왼쪽) 또는 -1(오른쪽)이어야 합니다")
    for label, v in (("하부 여유", sp.lower_margin), ("상부 여유", sp.top_margin)):
        if v < 0:
            raise ValueError(f"{name}: {label}는 0 이상이어야 합니다 ({v})")
    e = EntranceSpec(passage=pspec.name, stair_width=sw, partition_t=sp.partition_t, escalator_zone=zone, escalator=esc,
                     escalator_side=sp.escalator_side, stair=stair, wall_t=pspec.wall_t, haunch_w=0.0, haunch_h=0.0,
                     lower_margin=sp.lower_margin, top_margin=sp.top_margin, riser_max=sp.riser_max, tread=sp.tread,
                     flight_rise_max=sp.flight_rise_max, landing_len=sp.landing_len, stair_slab_t=sp.stair_slab_t,
                     stair_headroom=sp.stair_headroom, esc_angle_deg=sp.esc_angle_deg, esc_headroom=sp.esc_headroom,
                     name=name, finish=getattr(pspec, "finish", ""))
    if esc and zone < e.esc_truss_width - 1e-9:
        raise ValueError(f"{name}: 에스컬레이터 구역 폭({zone:g}m)이 트러스 외폭({e.esc_truss_width:g}m)보다 좁습니다")
    return e


def layout_stair_segment(cfg, pspec, pname: str, sp, seg, vs, turns) -> object:
    """계단 구간 배치 → 출입구 배치(EntranceLayout) 모양 (segment·stair_segment 속성). seg = PassageSegment, vs = 꼭짓점"""
    from entrances.entrance_layout import (PL, EntranceFrame, EntranceLayout, EntrancePartLayout, _const, envelope,
                                           pitch_points, strips_between)
    from escalators.escalator_geom import NoseLine, layout_steps, step_range
    from escalators.escalator_layout import escalator_part_strips
    from passages.passage_finish import passage_finish_type
    from stairs.stair_layout import plan_risers, stair_part_strips
    i = seg.index
    name = f"{pname}_ST{i + 1}"
    what = f"통로 {pname} 계단 구간 {i + 1}"
    if i == 0:
        raise ValueError(f"{what}: 첫 구간(본체·부모 접합부)은 계단 구간이 될 수 없습니다 — 앞에 짧은 수평 구간을 넣으세요")
    if abs(turns[i]) > 1e-9 or abs(turns[i + 1]) > 1e-9:
        raise ValueError(f"{what}: 계단 구간 앞뒤 꼭짓점({i + 1}, {i + 2})에서 꺾일 수 없습니다 — 일직선 꼭짓점을 더 넣으세요")
    p, q = vs[i], vs[i + 1]
    if abs(q.z - p.z) < 0.5:
        raise ValueError(f"{what}: 두 꼭짓점 높이차({abs(q.z - p.z):.3f}m)가 너무 작습니다 (0.5m 이상, 작으면 경사 통로로)")
    E = entrance_spec(sp, pspec, what)
    L = seg.length
    up = q.z > p.z
    lo, hi = (p, q) if up else (q, p)
    ux, uy = (seg.ux, seg.uy) if up else (-seg.ux, -seg.uy)
    frame = EntranceFrame(lo.x, lo.y, ux, uy)
    zl, zu = lo.z, hi.z
    pft = passage_finish_type(cfg, pspec)
    ffl = pft.ffl if pft is not None else 0.0
    zl_f, zu_f = zl + ffl, zu + ffl                   # 걷는 면 (통로 바닥 마감면)
    H, ft, rt, wt = pspec.inner_height, pspec.floor_t, pspec.roof_t, pspec.wall_t
    head = H - ffl                                     # 걷는 면 ~ 천장 하면 (앞뒤 통로와 같은 내공)
    need = max([E.esc_headroom] * E.escalator + [E.stair_headroom] * E.stair)
    if head < need - 1e-9:
        raise ValueError(f"{what}: 통로 내공 높이({H:g}m) − 바닥 마감({ffl:g}m)이 머리 높이({need:g}m)보다 낮습니다")
    a = pspec.half_in
    zones = E.zones()
    esps = [E.escalator_spec(k) for k in range(E.n_escalators)]
    tan = math.tan(math.radians(E.esc_angle_deg))
    D = E.esc_truss_depth
    truss_lo = E.lower_margin
    u_wp = truss_lo + E.esc_lower_ext
    run_e = (zu_f - zl_f) / tan
    u_up = u_wp + run_e
    truss_hi = u_up + E.esc_upper_ext
    u_cross = u_wp + (D - (zl_f - zl)) / tan
    nl = NoseLine(zl_f, run_e, tan, lambda x: zl_f, lambda x: zu_f, E.esc_lower_radius, E.esc_upper_radius)
    nose_bps = [u_wp + x for x in nl.breakpoints()]

    def nose(u):
        return nl(u - u_wp)

    def nose_pl(a0, a1, dz):
        xs = sorted({a0, a1, *(x for x in nose_bps if a0 < x < a1)})
        return [(x0, x1, nose(x0) + dz, nose(x1) + dz) for x0, x1 in zip(xs, xs[1:])]

    # ---------- 계단 (출입구와 같은 자동 시작점: 하부 피트 끝, 바닥 아래로 가면 앞당김)
    fs = getattr(cfg, "finish_settings", None)
    fin = fs.stair_finish() if (fs is not None and E.stair) else None
    z_st = zl_f if fin is not None else zl
    z_top = zu_f if fin is not None else zu
    if E.stair:
        ssp = E.stair_spec()
        n, r, counts, run_s = plan_risers(z_top - z_st, ssp)
    else:
        ssp, n, r, counts, run_s = None, 0, 0.0, [], 0.0
    if fin is not None:
        fin.check(r)
        sides = (0.0, 0.0) if not E.escalator else ((0.0, fin.side_t) if E.escalator_side > 0 else (fin.side_t, 0.0))

    def s_line(arrive_u):
        """계단 구역 바닥 상면: 낮은 바닥 ~ 피트 끝 → 트러스 하면과 나란히 → (계단 도착 뒤) 높은 바닥"""
        base = [_const(0.0, u_cross, zl), (u_cross, u_up, zl, zu_f - D), _const(u_up, L + 50.0, zu_f - D)]
        segs = []
        for u0, u1, z0, z1 in base:
            b = min(u1, arrive_u)
            if b - u0 > 1e-9:
                segs.append((u0, b, z0, z0 + (z1 - z0) * (b - u0) / (u1 - u0)))
        segs.append(_const(max(arrive_u, 0.0), L, zu))
        return PL(segs)

    def make_stair(u0, floor_pl):
        if fin is None:
            return stair_part_strips(ssp, counts, r, zl, lambda x: floor_pl.at(u0 + x), lambda x: u0 + x, lambda *_: 1.0), []
        from stairs.stair_finish import finished_stair
        return finished_stair(ssp, fin, counts, r, z_st, lambda x: floor_pl.at(u0 + x), lambda x: u0 + x, lambda *_: 1.0, sides)

    def lowest(u0, floor_pl):
        parts_ = make_stair(u0, floor_pl)[0]
        return min([(st.zb0 - floor_pl.at(st.s0, 1), st.s0) for p_ in parts_ for st in p_.strips] +
                   [(st.zb1 - floor_pl.at(st.s1, -1), st.s1) for p_ in parts_ for st in p_.strips])

    if E.stair:
        probe = s_line(L + 50.0)
        u_min = truss_lo
        if lowest(u_cross, probe)[0] >= -1e-6:
            u_s0 = u_cross
        elif lowest(u_min, probe)[0] >= -1e-6:
            ok, bad = u_min, u_cross
            for _ in range(60):
                mid = 0.5 * (ok + bad)
                if lowest(mid, probe)[0] >= -1e-6:
                    ok = mid
                else:
                    bad = mid
            u_s0 = ok
        else:
            raise ValueError(f"{what}: 계단이 박스 바닥 아래로 내려갑니다 — 계단참 길이·단너비를 줄이거나 런 높이 상한을 키우세요")
        arrive = u_s0 + run_s + ssp.tread
    else:
        u_s0, arrive = truss_lo, 0.0
    u_top = max(truss_hi if E.escalator else 0.0, arrive) + E.top_margin
    if u_top > L + 1e-6:
        raise ValueError(f"{what}: 구간 길이({L:.2f}m)가 계단·에스컬레이터에 비해 짧습니다 (필요 {u_top:.2f}m 이상)")

    # ---------- 바닥·천장·벽
    s_top = s_line(arrive) if E.stair else None
    e_top = PL([_const(0.0, truss_lo, zl)] + nose_pl(truss_lo, truss_hi, -D) + [_const(truss_hi, L, zu)]) if E.escalator else None
    struct_top = PL([_const(0.0, max(truss_lo - ft, 0.0), zl), _const(max(truss_lo - ft, 0.0), u_wp, zl_f - D),
                     (u_wp, u_up, zl_f - D, zu_f - D), _const(u_up, min(truss_hi + ft, L), zu_f - D),
                     _const(min(truss_hi + ft, L), L, zu)])
    if not E.escalator:                                # 계단만: 바닥 하면 = 계단 구역 바닥 상면 아래 (피트 없음)
        struct_top = s_top
    bottom = struct_top.offset(-ft)
    stair_parts, stair_finish = make_stair(u_s0, s_top) if E.stair else ([], [])
    surfaces = sorted((u_s0 + ua, u_s0 + ub, zt) for pt in stair_parts for ua, ub, zt in pt.surfaces)
    heads = [(PL([_const(0.0, L, zl + H)]), 0.0, L), (PL([_const(0.0, L, zu + H)]), u_top, L),
             (PL(nose_pl(0.0, L, head)), 0.0, L)]
    if surfaces:
        pitch = pitch_points(surfaces, ssp.tread, r)
        heads.append((PL([(p_[0], q_[0], p_[1] + head, q_[1] + head) for p_, q_ in zip(pitch, pitch[1:])]),
                      pitch[0][0], pitch[-1][0]))
    roof_bot = envelope(heads)
    roof_top = roof_bot.offset(rt)
    gaps = [z - nose(x) for u0, u1, z0, z1 in roof_bot.segs for x, z in ((u0, z0), (u1, z1))]
    c = min(gaps) if gaps else head
    parts = []

    def add(code, kind, t_range, strips, thick):
        if strips:
            parts.append(EntrancePartLayout(code, kind, t_range, strips, thick))

    full = (-(a + wt), a + wt)
    if E.escalator and E.stair:
        sp0, sp1 = zones["partition"]
        boundary = sp1 if E.escalator_side > 0 else sp0
        t_s = (-(a + wt), boundary) if E.escalator_side > 0 else (boundary, a + wt)
        t_e = (boundary, a + wt) if E.escalator_side > 0 else (-(a + wt), boundary)
        add("FLOOR_S", "FLOOR", t_s, strips_between(bottom, s_top, 0.0, L), ft)
        add("FLOOR_E", "FLOOR", t_e, strips_between(bottom, e_top, 0.0, L), ft)
    elif E.escalator:
        add("FLOOR_E", "FLOOR", full, strips_between(bottom, e_top, 0.0, L), ft)
    else:
        add("FLOOR_S", "FLOOR", full, strips_between(bottom, s_top, 0.0, L), ft)
    add("ROOF", "ROOF", full, strips_between(roof_bot, roof_top, 0.0, L), rt)
    for code, side in (("WALL_L", 1), ("WALL_R", -1)):
        on_e = E.escalator and (not E.stair or (side > 0) == (E.escalator_side > 0))
        add(code, "WALL", (a, a + wt) if side > 0 else (-(a + wt), -a),
            strips_between(e_top if on_e else s_top, roof_bot, 0.0, L), wt)
    if E.escalator and E.stair:
        st_bot = PL(sorted((s.s0, s.s1, s.zb0, s.zb1) for pt in stair_parts for s in pt.strips))
        add("PARTITION", "WALL", zones["partition"], strips_between(s_top, st_bot, u_s0, arrive), E.partition_t)

    from types import SimpleNamespace
    stair = SimpleNamespace(parts=stair_parts, n_risers=n, riser=r, flight_risers=counts, run=run_s, start=u_s0,
                            finish=stair_finish, finish_base=z_st if fin is not None else None) if E.stair else None
    escalators = []
    for esp in esps:
        s_lo, s_hi, _ = step_range(esp, nl)
        reach = esp.newel_ext + esp.newel_radius
        if s_lo - reach < -esp.lower_ext - 1e-6 or s_hi + reach > run_e + esp.upper_ext + 1e-6:
            raise ValueError(f"{what}: 에스컬레이터 스텝과 끝 뉴얼이 트러스보다 깁니다")
        eparts, _, _ = escalator_part_strips(esp, nl, zl_f, run_e, lambda x: u_wp + x, lambda *_: 1.0,
                                             extra_us=nl.breakpoints(), steps_range=(s_lo, s_hi))
        escalators.append(SimpleNamespace(parts=eparts, run=run_e, rise=zu_f - zl_f, spec=esp, steps=layout_steps(esp, nl),
                                          nose=nl, u_wp=u_wp, finish_levels=(zl_f, zu_f)))
    lay = EntranceLayout(
        name=name, spec=E, passage=pname, frame=frame, z_floor=zl, ground=zu, top_level=zu_f,
        u=dict(wp_lo=u_wp, wp_hi=u_up, truss_lo=truss_lo, truss_hi=truss_hi, cross=u_cross, stair0=u_s0,
               arrive=arrive, top=u_top, end=L, roof_end=L, roof_knee=0.0),
        roof_clear=c, box_parts=parts, haunches=[], stair=stair, escalator=escalators[0] if escalators else None,
        spec_stair_finish=fin, escalators=escalators)
    lay.segment = i
    lay.stair_segment = True
    lay.reversed = not up                              # 구간 좌표 u 가 통로 진행방향과 반대 (내려가는 계단)
    return lay


def check_stair_specs(pspec, name: str, n_segments: int):
    """계단 구간 입력 형식: 구간 번호 범위·중복"""
    seen = set()
    for sp in getattr(pspec, "stairs", []) or []:
        if not isinstance(sp, StairSegmentSpec):
            raise ValueError(f"통로 {name}: 계단 구간 형식이 올바르지 않습니다 ({sp!r})")
        if not isinstance(sp.segment, int) or not 1 <= sp.segment <= n_segments:
            raise ValueError(f"통로 {name}: 계단 구간 번호 {sp.segment!r} 이(가) 범위(1 ~ {n_segments}) 밖입니다")
        if sp.segment in seen:
            raise ValueError(f"통로 {name}: 계단 구간 {sp.segment} 이(가) 중복됩니다")
        seen.add(sp.segment)


def stair_spec_of(pspec, index: int):
    """구간 번호(0 부터) 의 계단 구간 제원 (없으면 None)"""
    return next((s for s in getattr(pspec, "stairs", []) or [] if s.segment == index + 1), None)

