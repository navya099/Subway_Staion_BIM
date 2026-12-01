"""출구통로 입력의 화면 비의존 모델 (문자열 초안 → PassageSpec 변환 + 검증)

경로는 꼭짓점 표(행 = 꼭짓점)로 입력한다. 통로마다 좌표 방식을 하나 고른다 (모델은 꼭짓점마다 다른 방식도 지원).
- 선형 상대: (STA, t, 높이) — STA 는 절대 측점, t 는 선형 중심에서 왼쪽 +, 높이는 접합부 FL 기준
- 절대 좌표: (X, Y, EL) — 선형과 같은 평면 좌표계, EL 은 바닥 상면 절대 표고
첫 꼭짓점의 높이는 비워 두면 접합부 FL 이다.
"""
import math
from dataclasses import dataclass, field

from gui.column_draft import _num, level_name
from passages.passage_spec import STATION, WORLD, PassageSpec, PathVertex

_SPEC = PassageSpec()               # 초기값은 모델 기본값이 단일 출처

MODE_STATION = "선형 상대 (STA, t, 높이)"
MODE_WORLD = "절대 좌표 (X, Y, EL)"
MODES = [MODE_STATION, MODE_WORLD]
_MODE = {MODE_STATION: STATION, MODE_WORLD: WORLD}
COLUMN_LABELS = {MODE_STATION: ("STA", "t (왼쪽 +)", "높이(FL 기준)"), MODE_WORLD: ("X", "Y", "EL")}


def floor_label(floor_count: int, floor_n: int) -> str:
    return level_name(floor_count, floor_n)


@dataclass
class VertexDraft:
    x: str = "0"
    y: str = "0"
    z: str = ""


ESC_SIDES = {"왼쪽": 1, "오른쪽": -1}            # 계단 구간 ESC 쪽 (오르는 방향 기준)


@dataclass
class StairSegDraft:
    """계단 구간 1개 (passages.passage_stair.StairSegmentSpec): 구간 번호(꼭짓점 k → k+1), 계단·ESC, ESC 쪽·구역 폭"""
    segment: str = "2"
    stair: bool = True
    escalator: bool = True
    side: str = "왼쪽"
    esc_zone: str = "3.31"
    esc_count: str = "1"                           # ESC 대수 (트러스끼리 붙여 나란히)

    def to_spec(self, where: str):
        from passages.passage_stair import StairSegmentSpec
        try:
            k = int(str(self.segment).strip())
        except ValueError:
            raise ValueError(f"{where}: 계단 구간 번호는 정수여야 합니다 ('{self.segment}')") from None
        try:
            n = int(str(self.esc_count).strip())
        except ValueError:
            raise ValueError(f"{where}: ESC 대수는 정수여야 합니다 ('{self.esc_count}')") from None
        if self.side not in ESC_SIDES:
            raise ValueError(f"{where}: 에스컬레이터 쪽이 올바르지 않습니다 ('{self.side}')")
        return StairSegmentSpec(segment=k, stair=bool(self.stair), escalator=bool(self.escalator), escalator_side=ESC_SIDES[self.side],
                                escalator_count=n,
                                escalator_zone=_num(self.esc_zone, where, "ESC 구역 폭", positive=True))


