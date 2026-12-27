import tkinter as tk
from tkinter import ttk
from dataclasses import dataclass
from types import SimpleNamespace
from tkinter import filedialog, messagebox

from config.alignment import Alignment
from config.alignment_config import AlignmentConfig
from config.alignment_io import describe, file_kind, load_alignment
from config.alignment_landxml import LandXMLOptions, scan_landxml
from gui.column_draft import level_name
from gui.project_file import embed_alignment
from gui.landxml_options_dialog import LandXMLOptionsDialog
from gui.xyz_options_dialog import XYZOptionsDialog
from config.station_config import StationParameters


DEFAULTS = StationParameters()          # 층별 높이 등 초기값의 단일 출처
COORD_KEYS = ("bp_x", "bp_y", "bp_z", "ep_x", "ep_y", "ep_z", "bp_station")


@dataclass
class AlignmentSource:
    """불러온 선형 파일 (없으면 BP/EP 좌표 입력을 사용)"""
    alignment: Alignment | None = None
    path: str = ""
    warnings: tuple = ()
    embedded: object = None            # 프로젝트 저장용으로 포함한 원본 (gui.project_file.EmbeddedAlignment)


from gui.widen_draft import KINDS as WIDEN_KINDS
from gui.widen_draft import SIDES as WIDEN_SIDES
from gui.widen_draft import WidenDraft, WidenDrafts
from gui.pick_fill import num
from preview.pick import LINE, PickRequest

SECTION_LABELS = ("개착 박스", "터널 (1-아치)", "원형 수직구")    # 본체 단면 콤보 (tk_adapter: "터널…" = tunnel, "원형 수직구" = shaft)


