"""11.출입구 탭의 '지붕 위 출입구' 묶음 (EntranceTab 이 출입구 목록 아래에 그림)"""
import tkinter as tk
from tkinter import ttk

from gui import pick_buttons as PB
from gui.pick_fill import num
from gui.roofexit_draft import (LEG_ES, LEG_LABELS, LEG_ST, NUM_FIELDS, STAIR_FIELDS, RoofExitDrafts, RoofLegDraft, RoofPointDraft,
                                SupportDraft, new_draft, preview)
from preview.pick import PATH, POINT

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")


class RoofExitPanel:
    """입력칸 변수: _vars[(번호, 속성)] · [(번호, 묶음, 순번, 속성)] (묶음 = points / supports / legs)"""

    def __init__(self, entries, redraw):
        self.entries, self.redraw = entries, redraw
        self.drafts = RoofExitDrafts()
        entries['roof_exit_drafts'] = self.drafts
        self._vars, self._combos, self._infos = {}, {}, []

    # ------------------------------------------------------------ 편집 동작
    def add(self):
        self.drafts.items.append(new_draft(PB.base_station(self.entries)))
        self.redraw()

    def remove(self, i):
        del self.drafts.items[i]
        self.redraw()

    def add_row(self, i, group, kind=LEG_ES):
        it = self.drafts.items[i]
        p = it.points[-1] if it.points else RoofPointDraft()
        if group == "points":
            it.points.append(RoofPointDraft(p.sta, p.t))
        elif group == "supports":
            it.supports.append(SupportDraft(p.sta, p.t, p.sta, p.t))
        else:
            it.legs.append(RoofLegDraft(kind=kind, sta=p.sta, t=p.t))
        self.redraw()

    def remove_row(self, i, group, k):
        del getattr(self.drafts.items[i], group)[k]
        self.redraw()

    # ------------------------------------------------------------ 위치 선택 (최상층 평면)
    def _floor(self) -> int:
        try:
            return max(1, int(self.entries["floors"].get()))
        except (KeyError, ValueError):
            return 1

    def _pick(self, kind, title, done):
        base = PB.base_station(self.entries)
        PB.request(self, kind, self._floor(), title, lambda pts: done([(num(s + base), num(t)) for s, t in pts]))

    def pick_outline(self, i):
        def done(pts):
            self.drafts.items[i].points[:] = [RoofPointDraft(*p) for p in pts]
            self.redraw()
        self._pick(PATH, f"지붕 위 출입구 {i + 1} 외곽 (벽 안쪽 면, 3점 이상)", done)

    def pick_support(self, i, k):
        def done(pts):
            w = self.drafts.items[i].supports[k]
            (w.sta0, w.t0), (w.sta1, w.t1) = pts
            self.redraw()
        self._pick(PATH, f"받침벽 {k + 1} 시작·끝", lambda pts: done((pts[0], pts[-1])))

    def pick_leg(self, i, k):
        def done(pts):
            g = self.drafts.items[i].legs[k]
            g.sta, g.t = pts[0]
            self.redraw()
        self._pick(POINT, f"지상 구간 {k + 1} " + ("첫 챌판" if self.drafts.items[i].legs[k].kind == LEG_ST else "하부 WP") + " 가운데", done)

    # ------------------------------------------------------------ 그리기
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

    def _entry(self, row, obj, attr, key, width, label=""):
        if label:
            tk.Label(row, text=label, font=FONT).pack(side="left", padx=(6, 0))
        var = tk.StringVar(value=getattr(obj, attr))
        self._vars[key] = var
        var.trace_add("write", lambda *_: (setattr(obj, attr, var.get()), self.refresh_info()))
        e = tk.Entry(row, textvariable=var, width=width, font=FONT)
        e.pack(side="left", padx=(2, 0))
        return e

    def _line(self, box):
        row = tk.Frame(box)
        row.pack(fill="x", pady=(2, 0))
        return row

    def _head(self, box, text, *buttons):
        row = self._line(box)
        tk.Label(row, text=text, font=FONT_B, fg="#4E342E").pack(side="left")
        for label, cmd in buttons:
            (PB.button if "선택" in label else lambda p, t, c: tk.Button(p, text=t, font=FONT, command=c))(row, label, cmd).pack(side="left", padx=(6, 0))

    def _del(self, row, i, group, k):
        tk.Button(row, text="−", font=FONT, width=2, command=lambda: self.remove_row(i, group, k)).pack(side="left", padx=(6, 0))

    def _build(self, body, i, it):
        box = tk.LabelFrame(body, text=f" 지붕 위 출입구 {i + 1} ", font=FONT_B, fg="#BF360C", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=5)
        row = self._line(box)
        self._entry(row, it, "name", (i, "name"), 8, "이름")
        tk.Button(row, text="삭제", font=FONT, command=lambda: self.remove(i)).pack(side="right")
        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        for k, (attr, label, _) in enumerate(NUM_FIELDS):
            cell = tk.Frame(grid)
            cell.grid(row=k // 3, column=k % 3, sticky="w", pady=1)
            self._entry(cell, it, attr, (i, attr), 7, label)

        self._head(box, "외곽 꼭짓점 (벽 안쪽 면)", ("외곽 선택", lambda: self.pick_outline(i)), ("+ 꼭짓점", lambda: self.add_row(i, "points")))
        for k, p in enumerate(it.points):
            if k % 3 == 0:                                    # 한 줄에 세 점
                row = self._line(box)
            tk.Label(row, text=f"{k + 1}", font=FONT, fg="#777777").pack(side="left", padx=(8, 0))
            self._entry(row, p, "sta", (i, "points", k, "sta"), 9, "STA")
            self._entry(row, p, "t", (i, "points", k, "t"), 7, "t")
            self._del(row, i, "points", k)

        self._head(box, "중층 받침벽", ("+ 받침벽", lambda: self.add_row(i, "supports")))
        for k, w in enumerate(it.supports):
            row = self._line(box)
            for attr, label, wd in (("sta0", "시작 STA", 9), ("t0", "t", 7), ("sta1", "끝 STA", 9), ("t1", "t", 7), ("thick", "두께", 5)):
                self._entry(row, w, attr, (i, "supports", k, attr), wd, label)
            PB.button(row, "위치 선택", lambda k=k: self.pick_support(i, k)).pack(side="left", padx=(6, 0))
            self._del(row, i, "supports", k)

        self._head(box, "중층 → 지상", ("+ 에스컬레이터", lambda: self.add_row(i, "legs", LEG_ES)), ("+ 계단", lambda: self.add_row(i, "legs", LEG_ST)))
        for k, g in enumerate(it.legs):
            self._leg(box, i, k, g)
        info = tk.StringVar()
        self._infos.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left", wraplength=820).pack(fill="x", pady=(2, 0))

    def _leg(self, box, i, k, g):
        key = lambda a: (i, "legs", k, a)
        row = self._line(box)
        c = ttk.Combobox(row, values=list(LEG_LABELS), state="readonly", width=10, font=FONT)
        c.set(g.kind)
        c.bind("<<ComboboxSelected>>", lambda e: (setattr(g, "kind", c.get()), self.redraw()))
        c.pack(side="left", padx=(6, 0))
        self._combos[key("kind")] = c
        self._entry(row, g, "name", key("name"), 7, "이름")
        if g.kind == LEG_ES:
            self._entry(row, g, "count", key("count"), 3, "대수")
        self._entry(row, g, "width", key("width"), 5, "폭(비우면 자동)")
        self._entry(row, g, "sta", key("sta"), 9, "STA")
        self._entry(row, g, "t", key("t"), 7, "t")
        self._entry(row, g, "angle", key("angle"), 6, "각도")
        PB.button(row, "위치 선택", lambda: self.pick_leg(i, k)).pack(side="left", padx=(6, 0))
        var = tk.BooleanVar(value=g.forecourt)
        self._vars[key("forecourt")] = var
        var.trace_add("write", lambda *_: setattr(g, "forecourt", bool(var.get())))
        tk.Checkbutton(row, text="앞마당", variable=var, font=FONT).pack(side="left", padx=(4, 0))
        self._del(row, i, "legs", k)
        if g.kind == LEG_ST:
            row = self._line(box)
            tk.Label(row, text="    ", font=FONT).pack(side="left")
            for attr, label in STAIR_FIELDS:
                self._entry(row, g, attr, key(attr), 6, label)
