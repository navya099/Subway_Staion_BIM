import dataclasses
from typing import Optional

STATION = "station"     # 선형 상대 좌표: (s, t) — s = 내공 시점 기준 진행방향 거리, t = 선형 중심에서 왼쪽 +
WORLD = "world"         # 절대 좌표: (X, Y) — 선형과 같은 평면 좌표계(WCS)
MODES = (STATION, WORLD)


@dataclasses.dataclass
class PathVertex:
    """통로 경로(중심선 폴리선)의 꼭짓점 1개. 꼭짓점마다 좌표 방식을 따로 정할 수 있다.

    Attributes:
        mode: STATION (선형 상대) 또는 WORLD (절대)
        x, y: STATION 이면 (s, t), WORLD 이면 (X, Y)
        z: 통로 바닥 상면 높이. STATION 이면 접합부(첫 꼭짓점) 바닥 기준 상대 높이, WORLD 이면 절대 표고(EL).
           접합부 바닥 = 그 층 FL + 시작 높이(PassageSpec.start_dz). 첫 꼭짓점은 비우면(None) 접합부 바닥이고, 값을 주면 그 높이와 같아야 한다.
    """
    mode: str = STATION
    x: float = 0.0
    y: float = 0.0
    z: Optional[float] = None


@dataclasses.dataclass
class JointSpec:
    """통로가 정거장 측벽에 붙는 접합부 1곳 (시작 = 이 정거장, 끝 = 환승통로 상대 정거장).

    개구부는 통로 중심에 맞추고 하단 = 그 층 FL (바닥 채움 윗면). 기존 벽을 통로보다 작게 뚫고 둘레를 보강하는 실무 접합부용.
    Attributes:
        open_w / open_h: 측벽 개구부 폭 / 높이 (None = 통로 내공 폭 / 바닥 채움 위 내공 높이)
        frame_d: 통로 끝 보강 틀의 축 방향 길이 (0 = 없음) — 통로 외곽에서 개구부를 뺀 자리: 양옆 기둥 + 위·아래 거더
        col_w: 측벽 속 개구부 양옆 보강 기둥 폭 (0 = 없음, 깊이 = 벽 두께, 높이 = 개구부)
        girder_h: 측벽 속 개구부 위 보강 거더 높이 (0 = 없음, 깊이 = 벽 두께, 길이 = 개구부 + 양옆 기둥)
        girder_b: 측벽 속 개구부 아래 보강 거더 높이 (0 = 없음) — 환승통로 끝이 상대 층 FL 보다 높을 때(TransferSpec.end_dz)만
    """
    open_w: Optional[float] = None
    open_h: Optional[float] = None
    frame_d: float = 0.0
    col_w: float = 0.0
    girder_h: float = 0.0
    girder_b: float = 0.0


@dataclasses.dataclass
class EntryStairSpec:
    """통로 시작이 층 바닥보다 높을 때(PassageSpec.start_dz) 실 안에서 개구부까지 오르는 곧은 계단 (특별피난계단 지상 구간 — 본체 측벽을
    따라 오르고 개구부 앞 계단참에서 통로로 들어감). 위치·높이는 통로 시작점에서 자동, 고르는 것은 오르는 방향뿐.

    Attributes:
        direction: 오르는 방향 (+1 = +s, -1 = −s)
        width: 계단 폭 = 계단참의 벽 직각 깊이 (m, None = 통로 내공 폭)
        landing_len: 개구부 앞 계단참 길이 (s 방향, m, None = 측벽 개구부 폭) — 개구부의 계단 쪽 끝에서 시작
        riser_max / tread / flight_rise_max / waist_t / headroom: 계단 규칙 (직선 계단과 같은 의미)
        enclose: 계단실 벽(자동 실 '특별피난계단')과 방화문을 만들지
        front_len: 첫 챌판 ~ 계단실 앞 벽 (m, None = 계단 폭) / door_w, door_h: 앞 벽 방화문
    """
    direction: int = 1
    width: Optional[float] = None
    landing_len: Optional[float] = None
    riser_max: float = 0.18
    tread: float = 0.28
    flight_rise_max: float = 3.0
    waist_t: float = 0.2
    headroom: float = 2.1
    enclose: bool = True
    front_len: Optional[float] = None
    door_w: float = 0.9
    door_h: float = 2.1


