import dataclasses
from typing import Optional

STAIRWELL_USE = "특별피난계단"     # 계단실 자동 실 용도
VESTIBULE_USE = "부속실"           # 부속실(전실) 자동 실 용도
# 난간 형상 상수 (m)
RAIL_D = 0.05            # 핸드레일·하부 레일 단면 (정사각)
POST_D = 0.05            # 가운데 난간 기둥 단면 (정사각, 두 줄 사이 틈 안 — 런 옆면에 붙음)
POST_SPACING = 1.2       # 기둥 간격 상한 (평면 s)
POST_DROP = 0.15         # 기둥 아래 끝 = 코 선 아래 (옆면 고정)
BAR_D = 0.02             # 살대 단면
BAR_GAP = 0.1            # 살대 사이 빈 간격 상한
BOTTOM_UP = 0.05         # 하부 레일 하면 = 코 선 위
WALL_GAP = 0.05          # 벽 마감 표면 ~ 벽 핸드레일
BRACKET_D = 0.04         # 벽 핸드레일 받침 (s 폭·높이)


@dataclasses.dataclass
class SurfaceExit:
    """U자 계단을 본체 지붕 위 지상까지 올릴 때의 출구 (사용자 지정 — 통합환기수직구 특별피난계단). 천장 슬래브는 층 계단참까지
    계단실 전체를 뚫고, 그 둘레에 벽을 세움(속 = 계단실). 도착 바닥 = 첫 챌판 앞 층 계단참 자리의 슬래브

    Attributes:
        arrive_dz: 도착 바닥의 지표(지표 EL) 위 높이
        wall_dz: 둘레 벽 윗면의 지표 위 높이 (도착 바닥 이상 — 벽을 넘어 나감)
        wall_t / top_wall_t / thin_depth / taper_h: 벽 두께·지표 부근 두께(None = 같음)·얇은 벽 시작 깊이·두께 변화 높이 (환기탑과 같음)
        slab_t: 도착 슬래브 두께
        exit_w: 앞 벽(첫 챌판 쪽) 가운데 출구 폭 — 도착 바닥부터 위로 벽을 비움 (0 = 없음, 도면처럼 낮은 벽을 넘음)
    """
    arrive_dz: float = 0.0
    wall_dz: float = 0.2
    wall_t: float = 0.4
    top_wall_t: Optional[float] = 0.25
    thin_depth: float = 1.0
    taper_h: float = 0.3
    slab_t: float = 0.2
    exit_w: float = 0.0


@dataclasses.dataclass
class UStairSpec:
    """U자 꺾임 계단 (특별피난계단) 1개의 입력 제원 (정거장 로컬 좌표). lower_floor 층에서 upper_floor 층까지 층마다 같은 자리에
    두 런 + 반층 계단참으로 오른다 (계단실 = 같은 평면을 위아래로 쌓음).

    층마다: 첫 런(A 줄)이 s_start(첫 챌판) 에서 direction 으로 반층 오르고, 끝의 계단참(두 줄 + 사이 폭 전체)에서 돌아
    둘째 런(B 줄)이 반대 방향으로 위층 바닥까지 오른다 — 위층 도착 = s_start (첫 챌판과 같은 선). 그 층 위 슬래브에는
    계단실 전체(s_start ~ 계단참 끝 × 두 줄 + 사이) 오프닝이 자동으로 뚫리고, 위층 첫 런은 슬래브 끝에 매달림(그 아래 구멍).

    Attributes:
        lower_floor / upper_floor: 시작 층 ~ 끝 층 (1 = 최하층, lower < upper ≤ 층수)
        s_start: 첫 챌판 s (m, 내공 시점 기준) = 위층 도착 선
        direction: 첫 런이 오르는 방향 (+1 = +s, −1 = −s)
        t_center: 계단실(두 줄 + 사이) 가운데 t (m, 왼쪽 +)
        turn: 둘째 런 줄 = 첫 런의 왼쪽(+1) / 오른쪽(−1) (첫 런 오르는 방향 기준)
        width: 런 폭 (m, 줄마다)
        gap: 두 줄 사이 폭 (m, 0 이상)
        riser_max / tread / waist_t / headroom: 직선 계단과 같음 (단수 = 올림(층 높이 / 단높이 상한), 두 런에 나눔)
        landing_len: 반층 계단참 길이 (m, s 방향)
        flight_rise_max: 런 하나의 높이 상한 (m). 주면 층마다 여러 바퀴를 돌아 오름 (바퀴 사이에 첫 챌판 앞 공중 계단참,
            길이 = 층 계단참 길이). None = 층마다 한 바퀴(두 런)
        enclose: 계단실 벽·부속실 (층마다 자동 실 — 계단실 '특별피난계단' + 첫 챌판 앞 부속실 '부속실', 칸막이벽·방화문)
        front_len: 계단실 안 층 계단참 길이 (첫 챌판 앞, None = 런 폭)
        vestibule_len: 부속실 길이 (s 방향, 0 = 부속실 없음 — 계단실 앞 벽에 바로 방화문)
        door_w / door_h: 방화문 폭·높이 (부속실 앞 벽·계단실 앞 벽 가운데, 피난 방향(계단 쪽)으로 열림)
        rail: 난간 — 두 줄 사이 틈의 가운데 난간(기둥·핸드레일·하부 레일·살대, 계단참에서 꺾임) + 계단실 벽 핸드레일
        rail_h: 핸드레일 윗면 높이 (디딤판 코 선 위)
        wall_rail: 벽 핸드레일 (계단실 벽이 있을 때 런 바깥쪽)
        surface: 지상 출구 (SurfaceExit, None = 본체 안에서 끝남). 주면 끝 층은 층수 + 1 (지상) 로 자동
        name: 비우면 US + 일련번호 (층마다 '{이름}_{층}')
    """
    lower_floor: int = 1
    upper_floor: int = 2
    s_start: float = 0.0
    direction: int = 1
    t_center: float = 0.0
    turn: int = 1
    width: float = 1.2
    gap: float = 0.2
    riser_max: float = 0.18
    tread: float = 0.28
    landing_len: float = 1.4
    flight_rise_max: Optional[float] = None
    waist_t: float = 0.2
    headroom: float = 2.1
    enclose: bool = False
    front_len: Optional[float] = None
    vestibule_len: float = 2.0
    door_w: float = 0.9
    door_h: float = 2.1
    rail: bool = False
    rail_h: float = 0.9
    wall_rail: bool = True
    surface: Optional[SurfaceExit] = None
    name: str = ""

    @property
    def front(self) -> float:
        return self.width if self.front_len is None else self.front_len

    @property
    def well_width(self) -> float:
        return 2.0 * self.width + self.gap

    @property
    def t_lo(self) -> float:
        return self.t_center - self.well_width / 2.0

    @property
    def t_hi(self) -> float:
        return self.t_center + self.well_width / 2.0

    def lane_t(self, lane: str) -> float:
        """줄 가운데 t: A = 첫 런, B = 둘째 런 (첫 런 왼쪽이면 +turn·direction 쪽)"""
        off = self.turn * self.direction * (self.width + self.gap) / 2.0
        return self.t_center + (off if lane == "B" else -off)


def resolve_ustair_names(specs: list) -> list[str]:
    names = [sp.name.strip() or f"US{i}" for i, sp in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"U자 계단 이름이 중복됩니다: {', '.join(dup)}")
    return names
