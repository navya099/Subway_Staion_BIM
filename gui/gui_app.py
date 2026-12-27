import copy
import dataclasses
import os
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, ttk

from engine.bim_engine import BIMEngine
from gui.column_tab import ColumnTab
from gui.elevator_tab import ElevatorTab
from gui.entrance_tab import EntranceTab
from gui.escalator_tab import EscalatorTab
from gui.finish_tab import FinishTab
from gui.opening_tab import OpeningTab
from gui.passage_tab import PassageTab
from gui.platform_tab import PlatformTab
from gui.print_tab import PrintTab
from gui.room_tab import RoomTab
from gui.project_file import FILETYPES, LIST_DRAFTS, SUFFIX, ProjectState, RecentProjects, open_project, save_project
from gui.annex_tab import AnnexTab
from gui.link_tab import LinkTab
from gui.transfer_tab import TransferTab
from gui.incline_tab import InclineTab
from gui.prop_tab import PropTab
from gui.sign_tab import SignTab
from gui.stair_tab import StairTab
from gui.tactile_tab import TactileTab
from gui.vent_tab import VentTab
from gui.station_tab import StationTab
from gui.tk_adapter import TkAdapter
from gui.preview_window import PreviewWindow
from gui.station_set import KIND_LABELS, LABEL_KIND, MAIN_NAME, LinkedStationDraft, StationSlot, build_config


APP_TITLE = "지하철 개착정거장 자동 설계 (BIM Engine)"
FLOOR_KEYS = ("floor_height_", "wall_t_", "trim_s_", "trim_e_", "clear_w_", "slab_t_")       # 층수에 따라 다시 만들어지는 입력칸
BOX_TABS = (0, 13)                               # 외곽만 정거장에서 쓰는 탭 (1.선형, 14.출력)
DRAFT_TABS = ("column_tab", "room_tab", "opening_tab", "stair_tab", "escalator_tab", "elevator_tab", "passage_tab", "entrance_tab",
              "vent_tab", "tactile_tab", "prop_tab", "annex_tab", "link_tab", "transfer_tab", "incline_tab")


