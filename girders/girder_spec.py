"""보강 거더(슬래브 아래 보) 입력.

GirderSpec = 직접 입력 거더 1개: 슬래브 번호(1 ~ 층수 — 그 슬래브 하면에 매달림, 0 = 바닥 슬래브는 불가), 축선 두 점 (s, t)
(s 방향 또는 t 방향만), 폭 × 깊이(슬래브 하면 아래 깊이 — 슬래브 두께 제외).
GirderSettings = 계단·에스컬레이터 자동 오프닝 둘레 자동 거더 (가장자리마다 바깥에 폭 × 깊이, 모델 기본 끔).
"""
from dataclasses import dataclass


@dataclass
class GirderSpec:
    slab: int = 1
    s0: float = 0.0
    t0: float = 0.0
    s1: float = 1.0
    t1: float = 0.0
    width: float = 0.6
    depth: float = 0.6
    name: str = ""


@dataclass
class GirderSettings:
    auto: bool = False               # 계단·ESC 자동 오프닝 둘레 자동 거더
    stairs: bool = True
    escalators: bool = True
    width: float = 0.6
    depth: float = 0.6               # 슬래브 하면 아래 깊이

    def check(self):
        if not (self.width > 0 and self.depth > 0):
            raise ValueError(f"자동 거더: 폭·깊이는 0 보다 커야 합니다 ({self.width:g} × {self.depth:g})")


def girder_drop(cfg, kind: str) -> float:
    """자동 오프닝 머리 높이 기준을 낮출 깊이: 자동 거더를 켜고 그 종류(stairs | escalators)에 쓰면 거더 깊이, 아니면 0
    — 입구 쪽 가장자리 거더 아래에서도 머리 높이가 남도록 오프닝을 그만큼 길게 뚫음 (제연경계벽 head_drop 과 같은 방식)"""
    gs = getattr(cfg, "girder_settings", None)
    if gs is None or not gs.auto or not getattr(gs, kind, False):
        return 0.0
    return gs.depth
