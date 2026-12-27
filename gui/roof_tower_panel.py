"""12.환기구 탭의 '지붕 위 환기탑' 묶음 (VentTab 이 환기구 목록 아래에 그림)"""
import tkinter as tk
from tkinter import ttk

from gui import pick_buttons as PB
from gui.pick_fill import num
from gui.roof_tower_draft import AXIS, CHAMBER_FIELDS, NUM_FIELDS, RoofTowerDraft, RoofTowerDrafts, preview
from preview.pick import POINT

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")


class RoofTowerPanel:
    """입력칸 변수: _vars[(번호, 속성)]"""

    def __init__(self, entries, redraw):
        self.entries, self.redraw = entries, redraw
        self.drafts = RoofTowerDrafts()
        entries['roof_tower_drafts'] = self.drafts
        self._vars, self._combos, self._infos = {}, {}, []

    def add(self):
        self.drafts.items.append(RoofTowerDraft(sta=f"{PB.base_station(self.entries) + 10.0:g}"))
        self.redraw()

    def remove(self, i):
        del self.drafts.items[i]
        self.redraw()

    def pick(self, i):
        """미리보기 최상층 평면 한 점 → 천장 슬래브 개구부 가운데"""
        base = PB.base_station(self.entries)
        try:
            floor = max(1, int(self.entries["floors"].get()))
        except (KeyError, ValueError):
            floor = 1

        def done(pts):
            it = self.drafts.items[i]
            it.sta, it.t = num(pts[0][0] + base), num(pts[0][1])
            self.redraw()
        PB.request(self, POINT, floor, f"환기탑 {i + 1} 개구부 가운데", done)

    def render(self, body):
        self._vars.clear()
        self._combos.clear()
        self._infos.clear()
        for i, it in enumerate(self.drafts.items):
            self._build(body, i, it)
        self.refresh_info()

    def refresh_info(self):
        for var, it in self._infos:
            var.set(preview(it))

    def _entry(self, row, obj, attr, key, width, label):
        tk.Label(row, text=label, font=FONT).pack(side="left", padx=(6, 0))
        var = tk.StringVar(value=getattr(obj, attr))
        self._vars[key] = var
        var.trace_add("write", lambda *_: (setattr(obj, attr, var.get()), self.refresh_info()))
        tk.Entry(row, textvariable=var, width=width, font=FONT).pack(side="left", padx=(2, 0))

    def _line(self, box):
        row = tk.Frame(box)
        row.pack(fill="x", pady=(3, 0))
        return row

    def _build(self, body, i, it):
        box = tk.LabelFrame(body, text=f" 지붕 위 환기탑 {i + 1} ", font=FONT_B, fg="#01579B", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=5)
        row = self._line(box)
        self._entry(row, it, "name", (i, "name"), 10, "이름")
        self._entry(row, it, "sta", (i, "sta"), 9, "개구부 가운데 STA")
        self._entry(row, it, "t", (i, "t"), 7, "t")
        PB.button(row, "위치 선택", lambda: self.pick(i)).pack(side="left", padx=(6, 0))
        tk.Button(row, text="삭제", font=FONT, command=lambda: self.remove(i)).pack(side="right")
        row = self._line(box)
        self._entry(row, it, "cells_s", (i, "cells_s"), 16, "s 방향 칸 (쉼표)")
        self._entry(row, it, "cells_t", (i, "cells_t"), 16, "t 방향 칸 (쉼표)")
        var = tk.BooleanVar(value=bool(it.grill))
        self._vars[(i, "grill")] = var
        var.trace_add("write", lambda *_: setattr(it, "grill", bool(var.get())))
        tk.Checkbutton(row, text="윗면 그릴", variable=var, font=FONT).pack(side="left", padx=(8, 0))
        cells = [(a, lb) for a, lb, _ in NUM_FIELDS]
        cells.insert(2, ("top_wall_t", "지표 부근 벽 두께 (비우면 같음)"))
        for k, (attr, label) in enumerate(cells):
            if k % 3 == 0:
                row = self._line(box)
            self._entry(row, it, attr, (i, attr), 6, label)
        row = self._line(box)
        for attr, label, _ in CHAMBER_FIELDS:
            self._entry(row, it, attr, (i, attr), 6, label)
            if attr == "shift":
                c = ttk.Combobox(row, values=list(AXIS), state="readonly", width=12, font=FONT)
                c.set(it.shift_axis)
                c.bind("<<ComboboxSelected>>", lambda e, cc=c: (setattr(it, "shift_axis", cc.get()), self.refresh_info()))
                c.pack(side="left", padx=(2, 0))
                self._combos[(i, "shift_axis")] = c
        info = tk.StringVar()
        self._infos.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left", wraplength=820).pack(fill="x", pady=(2, 0))
