"""원형 수직구 정거장 (사용자 지정 — 대심도 정거장 주 출입수직구: 터널 구간 = 원형 수직구, 개착 구간 = 박스, 구분 = 표고).

수직구 = 다중 정거장 목록의 정거장 하나 (StationParameters.section = "shaft") — 실·기둥·계단·ESC·EV·슬래브 오프닝을 개착 정거장과
같은 길로 쓰기 위해 (이후 단계). 선형 = 수직구 축을 지나는 수평 직선 (내공 s 0 ~ L), 내공 = 정사각 W × W (L = W 이어야 함),
원 중심 = 내공 가운데 (L/2, 0), 원 내경 = W. 내경(ShaftParams.inner_d)을 주면 상부 박스 내공 L × W 를 원보다 큰 직사각형으로 하고
원 중심(center_s, center_t)을 치우칠 수 있음 (사용자 지정 — 통합환기수직구 #16) — 원형 층은 내공 사각형에서 원 밖을 모두 뺌.
- 전환 표고(ShaftParams.switch_el) 아래 = 원형 라이닝 (안 반지름 W/2, 두께 lining_t, 바닥 슬래브 상면 ~ 전환 표고),
  위 = 사각 박스 벽 (개착 정거장 벽과 같은 자리: 내공 정사각 바깥, 층별 외벽 두께) — 원 위에 박스가 얹힘 (전이부 상세는 단순화)
- 슬래브: 바닥 = 원형 구간이면 라이닝 바깥 원(원판), 중간 = 원형 구간이면 라이닝 안 원, 위는 내공 정사각, 천장(두께 0 = 없음 —
  위에 개착 정거장 바닥 슬래브) — 원은 꼭짓점 각을 맞춘 정다각형 (라이닝 고리 조각과 변이 같음)
- 실·기둥: 원형 층은 내공 정사각에서 원 밖 네 귀를 뺌 (config.station_cut.floor_holes → 실 사다리꼴 경로)
- 연결통로(경사갱, 에스컬레이터 0대 가능)가 붙으면 라이닝 바깥 원 위 그 통로 조각 끝 점의 각을 꼭짓점에 넣고(통로 조각 끝 = 원 다각형 변),
  그 각 구간의 라이닝을 통로 높이만큼 뺌 (cfg.shaft_cuts — inclines.incline_layout)
원은 평면 각 φ (정거장 로컬: s − L/2 = r cos φ, t = r sin φ, 반시계) 로 다룸.
"""
import dataclasses
import math

ARC_N = 72                   # 원 기본 꼭짓점 수 (5°)
MERGE_DEG = 0.5              # 통로 꼭짓점 각과 이보다 가까운 기본 꼭짓점은 뺌 (가는 조각 방지)
TWO_PI = 2.0 * math.pi
_EPS = 1e-6


def is_shaft(cfg_or_station) -> bool:
    st = getattr(cfg_or_station, "station", cfg_or_station)
    return getattr(st, "section", "box") == "shaft"


def params(cfg):
    return cfg.station.shaft


def base_el(cfg) -> float:
    """FL 기준(z = 0) 절대 표고 — 수직구 선형은 수평"""
    st = cfg.station
    return cfg.lv(st.length / 2.0) - st.offset


def radii(cfg) -> tuple[float, float]:
    """(라이닝 안 반지름, 바깥 반지름)"""
    d = params(cfg).inner_d
    r = (cfg.station.width if d is None else d) / 2.0
    return r, r + params(cfg).lining_t


def center(cfg) -> tuple[float, float]:
    """원 중심 (정거장 로컬 s, t) — 비우면 내공 가운데"""
    sp = params(cfg)
    return (cfg.station.length / 2.0 if sp.center_s is None else sp.center_s), (0.0 if sp.center_t is None else sp.center_t)


def wall_top(cfg) -> float:
    """벽(라이닝·박스) 윗면 높이 (FL 기준) = 천장 슬래브 하면 (천장 두께 0 이면 꼭대기)"""
    st = cfg.station
    return st.height - st.roof_t


