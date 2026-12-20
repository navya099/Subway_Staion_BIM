"""보강 거더 입력의 화면 비의존 모델 (6.오프닝 탭 '보강 거더'): 직접 입력 목록 + 오프닝 둘레 자동 설정 → GirderSpec·GirderSettings"""
from dataclasses import dataclass

from gui.column_draft import _num
from girders.girder_spec import GirderSettings, GirderSpec


@dataclass
class GirderDraft:
    """거더 1개 (입력창 문자열). slab = 매달린 슬래브 번호 (1 ~ 층수), 축선 = 시작 (STA, t) → 끝 (STA, t) — s 또는 t 방향"""
    name: str = ""
    slab: int = 1
    sta0: str = "0"
    t0: str = "0"
    sta1: str = "10"
    t1: str = "0"
    width: str = "0.6"
    depth: str = "0.6"


@dataclass
class GirderSettingsDraft:
    """오프닝 둘레 자동 거더 (GUI 기본 끔)"""
    auto: bool = False
    stairs: bool = True
    escalators: bool = True
    width: str = "0.6"
    depth: str = "0.6"

    def to_settings(self) -> GirderSettings:
        if not self.auto:
            return GirderSettings(auto=False)
        where = "자동 거더"
        return GirderSettings(auto=True, stairs=bool(self.stairs), escalators=bool(self.escalators),
                              width=_num(self.width, where, "폭", positive=True),
                              depth=_num(self.depth, where, "깊이", positive=True))


class GirderDrafts:
    def __init__(self):
        self.items: list[GirderDraft] = []
        self.settings = GirderSettingsDraft()

    def ensure_floors(self, floor_count: int) -> bool:
        changed = False
        for it in self.items:
            if it.slab > floor_count:
                it.slab = floor_count
                changed = True
        return changed

    def to_specs(self, start_station: float) -> list:
        out = []
        for i, it in enumerate(self.items, start=1):
            where = f"거더 {i}" + (f"({it.name.strip()})" if it.name.strip() else "")
            out.append(GirderSpec(slab=int(it.slab),
                                  s0=_num(it.sta0, where, "시작 STA") - start_station, t0=_num(it.t0, where, "시작 t"),
                                  s1=_num(it.sta1, where, "끝 STA") - start_station, t1=_num(it.t1, where, "끝 t"),
                                  width=_num(it.width, where, "폭", positive=True),
                                  depth=_num(it.depth, where, "깊이", positive=True), name=it.name.strip()))
        return out


def preview(it: GirderDraft) -> str:
    try:
        a, b = (float(it.sta0), float(it.t0)), (float(it.sta1), float(it.t1))
        w, d = float(it.width), float(it.depth)
    except ValueError:
        return "→ 입력값을 확인하세요"
    if abs(a[1] - b[1]) < 1e-9 and abs(a[0] - b[0]) > 1e-9:
        return f"→ s 방향 {abs(b[0] - a[0]):g}m, {w * 1000:.0f} × {d * 1000:.0f} (슬래브 하면 아래)"
    if abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > 1e-9:
        return f"→ t 방향 {abs(b[1] - a[1]):g}m, {w * 1000:.0f} × {d * 1000:.0f} (슬래브 하면 아래)"
    return "→ 축선은 s 방향(두 t 같음) 또는 t 방향(두 STA 같음)이어야 합니다"
