import dataclasses
from typing import Optional


SIDE, START, END = "side", "start", "end"            # 붙는 벽: 측벽 | 시점 단부벽 | 종점 단부벽
ALIGNS = ("left", "center", "right")                 # 끝 탑 자리 (덕트 진행방향 기준)


@dataclasses.dataclass
class EndTower:
    """덕트 끝 탑: 덕트 끝 부분의 천장 슬래브를 칸마다 뚫고 그 위에 세우는 환기탑 (상단 = 지표 EL + VentSpec.protrusion).
    경로 마지막 꼭짓점 = 덕트 끝 내공면 (그 바깥에 끝 벽), 맨 끝 칸의 먼 변 = 덕트 끝 내공면.

    Attributes:
        cells_u: 덕트 진행방향 칸 내공 크기 (본체 쪽부터)
        cells_v: 덕트 폭 방향 칸 내공 크기 (오른쪽부터)
        align: 폭 방향 자리 — 덕트(확폭하면 확폭한) 내공의 왼쪽 면 | 가운데 | 오른쪽 면에 맞춤
        wide: 덕트 끝 부분을 align 쪽으로 넓히는 폭 (0 = 없음, 가운데는 못 넓힘)
        wide_len: 넓어진 내공의 길이 (덕트 끝에서, None = 칸 묶음 길이)
        part_t: 칸 사이 벽 두께
        wall_t / top_wall_t / thin_depth / taper_h: 둘레 벽 두께, 지표 부근 두께(None = 그대로), 얇은 벽이 시작하는 지표 아래 깊이,
            두께가 변하는 높이 (지붕 위 환기탑과 같음 — 안쪽 면 고정)
        grill: 상단 그릴
    """
    cells_u: list = dataclasses.field(default_factory=lambda: [3.0, 3.0, 3.0])
    cells_v: list = dataclasses.field(default_factory=lambda: [2.5])
    align: str = "left"
    wide: float = 0.0
    wide_len: Optional[float] = None
    part_t: float = 0.2
    wall_t: float = 0.4
    top_wall_t: Optional[float] = 0.25
    thin_depth: float = 1.0
    taper_h: float = 0.3
    grill: bool = True

    @property
    def length(self) -> float:
        """칸 묶음의 진행방향 길이"""
        return sum(self.cells_u) + self.part_t * (len(self.cells_u) - 1)

    @property
    def width(self) -> float:
        return sum(self.cells_v) + self.part_t * (len(self.cells_v) - 1)