def z_switch(cfg) -> float:
    """원형 → 박스 전환 높이 (FL 기준, 벽 윗면 이하로 자름). 전환 표고가 없으면 벽 윗면 (모두 원형)"""
    sw = params(cfg).switch_el
    top = wall_top(cfg)
    return top if sw is None else min(sw - base_el(cfg), top)


def circular_floor(cfg, n: int) -> bool:
    """층 n 이 원형 구간 (그 층 바닥이 전환 높이 아래) — 실·기둥은 원 안만"""
    return is_shaft(cfg) and cfg.station.floor_level(n) < z_switch(cfg) - _EPS


def _norm(a: float) -> float:
    a = math.fmod(a, TWO_PI)
    return a + TWO_PI if a < 0 else a


def cut_sectors(cfg) -> list:
    """연결통로가 라이닝을 지나는 각 구간 [(φ0, 폭 δ > 0, 조각 [(f0, f1, z0, z1)])] — f = φ0 쪽 바깥 원 점에서 φ0 + δ 쪽 점까지의
    현 비율, z = FL 기준 높이 (cfg.shaft_cuts 의 절대 표고·각 순서를 바꿈)"""
    base = base_el(cfg)
    out = []
    for _, p0, p1, slices in getattr(cfg, "shaft_cuts", ()):
        d = _norm(p1 - p0)
        sl = [(f0, f1, z0 - base, z1 - base) for f0, f1, z0, z1 in slices]
        if d > math.pi:                                     # 거꾸로 들어옴: φ1 → φ0 이 반시계
            p0, d = p1, TWO_PI - d
            sl = [(1.0 - f1, 1.0 - f0, z0, z1) for f0, f1, z0, z1 in sl]
        out.append((_norm(p0), d, sorted(sl)))
    return out


def angles(cfg) -> list:
    """원 꼭짓점 각 (0 ~ 2π, 오름차순): 기본 정다각형 + 연결통로 양 끝 각 (통로 범위 안·가까운 기본 각은 뺌 — 통로 끝 = 다각형 변 하나)"""
    secs = cut_sectors(cfg)
    extra = sorted({round(p, 12) for p, *_ in secs} | {round(_norm(p + d), 12) for p, d, _ in secs})
    tol = math.radians(MERGE_DEG)

    def busy(a):
        if any(abs(math.remainder(a - e, TWO_PI)) < tol for e in extra):
            return True
        return any(_norm(a - p) < d for p, d, _ in secs)
    out = [TWO_PI * k / ARC_N for k in range(ARC_N)]
    out = [a for a in out if not busy(a)] + extra
    return sorted(out)


def sector_cut(cfg, a0: float, a1: float):
    """라이닝 고리 조각 (각 a0 → a1 반시계) 의 통로 조각 [(f0, f1, z0, z1)] 또는 None (그 변이 통로 끝이 아님)"""
    for p, d, sl in cut_sectors(cfg):
        if abs(math.remainder(a0 - p, TWO_PI)) < 1e-9 and abs(math.remainder(a1 - p - d, TWO_PI)) < 1e-9:
            return sl
    return None


def local_pt(cfg, r: float, a: float) -> tuple[float, float]:
    """원 위 점 (정거장 로컬 s, t)"""
    s, t = center(cfg)
    return s + r * math.cos(a), t + r * math.sin(a)


def world_pt(cfg, r: float, a: float) -> tuple[float, float]:
    """원 위 점 (세계 평면) — 수직구 선형은 직선이라 로컬 ↔ 세계가 강체 변환"""
    cx, cy = cfg.to_world(*center(cfg))
    th = cfg.theta_at(cfg.station.length / 2.0)
    return cx + r * math.cos(th + a), cy + r * math.sin(th + a)


def world_angle(cfg, x: float, y: float) -> float:
    """세계 평면 점의 원 각 φ (정거장 로컬)"""
    cx, cy = cfg.to_world(*center(cfg))
    th = cfg.theta_at(cfg.station.length / 2.0)
    return _norm(math.atan2(y - cy, x - cx) - th)


def circle_local(cfg, r: float) -> list:
    """원 다각형 (정거장 로컬 (s, t), 반시계)"""
    return [local_pt(cfg, r, a) for a in angles(cfg)]


