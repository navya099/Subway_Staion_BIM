"""경사갱 배치: 터널 정거장 라이닝 옆면 → 개착 정거장 벽까지 평면 곧은 아치 터널 + 에스컬레이터.

좌표 = 출입구 좌표(EntranceFrame): 원점 = 상대(터널) 정거장 측점 s 의 선형 중심, u = 그 측점의 선형 직각 바깥쪽(side), t(= v) = u 의 왼쪽,
z = 절대 표고. 아래 끝 걷는 면 zl = 터널 층 FL, 위 끝 zu = 개착 정거장 층 FL. u 가 처음 닿는 개착 정거장 외곽 벽(측벽/단부벽, 층 외곽
평면 다각형과 반직선 교차)이 위 끝 — 그 벽에 거의 직각이어야 함(ANGLE_TOL), 그 벽에 내공 폭 × 벽 높이 개구부.
- 에스컬레이터: 통로 계단 구간과 같은 상세 형상(곡선 전이·스텝·난간·뉴얼, entrances 배치), 트러스 하단 끝 = 터널 라이닝 외곽 최대 반폭 +
  바닥 두께 + 하부 여유 (피트가 라이닝 밖), 바닥 = 트러스 하면(양 끝 피트)
- 단면(연직): 바닥 [−a−lt, a+lt] × 바닥 두께, 벽 [a, a+lt] × 바닥 상면 ~ 아치 시작선 S(u), 아치 = 시작선 위 원호(반경 R, 중심 =
  시작선 − √(R² − a²)) 라이닝 고리 볼록 조각 (낮은 아치면 벽 위 어깨 조각) — 시작선 S(u) = 걷는 면 직선(아래 수평 → 경사 → 위 수평) +
  벽 높이 (+ 하부 곡선 전이가 직선보다 높은 만큼) → 아치 조각 = 연직 전단 조각(helper.shear_piece), 경계 단면이 같아 꺾여도 이어짐
- 아래 끝: 부재마다 그 높이 구간의 터널 아치 내공 반폭 최댓값에서 시작 (내공 안으로 튀어나오지 않음 — 인버트·중간 슬래브 날개와
  안 겹침), 터널 라이닝은 경사갱 외곽 폭의 측점 조각마다 그 쪽 높이 zf(바닥 하면) ~ 경사갱 외곽 꼭대기 띠를 뺌 (B.lining_cuts —
  라이닝 내공면 ~ 부재 시작 사이는 빈 공간)
- 위 끝: 모든 부재가 개착 벽 바깥면에서 끝남 (아래층 벽이 더 두꺼우면 바닥은 턱만큼 앞에서), 아치는 벽(개구부 위 인방)에 맞닿음
결과 = 출입구 배치 모양(EntranceLayout + incline 속성) → 출입구 엔진이 3D·횡단·평면·IFC·DAE·웹(ESC 애니메이션)을 그대로.
남은 것: 내부 마감·조명, 터널 쪽 바닥 마감 접합, 계단, 곡선 평면 경사갱.
"""
import math
from types import SimpleNamespace

from inclines.incline_spec import check_incline_spec, incline_names

ARC_STEP = 6.0           # 아치 고리 조각 각 (도)
ANGLE_TOL = 2.0          # 위 끝 벽과 직각 허용 (도)
_EPS = 1e-9