@dataclass
class PassageDraft:
    """출구통로 1개 (입력창 문자열 그대로 보관). floor: 통로가 붙는 층 번호 (1 = 최하층)"""
    name: str = ""
    floor: int = 1
    mode: str = MODE_STATION
    inner_width: str = f"{_SPEC.inner_width:g}"
    inner_height: str = f"{_SPEC.inner_height:g}"
    wall_t: str = f"{_SPEC.wall_t:g}"
    floor_t: str = f"{_SPEC.floor_t:g}"
    roof_t: str = f"{_SPEC.roof_t:g}"
    top_haunch_w: str = f"{_SPEC.top_haunch_w:g}"
    top_haunch_h: str = f"{_SPEC.top_haunch_h:g}"
    bottom_haunch_w: str = f"{_SPEC.bottom_haunch_w:g}"
    bottom_haunch_h: str = f"{_SPEC.bottom_haunch_h:g}"
    parent: str = ""                       # 분기할 부모 통로 이름 ('' = 본체 측벽)
    close_end: bool = False                # 경로 끝을 끝 벽으로 막음
    finish: str = "(통로)"                  # 마감 종류 ('(통로)' = 마감표 '통로')
    vertices: list = field(default_factory=list)
    stairs: list = field(default_factory=list)     # 계단 구간 (StairSegDraft)
    EMPTY_LAST_Z = False                   # (클래스 속성) 마지막 꼭짓점 높이를 비워도 되나 — 환승통로

    def to_spec(self, where: str, start_station: float) -> PassageSpec:
        if self.mode not in _MODE:
            raise ValueError(f"{where}: 좌표 방식이 올바르지 않습니다 ('{self.mode}')")
        mode = _MODE[self.mode]
        cols = COLUMN_LABELS[self.mode]
        path = []
        for j, v in enumerate(self.vertices, start=1):
            w = f"{where} 꼭짓점 {j}"
            x = _num(v.x, w, cols[0])
            if j == 1 and mode == STATION and not str(v.y).strip():
                y = None                                   # 비우면 외벽 바깥면에 붙임 (resolve_vertices)
            else:
                y = _num(v.y, w, cols[1])
            empty_ok = j == 1 or (self.EMPTY_LAST_Z and j == len(self.vertices))      # 환승통로: 마지막 높이는 비우면 상대 FL
            z = None if empty_ok and not str(v.z).strip() else _num(v.z, w, cols[2])
            path.append(PathVertex(mode, x - start_station if mode == STATION else x, y, z))
        pos = lambda attr, label: _num(getattr(self, attr), where, label, positive=True)
        nonneg = lambda attr, label: _num(getattr(self, attr), where, label, nonneg=True)
        return PassageSpec(
            floor=self.floor, path=path,
            inner_width=pos("inner_width", "내공 폭"), inner_height=pos("inner_height", "내공 높이"),
            wall_t=pos("wall_t", "벽 두께"), floor_t=pos("floor_t", "바닥 슬래브 두께"), roof_t=pos("roof_t", "천장 슬래브 두께"),
            top_haunch_w=nonneg("top_haunch_w", "상부 헌치 폭"), top_haunch_h=nonneg("top_haunch_h", "상부 헌치 높이"),
            bottom_haunch_w=nonneg("bottom_haunch_w", "하부 헌치 폭"), bottom_haunch_h=nonneg("bottom_haunch_h", "하부 헌치 높이"),
            name=self.name.strip(), parent=self.parent.strip(), close_end=bool(self.close_end),
            finish="" if str(self.finish).strip() in ("", "(통로)") else str(self.finish).strip(),
            stairs=[d.to_spec(f"{where} 계단 구간 {k}") for k, d in enumerate(self.stairs, start=1)])


def default_draft(floor: int, sta: float, t_face: float) -> PassageDraft:
    """새 통로 초안: 선형 상대 좌표로 측벽(왼쪽)에서 직각으로 15m 나가는 수평 직선"""
    return PassageDraft(floor=floor, vertices=[VertexDraft(f"{sta:g}", f"{t_face:g}", ""),
                                               VertexDraft(f"{sta:g}", f"{t_face + 15.0:g}", "0")])


class PassageDrafts:
    """출구통로 입력 초안 목록"""

    def __init__(self):
        self.items: list[PassageDraft] = []

    def ensure_floors(self, floor_count: int) -> bool:
        """층수가 줄어 없어진 층에 붙은 통로는 최상층으로 옮김. 변경 여부 반환"""
        changed = False
        for it in self.items:
            if it.floor > floor_count:
                it.floor = max(1, floor_count)
                changed = True
        return changed

    def to_specs(self, start_station: float) -> list[PassageSpec]:
        """초안 → PassageSpec 목록. 잘못된 입력은 몇 번째 통로·꼭짓점인지 밝혀서 ValueError"""
        return [it.to_spec(self.where(i, it), start_station) for i, it in enumerate(self.items)]

    @staticmethod
    def where(i: int, it: PassageDraft) -> str:
        return f"출구통로 {i + 1}" + (f"({it.name.strip()})" if it.name.strip() else "")


def preview(it: PassageDraft, start_station: float) -> str:
    """입력 중 미리보기: 꼭짓점 수, 평면 길이(입력 좌표 기준), 측벽 오프닝 STA 범위(선형 상대일 때)"""
    try:
        sp = it.to_spec("", start_station)
    except ValueError:
        return "→ 입력값을 확인하세요"
    pts = [(v.x, v.y) for v in sp.path]
    auto = bool(pts) and pts[0][1] is None
    length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]) if a[1] is not None)
    text = f"→ 꼭짓점 {len(pts)}개, 평면 길이 약 {length:.2f}m" + (" (첫 구간 제외)\n   첫 꼭짓점 t = 외벽 바깥면 (자동)" if auto else "")
    if sp.close_end:
        text += " · 끝 폐합"
    if sp.parent:
        return text + f"\n   {sp.parent} 에서 분기 (첫 꼭짓점 = 부모 측벽, 두 번째 꼭짓점에서 직각)"
    if sp.path and sp.path[0].mode == STATION:
        sta = sp.path[0].x + start_station
        text += f"\n   측벽 오프닝 STA {sta - sp.half_in:.2f} ~ {sta + sp.half_in:.2f} (폭 {sp.inner_width:g} x 높이 {sp.inner_height:g})"
    return text
