"""터널 단면 계산 — tunnel_designer(같은 작성자 저장소 test/tunnel_designer, core/geometry.py·models.py)의 NATM 아치 계산을 옮겨 옴.

원본과 같은 식·같은 표본(원호마다 POLYGON_ARC_POINTS 점)으로 계산하되 shapely·scipy 없이:
다각형 = 꼭짓점 목록, 면적 = 신발끈 공식, 근 찾기 = 이분법, 겹침 = 볼록 다각형 자르기(아치 내공은 볼록).
개착 Box 단면은 정거장 본체(벽·슬래브 엔진)가 이미 맡으므로 옮기지 않음.

단면 좌표: x = 가로(터널 중심 cx 기준, 오른쪽 +), y = 높이. 길이 m, 각도 도(°).
NATM 3심 아치: 위 원호(반경 R1, 중심 (cx, R1_Y), 꼭대기 각 top_angle) + 양옆 원호(반경 R2, 위 원호와 접함, r2_angle 만큼)
+ 양옆 원호 끝을 잇는 바닥선. FL = 바닥선 높이 − fl_to_culvert (원본 compute_fl).
라이닝(외곽) = 같은 중심에서 반경 + ts, 바닥 = 바닥선 − ts_slab (양옆 바깥 원호를 그 높이까지 늘림).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

ARC_SAMPLES = 1000          # SL 찾기 표본 (원본 ARC_SAMPLES)
POLYGON_ARC_POINTS = 100    # 원호 하나의 다각형 점 수 (원본 POLYGON_ARC_POINTS)
FL_TOLERANCE = 0.02


@dataclass
class ArchParams:
    R1: float = 7.166
    top_angle: float = 90.0
    R2: float = 5.54
    r2_angle: float = 69.0
    R1_Y: float = 1.572
    cx: float = 0.0
    label: str = "본선"
    show_lining: bool = True
    ts: float = 0.4              # 라이닝 두께
    ts_slab: float = 0.4         # 바닥(인버트) 슬래브 두께

    @property
    def r1_angles(self) -> tuple[float, float]:
        half = self.top_angle / 2.0
        return (90.0 + half, 90.0 - half)


@dataclass
class ArchGeometry:
    """원본 TunnelGeometry — polygon 대신 꼭짓점 목록 (반시계, 닫지 않음)"""
    a: ArchParams
    center_top: tuple
    left_center: tuple
    right_center: tuple
    top_start: tuple
    top_end: tuple
    left_end: tuple
    right_end: tuple
    inner: list                  # 내공 다각형
    area: float
    SL: float
    A: float
    top_of_tunnel: float
    lining_top_arc: tuple | None = None     # (중심, 반경, 시작 각, 끝 각)
    lining_left_arc: tuple | None = None
    lining_right_arc: tuple | None = None
    lining_bottom_line: tuple | None = None  # (왼쪽 끝점, 오른쪽 끝점)
    outer: list | None = None    # 외곽 다각형 (라이닝 바깥)

    @property
    def outer_area(self) -> float:
        return area(self.outer) if self.outer else 0.0

    @property
    def lining_area(self) -> float:
        """라이닝 = 외곽 − 내공 (내공은 외곽 안에 들어 있음)"""
        return self.outer_area - self.area if self.outer else 0.0

    @property
    def floor_y(self) -> float:
        """내공 바닥선 높이 (양옆 원호 끝)"""
        return self.left_end[1]


@dataclass
class MultiArchGeometry:
    arches: list
    total_area: float
    bbox: tuple
    layout: list


@dataclass
class OverlapInfo:
    has_overlap: bool
    pairs: list
    overlap_areas: list
    min_gap: float
    gap_details: list


@dataclass
class AlignResult:
    labels: list
    old_R1Y: list
    new_R1Y: list
    old_FL: list
    new_FL: list
    success: list
    target_FL: float


# ── 다각형 도우미 (shapely 대신) ──────────────────────────
def area(pts) -> float:
    """부호 없는 면적 (신발끈)"""
    return abs(signed_area(pts))


def signed_area(pts) -> float:
    n = len(pts)
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))


def bounds(pts) -> tuple:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _ccw(pts) -> list:
    pts = _dedupe(pts)
    return pts if signed_area(pts) >= 0 else pts[::-1]


def _dedupe(pts, eps=1e-12) -> list:
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append((float(p[0]), float(p[1])))
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) <= eps and abs(out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def clip_convex(subject, clip) -> list:
    """볼록 다각형 clip 으로 다각형 subject 를 자름 (Sutherland–Hodgman, 둘 다 반시계)"""
    out = list(subject)
    n = len(clip)
    for i in range(n):
        ax, ay = clip[i]
        bx, by = clip[(i + 1) % n]
        inside = lambda p: (bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax) >= -1e-12
        src, out = out, []
        if not src:
            break
        for j in range(len(src)):
            p, q = src[j], src[(j + 1) % len(src)]
            pin, qin = inside(p), inside(q)
            if pin:
                out.append(p)
            if pin != qin:
                dx, dy = q[0] - p[0], q[1] - p[1]
                den = (bx - ax) * dy - (by - ay) * dx
                if abs(den) > 1e-15:
                    t = -((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) / den
                    out.append((p[0] + t * dx, p[1] + t * dy))
    return out


def chord_at(pts, y: float) -> tuple | None:
    """수평선 y 와 다각형의 교차 x 구간 (볼록 다각형 — 가장 왼쪽·오른쪽), 없으면 None"""
    xs = []
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if (y0 - y) * (y1 - y) <= 0 and y0 != y1:
            xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        elif y0 == y1 == y:
            xs += [x0, x1]
    return (min(xs), max(xs)) if xs else None


# ── 원본 공통 유틸 ─────────────────────────────────────
def _polar(center, radius, deg):
    rad = math.radians(deg)
    return (center[0] + radius * math.cos(rad), center[1] + radius * math.sin(rad))


def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def find_side_center(top_center, top_radius, ang_left, ang_right, side_radius):
    left_pt = _polar(top_center, top_radius, ang_left)
    right_pt = _polar(top_center, top_radius, ang_right)
    dx_l, dy_l = _unit(top_center, left_pt)
    dx_r, dy_r = _unit(top_center, right_pt)
    return ((left_pt[0] - dx_l * side_radius, left_pt[1] - dy_l * side_radius),
            (right_pt[0] - dx_r * side_radius, right_pt[1] - dy_r * side_radius))


def find_end_point(center, radius, start_point, angle_deg):
    sa = math.degrees(math.atan2(start_point[1] - center[1], start_point[0] - center[0]))
    return _polar(center, radius, sa + angle_deg)


def normalize_arc(start_deg, end_deg):
    sweep = (end_deg - start_deg) % 360
    if sweep > 180:
        start_deg, end_deg = end_deg, start_deg
    if end_deg < start_deg:
        end_deg += 360
    return start_deg, end_deg


def arc_points(center, radius, start_deg, end_deg, num_points=POLYGON_ARC_POINTS) -> list:
    """원본 arc_to_linestring 의 점 (짧은 쪽 호, 작은 각 → 큰 각)"""
    s, e = normalize_arc(start_deg, end_deg)
    a0, a1 = math.radians(s), math.radians(e)
    return [(center[0] + radius * math.cos(a0 + (a1 - a0) * k / (num_points - 1)),
             center[1] + radius * math.sin(a0 + (a1 - a0) * k / (num_points - 1))) for k in range(num_points)]


def find_extreme_x_on_arc(center, radius, start_deg, end_deg):
    if end_deg < start_deg:
        end_deg += 360.0
    best_max, best_min = None, None
    for k in range(ARC_SAMPLES):
        a = math.radians(start_deg + (end_deg - start_deg) * k / (ARC_SAMPLES - 1))
        p = (center[0] + radius * math.cos(a), center[1] + radius * math.sin(a))
        if best_max is None or p[0] > best_max[0]:
            best_max = p
        if best_min is None or p[0] < best_min[0]:
            best_min = p
    return best_max, best_min


def _ring(left, top, right, bottom) -> list:
    """원본 좌표 순서: 왼쪽 호(아래 → 위), 위 호(왼 → 오), 오른쪽 호(위 → 아래), 바닥선"""
    coords = left[::-1] + top[::-1][1:] + right[::-1][1:] + bottom[::-1][1:]
    return _ccw(coords)


# ── 단일 아치 ────────────────────────────────────────
def compute_geometry_from_arch(a: ArchParams, FL: float = 0.0, ts: float | None = None,
                               ts_slab: float | None = None, show_lining: bool | None = None) -> ArchGeometry:
    """원본 compute_geometry_from_arch (라이닝 인자를 비우면 ArchParams 값)"""
    ts = a.ts if ts is None else ts
    ts_slab = a.ts_slab if ts_slab is None else ts_slab
    show_lining = a.show_lining if show_lining is None else show_lining
    center_top = (a.cx, a.R1_Y)
    a_left, a_right = a.r1_angles
    left_center, right_center = find_side_center(center_top, a.R1, a_left, a_right, a.R2)
    top_start = _polar(center_top, a.R1, a_left)
    top_end = _polar(center_top, a.R1, a_right)
    left_end = find_end_point(left_center, a.R2, top_start, a.r2_angle)
    right_end = find_end_point(right_center, a.R2, top_end, -a.r2_angle)

    left_arc = arc_points(left_center, a.R2, a_left, a_left + a.r2_angle)
    top_arc = arc_points(center_top, a.R1, a_left, a_right)
    right_arc = arc_points(right_center, a.R2, a_right - a.r2_angle, a_right)
    bottom = [left_arc[-1], right_arc[-1]]
    inner = _ring(left_arc, top_arc, right_arc, bottom)
    _, sl_pt = find_extreme_x_on_arc(left_center, a.R2, a_left, a_left + a.r2_angle)

    g = ArchGeometry(a=a, center_top=center_top, left_center=left_center, right_center=right_center,
                     top_start=top_start, top_end=top_end, left_end=left_end, right_end=right_end,
                     inner=inner, area=area(inner), SL=sl_pt[1], A=abs(left_end[0] - a.cx),
                     top_of_tunnel=a.R1_Y + a.R1 - FL)
    if show_lining and ts > 0:
        target_y = left_end[1] - ts_slab
        lr = a.R2 + ts
        ang_start_L = math.degrees(math.atan2(top_start[1] - left_center[1], top_start[0] - left_center[0]))
        dy = target_y - left_center[1]
        ang_end_L = math.degrees(math.atan2(dy, -math.sqrt(lr ** 2 - dy ** 2))) if abs(dy) <= lr \
            else ang_start_L + a.r2_angle
        ang_start_R = math.degrees(math.atan2(top_end[1] - right_center[1], top_end[0] - right_center[0]))
        dy_r = target_y - right_center[1]
        ang_end_R = math.degrees(math.atan2(dy_r, math.sqrt(lr ** 2 - dy_r ** 2))) if abs(dy_r) <= lr \
            else ang_start_R - a.r2_angle
        p_bot_L, p_bot_R = _polar(left_center, lr, ang_end_L), _polar(right_center, lr, ang_end_R)
        g.lining_top_arc = (center_top, a.R1 + ts, a_right, a_left)
        g.lining_left_arc = (left_center, lr, ang_start_L, ang_end_L)
        g.lining_right_arc = (right_center, lr, ang_start_R, ang_end_R)
        g.lining_bottom_line = (p_bot_L, p_bot_R)
        g.outer = _ring(arc_points(left_center, lr, ang_start_L, ang_end_L),
                        arc_points(center_top, a.R1 + ts, a_right, a_left),
                        arc_points(right_center, lr, ang_start_R, ang_end_R), [p_bot_L, p_bot_R])
    return g


def compute_fl_for_arch(a: ArchParams) -> float:
    """내공 바닥선 높이 (양옆 원호 끝)"""
    a_left, a_right = a.r1_angles
    center_top = (a.cx, a.R1_Y)
    left_center, _ = find_side_center(center_top, a.R1, a_left, a_right, a.R2)
    top_start = _polar(center_top, a.R1, a_left)
    return find_end_point(left_center, a.R2, top_start, a.r2_angle)[1]


def compute_fl(a: ArchParams, fl_to_culvert: float) -> float:
    """원본 compute_fl: FL = 바닥선 − fl_to_culvert"""
    return compute_fl_for_arch(a) - fl_to_culvert


def _bisect(f, lo, hi, tol=1e-10, maxiter=200):
    """f(lo) ≤ 0 ≤ f(hi) 인 구간의 근 (원본 brentq 대신)"""
    flo = f(lo)
    for _ in range(maxiter):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if (fm <= 0) == (flo <= 0):
            lo, flo = mid, fm
        else:
            hi = mid
        if hi - lo < tol * 0.5:
            break
    return 0.5 * (lo + hi)


def fit_arch_R1_Y_to_FL(a: ArchParams, target_floor_y: float, fl_to_culvert: float,
                        tol: float = 1e-10, bounds_: tuple = (-20.0, 30.0)) -> tuple:
    """FL 이 target_floor_y 가 되는 R1_Y (바닥선 = R1_Y + 상수라 f 는 단조 증가) → (R1_Y, 성공)"""
    target = target_floor_y + fl_to_culvert
    f = lambda y: compute_fl_for_arch(replace(a, R1_Y=y)) - target
    lo, hi = bounds_
    if f(lo) > 0 or f(hi) < 0:
        return a.R1_Y, False
    return float(_bisect(f, lo, hi, tol)), True


# ── 다중 아치 ────────────────────────────────────────
def arch_half_width(a: ArchParams) -> float:
    g = compute_geometry_from_arch(a, show_lining=False)
    return max(abs(g.left_end[0] - a.cx), abs(g.right_end[0] - a.cx))


def layout_2arch(arches, pillar_w):
    assert len(arches) == 2
    offset = arch_half_width(arches[0]) + pillar_w / 2
    return [replace(arches[0], cx=-offset, label="좌선"), replace(arches[1], cx=+offset, label="우선")]


def layout_3arch(central, left, right, gap_L, gap_R):
    hw_c, hw_l, hw_r = arch_half_width(central), arch_half_width(left), arch_half_width(right)
    return [replace(central, cx=0.0, label="중앙"),
            replace(left, cx=-(hw_c + gap_L + hw_l), label="좌선"),
            replace(right, cx=+(hw_c + gap_R + hw_r), label="우선")]


def compute_multi_arch(arches: list, kind: str, pillar_w: float = 1.0, gap_L: float = 0.5,
                       gap_R: float = 0.5, FL: float = 0.0) -> MultiArchGeometry:
    """kind = '2arch' (arches 2개) | '3arch' (중앙·왼쪽·오른쪽)"""
    if kind == "2arch":
        layout = layout_2arch(arches, pillar_w)
    elif kind == "3arch":
        assert len(arches) == 3
        layout = layout_3arch(arches[0], arches[1], arches[2], gap_L, gap_R)
    else:
        raise ValueError("2arch 또는 3arch 만 지원")
    geoms = [compute_geometry_from_arch(a, FL=FL) for a in layout]
    bs = [bounds(g.inner) for g in geoms]
    return MultiArchGeometry(arches=geoms, total_area=sum(g.area for g in geoms),
                             bbox=(min(b[0] for b in bs), min(b[1] for b in bs),
                                   max(b[2] for b in bs), max(b[3] for b in bs)), layout=layout)


def check_multi_arch_overlap(mg: MultiArchGeometry, tol: float = 0.0) -> OverlapInfo:
    """내공끼리 겹침 면적·이웃 간격 (원본 — 내공이 볼록이라 볼록 자르기로 교집합)"""
    n = len(mg.arches)
    pairs, areas = [], []
    for i in range(n):
        for j in range(i + 1, n):
            cut = clip_convex(mg.arches[i].inner, mg.arches[j].inner)
            ar = area(cut) if len(cut) >= 3 else 0.0
            if ar > tol:
                pairs.append((i, j))
                areas.append(ar)
    order = sorted(range(n), key=lambda k: mg.arches[k].a.cx)
    gaps = []
    for a, b in zip(order, order[1:]):
        gi, gj = mg.arches[a], mg.arches[b]
        gaps.append((a, b, min(bounds(gj.inner)[0] - bounds(gi.inner)[2], gj.left_end[0] - gi.right_end[0])))
    return OverlapInfo(has_overlap=bool(pairs), pairs=pairs, overlap_areas=areas,
                       min_gap=min((g for _, _, g in gaps), default=float("inf")), gap_details=gaps)


def align_multi_arch_fl(arches: list, fl_to_culvert: float, reference_idx: int = 0) -> AlignResult:
    """모든 아치의 FL 을 기준 아치에 맞춤 (R1_Y 조정)"""
    target_FL = compute_fl_for_arch(arches[reference_idx]) - fl_to_culvert
    r = AlignResult([], [], [], [], [], [], target_FL)
    for a in arches:
        r.labels.append(a.label)
        r.old_R1Y.append(a.R1_Y)
        r.old_FL.append(compute_fl_for_arch(a) - fl_to_culvert)
        y, ok = fit_arch_R1_Y_to_FL(a, target_FL, fl_to_culvert)
        r.new_R1Y.append(y)
        r.success.append(ok)
        r.new_FL.append(compute_fl_for_arch(replace(a, R1_Y=y)) - fl_to_culvert)
    return r
