from dataclasses import dataclass, field
from typing import Optional

from bim_data.common_bim_data import CommonBIMData
from escalators.escalator_type import EscalatorPartKind
from helper.strip_member import StripShape


@dataclass
class EscalatorPartData(CommonBIMData):
    """에스컬레이터 구성 부재 1개 (트러스 / 스텝 / 난간 패널 / 핸드레일).
    pos_x/pos_y: 평면 중심 (s, t), pos_z: 하면 최저 표고 (절대)
    Attributes:
        kind: 부재 종류
        side: 난간·핸드레일의 쪽 (+1 = t 큰 쪽, -1), 트러스·스텝은 0
        t_range: (t0, t1)
    """
    kind: EscalatorPartKind = EscalatorPartKind.TRUSS
    side: int = 0
    t_range: tuple = (0.0, 0.0)
    shape: Optional[StripShape] = None


@dataclass
class EscalatorStepData(CommonBIMData):
    """스텝 1개 (IFC: IfcBuildingElementPart USERDEFINED STEP, Pset SSBIM_EscalatorStep). 애니메이션은 chain_u 를 옮겨
    escalator_geom.step_pose → step_pieces 로 다시 만든 자세를 씀
    Attributes:
        index: 아래에서 0, chain_u: 코 위치 진행 좌표 u (하부 WP = 0), t_range: 스텝 폭
        shape: 디딤판 판 + 챌판 판 띠 (s 구간이 겹칠 수 있어 면 집합으로만 내보냄)"""
    index: int = 0
    chain_u: float = 0.0
    t_range: tuple = (0.0, 0.0)
    shape: Optional[StripShape] = None
    face_frames: dict = field(default_factory=dict)  # 디딤판 3DFACE 핸들 → 텍스처 틀 (원점, u, v, 폭, 깊이) — 스텝마다 이미지 한 장

    @property
    def volume(self) -> float:
        return self.shape.volume if self.shape else 0.0


@dataclass
class EscalatorBollardData(CommonBIMData):
    """승강구 앞 볼라드 1개 (IFC: IfcBuildingElementProxy USERDEFINED BOLLARD, 서는 층 storey). 형상 = 16각 기둥을 s 방향
    사다리꼴 조각(RoomPiece)으로 나눔. end = 'L'(아래층) | 'U'(위층), floor = 서는 층, center = (s, t), radius"""
    end: str = "L"
    floor: int = 1
    center: tuple = (0.0, 0.0)
    radius: float = 0.0
    pieces: list = field(default_factory=list)

    @property
    def volume(self) -> float:
        return sum(p.shape.volume for p in self.pieces)


@dataclass
class EscalatorPitData(CommonBIMData):
    """매단 피트 박스 부재 1개 (아래 슬래브보다 깊은 피트: 피트 오프닝 아래 RC 벽·바닥). code = FLOOR | WALL_N/P/S0/S1,
    floor = 박스가 내려온 층 (0 = 바닥 슬래브 아래 지반 — IFC 는 최하층 storey), piece = RoomPiece (하면이 종단을 따름)"""
    code: str = "FLOOR"
    floor: int = 0
    piece: object = None

    @property
    def volume(self) -> float:
        return self.piece.shape.volume


@dataclass
class EscalatorCoverData(CommonBIMData):
    """나란한 두 대 사이 덮개판 (escalator_share). end = L|U, floor = 판이 놓이는 층, piece = RoomPiece (상면 = 바닥 마감면)"""
    end: str = "L"
    floor: int = 1
    piece: object = None

    @property
    def volume(self) -> float:
        return self.piece.shape.volume


@dataclass
class EscalatorData(CommonBIMData):
    """에스컬레이터 1대 (IFC: IfcTransportElement ESCALATOR 가 구성 부재를 묶음). level = 시작 층 이름
    Attributes:
        lower_floor / direction / on_platform: 시작 층, 오르는 방향(±1), 승강장 상면에서 시작 여부
        angle_deg / rise / run: 경사각, 층간 실제 표고차(하부 WP ~ 상부 WP), WP 간 수평 거리
        s_wp: (하부 WP s, 상부 WP s)
        s_range / t_range: 트러스 평면 범위
        opening_names: 자동으로 뚫은 오프닝 이름들 (위층 슬래브, 하부 피트)
        parts: 트러스, 스텝, 난간(좌/우), 핸드레일(좌/우)
    """
    lower_floor: int = 1
    direction: int = 1
    on_platform: bool = False
    angle_deg: float = 30.0
    rise: float = 0.0
    run: float = 0.0
    s_wp: tuple = (0.0, 0.0)
    s_range: tuple = (0.0, 0.0)
    t_range: tuple = (0.0, 0.0)
    opening_names: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    steps: list = field(default_factory=list)          # EscalatorStepData (위 운행로, 아래에서 위로)
    bollards: list = field(default_factory=list)       # EscalatorBollardData (승강구 앞)
    pit_box: list = field(default_factory=list)        # EscalatorPitData (매단 피트 박스, 없으면 빈 목록)
    covers: list = field(default_factory=list)         # EscalatorCoverData (옆 대와의 사이 덮개판)

    def part(self, kind: EscalatorPartKind, side: int = 0):
        return next(p for p in self.parts if p.kind == kind and p.side == side)

    @property
    def volume(self) -> float:
        return sum(p.shape.volume for p in self.parts if p.shape) + sum(s.volume for s in self.steps)