@dataclasses.dataclass
class PassageSpec:
    """출구통로 1개의 입력 제원. 경로(중심선 폴리선)를 따라가는 박스 구조물.

    - 첫 꼭짓점 = 본체 측벽 접합점: floor 층 외벽 바깥면 위에 있어야 하고, 첫 구간은 본체에 직각으로 나가야 한다.
      그 층 측벽에는 통로 내공 크기의 오프닝이 뚫리고, 첫 꼭짓점의 바닥 높이는 그 층 FL 이다.
    - 꼭짓점 사이는 직선(평면) + 바닥 높이 직선 보간: 높이가 같으면 수평, 다르면 경사.
      평면에서 일직선인 꼭짓점을 넣으면 경사가 바뀌는 점(경사 시작·끝)이 된다.
    - 평면에서 꺾이는 꼭짓점은 임의 각도(연귀 접합)이고, 그 앞뒤 구간은 수평이어야 한다 (꺾임부 수평참).
    - 단면은 내공 기준: 내공 폭 × 내공 높이 + 벽·바닥·천장 두께. 상·하부 헌치는 각각 천장·바닥 슬래브에 포함. 끝단은 개방.

    Attributes:
        floor: 통로가 붙는 층 (1 = 최하층)
        path: PathVertex 목록 (2개 이상)
        inner_width / inner_height: 내공 폭 / 높이 (m)
        wall_t / floor_t / roof_t: 벽 / 바닥 슬래브 / 천장 슬래브 두께 (m)
        top_haunch_w / top_haunch_h: 상부 헌치 수평 / 연직 크기 (m, 0 이면 없음)
        bottom_haunch_w / bottom_haunch_h: 하부 헌치 수평 / 연직 크기 (m, 0 이면 없음)
        name: 비우면 EX + 일련번호
        parent: 분기할 부모 통로 이름 (비우면 본체 측벽에 붙음). 분기면 첫 꼭짓점은 부모 통로 측벽 바깥면에 자동으로 붙고
                (두 번째 꼭짓점에서 부모 구간에 내린 수선의 발 — 첫 구간은 부모에 직각), 층·접합부 바닥은 부모를 따른다.
                부모 측벽에는 이 통로 내공 크기의 개구부가 뚫린다 (T자 분기, 여러 단계 가능)
        finish: 통로 마감 종류 (마감표 이름, 비우면 '통로'). 마감을 켜면 바닥·양 측벽·천장판·천장틀 (passages.passage_finish)
        close_end: 경로 끝을 끝 벽(두께 = 벽 두께, 좌우 벽 사이 × 바닥 상면 ~ 내공 높이)으로 막음. 끄면 끝단 개방 (출입구를 붙일 끝)
    """
    floor: int = 1
    path: list = dataclasses.field(default_factory=list)
    inner_width: float = 4.0
    inner_height: float = 3.0
    wall_t: float = 0.6
    floor_t: float = 0.6
    roof_t: float = 0.6
    top_haunch_w: float = 0.3
    top_haunch_h: float = 0.3
    bottom_haunch_w: float = 0.0
    bottom_haunch_h: float = 0.0
    name: str = ""
    parent: str = ""
    close_end: bool = False
    finish: str = ""               # 마감 종류 (마감표 이름, 비우면 '통로') — 마감을 켜면 바닥·벽·천장 마감 (passage_finish)
    stairs: list = dataclasses.field(default_factory=list)   # 계단 구간 [StairSegmentSpec] (passages.passage_stair — 높이차가 큰 구간에 계단·ESC)
    fill_t: float = 0.0            # 바닥 채움(몰탈) 두께: 꼭짓점 높이(= 정거장 FL)는 채움 윗면, 구조 바닥은 그만큼 아래 (내공 높이에 포함)
    lean_t: float = 0.0            # 버림 콘크리트 두께 (바닥 슬래브 아래, 0 = 없음)
    lean_ext: float = 0.15         # 버림 콘크리트가 통로 외곽 밖으로 내민 폭
    start_joint: JointSpec = dataclasses.field(default_factory=JointSpec)   # 시작 접합부 (본체 측벽 — 분기 통로는 쓰지 않음)
    end_joint: JointSpec = dataclasses.field(default_factory=JointSpec)     # 끝 접합부 (환승통로 상대 정거장 측벽)
    section: str = "box"           # 단면: box = 박스 | arch = 연직 벽 + 아치 천장 (passages.passage_arch — 헌치 없음, 라이닝 두께 = 벽 두께)
    arch_r: Optional[float] = None  # 아치 위 원호 반경 R1 (None = 반원), 양옆 원호 반경은 벽·위 원호에 접하도록 자동
    arch_angle: float = 60.0       # 아치 위 원호 중심각 (도)
    start_dz: float = 0.0          # 시작 바닥(= 본체 측벽 개구부 하단)의 그 층 FL 위 높이 (0 = FL). 꼭짓점 상대 높이는 이 시작 바닥 기준
    entry_stair: Optional["EntryStairSpec"] = None   # 시작 높이까지 오르는 실 안 계단 (stairs.entry_stair — None = 없음)
    # 환승통로가 만든 통로만 (config.station_transfer — 입력 아님)
    transfer: str = ""             # 끝이 닿는 상대 정거장 이름 (비우면 일반 출구통로)
    end_z: Optional[float] = None  # 끝 꼭짓점(상대 측벽 바깥면) 바닥 절대 표고 = 상대 층 FL + 끝 높이(end_dz) — 마지막 구간은 수평
    end_ledge: float = 0.0         # 상대 아래층 외벽이 더 두꺼운 턱 폭 — 마지막 구간 바닥 슬래브를 그만큼 앞에서 끝냄

    @property
    def half_in(self) -> float:
        return self.inner_width / 2.0

    @property
    def half_out(self) -> float:
        return self.inner_width / 2.0 + self.wall_t

    @property
    def clear_height(self) -> float:
        """바닥 채움 윗면(= 꼭짓점 높이) ~ 천장 슬래브 하면 (채움이 없으면 내공 높이)"""
        return self.inner_height - self.fill_t

    @property
    def under(self) -> float:
        """꼭짓점 높이 ~ 바닥 구조(버림 포함) 하면 깊이"""
        return self.fill_t + self.floor_t + self.lean_t

    def joint_open(self, joint) -> tuple:
        """접합부 측벽 개구부 (반폭, FL 위 높이)"""
        return (self.half_in if joint.open_w is None else joint.open_w / 2.0,
                self.clear_height if joint.open_h is None else joint.open_h)

    def joint_reduced(self, joint) -> bool:
        """개구부가 통로 단면과 다르거나 통로 끝 보강 틀이 있는가 (마감 접합 방식이 바뀜)"""
        w, h = self.joint_open(joint)
        return joint.frame_d > 0 or abs(w - self.half_in) > 1e-9 or abs(h - self.clear_height) > 1e-9


