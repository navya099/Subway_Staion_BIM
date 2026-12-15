"""경사갱 실내 마감 (사용자 지정: 평천장(경사) 천장판 + 천장 조명, 에스컬레이터 옆 남는 폭은 그대로).

마감 종류 = InclineSpec.finish, 비우면 마감표 '통로'. 걷는 면(에스컬레이터 스텝 코 선 양 끝)·아치 시작선은 배치가 바닥 마감 높이만큼
올림 (incline_layout — 구조 바닥은 그대로). 모든 부재는 펼친 거리 u 의 띠(Strip, 절대 표고)를 경사갱 구간 조각(ShearPiece,
꺾임부 연귀)으로 바꾼 것 — 구조 부재와 같은 길 (출입구 엔진이 3D·횡단·IFC·DAE·웹).

- 바닥: 아래 평탄부(바닥 시작 ~ 트러스 하단 끝) + 위 평탄부(트러스 상단 끝 ~ 개착 정거장 구조 벽 안쪽 면), 채움 + 마감재
- 측벽: 구조 벽 안쪽 면에서 face 띄운 패널. 아래 = 평탄부 바닥 마감면(+ 걸레받이) · 에스컬레이터 구간은 스텝 코 선, 위 = 천장판 하면
  (천장 없으면 아치 시작선). 위 끝은 개착 정거장 벽을 지나 그 실 벽 마감 표면까지
- 걸레받이: 양 끝 평탄부만 (에스컬레이터 옆은 없음 — 출입구와 같음), 위 끝은 그 실 걸레받이(없으면 마감재) 뒷면까지
- 천장: 천장판 하면 = 아치 시작선 − (천장판 + 천장틀) → 천장틀 윗면 = 아치 시작선 (아치·벽과 겹치지 않음, 그 위 아치는 가려짐).
  천장판은 위 끝 그 실 벽 마감재 뒷면까지, 천장틀은 개착 벽 바깥면까지 (바 = 축에 직각, 꺾임 연귀 자리는 건너뜀 / 캐링 = 축 방향)
- 막이: 아래 끝(터널 쪽) 천장판 위 ~ 아치 내공 (볼록 단면 조각)
- 조명: 구간마다 곧은 천장에 매입 평판 조명 (출입구와 같은 배치 — 꺾임 연귀 자리 밖), 천장판·천장틀은 그 자리를 뺌
개착 정거장 실 벽 마감은 경사갱 마감 개구부만 비움 (incline_wall_holes — 출구통로 접합부와 같은 규칙).
"""
import math

from helper.strip_member import Strip

TOL = 1e-9


def incline_finish_type(cfg, sp, what: str = "경사갱"):
    """경사갱 마감 종류 FinishType (마감을 끄면 None). spec.finish, 비우면 '통로'"""
    from passages.passage_finish import PASSAGE_USE
    fs = getattr(cfg, "finish_settings", None)
    if fs is None or not fs.enabled:
        return None
    try:
        return fs.for_room(PASSAGE_USE, getattr(sp, "finish", "") or "")
    except ValueError as e:
        raise ValueError(f"{what}: {e}") from None


def ceiling_drop(ft) -> float:
    """아치 시작선 ~ 천장판 하면 (천장판 + 천장틀, 천장 없으면 0)"""
    if ft is None or not ft.ceiling:
        return 0.0
    return ft.board_t + ft.frame_depth


def incline_wall_holes(cfg, name: str, a0: float, a1: float, z0: float, z1: float, skirt: bool) -> list:
    """개착 정거장 벽의 경사갱 개구부(a0 ~ a1 × z0 ~ z1) → 실 벽 마감에서 비울 자리. 경사갱 마감이 있으면 경사갱 벽 마감재 뒷면 사이 ×
    바닥 ~ 경사갱 천장판 하면 (그 위·옆은 실 벽 마감이 덮음), 걸레받이 차례(skirt)면 경사갱 걸레받이 앞면 사이도"""
    lay = next((x for x in getattr(cfg, "incline_layouts", []) if x.name == name), None)
    ft = getattr(lay, "finish_type", None)
    if ft is None:
        return [(a0, a1, z0, z1)]
    gap = ft.face - ft.wall_t if ft.wall_t > 0 else 0.0
    out = [(a0 + gap, a1 - gap, z0, z1 - lay.ceiling_drop)]
    if skirt and ft.has_skirt:
        front = ft.skirt_span(ft.face)[1]
        out.append((a0 + front, a1 - front, z0, z0 + ft.ffl + ft.skirt_h))
    return out


