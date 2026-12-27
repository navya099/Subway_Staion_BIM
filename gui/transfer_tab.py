import tkinter as tk

from gui.passage_tab import FONT, PassageTab
from gui.transfer_draft import TransferDrafts, default_draft, preview

NONE = "(없음)"


class TransferTab(PassageTab):
    """탭 19: 환승통로 (다중 정거장 — 떨어진 두 정거장을 잇는 통로, config.station_transfer)

    출구통로와 같은 경로 표 + 상대 정거장·층. 첫 꼭짓점 = 이 정거장 측벽, 끝 꼭짓점 = 상대 정거장 측벽(자동, 마지막 입력 꼭짓점에서 직각),
    두 측벽에 통로 내공 크기의 개구부가 자동으로 뚫림. 상대 정거장 목록은 entries['station_names']() (앱이 넣음 — 편집 중이 아닌 정거장)
    """
    WHAT = "환승통로"
    DRAFTS_KEY = "transfer_drafts"
    TITLE_COLOR = "#AD1457"
    JOINTS = (("시작 접합부 (이 정거장 측벽)", "s_"), ("끝 접합부 (상대 정거장 측벽)", "e_"))
    HELP = ("• 떨어진 다른 정거장까지 잇는 통로 — 경로 입력은 출구통로와 같음\n"
            "• 첫 꼭짓점은 이 정거장 측벽 바깥면 위(t 를 비우면 자동), 첫 구간은 본체에 직각\n"
            "• 끝 꼭짓점은 넣지 않음: 마지막 꼭짓점에서 상대 정거장 측벽에 직각으로 자동 연결\n"
            "• 마지막 꼭짓점 높이는 비우면 상대 층 FL (마지막 구간 수평), 높이차는 경사 통로로\n"
            "• 두 정거장 측벽에 개구부가 자동으로 뚫림 — 폭·높이를 비우면 통로 내공 크기\n"
            "• 보강 기둥·거더(측벽 속)·통로 보강 틀은 0 이면 없음. 바닥 채움은 FL 아래로 내려감(내공 높이에 포함)\n"
            "• 끝 높이: 상대 층 FL 보다 높은 곳에 뚫을 때 그 높이 (개구부 하단, 그 아래는 '벽 보강 아래 거더')\n"
            "• 이 정거장이 원형 수직구면 첫 꼭짓점은 자동(라이닝 바깥) — 두 번째 꼭짓점에서 수직구 중심으로 붙음\n"
            "• 아치 단면: 연직 벽 + 위 원호·양옆 원호 천장, 내공 높이 = 구조 바닥 ~ 꼭대기, 라이닝 두께 = 벽 두께")

    def _new_drafts(self):
        return TransferDrafts()

    def station_names(self) -> list:
        fn = self.entries.get("station_names")
        return list(fn()) if callable(fn) else []

    def passage_names(self) -> list:
        return [it.name.strip() or f"TR{k + 1}" for k, it in enumerate(self.drafts.items)]

    def add_passage(self):
        top = max(1, self.floor_count)
        sta = self._float('start_station', 0.0) + 30.0
        names = self.station_names()
        self.drafts.items.append(default_draft(top, sta, self._t_face(top), names[0] if names else ""))
        self.render()

    def set_target(self, idx, label: str):
        self.drafts.items[idx].target = "" if label == NONE else label
        self.refresh_info()

    def _top_extra(self, top, i, it):
        """상대 정거장 · 상대 층"""
        tk.Label(top, text="상대", font=FONT).pack(side="left", padx=(8, 0))
        names = self.station_names()
        if it.target and it.target not in names:
            names = names + [it.target]                          # 지금 없는 이름도 그대로 보임 (검사가 알림)
        values = [NONE] + names
        self._combo(top, i, "target", values, it.target if it.target in values else NONE,
                    lambda c, k=i: self.set_target(k, c.get()), width=10).pack(side="left", padx=(2, 0))
        tk.Label(top, text="층", font=FONT).pack(side="left", padx=(4, 0))
        self._entry(top, it, "target_floor", (i, "target_floor"), width=3).pack(side="left", padx=(2, 0))
        tk.Label(top, text="끝 높이", font=FONT).pack(side="left", padx=(4, 0))
        self._entry(top, it, "end_dz", (i, "end_dz"), width=5).pack(side="left", padx=(2, 0))

    def refresh_info(self):
        start = self._float('start_station', 0.0)
        sec = self.entries.get('section')
        shaft = sec is not None and "수직구" in str(sec.get())
        for var, it in self._info_vars:
            var.set(preview(it, start, shaft))
