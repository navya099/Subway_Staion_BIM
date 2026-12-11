import tkinter as tk
from tkinter import ttk

from gui import pick_buttons as PB
from gui.incline_draft import METHODS, SIDE_LABELS, InclineDraft, InclineDrafts, preview
from gui.passage_draft import VertexDraft, floor_label
from gui.pick_fill import num
from preview.pick import PATH

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
NONE = "(고르세요)"
ROW1 = [("sta", "터널 STA", 9), ("target_floor", "상대 층", 3)]
ROW1_PATH = [("target_floor", "상대 층", 3), ("esc_seg", "에스컬레이터 구간", 3)]
ROW2 = [("inner_width", "내공 폭", 5), ("wall_h", "벽 높이", 5), ("arch_r", "아치 반경(비우면 반원)", 5),
        ("lining_t", "라이닝", 4), ("floor_t", "바닥", 4)]
ROW3 = [("esc_count", "에스컬레이터 대수", 3), ("esc_angle", "경사각°", 4), ("lower_margin", "하부 여유", 4),
        ("top_margin", "상부 여유", 4)]


class InclineTab:
    """탭 20: 경사갱 — 이 (개착) 정거장 벽에서 깊은 터널 정거장 라이닝 옆면까지 에스컬레이터 경사 터널.
    상대 정거장 목록은 entries['station_names']() (편집 중이 아닌 정거장 — 터널 단면이어야 함, 검사가 알림)"""

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = InclineDrafts()
        self.entries['incline_drafts'] = self.drafts
        self.floor_count = 0
        self._vars, self._combos, self._infos = {}, {}, []

    def build(self):
        tk.Label(self.parent, text="[ 경사갱 ]", font=("Malgun Gothic", 10, "bold"), fg="#283593").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=640,
                 text="• 깊은 터널 정거장(창 위 '정거장' 에서 추가, 1.선형 탭 본체 단면 = 터널)의 라이닝 옆면 ~ 이 정거장 벽을 잇는 "
                      "에스컬레이터 경사 터널 (단면 = 연직 벽 + 상부 아치 + 평평한 바닥)\n"
                      "• 터널 정거장에서 넣어도 됨 — 그때 상대 = 개착 정거장, '이 정거장 층' = 터널 층, '상대 층' = 개착 층 (배치는 개착 정거장 쪽에 들어감)\n"
                      "• 경사갱 축 = 터널 STA 에서 터널 선형에 직각(바깥쪽), 위 끝 = 축이 처음 닿는 개착 정거장 측벽 또는 단부벽 (자동, 벽에 직각이어야 함)\n"
                      "• 아래 끝 = 터널 층 FL, 위 끝 = 개착 층 FL — 두 벽에 경사갱 내공 크기의 개구부가 자동으로 뚫림\n"
                      "• 경로 방식: 꺾임점(이 정거장 STA·t)만 넣음 — 첫 꺾임점에서 터널 선형에 직각으로 아래 끝, 마지막 꺾임점에서 개착 정거장 벽에 "
                      "직각으로 위 끝(자동), 꺾임(≤ 90°)은 수평 구간에서 연귀, 에스컬레이터는 '에스컬레이터 구간' 하나(1 = 터널 쪽 첫 구간)").pack(anchor="w", padx=15)
        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 경사갱 추가", font=FONT, command=self.add).pack(side="left")
        self.body = tk.Frame(self.parent)
        self.body.pack(fill="both", expand=True, padx=(10, 8), pady=(0, 6))
        self.update_floor_ui()

    def station_names(self) -> list:
        fn = self.entries.get("station_names")
        return list(fn()) if callable(fn) else []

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
        names = self.station_names()
        self.drafts.items.append(InclineDraft(target=names[0] if names else "", floor=max(1, self.floor_count)))
        self.render()

    def remove(self, i):
        del self.drafts.items[i]
        self.render()

    def set_attr(self, i, attr, value):
        setattr(self.drafts.items[i], attr, value)
        self.refresh_info()

    def render(self):
        if not hasattr(self, "body"):
            return
        for w in self.body.winfo_children():
            w.destroy()
        self._vars.clear()
        self._combos.clear()
        self._infos = []
        if not self.drafts.items:
            tk.Label(self.body, text="경사갱 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build(i, it)
        self.refresh_info()

    def _entry(self, parent, i, attr, width):
        var = tk.StringVar(value=getattr(self.drafts.items[i], attr))
        self._vars[(i, attr)] = var
        var.trace_add("write", lambda *_: self.set_attr(i, attr, var.get()))
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def _fields(self, box, i, fields):
        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        for attr, label, w in fields:
            tk.Label(row, text=label, font=FONT).pack(side="left")
            self._entry(row, i, attr, w).pack(side="left", padx=(2, 8))
        return row

    def _build(self, i, it):
        box = tk.LabelFrame(self.body, text=f" 경사갱 {i + 1} ", font=FONT_B, fg="#283593", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 0), pady=4)
        row = tk.Frame(box)
        row.pack(fill="x")
        tk.Label(row, text="이름", font=FONT).pack(side="left")
        self._entry(row, i, "name", 7).pack(side="left", padx=(2, 6))
        tk.Label(row, text="이 정거장 층", font=FONT).pack(side="left")
        floors = [floor_label(self.floor_count, k) for k in range(1, self.floor_count + 1)]
        f = ttk.Combobox(row, values=floors, state="readonly", width=5, font=FONT)
        f.current(min(it.floor, len(floors)) - 1)
        f.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "floor", f.current() + 1))
        f.pack(side="left", padx=(2, 6))
        self._combos[(i, "floor")] = f
        tk.Label(row, text="상대", font=FONT).pack(side="left")
        names = self.station_names()
        if it.target and it.target not in names:
            names = names + [it.target]                          # 지금 없는 이름도 그대로 보임 (검사가 알림)
        values = [NONE] + names
        t = ttk.Combobox(row, values=values, state="readonly", width=14, font=FONT)
        t.set(it.target if it.target in values else NONE)
        t.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "target", "" if t.get() == NONE else t.get()))
        t.pack(side="left", padx=(2, 6))
        self._combos[(i, "target")] = t
        m = ttk.Combobox(row, values=list(METHODS), state="readonly", width=8, font=FONT)
        m.set(it.method)
        m.bind("<<ComboboxSelected>>", lambda e: self.set_method(i, m.get()))
        m.pack(side="left", padx=(0, 6))
        self._combos[(i, "method")] = m
        if not it.is_path:
            c = ttk.Combobox(row, values=list(SIDE_LABELS), state="readonly", width=10, font=FONT)
            c.set(it.side)
            c.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "side", c.get()))
            c.pack(side="left", padx=(0, 6))
            self._combos[(i, "side")] = c
        tk.Label(row, text="마감", font=FONT).pack(side="left")
        fd = self.entries.get("finish_drafts")
        fnames = ["(통로)"] + (fd.names() if fd is not None else [])
        fc = ttk.Combobox(row, values=fnames, state="readonly", width=8, font=FONT)
        fc.set(it.finish if it.finish in fnames else fnames[0])
        fc.bind("<<ComboboxSelected>>", lambda e: self.set_attr(i, "finish", fc.get()))
        fc.pack(side="left", padx=(2, 6))
        self._combos[(i, "finish")] = fc
        tk.Button(row, text="삭제", font=FONT, command=lambda: self.remove(i)).pack(side="right")
        if it.is_path:
            self._fields(box, i, ROW1_PATH)
            self._path_table(box, i, it)
        else:
            self._fields(box, i, ROW1)
        self._fields(box, i, ROW2)
        self._fields(box, i, ROW3)
        info = tk.StringVar(value="")
        self._infos.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left", wraplength=620).pack(fill="x", pady=(2, 0))

    def set_method(self, i, method):
        it = self.drafts.items[i]
        if it.method == method:
            return
        it.method = method
        self.render()

    def _path_table(self, box, i, it):
        tab = tk.Frame(box)
        tab.pack(fill="x", pady=(4, 0))
        tk.Label(tab, text="꺾임점", font=FONT).grid(row=0, column=0, sticky="w")
        tk.Label(tab, text="STA", font=FONT).grid(row=0, column=1)
        tk.Label(tab, text="t (왼쪽 +)", font=FONT).grid(row=0, column=2)
        for k, v in enumerate(it.vertices):
            tk.Label(tab, text=f"{k + 1}", font=FONT).grid(row=k + 1, column=0)
            for col, attr, w in ((1, "x", 10), (2, "y", 8)):
                var = tk.StringVar(value=getattr(v, attr))
                self._vars[(i, f"v{k}_{attr}")] = var
                var.trace_add("write", lambda *_, v=v, a=attr, var=var: self.set_vertex(v, a, var.get()))
                tk.Entry(tab, textvariable=var, width=w, font=FONT).grid(row=k + 1, column=col, padx=2)
            tk.Button(tab, text="−", font=FONT, command=lambda k=k: self.remove_vertex(i, k)).grid(row=k + 1, column=3, padx=2)
        bar = tk.Frame(box)
        bar.pack(fill="x", pady=(2, 0))
        tk.Button(bar, text="+ 꺾임점", font=FONT, command=lambda: self.add_vertex(i)).pack(side="left")
        PB.button(bar, "경로 선택 (미리보기에서 클릭)", lambda: self.pick_path(i)).pack(side="left", padx=(6, 0))

    def set_vertex(self, v, attr, value):
        setattr(v, attr, value)
        self.refresh_info()

    def add_vertex(self, i):
        vs = self.drafts.items[i].vertices
        vs.append(VertexDraft(x=vs[-1].x if vs else num(PB.base_station(self.entries)), y=vs[-1].y if vs else "0"))
        self.render()

    def remove_vertex(self, i, k):
        del self.drafts.items[i].vertices[k]
        self.render()

    def pick_path(self, i):
        """미리보기 평면(이 정거장 층)에서 꺾임점을 고름 — 표를 고른 점으로 바꿈"""
        it = self.drafts.items[i]

        def done(pts):
            base = PB.base_station(self.entries)
            it.vertices[:] = [VertexDraft(num(base + s), num(t)) for s, t in pts]
            self.render()
        PB.request(self, PATH, it.floor, f"경사갱 {i + 1} 꺾임점", done)

    def refresh_info(self):
        for var, it in self._infos:
            var.set(preview(it))
