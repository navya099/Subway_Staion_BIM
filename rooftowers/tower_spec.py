"""지붕 위 환기탑 입력 (통합환기수직구 4단계-3 의 2단계, 사용자 지정 — 실무 통합환기수직구 #15·#16 본선환기구).

본체 천장 슬래브 위에 바로 서서 지표 위로 나오는 콘크리트 탑. 칸 묶음(가로 × 세로 격자)마다 천장 슬래브에 같은 크기의 개구부가
자동으로 뚫림. 옆으로 옮김(shift)을 주면 천장 슬래브 위에 낮은 방(chamber)을 만들어 그 끝에서 탑이 올라감.
"""
import dataclasses
from typing import Optional

AXES = ("s", "t")


@dataclasses.dataclass
class RoofTowerSpec:
    """지붕 위 환기탑 1개 (정거장 로컬 좌표)

    Attributes:
        s / t: 천장 슬래브 개구부(칸 묶음) 가운데 (m)
        cells_s / cells_t: s 방향·t 방향 칸 내공 목록 (m, 좌표가 작은 쪽부터) — 칸 = 두 목록의 격자
        part_t: 칸 사이 벽 두께
        wall_t: 둘레 벽 두께 (아래쪽)
        top_wall_t: 지표 부근 둘레 벽 두께 (None = wall_t 그대로). 안쪽 면은 고정, 바깥면이 줄어듦
        thin_depth: 얇은 벽이 시작하는 깊이 (지표 아래 m), taper_h: 그 바로 아래 바깥면이 비스듬히 줄어드는 높이 (0 = 직각 턱)
        rise: 탑 윗면의 지표 위 높이
        shift / shift_axis: 탑을 개구부에서 옆으로 옮기는 거리 (부호 = 방향, 0 = 바로 위)와 축
        chamber_h / chamber_roof_t: 옮길 때 아래 방의 내공 높이·지붕 두께 (칸 사이 벽은 옮기는 방향으로 이어짐)
        grill: 탑 윗면 칸마다 금속 그릴 (치수는 환기구와 같은 뜻)
        ground_el: 지표 EL (None = 정거장 공통)
        name: 비우면 VT + 일련번호
    """
    s: float = 10.0
    t: float = 0.0
    cells_s: list = dataclasses.field(default_factory=lambda: [2.5])
    cells_t: list = dataclasses.field(default_factory=lambda: [3.0, 2.5, 3.0])
    part_t: float = 0.2
    wall_t: float = 0.4
    top_wall_t: Optional[float] = 0.25
    thin_depth: float = 1.0
    taper_h: float = 0.3
    rise: float = 0.5
    shift: float = 0.0
    shift_axis: str = "s"
    chamber_h: float = 2.5
    chamber_roof_t: float = 0.4
    grill: bool = True
    grill_t: float = 0.1
    grill_frame: float = 0.1
    grill_bar: float = 0.03
    grill_gap: float = 0.1
    ground_el: Optional[float] = None
    name: str = ""


def resolve_tower_names(specs: list) -> list:
    names = [sp.name.strip() or f"VT{i}" for i, sp in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"환기탑 이름이 중복됩니다: {', '.join(dup)}")
    return names


def check_wall(what: str, wall_t, top_wall_t, thin_depth, taper_h):
    """둘레 벽 두께 변화 (환기탑·계단 지상 출구 공통)"""
    if not wall_t > 0:
        raise ValueError(f"{what}: 벽 두께는 0보다 커야 합니다 ({wall_t})")
    if top_wall_t is not None and not 0 < top_wall_t <= wall_t + 1e-9:
        raise ValueError(f"{what}: 지표 부근 벽 두께({top_wall_t})는 0보다 크고 아래쪽 벽 두께({wall_t}) 이하여야 합니다")
    for label, v in (("얇은 벽 시작 깊이", thin_depth), ("두께 변화 높이", taper_h)):
        if not v >= 0:
            raise ValueError(f"{what}: {label}은(는) 0 이상이어야 합니다 ({v})")


def check_tower_spec(sp, name: str):
    what = f"환기탑 {name}"
    if not isinstance(sp, RoofTowerSpec):
        raise ValueError(f"{what}: 제원 형식이 올바르지 않습니다 ({sp!r})")
    for label, v in (("s 방향 칸", sp.cells_s), ("t 방향 칸", sp.cells_t)):
        if not isinstance(v, (list, tuple)) or not v or any(not c > 0 for c in v):
            raise ValueError(f"{what}: {label} 크기는 0보다 큰 값이 하나 이상 있어야 합니다 ({v})")
    check_wall(what, sp.wall_t, sp.top_wall_t, sp.thin_depth, sp.taper_h)
    if len(sp.cells_s) * len(sp.cells_t) > 1 and not sp.part_t > 0:
        raise ValueError(f"{what}: 칸 사이 벽 두께는 0보다 커야 합니다 ({sp.part_t})")
    if not sp.rise >= 0:
        raise ValueError(f"{what}: 지표 위 높이는 0 이상이어야 합니다 ({sp.rise})")
    if sp.shift_axis not in AXES:
        raise ValueError(f"{what}: 옮기는 축은 s 또는 t 여야 합니다 ({sp.shift_axis!r})")
    if abs(sp.shift) > 1e-9:
        for label, v in (("아래 방 내공 높이", sp.chamber_h), ("아래 방 지붕 두께", sp.chamber_roof_t)):
            if not v > 0:
                raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
    if sp.grill:
        for label, v in (("그릴 두께", sp.grill_t), ("그릴 테두리", sp.grill_frame), ("그릴 살 폭", sp.grill_bar),
                         ("그릴 살 간격", sp.grill_gap)):
            if not v > 0:
                raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
        if min(list(sp.cells_s) + list(sp.cells_t)) <= 2.0 * sp.grill_frame + 1e-9:
            raise ValueError(f"{what}: 칸이 그릴 테두리({sp.grill_frame:g}m) 양쪽보다 좁습니다")