class StationBIMApp:
    def __init__(self, root: tk.Tk, recent_file=None, watch=True):
        """recent_file: 최근 프로젝트 목록 파일 (기본: 사용자 설정 폴더). watch: 제목 표시줄의 변경 표시(*)를 주기적으로 갱신"""
        self.floor_col_frame = None
        self.entries = {}
        self.root = root
        self.root.geometry("930x1024")
        self.root.resizable(False, True)
        # 콤보박스 위에서 휠을 굴리면 ttk 기본 동작이 값을 바꾸고 <<ComboboxSelected>> 까지 보냄 — 스크롤하다가 분기·층 같은
        # 선택이 몰래 바뀌던 문제. 휠은 탭 스크롤(bind_all)에만 쓰도록 콤보박스 클래스 바인딩을 지움
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.unbind_class("TCombobox", ev)
        self.project_path = None
        self.recent = RecentProjects(recent_file)
        self.preview = None                          # 미리보기 창 (PreviewWindow)
        self.entries["pick"] = self.request_pick       # 입력 탭의 [선택] 버튼 → 미리보기 평면에서 위치 선택
        self.entries["annex_frame"] = self.annex_frame  # 부속 박스 실 선택: 정거장 (s, t) → 박스 (s, t)
        self.slots = [StationSlot(MAIN_NAME, "full", None)]     # 다중 정거장: 0 = 신규 정거장, 나머지 = 붙은 정거장 (편집 중이 아니면 상태 보관)
        self.cur = 0

        self._build_ui()
        self._build_menu()
        self.root.update_idletasks()
        self._default_state = self.collect_state()   # 새 프로젝트 = 처음 화면
        self._blank_state = self._collect_live()     # 새로 붙이는 정거장의 처음 입력
        self._saved_key = self._default_state.key()
        self.refresh_title()
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)
        self._watch_job = None
        if watch:
            self._watch()

    def _build_ui(self):
        # 전체 메인 탭 노트북 생성 (탭 20개가 창 폭 930 안에 다 보이도록 제목은 짧게, 좌우 여백은 작게)
        ttk.Style(self.root).configure("TNotebook.Tab", padding=(1, 2), font=("Malgun Gothic", 8))
        self._build_station_bar()
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.notebook = notebook

        # 탭 1: 선형 및 본체 제원
        tab_station = ttk.Frame(notebook)
        notebook.add(tab_station, text="1.선형")
        self.station_tab = StationTab(tab_station, self.entries, self._on_floors_changed)
        self.station_tab.build_station_tab()

        # 탭 2: 승강장 제원
        tab_platform = ttk.Frame(notebook)
        notebook.add(tab_platform, text="2.승강장")
        self.platform_tab = PlatformTab(tab_platform, self.entries)
        self.platform_tab.build()

        # 탭 3: 중앙 기둥 제원
        tab_column = ttk.Frame(notebook)
        notebook.add(tab_column, text="3.기둥")
        self.column_tab = ColumnTab(tab_column, self.entries)
        self.column_tab.build()
        # 1번 탭에서 길이/외벽 두께를 바꾼 뒤 기둥 탭으로 오면 예상 기둥 개수를 다시 계산
        notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        # 탭 4: 실 (구획)
        tab_room = ttk.Frame(notebook)
        notebook.add(tab_room, text="4.실")
        self.room_tab = RoomTab(tab_room, self.entries)
        self.room_tab.build()

        # 탭 5: 마감 (용도별 마감표)
        tab_finish = ttk.Frame(notebook)
        notebook.add(tab_finish, text="5.마감")
        self.finish_tab = FinishTab(tab_finish, self.entries, on_names_changed=lambda: self.room_tab.render())
        self.finish_tab.build()
        self.room_tab.render()                           # 마감 종류 목록이 생겼으니 실 탭 덮어쓰기 콤보 갱신

        # 탭 6: 슬래브 오프닝
        tab_opening = ttk.Frame(notebook)
        notebook.add(tab_opening, text="6.오프닝")
        self.opening_tab = OpeningTab(tab_opening, self.entries)
        self.opening_tab.build()

        # 탭 7: 계단
        tab_stair = ttk.Frame(notebook)
        notebook.add(tab_stair, text="7.계단")
        self.stair_tab = StairTab(tab_stair, self.entries)
        self.stair_tab.build()

        # 탭 8: 에스컬레이터
        tab_esc = ttk.Frame(notebook)
        notebook.add(tab_esc, text="8.ESC")
        self.escalator_tab = EscalatorTab(tab_esc, self.entries)
        self.escalator_tab.build()

        # 탭 9: 엘리베이터
        tab_ev = ttk.Frame(notebook)
        notebook.add(tab_ev, text="9.EV")
        self.elevator_tab = ElevatorTab(tab_ev, self.entries)
        self.elevator_tab.build()

        # 탭 10: 출구통로
        tab_passage = ttk.Frame(notebook)
        notebook.add(tab_passage, text="10.통로")
        self.passage_tab = PassageTab(tab_passage, self.entries)
        self.passage_tab.build()

        # 탭 11: 출입구
        tab_entrance = ttk.Frame(notebook)
        notebook.add(tab_entrance, text="11.출입구")
        self.entrance_tab = EntranceTab(tab_entrance, self.entries)
        self.entrance_tab.build()

        # 탭 12: 환기구
        tab_vent = ttk.Frame(notebook)
        notebook.add(tab_vent, text="12.환기구")
        self.vent_tab = VentTab(tab_vent, self.entries)
        self.vent_tab.build()

        # 탭 13: 점자블록
        tab_tactile = ttk.Frame(notebook)
        notebook.add(tab_tactile, text="13.점자")
        self.tactile_tab = TactileTab(tab_tactile, self.entries)
        self.tactile_tab.build()

        # 탭 14: 출력 설정
        tab_print = ttk.Frame(notebook)
        notebook.add(tab_print, text="14.출력")
        self.print_tab = PrintTab(tab_print, self.entries)
        self.print_tab.build()

        # 탭 15: 사인 (역명판·안내사인)
        tab_sign = ttk.Frame(notebook)
        notebook.add(tab_sign, text="15.사인")
        self.sign_tab = SignTab(tab_sign, self.entries)
        self.sign_tab.build()

        # 탭 16: 비품 (배치 객체)
        tab_prop = ttk.Frame(notebook)
        notebook.add(tab_prop, text="16.비품")
        self.prop_tab = PropTab(tab_prop, self.entries)
        self.prop_tab.build()

        # 탭 17: 부속 박스 (본체 밖 구조물)
        tab_annex = ttk.Frame(notebook)
        notebook.add(tab_annex, text="17.부속")
        self.annex_tab = AnnexTab(tab_annex, self.entries)
        self.annex_tab.build()

        # 탭 18: 정거장 연결 (맞붙은 정거장 측벽 연결 개구부)
        tab_link = ttk.Frame(notebook)
        notebook.add(tab_link, text="18.연결")
        self.link_tab = LinkTab(tab_link, self.entries)
        self.link_tab.build()

        # 탭 19: 환승통로 (떨어진 다른 정거장까지 — 양 끝 측벽 개구부 자동)
        tab_transfer = ttk.Frame(notebook)
        notebook.add(tab_transfer, text="19.환승")
        self.entries["station_names"] = lambda: [s.name for i, s in enumerate(self.slots) if i != self.cur]
        self.transfer_tab = TransferTab(tab_transfer, self.entries)
        self.transfer_tab.build()

        # 탭 20: 경사갱 (깊은 터널 정거장 라이닝 옆면까지 에스컬레이터 경사 터널 — 양 끝 개구부 자동)
        tab_incline = ttk.Frame(notebook)
        notebook.add(tab_incline, text="20.경사갱")
        self.incline_tab = InclineTab(tab_incline, self.entries)
        self.incline_tab.build()

        # 하단 공통 실행 버튼 패널 (어떤 탭에 있든 항상 실행 가능)
        btn_frame = tk.Frame(self.root, bg="#ECEFF1", relief="groove", bd=1)
        btn_frame.pack(fill="x", padx=10, pady=(0, 10))

        tk.Button(btn_frame, text="성과물 출력", font=("Malgun Gothic", 9, "bold"), bg="#3F51B5", fg="white", width=22,
                  command=self.on_generate).pack(side="left", padx=8, pady=8)
        tk.Button(btn_frame, text="미리보기 (F5)", font=("Malgun Gothic", 9, "bold"), bg="#5C6BC0", fg="white", width=16,
                  command=self.on_preview).pack(side="left", padx=0, pady=8)
        tk.Button(btn_frame, text="종료", font=("Malgun Gothic", 9, "bold"), bg="#00897B", fg="white", width=22,
                  command=self.on_exit).pack(side="right", padx=8, pady=8)

    # ------------------------------------------------------------------ 다중 정거장 (편집 정거장 전환)
    def _build_station_bar(self):
        """창 위: 편집할 정거장 선택 · 이름 · 종류(상세 | 외곽만) · 추가 · 삭제"""
        f = ("Malgun Gothic", 9)
        bar = tk.Frame(self.root, bg="#E8EAF6", relief="groove", bd=1)
        bar.pack(fill="x", padx=10, pady=(8, 0))
        tk.Label(bar, text="정거장", font=("Malgun Gothic", 9, "bold"), bg="#E8EAF6").pack(side="left", padx=(6, 2), pady=4)
        self.station_combo = ttk.Combobox(bar, state="readonly", width=22, font=f)
        self.station_combo.pack(side="left", padx=2)
        self.station_combo.bind("<<ComboboxSelected>>", lambda e: self.switch_station(self.station_combo.current()))
        tk.Label(bar, text="이름", font=f, bg="#E8EAF6").pack(side="left", padx=(8, 2))
        self.station_name_var = tk.StringVar(value=MAIN_NAME)
        tk.Entry(bar, textvariable=self.station_name_var, width=14, font=f).pack(side="left")
        self.station_name_var.trace_add("write", lambda *a: self._on_station_renamed())
        tk.Label(bar, text="종류", font=f, bg="#E8EAF6").pack(side="left", padx=(8, 2))
        self.station_kind_combo = ttk.Combobox(bar, state="readonly", width=7, font=f, values=list(KIND_LABELS.values()))
        self.station_kind_combo.pack(side="left")
        self.station_kind_combo.bind("<<ComboboxSelected>>", lambda e: self.set_station_kind(LABEL_KIND[self.station_kind_combo.get()]))
        self.station_del_btn = tk.Button(bar, text="삭제", font=f, command=self.on_delete_station)
        self.station_del_btn.pack(side="right", padx=4, pady=3)
        self.station_down_btn = tk.Button(bar, text="▼", font=f, width=2, command=lambda: self.move_station(1))
        self.station_down_btn.pack(side="right", padx=1, pady=3)
        self.station_up_btn = tk.Button(bar, text="▲", font=f, width=2, command=lambda: self.move_station(-1))
        self.station_up_btn.pack(side="right", padx=1, pady=3)
        tk.Button(bar, text="+ 기존 정거장", font=f, command=self.add_station).pack(side="right", padx=2, pady=3)
        self._refresh_station_bar()

    def _refresh_station_bar(self):
        self.station_combo["values"] = [f"{i + 1}. {s.name} ({'신규' if i == 0 else KIND_LABELS[s.kind]})" for i, s in enumerate(self.slots)]
        self.station_combo.current(self.cur)
        sl = self.slots[self.cur]
        if self.station_name_var.get() != sl.name:
            self._renaming = True
            self.station_name_var.set(sl.name)
            self._renaming = False
        self.station_kind_combo.set(KIND_LABELS[sl.kind])
        self.station_kind_combo.configure(state="disabled" if self.cur == 0 else "readonly")
        self.station_del_btn.configure(state="disabled" if self.cur == 0 else "normal")
        self.station_up_btn.configure(state="normal" if self.cur > 1 else "disabled")
        self.station_down_btn.configure(state="normal" if 0 < self.cur < len(self.slots) - 1 else "disabled")
        if hasattr(self, "transfer_tab"):
            self.transfer_tab.render()                            # 환승통로 상대 정거장 목록
        if hasattr(self, "incline_tab"):
            self.incline_tab.render()                             # 경사갱 상대 정거장 목록
        if hasattr(self, "notebook"):
            box = sl.kind == "box"
            for i in range(len(self.notebook.tabs())):
                self.notebook.tab(i, state="disabled" if box and i not in BOX_TABS else "normal")
            if box and self.notebook.index("current") not in BOX_TABS:
                self.notebook.select(0)

    def _on_station_renamed(self):
        if getattr(self, "_renaming", False):
            return
        self.slots[self.cur].name = self.station_name_var.get().strip()
        vals = list(self.station_combo["values"])
        if vals:
            self._refresh_station_bar()

    def switch_station(self, j: int) -> list:
        """편집 정거장을 j 로 (지금 화면 입력은 그 정거장 상태로 보관, 출력 탭 옵션은 그대로). 경고 목록 반환"""
        if j == self.cur or not 0 <= j < len(self.slots):
            self._refresh_station_bar()
            return []
        live = self._collect_live()
        self.slots[self.cur].state = live
        st = dataclasses.replace(self.slots[j].state, print_draft=live.print_draft)
        self.cur = j
        warnings = self._apply_live(st)
        self._refresh_station_bar()
        if warnings:
            messagebox.showwarning("정거장 전환", "\n".join(warnings), parent=self.root)
        return warnings

    def add_station(self, kind: str = "full", name: str = None) -> int:
        """기존 노선 정거장 추가 (처음 화면 입력) 후 그 정거장으로 전환. 새 번호 반환"""
        used = {s.name for s in self.slots}
        k = len(self.slots)
        while name is None or name in used:
            name = f"기존 정거장 {k}"
            k += 1
        self.slots.append(StationSlot(name, kind, copy.deepcopy(self._blank_state)))
        self.switch_station(len(self.slots) - 1)
        return self.cur

    def set_station_kind(self, kind: str):
        if self.cur == 0:
            return
        self.slots[self.cur].kind = kind
        self._refresh_station_bar()

    def move_station(self, delta: int) -> bool:
        """편집 중인 붙은 정거장을 목록에서 위(-1)·아래(+1)로 — 목록 순서 = 시공 순서 (관통 절단: 앞 정거장이 뒤 정거장을 자름).
        신규 정거장(1번)은 움직이지 않음 (항상 마지막 시공)"""
        j = self.cur + delta
        if self.cur == 0 or not 1 <= j < len(self.slots):
            return False
        self.slots[self.cur], self.slots[j] = self.slots[j], self.slots[self.cur]
        self.cur = j
        self._refresh_station_bar()
        return True

    def on_delete_station(self, ask: bool = True) -> bool:
        if self.cur == 0:
            return False
        name = self.slots[self.cur].name
        if ask and not messagebox.askyesno("정거장 삭제", f"정거장 '{name}' 와(과) 그 입력을 모두 지울까요?", parent=self.root):
            return False
        del self.slots[self.cur]
        self.cur = 0
        st = dataclasses.replace(self.slots[0].state, print_draft=self.print_tab.draft)
        self._apply_live(st)
        self._refresh_station_bar()
        return True

    def build_config(self, preview: bool = False):
        """모든 정거장 → 설정. 성과물 = 신규 정거장 기준, 미리보기 = 지금 편집 중인 상세 정거장 기준 (위치 선택 좌표가 그 정거장 기준)"""
        if len(self.slots) == 1:
            return TkAdapter.collect_entries(self.entries, name=self.slots[0].name)
        root = self.cur if preview and self.slots[self.cur].kind == "full" else 0
        return build_config(self.slots, root, self.cur, self.entries)

    def _on_tab_changed(self, event=None):
        """1번 탭에서 바꾼 값(내공 길이, 층수, 시작 측점, 층 높이)을 기둥·오프닝·계단·에스컬레이터·통로 탭에 반영"""
        if hasattr(self, 'column_tab'):
            self.column_tab.refresh_counts()
        if hasattr(self, 'room_tab'):
            self.room_tab.update_floor_ui()
            self.room_tab.refresh_info()
        if hasattr(self, 'opening_tab'):
            self.opening_tab.update_floor_ui()
            self.opening_tab.refresh_ranges()
        if hasattr(self, 'stair_tab'):
            self.stair_tab.update_floor_ui()
            self.stair_tab.refresh_info()
        if hasattr(self, 'escalator_tab'):
            self.escalator_tab.update_floor_ui()
            self.escalator_tab.refresh_info()
        if hasattr(self, 'elevator_tab'):
            self.elevator_tab.update_floor_ui()
            self.elevator_tab.refresh_info()
        if hasattr(self, 'passage_tab'):
            self.passage_tab.update_floor_ui()
            self.passage_tab.refresh_info()
        if hasattr(self, 'vent_tab'):
            self.vent_tab.update_floor_ui()
            self.vent_tab.refresh_info()
        if hasattr(self, 'tactile_tab'):
            self.tactile_tab.update_floor_ui()
        if hasattr(self, 'prop_tab'):
            self.prop_tab.update_floor_ui()
            self.prop_tab.refresh_info()
        if hasattr(self, 'annex_tab'):
            self.annex_tab.update_floor_ui()
        if hasattr(self, 'link_tab'):
            self.link_tab.update_floor_ui()
        if hasattr(self, 'transfer_tab'):
            self.transfer_tab.update_floor_ui()
        if hasattr(self, 'incline_tab'):
            self.incline_tab.update_floor_ui()
        if hasattr(self, 'print_tab'):
            self.print_tab.update_floor_ui()
            self.print_tab.refresh_info()

    def _on_floors_changed(self, event=None):
        """🌟 층수가 변경될 때 메인 앱을 통해 ColumnTab의 UI 갱신을 트리거"""
        if hasattr(self, 'station_tab'):
            self.station_tab.update_floor_heights()
        if hasattr(self, 'column_tab'):
            self.column_tab.update_column_floor_ui()
        if hasattr(self, 'room_tab'):
            self.room_tab.update_floor_ui()
        if hasattr(self, 'opening_tab'):
            self.opening_tab.update_floor_ui()
        if hasattr(self, 'stair_tab'):
            self.stair_tab.update_floor_ui()
        if hasattr(self, 'escalator_tab'):
            self.escalator_tab.update_floor_ui()
        if hasattr(self, 'elevator_tab'):
            self.elevator_tab.update_floor_ui()
        if hasattr(self, 'passage_tab'):
            self.passage_tab.update_floor_ui()
        if hasattr(self, 'vent_tab'):
            self.vent_tab.update_floor_ui()
        if hasattr(self, 'tactile_tab'):
            self.tactile_tab.update_floor_ui()
        if hasattr(self, 'prop_tab'):
            self.prop_tab.update_floor_ui()
        if hasattr(self, 'annex_tab'):
            self.annex_tab.update_floor_ui()
        if hasattr(self, 'link_tab'):
            self.link_tab.update_floor_ui()
        if hasattr(self, 'transfer_tab'):
            self.transfer_tab.update_floor_ui()
        if hasattr(self, 'incline_tab'):
            self.incline_tab.update_floor_ui()
        if hasattr(self, 'print_tab'):
            self.print_tab.update_floor_ui()

    def on_generate(self):
        try:
            cfg = self.build_config()
            opt = TkAdapter.collect_output(self.entries, cfg)       # 폴더를 고르기 전에 출력 옵션도 검사
            out_dir = filedialog.askdirectory(title="성과물 저장 폴더 선택")
            if not out_dir:
                return
            notes = []
            paths = BIMEngine.build(cfg, out_dir, opt, notes)
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror('에러', f"{type(e).__name__}: {e}")
            return
        messagebox.showinfo('완료', "생성된 파일:\n" + "\n".join(paths) + ("\n\n" + "\n".join(notes) if notes else ""))


    def on_preview(self):
        """미리보기 창을 열거나(이미 열려 있으면 앞으로) 현재 입력으로 갱신"""
        fresh = self.preview is None or not self.preview.alive
        pv = self._ensure_preview()
        if not fresh:
            pv.lift()
        pv.refresh()

    def _ensure_preview(self):
        if self.preview is None or not self.preview.alive:
            tabs = {"passage": self.passage_tab, "vent": self.vent_tab, "tactile": self.tactile_tab, "transfer": self.transfer_tab,
                    "incline": self.incline_tab}
            self.preview = PreviewWindow(self.root, lambda: self.build_config(preview=True),
                                         print_draft=self.entries.get("print_draft"), entries=self.entries,
                                         on_path_edit=lambda kind: tabs[kind].render())
        return self.preview

    def annex_frame(self, name: str):
        """미리보기 모델의 부속 박스 좌표 변환 (정거장 s, t) → (박스 s, t), 없으면 None"""
        eng = getattr(self.preview, "engine", None) if self.preview is not None else None
        a = next((x for x in (eng.cfg.annex_layouts() if eng is not None else []) if x.name == name), None)
        if a is None:
            return None
        import math
        cfg, (ox, oy), h = eng.cfg, a.place.origin, a.place.heading
        c, s = math.cos(h), math.sin(h)

        def conv(p):
            x, y = cfg.to_world(*p)
            return (x - ox) * c + (y - oy) * s, -(x - ox) * s + (y - oy) * c
        return conv

    def request_pick(self, request) -> bool:
        """입력 탭의 [선택]: 미리보기 창을 열고 평면에서 위치를 고름 (끝나면 request.on_done 이 입력칸을 채움)"""
        return self._ensure_preview().start_pick(request)

    # ================================================================== 프로젝트 파일
    def _build_menu(self):
        bar = tk.Menu(self.root)
        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="새 프로젝트", accelerator="Ctrl+N", command=self.on_new)
        m.add_command(label="열기…", accelerator="Ctrl+O", command=self.on_open)
        self.recent_menu = tk.Menu(m, tearoff=0)
        m.add_cascade(label="최근 프로젝트", menu=self.recent_menu)
        m.add_separator()
        m.add_command(label="저장", accelerator="Ctrl+S", command=self.on_save)
        m.add_command(label="다른 이름으로 저장…", accelerator="Ctrl+Shift+S", command=self.on_save_as)
        m.add_separator()
        m.add_command(label="종료", command=self.on_exit)
        bar.add_cascade(label="파일", menu=m)
        v = tk.Menu(bar, tearoff=0)
        v.add_command(label="미리보기 / 갱신", accelerator="F5", command=self.on_preview)
        bar.add_cascade(label="보기", menu=v)
        self.root.config(menu=bar)
        self.file_menu = m
        # Ctrl+Shift+S 는 Shift 때문에 keysym 이 대문자 S 로 옴
        for seq, fn in (("<Control-n>", self.on_new), ("<Control-o>", self.on_open), ("<Control-s>", self.on_save),
                        ("<Control-S>", self.on_save_as), ("<F5>", self.on_preview)):
            self.root.bind_all(seq, lambda e, f=fn: self._shortcut(f))
        self._refresh_recent_menu()

    @staticmethod
    def _shortcut(fn):
        fn()
        return "break"

    def _refresh_recent_menu(self):
        self.recent_menu.delete(0, "end")
        if not self.recent.items:
            self.recent_menu.add_command(label="(없음)", state="disabled")
        for k, path in enumerate(self.recent.items, start=1):
            self.recent_menu.add_command(label=f"{k}. {os.path.basename(path)}  —  {os.path.dirname(path)}",
                                         command=lambda p=path: self.on_open(p))

    # ------------------------------------------------------------------ 화면 ↔ 상태
    def collect_state(self) -> ProjectState:
        """프로젝트 전체 입력: 신규 정거장 상태 + 붙은 정거장 상태들 (편집 중인 정거장은 지금 화면)"""
        live = self._collect_live()
        states = [live if i == self.cur else s.state for i, s in enumerate(self.slots)]
        return dataclasses.replace(states[0], print_draft=live.print_draft, station_name=self.slots[0].name,
                                   stations=[LinkedStationDraft(s.name, s.kind, states[i]) for i, s in enumerate(self.slots) if i > 0])

    def _collect_live(self) -> ProjectState:
        """지금 화면 입력 (편집 중인 정거장 하나: 입력칸 텍스트 + 탭별 초안 + 포함된 선형)"""
        st = ProjectState()
        st.fields = {k: e.get() for k, e in self.entries.items() if isinstance(e, tk.Entry)}
        st.platform_type = int(self.entries["platform_type"].get())
        st.sync_all = bool(self.entries["sync_all"].get())
        st.column_floors = copy.deepcopy(self.column_tab.drafts.floors)      # 화면이 초안을 계속 고치므로 복사본
        for name in LIST_DRAFTS:
            setattr(st, name, copy.deepcopy(self.entries[name].items))
        st.print_draft = copy.deepcopy(self.print_tab.draft)
        st.room_settings = copy.deepcopy(self.room_tab.drafts.settings)
        st.finish_enabled = bool(self.finish_tab.drafts.enabled)
        st.finish_drafts = copy.deepcopy(self.finish_tab.drafts.items)
        st.stair_finish_draft = copy.deepcopy(self.finish_tab.drafts.stair)
        st.railing_draft = copy.deepcopy(self.stair_tab.railing)
        st.enclosure_draft = copy.deepcopy(self.stair_tab.enclosure)
        st.smoke_draft = copy.deepcopy(self.stair_tab.smoke)
        st.girder_settings = copy.deepcopy(self.opening_tab.girders.settings)
        st.tactile_settings = copy.deepcopy(self.tactile_tab.drafts.settings)
        st.train_draft = copy.deepcopy(self.platform_tab.train_draft)
        st.psd_draft = copy.deepcopy(self.platform_tab.psd_draft)
        st.sign_draft = copy.deepcopy(self.sign_tab.draft)
        st.prop_model_limit = self.prop_tab.models.limit
        source = self.station_tab.source
        st.alignment = source.embedded if source.alignment is not None else None
        return st

    @staticmethod
    def _set_entry(e: tk.Entry, text: str):
        state = e.cget("state")
        e.configure(state="normal")              # 비활성 칸(선형 파일 사용 중 BP/EP, 1개 층의 중간 슬래브)도 채움
        e.delete(0, "end")
        e.configure(state="normal")              # 지우는 순간 변수 추적이 다시 비활성으로 바꿀 수 있음 (1개 층의 중간 슬래브)
        e.insert(0, text)
        e.configure(state=state)

    def apply_state(self, st: ProjectState) -> list:
        """프로젝트 상태 복원 (신규 정거장을 화면에, 붙은 정거장은 목록에). 경고 목록 반환"""
        self.slots = [StationSlot(st.station_name or MAIN_NAME, "full", None)]
        self.slots += [StationSlot(s.name, s.kind, copy.deepcopy(s.state) if s.state is not None else copy.deepcopy(self._blank_state))
                       for s in st.stations]
        self.cur = 0
        warnings = self._apply_live(dataclasses.replace(st, stations=[]))
        self._refresh_station_bar()
        return warnings

    def _apply_live(self, st: ProjectState) -> list:
        """정거장 하나의 상태를 화면에 복원. 경고 목록 반환 (포함된 선형을 읽지 못하면 BP/EP 직선으로 열고 경고)"""
        warnings = list(st.warnings)
        self.station_tab.reset_alignment()
        for k, v in st.fields.items():
            if not k.startswith(FLOOR_KEYS) and isinstance(self.entries.get(k), tk.Entry):
                self._set_entry(self.entries[k], v)
        if "section" not in st.fields and isinstance(self.entries.get("section"), tk.Entry):
            self._set_entry(self.entries["section"], "개착 박스")   # 옛 파일 = 개착 박스
        for k in ("shaft_inner_d", "shaft_center_s", "shaft_center_t"):
            if k not in st.fields and isinstance(self.entries.get(k), tk.Entry):
                self._set_entry(self.entries[k], "")          # 옛 파일 = 내공 폭이 원 내경
        self._on_floors_changed()                # 층수에 맞게 층별 입력칸·탭을 다시 구성
        for k in [k for k in self.entries if k.startswith(("trim_s_", "trim_e_", "clear_w_", "slab_t_"))]:
            self._set_entry(self.entries[k], "")          # 옛 파일에는 줄임·층별 내공 폭이 없음 (= 0, W)
        for k, v in st.fields.items():
            if k.startswith(FLOOR_KEYS) and isinstance(self.entries.get(k), tk.Entry):
                self._set_entry(self.entries[k], v)
        self.station_tab.refresh_heights()
        if st.platform_type is not None:
            self.entries["platform_type"].set(st.platform_type)
        self.entries["sync_all"].set(st.sync_all)
        floors = self.column_tab.drafts.floors
        floors.clear()
        floors.update(copy.deepcopy(st.column_floors))                      # 상태(예: 새 프로젝트 기본값)는 그대로 두고 복사본을 편집
        for name in LIST_DRAFTS:
            self.entries[name].items[:] = copy.deepcopy(getattr(st, name))
        self.stair_tab.update_floor_ui()                        # 지붕 위 출입구가 있고 없음에 따라 '중층' 선택이 달라짐
        self.escalator_tab.update_floor_ui()
        td = self.platform_tab.train_draft                      # 초안 객체는 그대로 두고 내용만 교체 (entries 가 참조)
        td.__dict__.update(copy.deepcopy(st.train_draft).__dict__)
        self.platform_tab.render_train()
        self.platform_tab.psd_draft.__dict__.update(copy.deepcopy(st.psd_draft).__dict__)
        self.platform_tab.render_psd()
        self.sign_tab.draft.__dict__.update(copy.deepcopy(st.sign_draft).__dict__)
        self.prop_tab.limit_var.set(st.prop_model_limit)          # 모델 목록은 LIST_DRAFTS
        self.prop_tab.render_models()
        self.tactile_tab.drafts.settings = copy.deepcopy(st.tactile_settings)     # 경로 목록은 LIST_DRAFTS, 탭 render 전에
        self.opening_tab.girders.settings = copy.deepcopy(st.girder_settings)     # 거더 목록은 LIST_DRAFTS
        self.station_tab.render_widenings()
        for name in DRAFT_TABS:
            tab = getattr(self, name)
            n = getattr(tab, "stop_count", 0) or getattr(tab, "floor_count", 0)     # 수직구 설비는 '위 정거장' 까지
            if n and hasattr(tab.drafts, "ensure_floors"):
                tab.drafts.ensure_floors(n)
            tab.render()
        self.room_tab.drafts.settings = copy.deepcopy(st.room_settings)
        self.finish_tab.drafts.enabled = bool(st.finish_enabled)
        self.finish_tab.drafts.items[:] = copy.deepcopy(st.finish_drafts)
        self.finish_tab.drafts.stair = copy.deepcopy(st.stair_finish_draft)
        self.stair_tab.railing.__dict__.update(copy.deepcopy(st.railing_draft).__dict__)   # 내용만 교체 (entries 가 참조)
        self.stair_tab.enclosure.__dict__.update(copy.deepcopy(st.enclosure_draft).__dict__)
        self.stair_tab.smoke.__dict__.update(copy.deepcopy(st.smoke_draft).__dict__)
        self.stair_tab.render()
        self.finish_tab.render()
        self.room_tab.render()
        pd = self.print_tab.draft                               # 초안 객체는 그대로 두고 내용만 교체 (entries 가 참조)
        pd.__dict__.update(copy.deepcopy(st.print_draft).__dict__)
        pd.ensure_floors(self.print_tab._read_floor_count() or 1, 0)
        self.print_tab.render()
        self.sign_tab.render()
        if st.alignment is not None:
            try:
                a = st.alignment.load()
            except ValueError as e:
                warnings.append(f"포함된 선형 파일({st.alignment.main})을 읽지 못해 BP/EP 직선으로 열었습니다: {e}")
            else:
                self.station_tab.set_alignment(a, st.alignment.source_path or st.alignment.main, st.alignment,
                                               note="\n(프로젝트에 포함된 선형)")
        self._on_tab_changed()
        self.root.update_idletasks()
        return warnings

    # ------------------------------------------------------------------ 변경 여부 · 제목
    def is_dirty(self) -> bool:
        return self.collect_state().key() != self._saved_key

    def refresh_title(self):
        name = os.path.basename(self.project_path) if self.project_path else "새 프로젝트"
        title = f"{name}{' *' if self.is_dirty() else ''} — {APP_TITLE}"
        if self.root.title() != title:
            self.root.title(title)

    def _watch(self):
        try:
            self.refresh_title()
        except (tk.TclError, ValueError, KeyError):
            pass
        self._watch_job = self.root.after(700, self._watch)

    def _mark_saved(self, path):
        self.project_path = path
        self._saved_key = self.collect_state().key()
        self.recent.add(path)
        self._refresh_recent_menu()
        self.refresh_title()

    # ------------------------------------------------------------------ 메뉴 동작
    def ask_save_changes(self):
        """저장하지 않은 변경이 있을 때 물음: True(저장) / False(저장 안 함) / None(취소)"""
        name = os.path.basename(self.project_path) if self.project_path else "새 프로젝트"
        return messagebox.askyesnocancel("저장 확인", f"'{name}' 의 변경 사항을 저장할까요?", parent=self.root)

    def ask_open_path(self):
        return filedialog.askopenfilename(title="프로젝트 열기", filetypes=FILETYPES, parent=self.root)

    def ask_save_path(self):
        init = os.path.basename(self.project_path) if self.project_path else "정거장" + SUFFIX
        return filedialog.asksaveasfilename(title="프로젝트 저장", defaultextension=SUFFIX, filetypes=FILETYPES,
                                            initialfile=init, parent=self.root)

    def confirm_discard(self) -> bool:
        """계속 진행해도 되면 True (변경 없음 / 저장함 / 저장 안 함 선택)"""
        if not self.is_dirty():
            return True
        ans = self.ask_save_changes()
        if ans is None:
            return False
        return self.on_save() if ans else True

    def on_new(self):
        if not self.confirm_discard():
            return False
        self.apply_state(self._default_state)
        self.project_path = None
        self._saved_key = self.collect_state().key()
        self.refresh_title()
        return True

    def on_open(self, path=None):
        if not self.confirm_discard():
            return False
        path = path or self.ask_open_path()
        if not path:
            return False
        try:
            st = open_project(path)              # 화면을 바꾸기 전에 모두 읽고 검사
        except ValueError as e:
            messagebox.showerror("프로젝트 열기 오류", f"{path}\n{e}", parent=self.root)
            if not os.path.exists(path):
                self.recent.remove(path)
                self._refresh_recent_menu()
            return False
        warnings = self.apply_state(st)
        self._mark_saved(path)
        if warnings:
            messagebox.showwarning("프로젝트 열기", "\n".join(warnings), parent=self.root)
        return True

    def on_save(self):
        if not self.project_path:
            return self.on_save_as()
        return self._save_to(self.project_path)

    def on_save_as(self):
        path = self.ask_save_path()
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += SUFFIX
        return self._save_to(path)

    def _save_to(self, path) -> bool:
        try:
            save_project(path, self.collect_state())
        except OSError as e:
            messagebox.showerror("프로젝트 저장 오류", f"{path}\n{e.strerror or e}", parent=self.root)
            return False
        self._mark_saved(path)
        return True

    def on_exit(self):
        if not self.confirm_discard():
            return False
        if self._watch_job is not None:
            self.root.after_cancel(self._watch_job)
            self._watch_job = None
        self.root.destroy()
        return True
