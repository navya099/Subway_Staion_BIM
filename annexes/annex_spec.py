"""부속 박스(본체 밖 구조물 — 외부 화장실·기계실 등) 입력.

박스 = 곧은 RC 박스(내공 길이 × 깊이 × 층 높이들, 벽·슬래브 두께) + 붙는 면의 출입 개구부. 박스 안은 작은 정거장처럼
실·문·마감·천장 기구를 그대로 씀 (실은 박스 좌표: s = 0 ~ length 붙는 면을 따라, t = −width/2(붙는 면 쪽) ~ +width/2, 층 = 본체 층 번호).

위치 기준 host:
- 'wall' : 본체 측벽 바깥에 붙음 (박스 자기 벽 — 본체 벽과 따로). floor = 붙는 층, s = 개구부 중심 측점(정거장 로컬), side = +1(+t 측벽) / −1,
  개구부 open_w × open_h 를 본체 벽과 박스 벽에 함께 뚫음
- 'passage' : 출구통로 끝에 붙음 (통로 끝 = 박스 벽 바깥면, 박스는 통로에 직각으로 놓임). host_name = 통로 이름(하나뿐이면 비움),
  개구부 = 통로 내공 (통로는 끝 폐합·출입구 없이, 마지막 구간 수평)
shift = 붙는 면을 따라 개구부 중심에서 박스 중심까지 (박스 s 방향 +), 0 = 가운데.
"""
import dataclasses
import math

HOSTS = ("wall", "passage")


@dataclasses.dataclass
class AnnexSpec:
    name: str = ""
    host: str = "wall"
    floor: int = 1
    s: float = 0.0
    side: int = 1
    host_name: str = ""
    length: float = 12.0
    width: float = 8.0
    heights: list = dataclasses.field(default_factory=lambda: [4.5])
    wall_t: float = 0.6
    floor_t: float = 0.6
    mid_t: float = 0.5
    roof_t: float = 0.6
    shift: float = 0.0
    open_w: float = 2.0
    open_h: float = 2.5
    default_use: str = "화장실"
    rooms: list = dataclasses.field(default_factory=list)          # RoomSpec (박스 좌표 s·t, 층 = 본체 층 번호)

    @property
    def floors(self) -> int:
        return len(self.heights)


def annex_names(specs) -> list:
    return [(sp.name or "").strip() or f"ANX{i}" for i, sp in enumerate(specs, start=1)]


def check_annex(sp: AnnexSpec, name: str):
    w = f"부속 박스 {name}"
    if sp.host not in HOSTS:
        raise ValueError(f"{w}: 위치 기준은 {', '.join(HOSTS)} 중 하나여야 합니다 ({sp.host!r})")
    for label, v in (("내공 길이", sp.length), ("내공 깊이", sp.width), ("벽 두께", sp.wall_t), ("바닥 슬래브 두께", sp.floor_t),
                     ("천장 슬래브 두께", sp.roof_t), ("중간 슬래브 두께", sp.mid_t)):
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValueError(f"{w}: {label}은(는) 0보다 커야 합니다 ({v!r})")
    if not isinstance(sp.heights, (list, tuple)) or not sp.heights or not all(isinstance(h, (int, float)) and h > 0 for h in sp.heights):
        raise ValueError(f"{w}: 층 높이는 0보다 큰 값 하나 이상이어야 합니다 ({sp.heights!r})")
    if sp.host == "wall" and sp.side not in (1, -1):
        raise ValueError(f"{w}: 붙는 쪽은 +1(왼쪽 +t) 또는 −1 이어야 합니다 ({sp.side!r})")
    if sp.host == "wall" and not (sp.open_w > 0 and sp.open_h > 0):
        raise ValueError(f"{w}: 개구부 폭·높이는 0보다 커야 합니다")
    if not (sp.default_use or "").strip():
        raise ValueError(f"{w}: 기본 실 용도를 입력하세요")
