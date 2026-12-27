import tkinter as tk
from tkinter import ttk
from gui import pick_buttons as PB

from gui.column_draft import level_name
from gui.room_draft import (B_CONCRETE, B_PARTITION, SAME_FLOOR, BOUNDARY_LABELS, DOOR_HINGE_LABELS, DOOR_KIND_LABELS, DOOR_SIDE_LABELS, DOOR_SWING_LABELS, DoorDraft, RoomDraft,
                            RoomDrafts, door_center_label, preview)
from rooms.room_spec import ROOM_USES, RoomSettings

FONT = ("Malgun Gothic", 9)
FONT_B = ("Malgun Gothic", 9, "bold")
ENTRY_W = 8


class RoomTab:
    """탭 4: 실(구획). 층별로 사각형 실을 입력하면 나머지는 그 층 기본 실, 실 경계에는 칸막이벽이 자동으로 선다.

    - 실 범위 = 칸막이벽 중심선 (STA 범위 × t 범위, t 는 왼쪽 +). 본체 벽 위 변에는 칸막이벽이 생기지 않음
    - 용도는 목록에서 고르거나 직접 입력 (나중에 용도별 마감을 연결)
    """

    def __init__(self, parent, entries_dict):
        self.parent = parent
        self.entries = entries_dict
        self.drafts = RoomDrafts()
        self.entries['room_drafts'] = self.drafts
        self.floor_count = 0
        self._vars = {}            # (번호, 필드) → StringVar,  ('default', 층) → StringVar,  'partition_t' → StringVar
        self._info_vars = []
        self._combos = {}          # (번호, 'floor'|'use') / ('default', 층) → Combobox

    # ------------------------------------------------------------------ 구성
    def build(self):
        tk.Label(self.parent, text="[ 실 (구획) ]", font=("Malgun Gothic", 10, "bold"),
                 fg="#2E7D32").pack(anchor="w", padx=15, pady=(12, 2))
        tk.Label(self.parent, justify="left", fg="#555555", font=("Malgun Gothic", 8), wraplength=470,
                 text="• 실 = 층별 사각형 (STA 범위 × t 범위, 칸막이벽 중심선 기준, t 는 왼쪽 +)\n"
                      "• 입력하지 않은 나머지 영역은 그 층의 기본 실. 실 경계에는 칸막이벽 자동 (본체 벽 위 변은 제외)\n"
                      "• 경계 = 칸막이벽(공통 두께) 또는 구획분리(두께 0 = 가상 경계선, > 0 = 얇은 벽). 겹치면 칸막이벽 우선\n"
                      "• 예) 대합실 PAID 구역을 구획분리로 넣고 그 층 기본 실을 복도로 → 나머지가 복도\n"
                      "• 용도는 목록에서 고르거나 직접 입력 (마감은 용도별로 다음 단계에서 연결)").pack(anchor="w", padx=15)

        top = tk.LabelFrame(self.parent, text=" 공통 설정 ", font=FONT_B, fg="#2E7D32", padx=8, pady=4)
        top.pack(fill="x", padx=15, pady=(6, 0))
        row = tk.Frame(top)
        row.pack(fill="x")
        tk.Label(row, text="칸막이벽 두께 (m)", font=FONT).pack(side="left")
        var = tk.StringVar(value=self.drafts.settings.partition_t)
        self._vars["partition_t"] = var

        def on_pt(*_):
            self.drafts.settings.partition_t = var.get()
            self.refresh_info()
        var.trace_add("write", on_pt)
        tk.Entry(row, textvariable=var, width=ENTRY_W, font=FONT).pack(side="left", padx=4)
        self.default_frame = tk.Frame(top)
        self.default_frame.pack(fill="x", pady=(4, 0))

        bar = tk.Frame(self.parent)
        bar.pack(fill="x", padx=15, pady=(6, 2))
        tk.Button(bar, text="+ 실 추가", font=FONT, command=self.add_room).pack(side="left")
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

    def _start_station(self) -> float:
        try:
            return float(self.entries['start_station'].get())
        except (KeyError, ValueError):
            return 0.0

    def floor_names(self) -> list[str]:
        return [level_name(self.floor_count, k) for k in range(1, self.floor_count + 1)]

    # ------------------------------------------------------------------ 편집 동작
    def add_room(self):
        top = max(1, self.floor_count)
        sta = self._start_station() + 10.0
        self.drafts.items.append(RoomDraft(floor=top, sta0=f"{sta:g}", sta1=f"{sta + 15.0:g}"))
        self.render()

    def remove_room(self, idx):
        del self.drafts.items[idx]
        self.render()

    def set_zone(self, idx, zone: str):
        self.drafts.items[idx].zone = zone
        self.render()

    def set_floor(self, idx, floor_n: int):
        self.drafts.items[idx].floor = floor_n
        self.refresh_info()

    def set_use(self, idx, use: str):
        self.drafts.items[idx].use = use
        self.refresh_info()

    def add_door(self, idx):
        it = self.drafts.items[idx]
        mid = (self._float_text(it.sta0) + self._float_text(it.sta1)) / 2.0
        it.doors.append(DoorDraft(center=f"{mid:g}"))
        self.render()

    def remove_door(self, idx, k):
        del self.drafts.items[idx].doors[k]
        self.render()

    def set_door_side(self, idx, k, label: str):
        self.drafts.items[idx].doors[k].side = label
        lab = self._door_center_labels.get((idx, k))
        if lab is not None:
            lab.configure(text=door_center_label(label))
        self.refresh_info()

    def set_door_kind(self, idx, k, label: str):
        self.drafts.items[idx].doors[k].kind = label
        self.refresh_info()

    @staticmethod
    def _float_text(text, default=0.0):
        try:
            return float(text)
        except (TypeError, ValueError):
            return default

    def set_finish(self, idx, name: str):
        self.drafts.items[idx].finish = name
        self.refresh_info()

    def set_floor_to(self, idx, floor_n: int):
        """같은 실을 이 층까지 위로 되풀이 (0 = 이 층만)"""
        self.drafts.items[idx].floor_to = floor_n
        self.refresh_info()

    def set_boundary(self, idx, label: str):
        self.drafts.items[idx].boundary = label
        if label == B_CONCRETE and self.drafts.items[idx].sep_t.strip() in ("", "0"):
            self._vars[(idx, "sep_t")].set("0.4")            # 콘크리트 내벽은 두께가 있어야 함
        self._sync_sep(idx)
        self.refresh_info()

    def _sync_sep(self, idx):
        e = getattr(self, "_sep_entries", {}).get(idx)
        if e is not None:
            e.configure(state="normal" if self.drafts.items[idx].boundary != B_PARTITION else "disabled")

    def set_default_use(self, floor_n: int, use: str):
        self.drafts.settings.default_uses[str(floor_n)] = use

    # ------------------------------------------------------------------ 그리기
    def render(self):
        self._render_defaults()
        pos = self.canvas.yview()[0]
        for w in self.body.winfo_children():
            w.destroy()
        for k in [k for k in self._vars if k != "partition_t" and not (isinstance(k, tuple) and k[0] == "default")]:
            del self._vars[k]
        self._info_vars.clear()
        self._sep_entries = {}
        self._door_center_labels = {}
        for k in [k for k in self._combos if k[0] != "default"]:
            del self._combos[k]
        if "partition_t" in self._vars and self._vars["partition_t"].get() != self.drafts.settings.partition_t:
            self._vars["partition_t"].set(self.drafts.settings.partition_t)
        if not self.drafts.items:
            tk.Label(self.body, text="입력한 실 없음 (층마다 기본 실 하나)", fg="#888888", font=FONT).pack(anchor="w", padx=8, pady=6)
        for i, it in enumerate(self.drafts.items):
            self._build_room(i, it)
        self.count_var.set(f"실 {len(self.drafts.items)}개" if self.drafts.items else "")
        self.refresh_info()
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(pos)

    def _render_defaults(self):
        """층별 기본 실 용도 (위층부터). 비우면 자동: 최하층 = 승강장층, 그 위 = 대합실"""
        if not hasattr(self, "default_frame"):
            return
        for w in self.default_frame.winfo_children():
            w.destroy()
        for k in [k for k in self._combos if k[0] == "default"]:
            del self._combos[k]
        for k in [k for k in self._vars if isinstance(k, tuple) and k[0] == "default"]:
            del self._vars[k]
        tk.Label(self.default_frame, text="층별 기본 실", font=FONT).grid(row=0, column=0, sticky="w", padx=(0, 6))
        auto = RoomSettings()
        for col, n in enumerate(range(self.floor_count, 0, -1)):
            tk.Label(self.default_frame, text=level_name(self.floor_count, n), font=FONT).grid(row=0, column=1 + 2 * col, sticky="e")
            var = tk.StringVar(value=self.drafts.settings.default_uses.get(str(n)) or auto.default_use(n))
            self._vars[("default", n)] = var                         # 목록 선택·직접 입력 모두 변수 변경으로 반영
            var.trace_add("write", lambda *_, v=var, k=n: self.set_default_use(k, v.get()))
            c = ttk.Combobox(self.default_frame, values=ROOM_USES, width=7, font=FONT, textvariable=var)
            c.grid(row=0, column=2 + 2 * col, padx=(2, 6))
            self._combos[("default", n)] = c

    def _build_room(self, i, it: RoomDraft):
        box = tk.LabelFrame(self.body, text=f" 실 {i + 1} ", font=FONT_B, fg="#1B5E20", padx=6, pady=4)
        box.pack(fill="x", padx=(5, 8), pady=4)
        top = tk.Frame(box)
        top.pack(fill="x")
        tk.Label(top, text="이름", font=FONT).pack(side="left")
        self._entry(top, it, "name", (i, "name"), 8).pack(side="left", padx=(2, 6))
        tk.Label(top, text="층", font=FONT).pack(side="left")
        floors = self.floor_names()
        fc = ttk.Combobox(top, values=floors, state="readonly", width=5, font=FONT)
        fc.current(min(it.floor, len(floors)) - 1)
        fc.bind("<<ComboboxSelected>>", lambda e, c=fc, k=i: self.set_floor(k, c.current() + 1))
        fc.pack(side="left", padx=(2, 6))
        self._combos[(i, "floor")] = fc
        tk.Label(top, text="~", font=FONT).pack(side="left")
        tc = ttk.Combobox(top, values=[SAME_FLOOR] + floors, state="readonly", width=7, font=FONT)
        tc.current(it.floor_to if it.floor < it.floor_to <= len(floors) else 0)
        tc.bind("<<ComboboxSelected>>", lambda e, c=tc, k=i: self.set_floor_to(k, c.current()))
        tc.pack(side="left", padx=(0, 6))
        self._combos[(i, "floor_to")] = tc
        tk.Label(top, text="용도", font=FONT).pack(side="left")
        uvar = tk.StringVar(value=it.use)
        self._vars[(i, "use")] = uvar
        uvar.trace_add("write", lambda *_, v=uvar, k=i: self.set_use(k, v.get()))
        uc = ttk.Combobox(top, values=ROOM_USES, width=8, font=FONT, textvariable=uvar)   # 목록 선택 또는 직접 입력
        uc.pack(side="left", padx=(2, 0))
        self._combos[(i, "use")] = uc
        tk.Button(top, text="삭제", font=FONT, command=lambda: self.remove_room(i)).pack(side="right")

        frow = tk.Frame(box)
        frow.pack(fill="x", pady=(4, 0))
        tk.Label(frow, text="마감", font=FONT).pack(side="left")
        fd = self.entries.get("finish_drafts")
        names = ["(용도 기준)"] + (fd.names() if fd is not None else [])
        fc = ttk.Combobox(frow, values=names, state="readonly", width=14, font=FONT)
        fc.set(it.finish if it.finish in names else names[0])
        fc.bind("<<ComboboxSelected>>", lambda e, c=fc, k=i: self.set_finish(k, c.get()))
        fc.pack(side="left", padx=(2, 0))
        self._combos[(i, "finish")] = fc
        tk.Label(frow, text="구역", font=FONT).pack(side="left", padx=(10, 2))
        ad = self.entries.get("annex_drafts")
        zones = ["본체"] + (ad.names() if ad is not None else [])
        zc = ttk.Combobox(frow, values=zones, state="readonly", width=10, font=FONT)
        zc.set(it.zone if it.zone in zones else zones[0])
        zc.bind("<<ComboboxSelected>>", lambda e, c=zc, k=i: self.set_zone(k, "" if c.get() == "본체" else c.get()))
        zc.pack(side="left")
        self._combos[(i, "zone")] = zc

        row = tk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text="경계", font=FONT).pack(side="left")
        bc = ttk.Combobox(row, values=BOUNDARY_LABELS, state="readonly", width=12, font=FONT)
        bc.set(it.boundary if it.boundary in BOUNDARY_LABELS else BOUNDARY_LABELS[0])
        bc.bind("<<ComboboxSelected>>", lambda e, c=bc, k=i: self.set_boundary(k, c.get()))
        bc.pack(side="left", padx=(2, 8))
        self._combos[(i, "boundary")] = bc
        tk.Label(row, text="두께 (구획분리 0 = 가상 경계선)", font=FONT).pack(side="left")
        se = self._entry(row, it, "sep_t", (i, "sep_t"), 5)
        se.pack(side="left", padx=(2, 0))
        self._sep_entries[i] = se
        self._sync_sep(i)

        grid = tk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        heads = ((("박스 s 시작", "sta0", "박스 s 끝", "sta1"), ("박스 t 시작 (−)", "t0", "박스 t 끝 (+)", "t1")) if it.zone
                 else (("시작 STA", "sta0", "끝 STA", "sta1"), ("t 시작 (−)", "t0", "t 끝 (+)", "t1")))
        for r, (l1, a1, l2, a2) in enumerate(heads):
            tk.Label(grid, text=l1, font=FONT).grid(row=r, column=0, sticky="w")
            self._entry(grid, it, a1, (i, a1), ENTRY_W + 2).grid(row=r, column=1, padx=(2, 12), pady=1)
            tk.Label(grid, text=l2, font=FONT).grid(row=r, column=2, sticky="w")
            self._entry(grid, it, a2, (i, a2), ENTRY_W + 2).grid(row=r, column=3, padx=(2, 0), pady=1)
        PB.button(grid, "영역 선택", lambda k=i: PB.pick_room_rect(self, k)).grid(row=0, column=4, rowspan=2, padx=(8, 0), sticky="ns")
        doors = tk.Frame(box)
        doors.pack(fill="x", pady=(4, 0))
        for k, d in enumerate(it.doors):
            dr = tk.Frame(doors)
            dr.pack(fill="x", pady=1)
            tk.Label(dr, text=f"문{k + 1}", font=FONT).pack(side="left")
            sc = ttk.Combobox(dr, values=list(DOOR_SIDE_LABELS), state="readonly", width=12, font=FONT)
            sc.set(d.side if d.side in DOOR_SIDE_LABELS else list(DOOR_SIDE_LABELS)[0])
            sc.bind("<<ComboboxSelected>>", lambda e, c=sc, ii=i, kk=k: self.set_door_side(ii, kk, c.get()))
            sc.pack(side="left", padx=(2, 4))
            self._combos[(i, "door", k, "side")] = sc
            lab = tk.Label(dr, text=door_center_label(d.side), font=FONT)
            lab.pack(side="left")
            self._door_center_labels[(i, k)] = lab
            self._entry(dr, d, "center", (i, "door", k, "center"), 7).pack(side="left", padx=(2, 4))
            tk.Label(dr, text="폭", font=FONT).pack(side="left")
            self._entry(dr, d, "width", (i, "door", k, "width"), 4).pack(side="left", padx=(2, 2))
            tk.Label(dr, text="높이", font=FONT).pack(side="left")
            self._entry(dr, d, "height", (i, "door", k, "height"), 4).pack(side="left", padx=(2, 4))
            kc = ttk.Combobox(dr, values=DOOR_KIND_LABELS, state="readonly", width=9, font=FONT)
            kc.set(d.kind if d.kind in DOOR_KIND_LABELS else DOOR_KIND_LABELS[0])
            kc.bind("<<ComboboxSelected>>", lambda e, c=kc, ii=i, kk=k: self.set_door_kind(ii, kk, c.get()))
            kc.pack(side="left")
            self._combos[(i, "door", k, "kind")] = kc
            tk.Button(dr, text="−", font=FONT, width=2, command=lambda ii=i, kk=k: self.remove_door(ii, kk)).pack(side="right")
            PB.button(dr, "선택", lambda ii=i, kk=k: PB.pick_door(self, ii, kk)).pack(side="right", padx=(0, 2))
            d2 = tk.Frame(doors)                          # 둘째 줄: 열림 방향 · 경첩 쪽
            d2.pack(fill="x", pady=(0, 2))
            tk.Label(d2, text="      열림", font=FONT).pack(side="left")
            for attr, table, w in (("swing", DOOR_SWING_LABELS, 7), ("hinge", DOOR_HINGE_LABELS, 10)):
                cb = ttk.Combobox(d2, values=list(table), state="readonly", width=w, font=FONT)
                cb.set(getattr(d, attr) if getattr(d, attr) in table else list(table)[0])
                cb.bind("<<ComboboxSelected>>", lambda ev, c=cb, dd=d, a=attr: setattr(dd, a, c.get()))
                cb.pack(side="left", padx=(2, 4))
                self._combos[(i, "door", k, attr)] = cb
            tk.Label(d2, text="(왼쪽·오른쪽 = 실 안에서 볼 때)", font=("Malgun Gothic", 8), fg="#777777").pack(side="left")
        tk.Button(box, text="+ 문", font=FONT, command=lambda ii=i: self.add_door(ii)).pack(anchor="w", pady=(2, 0))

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
        start = self._start_station()
        n = max(1, self.floor_count)
        try:
            clear = (float(self.entries["length"].get()), float(self.entries["width"].get()))
        except (KeyError, ValueError, AttributeError):
            clear = None
        for var, it in self._info_vars:
            if it.zone:
                var.set(preview(it, 0.0, n, None, self.drafts.settings.partition_t) + f"  · 구역 {it.zone} (박스 좌표)")
            else:
                var.set(preview(it, start, n, clear, self.drafts.settings.partition_t))
