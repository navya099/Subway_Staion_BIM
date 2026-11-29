"""정거장 연결 탭 입력의 화면 비의존 모델 (맞붙은 정거장 측벽 연결 개구부: 문자열 초안 → LinkOpeningSpec).

개구부 1개 = 이름(비우면 LK{k}) · 층 · 쪽(+t 왼쪽 | −t 오른쪽) · 시작·끝 STA · 층 바닥(FL)에서 하단 · 높이.
맞닿은 다른 정거장 측벽에도 같은 자리가 자동으로 뚫림 (config.station_link).
"""
from dataclasses import dataclass

from config.station_link import LinkOpeningSpec
from gui.column_draft import _num
from gui.passage_draft import floor_label

SIDE_LABELS = {"왼쪽 (+t)": 1, "오른쪽 (−t)": -1}


@dataclass
class LinkDraft:
    name: str = ""
    floor: int = 1
    side: str = "왼쪽 (+t)"
    sta0: str = ""
    sta1: str = ""
    z0: str = "0"
    height: str = "3"

    def to_spec(self, where: str, start_station: float) -> LinkOpeningSpec:
        if self.side not in SIDE_LABELS:
            raise ValueError(f"{where}: 쪽이 올바르지 않습니다 ('{self.side}')")
        a, b = _num(self.sta0, where, "시작 STA"), _num(self.sta1, where, "끝 STA")
        return LinkOpeningSpec(floor=int(self.floor), side=SIDE_LABELS[self.side], s0=min(a, b) - start_station,
                               s1=max(a, b) - start_station, z0=_num(self.z0, where, "하단 높이"),
                               height=_num(self.height, where, "높이", positive=True), name=str(self.name).strip())


class LinkDrafts:
    def __init__(self):
        self.items: list[LinkDraft] = []

    def ensure_floors(self, n: int):
        for it in self.items:
            it.floor = min(max(1, it.floor), n)

    def to_specs(self, start_station: float) -> list:
        return [it.to_spec(f"정거장 연결 개구부 {i + 1}", start_station) for i, it in enumerate(self.items)]


def preview(it: LinkDraft, floor_count: int) -> str:
    try:
        a, b = float(it.sta0), float(it.sta1)
        return (f"{floor_label(floor_count, it.floor)} {it.side} 측벽 STA {min(a, b):.2f} ~ {max(a, b):.2f} (폭 {abs(b - a):.2f}m), "
                f"FL+{float(it.z0):.2f} ~ FL+{float(it.z0) + float(it.height):.2f} — 맞닿은 정거장 벽도 같은 자리")
    except ValueError:
        return "입력 확인 필요"
