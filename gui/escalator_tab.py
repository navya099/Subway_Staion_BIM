import tkinter as tk
from tkinter import ttk
from gui import pick_buttons as PB

from gui.escalator_draft import DIRECTIONS, EscalatorDraft, EscalatorDrafts, preview
from gui.upper_stop import ABOVE, climb_choices, climb_height, climb_stops

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
ENTRY_W = 8

# (라벨, 속성) 2열 배치
_FIELDS = [("하부 WP STA", "sta_wp", "t 값", "t_center"),     # t 값 = t 기준점의 t (벽 마감면 기준이면 이격)
           ("경사각(°)", "angle_deg", "스텝 폭", "step_width"),
           ("트러스 외폭", "truss_width", "트러스 높이", "truss_depth"),
           ("하부 연장", "lower_ext", "상부 연장", "upper_ext"),
           ("하부 평탄 스텝", "lower_flat_steps", "상부 평탄 스텝", "upper_flat_steps"),
           ("스텝 깊이", "step_depth", "핸드레일 높이", "handrail_height"),
           ("머리 높이", "headroom", "오프닝 옆 여유", "side_clear"),
           ("하부 전이 반경", "lower_radius", "상부 전이 반경", "upper_radius"),
           ("스커트 높이", "skirt_height", "데크 폭", "deck_width"),
           ("난간 유리 두께", "glass_t", "뉴얼 반경", "newel_radius"),
           ("뉴얼 연장", "newel_ext", "볼라드 수", "bollard_count"),
           ("볼라드 지름", "bollard_d", "볼라드 높이", "bollard_h"),
           ("볼라드 거리", "bollard_dist", "피트 벽 두께", "pit_wall_t"),
           ("피트 바닥 두께", "pit_floor_t", None, None)]        # 피트가 아래 슬래브보다 깊을 때 매단 RC 박스


class EscalatorTab:
    """탭 6: 에스컬레이터 (트러스 외형 + 스텝 + 난간 패널 + 핸드레일, 위층 오프닝·하부 피트 자동 생성)

    - 위치: 하부 WP(경사선이 아래층 바닥과 만나는 점)의 STA + 오르는 방향, t 위치 (t 는 기둥·오프닝과 같은 좌표)
    - 상부 WP 는 층간 표고차와 경사각으로 자동 계산
    - 하부 피트는 아래층 바닥 슬래브(승강장 위면 승강장 슬래브)에, 위층 슬래브는 트러스가 지나는 구간과 머리 높이 부족 구간에 자동으로 뚫림
    - 입력값은 EscalatorDrafts(화면 비의존 초안)에 저장되고, 성과물 출력 시 TkAdapter 가 EscalatorSpec 으로 변환한다.
    """

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = EscalatorDrafts()
        self.entries['escalator_drafts'] = self.drafts
        self.floor_count = self.stop_count = 0
        self.top_name = ABOVE                # 최상층 위로 오를 때 도착 이름
        self._vars = {}            # 테스트/갱신용: (번호, 필드) → StringVar
        self._info_vars = []       # (StringVar, EscalatorDraft) 미리보기
        self._combos = {}          # (번호, 'floor'|'direction') → Combobox

    # ------------------------------------------------------------------ 구성
    def build(self):
        tk.Label(self.parent, text="[ 에스컬레이터 ]", font=("Malgun Gothic", 10, "bold"),
                 fg="#6A1B9A").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=430,
                 text="• 길이 단위는 모두 m.  트러스 외형 + 스텝 + 난간 패널 + 핸드레일\n"
                      "• 하부 WP: 경사선이 아래층 바닥면과 만나는 점의 절대 STA.  상부 WP 는 자동\n"
                      "• 최하층에서 승강장 안에 놓이면 승강장 상면 기준 (피트는 승강장 아래)\n"
                      "• 하부 피트·위층 슬래브 오프닝은 자동 (피트가 슬래브보다 깊으면 오류)").pack(anchor="w", padx=15)

        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 에스컬레이터 추가", font=FONT, command=self.add_escalator).pack(side="left")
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
    def add_escalator(self):
        self.drafts.items.append(EscalatorDraft(sta_wp=f"{self._start_station() + 20.0:g}"))
        self.render()

    def remove_escalator(self, idx):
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
        if not self.drafts.items:
            tk.Label(self.body, text="에스컬레이터 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build_escalator(i, it)
        self.count_var.set(f"에스컬레이터 {len(self.drafts.items)}대" if self.drafts.items else "")
        self.refresh_info()
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)

    def _build_escalator(self, i, it: EscalatorDraft):
        box = tk.LabelFrame(self.body, text=f" 에스컬레이터 {i + 1} ", font=FONT_B, fg="#4A148C", padx=6, pady=4)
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
        tk.Button(top, text="삭제", font=FONT, command=lambda: self.remove_escalator(i)).pack(side="right")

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
        PB.button(grid, "위치 선택", lambda k=i, d=it: PB.pick_point(self, k, "에스컬레이터 {} 하부 WP".format(k + 1), d.lower_floor, "sta_wp")).grid(
            row=0, column=4, padx=(8, 0))

        info = tk.StringVar(value="")
        self._info_vars.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left").pack(fill="x", pady=(2, 0))

    def _entry(self, parent, obj, attr, key, width):
        var = tk.StringVar(value=getattr(obj, attr))
        self._vars[key] = var

        def on_write(*_):
            setattr(obj, attr, var.get())
            self.refresh_info()
        var.trace_add("write", on_write)
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def refresh_info(self):
        """에스컬레이터별 미리보기: WP 간 거리, 트러스 길이, STA 범위 (FL 기준, 구배 무시 추정)"""
        start = self._start_station()
        for var, it in self._info_vars:
            h = climb_height(self.entries, self.floor_count, it.lower_floor, self._floor_height(it.lower_floor))
            var.set("→ 층 높이를 확인하세요" if h is None or h <= 0 else preview(it, h, start))