@dataclasses.dataclass
class TransferSpec(PassageSpec):
    """환승통로 1개 (다중 정거장: 떨어진 두 정거장을 잇는 통로 — config.station_transfer).
    출구통로와 같은 경로·단면이고, 시작 = 이 정거장 floor 층 측벽(첫 꼭짓점 규칙 같음), 끝 = 상대 정거장(target)
    target_floor 층 측벽 바깥면: 마지막 입력 꼭짓점에서 상대 측벽에 내린 수선의 발이 끝 꼭짓점(자동, 마지막 구간은 상대 벽에 직각·수평,
    마지막 입력 꼭짓점 높이는 비우면 상대 FL). 두 측벽에 통로 내공 크기(접합부 입력이 있으면 그 크기)의 개구부가 자동으로 뚫림. 이름은 비우면 TR + 순번.
    end_dz: 끝 바닥(= 상대 측벽 개구부 하단)을 상대 층 FL 보다 높일 때 그 높이 (m, 0 = FL).
    이 정거장이 원형 수직구면 첫 꼭짓점은 라이닝 바깥 원 위 자동(입력값은 쓰지 않음 — 두 번째 꼭짓점에서 수직구 중심으로), 라이닝에 통로 내공 모양 개구부"""
    target: str = ""
    target_floor: int = 1
    end_dz: float = 0.0


def station_path(points: list) -> list:
    """[(s, t, z|None), ...] → 선형 상대 좌표 꼭짓점 목록 (테스트·코드 입력용)"""
    return [PathVertex(STATION, s, t, z) for s, t, z in points]


def world_path(points: list) -> list:
    """[(X, Y, EL|None), ...] → 절대 좌표 꼭짓점 목록"""
    return [PathVertex(WORLD, x, y, z) for x, y, z in points]


def resolve_passage_names(specs: list) -> list[str]:
    """통로별 이름 (지정한 이름 우선, 없으면 EX + 일련번호). 중복 이름은 오류"""
    names = [sp.name.strip() or f"EX{i}" for i, sp in enumerate(specs, start=1)]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"출구통로 이름이 중복됩니다: {', '.join(dup)}")
    return names
