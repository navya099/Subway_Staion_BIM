import tkinter as tk
from tkinter import ttk

from gui import pick_buttons as PB
from gui.annex_draft import HOST_LABELS, OPEN_FIELDS, SIDE_LABELS, SIZE_FIELDS, AnnexDraft, AnnexDrafts, preview
from gui.passage_draft import floor_label
from gui.pick_fill import num
from preview.pick import POINT
from rooms.room_spec import ROOM_USES

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")


class AnnexTab:
    """탭 17: 부속 박스 (외부 화장실 등 본체 밖 구조물) — 본체 측벽 옆 또는 출구통로 끝에 붙는 RC 박스 + 출입 개구부.
    박스 안 실·문은 4.실 탭에서 '구역' 을 이 박스로 골라 입력 (마감·천장 기구는 마감표 그대로)"""

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = AnnexDrafts()
        self.entries['annex_drafts'] = self.drafts
        self.floor_count = 0
        self._vars, self._combos, self._infos = {}, {}, []

    def build(self):
        tk.Label(self.parent, text="[ 부속 박스 ]", font=("Malgun Gothic", 10, "bold"), fg="#5D4037").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=640,
                 text="• 외부 화장실·기계실처럼 본체 밖에 붙는 RC 박스 (자기 벽·슬래브) + 출입 개구부\n"
                      "• 본체 측벽 옆: 붙는 층·개구부 중심 STA·쪽, 개구부를 본체 벽과 박스 벽에 함께 뚫음\n"
                      "• 출구통로 끝: 짧은 통로를 10.통로 탭에서 만들고 그 끝에 붙임 (개구부 = 통로 내공, 박스는 통로에 직각)\n"
                      "• 박스 안 실·문은 4.실 탭에서 '구역' 을 이 박스로 (좌표 = 박스 s·t), 나머지는 기본 실 용도").pack(anchor="w", padx=15)
        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 부속 박스 추가", font=FONT, command=self.add).pack(side="left")
        wrap = tk.Frame(self.parent)
        wrap.pack(fill="both", expand=True, padx=(10, 0), pady=(0, 6))
        self.canvas = tk.Canvas(wrap, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas)
        win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.parent.bind("<Map>", lambda e: self.render())                  # 탭을 열 때 통로 목록 다시 읽음
        self.update_floor_ui()

    # ------------------------------------------------------------------ 층수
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

    def floor_choices(self) -> list:
        return [floor_label(self.floor_count, k) for k in range(1, self.floor_count + 1)]

    def passage_names(self) -> list:
        pd = self.entries.get("passage_drafts")
        return [it.name.strip() or f"P{i}" for i, it in enumerate(pd.items, start=1)] if pd is not None else []

    # ------------------------------------------------------------------ 편집
    def add(self):
        self.drafts.items.append(AnnexDraft(floor=max(1, self.floor_count), sta=num(PB.base_station(self.entries) + 30.0)))
        self.render()

    def remove(self, i):
        del self.drafts.items[i]
        self.render()

    def set_attr(self, i, attr, value):
        setattr(self.drafts.items[i], attr, value)
        if attr == "host":
            self.render()
        else:
            self.refresh_info()

    def pick(self, i):
        """미리보기 평면에서 개구부 중심 (STA, 쪽 = t 부호)"""
        it = self.drafts.items[i]

        def done(pts):
            s, t = pts[0]
            self._vars[(i, "sta")].set(num(PB.base_station(self.entries) + s))
            side = next(k for k, v in SIDE_LABELS.items() if v == (1 if t >= 0 else -1))
            it.side = side
            self.render()
        PB.request(self, POINT, it.floor, f"부속 박스 {i + 1} 개구부 위치", done)

    # ------------------------------------------------------------------ 그리기
    def render(self):
        if not hasattr(self, "body"):
            return
        pos = self.canvas.yview()[0]
        for w in self.body.winfo_children():
            w.destroy()
        self._vars.clear()
        self._combos.clear()
        self._infos = []
        if not self.drafts.items:
            tk.Label(self.body, text="부속 박스 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build(i, it)
        self.refresh_info()
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)

    def _combo(self, parent, i, attr, values, width, editable=False):
        c = ttk.Combobox(parent, values=values, state="normal" if editable else "readonly", width=width, font=FONT)
        c.set(getattr(self.drafts.items[i], attr))
        if editable:
            var = tk.StringVar(value=getattr(self.drafts.items[i], attr))
            self._vars[(i, attr)] = var
            c.configure(textvariable=var)
            var.trace_add("write", lambda *_: self.set_attr(i, attr, var.get()))
        else:
            c.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, attr, c.get()))
        self._combos[(i, attr)] = c
        return c

    def _entry(self, parent, i, attr, width):
        var = tk.StringVar(value=getattr(self.drafts.items[i], attr))
        self._vars[(i, attr)] = var
        var.trace_add("write", lambda *_: self.set_attr(i, attr, var.get()))
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def _build(self, i, it):
        box = tk.LabelFrame(self.body, text=f" 부속 박스 {i + 1} ", font=FONT_B, fg="#5D4037", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=4)
        row = tk.Frame(box)
        row.pack(fill="x")
        tk.Label(row, text="이름", font=FONT).pack(side="left")
        self._entry(row, i, "name", 9).pack(side="left", padx=(2, 6))
        tk.Label(row, text="위치", font=FONT).pack(side="left")
        self._combo(row, i, "host", list(HOST_LABELS), 11).pack(side="left", padx=(2, 6))
        tk.Label(row, text="기본 실", font=FONT).pack(side="left")
        self._combo(row, i, "default_use", ROOM_USES, 8, editable=True).pack(side="left", padx=(2, 0))
        tk.Button(row, text="삭제", font=FONT, command=lambda: self.remove(i)).pack(side="right")

        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        if it.is_wall:
            tk.Label(row, text="층", font=FONT).pack(side="left")
            floors = self.floor_choices()
            f = ttk.Combobox(row, values=floors, state="readonly", width=5, font=FONT)
            f.current(min(it.floor, len(floors)) - 1)
            f.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "floor", f.current() + 1))
            f.pack(side="left", padx=(2, 6))
            self._combos[(i, "floor")] = f
            tk.Label(row, text="개구부 중심 STA", font=FONT).pack(side="left")
            self._entry(row, i, "sta", 9).pack(side="left", padx=(2, 6))
            self._combo(row, i, "side", list(SIDE_LABELS), 9).pack(side="left", padx=(0, 6))
            PB.button(row, "위치 선택", lambda: self.pick(i)).pack(side="left")
        else:
            tk.Label(row, text="통로", font=FONT).pack(side="left")
            names = self.passage_names()
            c = self._combo(row, i, "host_name", [""] + names, 10)
            c.pack(side="left", padx=(2, 6))
            tk.Label(row, text="(비우면 하나뿐인 통로, 끝 폐합·출입구 없이)", font=("Malgun Gothic", 8), fg="#777777").pack(side="left")

        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        fields = [("heights", "층 높이 (쉼표, 아래부터)", None)] + SIZE_FIELDS + (OPEN_FIELDS if it.is_wall else [])
        for k, (attr, label, _) in enumerate(fields):
            r, c = divmod(k, 3) if attr != "heights" else (0, 0)
            if attr != "heights":
                r, c = divmod(k + 2, 3)
            tk.Label(grid, text=label, font=FONT).grid(row=r, column=2 * c, sticky="w", padx=(0 if c == 0 else 8, 2), pady=1)
            self._entry(grid, i, attr, 16 if attr == "heights" else 6).grid(row=r, column=2 * c + 1, sticky="w",
                                                                        columnspan=3 if attr == "heights" else 1)
        info = tk.StringVar(value="")
        self._infos.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left", wraplength=620).pack(fill="x", pady=(2, 0))

    def refresh_info(self):
        for var, it in self._infos:
            var.set(preview(it, PB.base_station(self.entries)))
