"""지붕 위 환기탑 입력의 화면 비의존 모델 (12.환기구 탭 '지붕 위 환기탑'): 문자열 초안 → RoofTowerSpec"""
from dataclasses import dataclass

from gui.column_draft import _num
from rooftowers.tower_layout import grid, tower_center
from rooftowers.tower_spec import RoofTowerSpec, check_tower_spec

_SPEC = RoofTowerSpec()                          # 초기값은 모델 기본값이 단일 출처
SHIFT_S, SHIFT_T = "진행방향 (s)", "직교방향 (t)"
AXIS = {SHIFT_S: "s", SHIFT_T: "t"}
# (속성, 라벨, 규칙) — 'pos' 양수, 'nonneg' 0 이상, 'any' 부호 있음
NUM_FIELDS = [("part_t", "칸 사이 벽", "nonneg"), ("wall_t", "둘레 벽 두께", "pos"), ("thin_depth", "얇은 벽 시작 깊이", "nonneg"),
              ("taper_h", "두께 변화 높이", "nonneg"), ("rise", "지표 위 높이", "nonneg")]
CHAMBER_FIELDS = [("shift", "옆으로 옮김", "any"), ("chamber_h", "아래 방 높이", "pos"), ("chamber_roof_t", "아래 방 지붕", "pos")]


def sizes(text, where, label) -> list:
    """쉼표로 나눈 칸 크기"""
    parts = [p for p in str(text).replace("，", ",").split(",") if p.strip()]
    if not parts:
        raise ValueError(f"{where}: {label}을(를) 입력하세요 (쉼표로 구분, 예: 3, 2.5, 3)")
    return [_num(p, where, label, positive=True) for p in parts]


def opt_wall(text, where):
    """지표 부근 벽 두께 (비우면 둘레 벽 두께 그대로)"""
    return _num(text, where, "지표 부근 벽 두께", positive=True) if str(text).strip() else None


@dataclass
class RoofTowerDraft:
    """환기탑 1개 (입력창 문자열). sta·t = 천장 슬래브 개구부(칸 묶음) 가운데"""
    name: str = ""
    sta: str = "0"
    t: str = "0"
    cells_s: str = ", ".join(f"{c:g}" for c in _SPEC.cells_s)
    cells_t: str = ", ".join(f"{c:g}" for c in _SPEC.cells_t)
    part_t: str = f"{_SPEC.part_t:g}"
    wall_t: str = f"{_SPEC.wall_t:g}"
    top_wall_t: str = f"{_SPEC.top_wall_t:g}"
    thin_depth: str = f"{_SPEC.thin_depth:g}"
    taper_h: str = f"{_SPEC.taper_h:g}"
    rise: str = f"{_SPEC.rise:g}"
    shift: str = "0"
    shift_axis: str = SHIFT_S
    chamber_h: str = f"{_SPEC.chamber_h:g}"
    chamber_roof_t: str = f"{_SPEC.chamber_roof_t:g}"
    grill: bool = True

    def to_spec(self, where: str, start: float) -> RoofTowerSpec:
        if self.shift_axis not in AXIS:
            raise ValueError(f"{where}: 옮기는 축이 올바르지 않습니다 ('{self.shift_axis}')")
        vals = {a: _num(getattr(self, a), where, lb, positive=r == "pos", nonneg=r == "nonneg") for a, lb, r in NUM_FIELDS + CHAMBER_FIELDS}
        return RoofTowerSpec(name=self.name.strip(), s=_num(self.sta, where, "STA") - start, t=_num(self.t, where, "t"),
                             cells_s=sizes(self.cells_s, where, "s 방향 칸"), cells_t=sizes(self.cells_t, where, "t 방향 칸"),
                             top_wall_t=opt_wall(self.top_wall_t, where), shift_axis=AXIS[self.shift_axis], grill=bool(self.grill), **vals)


class RoofTowerDrafts:
    def __init__(self):
        self.items: list[RoofTowerDraft] = []

    def to_specs(self, start_station: float) -> list:
        return [it.to_spec(f"환기탑 {i}" + (f"({it.name.strip()})" if it.name.strip() else ""), start_station)
                for i, it in enumerate(self.items, start=1)]


def preview(it: RoofTowerDraft) -> str:
    """입력 중 안내 (지붕 범위·겹침은 미리보기 갱신 때 검사)"""
    try:
        sp = it.to_spec("", 0.0)
        check_tower_spec(sp, sp.name or "VT")
    except ValueError as e:
        return f"→ {str(e).lstrip(': ')}"
    cells = grid(sp, *tower_center(sp))
    w = max(c[1] for c in cells) - min(c[0] for c in cells) + 2 * sp.wall_t
    d = max(c[3] for c in cells) - min(c[2] for c in cells) + 2 * sp.wall_t
    area = sum((c[1] - c[0]) * (c[3] - c[2]) for c in cells)
    text = f"→ {len(cells)}칸, 환기 면적 {area:.1f} m², 바깥 {w:.2f} (s) × {d:.2f} (t) m, 윗면 = 지표 + {sp.rise:g}"
    if abs(sp.shift) > 1e-9:
        text += f"\n   천장 슬래브 위 아래 방(내공 높이 {sp.chamber_h:g})에서 {sp.shift_axis} 방향으로 {sp.shift:+g}m 옮겨 올라감"
    return text