def _tail(cfg, x) -> tuple:
    """위 끝 (개착 정거장 벽): (구조 벽 두께, 실 벽 마감 표면 거리, 그 마감재 두께, 걸레받이(없으면 마감재) 뒷면 거리)"""
    from config.widening import inner_min
    from finishes.finish_clear import room_finish_at
    from passages.passage_finish import _back_of
    if x.kind == "SIDE":
        inner = inner_min(cfg, x.floor, x.side, x.s_hit - x.a, x.s_hit + x.a)
        wst = abs(x.t_hit) - inner
        rf = room_finish_at(cfg, x.floor, x.s_hit, x.side * (inner - 0.01))
    else:
        wst = abs(x.s_hit - x.s_ref)
        rf = room_finish_at(cfg, x.floor, x.s_ref + (0.01 if x.kind == "START" else -0.01), x.t_hit)
    face = rf.face if rf is not None and rf.wall_t > 0 else 0.0
    return max(wst, 0.0), face, (rf.wall_t if rf is not None else 0.0), _back_of(rf)


def layout_incline_finish(lay, cfg) -> tuple:
    """경사갱 실내 마감 → ([(코드, 종류, 재질, t 범위, 조각 목록)], 조명 [(종류, u0, u1, t0, t1, 깊이, 천장판 하면, 기울기, 구간 좌표계)]).
    종류 = FLOOR / FILL / WALL / SKIRT / CEILING / FRAME. cfg = 경사갱을 그리는 개착 정거장 (위 끝 실 마감)"""
    from entrances.entrance_finish import _strips
    from helper.shear_piece import ShearPiece
    ft = getattr(lay, "finish_type", None)
    if ft is None:
        return [], []
    x = lay.finish_ctx
    a, L = x.a, x.L
    face = ft.face if ft.wall_t > 0 else 0.0
    c = a - face                                           # 벽 마감 표면 (천장 반폭)
    ceil = bool(ft.ceiling)
    drop = lay.ceiling_drop
    wst, hface, hwall, hback = _tail(cfg, x)
    sk = ft.has_skirt
    h = ft.skirt_h if sk else 0.0
    zlf, zuf, lo_t, hi_t = x.zlf, x.zuf, x.truss_lo, x.truss_hi
    R = x.radius
    zc = -math.sqrt(max(R * R - a * a, 0.0))               # 아치 중심 (시작선 기준)
    arch_in = lambda v: zc + math.sqrt(max(R * R - v * v, 0.0))   # 아치 내공 (시작선 위)
    ctop = lambda u: x.spring.at(u) - drop                 # 천장판 하면 (천장 없으면 아치 시작선)
    brk_c = sorted(set(x.spring.breaks) | {L})              # 천장 (아치 시작선 꺾임)
    brk = sorted(set(brk_c) | {lo_t, hi_t, *x.nose_bps})    # 측벽 (+ 스텝 코 선)
    raw = []

    def add(code, kind, mat, t_range, strips):
        if strips:
            raw.append((code, kind, mat, tuple(sorted(t_range)), strips))

    flat = not lay.escalators                              # 에스컬레이터 없는 연결통로: 바닥·걸레받이가 걷는 면을 따라 전 길이
    # ---- 바닥 (양 끝 평탄부): 채움 + 마감재
    if ft.ffl > TOL and flat:
        if ft.floor_fill == "mortar" and ft.ffl - ft.floor_t > TOL:     # 걷는 면 − ffl = 구조 상면
            add("FIN_FILL1", "FILL", "몰탈", (-a, a), _strips(lambda u: x.nose(u) - ft.ffl, lambda u: x.nose(u) - ft.floor_t,
                                                             x.u_floor, L + wst, brk))
        add("FIN_FLOOR1", "FLOOR", ft.floor_material, (-a, a), _strips(lambda u: x.nose(u) - ft.floor_t, x.nose, x.u_floor, L + wst, brk))
    elif ft.ffl > TOL:
        for k, (u0, u1, zf) in enumerate(((x.u_floor, lo_t, zlf), (hi_t, L + wst, zuf)), start=1):
            if u1 - u0 <= TOL:
                continue
            m0, zs = zf - ft.floor_t, zf - ft.ffl
            if ft.floor_fill == "mortar" and m0 - zs > TOL:
                add(f"FIN_FILL{k}", "FILL", "몰탈", (-a, a), [Strip(u0, u1, zs, zs, m0)])
            add(f"FIN_FLOOR{k}", "FLOOR", ft.floor_material, (-a, a), [Strip(u0, u1, m0, m0, zf)])

    # ---- 측벽 패널 · 걸레받이
    if ft.wall_t > 0:
        def p_bot(u):
            if flat:
                return x.nose(u) + h
            if u < lo_t:
                return zlf + h
            return x.nose(u) if u <= hi_t else zuf + h
        for side, sg in (("L", 1), ("R", -1)):
            add(f"FIN_WALL_{side}", "WALL", ft.wall_material, (sg * c, sg * (c + ft.wall_t)),
                _strips(p_bot, ctop, x.u_wall, L + wst + hface, brk))
            if sk:
                s0, s1 = ft.skirt_span(face)
                t_rng = (sg * (a - s1), sg * (a - s0))
                add(f"FIN_SKIRT_{side}", "SKIRT", ft.skirt_material, t_rng,
                    _strips(x.nose, lambda u: x.nose(u) + h, x.u_wall, L + wst + hback, brk) if flat else
                    _strips(lambda u: zlf, lambda u: zlf + h, x.u_wall, lo_t) +
                    _strips(lambda u: zuf, lambda u: zuf + h, hi_t, L + wst + hback))

    # ---- 천장판 · 천장틀 · 아래 끝 막이
    pieces_extra = []
    fixtures = []
    if ceil:
        bt = ft.board_t
        wt = max(ft.wall_t, 0.01)
        add("FIN_CEILING", "CEILING", ft.ceiling_material, (-c, c),
            _strips(ctop, lambda u: ctop(u) + bt, x.u_wall, L + wst + hface - hwall, brk_c))
        h0 = max(x.u_wall, x.u_arch)                       # 아래 끝 막이 (천장판 위 ~ 아치 내공, 볼록 단면)
        th_c = math.acos(min(c / R, 1.0))
        n = max(2, int(math.ceil((math.pi - 2.0 * th_c) / math.radians(6.0))))
        poly = [(-c, -drop + bt), (c, -drop + bt)] + \
            [(R * math.cos(th_c + (math.pi - 2.0 * th_c) * j / n), zc + R * math.sin(th_c + (math.pi - 2.0 * th_c) * j / n))
             for j in range(n + 1)]
        poly[2], poly[-1] = (c, arch_in(c)), (-c, arch_in(c))
        fr0 = x.frames[0]
        pieces_extra.append(("FIN_HEAD", "WALL", ft.wall_material, (-c, c),
                             [ShearPiece(*fr0, h0, h0 + wt, x.spring.at(h0), x.spring.at(h0 + wt), tuple(poly))]))
        f_lo, f_hi = h0 + wt, L
        mitres = [(x.U[i] - c * abs(x.kk[i]), x.U[i] + c * abs(x.kk[i])) for i in range(1, len(x.lens))]
        zb = lambda u: ctop(u) + bt
        bars, k = [], math.ceil((f_lo + ft.bar_w / 2.0) / ft.bar_spacing - 1e-9)
        while k * ft.bar_spacing + ft.bar_w / 2.0 <= f_hi + TOL:
            ua, ub = k * ft.bar_spacing - ft.bar_w / 2.0, k * ft.bar_spacing + ft.bar_w / 2.0
            if not any(ub > m0 - TOL and ua < m1 + TOL for m0, m1 in mitres):   # 꺾임 연귀 자리 건너뜀
                bars += _strips(zb, lambda u: zb(u) + ft.bar_h, ua, ub, brk_c)
            k += 1
        add("FIN_FRAME_BAR", "FRAME", f"{ft.frame}바 천장틀", (-c, c), bars)
        nc = int(math.floor((c - ft.carrier_w / 2.0) / ft.carrier_spacing + 1e-9))
        for j in range(-nc, nc + 1):
            v = j * ft.carrier_spacing
            add(f"FIN_FRAME_C{j + nc + 1}", "FRAME", f"{ft.frame}바 천장틀", (v - ft.carrier_w / 2.0, v + ft.carrier_w / 2.0),
                _strips(lambda u: zb(u) + ft.bar_h, lambda u: zb(u) + ft.bar_h + ft.carrier_h, f_lo, f_hi, brk_c))
        if ft.has_light:                                   # 천장 조명 (곧은 천장 구간마다, 꺾임 연귀 자리 밖)
            from fixtures.corridor_layout import cut_strips, entrance_fixtures
            segs = [(u0, u1, z0 - drop, z1 - drop) for u0, u1, z0, z1 in x.spring.segs]
            room = lambda t: drop + arch_in(min(abs(t), c))
            for i in range(len(x.lens)):
                lo = max(f_lo, x.U[i] + c * abs(x.kk[i]))
                hi = min(f_hi, x.U[i + 1] - c * abs(x.kk[i + 1]))
                if hi - lo > 1.0:
                    fixtures += [(*f, x.frames[i]) for f in entrance_fixtures(ft, segs, lo, hi, c, room)]
            raw = cut_strips(raw, [f[1:5] for f in fixtures])
    out = [(code, kind, mat, t_rng, x.band(strips, *t_rng)) for code, kind, mat, t_rng, strips in raw]
    return out + pieces_extra, fixtures
