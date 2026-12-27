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
  라이닝 내공면 ~ 부재 시작 사이는 빈 공간). 곡선 터널: 시작 u 는 끝면(v = ±외곽 반폭) 모든 점의 실제 터널 t(to_station)가 그
  반폭 이상이 되도록 밀어냄(_start_u — 곡선 중심 쪽이면 모서리가 터널 쪽으로 휨), 절단 조각 측점 = 경사갱 외곽 선 v 가 라이닝(t 범위)을
  지나는 실제 측점(_edge_s, ≈ sc − side·v·R/(R − t)) — 두께 안에서 퍼지는 몇 mm 는 꼭대기가 높은 조각이 덮음(겹침 없음, 대신 mm 틈)
- 위 끝: 모든 부재가 개착 벽 바깥면에서 끝남 (아래층 벽이 더 두꺼우면 바닥은 턱만큼 앞에서), 아치는 벽(개구부 위 인방)에 맞닿음
- 위 끝이 원형 수직구 정거장(shafts/)이면: 경사갱 축이 수직구 중심을 향해야 하고(ANGLE_TOL), 모든 부재가 라이닝 바깥 원 위 두 점
  (v = ±외곽 반폭)을 잇는 현(연직면, 마지막 구간 연귀)에서 끝남 — 그 두 점 각이 수직구 원 다각형 꼭짓점이 되고(현 = 다각형 변),
  그 변의 라이닝 고리 조각은 경사갱 높이(바닥 하면 ~ 외곽 꼭대기, 아치 고리 v 조각마다)를 뺌 (A.shaft_cuts)
