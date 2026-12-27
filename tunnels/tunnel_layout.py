"""대단면 터널 정거장 2단계: 본체 단면 = 1-아치(NATM 3심 아치, tunnels/section_geom) + 중간 슬래브로 층을 나눔.

단면 좌표 (t, z): t = 선형 직교(왼쪽 +), z = 본체 FL(바닥 슬래브 상면) = 0 기준. 아치 중심선 cx = 0(선형 중심).
- 아치 내공 바닥선(양옆 원호 끝) = FL (R1_Y 를 맞춤) → 내공 바닥 폭 = 2A
- 바닥 슬래브(인버트) = [−A, A] × [−floor_t, 0] (SlabEngine 이 오프닝과 함께), 라이닝 바닥 = −floor_t (ts_slab = floor_t)
- 라이닝 = 외곽 − 내공 − 바닥 슬래브 ('C' 모양 단순 다각형, 반시계)
- 단부 막이 = 내공 아치 단면 (FL 위), s ∈ [−막이 두께, 0] · [L, L + 막이 두께] (막이 두께 = 최하층 외벽 두께 wall_t_at(1))
- 중간 슬래브 날개 = 중간 슬래브 높이 띠 ∩ 내공 아치 중 ±W/2 바깥 (가운데 ±W/2 는 SlabEngine 의 중간 슬래브 — 오프닝 포함)
- 내부(승강장·실·마감·계단 …)는 개착식과 같은 내공 박스 W × 층 높이 — 층마다 그 박스가 아치 내공 안이어야 함
  (최상층 내공 상한 = 층 높이 합 − 천장 두께, 천장 슬래브는 만들지 않음 — 그 위는 아치)
"""
import math
from dataclasses import dataclass, replace
from functools import lru_cache

from tunnels import section_geom as S

ARC_STEP_DEG = 3.0          # 단면 원호 표본 간격 (도) — 3D 면 수와 정밀도의 타협
_EPS = 1e-6


def is_tunnel(cfg_or_station) -> bool:
    st = getattr(cfg_or_station, "station", cfg_or_station)
    return getattr(st, "section", "box") == "tunnel"


def _arc(c, r, a0, a1, step=ARC_STEP_DEG) -> list:
    """중심 c, 반지름 r, 각 a0 → a1 (도, 방향 그대로) 표본 (양 끝 포함)"""
    n = max(2, int(math.ceil(abs(a1 - a0) / step - 1e-9)) + 1)
    return [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * k / (n - 1))),
             c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * k / (n - 1)))) for k in range(n)]


def _dedupe(pts, tol=1e-9) -> list:
    out = []
    for p in pts:
        if not out or math.dist(out[-1], p) > tol:
            out.append(p)
    if len(out) > 1 and math.dist(out[0], out[-1]) <= tol:
        out.pop()
    return out


@dataclass
class TunnelSection:
    """정거장 단면 (t, z) — 모두 반시계 단순 다각형"""
    geom: object            # section_geom.ArchGeometry (FL = 내공 바닥선)
    half: float             # 내공 바닥 반폭 A
    inner: list             # 내공 아치 (FL 위, 바닥선으로 닫음)
    lining: list            # 라이닝 'C' 다각형
    outer_half: float       # 외곽 최대 반폭
    top: float              # 외곽 꼭대기 z


def _norm_up(a, base):
    """각 a 를 base 이상으로 (360 더함)"""
    while a < base - 1e-9:
        a += 360.0
    return a


@lru_cache(maxsize=32)
def _section(R1, top_angle, R2, r2_angle, ts, floor_t) -> TunnelSection:
    a = S.ArchParams(R1=R1, top_angle=top_angle, R2=R2, r2_angle=r2_angle, R1_Y=0.0, cx=0.0, ts=ts, ts_slab=floor_t)
    a = replace(a, R1_Y=-S.compute_fl_for_arch(a))            # 내공 바닥선 = 0 (바닥선 높이는 R1_Y 에 대해 평행 이동)
    g = S.compute_geometry_from_arch(a, show_lining=True)
    al, ar = a.r1_angles
    cT, cL, cR = g.center_top, g.left_center, g.right_center
    lo = -floor_t
    # 내공: 바닥선 왼쪽 끝 → 오른쪽 끝 → 오른쪽 호(위로) → 위 호 → 왼쪽 호(아래로)
    inner = _dedupe([g.left_end, g.right_end] + _arc(cR, R2, ar - r2_angle, ar) + _arc(cT, R1, ar, al)
                    + _arc(cL, R2, al, al + r2_angle)[:-1])
    _, rL, sL, eL = g.lining_left_arc
    _, rR, sR, eR = g.lining_right_arc
    eL = _norm_up(eL, sL)                                     # 왼쪽 바깥 호: sL(위) → eL(아래, 반시계로 증가)
    eR = eR if eR <= sR else eR - 360.0                       # 오른쪽 바깥 호: eR(아래) → sR(위)
    lining = _dedupe(_arc(cR, rR, eR, sR) + _arc(cT, R1 + ts, ar, al) + _arc(cL, rL, sL, eL)
                     + [(g.left_end[0], lo), g.left_end] + _arc(cL, R2, al + r2_angle, al) + _arc(cT, R1, al, ar)
                     + _arc(cR, R2, ar, ar - r2_angle) + [(g.right_end[0], lo)])
    xs = [p[0] for p in lining]
    return TunnelSection(geom=g, half=g.right_end[0], inner=inner, lining=lining,
                         outer_half=max(abs(x) for x in xs), top=max(p[1] for p in lining))


