"""부속 박스 입력의 화면 비의존 모델 (문자열 초안 → AnnexSpec). 박스 안 실은 4.실 탭에서 '구역' 을 이 박스로 골라 입력."""
from dataclasses import dataclass

from annexes.annex_spec import AnnexSpec
from gui.column_draft import _num

_SPEC = AnnexSpec()
HOST_LABELS = {"본체 측벽 옆": "wall", "출구통로 끝": "passage"}
SIDE_LABELS = {"왼쪽 (+t)": 1, "오른쪽 (−t)": -1}
# (속성, 라벨, 규칙) — pos 양수, num 아무 수
SIZE_FIELDS = [("length", "내공 길이", "pos"), ("width", "내공 깊이", "pos"), ("wall_t", "벽 두께", "pos"), ("floor_t", "바닥 슬래브", "pos"),
               ("roof_t", "천장 슬래브", "pos"), ("mid_t", "중간 슬래브", "pos"), ("shift", "박스 치우침", "num")]
OPEN_FIELDS = [("open_w", "개구부 폭", "pos"), ("open_h", "개구부 높이", "pos")]


def _g(v) -> str:
    return f"{v:g}"


@dataclass
class AnnexDraft:
    """부속 박스 1개 (입력창 문자열). sta = 개구부 중심 절대 측점 (본체 측벽 옆), floor = 붙는 층, heights = 층 높이 쉼표 (아래부터)"""
    name: str = ""
    host: str = "본체 측벽 옆"
    floor: int = 1
    sta: str = "0"
    side: str = "왼쪽 (+t)"
    host_name: str = ""
    length: str = _g(_SPEC.length)
    width: str = _g(_SPEC.width)
    heights: str = ", ".join(_g(h) for h in _SPEC.heights)
    wall_t: str = _g(_SPEC.wall_t)
    floor_t: str = _g(_SPEC.floor_t)
    roof_t: str = _g(_SPEC.roof_t)
    mid_t: str = _g(_SPEC.mid_t)
    shift: str = "0"
    open_w: str = _g(_SPEC.open_w)
    open_h: str = _g(_SPEC.open_h)
    default_use: str = _SPEC.default_use

    @property
    def is_wall(self) -> bool:
        return HOST_LABELS.get(self.host) == "wall"

    def to_spec(self, where: str, start_station: float, rooms=()) -> AnnexSpec:
        if self.host not in HOST_LABELS:
            raise ValueError(f"{where}: 위치 기준이 올바르지 않습니다 ('{self.host}')")
        vals = {a: _num(getattr(self, a), where, label, positive=rule == "pos") for a, label, rule in SIZE_FIELDS}
        heights = [_num(x, where, "층 높이", positive=True) for x in str(self.heights).replace(" ", "").split(",") if x]
        if not heights:
            raise ValueError(f"{where}: 층 높이를 하나 이상 입력하세요")
        kw = {}
        if self.is_wall:
            if self.side not in SIDE_LABELS:
                raise ValueError(f"{where}: 붙는 쪽이 올바르지 않습니다 ('{self.side}')")
            kw = dict(floor=self.floor, s=_num(self.sta, where, "STA") - start_station, side=SIDE_LABELS[self.side],
                      **{a: _num(getattr(self, a), where, label, positive=True) for a, label, _ in OPEN_FIELDS})
        else:
            kw = dict(host_name=self.host_name.strip())
        return AnnexSpec(name=self.name.strip(), host=HOST_LABELS[self.host], heights=heights, default_use=str(self.default_use).strip(),
                         rooms=list(rooms), **vals, **kw)


class AnnexDrafts:
    def __init__(self):
        self.items: list[AnnexDraft] = []

    def names(self) -> list:
        return [(it.name or "").strip() or f"ANX{i}" for i, it in enumerate(self.items, start=1)]

    def ensure_floors(self, floor_count: int) -> bool:
        changed = False
        for it in self.items:
            if it.floor > floor_count:
                it.floor, changed = max(1, floor_count), True
        return changed

    def to_specs(self, start_station: float, rooms_by_zone: dict = None) -> list:
        rooms_by_zone = rooms_by_zone or {}
        names = self.names()
        unknown = sorted(set(rooms_by_zone) - set(names))
        if unknown:
            raise ValueError(f"실의 구역 '{unknown[0]}' 이(가) 부속 박스 목록에 없습니다")
        return [it.to_spec(f"부속 박스 {i + 1}", start_station, rooms_by_zone.get(n, [])) for i, (it, n) in enumerate(zip(self.items, names))]


def preview(it: AnnexDraft, start_station: float) -> str:
    try:
        sp = it.to_spec("", start_station)
    except ValueError:
        return "→ 입력값을 확인하세요"
    h = sum(sp.heights)
    where = f"STA {sp.s + start_station:g} {'왼쪽' if sp.side > 0 else '오른쪽'} 측벽" if sp.host == "wall" else f"통로 {sp.host_name or '(하나뿐)'} 끝"
    return (f"→ {where}, 내공 {sp.length:g} × {sp.width:g} m, {len(sp.heights)}개 층 (높이 합 {h:g} m), 기본 실 '{sp.default_use}'\n"
            f"   박스 안 실·문은 4.실 탭에서 구역을 이 박스로 (좌표 = 박스 s 0 ~ {sp.length:g}, t −{sp.width / 2:g}(붙는 쪽) ~ +{sp.width / 2:g})")
