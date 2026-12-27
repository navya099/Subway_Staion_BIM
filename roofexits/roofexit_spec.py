"""지붕 위 출입구 입력 (수직구 정거장 4단계-1 — 개착 대합실 천장 슬래브 위에 바로 놓는 외부출입구).

사용자 지정 (실무 일반도: 대합실 → 중층 슬래브 → 지상 두 번에 나눠 오르고, 위쪽 에스컬레이터는 평면에서 비스듬함):
- 외곽 = 벽 안쪽 면 꼭짓점 다각형 (정거장 s·t, 아무 모양), 벽 두께 일정
- 중층 슬래브 = 천장 슬래브 상면에서 mid_h 위 (상면 기준), 에스컬레이터·계단·외부 엘리베이터 자리는 자동으로 뚫림. 받침벽 = 선
- 아래쪽 에스컬레이터·계단 = 7.계단·8.ESC 의 보통 설비 (시작 층 = 최상층 → '중층' 도착, 천장 슬래브 개구부 자동)
- 위쪽 에스컬레이터·계단 = RoofLeg (위치 + 각도), 중층 → 출구 높이(지표 + top_h). 끝에서 외곽 벽까지 도착 슬래브, 벽은 출구 폭만큼 낮추고 앞마당
단순화: 외곽 벽 두께 일정, 캐노피·실내 마감·난간 없음 (다음 단계)
"""
import math
from dataclasses import dataclass, field
from typing import Optional

ESCALATOR, STAIR = "escalator", "stair"
LEG_KINDS = (ESCALATOR, STAIR)
MARGIN = 0.125                   # 에스컬레이터 묶음 양옆 여유 (폭을 비울 때)


@dataclass
class SupportWall:
    """중층 슬래브 받침벽 (중심선 두 점, 천장 슬래브 상면 ~ 중층 슬래브 하면)"""
    s0: float
    t0: float
    s1: float
    t1: float
    thick: float = 0.2


@dataclass
class RoofLeg:
    """중층 → 지상 에스컬레이터(여러 대 나란히) 또는 계단 1개.
    s, t: 에스컬레이터 = 하부 WP 가운데, 계단 = 첫 챌판 가운데. angle: 오르는 방향 (도, 0 = +s, 90 = +t, 반시계)
    width: 전체 폭 (None = 에스컬레이터 트러스 폭 합 + 여유 / 계단 1.75)"""
    kind: str = ESCALATOR
    s: float = 0.0
    t: float = 0.0
    angle: float = 0.0
    count: int = 1
    width: Optional[float] = None
    name: str = ""
    riser_max: float = 0.18
    tread: float = 0.30
    flight_rise_max: float = 3.0
    landing_len: float = 1.0
    forecourt: bool = True


@dataclass
class RoofExitSpec:
    """지붕 위 출입구 1개
    outline: 외곽 벽 안쪽 면 꼭짓점 [(s, t)] (3개 이상, 어느 방향으로 돌아도 됨), wall_t: 벽 두께,
    mid_h: 천장 슬래브 상면 ~ 중층 슬래브 상면, mid_t: 중층 슬래브 두께, parapet: 외곽 벽 윗면 (지표 위),
    top_h: 출구 바닥 (지표 위), landing_t: 도착 슬래브·그 앞 받침벽 두께, ground_el: 지표 (None = 정거장 공통),
    fc_length: 앞마당 길이"""
    name: str = ""
    outline: list = field(default_factory=list)
    wall_t: float = 0.4
    mid_h: float = 1.5
    mid_t: float = 0.2
    parapet: float = 0.9
    top_h: float = 0.3
    landing_t: float = 0.2
    ground_el: Optional[float] = None
    fc_length: float = 4.2
    supports: list = field(default_factory=list)      # SupportWall
    legs: list = field(default_factory=list)          # RoofLeg


def resolve_roof_exit_names(specs) -> list:
    names = [(x.name or "").strip() or f"RE{i}" for i, x in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"지붕 위 출입구 이름이 중복됩니다: {', '.join(dup)}")
    return names


