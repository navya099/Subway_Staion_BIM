"""환기구 입력의 화면 비의존 모델 (문자열 초안 → VentSpec 변환 + 검증).

경로는 출구통로와 같은 꼭짓점 표(선형 상대 STA·t·높이 또는 절대 X·Y·EL)로 입력한다.
평면 위치가 같고 높이만 다른 연속 두 꼭짓점 = 수직 구간(수직구, 위로만).
"""
from dataclasses import dataclass, field

from gui.column_draft import _num
from gui.passage_draft import _MODE, COLUMN_LABELS, MODE_STATION, VertexDraft
from passages.passage_spec import STATION, PathVertex
from gui.roof_tower_draft import opt_wall, sizes
from ventilations.vent_spec import END, SIDE, START, EndTower, VentSpec

_SPEC = VentSpec()                  # 초기값은 모델 기본값이 단일 출처
_TW = EndTower()
WALL_LABELS = {"측벽": SIDE, "시점 단부벽": START, "종점 단부벽": END}
ALIGN_LABELS = {"왼쪽": "left", "가운데": "center", "오른쪽": "right"}      # 덕트 진행방향 기준
# 끝 탑 숫자 칸 (초안 속성 tw_*, EndTower 속성, 라벨, 규칙)
TOWER_FIELDS = [("tw_part_t", "part_t", "칸 사이 벽", "nonneg"), ("tw_wall_t", "wall_t", "둘레 벽 두께", "pos"),
                ("tw_thin_depth", "thin_depth", "얇은 벽 시작 깊이", "nonneg"), ("tw_taper_h", "taper_h", "두께 변화 높이", "nonneg"),
                ("tw_wide", "wide", "덕트 넓힘", "nonneg")]

# (속성, 라벨, 규칙) — 'pos' 양수, 'nonneg' 0 이상
NUM_FIELDS = [("cell_width", "칸 내공 폭", "pos"), ("cell_height", "칸 내공 높이", "pos"),
              ("wall_t", "바깥 벽 두께", "pos"), ("mid_wall_t", "중벽 두께", "pos"),
              ("floor_t", "바닥 두께", "pos"), ("roof_t", "천장 두께", "pos"),
              ("haunch_w", "헌치 폭", "nonneg"), ("haunch_h", "헌치 높이", "nonneg"),
              ("grill_t", "그릴 두께", "pos"), ("grill_frame", "그릴 테두리", "pos"),
              ("grill_bar", "그릴 살 폭", "pos"), ("grill_gap", "그릴 살 간격", "pos"),
              ("protrusion", "지상 돌출 높이", "nonneg"),
              ("lean_t", "버림 두께", "nonneg"), ("lean_ext", "버림 내민 폭", "nonneg")]


@dataclass
class VentDraft:
    """환기구 1개 (입력창 문자열 그대로 보관). floor: 붙는 층 (1 = 최하층). shaft_depth 가 비면 칸 높이"""
    name: str = ""
    floor: int = 1
    mode: str = MODE_STATION
    cells: str = f"{_SPEC.cells}"
    cell_width: str = f"{_SPEC.cell_width:g}"
    cell_height: str = f"{_SPEC.cell_height:g}"
    wall_t: str = f"{_SPEC.wall_t:g}"
    mid_wall_t: str = f"{_SPEC.mid_wall_t:g}"
    floor_t: str = f"{_SPEC.floor_t:g}"
    roof_t: str = f"{_SPEC.roof_t:g}"
    haunch_w: str = f"{_SPEC.haunch_w:g}"
    haunch_h: str = f"{_SPEC.haunch_h:g}"
    shaft_depth: str = ""
    grill_t: str = f"{_SPEC.grill_t:g}"
    grill_frame: str = f"{_SPEC.grill_frame:g}"
    grill_bar: str = f"{_SPEC.grill_bar:g}"
    grill_gap: str = f"{_SPEC.grill_gap:g}"
    protrusion: str = f"{_SPEC.protrusion:g}"
    lean_t: str = f"{_SPEC.lean_t:g}"
    lean_ext: str = f"{_SPEC.lean_ext:g}"
    wall: str = "측벽"
    tower: bool = False
    tw_cells_u: str = ", ".join(f"{c:g}" for c in _TW.cells_u)
    tw_cells_v: str = ", ".join(f"{c:g}" for c in _TW.cells_v)
    tw_align: str = "왼쪽"
    tw_part_t: str = f"{_TW.part_t:g}"
    tw_wall_t: str = f"{_TW.wall_t:g}"
    tw_top_wall_t: str = f"{_TW.top_wall_t:g}"
    tw_thin_depth: str = f"{_TW.thin_depth:g}"
    tw_taper_h: str = f"{_TW.taper_h:g}"
    tw_wide: str = f"{_TW.wide:g}"
    tw_wide_len: str = ""
    tw_grill: bool = True
    vertices: list = field(default_factory=list)

    def to_tower(self, where: str) -> EndTower:
        w = f"{where} 끝 탑"
        if self.tw_align not in ALIGN_LABELS:
            raise ValueError(f"{w}: 자리가 올바르지 않습니다 ('{self.tw_align}')")
        vals = {a: _num(getattr(self, k), w, lb, positive=r == "pos", nonneg=r == "nonneg") for k, a, lb, r in TOWER_FIELDS}
        length = _num(self.tw_wide_len, w, "넓힌 길이", positive=True) if str(self.tw_wide_len).strip() else None
        return EndTower(cells_u=sizes(self.tw_cells_u, w, "진행방향 칸"), cells_v=sizes(self.tw_cells_v, w, "폭 방향 칸"),
                        align=ALIGN_LABELS[self.tw_align], top_wall_t=opt_wall(self.tw_top_wall_t, w), wide_len=length,
                        grill=bool(self.tw_grill), **vals)

    def to_spec(self, where: str, start_station: float) -> VentSpec:
        if self.mode not in _MODE:
            raise ValueError(f"{where}: 좌표 방식이 올바르지 않습니다 ('{self.mode}')")
        if self.wall not in WALL_LABELS:
            raise ValueError(f"{where}: 붙는 벽이 올바르지 않습니다 ('{self.wall}')")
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
            blank = not str(v.z).strip() and (j == 1 or j == len(self.vertices))   # 마지막 = 지표 EL + 돌출 (수직구 끝)
            z = None if blank else _num(v.z, w, cols[2])
            path.append(PathVertex(mode, x - start_station if mode == STATION else x, y, z))
        try:
            cells = int(str(self.cells).strip())
        except ValueError:
            raise ValueError(f"{where}: 련 수가 정수가 아닙니다 ('{self.cells}')") from None
        if cells < 1:
            raise ValueError(f"{where}: 련 수는 1 이상이어야 합니다 ({cells})")
        vals = {attr: _num(getattr(self, attr), where, label, positive=rule == "pos", nonneg=rule == "nonneg")
                for attr, label, rule in NUM_FIELDS}
        depth = None if not str(self.shaft_depth).strip() else _num(self.shaft_depth, where, "수직구 깊이", positive=True)
        return VentSpec(floor=self.floor, path=path, cells=cells, shaft_depth=depth, name=self.name.strip(),
                        wall=WALL_LABELS[self.wall], tower=self.to_tower(where) if self.tower else None, **vals)