def corner_holes(cfg, n: int) -> list:
    """원형 층 n 에서 내공 정사각 중 원 밖 (네 귀) — 사다리꼴 (helper.trap_region). 원형 층이 아니면 빈 목록"""
    from helper import trap_region as TR
    if not circular_floor(cfg, n):
        return []
    st = cfg.station
    sq = [TR.rect(0.0, st.length, -st.width / 2.0, st.width / 2.0)]
    return TR.subtract(sq, TR.polygon(circle_local(cfg, radii(cfg)[0])))


def slab_circle(cfg, z_lo: float, thick: float, outer: bool):
    """슬래브(하단 z_lo, 두께, FL 기준)가 원형 구간이면 원 반지름 (outer = 바닥·천장 → 라이닝 바깥, 아니면 안), 박스 구간이면 None.
    전환 높이에 걸치면 오류 (전환 표고가 없거나 꼭대기 위면 모두 원형 — 천장 슬래브 포함)"""
    sw = params(cfg).switch_el
    zs = math.inf if sw is None else sw - base_el(cfg)
    if z_lo + thick <= zs + _EPS:
        return radii(cfg)[1 if outer else 0]
    if z_lo >= zs - _EPS:
        return None
    raise ValueError(f"수직구: 슬래브(FL 기준 {z_lo:.3f} ~ {z_lo + thick:.3f}m)가 원형 → 박스 전환 표고에 걸칩니다 "
                     "— 전환 표고를 슬래브 위나 아래로 옮기세요")


UNSUPPORTED = (("widenings", "구조물 확폭"), ("passages", "출구통로"), ("vents", "환기구"), ("annexes", "부속 박스"),
               ("ext_evs", "외부 엘리베이터"), ("link_openings", "측벽 연결 개구부"))


def check_shaft(cfg):
    """수직구 제원 검사 (ValueError)"""
    st = cfg.station
    sp = params(cfg)
    if sp.inner_d is None and abs(st.length - st.width) > 1e-6:
        raise ValueError(f"수직구: 내공 길이({st.length:g}m)와 내공 폭({st.width:g}m)이 같아야 합니다 (원 내경 = 내공 폭) "
                         "— 상부 박스를 직사각형으로 하려면 원 내경을 따로 입력하세요")
    for label, v in (("원 내경", sp.inner_d), ("원 중심 s", sp.center_s), ("원 중심 t", sp.center_t)):
        if v is not None and not math.isfinite(v):
            raise ValueError(f"수직구: {label}이(가) 올바르지 않습니다 ({v})")
    if sp.inner_d is not None and sp.inner_d <= 0:
        raise ValueError(f"수직구: 원 내경은 0보다 커야 합니다 ({sp.inner_d})")
    r, (cs, ct) = radii(cfg)[0], center(cfg)
    if cs - r < -1e-6 or cs + r > st.length + 1e-6 or ct - r < -st.width / 2.0 - 1e-6 or ct + r > st.width / 2.0 + 1e-6:
        raise ValueError(f"수직구: 원(내경 {2 * r:g}m, 중심 s {cs:g}, t {ct:g})이 내공 {st.length:g} × {st.width:g}m 밖으로 나갑니다")
    if not cfg.align.is_straight:
        raise ValueError("수직구: 선형은 직선이어야 합니다 (수직구 축을 지나는 직선)")
    if abs(cfg.lv(0.0) - cfg.lv(st.length)) > 1e-3:
        raise ValueError("수직구: 선형은 수평이어야 합니다 (종단구배 0 — 층 표고는 선형 표고 − FL 오프셋 + 층 높이)")
    if not (isinstance(sp.lining_t, (int, float)) and math.isfinite(sp.lining_t) and sp.lining_t > 0):
        raise ValueError(f"수직구: 라이닝 두께는 0보다 커야 합니다 ({sp.lining_t})")
    if sp.switch_el is not None and not math.isfinite(sp.switch_el):
        raise ValueError(f"수직구: 전환 표고가 올바르지 않습니다 ({sp.switch_el})")
    if st.trims or any(w is not None for w in (st.widths or [])):
        raise ValueError("수직구: 층별 길이·층별 내공 폭은 쓸 수 없습니다")
    for attr, label in UNSUPPORTED:
        if getattr(cfg, attr, None):
            raise ValueError(f"수직구 정거장은 아직 {label}을(를) 지원하지 않습니다")
    if getattr(cfg, "induced_wall", None) or getattr(cfg, "induced_end", None):
        raise ValueError("수직구 정거장에는 다른 정거장이 측벽·단부벽 개구부(환승통로·연결 개구부·경사갱 벽)를 낼 수 없습니다 "
                         "— 연결통로는 경사갱(에스컬레이터 0대 가능)으로 이으세요")
    for n in range(1, st.floors + 1):
        if circular_floor(cfg, n) and st.wall_t_at(n) < sp.lining_t - 1e-9:
            raise ValueError(f"수직구: {st.level_name(n)} 외벽 두께({st.wall_t_at(n):g}m)가 라이닝 두께({sp.lining_t:g}m)보다 얇습니다 "
                             "(외곽 상자가 원을 감싸도록 — 원형 층 외벽 두께 ≥ 라이닝 두께)")
    for i in range(1, st.floors):
        slab_circle(cfg, st.floor_level(i + 1) - st.mid_t_at(i), st.mid_t_at(i), False)
    check_cuts(cfg)
    if st.roof_t > 0:
        slab_circle(cfg, st.height - st.roof_t, st.roof_t, True)