def leg_names(name: str, spec) -> list:
    out, cnt = [], {ESCALATOR: 0, STAIR: 0}
    for g in spec.legs:
        cnt[g.kind] = cnt.get(g.kind, 0) + 1
        out.append((g.name or "").strip() or f"{name}_{'ES' if g.kind == ESCALATOR else 'ST'}{cnt[g.kind]}")
    dup = sorted({n for n in out if out.count(n) > 1})
    if dup:
        raise ValueError(f"지붕 위 출입구 {name}: 지상 구간 이름이 중복됩니다: {', '.join(dup)}")
    return out


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _simple(poly) -> bool:
    """변끼리 만나지 않는 다각형인가"""
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            c, d = poly[j], poly[(j + 1) % n]
            apart = any(max(a[k], b[k]) < min(c[k], d[k]) - 1e-9 or max(c[k], d[k]) < min(a[k], b[k]) - 1e-9 for k in (0, 1))
            if not apart and _cross(a, b, c) * _cross(a, b, d) <= 1e-12 and _cross(c, d, a) * _cross(c, d, b) <= 1e-12:   # 일직선 위 떨어진 변은 허용
                return False
    return True


def check_roof_exit_spec(spec, name: str):
    what = f"지붕 위 출입구 {name}"
    if len(spec.outline) < 3:
        raise ValueError(f"{what}: 외곽 꼭짓점은 3개 이상이어야 합니다 ({len(spec.outline)}개)")
    for p in spec.outline:
        if len(p) != 2 or not all(math.isfinite(v) for v in p):
            raise ValueError(f"{what}: 외곽 꼭짓점이 올바르지 않습니다 ({p!r})")
    n = len(spec.outline)
    for i in range(n):
        if math.dist(spec.outline[i], spec.outline[(i + 1) % n]) < 0.05:
            raise ValueError(f"{what}: 외곽 꼭짓점 {i + 1} 과 {(i + 1) % n + 1} 이(가) 너무 가깝습니다")
    if not _simple(spec.outline):
        raise ValueError(f"{what}: 외곽선이 스스로 만나거나 겹칩니다 (꼭짓점 순서를 확인하세요)")
    for label, v in (("벽 두께", spec.wall_t), ("중층 높이", spec.mid_h), ("중층 슬래브 두께", spec.mid_t),
                     ("도착 슬래브 두께", spec.landing_t), ("외곽 벽 높이(지표 위)", spec.parapet), ("출구 높이(지표 위)", spec.top_h)):
        if not v > 0:
            raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
    if spec.mid_h <= spec.mid_t:
        raise ValueError(f"{what}: 중층 높이({spec.mid_h:g}m)는 중층 슬래브 두께({spec.mid_t:g}m)보다 커야 합니다")
    if spec.parapet <= spec.top_h:
        raise ValueError(f"{what}: 외곽 벽 높이(지표 + {spec.parapet:g}m)는 출구 높이(지표 + {spec.top_h:g}m)보다 높아야 합니다")
    for k, w in enumerate(spec.supports, start=1):
        if not w.thick > 0 or math.dist((w.s0, w.t0), (w.s1, w.t1)) < 0.05:
            raise ValueError(f"{what}: 받침벽 {k} 의 길이·두께는 0보다 커야 합니다")
    for g in spec.legs:
        if g.kind not in LEG_KINDS:
            raise ValueError(f"{what}: 지상 구간 종류는 {', '.join(LEG_KINDS)} 중 하나여야 합니다 ({g.kind!r})")
        if g.kind == ESCALATOR and (not isinstance(g.count, int) or isinstance(g.count, bool) or not 1 <= g.count <= 6):
            raise ValueError(f"{what}: 에스컬레이터 대수는 1 ~ 6 이어야 합니다 ({g.count!r})")
        for label, v in (("폭", g.width if g.width is not None else 1.0), ("단높이 상한", g.riser_max), ("단너비", g.tread),
                         ("런 높이 상한", g.flight_rise_max), ("계단참 길이", g.landing_len)):
            if not v > 0:
                raise ValueError(f"{what}: 지상 구간 {label}은(는) 0보다 커야 합니다 ({v})")
        if g.landing_len < g.tread or g.flight_rise_max < 2 * g.riser_max:
            raise ValueError(f"{what}: 계단참 길이는 단너비 이상, 런 높이 상한은 단높이 상한의 2배 이상이어야 합니다")