def tunnel_section(cfg) -> TunnelSection:
    from config.station_config import TunnelParams
    st = cfg.station
    t = st.tunnel or TunnelParams()
    return _section(float(t.R1), float(t.top_angle), float(t.R2), float(t.r2_angle), float(t.ts), float(st.floor_t))


def end_t(cfg) -> float:
    """단부 막이 두께 = 최하층 외벽 두께"""
    return cfg.station.wall_t_at(1)


def _rect(t0, t1, z0, z1) -> list:
    return [(t0, z0), (t1, z0), (t1, z1), (t0, z1)]


def mid_wings(cfg, i: int) -> list:
    """층 i/i+1 사이 중간 슬래브 날개 [(쪽 'L'(−t) | 'R'(+t), 다각형)] — 가운데 ±(아래층 내공 폭)/2 는 중간 슬래브"""
    st, sec = cfg.station, tunnel_section(cfg)
    zt = st.floor_level(i + 1)
    zb = zt - st.mid_t_at(i)
    hw, big = st.width_at(i) / 2.0, sec.outer_half + 10.0                 # 가운데 = 아래층 내공 폭
    out = []
    for side, (t0, t1) in (("L", (-big, -hw)), ("R", (hw, big))):
        poly = S.clip_convex(sec.inner, _rect(t0, t1, zb, zt))
        poly = _dedupe(poly)
        if len(poly) >= 3 and S.area(poly) > 1e-9:
            out.append((side, poly))
    return out