- 에스컬레이터 0대(연결통로): 걷는 면 = 아래 수평 → 에스컬레이터 구간(양 끝 여유 안)에서 직선 → 위 수평 (높이차 제한 없음)
결과 = 출입구 배치 모양(EntranceLayout + incline 속성) → 출입구 엔진이 3D·횡단·평면·IFC·DAE·웹(ESC 애니메이션)을 그대로.
남은 것: 터널 쪽 바닥 마감 접합, 계단, 곡선 평면 경사갱(경사갱 자체가 휨).
"""
import math
from types import SimpleNamespace

from inclines.incline_spec import check_incline_spec, incline_names

ARC_STEP = 6.0           # 아치 고리 조각 각 (도)
ANGLE_TOL = 2.0          # 위 끝 벽과 직각 허용 (도)
MAX_TURN = 90.0          # 경로 꺾임각 상한 (도)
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


def _tun(B, W0, d0, side, u: float, v: float) -> tuple[float, float]:
    """경사갱 첫 구간 좌표 (u, v — 왼쪽 +) 점의 터널 (s, 경사갱 쪽 t)"""
    s, t = B.to_station(W0[0] + u * d0[0] - v * d0[1], W0[1] + u * d0[1] + v * d0[0], extend=True)
    return s, side * t


def _start_u(B, W0, d0, side, ao: float, u0: float) -> float:
    """아래 끝 시작 u: 경사갱 끝면(v = ±ao) 모든 점의 터널 t 가 u0(아치 내공 반폭) 이상이 되도록 — 곡선 터널은
    끝면 모서리가 터널 쪽으로 휨 (곡선 중심이 경사갱 쪽). 직선이면 u0 그대로"""
    u = u0
    for _ in range(4):
        tmin = min(_tun(B, W0, d0, side, u, ao * k / 4.0)[1] for k in range(-4, 5))
        if tmin >= u0 - 1e-9:
            break
        u += u0 - tmin + 1e-6
    return u


def _edge_s(B, W0, d0, side, v: float, t0: float, t1: float, n: int = 4) -> tuple[float, float]:
    """경사갱 외곽 선 v 가 터널 t0 ~ t1 을 지나는 동안의 터널 측점 범위 (최소, 최대) — 직선 터널이면 한 값"""
    ss = []
    u = t0
    for k in range(n + 1):
        tt = t0 + (t1 - t0) * k / n
        for _ in range(6):                                # t(u) ≈ u: 몇 번이면 수렴
            s, t = _tun(B, W0, d0, side, u, v)
            if abs(t - tt) < 1e-7:
                break
            u += tt - t
        ss.append(s)
    return min(ss), max(ss)


def _unit(x: float, y: float) -> tuple[float, float]:
    n = math.hypot(x, y)
    return x / n, y / n


def _vertex_world(A, v) -> tuple[float, float]:
    from passages.passage_spec import WORLD
    return (float(v.x), float(v.y)) if v.mode == WORLD else A.to_world(float(v.x), float(v.y))


def _wall_dir(A, k: int, q, what: str) -> tuple[float, float]:
    """경로 마지막 꼭짓점 q 에서 이 정거장 층 k 벽으로 직각인 방향 (측벽: 선형 중심 쪽, 시점·종점 밖: 선형 접선)"""
    from config.station_transfer import _face
    st = A.station
    try:
        s, t = A.to_station(*q, extend=True)
    except ValueError:
        raise ValueError(f"{what}: 경로 마지막 꼭짓점에서 이 정거장 선형에 수선의 발을 내릴 수 없습니다") from None
    a, e = st.s_clear(k)
    s_lo, s_hi = st.s_outer(k)
    if a <= s <= e:
        if abs(t) < _face(A, k, 1 if t >= 0 else -1, s) + 1e-6:
            raise ValueError(f"{what}: 경로 마지막 꼭짓점이 이 정거장 {st.level_name(k)} 외곽 안입니다")
        c = A.to_world(s, 0.0)
        return _unit(c[0] - q[0], c[1] - q[1])
    if s_lo - 1e-6 < s < s_hi + 1e-6:
        raise ValueError(f"{what}: 경로 마지막 꼭짓점이 이 정거장 {st.level_name(k)} 단부벽 안입니다")
    p0, p1 = A.to_world(s, t), A.to_world(s + (1.0 if s < a else -1.0), t)
    return _unit(p1[0] - p0[0], p1[1] - p0[1])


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


def _shaft_dir(A, q, what: str) -> tuple[float, float]:
    """경로 마지막 꼭짓점 q 에서 수직구 중심 방향 (q 가 수직구 라이닝 바깥이어야 함)"""
    from shafts.shaft_layout import radii
    cx, cy = A.to_world(A.station.length / 2.0, 0.0)
    if math.hypot(cx - q[0], cy - q[1]) < radii(A)[1] + 1e-6:
        raise ValueError(f"{what}: 경로 마지막 꼭짓점이 이 정거장(수직구) 라이닝 안입니다")
    return _unit(cx - q[0], cy - q[1])


def _shaft_hit(A, o, d, ao: float, what: str) -> tuple:
    """반직선 o + u·d (경사갱 축) 이 수직구 라이닝 바깥 원에 닿는 현: (가운데 u, 연귀 k — 끝 u = 가운데 + k·v,
    v = −ao 점 각, v = +ao 점 각) — 축이 중심을 향하지 않으면 (ANGLE_TOL) 오류"""
    from shafts.shaft_layout import radii, world_angle
    ri, ro = radii(A)
    if ao >= ri - 1e-6:
        raise ValueError(f"{what}: 경사갱 외곽 폭({2 * ao:g}m)이 수직구 내경({2 * ri:g}m)보다 큽니다")
    cx, cy = A.to_world(A.station.length / 2.0, 0.0)
    nx, ny = -d[1], d[0]
    off = (cx - o[0]) * nx + (cy - o[1]) * ny                # 축에서 중심까지 (왼쪽 +)
    if abs(off) > ro * math.sin(math.radians(ANGLE_TOL)) + 1e-9 or (cx - o[0]) * d[0] + (cy - o[1]) * d[1] <= 0:
        raise ValueError(f"{what}: 경사갱 축이 수직구 중심을 향하지 않습니다 (축에서 중심까지 {off:.2f}m) — 꼭짓점·측점을 조정하세요")
    ue, ang = {}, {}
    for v in (-ao, ao):
        qx, qy = o[0] + v * nx - cx, o[1] + v * ny - cy
        b = qx * d[0] + qy * d[1]
        disc = b * b - (qx * qx + qy * qy - ro * ro)
        u = -b - math.sqrt(max(disc, 0.0))
        if u <= 1e-6:
            raise ValueError(f"{what}: 경사갱 시작이 수직구 라이닝 안입니다")
        ue[v] = u
        ang[v] = world_angle(A, o[0] + u * d[0] + v * nx, o[1] + u * d[1] + v * ny)
    return (ue[ao] + ue[-ao]) / 2.0, (ue[ao] - ue[-ao]) / (2.0 * ao), ang[-ao], ang[ao]


def layout_incline(A, by_name: dict, sp, name: str, what: str, owner=None) -> tuple:
    """경사갱 1개 → (배치, 상대 정거장, 상대 라이닝 절단 (이름, 쪽, 조각), 위 끝 개구부 ('SIDE'|'END', 튜플)).
    owner = 입력한 정거장 (경로 방식 선형 상대 꼭짓점의 좌표 — 비우면 A)"""
    from entrances.entrance_layout import PL, EntranceFrame, EntranceLayout, EntrancePartLayout, _const, strips_between
    from escalators.escalator_geom import NoseLine, layout_steps, step_range
    from escalators.escalator_layout import escalator_part_strips
    from helper.shear_piece import ShearPiece
    from passages.passage_layout import lower_ledge
    from passages.passage_stair import StairSegmentSpec, entrance_spec
    from shafts.shaft_layout import is_shaft, z_switch
    from tunnels.tunnel_layout import inner_chord, is_tunnel, tunnel_section
    check_incline_spec(sp, what)
    shaft = is_shaft(A)                                    # 위 끝 = 원형 수직구 (shafts/)
    n_esc = sp.escalator_count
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
    sec = tunnel_section(B)
    pts = [_vertex_world(owner or A, v) for v in sp.path]   # 경로 방식 꺾임점 (세계 평면, 입력한 정거장 좌표)
    if pts:
        try:
            sc, tb = B.to_station(*pts[0], extend=True)
        except ValueError:
            raise ValueError(f"{what}: 경로 첫 꼭짓점에서 정거장 {tgt} 선형에 수선의 발을 내릴 수 없습니다") from None
        side = 1 if tb >= 0 else -1
        if abs(tb) < sec.outer_half + 1e-6:
            raise ValueError(f"{what}: 경로 첫 꼭짓점이 정거장 {tgt} 터널 라이닝 안입니다 (선형에서 {abs(tb):.2f}m, 라이닝 바깥 반폭 "
                             f"{sec.outer_half:.2f}m)")
    else:
        sc, side = (float(sp.s) if sp.sta is None else float(sp.sta) - bst.start_station), sp.side
    if sc - ao < -1e-6 or sc + ao > bst.length + 1e-6:
        raise ValueError(f"{what}: 터널 라이닝 개구부 s {sc - ao:.3f} ~ {sc + ao:.3f} 이(가) 정거장 {tgt} 내공 길이(0 ~ {bst.length:g}m) 밖입니다")
    E = entrance_spec(StairSegmentSpec(stair=False, escalator=True, escalator_count=max(1, n_esc), esc_angle_deg=sp.esc_angle_deg,
                                       lower_margin=sp.lower_margin, top_margin=sp.top_margin),
                      SimpleNamespace(name=name, inner_width=sp.inner_width, wall_t=lt, finish=""), what)
    if not n_esc:                                          # 에스컬레이터 없는 연결통로
        import dataclasses
        E = dataclasses.replace(E, escalator=False, escalator_count=0)
    if n_esc and sp.wall_h < E.esc_headroom - 1e-9:
        raise ValueError(f"{what}: 벽 높이({sp.wall_h:g}m)가 에스컬레이터 머리 높이({E.esc_headroom:g}m)보다 낮습니다")
    from inclines.incline_finish import ceiling_drop, incline_finish_type
    fty = None if shaft else incline_finish_type(A, sp, what)   # 실내 마감 (마감 끔 = None, 수직구 쪽은 아직 없음)
    ffl = fty.ffl if fty is not None else 0.0                # 걷는 면 = 구조 바닥 + 바닥 마감 높이 (에스컬레이터도 마감면 기준)
    drop = ceiling_drop(fty)                               # 아치 시작선 ~ 천장판 하면
    if n_esc and sp.wall_h - drop < E.esc_headroom - 1e-9:
        raise ValueError(f"{what}: 벽 높이({sp.wall_h:g}m) − 천장판·천장틀({drop:.3f}m)이 에스컬레이터 머리 높이({E.esc_headroom:g}m)보다 "
                         "낮습니다 — 벽 높이를 키우세요")

    # ---------- 경로 (꼭짓점 W0 = 터널 선형 위, 꺾임점, 위 끝 = 이 정거장 층 외곽 다각형과 반직선 교차)
    W0 = B.to_world(sc, 0.0)
    if pts:
        d0 = _unit(pts[0][0] - W0[0], pts[0][1] - W0[1])
        d_last = _shaft_dir(A, pts[-1], what) if shaft else _wall_dir(A, kA, pts[-1], what)
    else:
        q = B.to_world(sc, float(side))
        d0 = d_last = _unit(q[0] - W0[0], q[1] - W0[1])
    verts = [W0] + pts
    dirs = [d0] + [_unit(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:])] + ([d_last] if pts else [])
    for i, (p, q) in enumerate(zip(verts, verts[1:]), start=1):
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-3:
            raise ValueError(f"{what}: 경로 꼭짓점 {i - 1 if i > 1 else 1} 과(와) {i} 이(가) 같은 위치입니다")
    px, py = verts[-1]
    ux, uy = dirs[-1]
    k_end = 0.0
    if shaft:                                              # 수직구: 라이닝 바깥 원의 현에서 끝 (현 = 원 다각형 변)
        L_last, k_end, ph0, ph1 = _shaft_hit(A, (px, py), (ux, uy), ao, what)
        hit = (L_last, (None, None, "SHAFT", 0))
    else:
        hit = _ray_hit((px, py), (ux, uy), _outline(A, kA))
    if hit is None:
        raise ValueError(f"{what}: 경사갱 축(" + ("경로 마지막 꼭짓점에서 이 정거장 쪽 직각" if pts else
                         f"정거장 {tgt} s {sc:g} 에서 {'+' if side > 0 else '-'}t 쪽 직각") + f")이 이 정거장 {ast.level_name(kA)} 외곽에 닿지 않습니다")
    L_last, (p0, q0, kind, sA) = hit
    if shaft:
        cos = 0.0
    else:
        ex, ey = q0[0] - p0[0], q0[1] - p0[1]
        el = math.hypot(ex, ey)
        cos = abs(ux * ex + uy * ey) / el                # 벽 방향과 축 — 직각이면 0
    if cos > math.sin(math.radians(ANGLE_TOL)):
        raise ValueError(f"{what}: 경사갱 축이 이 정거장 {'측벽' if kind == 'SIDE' else '단부벽'}과 직각이 아닙니다 "
                         f"(벗어난 각 {math.degrees(math.asin(min(cos, 1.0))):.1f}°, 허용 {ANGLE_TOL:g}°) — 두 정거장 배치나 측점을 조정하세요")
    hx, hy = px + L_last * ux, py + L_last * uy
    lens = [math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(verts, verts[1:])] + [L_last]
    U = [sum(lens[:i]) for i in range(len(lens) + 1)]     # 펼친 거리: 꼭짓점 i 위치 (U[-1] = 전체 길이)
    L = U[-1]
    kk = [0.0]                                             # 꼭짓점 i 연귀 tan(δ/2) (δ = 왼쪽 + 회전각)
    for i in range(1, len(dirs)):
        (ax, ay), (bx, by) = dirs[i - 1], dirs[i]
        dl = math.atan2(ax * by - ay * bx, ax * bx + ay * by)
        if abs(dl) > math.radians(MAX_TURN) + 1e-9:
            raise ValueError(f"{what}: 경로 꼭짓점 {i} 꺾임각 {math.degrees(abs(dl)):.1f}° 이(가) {MAX_TURN:g}° 보다 큽니다")
        kk.append(math.tan(dl / 2.0))
    kk.append(-k_end)                                      # 위 끝 연귀 (수직구 현, 그 밖은 0)
    ext = [ao * abs(k) for k in kk]                        # 꼭짓점 i 연귀가 차지하는 펼친 거리 (±)
    for i in range(1, len(lens) - 1):
        if lens[i] < ext[i] + ext[i + 1] + 0.1:
            raise ValueError(f"{what}: 경로 구간 {i + 1} 길이({lens[i]:.2f}m)가 양 끝 연귀({ext[i] + ext[i + 1]:.2f}m)에 비해 짧습니다")
    s_hit, t_hit = A.to_station(hx, hy)
    fl = ast.floor_level(kA)
    a_c, e_c = ast.s_clear(kA)
    if kind == "SHAFT":
        s_ref, ledge, upper = ast.length / 2.0, 0.0, False
    elif kind == "SIDE":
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
    if n_esc and zu - zl < 0.5:
        raise ValueError(f"{what}: 위 끝 바닥({zu:.3f})이 아래 끝 바닥({zl:.3f})보다 0.5m 이상 높아야 합니다")

    # ---------- 에스컬레이터 (통로 계단 구간과 같은 상세 형상) — 0대면 걷는 면 직선
    j = sp.esc_segment if pts else 0                       # 에스컬레이터(경사) 구간
    last = len(lens) - 1
    if n_esc:
        tan = math.tan(math.radians(E.esc_angle_deg))
        D = E.esc_truss_depth
        truss_lo = (sec.outer_half if j == 0 else U[j] + ext[j]) + ft + sp.lower_margin   # 하부 피트가 터널 라이닝(꺾임 연귀) 밖
        u_wp = truss_lo + E.esc_lower_ext
        run_e = (zu - zl) / tan
        u_up = u_wp + run_e
        truss_hi = u_up + E.esc_upper_ext
        seg_hi = L - ledge if j == last else U[j + 1] - ext[j + 1] - ft
        if truss_hi + E.top_margin > seg_hi + 1e-6:
            need = truss_hi + E.top_margin - seg_hi + lens[j]
            if not pts:
                raise ValueError(f"{what}: 경사갱 길이({L:.2f}m — 터널 중심 ~ 이 정거장 벽)가 에스컬레이터에 비해 짧습니다 "
                                 f"(필요 {truss_hi + E.top_margin + ledge:.2f}m 이상 — 두 정거장 거리를 늘리거나 경사각을 키우세요)")
            raise ValueError(f"{what}: 에스컬레이터 구간 {j + 1} 길이({lens[j]:.2f}m)가 에스컬레이터에 비해 짧습니다 "
                             f"(필요 {need:.2f}m 이상 — 꼭짓점을 옮기거나 경사각을 키우세요)")
        zlf, zuf = zl + ffl, zu + ffl                          # 바닥 마감면 (마감 끔 = 구조 바닥)
        nl = NoseLine(zlf, run_e, tan, lambda x: zlf, lambda x: zuf, E.esc_lower_radius, E.esc_upper_radius)
        nose_bps = [u_wp + x for x in nl.breakpoints()]

        def nose(u):
            return nl(u - u_wp)

        def nose_pl(a0, a1, dz):
            xs = sorted({a0, a1, *(x for x in nose_bps if a0 < x < a1)})
            return [(x0, x1, nose(x0) + dz, nose(x1) + dz) for x0, x1 in zip(xs, xs[1:])]

        def walk(u):                                           # 걷는 면 직선 (아래 수평 → 경사 → 위 수평, 마감면)
            return min(max(zlf + (u - u_wp) * tan, zlf), zuf)
    else:
        sl0 = (sec.outer_half if j == 0 else U[j] + ext[j]) + ft + sp.lower_margin
        sl1 = (L - ledge if j == last else U[j + 1] - ext[j + 1] - ft) - sp.top_margin
        if sl1 - sl0 < 0.1:
            raise ValueError(f"{what}: 경사 구간 {j + 1} 이(가) 양 끝 여유에 비해 짧습니다 (여유 안 길이 {sl1 - sl0:.2f}m)")
        truss_lo, truss_hi, u_wp, u_up = sl0, sl1, sl0, sl1
        zlf, zuf = zl + ffl, zu + ffl
        nose_bps = [sl0, sl1]

        def nose(u):                                       # 걷는 면 (마감면): 아래 수평 → 직선 → 위 수평
            return zlf + (zuf - zlf) * min(max((u - sl0) / (sl1 - sl0), 0.0), 1.0)
        walk = nose
        e_top = PL([_const(0.0, sl0, zl), (sl0, sl1, zl, zu), _const(sl1, L, zu)])
        struct_top = e_top
    us = [truss_lo + (truss_hi - truss_lo) * i / 400.0 for i in range(401)] + nose_bps
    rise = max(0.0, max(nose(u) - walk(u) for u in us)) if n_esc else 0.0   # 하부 오목 전이가 직선보다 높은 만큼
    H = sp.wall_h + rise + ffl                            # 구조 걷는 면 직선 ~ 아치 시작선 (마감면 위 벽 높이)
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
    if shaft:
        lim = min(z_switch(A), ast.floor_level(kA + 1) - ast.mid_t if kA < ast.floors else ast.height - ast.roof_t)
        if fl + H + sec_a.crown_out > lim + 1e-6:
            raise ValueError(f"{what}: 경사갱 꼭대기(FL + {H + sec_a.crown_out:.2f}m)가 수직구 {ast.level_name(kA)} 의 위 슬래브 하면 또는 "
                             f"원형 → 박스 전환 높이(FL + {lim - fl:.2f}m)보다 높습니다")
    # 아래 끝: 부재마다 그 높이 구간의 아치 내공 반폭 최댓값부터
    base_c = B.lv(sc) - bst.offset
    g = max(abs(B.lv(min(max(x, 0.0), bst.length)) - bst.offset - base_c) for x in (sc - ao, sc + ao))   # 경사갱 폭 안 터널 종단 높이차
    u_floor = _start_u(B, W0, d0, side, ao, _max_chord(B, z0r - ft - g, z0r + g))
    u_wall = _start_u(B, W0, d0, side, ao, _max_chord(B, z0r - g, z0r + H + g))
    u_arch = _start_u(B, W0, d0, side, ao, _max_chord(B, z0r + H - g, z0r + H + sec_a.crown_out + g))
    if j == 0 and max(u_floor, u_wall, u_arch) > truss_lo - ft - 1e-6:
        raise ValueError(f"{what}: 하부 여유가 부족합니다")
    if len(lens) > 1 and max(u_floor, u_wall, u_arch) > U[1] - ext[1] - 0.1:
        raise ValueError(f"{what}: 경로 첫 구간(터널 선형 ~ 첫 꼭짓점 {lens[0]:.2f}m)이 짧습니다 — 라이닝 쪽 끝과 연귀가 겹칩니다")
    if lens[-1] < ext[-2] + ledge + 0.1:
        raise ValueError(f"{what}: 경로 마지막 구간(마지막 꼭짓점 ~ 이 정거장 벽 {lens[-1]:.2f}m)이 연귀에 비해 짧습니다")
    frames = [(x - U[i] * dx, y - U[i] * dy, dx, dy) for i, ((x, y), (dx, dy)) in enumerate(zip(verts, dirs))]

    def split(u0, u1):
        """펼친 구간 u0 ~ u1 → 구간마다 (좌표계, a, b, 시작 연귀, 끝 연귀)"""
        for i in range(len(lens)):
            a_, b_ = max(u0, U[i]), min(u1, U[i + 1])
            if i == len(lens) - 1:
                b_ = u1                                    # 마지막 구간은 위 끝 벽 너머까지 (마감 끝 연장)
            if b_ - a_ > 1e-9:
                yield (frames[i], a_, b_, kk[i] if a_ <= U[i] + 1e-9 else 0.0, -kk[i + 1] if b_ >= U[i + 1] - 1e-9 else 0.0)

    def band(strips, v0, v1):
        """띠(u 구간 × 하면·상면 직선) → 구간마다 사각 단면 조각 (단면 높이가 u 따라 바뀜)"""
        out = []
        for st in strips:
            for fr, a_, b_, k0, k1 in split(st.s0, st.s1):
                zb = [st._lerp(st.zb0, st.zb1, x) for x in (a_, b_)]
                zt = [st._lerp(st.zt, st.zt_end, x) for x in (a_, b_)]
                out.append(ShearPiece(*fr, a_, b_, zb[0], zb[1], ((v0, 0.0), (v1, 0.0), (v1, zt[0] - zb[0]), (v0, zt[0] - zb[0])),
                                      k0, k1, ((v0, 0.0), (v1, 0.0), (v1, zt[1] - zb[1]), (v0, zt[1] - zb[1]))))
        return out

    if n_esc:
        e_top = PL([_const(0.0, truss_lo, zl)] + nose_pl(truss_lo, truss_hi, -D) + [_const(truss_hi, L, zu)])
        struct_top = PL([_const(0.0, truss_lo - ft, zl), _const(truss_lo - ft, u_wp, zl - D), (u_wp, u_up, zl - D, zu - D),
                         _const(u_up, truss_hi + ft, zu - D), _const(truss_hi + ft, L, zu)])
    bottom = struct_top.offset(-ft)
    spring = PL([_const(0.0, u_wp, zl + H), (u_wp, u_up, zl + H, zu + H), _const(u_up, L, zu + H)])
    parts = [EntrancePartLayout("FLOOR", "FLOOR", (-ao, ao), [], ft, band(strips_between(bottom, e_top, u_floor, L - ledge), -ao, ao))]
    parts += [EntrancePartLayout(code, "WALL", (a, ao) if sg > 0 else (-ao, -a), [], lt,
                                 band(strips_between(e_top, spring, u_wall, L), *((a, ao) if sg > 0 else (-ao, -a))))
              for code, sg in (("WALL_L", 1), ("WALL_R", -1))]
    arch = []
    for s0, s1, z0, z1 in spring.segs:
        b0, b1 = max(s0, u_arch), min(s1, L)
        if b1 - b0 <= 1e-9:
            continue
        for fr, c0, c1, k0, k1 in split(b0, b1):
            za = z0 + (z1 - z0) * (c0 - s0) / (s1 - s0)
            zb = z0 + (z1 - z0) * (c1 - s0) / (s1 - s0)
            arch += [ShearPiece(*fr, c0, c1, za, zb, tuple(q), k0, k1) for q in sec_a.pieces]
    parts.append(EntrancePartLayout("ROOF_ARCH", "ROOF", (-ao, ao), [], lt, arch))

    escalators = []
    for esp in [E.escalator_spec(j) for j in range(E.n_escalators)]:
        s_lo, s_hi, _ = step_range(esp, nl)
        reach = esp.newel_ext + esp.newel_radius
        if s_lo - reach < -esp.lower_ext - 1e-6 or s_hi + reach > run_e + esp.upper_ext + 1e-6:
            raise ValueError(f"{what}: 에스컬레이터 스텝과 끝 뉴얼이 트러스보다 깁니다")
        eparts, _, _ = escalator_part_strips(esp, nl, zlf, run_e, lambda x: u_wp + x, lambda *_: 1.0,
                                             extra_us=nl.breakpoints(), steps_range=(s_lo, s_hi))
        escalators.append(SimpleNamespace(parts=eparts, run=run_e, rise=zu - zl, spec=esp, steps=layout_steps(esp, nl),
                                          nose=nl, u_wp=u_wp, finish_levels=(zlf, zuf)))
    frame = EntranceFrame(*frames[j])                     # 출입구 좌표 = 에스컬레이터 구간 (u = 펼친 거리)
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
    lay.route = [W0] + pts + [(hx, hy)]                    # 경사갱 중심선 평면 꼭짓점 (터널 선형 ~ 꺾임점 ~ 이 정거장 벽)
    lay.inner_pieces = band(strips_between(e_top, spring, u_wall, L), -a, a)   # 속 공간 (겹침 검사)
    lay.finish_type, lay.ffl, lay.ceiling_drop = fty, ffl, drop
    lay.finish_ctx = SimpleNamespace(                      # 실내 마감 배치 재료 (inclines.incline_finish — 엔진 때, 실 마감이 정해진 뒤)
        band=band, frames=frames, U=U, kk=kk, lens=lens, L=L, a=a, zl=zl, zu=zu, zlf=zlf, zuf=zuf, nose=nose, nose_bps=nose_bps,
        spring=spring, truss_lo=truss_lo, truss_hi=truss_hi, u_floor=u_floor, u_wall=u_wall, u_arch=u_arch, ledge=ledge,
        kind=kind, side=lay.attach_side, s_hit=s_hit, t_hit=t_hit, s_ref=s_ref, floor=kA, radius=sp.radius)

    # ---------- 상대 라이닝 절단 (경사갱 외곽 폭의 측점 조각마다 그 쪽 zf ~ 외곽 꼭대기)
    vs = sorted({-ao, ao, *(v for v in sec_a.ring_v if -ao < v < ao)})
    slices = []
    for v0, v1 in zip(vs, vs[1:]):
        if v1 - v0 <= 1e-9:
            continue
        vm = 0.0 if v0 < 0.0 < v1 else min(abs(v0), abs(v1))
        slices.append([v0, v1, vm])
    t_in = min(u_floor, u_wall, u_arch, *(inner_chord(B, z0r - ft + (H + ft + sec_a.crown_out) * i / 16.0) for i in range(17)))
    edge = {v: _edge_s(B, W0, d0, side, v, t_in, sec.outer_half) for v in vs}   # 경사갱 외곽 선 v 가 라이닝을 지나는 측점 (최소, 최대)
    lo = lambda v: edge[v][0] if side < 0 else -edge[v][1]  # noqa: E731 — 경사갱 v 가 커지는 쪽으로 정렬한 측점 (side > 0 이면 −s)
    hi = lambda v: edge[v][1] if side < 0 else -edge[v][0]  # noqa: E731
    bnd = []                                               # 조각 경계: 곡선 터널은 라이닝 두께 안에서 측점이 퍼짐 → 더 높은 조각이 덮음
    for i, (v0, v1, vm) in enumerate(slices):
        a0 = lo(v0) if i == 0 else (bnd[-1])
        if i == len(slices) - 1:
            a1 = hi(v1)
        else:
            a1 = hi(v1) if vm <= slices[i + 1][2] else lo(v1)
        bnd.append(a1)
        slices[i] = (a0, a1, vm)
    out = []
    for a0, a1, vm in slices:
        s0, s1 = sorted((-side * a0, -side * a1)) if side > 0 else sorted((a0, a1))
        bs = [B.lv(x) - bst.offset for x in (s0, s1)]        # 터널 종단구배: 조각 양 끝 기준 높이 중 안전한 쪽 (수평 경사갱)
        out.append((s0, s1, zl - ft - max(bs), zl + H + sec_a.outer_top(vm) - min(bs)))
    cut = (f"{name}", side, sorted(out))
    if kind == "SHAFT":                                    # 수직구 라이닝: 현 비율 조각마다 바닥 하면 ~ 외곽 꼭대기
        sl = []
        for v0, v1 in zip(vs, vs[1:]):
            if v1 - v0 > 1e-9:
                vm = 0.0 if v0 < 0.0 < v1 else min(abs(v0), abs(v1))
                sl.append(((v0 + ao) / (2.0 * ao), (v1 + ao) / (2.0 * ao), zu - ft, zu + H + sec_a.outer_top(vm)))
        opening = ("SHAFT", (name, ph0, ph1, sl))
    elif kind == "SIDE":
        opening = ("SIDE", (name, kA, sA, s_hit - a, s_hit + a, fl, fl + H, "INCLINE"))
    else:
        opening = ("END", (name, kA, kind, t_hit - a, t_hit + a, fl, fl + H))
    return lay, B, cut, opening


def _face_diff(A, k: int, side: int, s: float) -> float:
    """위층 벽 바깥면 − 그 층 벽 바깥면"""
    from config.station_transfer import _face
    return _face(A, k + 1, side, s) - _face(A, k, side, s)


def resolve_inclines(stations: list, label):
    """정거장마다 incline_layouts(배치)·위 끝 개구부(induced_wall / induced_end)와 상대 터널 정거장 lining_cuts 를 채움.
    경사갱은 개착 정거장에 넣어도(상대 = 터널) 터널 정거장에 넣어도(상대 = 개착) 됨 — 터널 쪽에 넣으면 역할을 바꿔
    (층·상대 층 맞바꿈) 배치는 개착 정거장(위 끝)에 둠. incline_own = 그 정거장에 입력한 경사갱 배치 (입력 순서, 경로 편집)"""
    import dataclasses
    from tunnels.tunnel_layout import is_tunnel
    by_name = {label(c): c for c in stations}
    for c in stations:
        c.incline_layouts, c.lining_cuts, c.induced_end, c.incline_own = [], [], [], []     # shaft_cuts 는 apply_links 가 비움 (환승통로 것과 함께)
        c._inclines_ok = True
    for H in stations:
        specs = list(getattr(H, "inclines", []))
        names = incline_names(specs)
        for nm in names:
            if names.count(nm) > 1:
                raise ValueError(f"정거장 {label(H)}: 경사갱 이름이 중복됩니다: {nm}")
        for name, sp in zip(names, specs):
            what = f"정거장 {label(H)} 의 경사갱 {name}"
            A = H
            if is_tunnel(H):                                  # 터널 정거장에 입력: 상대(개착) 정거장이 위 끝
                check_incline_spec(sp, what)
                tgt = (sp.target or "").strip()
                A = by_name.get(tgt)
                if A is None:
                    raise ValueError(f"{what}: 상대 정거장 '{tgt}' 이(가) 없습니다" if tgt else f"{what}: 상대(개착) 정거장을 고르세요")
                if A is H or is_tunnel(A):
                    raise ValueError(f"{what}: 터널 정거장에 넣은 경사갱의 상대 정거장 {tgt} 은(는) 개착 정거장이어야 합니다")
                sp = dataclasses.replace(sp, floor=sp.target_floor, target_floor=sp.floor, target=label(H))
            try:
                lay, B, cut, (kind, op) = layout_incline(A, by_name, sp, name, what, owner=H)
            except ValueError as e:                           # 터널 쪽 입력: 오류 문구의 '이 정거장' = 상대 개착 정거장
                if A is H:
                    raise
                raise ValueError(str(e).replace("이 정거장", f"개착 정거장 {label(A)}")) from None
            lay.host = label(A)
            lay.owner = label(H)
            lay.own_floor = sp.target_floor if A is not H else sp.floor   # 입력한 정거장의 층
            A.incline_layouts.append(lay)
            H.incline_own.append(lay)
            B.lining_cuts.append(cut)
            {"SIDE": A.induced_wall, "SHAFT": A.shaft_cuts}.get(kind, A.induced_end).append(op)
    for c in stations:                                      # 터널 쪽에서 넣은 경사갱과 개착 쪽 경사갱 이름
        names = [x.name for x in c.incline_layouts]
        for nm in names:
            if names.count(nm) > 1:
                raise ValueError(f"정거장 {label(c)}: 경사갱 이름이 중복됩니다 (터널 정거장에서 넣은 것 포함): {nm}")
