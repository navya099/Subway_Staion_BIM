import tkinter as tk
from tkinter import ttk
from gui import pick_buttons as PB

from gui.stair_draft import DIRECTIONS, StairDraft, StairDrafts, preview
from gui.enclosure_draft import NUM_FIELDS as ENC_NUM, EnclosureDraft, preview as enc_preview
from gui.smoke_draft import NUM_FIELDS as SMOKE_NUM, SmokeDraft, preview as smoke_preview
from gui.ustair_draft import ENC_FIELDS as U_ENC, EXIT_FIELDS as U_EXIT, NUM_FIELDS as U_NUM, TURNS, UStairDraft, UStairDrafts, preview as u_preview
from gui.upper_stop import ABOVE, climb_choices, climb_height, climb_stops, stop_count, stop_list
from gui.railing_draft import NUM_FIELDS as RAIL_NUM, TEXT_FIELDS as RAIL_TEXT, RailingDraft, preview as rail_preview

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
ENTRY_W = 8

# (라벨, 속성) 2열 배치
_FIELDS = [("시작 STA", "sta_start", "t 값", "t_center"),         # t 값 = t 기준점의 t (벽 마감면 기준이면 이격)
           ("폭", "width", "단높이 상한", "riser_max"),
           ("단너비", "tread", "런 높이 상한", "flight_rise_max"),
           ("계단참 길이", "landing_len", "슬래브 두께", "waist_t"),
           ("머리 높이", "headroom", "오프닝 옆 여유", "side_clear")]