@dataclasses.dataclass
class VentSpec:
    """환기구 1개의 입력 제원. 출구통로와 같은 경로(중심선 폴리선) 입력에 연속박스(n련) 단면, 수직구, 끝 그릴.

    - 경로·접합부 규칙은 출구통로와 같다: 첫 꼭짓점 = floor 층 외벽 바깥면 위 접합점, 첫 구간은 본체에 직각,
      꼭짓점 높이(z) = 덕트 바닥 상면(첫 꼭짓점은 비우면 FL). 평면 꺾임은 임의 각도 연귀, 그 앞뒤는 수평.
      본체 측벽에는 칸마다 칸 크기의 오프닝이 뚫린다 (중벽 자리는 벽이 남음).
    - **수직 구간**: 평면 위치가 같고 높이만 다른 연속 두 꼭짓점 (위로만). 아래 덕트는 끝을 막고(끝 벽)
      천장 슬래브에 칸마다 구멍을 내어 그 위에 수직구를 세운다. 수직구 평면 = 아래 덕트 방향으로 깊이 shaft_depth,
      덕트와 같은 칸·중벽 배치, 수직 꼭짓점이 수직구 내공 중심. 수직구 위로 덕트가 이어지면(경로 중간)
      위 덕트는 아래 덕트와 평면에서 같은 선(같은 방향 또는 반대 방향)이어야 하고, 시작을 막고 바닥 슬래브에 구멍을 낸다.
      수직 구간 앞뒤 덕트 구간은 수평이어야 한다. 위 덕트의 바닥 높이 = 수직 구간 끝 꼭짓점 높이.
    - **그릴**(금속): 경로 마지막 끝면, 칸마다 1개 (테두리 + 일정 간격 살). 마지막이 수직구면 상단 수평 그릴
      (윗면 = 마지막 꼭짓점 높이), 덕트면 끝 단면의 연직 그릴(덕트 끝은 막지 않음).

    Attributes:
        floor: 환기구가 붙는 층 (1 = 최하층)
        path: passages.passage_spec.PathVertex 목록 (2개 이상, 출구통로와 같은 형식)
        cells: 련 수 (칸 개수, 1 이상. 실무 4~6련)
        cell_width / cell_height: 칸 내공 폭 / 높이 (m, 모든 칸 같음)
        wall_t / mid_wall_t: 바깥 벽 / 칸 사이 중벽 두께 (m). 수직구의 앞·뒤 벽도 wall_t
        floor_t / roof_t: 바닥 / 천장 슬래브 두께 (m)
        haunch_w / haunch_h: 칸마다 상부 헌치 수평 / 연직 크기 (m, 0 이면 없음)
        shaft_depth: 수직구 칸 내공 깊이 (아래 덕트 방향, m). None 이면 cell_height (덕트 단면을 눕힌 크기)
        grill_t / grill_frame / grill_bar / grill_gap: 그릴 두께, 테두리 폭, 살 폭, 살 사이 간격 (m)
        protrusion: 지상 돌출 높이 (m) — 수직구로 끝나는 환기구의 상단(그릴 윗면) = 정거장 지표 EL + 이 값.
            마지막 꼭짓점 높이를 비우면 이 높이로 정하고, 값을 주면 같아야 한다 (지표 EL 이 있을 때)
        wall: 붙는 벽 — side(측벽) | start / end (시점 / 종점 단부벽: 첫 꼭짓점은 t 만 쓰고 s 는 단부벽 바깥면 자동)
        tower: 덕트 끝 탑 EndTower (None = 없음). 1련, 마지막 구간은 수평 덕트 (마지막 높이를 비우면 앞 꼭짓점과 같음)
        lean_t / lean_ext: 덕트 바닥 아래 버림 콘크리트 두께(0 = 없음) / 외곽 밖으로 내민 폭 (첫 수직구 앞까지)
        name: 비우면 VS + 일련번호
    """
    floor: int = 1
    path: list = dataclasses.field(default_factory=list)
    cells: int = 4
    cell_width: float = 2.5
    cell_height: float = 3.0
    wall_t: float = 0.6
    mid_wall_t: float = 0.4
    floor_t: float = 0.6
    roof_t: float = 0.6
    haunch_w: float = 0.3
    haunch_h: float = 0.3
    shaft_depth: Optional[float] = None
    grill_t: float = 0.1
    grill_frame: float = 0.1
    grill_bar: float = 0.03
    grill_gap: float = 0.1
    protrusion: float = 2.0
    wall: str = SIDE
    tower: Optional[EndTower] = None
    lean_t: float = 0.0
    lean_ext: float = 0.15
    name: str = ""

    @property
    def inner_width(self) -> float:
        """연속박스 내공 전체 폭 = 칸 폭 × 련 수 + 중벽 × (련 수 − 1)"""
        return self.cells * self.cell_width + (self.cells - 1) * self.mid_wall_t

    @property
    def half_in(self) -> float:
        return self.inner_width / 2.0

    @property
    def half_out(self) -> float:
        return self.half_in + self.wall_t

    @property
    def depth(self) -> float:
        return self.cell_height if self.shaft_depth is None else self.shaft_depth

    def cell_ranges(self) -> list:
        """칸별 v 구간 (v = 진행방향 왼쪽 +, 오른쪽(−v) 칸부터)"""
        a, step = self.half_in, self.cell_width + self.mid_wall_t
        return [(-a + k * step, -a + k * step + self.cell_width) for k in range(self.cells)]

    def mid_ranges(self) -> list:
        """중벽별 v 구간"""
        return [(hi, hi + self.mid_wall_t) for _, hi in self.cell_ranges()[:-1]]

    def solid_ranges(self) -> list:
        """벽이 있는 v 구간 (바깥 벽 + 중벽) — 수직구 아래·위 슬래브에서 구멍 사이에 남는 띠"""
        a, b = self.half_in, self.half_out
        return [(-b, -a)] + self.mid_ranges() + [(a, b)]


def resolve_vent_names(specs: list) -> list[str]:
    """환기구별 이름 (지정한 이름 우선, 없으면 VS + 일련번호). 중복 이름은 오류"""
    names = [sp.name.strip() or f"VS{i}" for i, sp in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"환기구 이름이 중복됩니다: {', '.join(dup)}")
    return names
