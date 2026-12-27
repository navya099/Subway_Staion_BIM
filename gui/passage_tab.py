import tkinter as tk
from tkinter import ttk
from gui import pick_buttons as PB

from gui.passage_draft import (COLUMN_LABELS, ENTRY_DIRS, ENTRY_FIELDS, ESC_SIDES, MODES, SECTIONS, PassageDraft, PassageDrafts, StairSegDraft, VertexDraft,
                               default_draft, floor_label, joint_fields, preview)

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
ENTRY_W = 8

# (라벨, 속성) 2열 배치: 단면
_FIELDS = [("내공 폭", "inner_width", "내공 높이", "inner_height"),
           ("벽 두께", "wall_t", "바닥 두께", "floor_t"),
           ("천장 두께", "roof_t", None, None),
           ("상부 헌치 폭", "top_haunch_w", "상부 헌치 높이", "top_haunch_h"),
           ("하부 헌치 폭", "bottom_haunch_w", "하부 헌치 높이", "bottom_haunch_h"),
           ("바닥 채움(몰탈)", "fill_t", "버림 콘크리트", "lean_t"),
           ("버림 내민 폭", "lean_ext", None, None)]



BODY = "본체"                      # 분기 선택: 본체 측벽에 붙음

class PassageTab:
    """탭 9: 출구통로 (경로 = 중심선 폴리선 꼭짓점 표)

    - 좌표 방식: 선형 상대 (STA, t, FL 기준 높이) 또는 절대 좌표 (X, Y, EL)
    - 첫 꼭짓점 = 본체 측벽 바깥면 위 접합점, 첫 구간은 본체에 직각. 첫 꼭짓점 높이는 비우면 FL
    - 꼭짓점 사이 높이는 직선 보간 (같으면 수평, 다르면 경사), 꺾이는 꼭짓점 앞뒤는 수평이어야 함
    - 본체 측벽에는 통로 내공 크기의 오프닝이 자동으로 뚫림
    """

    WHAT = "출구통로"                    # 하위 클래스(환승통로 탭)가 바꾸는 문구·초안
    DRAFTS_KEY = "passage_drafts"
    TITLE_COLOR = "#6A1B9A"
    JOINTS = (("시작 접합부 (이 정거장 측벽)", "s_"),)       # 접합부 입력 묶음 (제목, 초안 속성 앞 글자)
    HELP = ("• 경로 = 통로 중심선 꼭짓점 (선형 상대 STA·t·높이 또는 절대 X·Y·EL)\n"
            "• 첫 꼭짓점은 측벽 바깥면 위(t 를 비우면 자동), 첫 구간은 본체에 직각. 첫 높이는 비우면 시작 바닥\n"
            "• 시작 높이: 측벽 개구부 하단을 층 바닥보다 높임 — 꼭짓점 높이는 그 시작 바닥 기준. 진입 계단을 켜면 실 바닥에서\n"
            "  개구부까지 오르는 계단·계단참·계단실(방화문)이 측벽을 따라 자동으로 놓임 (특별피난계단 지상 구간)\n"
            "• 꼭짓점 높이가 같으면 수평, 다르면 경사 (일직선 꼭짓점 = 경사 시작점)\n"
            "• 꺾이는 꼭짓점 앞뒤 구간은 수평, 꺾임은 임의 각도(연귀)\n"
            "• 분기: '분기' 에서 부모 통로를 고르면 첫 꼭짓점은 부모 측벽에 자동(두 번째 꼭짓점에서 직각), "
            "층·바닥 높이는 부모를 따름\n"
            "• 끝 폐합: 경로 끝을 벽으로 막음 (출입구를 붙일 통로는 끔)\n"
            "• 바닥 채움: 꼭짓점 높이(FL)는 채움 윗면, 구조 바닥은 그만큼 아래 (내공 높이에 포함)\n"
            "• 접합부: 개구부 폭·높이는 비우면 통로 내공 크기, 보강 기둥·거더·틀은 0 이면 없음\n"
            "• 아치 단면: 연직 벽 + 위 원호·양옆 원호 천장, 내공 높이 = 구조 바닥 ~ 꼭대기, 라이닝 두께 = 벽 두께")

    def _new_drafts(self):
        return PassageDrafts()

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = self._new_drafts()
        self.entries[self.DRAFTS_KEY] = self.drafts
        self.floor_count = 0
        self._vars = {}            # 테스트/갱신용: (번호, 필드) → StringVar,  (번호, 'v', 꼭짓점, 'x'|'y'|'z') → StringVar
        self._info_vars = []       # (StringVar, PassageDraft) 미리보기
        self._combos = {}          # (번호, 'floor'|'mode') → Combobox

    # ------------------------------------------------------------------ 구성
    def build(self):
        tk.Label(self.parent, text=f"[ {self.WHAT} ]", font=("Malgun Gothic", 10, "bold"),
                 fg=self.TITLE_COLOR).pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=430,
                 text=self.HELP).pack(anchor="w", padx=15)

        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text=f"+ {self.WHAT} 추가", font=FONT, command=self.add_passage).pack(side="left")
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
        """층수가 바뀌면 호출. 층 선택 목록을 새 층수에 맞게 다시 그림 (입력 도중의 빈칸/0 은 무시)"""
        if not hasattr(self, 'body'):
            return
        n = self._read_floor_count()
        if n is None:
            n = self.floor_count or 1
        if n == self.floor_count:
            return
        self.drafts.ensure_floors(n)
        self.floor_count = n
        self.render()

    def _float(self, key, default):
        try:
            return float(self.entries[key].get())
        except (KeyError, ValueError):
            return default

    def _t_face(self, floor_n: int) -> float:
        """그 층 외벽 바깥면의 t (내공 폭/2 + 외벽 두께). 입력이 비어 있으면 기본값"""
        return self._float('width', 18.0) / 2.0 + self._float(f'wall_t_{floor_n}', 1.0)

    def floor_choices(self) -> list[str]:
        return [floor_label(self.floor_count, n) for n in range(1, self.floor_count + 1)]

    # ------------------------------------------------------------------ 편집 동작
    def add_passage(self):
        top = max(1, self.floor_count)                       # 출구통로는 보통 대합실(최상층)에 붙음
        sta = self._float('start_station', 0.0) + 30.0
        self.drafts.items.append(default_draft(top, sta, self._t_face(top)))
        self.render()

    def remove_passage(self, idx):
        del self.drafts.items[idx]
        self.render()

    def add_vertex(self, idx):
        vs = self.drafts.items[idx].vertices
        last = vs[-1] if vs else VertexDraft()
        vs.append(VertexDraft(last.x, last.y, last.z or "0"))         # 마지막 꼭짓점을 복사해 이어서 편집
        self.render()

    def remove_vertex(self, idx, j):
        vs = self.drafts.items[idx].vertices
        if len(vs) > 2:                                              # 경로는 꼭짓점 2개 이상
            del vs[j]
            self.render()

    def add_stair(self, idx):
        """계단 구간 추가: 꼭짓점 높이가 다른 첫 구간(없으면 2번)"""
        it = self.drafts.items[idx]
        used = {str(s.segment).strip() for s in it.stairs}
        k = next((str(j + 1) for j, (a, b) in enumerate(zip(it.vertices, it.vertices[1:]))
                  if j > 0 and str(j + 1) not in used and str(a.z).strip() and str(b.z).strip() and a.z.strip() != b.z.strip()), "2")
        it.stairs.append(StairSegDraft(segment=k))
        self.render()

    def remove_stair(self, idx, j):
        del self.drafts.items[idx].stairs[j]
        self.render()

    def set_floor(self, idx, floor_n: int):
        self.drafts.items[idx].floor = floor_n
        self.refresh_info()

    def passage_names(self) -> list:
        """통로 이름 (비우면 EX + 순번 — PassageSpec 이름 규칙과 같음)"""
        return [it.name.strip() or f"EX{k + 1}" for k, it in enumerate(self.drafts.items)]

    def set_finish(self, idx, name: str):
        self.drafts.items[idx].finish = name

    def set_section(self, idx, label: str):
        self.drafts.items[idx].section = label
        self.render()                                                # 원호 입력칸이 나타나거나 사라짐

    def set_parent(self, idx, label: str):
        self.drafts.items[idx].parent = "" if label == BODY else label
        self.refresh_info()

    def set_mode(self, idx, label: str):
        self.drafts.items[idx].mode = label
        self.render()                                                # 꼭짓점 표 머리글이 바뀜

    # ------------------------------------------------------------------ 그리기
    def render(self):
        pos = self.canvas.yview()[0]
        for w in self.body.winfo_children():
            w.destroy()
        self._vars.clear()
        self._info_vars.clear()
        self._combos.clear()
        if not self.drafts.items:
            tk.Label(self.body, text=f"{self.WHAT} 없음", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build_passage(i, it)
        self.count_var.set(f"{self.WHAT} {len(self.drafts.items)}개" if self.drafts.items else "")
        self.refresh_info()
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)

    def _combo(self, parent, i, key, values, current, on_select, width):
        c = ttk.Combobox(parent, values=values, state="readonly", width=width, font=FONT)
        c.set(current)
        c.bind("<<ComboboxSelected>>", lambda e: on_select(c))
        self._combos[(i, key)] = c
        return c

    def _build_passage(self, i, it: PassageDraft):
        box = tk.LabelFrame(self.body, text=f" {self.WHAT} {i + 1} ", font=FONT_B, fg="#4A148C", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=5)

        top = tk.Frame(box)
        top.pack(fill="x")
        tk.Label(top, text="이름", font=FONT).pack(side="left")
        self._entry(top, it, "name", (i, "name"), width=6).pack(side="left", padx=(2, 6))
        tk.Label(top, text="층", font=FONT).pack(side="left")
        floors = self.floor_choices()
        self._combo(top, i, "floor", floors, floors[min(it.floor, len(floors)) - 1],
                    lambda c, k=i: self.set_floor(k, c.current() + 1), width=6).pack(side="left", padx=(2, 0))
        self._top_extra(top, i, it)
        tk.Label(top, text="마감", font=FONT).pack(side="left", padx=(8, 0))
        fd = self.entries.get("finish_drafts")
        fnames = ["(통로)"] + (fd.names() if fd is not None else [])
        self._combo(top, i, "finish", fnames, it.finish if it.finish in fnames else fnames[0],
                    lambda c, k=i: self.set_finish(k, c.get()), width=9).pack(side="left", padx=(2, 0))
        tk.Button(top, text="삭제", font=FONT, command=lambda: self.remove_passage(i)).pack(side="right")

        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        for r, (l1, a1, l2, a2) in enumerate(_FIELDS):
            tk.Label(grid, text=l1, font=FONT).grid(row=r, column=0, sticky="w")
            self._entry(grid, it, a1, (i, a1), width=ENTRY_W).grid(row=r, column=1, padx=(2, 12), pady=1)
            if l2:
                tk.Label(grid, text=l2, font=FONT).grid(row=r, column=2, sticky="w")
                self._entry(grid, it, a2, (i, a2), width=ENTRY_W).grid(row=r, column=3, padx=(2, 0), pady=1)

        arow = tk.Frame(box)                                         # 단면: 박스 | 아치 (위 원호 반경·각)
        arow.pack(fill="x", pady=(4, 0))
        tk.Label(arow, text="단면", font=FONT).pack(side="left")
        self._combo(arow, i, "section", list(SECTIONS), it.section if it.section in SECTIONS else "박스",
                    lambda c, k=i: self.set_section(k, c.get()), width=5).pack(side="left", padx=(2, 8))
        if it.section == "아치":
            for label, attr in (("위 원호 반경(비우면 반원)", "arch_r"), ("위 원호 각(도)", "arch_angle")):
                tk.Label(arow, text=label, font=FONT).pack(side="left")
                self._entry(arow, it, attr, (i, attr), width=6).pack(side="left", padx=(2, 8))
            tk.Label(arow, text="천장 두께·헌치는 쓰지 않음 (= 벽 두께)", font=("Malgun Gothic", 8), fg="#777777").pack(side="left")

        for title, pre in self.JOINTS:                               # 접합부: 개구부 크기 · 보강
            jf = tk.LabelFrame(box, text=title, font=("Malgun Gothic", 8), fg="#555555", padx=4, pady=2)
            jf.pack(fill="x", pady=(4, 0))
            for n, (label, attr, _) in enumerate(joint_fields(pre)):
                r, c = divmod(n, 3)
                tk.Label(jf, text=label, font=FONT).grid(row=r, column=2 * c, sticky="w")
                self._entry(jf, it, pre + attr, (i, pre + attr), width=6).grid(row=r, column=2 * c + 1, padx=(2, 10), pady=1)

        self._build_entry(box, i, it)

        row = tk.Frame(box)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text="경로 좌표", font=FONT_B).pack(side="left")
        mode = it.mode if it.mode in MODES else MODES[0]
        self._combo(row, i, "mode", MODES, mode, lambda c, k=i: self.set_mode(k, c.get()),
                    width=22).pack(side="left", padx=(4, 0))

        table = tk.Frame(box)
        table.pack(fill="x", pady=(2, 0))
        for c, head in enumerate(("#",) + COLUMN_LABELS[mode]):
            tk.Label(table, text=head, font=("Malgun Gothic", 8), fg="#555555").grid(row=0, column=c, sticky="w")
        for j, v in enumerate(it.vertices):
            tk.Label(table, text=str(j + 1), font=FONT).grid(row=j + 1, column=0, sticky="w")
            for c, attr in enumerate(("x", "y", "z"), start=1):
                self._entry(table, v, attr, (i, "v", j, attr), width=10).grid(row=j + 1, column=c, padx=(2, 4), pady=1)
            tk.Button(table, text="−", font=FONT, width=2, command=lambda k=i, jj=j: self.remove_vertex(k, jj)).grid(
                row=j + 1, column=4)
        brow = tk.Frame(box)
        brow.pack(fill="x", pady=(2, 0))
        tk.Button(brow, text="+ 꼭짓점", font=FONT, command=lambda k=i: self.add_vertex(k)).pack(side="left")
        tk.Button(brow, text="+ 계단 구간", font=FONT, command=lambda k=i: self.add_stair(k)).pack(side="right")
        PB.button(brow, "경로 선택 (미리보기에서 클릭)", lambda k=i: PB.pick_path(self, k, self.WHAT)).pack(side="left", padx=(6, 0))

        for j, sd in enumerate(it.stairs):                       # 계단 구간: 구간 번호 · 계단 · ESC · ESC 쪽 · ESC 구역 폭
            srow = tk.Frame(box)
            srow.pack(fill="x", pady=(2, 0))
            tk.Label(srow, text="계단 구간", font=FONT, fg="#AD1457").pack(side="left")
            self._entry(srow, sd, "segment", (i, "st", j, "segment"), width=3).pack(side="left", padx=(2, 4))
            for attr, label in (("stair", "계단"), ("escalator", "ESC")):
                var = tk.BooleanVar(value=bool(getattr(sd, attr)))
                self._vars[(i, "st", j, attr)] = var
                var.trace_add("write", lambda *_, o=sd, a=attr, v=var: (setattr(o, a, v.get()), self.refresh_info()))
                tk.Checkbutton(srow, text=label, variable=var, font=FONT).pack(side="left")
            c = ttk.Combobox(srow, values=list(ESC_SIDES), state="readonly", width=5, font=FONT)
            c.set(sd.side if sd.side in ESC_SIDES else "왼쪽")
            c.bind("<<ComboboxSelected>>", lambda e, o=sd, cb=c: setattr(o, "side", cb.get()))
            self._combos[(i, "st", j, "side")] = c
            c.pack(side="left", padx=(2, 4))
            tk.Label(srow, text="대수", font=FONT).pack(side="left")
            self._entry(srow, sd, "esc_count", (i, "st", j, "esc_count"), width=2).pack(side="left", padx=(2, 4))
            tk.Label(srow, text="ESC 구역", font=FONT).pack(side="left")
            self._entry(srow, sd, "esc_zone", (i, "st", j, "esc_zone"), width=5).pack(side="left", padx=(2, 0))
            tk.Button(srow, text="−", font=FONT, width=2, command=lambda k=i, jj=j: self.remove_stair(k, jj)).pack(side="right")

        info = tk.StringVar(value="")
        self._info_vars.append((info, it))
        tk.Label(box, textvariable=info, font=FONT, fg="#1565C0", anchor="w", justify="left").pack(fill="x", pady=(2, 0))

    def set_entry(self, idx, on: bool):
        self.drafts.items[idx].entry = bool(on)
        self.render()                                                # 진입 계단 입력칸이 나타나거나 사라짐

    def _build_entry(self, box, i, it):
        """시작 높이 + 진입 계단 (실 바닥 → 측벽 개구부)"""
        ef = tk.LabelFrame(box, text="시작 높이 · 진입 계단", font=("Malgun Gothic", 8), fg="#555555", padx=4, pady=2)
        ef.pack(fill="x", pady=(4, 0))
        r1 = tk.Frame(ef)
        r1.pack(fill="x")
        tk.Label(r1, text="시작 높이 (층 바닥 위)", font=FONT).pack(side="left")
        self._entry(r1, it, "start_dz", (i, "start_dz"), width=6).pack(side="left", padx=(2, 10))
        var = tk.BooleanVar(value=bool(it.entry))
        self._vars[(i, "entry")] = var
        tk.Checkbutton(r1, text="진입 계단", variable=var, font=FONT,
                       command=lambda k=i, v=var: self.set_entry(k, v.get())).pack(side="left")
        if not it.entry:
            return
        tk.Label(r1, text="오르는 방향", font=FONT).pack(side="left", padx=(8, 0))
        dirs = list(ENTRY_DIRS)

        def on_dir(c, obj=it):
            obj.en_dir = c.get()
            self.refresh_info()
        self._combo(r1, i, "en_dir", dirs, it.en_dir if it.en_dir in dirs else dirs[0], on_dir, width=12).pack(side="left", padx=(2, 8))
        ev = tk.BooleanVar(value=bool(it.en_enclose))
        self._vars[(i, "en_enclose")] = ev

        def on_enclose(*_, obj=it, v=ev):
            obj.en_enclose = v.get()
            self.refresh_info()
        ev.trace_add("write", on_enclose)
        tk.Checkbutton(r1, text="계단실 벽·방화문", variable=ev, font=FONT).pack(side="left")
        g = tk.Frame(ef)
        g.pack(fill="x")
        for n, (label, attr, _, auto) in enumerate(ENTRY_FIELDS):
            r, c = divmod(n, 4)
            tk.Label(g, text=label + (" (비우면 자동)" if auto else ""), font=FONT).grid(row=r, column=2 * c, sticky="w")
            self._entry(g, it, attr, (i, attr), width=5).grid(row=r, column=2 * c + 1, padx=(2, 8), pady=1)

    def _top_extra(self, top, i, it):
        """첫 줄 가운데: 분기(부모 통로) + 끝 폐합 — 환승통로 탭은 상대 정거장·층"""
        tk.Label(top, text="분기", font=FONT).pack(side="left", padx=(8, 0))
        names = [BODY] + [n for n in self.passage_names() if n != self.passage_names()[i]]
        self._combo(top, i, "parent", names, it.parent if it.parent in names else BODY,
                    lambda c, k=i: self.set_parent(k, c.get()), width=8).pack(side="left", padx=(2, 0))
        var = tk.BooleanVar(value=bool(it.close_end))
        self._vars[(i, "close_end")] = var

        def on_close(*_, obj=it, v=var):
            obj.close_end = v.get()
            self.refresh_info()
        var.trace_add("write", on_close)
        tk.Checkbutton(top, text="끝 폐합", variable=var, font=FONT).pack(side="left", padx=(8, 0))

    def _entry(self, parent, obj, attr, key, width):
        var = tk.StringVar(value=getattr(obj, attr))
        self._vars[key] = var

        def on_write(*_):
            setattr(obj, attr, var.get())
            self.refresh_info()
        var.trace_add("write", on_write)
        return tk.Entry(parent, textvariable=var, width=width, font=FONT)

    def refresh_info(self):
        """통로별 미리보기: 꼭짓점 수, 평면 길이, 측벽 오프닝 STA 범위"""
        start = self._float('start_station', 0.0)
        for var, it in self._info_vars:
            var.set(preview(it, start))