class StairTab:
    """탭 5: 직선 계단 (런 + 중간 계단참, 위층 슬래브 오프닝 자동 생성)

    - 위치: 첫 단이 시작되는 STA + 오르는 방향, t 위치 + 폭 (t 는 기둥·오프닝과 같은 좌표)
    - 단수는 단높이 상한으로 자동(올림), 한 런 높이가 런 높이 상한을 넘지 않도록 계단참을 자동으로 넣는다
    - 위층 슬래브는 머리 높이가 부족한 구간부터 계단 상단까지 자동으로 뚫린다
    - 입력값은 StairDrafts(화면 비의존 초안)에 저장되고, 성과물 출력 시 TkAdapter 가 StairSpec 으로 변환한다.
    """

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = StairDrafts()
        self.entries['stair_drafts'] = self.drafts
        self.railing = RailingDraft()                   # 오프닝 유리난간 (계단·ESC 공통)
        self.entries['railing_draft'] = self.railing
        self.enclosure = EnclosureDraft()               # 계단·ESC 옆 벽체 + 하부 창고
        self.entries['enclosure_draft'] = self.enclosure
        self.smoke = SmokeDraft()                       # 입구 천장 제연경계벽
        self.entries['smoke_draft'] = self.smoke
        self.ustairs = UStairDrafts()                   # U자 꺾임 계단 (특별피난계단)
        self.entries['ustair_drafts'] = self.ustairs
        self._u_info = []                               # (StringVar, UStairDraft)
        self.floor_count = self.stop_count = 0
        self.top_name = ABOVE                # 최상층 위로 오를 때 도착 이름
        self._vars = {}            # 테스트/갱신용: (번호, 필드) → StringVar
        self._info_vars = []       # (StringVar, StairDraft) 미리보기
        self._combos = {}          # (번호, 'floor'|'direction') → Combobox

    # ------------------------------------------------------------------ 구성
    def build(self):
        tk.Label(self.parent, text="[ 계단 ]", font=("Malgun Gothic", 10, "bold"),
                 fg="#6A1B9A").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=430,
                 text="• 길이 단위는 모두 m.  직선 계단 (런 + 중간 계단참)\n"
                      "• 시작 STA: 첫 단의 절대 STA.  오르는 방향으로 계단이 이어짐\n"
                      "• 단수는 단높이 상한으로 자동, 계단참은 런 높이 상한으로 자동\n"
                      "• 최하층에서 승강장 안에 놓이면 승강장 상면에서 시작\n"
                      "• 위층 슬래브는 머리 높이가 부족한 구간부터 자동으로 뚫림").pack(anchor="w", padx=15)

        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 계단 추가", font=FONT, command=self.add_stair).pack(side="left")
        tk.Button(bar, text="+ U자 계단", font=FONT, command=self.add_ustair).pack(side="left", padx=(6, 0))
        self.count_var = tk.StringVar(value="")
        tk.Label(bar, textvariable=self.count_var, font=FONT, fg="#1565C0").pack(side="left", padx=10)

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
        self.canvas.bind("<Enter>", lambda e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda e: self._bind_wheel(False))

        self.update_floor_ui()

    def _bind_wheel(self, on: bool):
        if on:
            self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units"))
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.canvas.unbind_all(ev)

    # ------------------------------------------------------------------ 층수 / 정거장 제원 변경
    def _read_floor_count(self):
        try:
            n = int(self.entries['floors'].get().strip())
        except (KeyError, ValueError):
            return None
        return n if 1 <= n <= 20 else None

    def update_floor_ui(self):
        """층수가 바뀌면 호출. 시작 층 선택 목록을 새 층수에 맞게 다시 그림 (입력 도중의 빈칸/0 은 무시)"""
        if not hasattr(self, 'body'):
            return
        n = self._read_floor_count()
        if n is None:
            n = self.floor_count or 1
        stops, top = climb_stops(self.entries, n)            # 수직구면 '위 정거장', 지붕 위 출입구가 있으면 '중층' 까지
        if (n, stops, top) == (self.floor_count, self.stop_count, self.top_name):
            return
        self.drafts.ensure_floors(stops)
        self.ustairs.ensure_floors(stop_count(self.entries, n))
        self.floor_count, self.stop_count, self.top_name = n, stops, top
        self.render()

    def _start_station(self) -> float:
        try:
            return float(self.entries['start_station'].get())
        except (KeyError, ValueError):
            return 0.0

    def _floor_height(self, floor_n: int):
        try:
            return float(self.entries[f'floor_height_{floor_n}'].get())
        except (KeyError, ValueError):
            return None

    def floor_choices(self) -> list[str]:
        return climb_choices(self.floor_count, self.stop_count, self.top_name)

    # ------------------------------------------------------------------ 편집 동작
    def add_stair(self):
        self.drafts.items.append(StairDraft(sta_start=f"{self._start_station() + 10.0:g}"))
        self.render()

    def add_ustair(self):
        top = max(2, self.floor_count)
        self.ustairs.items.append(UStairDraft(lower_floor=1, upper_floor=top, sta_start=f"{self._start_station() + 5.0:g}"))
        self.render()

    def pick_ustair(self, k, d):
        """미리보기 평면 한 점 → 첫 챌판 STA · 계단실 가운데 t"""
        def done(pts):
            for attr, v in PB.F.point_fields(pts, PB.base_station(self.entries), "sta_start", "t_center").items():
                var = self._vars.get(("u", k, attr))
                var.set(v) if var is not None else setattr(d, attr, v)
        PB.request(self, PB.POINT, d.lower_floor, f"U자 계단 {k + 1} 첫 챌판 위치", done)

    def remove_ustair(self, idx):
        del self.ustairs.items[idx]
        self.render()

    def remove_stair(self, idx):
        del self.drafts.items[idx]
        self.render()

    def set_floor(self, idx, floor_n: int):
        self.drafts.items[idx].lower_floor = floor_n
        self.refresh_info()

    def set_direction(self, idx, label: str):
        self.drafts.items[idx].direction = label
        self.refresh_info()

    # ------------------------------------------------------------------ 그리기
    def render(self):
        pos = self.canvas.yview()[0]
        for w in self.body.winfo_children():
            w.destroy()
        self._vars.clear()
        self._info_vars.clear()
        self._combos.clear()
        self._build_railing()
        self._build_enclosure()
        self._build_smoke()
        if not self.drafts.items:
            tk.Label(self.body, text="계단 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build_stair(i, it)
        self._u_info.clear()
        for i, it in enumerate(self.ustairs.items):
            self._build_ustair(i, it)
        self.count_var.set(f"계단 {len(self.drafts.items)}개" if self.drafts.items else "")
        self.refresh_info()
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)

    def _build_stair(self, i, it: StairDraft):
        box = tk.LabelFrame(self.body, text=f" 계단 {i + 1} ", font=FONT_B, fg="#4A148C", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=5)

        top = tk.Frame(box)
        top.pack(fill="x")
        tk.Label(top, text="이름", font=FONT).pack(side="left")
        self._entry(top, it, "name", (i, "name"), width=6).pack(side="left", padx=(2, 6))
        tk.Label(top, text="층", font=FONT).pack(side="left")
        floors = self.floor_choices()
        fc = ttk.Combobox(top, values=floors, state="readonly", width=11, font=FONT)
        fc.set(floors[min(it.lower_floor, len(floors)) - 1])
        fc.pack(side="left", padx=(2, 0))
        fc.bind("<<ComboboxSelected>>", lambda e, c=fc, k=i: self.set_floor(k, c.current() + 1))
        self._combos[(i, "floor")] = fc
        tk.Button(top, text="삭제", font=FONT, command=lambda: self.remove_stair(i)).pack(side="right")

        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text="오르는 방향", font=FONT).pack(side="left")
        dc = ttk.Combobox(row, values=DIRECTIONS, state="readonly", width=13, font=FONT)
        dc.set(it.direction if it.direction in DIRECTIONS else DIRECTIONS[0])
        dc.pack(side="left", padx=(2, 0))
        dc.bind("<<ComboboxSelected>>", lambda e, c=dc, k=i: self.set_direction(k, c.get()))
        self._combos[(i, "direction")] = dc
        from finishes.finish_clear import T_REF_LABELS
        tk.Label(row, text="t 기준", font=FONT).pack(side="left", padx=(10, 0))
        rc = ttk.Combobox(row, values=list(T_REF_LABELS), state="readonly", width=14, font=FONT)
        rc.set(it.t_ref if it.t_ref in T_REF_LABELS else "중심")
        rc.pack(side="left", padx=(2, 0))

        def on_ref(e, c=rc, d=it):
            d.t_ref = c.get()
            self.refresh_info()
        rc.bind("<<ComboboxSelected>>", on_ref)
        self._combos[(i, "t_ref")] = rc

        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        for r, (l1, a1, l2, a2) in enumerate(_FIELDS):
            tk.Label(grid, text=l1, font=FONT).grid(row=r, column=0, sticky="w")
            self._entry(grid, it, a1, (i, a1), width=ENTRY_W).grid(row=r, column=1, padx=(2, 12), pady=1)
            if l2:
                tk.Label(grid, text=l2, font=FONT).grid(row=r, column=2, sticky="w")
                self._entry(grid, it, a2, (i, a2), width=ENTRY_W).grid(row=r, column=3, padx=(2, 0), pady=1)
        PB.button(grid, "위치 선택", lambda k=i, d=it: PB.pick_point(self, k, "계단 {} 첫 단 위치".format(k + 1), d.lower_floor, "sta_start")).grid(
            row=0, column=4, padx=(8, 0))

        info = tk.StringVar(value="")
        self._info_vars.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left").pack(fill="x", pady=(2, 0))

    def _build_ustair(self, i, it: UStairDraft):
        """U자 꺾임 계단 (특별피난계단): 시작 층 ~ 끝 층 층마다 두 런 + 반층 계단참, 계단실 전체 오프닝"""
        box = tk.LabelFrame(self.body, text=f" U자 계단 {i + 1} (특별피난계단) ", font=FONT_B, fg="#B71C1C", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=5)
        top = tk.Frame(box)
        top.pack(fill="x")
        tk.Label(top, text="이름", font=FONT).pack(side="left")
        self._entry(top, it, "name", ("u", i, "name"), width=6).pack(side="left", padx=(2, 6))
        names = stop_list(self.floor_count, stop_count(self.entries, self.floor_count))
        for attr, label in (("lower_floor", "층"), ("upper_floor", "~")):
            tk.Label(top, text=label, font=FONT).pack(side="left")
            c = ttk.Combobox(top, values=names, state="readonly", width=6, font=FONT)
            c.set(names[min(max(getattr(it, attr), 1), len(names)) - 1])
            c.pack(side="left", padx=(2, 4))
            c.bind("<<ComboboxSelected>>", lambda e, cc=c, a=attr, d=it: (setattr(d, a, cc.current() + 1), self.refresh_info()))
            self._combos[("u", i, attr)] = c
        tk.Button(top, text="삭제", font=FONT, command=lambda k=i: self.remove_ustair(k)).pack(side="right")
        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        for attr, label, values, w in (("direction", "첫 런 방향", DIRECTIONS, 13), ("turn", "둘째 런", TURNS, 6)):
            tk.Label(row, text=label, font=FONT).pack(side="left")
            c = ttk.Combobox(row, values=values, state="readonly", width=w, font=FONT)
            c.set(getattr(it, attr) if getattr(it, attr) in values else values[0])
            c.pack(side="left", padx=(2, 8))
            c.bind("<<ComboboxSelected>>", lambda e, cc=c, a=attr, d=it: (setattr(d, a, cc.get()), self.refresh_info()))
            self._combos[("u", i, attr)] = c
        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        fields = [("sta_start", "첫 챌판 STA"), ("t_center", "계단실 가운데 t")] + U_NUM + [("flight_rise_max", "런 높이 상한 (비우면 두 런)")]
        for n, (attr, label) in enumerate(fields):
            r, col = divmod(n, 2)
            tk.Label(grid, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
            self._entry(grid, it, attr, ("u", i, attr), ENTRY_W).grid(row=r, column=col * 2 + 1, padx=(2, 12), pady=1)
        PB.button(grid, "위치 선택", lambda k=i, d=it: self.pick_ustair(k, d)).grid(row=0, column=4, padx=(8, 0))
        chk = tk.Frame(box)
        chk.pack(fill="x", pady=(4, 0))
        for attr, text in (("enclose", "계단실 벽·부속실"), ("rail", "가운데 난간"), ("wall_rail", "벽 핸드레일"), ("surface", "지상 출구")):
            var = tk.BooleanVar(value=bool(getattr(it, attr)))
            self._vars[("u", i, attr)] = var                # 지역 변수면 GC 로 trace 가 사라짐

            def on_chk(*_, a=attr, v=var, d=it):
                setattr(d, a, bool(v.get()))
                self.refresh_info()
                if a == "surface":                          # 입력칸을 보이거나 숨김
                    self.body.after_idle(self.render)
            var.trace_add("write", on_chk)
            tk.Checkbutton(chk, text=text, variable=var, font=FONT).pack(side="left", padx=(0, 8))
        enc = tk.Frame(box)
        enc.pack(fill="x", pady=(2, 0))
        for n, (attr, label) in enumerate(U_ENC):
            r, col = divmod(n, 3)
            tk.Label(enc, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
            self._entry(enc, it, attr, ("u", i, attr), ENTRY_W).grid(row=r, column=col * 2 + 1, padx=(2, 10), pady=1)
        tk.Label(enc, text="(층 계단참 비우면 런 폭, 부속실 0 = 없음)", font=FONT, fg="#666").grid(row=1, column=4, columnspan=2,
                                                                                    sticky="w")
        if it.surface:
            ext = tk.LabelFrame(box, text=" 지상 출구 — 끝 층은 지상으로 자동 (지표 EL 은 1.선형 탭) ", font=FONT, fg="#01579B", padx=4, pady=2)
            ext.pack(fill="x", pady=(3, 0))
            for n, (attr, label) in enumerate(U_EXIT):
                r, col = divmod(n, 3)
                tk.Label(ext, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
                self._entry(ext, it, "x_" + attr, ("u", i, "x_" + attr), ENTRY_W).grid(row=r, column=col * 2 + 1, padx=(2, 10), pady=1)
        info = tk.StringVar(value="")
        self._u_info.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left").pack(fill="x", pady=(2, 0))

    def _build_smoke(self):
        """계단·ESC 입구 천장 제연경계벽 (모든 계단·ESC 공통)"""
        d = self.smoke
        box = tk.LabelFrame(self.body, text=" 입구 천장 제연경계벽 (모든 계단·ESC 공통) ", font=FONT_B, fg="#37474F",
                            padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=4)
        top = tk.Frame(box)
        top.pack(fill="x")
        for attr, text in (("enabled", "제연경계벽"), ("escalators", "에스컬레이터도")):
            var = tk.BooleanVar(value=getattr(d, attr))
            self._vars[("smoke", attr)] = var

            def on_chk(*_, a=attr, v=var):
                setattr(self.smoke, a, bool(v.get()))
                self.refresh_info()
            var.trace_add("write", on_chk)
            tk.Checkbutton(top, text=text, variable=var, font=FONT).pack(side="left", padx=(0, 8))
        tk.Label(top, text="유리 색 (R, G, B)", font=FONT).pack(side="left")
        self._entry(top, d, "glass_rgb", ("smoke", "glass_rgb"), 12).pack(side="left", padx=(2, 0))
        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(3, 0))
        cells = [(a, lb, ENTRY_W) for a, lb in SMOKE_NUM] + [("frame_material", "프레임 재질", 12)]
        for n, (attr, label, w) in enumerate(cells):
            r, col = divmod(n, 3)
            tk.Label(grid, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
            self._entry(grid, d, attr, ("smoke", attr), w).grid(row=r, column=col * 2 + 1, padx=(2, 8), pady=1, sticky="w")
        tk.Label(box, text="U자 계단: 계단실 벽을 끈 것만 오프닝의 열린 변 모두에 설치 (벽이 있으면 벽·방화문이 막음)", font=FONT,
                 fg="#546E7A", anchor="w").pack(fill="x")
        info = tk.StringVar(value="")
        self._smoke_info = info
        tk.Label(box, textvariable=info, font=("Malgun Gothic", 8), fg="#1565C0", anchor="w", justify="left",
                 wraplength=500).pack(fill="x", pady=(2, 0))

    def _build_enclosure(self):
        """계단·ESC 옆 벽체 + 하부 창고 (모든 계단·ESC 공통, 자동 실·칸막이벽·문)"""
        d = self.enclosure
        box = tk.LabelFrame(self.body, text=" 계단 옆 벽체 · 하부 창고 (모든 계단·ESC 공통) ", font=FONT_B, fg="#5D4037",
                            padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=4)
        top = tk.Frame(box)
        top.pack(fill="x")
        for attr, text in (("enabled", "옆 벽체"), ("escalators", "에스컬레이터도"), ("storage", "하부 창고"),
                           ("door_back", "문 뒷 벽")):
            var = tk.BooleanVar(value=getattr(d, attr))
            self._vars[("enclosure", attr)] = var

            def on_chk(*_, a=attr, v=var):
                setattr(self.enclosure, a, bool(v.get()))
                self.refresh_info()
            var.trace_add("write", on_chk)
            tk.Checkbutton(top, text=text, variable=var, font=FONT).pack(side="left", padx=(0, 8))
        tk.Label(top, text="창고 용도", font=FONT).pack(side="left")
        self._entry(top, d, "storage_use", ("enclosure", "storage_use"), 8).pack(side="left", padx=(2, 0))
        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(3, 0))
        for n, (attr, label) in enumerate(ENC_NUM):
            r, col = divmod(n, 3)
            tk.Label(grid, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
            self._entry(grid, d, attr, ("enclosure", attr), ENTRY_W).grid(row=r, column=col * 2 + 1, padx=(2, 8), pady=1,
                                                                        sticky="w")
        info = tk.StringVar(value="")
        self._enc_info = info
        tk.Label(box, textvariable=info, font=("Malgun Gothic", 8), fg="#1565C0", anchor="w", justify="left",
                 wraplength=500).pack(fill="x", pady=(2, 0))

    def _build_railing(self):
        """오프닝 유리난간 (모든 계단·ESC 오프닝 공통): 경계석 + POST + 유리판 + 파이프 레일 2개"""
        d = self.railing
        box = tk.LabelFrame(self.body, text=" 오프닝 유리난간 (모든 계단·ESC 공통) ", font=FONT_B, fg="#00695C", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=4)
        top = tk.Frame(box)
        top.pack(fill="x")
        for attr, text in (("enabled", "유리난간"), ("escalators", "에스컬레이터 오프닝에도")):
            var = tk.BooleanVar(value=getattr(d, attr))
            self._vars[("railing", attr)] = var

            def on_chk(*_, a=attr, v=var):
                setattr(self.railing, a, bool(v.get()))
                self.refresh_info()
            var.trace_add("write", on_chk)
            tk.Checkbutton(top, text=text, variable=var, font=FONT).pack(side="left", padx=(0, 8))
        tk.Label(top, text="유리 색 (R, G, B)", font=FONT).pack(side="left")
        self._entry(top, d, "glass_rgb", ("railing", "glass_rgb"), 12).pack(side="left", padx=(2, 0))
        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(3, 0))
        cells = [(a, lb, ENTRY_W) for a, lb in RAIL_NUM] + [(a, lb, 10) for a, lb in RAIL_TEXT]
        for n, (attr, label, w) in enumerate(cells):
            r, col = divmod(n, 3)
            tk.Label(grid, text=label, font=FONT).grid(row=r, column=col * 2, sticky="w")
            self._entry(grid, d, attr, ("railing", attr), w).grid(row=r, column=col * 2 + 1, padx=(2, 8), pady=1, sticky="w")
        info = tk.StringVar(value="")
        self._rail_info = info
        tk.Label(box, textvariable=info, font=("Malgun Gothic", 8), fg="#1565C0", anchor="w", justify="left",
                 wraplength=500).pack(fill="x", pady=(2, 0))

    def _entry(self, parent, obj, attr, key, width):
        var = tk.StringVar(value=getattr(obj, attr))
        self._vars[key] = var

        def on_write(*_):
            setattr(obj, attr, var.get())
            self.refresh_info()
        var.trace_add("write", on_write)
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def refresh_info(self):
        """계단별 미리보기: 단수·단높이·계단참·길이·STA 범위 (FL 기준, 구배 무시 추정)"""
        if getattr(self, "_rail_info", None) is not None:
            self._rail_info.set(rail_preview(self.railing))
        if getattr(self, "_enc_info", None) is not None:
            self._enc_info.set(enc_preview(self.enclosure))
        if getattr(self, "_smoke_info", None) is not None:
            self._smoke_info.set(smoke_preview(self.smoke))
        start = self._start_station()
        heights = [self._floor_height(n) for n in range(1, self.floor_count + 1)]
        for var, it in getattr(self, "_u_info", []):
            var.set(u_preview(it, heights, start))
        for var, it in self._info_vars:
            h = climb_height(self.entries, self.floor_count, it.lower_floor, self._floor_height(it.lower_floor))
            var.set("→ 층 높이를 확인하세요" if h is None or h <= 0 else preview(it, h, start))