def default_draft(floor: int, sta: float, t_face: float) -> VentDraft:
    """새 환기구 초안: 측벽(왼쪽)에서 직각으로 15m 나간 뒤 수직으로 10m 올라가는 경로"""
    return VentDraft(floor=floor, vertices=[VertexDraft(f"{sta:g}", f"{t_face:g}", ""),
                                            VertexDraft(f"{sta:g}", f"{t_face + 15.0:g}", "0"),
                                            VertexDraft(f"{sta:g}", f"{t_face + 15.0:g}", "10")])


class VentDrafts:
    """환기구 입력 초안 목록"""

    def __init__(self):
        self.items: list[VentDraft] = []

    def ensure_floors(self, floor_count: int) -> bool:
        """층수가 줄어 없어진 층에 붙은 환기구는 최상층으로 옮김. 변경 여부 반환"""
        changed = False
        for it in self.items:
            if it.floor > floor_count:
                it.floor = max(1, floor_count)
                changed = True
        return changed

    def to_specs(self, start_station: float) -> list[VentSpec]:
        return [it.to_spec(self.where(i, it), start_station) for i, it in enumerate(self.items)]

    @staticmethod
    def where(i: int, it: VentDraft) -> str:
        return f"환기구 {i + 1}" + (f"({it.name.strip()})" if it.name.strip() else "")


def preview(it: VentDraft, start_station: float) -> str:
    """입력 중 미리보기: 단면 구성(내공 전체 폭), 꼭짓점 수, 수직 구간 수, 그릴 위치"""
    try:
        sp = it.to_spec("", start_station)
    except ValueError:
        return "→ 입력값을 확인하세요"
    pts = sp.path
    vertical = [i for i, (a, b) in enumerate(zip(pts, pts[1:])) if a.y is not None and abs(a.x - b.x) < 1e-3 and abs(a.y - b.y) < 1e-3]
    end = "끝 탑 상단" if sp.tower else "수직구 상단" if vertical and vertical[-1] == len(pts) - 2 else "덕트 끝 단면"
    text = (f"→ {sp.cells}련 × {sp.cell_width:g}×{sp.cell_height:g}, 내공 폭 {sp.inner_width:g}m "
            f"(외곽 {2 * sp.half_out:g}m)\n   꼭짓점 {len(pts)}개, 수직 구간 {len(vertical)}곳, 그릴: {end} "
            + ("없음" if sp.tower and not sp.tower.grill else f"{len(sp.tower.cells_u) * len(sp.tower.cells_v) if sp.tower else sp.cells}개"))
    if sp.wall != SIDE:
        text += f"\n   첫 꼭짓점 = {it.wall} 바깥면 (t 만 씀)"
    elif pts and pts[0].y is None:
        text += "\n   첫 꼭짓점 t = 외벽 바깥면 (자동)"
    if sp.tower:
        tw = sp.tower
        text += (f"\n   끝 탑: 칸 묶음 {tw.length:g} × {tw.width:g}m, 윗면 = 지표 EL + 지상 돌출 {sp.protrusion:g}m"
                 + (f", 덕트 끝 {tw.length if tw.wide_len is None else tw.wide_len:g}m 를 {it.tw_align}으로 {tw.wide:g}m 넓힘" if tw.wide > 0 else ""))
        if sp.cells != 1:
            text += "\n   ⚠ 끝 탑은 련 수 1 덕트에만 세울 수 있습니다"
        if vertical and vertical[-1] == len(pts) - 2:
            text += "\n   ⚠ 마지막 수직 구간을 빼세요 (탑 높이는 지표 EL 로 정함)"
    elif len(pts) > 1 and pts[-1].z is None:
        text += f"\n   수직구 상단 = 지표 EL + 지상 돌출 {sp.protrusion:g}m (자동)"
    return text
