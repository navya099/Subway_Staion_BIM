import tkinter as tk
from tkinter import ttk

from gui import pick_buttons as PB
from gui.link_draft import SIDE_LABELS, LinkDraft, LinkDrafts, preview
from gui.passage_draft import floor_label
from gui.pick_fill import num
from preview.pick import LINE

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
FIELDS = [("sta0", "시작 STA", 9), ("sta1", "끝 STA", 9), ("z0", "FL 위 하단", 5), ("height", "높이", 5)]


class LinkTab:
    """탭 18: 정거장 연결 — 맞붙은 정거장 측벽 연결 개구부 (이 정거장 측벽에 입력하면 맞닿은 정거장 측벽도 같은 자리를 뚫음).
    슬래브 연결은 6.오프닝 탭의 천장·바닥 슬래브 오프닝이 맞닿은 정거장 슬래브까지 자동으로 뚫음"""

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = LinkDrafts()
        self.entries['link_drafts'] = self.drafts
        self.floor_count = 0
        self._vars, self._combos, self._infos = {}, {}, []

    def build(self):
        tk.Label(self.parent, text="[ 정거장 연결 ]", font=("Malgun Gothic", 10, "bold"), fg="#283593").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=640,
                 text="• 맞붙은 정거장(창 위 '정거장' 에서 추가)의 측벽 연결 개구부: 이 정거장 측벽에 입력하면 바깥면이 맞닿은 정거장 측벽도 "
                      "같은 자리가 뚫림 (닿는 정거장이 없으면 오류)\n"
                      "• 슬래브 연결: 6.오프닝 탭에서 천장(또는 바닥) 슬래브 오프닝을 넣으면 위(아래)에 맞닿은 정거장 슬래브도 같은 모양으로 뚫림\n"
                      "• 떨어진 정거장은 환승통로로 이음 (다음 단계)").pack(anchor="w", padx=15)
        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 측벽 연결 개구부 추가", font=FONT, command=self.add).pack(side="left")
        self.body = tk.Frame(self.parent)
        self.body.pack(fill="both", expand=True, padx=(10, 8), pady=(0, 6))
        self.update_floor_ui()

    def _read_floor_count(self):
        try:
            n = int(self.entries['floors'].get().strip())
        except (KeyError, ValueError):
            return None
        return n if 1 <= n <= 20 else None

    def update_floor_ui(self):
        if not hasattr(self, 'body'):
            return
        n = self._read_floor_count() or self.floor_count or 1
        if n == self.floor_count:
            return
        self.drafts.ensure_floors(n)
        self.floor_count = n
        self.render()

    def add(self):
        base = PB.base_station(self.entries)
        self.drafts.items.append(LinkDraft(floor=max(1, self.floor_count), sta0=num(base + 20.0), sta1=num(base + 26.0)))
        self.render()

    def remove(self, i):
        del self.drafts.items[i]
        self.render()

    def set_attr(self, i, attr, value):
        setattr(self.drafts.items[i], attr, value)
        self.refresh_info()

    def pick(self, i):
        """미리보기 평면에서 개구부 시작·끝 두 점 (STA, 쪽 = t 평균 부호)"""
        it = self.drafts.items[i]

        def done(pts):
            (s0, t0), (s1, t1) = pts[0], pts[1]
            base = PB.base_station(self.entries)
            self._vars[(i, "sta0")].set(num(base + min(s0, s1)))
            self._vars[(i, "sta1")].set(num(base + max(s0, s1)))
            it.side = next(k for k, v in SIDE_LABELS.items() if v == (1 if t0 + t1 >= 0 else -1))
            self.render()
        PB.request(self, LINE, it.floor, f"정거장 연결 개구부 {i + 1}", done)

    def render(self):
        if not hasattr(self, "body"):
            return
        for w in self.body.winfo_children():
            w.destroy()
        self._vars.clear()
        self._combos.clear()
        self._infos = []
        if not self.drafts.items:
            tk.Label(self.body, text="측벽 연결 개구부 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build(i, it)
        self.refresh_info()

    def _entry(self, parent, i, attr, width):
        var = tk.StringVar(value=getattr(self.drafts.items[i], attr))
        self._vars[(i, attr)] = var
        var.trace_add("write", lambda *_: self.set_attr(i, attr, var.get()))
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def _build(self, i, it):
        box = tk.LabelFrame(self.body, text=f" 연결 개구부 {i + 1} ", font=FONT_B, fg="#283593", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 0), pady=4)
        row = tk.Frame(box)
        row.pack(fill="x")
        tk.Label(row, text="이름", font=FONT).pack(side="left")
        self._entry(row, i, "name", 7).pack(side="left", padx=(2, 6))
        tk.Label(row, text="층", font=FONT).pack(side="left")
        floors = [floor_label(self.floor_count, k) for k in range(1, self.floor_count + 1)]
        f = ttk.Combobox(row, values=floors, state="readonly", width=5, font=FONT)
        f.current(min(it.floor, len(floors)) - 1)
        f.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "floor", f.current() + 1))
        f.pack(side="left", padx=(2, 6))
        self._combos[(i, "floor")] = f
        c = ttk.Combobox(row, values=list(SIDE_LABELS), state="readonly", width=10, font=FONT)
        c.set(it.side)
        c.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "side", c.get()))
        c.pack(side="left", padx=(0, 6))
        self._combos[(i, "side")] = c
        PB.button(row, "위치 선택", lambda: self.pick(i)).pack(side="left")
        tk.Button(row, text="삭제", font=FONT, command=lambda: self.remove(i)).pack(side="right")
        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        for attr, label, w in FIELDS:
            tk.Label(row, text=label, font=FONT).pack(side="left")
            self._entry(row, i, attr, w).pack(side="left", padx=(2, 8))
        info = tk.StringVar(value="")
        self._infos.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left", wraplength=620).pack(fill="x", pady=(2, 0))

    def refresh_info(self):
        for var, it in self._infos:
            var.set(preview(it, self.floor_count))
