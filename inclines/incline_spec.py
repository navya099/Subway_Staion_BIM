"""경사갱 입력: 깊은 터널 정거장(승강장)과 개착 정거장(대합실)을 잇는 에스컬레이터 경사 터널.

사용자 지정: 정거장 두 개 + 연결 (환승통로처럼 — 개착 정거장에 넣고 상대 = 터널 정거장), 단면 = 상부 아치 + 연직 벽(직각) + 평평한
바닥, 안 = 에스컬레이터만, 아래 끝 = 터널 라이닝 옆면 개구부, 위 끝 = 개착 정거장 측벽 또는 단부벽 (경사갱 축이 처음 닿는 벽, 자동),
아치 기본 = 반원 (반경 = 내공 폭 / 2, 더 크게 주면 낮은 아치).
입력 방식 두 가지 (사용자 지정): 측점 직각(상대 측점 s/sta + 쪽 → 그 측점 직각으로 곧게) | 경로(path = 평면 꺾임점, 양 끝 자동 직각 —
아래 끝 = 첫 꺾임점에서 터널 선형에 내린 수선의 발, 위 끝 = 마지막 꺾임점에서 이 정거장 벽으로 직각, 꺾임은 수평 구간에서 연귀,
에스컬레이터는 esc_segment 구간 하나).
"""
import math
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class InclineSpec:
    """경사갱 1개 (개착 정거장 cfg.inclines).
    target / target_floor: 상대 터널 정거장 이름·층 (아래 끝 걷는 면 = 그 층 FL), side / s: 상대 라이닝 쪽(+1 = +t)·측점(상대 로컬 s,
    GUI 는 STA = sta 필드) — 경사갱 축 = 그 측점의 선형 직각 방향(바깥쪽), floor: 이 정거장(위 끝) 층.
    inner_width: 내공 폭, wall_h: 걷는 면 ~ 아치 시작선(벽 높이, 에스컬레이터 머리 높이 이상), arch_r: 아치 반경(None = 반원),
    lining_t: 벽·아치 두께, floor_t: 바닥 두께, escalator_count: 에스컬레이터 대수(나란히 붙임, 0 = 에스컬레이터 없는 연결통로 —
    걷는 면이 에스컬레이터 구간에서 직선으로 오르내림), lower_margin: 상대 라이닝 바깥면 ~
    트러스 하단 끝, top_margin: 트러스 상단 끝 ~ 위 끝 벽 최소 여유"""
    name: str = ""
    target: str = ""
    target_floor: int = 1
    side: int = 1
    s: float = 0.0
    floor: int = 1
    inner_width: float = 5.0
    wall_h: float = 3.0
    arch_r: Optional[float] = None
    lining_t: float = 0.6
    floor_t: float = 0.6
    escalator_count: int = 2
    esc_angle_deg: float = 30.0
    lower_margin: float = 1.0
    top_margin: float = 1.0
    sta: Optional[float] = None          # 상대 측점을 절대 STA 로 (주면 s 대신 — GUI 입력, 상대 정거장 시점 STA 로 바꿈)
    path: list = field(default_factory=list)   # 경로 방식: 꺾임점 [PathVertex(STATION = 이 정거장 (s, t) | WORLD = (X, Y))], 비우면 측점 직각
    esc_segment: int = 0                 # 경로 방식: 에스컬레이터가 놓이는 구간 (0 = 터널 쪽 첫 구간 … len(path) = 이 정거장 쪽 마지막)
    finish: str = ""                     # 실내 마감 종류 (마감표 이름, 비우면 '통로' — 마감을 켰을 때)

    @property
    def radius(self) -> float:
        return self.inner_width / 2.0 if self.arch_r is None else float(self.arch_r)


def incline_names(specs: list) -> list:
    """경사갱 이름 (비우면 IS + 순번)"""
    return [(sp.name or "").strip() or f"IS{k}" for k, sp in enumerate(specs, start=1)]


def check_incline_spec(sp, what: str):
    if not isinstance(sp, InclineSpec):
        raise ValueError(f"{what}: 형식이 올바르지 않습니다 ({sp!r})")
    for label, v in (("내공 폭", sp.inner_width), ("벽 높이", sp.wall_h), ("라이닝 두께", sp.lining_t), ("바닥 두께", sp.floor_t),
                     ("경사각", sp.esc_angle_deg)):
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
    for label, v in (("하부 여유", sp.lower_margin), ("상부 여유", sp.top_margin)):
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0):
            raise ValueError(f"{what}: {label}는 0 이상이어야 합니다 ({v})")
    if sp.arch_r is not None and not (isinstance(sp.arch_r, (int, float)) and sp.arch_r >= sp.inner_width / 2.0 - 1e-9):
        raise ValueError(f"{what}: 아치 반경({sp.arch_r})은 내공 폭/2({sp.inner_width / 2:g}m) 이상이어야 합니다 (비우면 반원)")
    if sp.sta is not None and not (isinstance(sp.sta, (int, float)) and math.isfinite(sp.sta)):
        raise ValueError(f"{what}: 상대 STA 가 올바르지 않습니다 ({sp.sta!r})")
    if sp.side not in (1, -1):
        raise ValueError(f"{what}: 상대 라이닝 쪽은 +1(+t) 또는 -1(-t)이어야 합니다")
    if not isinstance(sp.escalator_count, int) or not 0 <= sp.escalator_count <= 6:
        raise ValueError(f"{what}: 에스컬레이터 대수는 0 ~ 6 이어야 합니다 (0 = 에스컬레이터 없는 연결통로) ({sp.escalator_count!r})")
    if not 10.0 <= sp.esc_angle_deg <= 35.0:
        raise ValueError(f"{what}: 경사각은 10 ~ 35° 이어야 합니다 ({sp.esc_angle_deg:g})")
    if sp.path:
        from passages.passage_spec import STATION, WORLD, PathVertex
        for i, v in enumerate(sp.path, start=1):
            if not isinstance(v, PathVertex) or v.mode not in (STATION, WORLD) or not all(
                    isinstance(x, (int, float)) and math.isfinite(x) for x in (v.x, v.y)):
                raise ValueError(f"{what}: 경로 꼭짓점 {i} 이(가) 올바르지 않습니다 ({v!r})")
        if not isinstance(sp.esc_segment, int) or not 0 <= sp.esc_segment <= len(sp.path):
            raise ValueError(f"{what}: 에스컬레이터 구간 {sp.esc_segment + 1 if isinstance(sp.esc_segment, int) else sp.esc_segment} 이(가) "
                             f"경로 구간(1 ~ {len(sp.path) + 1}) 밖입니다")