class StationTab:
    def __init__(self, parent, entries_dict, on_floors_changed_callback):
        self.parent = parent
        self.entries = entries_dict  # 메인 앱의 entries 공유받기
        self.on_floors_changed = on_floors_changed_callback  # 콜백 연결
        self._field_vars: dict[str, tk.StringVar] = {}       # tk 변수는 파이썬 객체가 회수되면 trace 도 사라지므로 보관
        self._height_vars: dict[int, tk.StringVar] = {}
        self._wall_vars: dict[int, tk.StringVar] = {}

    def build_station_tab(self):
        """탭 1: 선형 및 정거장 박스 기본 제원 입력"""
        pad_opts = {'padx': 15, 'pady': 4}
        AL, SP = AlignmentConfig(), StationParameters()   # 초기값은 dataclass 기본값이 단일 출처
        tk.Label(self.parent, text="[ WCS 절대 좌표계 선형 제원 ]", font=("Malgun Gothic", 10, "bold"), fg="#1565C0").pack(
            anchor="w", padx=15, pady=(10, 5))

        coord_frame = tk.Frame(self.parent)
        coord_frame.pack(anchor="w", padx=15, pady=2)

        tk.Label(coord_frame, text="BP X:", font=("Malgun Gothic", 9)).grid(row=0, column=0, sticky="w")
        self.entries["bp_x"] = tk.Entry(coord_frame, width=8)
        self.entries["bp_x"].grid(row=0, column=1, padx=4)
        self.entries["bp_x"].insert(0, str(AL.bp_x))

        tk.Label(coord_frame, text="BP Y:", font=("Malgun Gothic", 9)).grid(row=0, column=2, sticky="w", padx=(4, 0))
        self.entries["bp_y"] = tk.Entry(coord_frame, width=8)
        self.entries["bp_y"].grid(row=0, column=3, padx=4)
        self.entries["bp_y"].insert(0, str(AL.bp_y))

        tk.Label(coord_frame, text="BP Z:", font=("Malgun Gothic", 9)).grid(row=0, column=4, sticky="w", padx=(4, 0))
        self.entries["bp_z"] = tk.Entry(coord_frame, width=8)
        self.entries["bp_z"].grid(row=0, column=5, padx=4)
        self.entries["bp_z"].insert(0, str(AL.bp_z))

        tk.Label(coord_frame, text="EP X:", font=("Malgun Gothic", 9)).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.entries["ep_x"] = tk.Entry(coord_frame, width=8)
        self.entries["ep_x"].grid(row=1, column=1, padx=4, pady=(4, 0))
        self.entries["ep_x"].insert(0, str(AL.ep_x))

        tk.Label(coord_frame, text="EP Y:", font=("Malgun Gothic", 9)).grid(row=1, column=2, sticky="w", padx=(4, 0),
                                                                            pady=(4, 0))
        self.entries["ep_y"] = tk.Entry(coord_frame, width=8)
        self.entries["ep_y"].grid(row=1, column=3, padx=4, pady=(4, 0))
        self.entries["ep_y"].insert(0, str(AL.ep_y))

        tk.Label(coord_frame, text="EP Z:", font=("Malgun Gothic", 9)).grid(row=1, column=4, sticky="w", padx=(4, 0))
        self.entries["ep_z"] = tk.Entry(coord_frame, width=8)
        self.entries["ep_z"].grid(row=1, column=5, padx=4)
        self.entries["ep_z"].insert(0, str(AL.ep_z))

        tk.Label(coord_frame, text="선형 시작 측점:", font=("Malgun Gothic", 9)).grid(row=2, column=0, sticky="w")
        self.entries["bp_station"] = tk.Entry(coord_frame, width=8)
        self.entries["bp_station"].grid(row=2, column=1, padx=4)
        self.entries["bp_station"].insert(0, str(AL.bp_station))

        self._build_alignment_loader()

        tk.Label(self.parent, text="[ 정거장 횡단 및 구배 제원 ]", font=("Malgun Gothic", 10, "bold"), fg="#1565C0").pack(
            anchor="w", padx=15, pady=(15, 5))

        fields = [
            ("length", "정거장 내공 길이 (L, m):", str(SP.length)),
            ("width", "정거장 내공 폭 (W, m):", str(SP.width)),
            ("start_station", "정거장 시작 측점 STA(m):", str(SP.start_station)),
            ("offset", "기준선 ~ 바닥 상단 오프셋 (m):", str(SP.offset)),
            ("ground_el", "지표 EL (m, 비우면 없음):", "" if SP.ground_el is None else str(SP.ground_el)),
            ("floors", "층수:", str(SP.floors)),
            ("floor_t", "본체 바닥 슬래브 두께:", str(SP.floor_t)),
            ("mid_t", "중간층 바닥 슬래브 두께:", str(SP.mid_t)),
            ("roof_t", "본체 천장 슬래브 두께:", str(SP.roof_t)),
        ]

        for key, lbl, val in fields:
            row_f = tk.Frame(self.parent)
            row_f.pack(fill="x", **pad_opts)
            tk.Label(row_f, text=lbl, font=("Malgun Gothic", 9), width=25, anchor="w").pack(side="left")
            var = tk.StringVar(value=val)
            self._field_vars[key] = var               # 보관하지 않으면 회수되면서 Tcl 변수와 변경 감지(trace)가 사라짐
            e = tk.Entry(row_f, width=15, font=("Malgun Gothic", 9), textvariable=var)
            e.pack(side="right")
            self.entries[key] = e

            if key == "floors":                       # 층수를 바꾸면 층별 높이 입력칸 / 기둥 탭을 다시 구성
                self._floors_var = var
                if self.on_floors_changed:
                    e.bind("<KeyRelease>", self.on_floors_changed)
                self._build_floor_heights_frame()     # 층수 입력 바로 아래에 층별 높이
            if key in ("mid_t", "roof_t", "width"):   # 슬래브 두께/정거장 폭이 바뀌면 내공 표시를 갱신
                var.trace_add("write", lambda *a: self.refresh_heights())
        self.refresh_heights()
        self._build_section()
        self._build_widenings()

    # ------------------------------------------------------------------ 본체 단면 (개착 박스 | 터널 1-아치)
    def _build_section(self):
        """본체 단면 종류 + 터널 아치 제원 (tunnels/tunnel_layout.py — 아치 중심 = 선형 중심, 내공 바닥선 = FL)"""
        from config.station_config import TunnelParams
        TP = TunnelParams()
        font = ("Malgun Gothic", 9)
        box = tk.LabelFrame(self.parent, text=" 본체 단면 ", font=("Malgun Gothic", 9, "bold"), padx=6, pady=3)
        box.pack(fill="x", padx=15, pady=(8, 2))
        row = tk.Frame(box)
        row.pack(fill="x")
        tk.Label(row, text="단면:", font=font).pack(side="left")
        self._section_var = tk.StringVar(value=SECTION_LABELS[0])
        combo = ttk.Combobox(row, values=SECTION_LABELS, state="readonly", width=14, font=font, textvariable=self._section_var)
        combo.pack(side="left", padx=4)
        self.entries["section"] = combo
        self._section_info = tk.StringVar()
        tk.Label(row, textvariable=self._section_info, font=font, fg="#555555").pack(side="left", padx=6)
        arch = tk.Frame(box)
        arch.pack(fill="x", pady=(2, 0))
        for k, (key, lbl, val) in enumerate((("tun_R1", "위 원호 R1", TP.R1), ("tun_top_angle", "위 원호 각(°)", TP.top_angle),
                                              ("tun_R2", "옆 원호 R2", TP.R2), ("tun_r2_angle", "옆 원호 각(°)", TP.r2_angle),
                                              ("tun_ts", "라이닝 두께", TP.ts))):
            tk.Label(arch, text=lbl, font=font).grid(row=k // 3, column=(k % 3) * 2, sticky="w")
            var = tk.StringVar(value=f"{val:g}")
            self._field_vars[key] = var
            e = tk.Entry(arch, width=7, font=font, textvariable=var)
            e.grid(row=k // 3, column=(k % 3) * 2 + 1, padx=(2, 10), sticky="w")
            self.entries[key] = e
            var.trace_add("write", lambda *a: self.refresh_section())
        shaft = tk.Frame(box)                  # 원형 수직구 (shafts/ — 내공 길이 = 내공 폭 = 원 내경)
        shaft.pack(fill="x", pady=(2, 0))
        for k, (key, lbl, val, w) in enumerate((("shaft_lining_t", "수직구 라이닝 두께", "0.9", 7),
                                                 ("shaft_switch_el", "원형→박스 전환 EL (비우면 모두 원형)", "", 9),
                                                 ("shaft_inner_d", "원 내경 (비우면 내공 폭)", "", 7),
                                                 ("shaft_center_s", "원 중심 STA (비우면 가운데)", "", 9),
                                                 ("shaft_center_t", "원 중심 t (비우면 0)", "", 7))):
            tk.Label(shaft, text=lbl, font=font).grid(row=k // 2, column=k % 2 * 2, sticky="w")
            var = tk.StringVar(value=val)
            self._field_vars[key] = var
            e = tk.Entry(shaft, width=w, font=font, textvariable=var)
            e.grid(row=k // 2, column=k % 2 * 2 + 1, padx=(2, 10), sticky="w")
            self.entries[key] = e
            var.trace_add("write", lambda *a: self.refresh_section())
        self._section_var.trace_add("write", lambda *a: self.refresh_section())
        for key in ("width", "floor_t"):
            if key in self._field_vars:
                self._field_vars[key].trace_add("write", lambda *a: self.refresh_section())
        self.refresh_section()

    def refresh_section(self):
        """터널이면 아치 내공 바닥 폭·꼭대기 높이 안내"""
        if not hasattr(self, "_section_info"):
            return
        if self._section_var.get() == SECTION_LABELS[2]:
            try:
                w, lt = float(self.entries["width"].get()), float(self.entries["shaft_lining_t"].get())
                d = self.entries["shaft_inner_d"].get().strip()
                if d:
                    self._section_info.set(f"원 내경 {float(d):g} m · 외경 {float(d) + 2 * lt:.2f} m · 상부 박스 내공 = 내공 길이 × 폭 {w:g} m")
                else:
                    self._section_info.set(f"원 내경 = 내공 폭 {w:g} m (내공 길이도 같게) · 외경 {w + 2 * lt:.2f} m")
            except Exception:
                self._section_info.set("→ 수직구 제원을 확인하세요")
            return
        if not self._section_var.get().startswith("터널"):
            self._section_info.set("측벽·천장 슬래브 (개착식)")
            return
        try:
            from config.station_config import StationParameters, TunnelParams
            from tunnels.tunnel_layout import tunnel_section
            f = lambda k: float(self.entries[k].get())
            tp = TunnelParams(R1=f("tun_R1"), top_angle=f("tun_top_angle"), R2=f("tun_R2"), r2_angle=f("tun_r2_angle"), ts=f("tun_ts"))
            st = StationParameters(section="tunnel", tunnel=tp, floor_t=f("floor_t"))
            sec = tunnel_section(SimpleNamespace(station=st))
            self._section_info.set(f"내공 바닥 폭 {2 * sec.half:.2f} m · 외곽 폭 {2 * sec.outer_half:.2f} m · 꼭대기 FL+{sec.top:.2f} m")
        except Exception:
            self._section_info.set("→ 아치 제원을 확인하세요")

    # ------------------------------------------------------------------ 구조물 확폭
    def _build_widenings(self):
        """확폭 목록: 쪽 · 층(비우면 전 층) · 시작/끝 STA(비우면 끝까지) · 확폭량 · 전이 길이(비우면 45°, 0 = 직각)"""
        self.widen_drafts = WidenDrafts()
        self.entries['widen_drafts'] = self.widen_drafts
        self._widen_vars = {}
        box = tk.LabelFrame(self.parent, text=" 구조물 확폭 (구간만 측벽 내공면 이동 또는 벽 두께 증가) ", font=("Malgun Gothic", 9, "bold"),
                            padx=6, pady=3)
        box.pack(fill="x", padx=15, pady=(2, 6))
        bar = tk.Frame(box)
        bar.pack(fill="x")
        tk.Button(bar, text="+ 확폭 추가", font=("Malgun Gothic", 9), command=self.add_widening).pack(side="left")
        tk.Label(bar, text="층·STA 비우면 전 층·끝까지, 전이 비우면 45°(=확폭량), 0 = 직각", font=("Malgun Gothic", 8),
                 fg="#555555").pack(side="left", padx=6)
        self.widen_frame = tk.Frame(box)
        self.widen_frame.pack(fill="x")
        self.render_widenings()

    def add_widening(self):
        self.widen_drafts.items.append(WidenDraft())
        self.render_widenings()

    def remove_widening(self, i):
        del self.widen_drafts.items[i]
        self.render_widenings()

    def render_widenings(self):
        for w in self.widen_frame.winfo_children():
            w.destroy()
        self._widen_vars.clear()
        font = ("Malgun Gothic", 9)
        if not self.widen_drafts.items:
            tk.Label(self.widen_frame, text="확폭 없음", font=font, fg="#888888").grid(row=0, column=0, sticky="w")
            return
        heads = ("쪽", "종류", "층", "시작 STA", "끝 STA", "확폭량", "전이(시작)", "전이(끝)", "")
        for c, h in enumerate(heads):
            tk.Label(self.widen_frame, text=h, font=("Malgun Gothic", 8), fg="#555555").grid(row=0, column=c, sticky="w")
        for r, it in enumerate(self.widen_drafts.items, start=1):
            combo = ttk.Combobox(self.widen_frame, values=WIDEN_SIDES, state="readonly", width=9, font=font)
            combo.set(it.side)
            combo.bind("<<ComboboxSelected>>", lambda e, o=it, cb=combo: setattr(o, "side", cb.get()))
            combo.grid(row=r, column=0, padx=1, pady=1)
            self._widen_vars[(r - 1, "side")] = combo
            kc = ttk.Combobox(self.widen_frame, values=WIDEN_KINDS, state="readonly", width=8, font=font)
            kc.set(it.kind)
            kc.bind("<<ComboboxSelected>>", lambda e, o=it, cb=kc: setattr(o, "kind", cb.get()))
            kc.grid(row=r, column=1, padx=1, pady=1)
            self._widen_vars[(r - 1, "kind")] = kc
            for c, (attr, w) in enumerate((("floors", 7), ("s_start", 9), ("s_end", 9), ("amount", 5),
                                           ("taper_in", 6), ("taper_out", 6)), start=2):
                var = tk.StringVar(value=getattr(it, attr))
                self._widen_vars[(r - 1, attr)] = var
                var.trace_add("write", lambda *_, o=it, a=attr, v=var: setattr(o, a, v.get()))
                tk.Entry(self.widen_frame, textvariable=var, width=w, font=font).grid(row=r, column=c, padx=1, pady=1)
            tk.Button(self.widen_frame, text="−", font=font, width=2,
                      command=lambda k=r - 1: self.remove_widening(k)).grid(row=r, column=8)
            tk.Button(self.widen_frame, text="선택", font=font, bg="#FFF3E0",
                      command=lambda k=r - 1: self.pick_widening(k)).grid(row=r, column=9, padx=(2, 0))

    def pick_widening(self, i) -> bool:
        """미리보기 평면에서 확폭 구간 선택: 보고 있는 층에서 시작·끝 두 점 → 층·시작/끝 STA·쪽(두 점 t 평균의 부호)"""
        fn = self.entries.get("pick")
        if fn is None:
            return False
        it = self.widen_drafts.items[i]
        holder = []

        def done(pts):
            req = holder[0]
            try:
                base = float(self.entries["start_station"].get())
            except (KeyError, ValueError):
                base = 0.0
            (s0, t0), (s1, t1) = pts[0], pts[-1]
            n = self._read_floor_count() or 1
            values = {"floors": level_name(n, req.floor) if req.floor else it.floors,
                      "s_start": num(base + min(s0, s1)), "s_end": num(base + max(s0, s1))}
            for attr, v in values.items():
                var = self._widen_vars.get((i, attr))
                if var is not None:
                    var.set(v)
                else:
                    setattr(it, attr, v)
            side = WIDEN_SIDES[0] if (t0 + t1) >= 0 else WIDEN_SIDES[1]
            it.side = side
            combo = self._widen_vars.get((i, "side"))
            if combo is not None:
                combo.set(side)
        req = PickRequest(kind=LINE, floor=0, title=f"확폭 {i + 1} 구간 (지금 보는 층, 넓힐 쪽 벽 근처에서 시작·끝)", on_done=done)
        holder.append(req)
        return bool(fn(req))

    # ------------------------------------------------------------------ 층별 제원 (높이, 외벽 두께)
    def _build_floor_heights_frame(self):
        self.heights_frame = tk.LabelFrame(self.parent, text=" 층별 제원 (최하층부터) ", font=("Malgun Gothic", 9, "bold"),
                                           fg="#1565C0", padx=8, pady=4)
        self.heights_frame.pack(fill="x", padx=15, pady=(2, 6))
        self._height_text: dict[int, str] = {}          # 층 번호 → 입력한 문자열 (층수를 바꿔도 보존)
        self._wall_text: dict[int, str] = {}
        self._trim_s_text: dict[int, str] = {}           # 층별 시점·종점 줄임 (비우면 0 — 층마다 길이가 다른 정거장)
        self._trim_e_text: dict[int, str] = {}
        self._slab_text: dict[int, str] = {}             # 그 층 바로 위 중간 슬래브 두께 (비우면 mid_t)
        self._cw_text: dict[int, str] = {}               # 층별 내공 폭 (터널만, 비우면 W)
        self._trim_vars: dict[tuple, tk.StringVar] = {}
        self._clear_labels: dict[int, tuple] = {}       # 층 번호 → (StringVar, Label)
        self.total_var = tk.StringVar(value="")
        self.floor_count = 0
        self.update_floor_heights()

    def _read_floor_count(self):
        try:
            n = int(self.entries["floors"].get().strip())
        except (KeyError, ValueError):
            return None
        return n if 1 <= n <= 20 else None

    def update_floor_heights(self):
        """층수가 바뀌면 호출. 기존 층의 입력은 보존하고 새 층은 바로 아래 층과 같은 값으로 시작"""
        if not hasattr(self, "heights_frame"):
            return
        n = self._read_floor_count()
        if n is None:
            n = self.floor_count or len(DEFAULTS.floor_heights)      # 입력 도중(빈칸/0 등)에는 현재 상태 유지
        if n == self.floor_count:
            return
        self.floor_count = n
        for w in self.heights_frame.winfo_children():
            w.destroy()
        for key in [k for k in self.entries if k.startswith(("floor_height_", "wall_t_", "trim_s_", "trim_e_", "clear_w_", "slab_t_"))]:
            del self.entries[key]
        self._clear_labels.clear()
        self._height_vars.clear()
        self._wall_vars.clear()
        self._trim_vars.clear()
        font, small = ("Malgun Gothic", 9), ("Malgun Gothic", 8)
        grid = tk.Frame(self.heights_frame)
        grid.pack(fill="x")
        for col, title in enumerate(("층", "층 높이 (m)", "외벽 두께 (m)", "시점 줄임", "종점 줄임", "내공 폭(터널)", "위 슬래브", "내공 높이 / 외곽 폭")):
            tk.Label(grid, text=title, font=small, fg="#555555", anchor="w").grid(row=0, column=col, sticky="w", padx=(0, 8))
        last_h, last_w = str(DEFAULTS.floor_heights[0]), str(DEFAULTS.wall_ts[0])
        for i in range(1, n + 1):
            h_default = str(DEFAULTS.floor_heights[i - 1]) if i <= len(DEFAULTS.floor_heights) else last_h
            w_default = str(DEFAULTS.wall_ts[i - 1]) if i <= len(DEFAULTS.wall_ts) else last_w
            h_text = self._height_text.setdefault(i, h_default)
            w_text = self._wall_text.setdefault(i, w_default)
            last_h, last_w = h_text, w_text
            tk.Label(grid, text=level_name(n, i), font=font, anchor="w", width=5).grid(row=i, column=0, sticky="w", pady=1)
            for col, (store, vars_, key, text) in enumerate(((self._height_text, self._height_vars, "floor_height_", h_text),
                                                             (self._wall_text, self._wall_vars, "wall_t_", w_text)), start=1):
                var = tk.StringVar(value=text)
                vars_[i] = var                                   # 보관하지 않으면 회수되면서 변경 감지(trace)가 사라짐
                e = tk.Entry(grid, width=9, font=font, textvariable=var)
                e.grid(row=i, column=col, sticky="w", padx=(0, 8), pady=1)
                self.entries[f"{key}{i}"] = e
                var.trace_add("write", lambda *a, i=i, v=var, store=store: (store.__setitem__(i, v.get()), self.refresh_heights()))
            for col, (store, key) in enumerate(((self._trim_s_text, "trim_s_"), (self._trim_e_text, "trim_e_"),
                                                (self._cw_text, "clear_w_"), (self._slab_text, "slab_t_")), start=3):
                if key == "slab_t_" and i == n:                  # 최상층 위 = 천장 슬래브 (천장 두께 입력)
                    continue
                var = tk.StringVar(value=store.setdefault(i, ""))
                self._trim_vars[(key, i)] = var                  # 보관하지 않으면 회수되면서 변경 감지(trace)가 사라짐
                e = tk.Entry(grid, width=7, font=font, textvariable=var)
                e.grid(row=i, column=col, sticky="w", padx=(0, 6), pady=1)
                self.entries[f"{key}{i}"] = e
                var.trace_add("write", lambda *a, i=i, v=var, store=store: (store.__setitem__(i, v.get()), self.refresh_heights()))
            clear_var = tk.StringVar(value="")
            lbl = tk.Label(grid, textvariable=clear_var, font=small, fg="#555555", anchor="w")
            lbl.grid(row=i, column=7, sticky="w")
            self._clear_labels[i] = (clear_var, lbl)
        tk.Label(self.heights_frame, textvariable=self.total_var, font=("Malgun Gothic", 9, "bold"), fg="#1565C0").pack(anchor="w", pady=(4, 0))
        tk.Label(self.heights_frame, justify="left", fg="#666666", font=small, wraplength=410,
                 text="층 높이 = 그 층 바닥 슬래브 상면 ~ 바로 위 슬래브 상면 (최하층은 본체 바닥 슬래브 상면, 최상층은 천장 슬래브 상면까지). "
                      "합계가 정거장 총 높이입니다. 길이·폭은 벽체 안쪽 면 사이(내공)이고 모든 층에서 고정입니다. "
                      "외벽 두께는 층마다 달라도 되고, 벽은 내공 바깥쪽에 붙어서 바깥면이 층마다 계단식으로 달라집니다 "
                      "(외곽 폭 = 내공 폭 + 2 × 외벽 두께, 내공 높이 = 층 높이 − 위쪽 슬래브 두께). "
                      "시점·종점 줄임(m, 비우면 0)을 주면 그 층만 짧아집니다 (단부 벽이 그 자리에, 최하층은 줄일 수 없음). "
                      "위층이 없는 아래층 부분은 천장 두께 슬래브, 아래층이 없는 위층 부분은 바닥 두께 슬래브가 됩니다. "
                      "위 슬래브(m, 비우면 중간층 바닥 두께)는 그 층 바로 위 중간 슬래브만 두께를 다르게 합니다. "
                      "내공 폭(터널 단면만, 비우면 W)을 주면 그 층 내공이 양쪽으로 넓어집니다 (W 이상, 아치 안 — 승강장층을 넓게).").pack(anchor="w")
        self.refresh_heights()

    def refresh_heights(self):
        """총 높이(합계)와 층별 내공(높이, 폭)을 다시 계산해 표시"""
        if not hasattr(self, "floor_count") or not self._clear_labels:
            return

        def num(key):
            e = self.entries.get(key)
            try:
                return float(e.get()) if e is not None else None
            except ValueError:
                return None
        n, mid, roof, width, length = self.floor_count, num("mid_t"), num("roof_t"), num("width"), num("length")

        def trim(key):
            e = self.entries.get(key)
            text = e.get().strip() if e is not None else ""
            if not text:
                return 0.0
            try:
                return float(text)
            except ValueError:
                return None
        heights = [num(f"floor_height_{i}") for i in range(1, n + 1)]
        for i, h in enumerate(heights, start=1):
            above, wt = (mid if i < n else roof), num(f"wall_t_{i}")
            own = trim(f"slab_t_{i}") if i < n else 0.0
            above = None if own is None or own < 0 else (own or above)
            var, lbl = self._clear_labels[i]
            if h is None or above is None or wt is None or width is None:
                var.set("→ 입력값을 확인하세요")
                lbl.configure(fg="#C62828")
            else:
                clear_h, outer_w = h - above, width + 2 * wt            # 안쪽 면(내공)은 고정이므로 외곽 폭이 층마다 달라짐
                a, b = trim(f"trim_s_{i}"), trim(f"trim_e_{i}")
                cw = trim(f"clear_w_{i}")
                bad = a is None or b is None or a < 0 or b < 0 or cw is None or (cw and cw < width)
                if cw:
                    outer_w = cw + 2 * wt
                txt = f"→ 내공 높이 {clear_h:.2f} m · 외곽 폭 {outer_w:.2f} m"
                if bad:
                    txt += " · 줄임 확인"
                elif (a or b) and length is not None:
                    txt += f" · 길이 {length - a - b:.2f} m"
                var.set(txt)
                lbl.configure(fg="#C62828" if clear_h <= 0 or wt <= 0 or bad else "#555555")
        ok = all(h is not None for h in heights)
        self.total_var.set(f"총 높이 H = {sum(heights):.2f} m   ({n}개 층 합계)" if ok else "총 높이: 입력값을 확인하세요")
        if "mid_t" in self.entries:                       # 1개 층이면 중간층 바닥 슬래브가 없음
            self.entries["mid_t"].configure(state="disabled" if n == 1 else "normal")

    # ------------------------------------------------------------------ 곡선 선형 파일
    def _build_alignment_loader(self):
        self.source = AlignmentSource()
        self.entries["alignment_source"] = self.source
        frame = tk.Frame(self.parent)
        frame.pack(anchor="w", padx=15, pady=(6, 0), fill="x")
        tk.Button(frame, text="선형 파일 불러오기…", font=("Malgun Gothic", 9),
                  command=self.load_alignment_file).pack(side="left")
        self.reset_btn = tk.Button(frame, text="BP/EP 직선으로", font=("Malgun Gothic", 9), state="disabled",
                                   command=self.reset_alignment)
        self.reset_btn.pack(side="left", padx=6)
        self.align_status = tk.StringVar(value="선형: 위의 BP/EP 좌표 (직선)")
        tk.Label(self.parent, textvariable=self.align_status, font=("Malgun Gothic", 8), fg="#555555",
                 wraplength=430, justify="left").pack(anchor="w", padx=15)

    def _set_coord_state(self, state):
        for k in COORD_KEYS:
            self.entries[k].configure(state=state)

    def load_alignment_file(self):
        path = filedialog.askopenfilename(
            title="선형 파일 선택",
            filetypes=[("선형 파일", "*.xml *.landxml *.json *.txt *.csv *.dat *.xyz *.asc"), ("LandXML", "*.xml *.landxml"),
                       ("선형 정의 JSON", "*.json"), ("좌표 목록 (txt, csv 등)", "*.txt *.csv *.dat *.xyz *.asc"),
                       ("모든 파일", "*.*")])
        if not path:
            return
        options, kind = None, file_kind(path)
        if kind == "text":                                  # 좌표 목록은 열 순서/시작 측점을 물어봄
            options = self._ask_xyz_options(path)
            if options is None:
                return
        elif kind == "landxml":                             # LandXML 은 고를 것이 있을 때만 물어봄
            try:
                infos = scan_landxml(path)
            except ValueError as e:
                messagebox.showerror("선형 파일 오류", str(e))
                return
            if len(infos) == 1 and len(infos[0].profiles) <= 1:
                options = LandXMLOptions()
            else:
                options = self._ask_landxml_options(path, infos)
                if options is None:
                    return
        try:
            a = load_alignment(path, options)
        except ValueError as e:
            messagebox.showerror("선형 파일 오류", str(e))
            return
        try:
            embedded = embed_alignment(path, options)
        except OSError as e:
            messagebox.showerror("선형 파일 오류", f"{path}: 프로젝트에 포함할 수 없습니다 ({e.strerror})")
            return
        self.set_alignment(a, path, embedded, adjust_start=True)

    def set_alignment(self, a, path, embedded, adjust_start=False, note=""):
        """선형 파일을 적용 (불러오기 · 프로젝트 열기 공통). adjust_start: 정거장 시작 측점이 선형 밖이면 선형 시작으로 맞춤"""
        self.source.alignment, self.source.path, self.source.embedded = a, path, embedded
        self.source.warnings = tuple(getattr(a, "warnings", ()))
        self._set_coord_state("disabled")
        self.reset_btn.configure(state="normal")
        if adjust_start:
            note += self._fit_start_station(a)
        for w in self.source.warnings[:3]:
            note += f"\n⚠ {w}"
        self.align_status.set(f"선형: {path.replace(chr(92), '/').rsplit('/', 1)[-1]} ({describe(a)}). BP/EP 입력은 사용하지 않습니다.{note}")

    def _fit_start_station(self, a) -> str:
        try:
            cur, length = float(self.entries["start_station"].get()), float(self.entries["length"].get())
        except ValueError:
            cur = length = None
        if cur is None or cur < a.start_station - 1e-6 or cur + length > a.end_station + 1e-6:
            self.entries["start_station"].delete(0, "end")
            self.entries["start_station"].insert(0, str(a.start_station))
            return f"\n정거장 시작 측점을 선형 시작({a.start_station:g})에 맞췄습니다."
        return ""

    def _ask_xyz_options(self, path):
        """좌표 목록 파일의 열 순서 / 시작 측점 / 평활 반폭을 묻는 대화상자 (취소하면 None)"""
        return XYZOptionsDialog(self.parent.winfo_toplevel(), path).result

    def _ask_landxml_options(self, path, infos):
        """LandXML 의 선형 / 종단 / 좌표 순서를 고르는 대화상자 (취소하면 None)"""
        return LandXMLOptionsDialog(self.parent.winfo_toplevel(), path, infos).result

    def reset_alignment(self):
        self.source.alignment, self.source.path, self.source.warnings, self.source.embedded = None, "", (), None
        self._set_coord_state("normal")
        self.reset_btn.configure(state="disabled")
        self.align_status.set("선형: 위의 BP/EP 좌표 (직선)")