def _inside(poly, p, tol=1e-6) -> bool:
    """점이 다각형 안(경계 포함, tol 여유) — 반시계 볼록 다각형"""
    n = len(poly)
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        L = math.hypot(bx - ax, by - ay)
        if L > 0 and ((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) / L < -tol:
            return False
    return True


UNSUPPORTED = (("widenings", "구조물 확폭"), ("passages", "출구통로"), ("vents", "환기구"), ("annexes", "부속 박스"),
               ("link_openings", "정거장 연결 개구부"), ("transfers", "환승통로"))


def clip_half(poly, a: float, b: float, c: float) -> list:
    """a·t + b·z ≤ c 쪽만 남긴 다각형 (Sutherland–Hodgman — 결과가 이어진 한 덩어리일 때 정확), 비면 []"""
    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        fp, fq = a * p[0] + b * p[1] - c, a * q[0] + b * q[1] - c
        if fp <= 0.0:
            out.append(p)
        if (fp < 0.0 < fq) or (fq < 0.0 < fp):
            r = fp / (fp - fq)
            out.append((p[0] + (q[0] - p[0]) * r, p[1] + (q[1] - p[1]) * r))
    out = _dedupe(out)
    return out if len(out) >= 3 and S.area(out) > 1e-9 else []


def lining_cut_polys(lining, side: int, zf: float, ztop: float) -> list:
    """경사갱이 지나는 측점 조각의 라이닝 단면: 그 쪽(side·t ≥ 0)에서 높이 zf ~ ztop 띠를 뺀 나머지 (반대쪽 반 + 아래 + 위)"""
    far = clip_half(lining, side, 0.0, 0.0)
    near = clip_half(lining, -side, 0.0, 0.0)
    return [p for p in (far, clip_half(near, 0.0, 1.0, zf), clip_half(near, 0.0, -1.0, -ztop)) if p]


def lining_sweeps(cfg) -> list:
    """라이닝 단면 스윕 덩어리 — 경사갱 개구부(cfg.lining_cuts = [(이름, 쪽, [(s0, s1, zf, ztop)])])가 있으면 그 측점 조각만 띠를 뺌"""
    from helper.section_sweep import SectionSweep
    sec = tunnel_section(cfg)
    L, w = cfg.station.length, end_t(cfg)
    slices = sorted((s0, s1, side, zf, zt, name) for name, side, sl in getattr(cfg, "lining_cuts", []) for s0, s1, zf, zt in sl)
    for x, y in zip(slices, slices[1:]):
        if y[0] < x[1] - 1e-6:
            raise ValueError(f"터널 라이닝 개구부가 겹칩니다: 경사갱 {x[5]} · {y[5]} (s {y[0]:.3f} < {x[1]:.3f})")
    if not slices:
        return [SectionSweep("TUNNEL_LINING", sec.lining, -w, L + w)]
    out, cur = [], -w
    for s0, s1, side, zf, zt, _ in slices:
        if s0 > cur + 1e-9:
            out.append(SectionSweep(f"TUNNEL_LINING_{len(out) + 1}", sec.lining, cur, s0))
        for poly in lining_cut_polys(sec.lining, side, zf, zt):
            out.append(SectionSweep(f"TUNNEL_LINING_{len(out) + 1}", poly, s0, s1))
        cur = max(cur, s1)
    if L + w > cur + 1e-9:
        out.append(SectionSweep(f"TUNNEL_LINING_{len(out) + 1}", sec.lining, cur, L + w))
    return out


def outer_poly(cfg) -> list:
    """라이닝 외곽 (볼록: 바깥 아치 + 바닥선 −floor_t) — 정거장끼리 겹침 검사 본체"""
    from helper.box_piece import _convex_hull
    return _convex_hull(tunnel_section(cfg).lining)


def inner_chord(cfg, z: float) -> float:
    """높이 z(FL 기준)의 아치 내공 반폭 (FL 아래 = 인버트 끝 A, 내공 꼭대기 위 = 0)"""
    sec = tunnel_section(cfg)
    if z <= 0.0:
        return sec.half
    c = S.chord_at(sec.inner, z)
    return max(abs(c[0]), abs(c[1])) if c else 0.0


def check_tunnel(cfg):
    """터널 단면 검사: 아치 제원, 내공 박스(층마다 W × 내공 높이)가 아치 안, 아직 지원하지 않는 기능"""
    from config.station_config import TunnelParams
    st = cfg.station
    t = st.tunnel or TunnelParams()
    for label, v in (("위 원호 반경 R1", t.R1), ("위 원호 각", t.top_angle), ("옆 원호 반경 R2", t.R2),
                     ("옆 원호 각", t.r2_angle), ("라이닝 두께", t.ts)):
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValueError(f"터널 단면: {label}은(는) 0보다 커야 합니다 ({v})")
    if t.R2 >= t.R1:
        raise ValueError(f"터널 단면: 옆 원호 반경 R2({t.R2:g})는 위 원호 반경 R1({t.R1:g})보다 작아야 합니다")
    if t.top_angle >= 180.0:
        raise ValueError(f"터널 단면: 위 원호 각({t.top_angle:g}°)은 180° 미만이어야 합니다")
    if t.top_angle / 2.0 + t.r2_angle > 180.0 + _EPS:
        raise ValueError(f"터널 단면: 위 원호 각/2 + 옆 원호 각({t.top_angle / 2 + t.r2_angle:g}°)이 180° 를 넘어 "
                         "옆 원호가 바닥선 아래로 말려 들어갑니다")
    sec = tunnel_section(cfg)
    if sec.half <= 0:
        raise ValueError("터널 단면: 내공 바닥 폭이 0 이하입니다 (원호 각을 확인하세요)")
    for name, label in UNSUPPORTED:
        if getattr(cfg, name, None):
            raise ValueError(f"터널 단면 정거장은 아직 {label}을(를) 지원하지 않습니다 (다음 단계)")
    if any(getattr(x, "host", "") == "wall" for x in cfg.ext_evs):
        raise ValueError("터널 단면 정거장은 아직 본체 측벽 옆 외부 엘리베이터를 지원하지 않습니다 (다음 단계)")
    if st.trimmed:
        raise ValueError("터널 단면 정거장은 아직 층별 길이(시점·종점 줄임)를 지원하지 않습니다")
    if getattr(cfg, "induced_wall", None):
        raise ValueError(f"터널 단면 정거장에는 측벽이 없어 연결 개구부·환승통로를 붙일 수 없습니다 ({cfg.induced_wall[0][0]}) — 경사갱을 쓰세요")
    if getattr(cfg, "cuts", None):
        raise ValueError("터널 단면 정거장은 아직 관통 절단(다른 정거장과 겹침)을 지원하지 않습니다")
    for n in range(1, st.floors + 1):
        hw = st.width_at(n) / 2.0
        if hw > sec.half + _EPS:
            raise ValueError(f"터널 단면: {st.level_name(n)} 내공 폭({2 * hw:g}m)이 아치 내공 바닥 폭({2 * sec.half:.3f}m)보다 넓습니다")
        z0 = st.floor_level(n)
        z1 = z0 + st.clear_height(n)
        for p in ((-hw, z1), (hw, z1), (-hw, z0), (hw, z0)):
            if not _inside(sec.inner, p):
                c = S.chord_at(sec.inner, z1)
                w = f"{c[1] - c[0]:.3f}m" if c else "없음"
                raise ValueError(f"터널 단면: {st.level_name(n)} 내공 박스(폭 {2 * hw:g}m, 높이 {z0:g} ~ {z1:g}m)가 "
                                 f"아치 내공 밖으로 나갑니다 (그 높이의 아치 내공 폭 {w}) — 아치를 키우거나 층 높이·내공 폭을 줄이세요")