def normalize_shaft(cfg):
    """수직구 정거장에서 쓰지 않는 승강장 기능을 끔 (승강장 슬래브·열차·스크린도어·사인)"""
    if cfg.platform.plat_thick > 0:
        cfg.platform = dataclasses.replace(cfg.platform, plat_thick=0.0)
    for attr in ("train_settings", "psd_settings", "sign_settings"):
        x = getattr(cfg, attr, None)
        if x is not None and getattr(x, "enabled", False):
            setattr(cfg, attr, dataclasses.replace(x, enabled=False))


def check_cuts(cfg):
    """라이닝 개구부(연결통로·환승통로)끼리 원 각 범위가 겹치지 않을 것 (개구부 하나 = 원 다각형 변 하나)"""
    secs = list(zip([c[0] for c in getattr(cfg, "shaft_cuts", ())], cut_sectors(cfg)))
    for i, (na, (p, d, _)) in enumerate(secs):
        for nb, (q, e, _) in secs[i + 1:]:
            if _norm(q - p) < d - 1e-9 or _norm(p - q) < e - 1e-9:
                raise ValueError(f"수직구: 통로 {na} 와 {nb} 가 라이닝의 같은 방향에 붙습니다 — 높이가 달라도 아직 지원하지 않습니다 (방향을 벌리세요)")


def lining_chord(cfg, half: float) -> tuple:
    """바깥 원에서 반폭 half 인 현: (중심 ~ 현 거리, 현 ~ 라이닝 안쪽 면(같은 각의 안쪽 현) 거리)"""
    ri, ro = radii(cfg)
    c = math.sqrt(ro * ro - half * half) / ro
    return ro * c, (ro - ri) * c


def _offset_vertices(cfg, d: float) -> list:
    """라이닝 안 다각형을 안쪽으로 d 띄운 다각형 꼭짓점 (정거장 로컬 (s, t), 각 순서) — 변마다 평행 이동, 꼭짓점 연귀"""
    r = radii(cfg)[0]
    A = angles(cfg)
    n = len(A)
    lines = []                                               # 변 k (A[k] → A[k+1]): x·u = h − d (원 중심 기준)
    for k in range(n):
        a0, a1 = A[k], A[(k + 1) % n]
        dl = _norm(a1 - a0)
        m = a0 + dl / 2.0
        lines.append((math.cos(m), math.sin(m), r * math.cos(dl / 2.0) - d))
    c, e = center(cfg)
    out = []
    for k in range(n):
        ux, uy, h = lines[k - 1]
        vx, vy, g = lines[k]
        det = ux * vy - uy * vx
        x, y = (h * vy - uy * g) / det, (ux * g - h * vx) / det
        out.append((c + x, e + y))
    return out