def arch_section(sp) -> SimpleNamespace:
    """아치 시작선 기준 (v, dz) 단면: pieces = 라이닝 고리 볼록 조각 (+ 낮은 아치 어깨), outer_top(v) = 바깥 원호 높이,
    crown_in / crown_out = 안·바깥 꼭대기, ring_v = 바깥 원호 표본 v (라이닝 절단 조각 경계)"""
    a, lt, R = sp.inner_width / 2.0, sp.lining_t, sp.radius
    zc = -math.sqrt(max(R * R - a * a, 0.0))
    th0 = math.atan2(-zc, a)
    n = max(2, int(math.ceil((math.pi - 2.0 * th0) / math.radians(ARC_STEP) - 1e-9)))
    ths = [th0 + (math.pi - 2.0 * th0) * k / n for k in range(n + 1)]
    P = [(R * math.cos(t), zc + R * math.sin(t)) for t in ths]
    Q = [((R + lt) * math.cos(t), zc + (R + lt) * math.sin(t)) for t in ths]
    P[0], P[-1] = (a, 0.0), (-a, 0.0)
    pieces = [(P[i], Q[i], Q[i + 1], P[i + 1]) for i in range(n)]
    if R > a + 1e-9:                                     # 낮은 아치: 벽 위 어깨 (벽 바깥면 ~ 고리 끝 반경선)
        zq = zc + math.sqrt((R + lt) ** 2 - (a + lt) ** 2)
        pieces += [((a, 0.0), (a + lt, 0.0), (a + lt, zq), Q[0]), ((-a, 0.0), Q[-1], (-a - lt, zq), (-a - lt, 0.0))]
    rr = R + lt
    return SimpleNamespace(pieces=pieces, crown_in=zc + R, crown_out=zc + rr, ring_v=[q[0] for q in Q],
                           outer_top=lambda v: zc + math.sqrt(max(rr * rr - v * v, 0.0)))


def _max_chord(B, z0: float, z1: float, n: int = 48) -> float:
    """터널 아치 내공 반폭 최댓값 (높이 z0 ~ z1, FL 기준 — 다각형 꼭짓점 높이 포함)"""
    from tunnels.tunnel_layout import inner_chord, tunnel_section
    zs = {z0 + (z1 - z0) * k / n for k in range(n + 1)} | {p[1] for p in tunnel_section(B).inner if z0 <= p[1] <= z1}
    return max(inner_chord(B, z) for z in zs)


def _outline(A, k: int) -> list:
    """개착 정거장 층 k 외곽 평면 다각형 변 [(p, q, 종류 'START'|'END'|'SIDE', 쪽)] (측점 표본 현, 반시계)"""
    from config.station_transfer import _face
    st = A.station
    s_lo, s_hi = st.s_outer(k)
    a, e = st.s_clear(k)
    ss = A.sample_s(a, e)
    R = [A.to_world(s, -_face(A, k, -1, s)) for s in ss]
    L = [A.to_world(s, _face(A, k, 1, s)) for s in ss]
    Rs = [A.to_world(s_lo, -_face(A, k, -1, a))] + R + [A.to_world(s_hi, -_face(A, k, -1, e))]
    Ls = [A.to_world(s_lo, _face(A, k, 1, a))] + L + [A.to_world(s_hi, _face(A, k, 1, e))]
    out = [(p, q, "SIDE", -1) for p, q in zip(Rs, Rs[1:])]
    out.append((Rs[-1], Ls[-1], "END", 0))
    out += [(q, p, "SIDE", 1) for p, q in zip(Ls, Ls[1:])][::-1]
    out.append((Ls[0], Rs[0], "START", 0))
    return out


def _ray_hit(o, d, edges):
    """반직선 o + u·d 가 처음 닿는 변 (u, 변) 또는 None"""
    best = None
    for e in edges:
        (px, py), (qx, qy) = e[0], e[1]
        ex, ey = qx - px, qy - py
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-12:
            continue
        wx, wy = px - o[0], py - o[1]
        u = (wx * ey - wy * ex) / den
        r = (wx * d[1] - wy * d[0]) / den
        if u > 1e-6 and -1e-9 <= r <= 1.0 + 1e-9 and (best is None or u < best[0]):
            best = (u, e)
    return best