def _clip_half(poly, p, d):
    """볼록 다각형을 (x − p)·d ≥ 0 쪽만 남김"""
    out = []
    side = lambda q: (q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1]
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        fa, fb = side(a), side(b)
        if fa >= -1e-12:
            out.append(a)
        if (fa >= -1e-12) != (fb >= -1e-12):
            w = fa / (fa - fb)
            out.append((a[0] + w * (b[0] - a[0]), a[1] + w * (b[1] - a[1])))
    return out


def _panel_slices(cfg, name: str, skirt: bool):
    """환승통로 name 의 마감이 있으면 라이닝 벽 마감에서 비울 [(v0, v1, z1 바닥 기준)] (통로 마감 개구부: 벽 마감재 뒷면 사이 ~ 천장판 하면,
    skirt = 걸레받이 차례는 통로 걸레받이 앞면 사이도), 없으면 None (= 라이닝 구멍 그대로)"""
    from passages.passage_finish import shaft_panel_slices
    lay = next((x for x in cfg.passage_layouts() if x.name == name and x.shaft), None)
    return None if lay is None else shaft_panel_slices(cfg, lay, skirt)


def _panel_cut(cfg, sl, a0: float, a1: float, skirt: bool):
    """라이닝 변 (a0 → a1) 의 벽 마감 구멍 조각 (sector_cut 형식)"""
    for (name, *_), (p, d, _) in zip(getattr(cfg, "shaft_cuts", ()), cut_sectors(cfg)):
        if abs(math.remainder(a0 - p, TWO_PI)) < 1e-9 and abs(math.remainder(a1 - p - d, TWO_PI)) < 1e-9:
            ps = _panel_slices(cfg, name, skirt)
            if ps is not None:
                w = 2.0 * radii(cfg)[1] * math.sin(d / 2.0)
                z0 = min(x[2] for x in sl)                    # 좌우 대칭이라 현 방향은 상관없음
                return [(0.5 + v0 / w, 0.5 + v1 / w, z0, z0 + h) for v0, v1, h in ps]
    return sl


def ring_bands(cfg, d0: float, d1: float, skirt: bool = False) -> list:
    """원형 층 라이닝 안쪽 면에서 d0 ~ d1 안쪽 띠 (벽 마감, 사용자 지정: 다각형 변마다 곧은 패널, 꼭짓점 연귀).
    [(볼록 다각형 [(s, t)] 반시계, 구멍 [(z0, z1) FL 기준])] — 연결통로 변은 현 비율 조각마다 통로 높이 구멍"""
    A = angles(cfg)
    n = len(A)
    P0, P1 = _offset_vertices(cfg, d0), _offset_vertices(cfg, d1)
    ro = radii(cfg)[1]
    out = []
    for k in range(n):
        j = (k + 1) % n
        quad = [P1[k], P1[j], P0[j], P0[k]]                  # 안쪽(d1) 변 → 바깥(d0) 변: 원 중심이 왼쪽 = 반시계
        sl = sector_cut(cfg, A[k], A[j])
        if not sl:
            out.append((quad, []))
            continue
        sl = _panel_cut(cfg, sl, A[k], A[j], skirt)
        q0, q1 = local_pt(cfg, ro, A[k]), local_pt(cfg, ro, A[j])
        ln = math.hypot(q1[0] - q0[0], q1[1] - q0[1])
        cd = ((q1[0] - q0[0]) / ln, (q1[1] - q0[1]) / ln)
        cuts = sorted({0.0, 1.0} | {f for f0, f1, _, _ in sl for f in (f0, f1) if 0.0 < f < 1.0})
        for fa, fb in zip(cuts, cuts[1:]):
            pa = (q0[0] + fa * ln * cd[0], q0[1] + fa * ln * cd[1])
            pb = (q0[0] + fb * ln * cd[0], q0[1] + fb * ln * cd[1])
            poly = quad
            if fa > 0.0:
                poly = _clip_half(poly, pa, cd)
            if fb < 1.0:
                poly = _clip_half(poly, pb, (-cd[0], -cd[1]))
            if len(poly) < 3:
                continue
            fm = (fa + fb) / 2.0
            holes = [(z0, z1) for f0, f1, z0, z1 in sl if f0 - 1e-9 <= fm <= f1 + 1e-9]
            out.append((poly, holes))
    return out