def layout_incline(A, by_name: dict, sp, name: str, what: str) -> tuple:
    """경사갱 1개 → (배치, 상대 정거장, 상대 라이닝 절단 (이름, 쪽, 조각), 위 끝 개구부 ('SIDE'|'END', 튜플))"""
    from entrances.entrance_layout import PL, EntranceFrame, EntranceLayout, EntrancePartLayout, _const, strips_between
    from escalators.escalator_geom import NoseLine, layout_steps, step_range
    from escalators.escalator_layout import escalator_part_strips
    from helper.shear_piece import ShearPiece
    from passages.passage_layout import lower_ledge
    from passages.passage_stair import StairSegmentSpec, entrance_spec
    from tunnels.tunnel_layout import is_tunnel, tunnel_section
    check_incline_spec(sp, what)
    if is_tunnel(A):
        raise ValueError(f"{what}: 경사갱은 위 끝 개착 정거장에 넣으세요 (이 정거장은 터널 단면)")
    tgt = (sp.target or "").strip()
    B = by_name.get(tgt)
    if B is None:
        raise ValueError(f"{what}: 상대 정거장 '{tgt}' 이(가) 없습니다" if tgt else f"{what}: 상대(터널) 정거장을 고르세요")
    if B is A or not is_tunnel(B):
        raise ValueError(f"{what}: 상대 정거장 {tgt} 은(는) 터널 단면 정거장이어야 합니다")
    ast, bst = A.station, B.station
    k, kA = sp.target_floor, sp.floor
    if not isinstance(k, int) or not 1 <= k <= bst.floors:
        raise ValueError(f"{what}: 상대 층 {k} 이(가) 정거장 {tgt} 층수(1 ~ {bst.floors}) 밖입니다")
    if not isinstance(kA, int) or not 1 <= kA <= ast.floors:
        raise ValueError(f"{what}: 층 {kA} 이(가) 층수(1 ~ {ast.floors}) 밖입니다")
    a, lt, ft = sp.inner_width / 2.0, sp.lining_t, sp.floor_t
    ao = a + lt
    sc, side = (float(sp.s) if sp.sta is None else float(sp.sta) - bst.start_station), sp.side
    if sc - ao < -1e-6 or sc + ao > bst.length + 1e-6:
        raise ValueError(f"{what}: 터널 라이닝 개구부 s {sc - ao:.3f} ~ {sc + ao:.3f} 이(가) 정거장 {tgt} 내공 길이(0 ~ {bst.length:g}m) 밖입니다")
    sec = tunnel_section(B)
    E = entrance_spec(StairSegmentSpec(stair=False, escalator=True, escalator_count=sp.escalator_count, esc_angle_deg=sp.esc_angle_deg,
                                       lower_margin=sp.lower_margin, top_margin=sp.top_margin),
                      SimpleNamespace(name=name, inner_width=sp.inner_width, wall_t=lt, finish=""), what)
    if sp.wall_h < E.esc_headroom - 1e-9:
        raise ValueError(f"{what}: 벽 높이({sp.wall_h:g}m)가 에스컬레이터 머리 높이({E.esc_headroom:g}m)보다 낮습니다")

    # ---------- 축·위 끝 (개착 정거장 층 외곽 다각형과 반직선 교차)
    px, py = B.to_world(sc, 0.0)
    qx, qy = B.to_world(sc, float(side))
    ln = math.hypot(qx - px, qy - py)
    ux, uy = (qx - px) / ln, (qy - py) / ln
    frame = EntranceFrame(px, py, ux, uy)
    hit = _ray_hit((px, py), (ux, uy), _outline(A, kA))
    if hit is None:
        raise ValueError(f"{what}: 경사갱 축(정거장 {tgt} s {sc:g} 에서 {'+' if side > 0 else '-'}t 쪽 직각)이 이 정거장 "
                         f"{ast.level_name(kA)} 외곽에 닿지 않습니다")
    L, (p0, q0, kind, sA) = hit
    ex, ey = q0[0] - p0[0], q0[1] - p0[1]
    el = math.hypot(ex, ey)
    cos = abs(ux * ex + uy * ey) / el                    # 벽 방향과 축 — 직각이면 0
    if cos > math.sin(math.radians(ANGLE_TOL)):
        raise ValueError(f"{what}: 경사갱 축이 이 정거장 {'측벽' if kind == 'SIDE' else '단부벽'}과 직각이 아닙니다 "
                         f"(벗어난 각 {math.degrees(math.asin(min(cos, 1.0))):.1f}°, 허용 {ANGLE_TOL:g}°) — 두 정거장 배치나 측점을 조정하세요")
    hx, hy = px + L * ux, py + L * uy
    s_hit, t_hit = A.to_station(hx, hy)
    fl = ast.floor_level(kA)
    a_c, e_c = ast.s_clear(kA)
    if kind == "SIDE":
        if s_hit - a < a_c - 1e-6 or s_hit + a > e_c + 1e-6:
            raise ValueError(f"{what}: 이 정거장 측벽 개구부 s {s_hit - a:.3f} ~ {s_hit + a:.3f} 이(가) {ast.level_name(kA)} 내공 길이"
                             f"({a_c:g} ~ {e_c:g}m) 밖입니다")
        s_ref = s_hit
        ledge = lower_ledge(ast, kA, A, sA, s_hit)
        upper = kA < ast.floors and _face_diff(A, kA, sA, s_hit) > 1e-6
    else:
        if abs(t_hit) + a > ast.width / 2.0 + 1e-6:
            raise ValueError(f"{what}: 이 정거장 단부벽 개구부 t {t_hit - a:.3f} ~ {t_hit + a:.3f} 이(가) 내공 폭(±{ast.width / 2:g}m) 밖입니다")
        s_ref = a_c if kind == "START" else e_c
        ledge = max(0.0, ast.wall_t_at(kA - 1) - ast.wall_t_at(kA)) if kA > 1 else 0.0
        upper = kA < ast.floors and ast.wall_t_at(kA + 1) > ast.wall_t_at(kA) + 1e-6
    zl = B.lv(sc) - bst.offset + bst.floor_level(k)
    zu = A.lv(min(max(s_ref, 0.0), ast.length)) - ast.offset + fl
    if zu - zl < 0.5:
        raise ValueError(f"{what}: 위 끝 바닥({zu:.3f})이 아래 끝 바닥({zl:.3f})보다 0.5m 이상 높아야 합니다")

    # ---------- 에스컬레이터 (통로 계단 구간과 같은 상세 형상)
    tan = math.tan(math.radians(E.esc_angle_deg))
    D = E.esc_truss_depth
    truss_lo = sec.outer_half + ft + sp.lower_margin       # 하부 피트가 터널 라이닝 밖
    u_wp = truss_lo + E.esc_lower_ext
    run_e = (zu - zl) / tan
    u_up = u_wp + run_e
    truss_hi = u_up + E.esc_upper_ext
    if truss_hi + E.top_margin + ledge > L + 1e-6:
        raise ValueError(f"{what}: 경사갱 길이({L:.2f}m — 터널 중심 ~ 이 정거장 벽)가 에스컬레이터에 비해 짧습니다 "
                         f"(필요 {truss_hi + E.top_margin + ledge:.2f}m 이상 — 두 정거장 거리를 늘리거나 경사각을 키우세요)")
    nl = NoseLine(zl, run_e, tan, lambda x: zl, lambda x: zu, E.esc_lower_radius, E.esc_upper_radius)
    nose_bps = [u_wp + x for x in nl.breakpoints()]

    def nose(u):
        return nl(u - u_wp)

    def nose_pl(a0, a1, dz):
        xs = sorted({a0, a1, *(x for x in nose_bps if a0 < x < a1)})
        return [(x0, x1, nose(x0) + dz, nose(x1) + dz) for x0, x1 in zip(xs, xs[1:])]

    def walk(u):                                           # 걷는 면 직선 (아래 수평 → 경사 → 위 수평)
        return min(max(zl + (u - u_wp) * tan, zl), zu)
    us = [truss_lo + (truss_hi - truss_lo) * i / 400.0 for i in range(401)] + nose_bps
    rise = max(0.0, max(nose(u) - walk(u) for u in us))   # 하부 오목 전이가 직선보다 높은 만큼
    H = sp.wall_h + rise                                  # 걷는 면 직선 ~ 아치 시작선
    sec_a = arch_section(sp)
    z0r = bst.floor_level(k)
    top_in = max(p[1] for p in sec.inner)
    if z0r + H + sec_a.crown_out > top_in - 0.05:
        raise ValueError(f"{what}: 경사갱 꼭대기(FL + {H + sec_a.crown_out:.2f}m)가 터널 {bst.level_name(k)} 에서 아치 내공보다 높습니다")
    if k < bst.floors and z0r + H + sec_a.crown_in > bst.floor_level(k + 1) - bst.mid_t + 1e-6:
        raise ValueError(f"{what}: 경사갱 안 꼭대기(FL + {H + sec_a.crown_in:.2f}m)가 터널 위층 중간 슬래브 하면보다 높습니다 "
                         "(벽 높이·내공 폭을 줄이세요)")
    if H > ast.clear_height(kA) + 1e-6:
        raise ValueError(f"{what}: 개구부 높이({H:.2f}m)가 이 정거장 {ast.level_name(kA)} 내공 높이({ast.clear_height(kA):g}m)보다 큽니다")
    if upper and fl + H + sec_a.crown_out > ast.floor_level(kA + 1) + 1e-6:
        raise ValueError(f"{what}: 이 정거장 위층 외벽이 더 바깥이라 경사갱 아치와 겹칩니다")
    # 아래 끝: 부재마다 그 높이 구간의 아치 내공 반폭 최댓값부터
    base_c = B.lv(sc) - bst.offset
    g = max(abs(B.lv(min(max(x, 0.0), bst.length)) - bst.offset - base_c) for x in (sc - ao, sc + ao))   # 경사갱 폭 안 터널 종단 높이차
    u_floor = _max_chord(B, z0r - ft - g, z0r + g)
    u_wall = _max_chord(B, z0r - g, z0r + H + g)
    u_arch = _max_chord(B, z0r + H - g, z0r + H + sec_a.crown_out + g)
    if max(u_floor, u_wall, u_arch) > truss_lo - ft - 1e-6:
        raise ValueError(f"{what}: 하부 여유가 부족합니다")

    e_top = PL([_const(0.0, truss_lo, zl)] + nose_pl(truss_lo, truss_hi, -D) + [_const(truss_hi, L, zu)])
    struct_top = PL([_const(0.0, truss_lo - ft, zl), _const(truss_lo - ft, u_wp, zl - D), (u_wp, u_up, zl - D, zu - D),
                     _const(u_up, truss_hi + ft, zu - D), _const(truss_hi + ft, L, zu)])
    bottom = struct_top.offset(-ft)
    spring = PL([_const(0.0, u_wp, zl + H), (u_wp, u_up, zl + H, zu + H), _const(u_up, L, zu + H)])
    parts = [EntrancePartLayout("FLOOR", "FLOOR", (-ao, ao), strips_between(bottom, e_top, u_floor, L - ledge), ft)]
    parts += [EntrancePartLayout(code, "WALL", (a, ao) if sg > 0 else (-ao, -a), strips_between(e_top, spring, u_wall, L), lt)
              for code, sg in (("WALL_L", 1), ("WALL_R", -1))]
    arch = []
    for s0, s1, z0, z1 in spring.segs:
        b0, b1 = max(s0, u_arch), min(s1, L)
        if b1 - b0 <= 1e-9:
            continue
        za = z0 + (z1 - z0) * (b0 - s0) / (s1 - s0)
        zb = z0 + (z1 - z0) * (b1 - s0) / (s1 - s0)
        arch += [ShearPiece(px, py, ux, uy, b0, b1, za, zb, tuple(q)) for q in sec_a.pieces]
    parts.append(EntrancePartLayout("ROOF_ARCH", "ROOF", (-ao, ao), [], lt, arch))

    escalators = []
    for esp in [E.escalator_spec(j) for j in range(E.n_escalators)]:
        s_lo, s_hi, _ = step_range(esp, nl)
        reach = esp.newel_ext + esp.newel_radius
        if s_lo - reach < -esp.lower_ext - 1e-6 or s_hi + reach > run_e + esp.upper_ext + 1e-6:
            raise ValueError(f"{what}: 에스컬레이터 스텝과 끝 뉴얼이 트러스보다 깁니다")
        eparts, _, _ = escalator_part_strips(esp, nl, zl, run_e, lambda x: u_wp + x, lambda *_: 1.0,
                                             extra_us=nl.breakpoints(), steps_range=(s_lo, s_hi))
        escalators.append(SimpleNamespace(parts=eparts, run=run_e, rise=zu - zl, spec=esp, steps=layout_steps(esp, nl),
                                          nose=nl, u_wp=u_wp, finish_levels=(zl, zu)))
    lay = EntranceLayout(
        name=name, spec=E, passage=name, frame=frame, z_floor=zl, ground=zu, top_level=zu,
        u=dict(wp_lo=u_wp, wp_hi=u_up, truss_lo=truss_lo, truss_hi=truss_hi, cross=truss_lo, stair0=truss_lo, arrive=0.0,
               top=L, end=L, roof_end=L, roof_knee=0.0, floor=u_floor, wall=u_wall, arch=u_arch),
        roof_clear=H, box_parts=parts, haunches=[], stair=None, escalator=escalators[0] if escalators else None,
        escalators=escalators)
    lay.incline = True
    lay.floor = kA
    lay.target = tgt
    lay.attach = kind                                      # 'SIDE' | 'START' | 'END'
    lay.attach_side = sA if kind == "SIDE" else (1 if t_hit >= 0 else -1)
    lay.host_s = s_ref
    lay.wall_h = H
    lay.section = sec_a
    lay.ledge = ledge

    # ---------- 상대 라이닝 절단 (경사갱 외곽 폭의 측점 조각마다 그 쪽 zf ~ 외곽 꼭대기)
    vs = sorted({-ao, ao, *(v for v in sec_a.ring_v if -ao < v < ao)})
    slices = []
    for v0, v1 in zip(vs, vs[1:]):
        if v1 - v0 <= 1e-9:
            continue
        vm = 0.0 if v0 < 0.0 < v1 else min(abs(v0), abs(v1))
        s0, s1 = sorted((sc - side * v0, sc - side * v1))
        bs = [B.lv(x) - bst.offset for x in (s0, s1)]        # 터널 종단구배: 조각 양 끝 기준 높이 중 안전한 쪽 (수평 경사갱)
        slices.append((s0, s1, zl - ft - max(bs), zl + H + sec_a.outer_top(vm) - min(bs)))
    cut = (f"{name}", side, slices)
    if kind == "SIDE":
        opening = ("SIDE", (name, kA, sA, s_hit - a, s_hit + a, fl, fl + H, "INCLINE"))
    else:
        opening = ("END", (name, kA, kind, t_hit - a, t_hit + a, fl, fl + H))
    return lay, B, cut, opening


def _face_diff(A, k: int, side: int, s: float) -> float:
    """위층 벽 바깥면 − 그 층 벽 바깥면"""
    from config.station_transfer import _face
    return _face(A, k + 1, side, s) - _face(A, k, side, s)


def resolve_inclines(stations: list, label):
    """정거장마다 incline_layouts(배치)·위 끝 개구부(induced_wall / induced_end)와 상대 터널 정거장 lining_cuts 를 채움"""
    by_name = {label(c): c for c in stations}
    for c in stations:
        c.incline_layouts, c.lining_cuts, c.induced_end = [], [], []
        c._inclines_ok = True
    for A in stations:
        specs = list(getattr(A, "inclines", []))
        names = incline_names(specs)
        for nm in names:
            if names.count(nm) > 1:
                raise ValueError(f"정거장 {label(A)}: 경사갱 이름이 중복됩니다: {nm}")
        for name, sp in zip(names, specs):
            lay, B, cut, (kind, op) = layout_incline(A, by_name, sp, name, f"정거장 {label(A)} 의 경사갱 {name}")
            lay.host = label(A)
            A.incline_layouts.append(lay)
            B.lining_cuts.append(cut)
            (A.induced_wall if kind == "SIDE" else A.induced_end).append(op)
