"""열별 기둥 입력 UI 테스트 (tkinter + 디스플레이 필요. Linux CI 에서는 xvfb-run -a pytest 로 실행, 없으면 건너뜀)"""
import copy, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ifcopenshell
import pytest

tk = pytest.importorskip("tkinter")

from columns.column_shape_type import ColumnShapeType as T
from engine.bim_engine import BIMEngine
from gui.column_draft import CIRCLE, RECT, estimate_count
from gui.gui_app import StationBIMApp
from gui.tk_adapter import TkAdapter


@pytest.fixture
def app(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    a = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)   # 사용자 최근 목록을 건드리지 않음
    root.update()
    yield a
    root.destroy()


def set_entry(app, key, text):
    e = app.entries[key]
    e.delete(0, "end"); e.insert(0, text)


def set_heights(app, *values):
    """층별 높이 입력칸(최하층부터)에 값을 넣음. 층수를 바꾼 뒤에 호출해야 입력칸이 맞게 만들어져 있음"""
    for n, v in enumerate(values, start=1):
        set_entry(app, f"floor_height_{n}", str(v))


def set_floors(app, n):
    set_entry(app, "floors", str(n))
    app._on_floors_changed()
    app.root.update()


def test_initial_state_has_one_default_row_per_floor(app):
    ct = app.column_tab
    n = int(app.entries["floors"].get())
    assert ct.floor_count == n and all(len(f.rows) == 1 for f in ct.drafts.floors.values())
    cfg = TkAdapter.collect_entries(app.entries)             # 기본값 그대로 변환 가능
    assert cfg.column.target_floors == list(range(1, n + 1))


def test_floor_change_keeps_existing_input_and_ignores_partial_typing(app):
    ct = app.column_tab
    set_floors(app, 2)
    ct._vars[(1, 0, "interval")].set("7.5")
    set_floors(app, 3)
    assert ct.floor_count == 3 and ct.drafts.floors[1].rows[0].interval == "7.5"
    assert ct._vars[(1, 0, "interval")].get() == "7.5"        # 다시 그려도 입력값 유지
    set_entry(app, "floors", ""); app._on_floors_changed()    # 입력 도중 빈칸 → 상태 유지
    assert ct.floor_count == 3
    set_floors(app, 1)
    assert list(ct.drafts.floors) == [1] and len(ct._vars) == 5


def test_editing_entries_updates_draft_and_count_label(app):
    ct = app.column_tab; set_floors(app, 2)
    ct._vars[(1, 0, "t_offset")].set("2.5")
    ct._vars[(1, 0, "interval")].set("20")
    row = ct.drafts.floors[1].rows[0]
    assert (row.t_offset, row.interval) == ("2.5", "20")
    expected = estimate_count(row, float(app.entries["length"].get()))     # 내공 시점에서 재므로 외벽 두께와 무관
    assert ct._count_vars[0][0].get() == f"→ 약 {expected}개"
    ct._vars[(1, 0, "interval")].set("abc")
    assert "확인" in ct._count_vars[0][0].get()


def test_row_and_pattern_buttons(app):
    ct = app.column_tab; set_floors(app, 2)
    ct.add_row(1); ct.add_row(1)
    assert len(ct.drafts.floors[1].rows) == 3
    ct.remove_row(1, 1)
    assert len(ct.drafts.floors[1].rows) == 2
    ct.add_pattern(2, 0)
    assert len(ct.drafts.floors[2].rows[0].patterns) == 2
    ct.set_shape(2, 0, 1, CIRCLE)
    assert ct.drafts.floors[2].rows[0].patterns[1].shape == CIRCLE
    assert (2, 0, 1, "diameter") in ct._vars and (2, 0, 1, "width") not in ct._vars   # 형태에 맞는 입력칸만 표시
    ct.remove_pattern(2, 0, 0)
    assert len(ct.drafts.floors[2].rows[0].patterns) == 1
    for r in range(len(ct.drafts.floors[1].rows)):             # 모든 열 삭제 → 기둥 없음
        ct.remove_row(1, 0)
    assert TkAdapter.collect_entries(app.entries).column.target_floors == [2]


def test_buttons_are_really_clickable(app):
    """위젯의 버튼을 직접 invoke 해서 콜백 연결을 확인"""
    ct = app.column_tab; set_floors(app, 1)

    def find(widget, text):
        for w in widget.winfo_children():
            if isinstance(w, tk.Button) and w.cget("text") == text:
                return w
            r = find(w, text)
            if r:
                return r
    find(ct.body, "+ 열 추가").invoke(); app.root.update()
    assert len(ct.drafts.floors[1].rows) == 2
    find(ct.body, "+ 패턴 추가").invoke(); app.root.update()
    assert len(ct.drafts.floors[1].rows[0].patterns) == 2
    find(ct.body, "열 삭제").invoke(); app.root.update()
    assert len(ct.drafts.floors[1].rows) == 1


def test_user_example_end_to_end_from_ui_to_ifc(app, tmp_path):
    ct = app.column_tab
    set_floors(app, 3)
    set_heights(app, 6, 6, 6); set_entry(app, "mid_t", "0.4"); set_entry(app, "roof_t", "0.4"); set_entry(app, "floor_t", "1.2")
    d = ct.drafts.floors
    ct._vars[(1, 0, 0, "width")].set("0.4"); ct._vars[(1, 0, 0, "depth")].set("1.0")      # B3F 사각 0.4x1.0, 1열
    ct.add_row(2)
    ct.set_shape(2, 0, 0, CIRCLE); ct.set_shape(2, 1, 0, CIRCLE)                          # B2F 원기둥 φ1.0, 2열
    ct._vars[(2, 0, "t_offset")].set("-3.0"); ct._vars[(2, 1, "t_offset")].set("3.0")
    ct.set_shape(3, 0, 0, CIRCLE); ct.add_pattern(3, 0); ct.set_shape(3, 0, 1, RECT)      # B1F 원+사각 혼합, 1열
    ct._vars[(3, 0, "interval")].set("8.0")

    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.column.floors[2].rows[1].pattern[0].radius == pytest.approx(0.5)
    kinds = [s.shape_type for s in cfg.column.floors[3].rows[0].pattern]
    assert kinds == [T.CIRCLE, T.RECTANGLE]

    paths = BIMEngine.build(cfg, tmp_path)                    # 파일 선택창 없이 엔진만 실행
    f = ifcopenshell.open(paths[-1])
    per = {}
    for rel in f.by_type("IfcRelContainedInSpatialStructure"):
        n = len([e for e in rel.RelatedElements if e.is_a("IfcColumn")])
        per[rel.RelatingStructure.Name] = per.get(rel.RelatingStructure.Name, 0) + n
    assert per == {"B3F": 20, "B2F": 40, "B1F": 25}


def test_bad_input_reports_floor_and_row(app):
    ct = app.column_tab; set_floors(app, 2)
    ct._vars[(2, 0, "interval")].set("-5")
    with pytest.raises(ValueError, match="B1F 1열"):
        TkAdapter.collect_entries(app.entries)


def test_gui_initial_values_come_from_dataclass_defaults(app):
    from config.alignment_config import AlignmentConfig
    from config.station_config import StationParameters
    from platforms.platform_params import PlatformParameters
    for obj, keys in ((StationParameters(), ("length", "width", "start_station", "offset", "floors",
                                              "floor_t", "mid_t", "roof_t")),
                      (AlignmentConfig(), ("bp_x", "bp_y", "bp_z", "ep_x", "ep_y", "ep_z", "bp_station")),
                      (PlatformParameters(), ("track_spacing", "plat_offset", "plat_thick", "plat_height", "support_t"))):
        for k in keys:
            assert app.entries[k].get() == str(getattr(obj, k)), k


class _Recorder:
    """messagebox / filedialog 대체: 호출 내용을 기록"""
    def __init__(self, directory=""):
        self.calls, self.directory = [], directory

    def showerror(self, title, msg): self.calls.append(("error", msg))
    def showinfo(self, title, msg): self.calls.append(("info", msg))
    def askdirectory(self, **kw): return self.directory


def test_generate_button_shows_error_for_bad_input(app, monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr("gui.gui_app.messagebox", rec)
    monkeypatch.setattr("gui.gui_app.filedialog", rec)
    set_entry(app, "length", "abc")
    app.on_generate()
    assert rec.calls and rec.calls[0][0] == "error" and "정거장 내공 길이" in rec.calls[0][1]


def test_generate_button_reports_engine_errors_with_location(app, monkeypatch, tmp_path):
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr("gui.gui_app.messagebox", rec)
    monkeypatch.setattr("gui.gui_app.filedialog", rec)
    app.column_tab.add_row(1)
    app.column_tab._vars[(1, 1, "t_offset")].set("0.2")         # 같은 층 두 열이 겹침
    app.on_generate()
    kind, msg = rec.calls[0]
    assert kind == "error" and "겹칩니다" in msg and "B2F" in msg
    assert list(tmp_path.iterdir()) == []                       # 실패 시 반쯤 만든 파일을 남기지 않음


def test_generate_button_success_writes_all_files(app, monkeypatch, tmp_path):
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr("gui.gui_app.messagebox", rec)
    monkeypatch.setattr("gui.gui_app.filedialog", rec)
    app.on_generate()
    kind, msg = rec.calls[0]
    assert kind == "info" and len(msg.strip().splitlines()) == 6        # 제목 줄 + 파일 5개
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".dxf"] * 4 + [".ifc"]


def test_generate_cancelled_dialog_does_nothing(app, monkeypatch, tmp_path):
    rec = _Recorder("")                                          # 폴더 선택 취소
    monkeypatch.setattr("gui.gui_app.messagebox", rec)
    monkeypatch.setattr("gui.gui_app.filedialog", rec)
    app.on_generate()
    assert rec.calls == []


# ---------------- 곡선 선형 파일 불러오기 ----------------
import shutil

from config.alignment_config import AlignmentConfig
from config.curved_alignment import CurvedAlignment

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "samples", "curve_alignment.json")
SAMPLE_EL = os.path.join(ROOT, "samples", "curve_alignment_elements.json")


class _Dialogs:
    def __init__(self, open_path="", directory=""):
        self.calls, self.open_path, self.directory = [], open_path, directory

    def showerror(self, title, msg): self.calls.append(("error", title, msg))
    def showinfo(self, title, msg): self.calls.append(("info", title, msg))
    def askopenfilename(self, **kw): return self.open_path
    def askdirectory(self, **kw): return self.directory


def patch_dialogs(monkeypatch, **kw):
    d = _Dialogs(**kw)
    for mod in ("gui.station_tab", "gui.gui_app"):
        monkeypatch.setattr(f"{mod}.messagebox", d)
    monkeypatch.setattr("gui.station_tab.filedialog", d)
    monkeypatch.setattr("gui.gui_app.filedialog", d)
    return d


def test_loading_curve_file_replaces_bp_ep_inputs(app, monkeypatch):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE)
    tab = app.station_tab
    tab.load_alignment_file()
    assert isinstance(app.entries["alignment_source"].alignment, CurvedAlignment)
    assert all(str(app.entries[k].cget("state")) == "disabled" for k in ("bp_x", "bp_y", "bp_z", "ep_x", "ep_y", "ep_z", "bp_station"))
    assert str(tab.reset_btn.cget("state")) == "normal" and "곡선" in tab.align_status.get() and "curve_alignment.json" in tab.align_status.get()
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.align is app.entries["alignment_source"].alignment and not cfg.align.is_straight
    assert d.calls == []                                           # 정상 파일은 오류창 없음


def test_loading_adjusts_start_station_when_outside_alignment(app, monkeypatch):
    patch_dialogs(monkeypatch, open_path=SAMPLE_EL)               # 선형 STA 1000 ~ 1820, 기본 시작 측점 0.0 은 범위 밖
    app.station_tab.load_alignment_file()
    assert float(app.entries["start_station"].get()) == 1000.0
    assert "시작 측점을 선형 시작" in app.station_tab.align_status.get()
    TkAdapter.collect_entries(app.entries)                         # 이제 검증 통과


def test_reset_returns_to_bp_ep_line(app, monkeypatch):
    patch_dialogs(monkeypatch, open_path=SAMPLE)
    app.station_tab.load_alignment_file()
    app.station_tab.reset_alignment()
    assert app.entries["alignment_source"].alignment is None
    assert str(app.entries["bp_x"].cget("state")) == "normal" and str(app.station_tab.reset_btn.cget("state")) == "disabled"
    assert isinstance(TkAdapter.collect_entries(app.entries).align, AlignmentConfig)


def test_bad_alignment_file_shows_error_and_keeps_state(app, monkeypatch, tmp_path):
    bad = tmp_path / "bad.json"; bad.write_text('{"type": "heading", "bp_x": 1}', encoding="utf-8")
    d = patch_dialogs(monkeypatch, open_path=str(bad))
    app.station_tab.load_alignment_file()
    assert d.calls and d.calls[0][0] == "error" and "bad.json" in d.calls[0][2] and "필요한 항목이 없습니다" in d.calls[0][2]
    assert app.entries["alignment_source"].alignment is None and str(app.entries["bp_x"].cget("state")) == "normal"


def test_cancelled_file_dialog_changes_nothing(app, monkeypatch):
    d = patch_dialogs(monkeypatch, open_path="")
    app.station_tab.load_alignment_file()
    assert d.calls == [] and app.entries["alignment_source"].alignment is None


def test_station_outside_loaded_alignment_is_reported(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE, directory=str(tmp_path))
    app.station_tab.load_alignment_file()
    set_entry(app, "start_station", "900")                          # 정거장 끝 1100 > 선형 끝 1000
    app.on_generate()
    kind, _, msg = d.calls[-1]
    assert kind == "error" and "선형 범위" in msg and list(tmp_path.iterdir()) == []


def test_generate_with_curve_file_writes_curved_outputs(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE, directory=str(tmp_path))
    app.station_tab.load_alignment_file()
    set_entry(app, "start_station", "330")                          # 직선 → 완화곡선 → 원곡선을 지나는 구간
    set_floors(app, 3)
    set_heights(app, 6, 6, 6)
    app.on_generate()
    kind, _, msg = d.calls[-1]
    assert kind == "info", msg
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".dxf"] * 4 + [".ifc"]
    import ezdxf
    plan = ezdxf.readfile(str(next(p for p in tmp_path.iterdir() if "평면도" in p.name)))
    assert any("[WCS]" in t.dxf.text for t in plan.modelspace().query("TEXT"))
    f = ifcopenshell.open(str(next(p for p in tmp_path.iterdir() if p.suffix == ".ifc")))
    assert {e.Representation.Representations[0].RepresentationType for e in f.by_type("IfcWall")} == {"Tessellation"}


def test_all_entries_fit_inside_the_window(app):
    """창 너비(480px)를 넘어 입력칸이 잘리는 일이 없어야 함 (BP Z / EP Z 가 가려졌던 문제)"""
    app.root.update()
    right_edge = app.root.winfo_rootx() + app.root.winfo_width()
    for k in ("bp_x", "bp_y", "bp_z", "ep_x", "ep_y", "ep_z", "bp_station", "length", "start_station"):
        e = app.entries[k]
        assert e.winfo_rootx() + e.winfo_width() <= right_edge, k


# ---------------- 좌표 목록(txt) 선형 불러오기 ----------------
from config.alignment_text import XYZOptions
from config.sampled_alignment import SampledAlignment
from gui.xyz_options_dialog import XYZOptionsDialog

SAMPLE_TXT = os.path.join(ROOT, "samples", "alignment_xyz_example.txt")


def test_txt_alignment_goes_through_options_dialog(app, monkeypatch):
    patch_dialogs(monkeypatch, open_path=SAMPLE_TXT)
    asked = []
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: asked.append(p) or XYZOptions(start_station=300.0))
    app.station_tab.load_alignment_file()
    a = app.entries["alignment_source"].alignment
    assert asked == [SAMPLE_TXT] and isinstance(a, SampledAlignment) and a.start_station == 300.0
    assert "좌표 목록 501점" in app.station_tab.align_status.get()
    assert str(app.entries["bp_x"].cget("state")) == "disabled"
    assert float(app.entries["start_station"].get()) == 300.0       # 기본 0 은 선형(300~) 밖이라 자동으로 맞춤


def test_json_alignment_does_not_open_the_options_dialog(app, monkeypatch):
    patch_dialogs(monkeypatch, open_path=SAMPLE)
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: pytest.fail("JSON 에는 열 순서를 묻지 않음"))
    app.station_tab.load_alignment_file()
    assert isinstance(app.entries["alignment_source"].alignment, CurvedAlignment)


def test_cancelling_the_options_dialog_loads_nothing(app, monkeypatch):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE_TXT)
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: None)
    app.station_tab.load_alignment_file()
    assert app.entries["alignment_source"].alignment is None and d.calls == []


def test_bad_txt_reports_file_and_line(app, monkeypatch, tmp_path):
    bad = tmp_path / "bad.txt"; bad.write_text("X,Y,Z\n1,2,3\n2,3,4\n3,abc,5\n", encoding="utf-8")
    d = patch_dialogs(monkeypatch, open_path=str(bad))
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: XYZOptions())
    app.station_tab.load_alignment_file()
    assert d.calls[0][0] == "error" and "bad.txt: 4번째 줄: 숫자로 읽을 수 없는 값이 있습니다" in d.calls[0][2]
    assert app.entries["alignment_source"].alignment is None


def test_loading_shows_warnings_in_status(app, monkeypatch, tmp_path):
    rows = [f"{300 + i * 25.0:.3f},{0:.3f},{100 + i * 0.05:.3f}" for i in range(12)]      # 25m 간격: 성김
    f = tmp_path / "sparse.csv"; f.write_text("X,Y,Z\n" + "\n".join(rows), encoding="utf-8")
    patch_dialogs(monkeypatch, open_path=str(f))
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: XYZOptions(start_station=300.0))
    app.station_tab.load_alignment_file()
    assert "⚠" in app.station_tab.align_status.get() and "25.0m" in app.station_tab.align_status.get()
    assert app.entries["alignment_source"].warnings


def test_generate_from_txt_alignment(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE_TXT, directory=str(tmp_path))
    monkeypatch.setattr(app.station_tab, "_ask_xyz_options", lambda p: XYZOptions(start_station=300.0))
    app.station_tab.load_alignment_file()
    set_entry(app, "start_station", "330")
    set_floors(app, 3); set_heights(app, 6, 6, 6)
    app.on_generate()
    assert d.calls[-1][0] == "info", d.calls[-1]
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".dxf"] * 4 + [".ifc"]


# --- 옵션 대화상자 자체 ---
def test_options_dialog_returns_selected_options(app):
    dlg = XYZOptionsDialog(app.root, SAMPLE_TXT, modal=False)
    app.root.update()
    labels = list(dlg.combo.cget("values"))
    assert labels[0].startswith("자동") and any("PENZD" in l for l in labels)
    dlg.order_var.set(next(l for l in labels if "PENZD" in l)); dlg.start_var.set("2000,5"); dlg.smooth_var.set("8")
    dlg.ok()
    assert dlg.result == XYZOptions(order="-yxz", start_station=2000.5, smooth_m=8.0)


def test_options_dialog_default_cancel_and_validation(app):
    dlg = XYZOptionsDialog(app.root, SAMPLE_TXT, modal=False)
    dlg.ok()
    assert dlg.result == XYZOptions(order="auto", start_station=0.0, smooth_m=5.0)

    dlg = XYZOptionsDialog(app.root, SAMPLE_TXT, modal=False)
    dlg.start_var.set("abc"); dlg.ok()
    assert dlg.result is None and "숫자" in dlg.error_var.get() and dlg.top.winfo_exists()
    dlg.smooth_var.set("-3"); dlg.start_var.set("1"); dlg.ok()
    assert dlg.result is None and "0 이상" in dlg.error_var.get()
    dlg.cancel()
    assert dlg.result is None and not dlg.top.winfo_exists()


def test_options_dialog_shows_a_preview(app):
    dlg = XYZOptionsDialog(app.root, SAMPLE_TXT, modal=False)
    text = next(w for w in dlg.top.winfo_children() if isinstance(w, tk.Text))
    assert "X, Y, Z" in text.get("1.0", "end") and "300.000" in text.get("1.0", "end")
    dlg.cancel()


# ---------------- LandXML 선형 불러오기 ----------------
from config.alignment_landxml import LandXMLOptions
from gui.landxml_options_dialog import LandXMLOptionsDialog

SAMPLE_XML = os.path.join(ROOT, "samples", "alignment_landxml_example.xml")


def _two_alignment_xml(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from landxml_maker import make_landxml
    from test_curved import s_curve
    t = s_curve()
    a = make_landxml(t, name="Main")
    b = make_landxml(t, name="Branch", profile_name="Alt", prof_name="Opt").split('<Alignments name="Alignments">')[1].split("</Alignments>")[0]
    p = tmp_path / "two.xml"
    p.write_text(a.replace("</Alignments>", b + "</Alignments>"), encoding="utf-8")
    return str(p)


def test_single_alignment_landxml_loads_without_asking(app, monkeypatch):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE_XML)
    monkeypatch.setattr(app.station_tab, "_ask_landxml_options", lambda *a: pytest.fail("선택지가 없으면 묻지 않음"))
    app.station_tab.load_alignment_file()
    a = app.entries["alignment_source"].alignment
    assert isinstance(a, CurvedAlignment) and a.alignment_name == "Subway-Main" and d.calls == []
    assert "LandXML 선형 'Subway-Main'" in app.station_tab.align_status.get()
    assert str(app.entries["bp_x"].cget("state")) == "disabled"
    TkAdapter.collect_entries(app.entries)                          # 시작 측점 0 은 선형(0~1000) 안이라 통과


def test_multi_alignment_landxml_asks_which_one(app, monkeypatch, tmp_path):
    path = _two_alignment_xml(tmp_path)
    patch_dialogs(monkeypatch, open_path=path)
    seen = []
    monkeypatch.setattr(app.station_tab, "_ask_landxml_options",
                        lambda p, infos: seen.append([i.name for i in infos]) or LandXMLOptions(alignment="Branch", profile="Alt / Opt"))
    app.station_tab.load_alignment_file()
    a = app.entries["alignment_source"].alignment
    assert seen == [["Main", "Branch"]] and (a.alignment_name, a.profile_name) == ("Branch", "Alt / Opt")


def test_cancelled_landxml_dialog_loads_nothing(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=_two_alignment_xml(tmp_path))
    monkeypatch.setattr(app.station_tab, "_ask_landxml_options", lambda p, infos: None)
    app.station_tab.load_alignment_file()
    assert app.entries["alignment_source"].alignment is None and d.calls == []


def test_broken_landxml_shows_error_and_keeps_state(app, monkeypatch, tmp_path):
    bad = tmp_path / "bad.xml"; bad.write_text("<LandXML>\n<Alignments></LandXML>", encoding="utf-8")
    d = patch_dialogs(monkeypatch, open_path=str(bad))
    app.station_tab.load_alignment_file()
    assert d.calls[0][0] == "error" and "bad.xml: XML 형식 오류 (줄 2" in d.calls[0][2]
    assert app.entries["alignment_source"].alignment is None and str(app.entries["bp_x"].cget("state")) == "normal"


def test_landxml_read_error_is_shown(app, monkeypatch, tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from landxml_maker import make_landxml
    from test_curved import s_curve
    p = tmp_path / "unsym.xml"
    p.write_text(make_landxml(s_curve()).replace("<PVI>1000.000000", "<UnsymParaCurve lengthIn='1' lengthOut='2'>450 104</UnsymParaCurve><PVI>1000.000000"), encoding="utf-8")
    d = patch_dialogs(monkeypatch, open_path=str(p))
    app.station_tab.load_alignment_file()
    assert d.calls[0][0] == "error" and "비대칭 포물선 종곡선" in d.calls[0][2]


def test_generate_from_landxml(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=SAMPLE_XML, directory=str(tmp_path))
    app.station_tab.load_alignment_file()
    set_entry(app, "start_station", "330")
    set_floors(app, 3); set_heights(app, 6, 6, 6)
    app.on_generate()
    assert d.calls[-1][0] == "info", d.calls[-1]
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".dxf"] * 4 + [".ifc"]


# --- 대화상자 자체 ---
def _infos(tmp_path):
    from config.alignment_landxml import scan_landxml
    return scan_landxml(_two_alignment_xml(tmp_path))


def test_landxml_dialog_defaults_and_selection(app, tmp_path):
    dlg = LandXMLOptionsDialog(app.root, "two.xml", _infos(tmp_path), modal=False)
    app.root.update()
    assert list(dlg.align_combo.cget("values")) == ["Main", "Branch"] and dlg.profile_var.get() == "Design / FG"
    assert "종단 1개" in dlg.info_var.get() or "종단 2개" in dlg.info_var.get()
    dlg.align_var.set("Branch"); dlg._refresh()
    assert list(dlg.profile_combo.cget("values")) == ["Alt / Opt"] and dlg.profile_var.get() == "Alt / Opt"
    dlg.axis_var.set("동 북"); dlg.ok()
    assert dlg.result == LandXMLOptions(alignment="Branch", profile="Alt / Opt", axis="EN")


def test_landxml_dialog_default_cancel_and_profileless_alignment(app, tmp_path):
    infos = _infos(tmp_path)
    dlg = LandXMLOptionsDialog(app.root, "two.xml", infos, modal=False)
    dlg.ok()
    assert dlg.result == LandXMLOptions(alignment="Main", profile="Design / FG", axis="auto")
    infos[1].profiles = []                                          # 종단이 없는 선형
    dlg = LandXMLOptionsDialog(app.root, "two.xml", infos, modal=False)
    dlg.align_var.set("Branch"); dlg._refresh(); dlg.ok()
    assert dlg.result is None and "종단(Profile)이 없습니다" in dlg.error_var.get() and "⚠" in dlg.info_var.get()
    dlg.cancel()
    assert not dlg.top.winfo_exists()


# ---------------- 실제 Civil 3D 파일 (3차 포물선 완화곡선) ----------------
REAL_XML = os.path.join(ROOT, "samples", "civil3d_korea_cubic_spiral.xml")


def test_real_civil3d_file_loads_through_the_button_without_warnings(app, monkeypatch):
    d = patch_dialogs(monkeypatch, open_path=REAL_XML)
    monkeypatch.setattr(app.station_tab, "_ask_landxml_options", lambda *a: pytest.fail("선형/종단이 하나뿐이면 묻지 않음"))
    app.station_tab.load_alignment_file()
    a = app.entries["alignment_source"].alignment
    assert d.calls == [] and a.alignment_name == "초안1구간" and a.warnings == []
    assert "⚠" not in app.station_tab.align_status.get() and "21120.07" in app.station_tab.align_status.get()


def test_generate_on_the_real_civil3d_alignment(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, open_path=REAL_XML, directory=str(tmp_path))
    app.station_tab.load_alignment_file()
    set_entry(app, "start_station", "1560")                        # 3차 포물선 완화곡선(1483.9~1646.2) → 원곡선 구간
    set_floors(app, 3); set_heights(app, 6, 6, 6)
    app.on_generate()
    assert d.calls[-1][0] == "info", d.calls[-1]
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".dxf"] * 4 + [".ifc"]
    set_entry(app, "start_station", "21000")                       # 정거장 끝(21200)이 선형 끝(21120)을 넘음
    app.on_generate()
    assert d.calls[-1][0] == "error" and "선형 범위" in d.calls[-1][2] and "21120.07" in d.calls[-1][2]


# ---------------- 층별 높이 + 슬래브 3종 입력 ----------------
from config.station_config import StationParameters as _SP


def texts(app):
    tab = app.station_tab
    return [tab._clear_labels[i][0].get() for i in sorted(tab._clear_labels)], tab.total_var.get()


def test_station_tab_has_per_floor_heights_and_three_slab_fields(app):
    d = _SP()
    assert "height" not in app.entries and "slab_t" not in app.entries            # 총 높이/통합 슬래브 입력은 없어짐
    assert [app.entries[f"floor_height_{i}"].get() for i in (1, 2)] == [str(h) for h in d.floor_heights]
    assert "floor_height_3" not in app.entries
    assert (app.entries["floor_t"].get(), app.entries["mid_t"].get(), app.entries["roof_t"].get()) == (str(d.floor_t), str(d.mid_t), str(d.roof_t))
    clear, total = texts(app)
    assert total == "총 높이 H = 12.00 m   (2개 층 합계)" and clear == ["→ 내공 높이 5.00 m · 외곽 폭 20.00 m"] * 2
    assert "wall_t" not in app.entries and [app.entries[f"wall_t_{i}"].get() for i in (1, 2)] == [str(w) for w in d.wall_ts]   # 외벽 두께는 층별


def test_floor_count_change_rebuilds_rows_and_keeps_values(app):
    set_floors(app, 3)
    assert app.entries["floor_height_3"].get() == "6.0"                          # 새 층은 바로 아래 층과 같은 높이로 시작
    set_entry(app, "floor_height_1", "7.5"); set_entry(app, "floor_height_3", "4.0")
    set_floors(app, 4)
    assert app.entries["floor_height_4"].get() == "4.0" and app.entries["floor_height_1"].get() == "7.5"
    set_floors(app, 1)
    assert [k for k in app.entries if k.startswith("floor_height_")] == ["floor_height_1"]
    assert str(app.entries["mid_t"].cget("state")) == "disabled"                  # 1개 층이면 중간층 바닥 슬래브 없음
    set_floors(app, 3)
    assert [app.entries[f"floor_height_{i}"].get() for i in (1, 2, 3)] == ["7.5", "6.0", "4.0"]    # 줄였다 늘려도 입력 보존
    assert str(app.entries["mid_t"].cget("state")) == "normal"
    for partial in ("", "0", "99", "x"):                                          # 입력 도중의 값은 무시
        set_entry(app, "floors", partial); app._on_floors_changed()
        assert app.station_tab.floor_count == 3


def test_total_and_clear_heights_update_live(app):
    set_floors(app, 3)
    set_heights(app, 7.0, 5.2, 4.6)
    set_entry(app, "mid_t", "0.9"); set_entry(app, "roof_t", "1.1")             # (회귀) 슬래브 두께를 바꿔도 내공 표시가 갱신돼야 함
    clear, total = texts(app)
    assert total == "총 높이 H = 16.80 m   (3개 층 합계)"
    assert clear == ["→ 내공 높이 6.10 m · 외곽 폭 20.00 m", "→ 내공 높이 4.30 m · 외곽 폭 20.00 m", "→ 내공 높이 3.50 m · 외곽 폭 20.00 m"]
    set_entry(app, "roof_t", "1.6")
    assert texts(app)[0][2] == "→ 내공 높이 3.00 m · 외곽 폭 20.00 m" and texts(app)[0][:2] == clear[:2]
    set_entry(app, "wall_t_2", "1.5")                                            # 그 층의 외곽 폭만 커짐 (안쪽 면은 고정)
    assert [c.split(" · ")[1] for c in texts(app)[0]] == ["외곽 폭 20.00 m", "외곽 폭 21.00 m", "외곽 폭 20.00 m"]
    set_entry(app, "width", "24")                                                # 내공 폭을 바꾸면 모든 층의 외곽 폭이 따라 바뀜
    assert [c.split(" · ")[1] for c in texts(app)[0]] == ["외곽 폭 26.00 m", "외곽 폭 27.00 m", "외곽 폭 26.00 m"]


def test_bad_or_nonpositive_clear_height_is_flagged(app):
    set_floors(app, 2)
    set_entry(app, "roof_t", "6.0")                                               # 최상층 6.0 - 6.0 = 0
    var, lbl = app.station_tab._clear_labels[2]
    assert var.get() == "→ 내공 높이 0.00 m · 외곽 폭 20.00 m" and lbl.cget("fg") == "#C62828"
    set_entry(app, "floor_height_1", "abc")
    clear, total = texts(app)
    assert clear[0] == "→ 입력값을 확인하세요" and total == "총 높이: 입력값을 확인하세요"
    set_entry(app, "floor_height_1", "6"); set_entry(app, "roof_t", "1"); set_entry(app, "wall_t_1", "-1")   # 두께는 0보다 커야 함
    var, lbl = app.station_tab._clear_labels[1]
    assert lbl.cget("fg") == "#C62828"
    set_entry(app, "wall_t_1", "x")
    assert app.station_tab._clear_labels[1][0].get() == "→ 입력값을 확인하세요"


def test_wall_thickness_rows_are_per_floor_and_preserved(app):
    set_floors(app, 3)
    assert [app.entries[f"wall_t_{i}"].get() for i in (1, 2, 3)] == ["1.0", "1.0", "1.0"]
    set_entry(app, "wall_t_1", "1.5"); set_entry(app, "wall_t_2", "1.2")
    set_floors(app, 4)
    assert app.entries["wall_t_4"].get() == "1.0" and app.entries["wall_t_1"].get() == "1.5"      # 새 층은 바로 아래 층 값으로 시작
    set_entry(app, "wall_t_4", "0.8"); set_floors(app, 5)
    assert app.entries["wall_t_5"].get() == "0.8"
    set_floors(app, 2)
    assert [k for k in app.entries if k.startswith("wall_t_")] == ["wall_t_1", "wall_t_2"]
    set_floors(app, 4)
    assert [app.entries[f"wall_t_{i}"].get() for i in (1, 2, 3, 4)] == ["1.5", "1.2", "1.0", "0.8"]   # 줄였다 늘려도 보존


def test_adapter_reads_wall_thickness_per_floor(app):
    set_floors(app, 3)
    set_entry(app, "wall_t_1", "1.5"); set_entry(app, "wall_t_2", "1.2"); set_entry(app, "wall_t_3", "0.9")
    st = TkAdapter.collect_entries(app.entries).station
    assert st.wall_ts == [1.5, 1.2, 0.9] and st.wall_t_at(2) == 1.2 and st.outer_width(1) == pytest.approx(st.width + 3.0)
    set_entry(app, "wall_t_2", "abc")
    with pytest.raises(ValueError, match=r"B2F 외벽 두께: 숫자가 아닙니다 \('abc'\)"):
        TkAdapter.collect_entries(app.entries)
    set_entry(app, "wall_t_2", "-1")
    with pytest.raises(ValueError, match=r"B2F 외벽 두께은\(는\) 0보다 커야"):
        TkAdapter.collect_entries(app.entries).validate()


def test_column_count_estimate_does_not_depend_on_wall_thickness(app):
    set_floors(app, 2)
    set_entry(app, "wall_t_2", "6")                                                # 안쪽 면 기준이라 외벽이 두꺼워도 기둥 배치 구간은 같음
    ct = app.column_tab; ct.refresh_counts()
    assert {n: var.get() for var, row, n in ct._count_vars} == {1: "→ 약 20개", 2: "→ 약 20개"}
    set_entry(app, "length", "100"); ct.refresh_counts()                           # 내공 길이가 바뀌면 따라 바뀜
    assert {n: var.get() for var, row, n in ct._count_vars} == {1: "→ 약 10개", 2: "→ 약 10개"}


def test_adapter_sums_floor_heights_and_reads_three_slabs(app):
    set_floors(app, 3)
    set_heights(app, 7.0, 5.2, 4.6)
    set_entry(app, "floor_t", "1.5"); set_entry(app, "mid_t", "0.9"); set_entry(app, "roof_t", "1.1")
    st = TkAdapter.collect_entries(app.entries).station
    assert st.floor_heights == [7.0, 5.2, 4.6] and st.height == pytest.approx(16.8) and st.floors == 3
    assert (st.floor_t, st.mid_t, st.roof_t) == (1.5, 0.9, 1.1)


def test_adapter_errors_name_the_floor_and_slab(app):
    set_floors(app, 3)
    set_entry(app, "floor_height_2", "abc")
    with pytest.raises(ValueError, match=r"B2F 층 높이: 숫자가 아닙니다 \('abc'\)"):
        TkAdapter.collect_entries(app.entries)
    set_entry(app, "floor_height_2", "6")
    set_entry(app, "mid_t", "x")
    with pytest.raises(ValueError, match="중간층 바닥 슬래브 두께: 숫자가 아닙니다"):
        TkAdapter.collect_entries(app.entries)
    set_entry(app, "mid_t", "7.0")                                                # 변환은 되지만 제원 검증에서 걸림
    with pytest.raises(ValueError, match=r"B3F 층 높이\(6m\)가 위쪽 중간층 바닥 슬래브 두께\(7m\) 이하"):
        TkAdapter.collect_entries(app.entries).validate()


def test_generate_with_varied_heights_and_slabs(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, directory=str(tmp_path))
    set_floors(app, 3)
    set_heights(app, 7.0, 5.2, 4.6)
    set_entry(app, "floor_t", "1.5"); set_entry(app, "mid_t", "0.9"); set_entry(app, "roof_t", "1.1")
    app.on_generate()
    assert d.calls[-1][0] == "info", d.calls[-1]
    f = ifcopenshell.open(str(next(p for p in tmp_path.iterdir() if p.suffix == ".ifc")))
    elev = {s.Name: s.Elevation for s in f.by_type("IfcBuildingStorey")}
    assert elev["B2F"] - elev["B3F"] == pytest.approx(7.0) and elev["B1F"] - elev["B2F"] == pytest.approx(5.2)   # 층 표고 간격 = 층 높이


def test_floor_height_entries_fit_inside_the_window(app):
    set_floors(app, 6)
    app.root.update()
    right = app.root.winfo_rootx() + app.root.winfo_width()
    bottom = app.station_tab.parent.winfo_rooty() + app.station_tab.parent.winfo_height()
    for k in [f"floor_height_{i}" for i in range(1, 7)] + ["floors", "mid_t", "roof_t"]:
        e = app.entries[k]
        assert e.winfo_rootx() + e.winfo_width() <= right, k
    assert app.entries["roof_t"].winfo_rooty() + app.entries["roof_t"].winfo_height() <= bottom      # 6개 층이어도 아래 입력칸이 잘리지 않음


# ---------------- 슬래브 오프닝 탭 ----------------
from openings.opening_kind import OpeningKind


def add_opening(app, **fields):
    """오프닝 탭에서 '+ 오프닝 추가'를 누른 뒤 입력칸에 값을 넣음. 마지막 오프닝의 인덱스를 반환"""
    tab = app.opening_tab
    tab.add_opening()
    app.root.update()
    i = len(tab.drafts.items) - 1
    for key, text in fields.items():
        if key == "kind":
            tab.set_kind(i, text)
        elif key == "slabs":
            for n in range(tab.floor_count + 1):
                tab._vars[(i, "slab", n)].set(n in text)
        else:
            tab._vars[(i, key)].set(text)
    app.root.update()
    return i


def test_opening_tab_exists_and_starts_empty(app):
    assert app.opening_tab.drafts.items == []
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.openings == []


def test_opening_input_becomes_spec_with_sta_converted_to_local_s(app):
    set_entry(app, "start_station", "134.45")
    add_opening(app, kind="에스컬레이터", sta_start="154.45", length="12", t_center="6", width="3", slabs={1, 2})
    cfg = TkAdapter.collect_entries(app.entries)
    (sp,) = cfg.openings
    assert sp.kind is OpeningKind.ESCALATOR
    assert sp.s_start == pytest.approx(20.0) and sp.s_end == pytest.approx(32.0)      # STA 를 내공 시점 기준 s 로 변환
    assert (sp.t_lo, sp.t_hi) == (4.5, 7.5) and sp.slabs == [1, 2]


def test_default_new_opening_starts_at_station_start(app):
    set_entry(app, "start_station", "250")
    tab = app.opening_tab
    tab.add_opening(); app.root.update()
    assert tab.drafts.items[0].sta_start == "250" and tab.drafts.items[0].slabs == {1}


def test_opening_slab_checkbuttons_follow_floor_count(app):
    set_floors(app, 3)
    add_opening(app, slabs={1, 3})
    tab = app.opening_tab
    assert [k[2] for k in tab._vars if k[1:2] == ("slab",)] == [0, 1, 2, 3]            # 3개 층 → 슬래브 0~3
    set_floors(app, 2)
    assert [k[2] for k in tab._vars if k[1:2] == ("slab",)] == [0, 1, 2]
    assert tab.drafts.items[0].slabs == {1}                                             # 사라진 3번 슬래브 선택은 빠짐
    set_floors(app, 4)
    assert [k[2] for k in tab._vars if k[1:2] == ("slab",)] == [0, 1, 2, 3, 4]
    assert tab.drafts.items[0].slabs == {1}


def test_opening_slab_labels_use_level_names(app):
    from gui.opening_draft import slab_choice_label
    assert [slab_choice_label(3, n) for n in range(4)] == ["본체 바닥", "B3F/B2F 중간", "B2F/B1F 중간", "본체 천장"]


def test_opening_range_label_updates_while_typing(app):
    i = add_opening(app, sta_start="100", length="10", t_center="4", width="2")
    (var, _), = app.opening_tab._range_vars
    assert var.get() == "→ STA 100 ~ 110,  t 3 ~ 5"
    app.opening_tab._vars[(i, "length")].set("abc")
    assert "확인" in var.get()


def test_remove_opening_and_editing_keeps_other_inputs(app):
    add_opening(app, name="A", sta_start="10")
    add_opening(app, name="B", sta_start="50")
    tab = app.opening_tab
    tab.remove_opening(0); app.root.update()
    assert [it.name for it in tab.drafts.items] == ["B"] and tab._vars[(0, "sta_start")].get() == "50"


def test_bad_opening_input_names_the_opening(app):
    add_opening(app, name="EV1", length="abc")
    with pytest.raises(ValueError, match=r"오프닝 1\(EV1\).*길이"):
        TkAdapter.collect_entries(app.entries)


def test_no_slab_checked_and_out_of_range_openings_are_rejected(app):
    set_entry(app, "start_station", "123.45")
    add_opening(app, sta_start="150", slabs=set())
    with pytest.raises(ValueError, match="하나 이상"):
        TkAdapter.collect_entries(app.entries)
    app.opening_tab.drafts.items[0].slabs = {1}
    app.opening_tab.drafts.items[0].sta_start = "100"                                   # 정거장 시작(123.45)보다 앞
    with pytest.raises(ValueError, match="내공 길이"):
        TkAdapter.collect_entries(app.entries)


def test_generate_with_openings_end_to_end(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_opening(app, kind="계단", sta_start="164.45", length="8", t_center="-6", width="3", slabs={0, 1, 2, 3})
    add_opening(app, kind="엘리베이터", sta_start="224.45", length="3", t_center="6", width="3", slabs={1, 2})
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert len(f.by_type("IfcOpeningElement")) == 6 and len(f.by_type("IfcRelVoidsElement")) == 6
    assert {o.ObjectType for o in f.by_type("IfcOpeningElement")} == {"STAIR", "ELEV"}


def test_all_tabs_fit_in_window_width(app):
    """탭 20개의 제목이 모두 창 너비 안에 보임 (ttk 는 넘치면 뒤쪽 탭을 숨김)"""
    app.root.update()
    nb = next(w for w in app.root.winfo_children() if w.winfo_class() == "TNotebook")
    seen = {int(t) for x in range(nb.winfo_width()) if (t := nb.tk.call(nb._w, "identify", "tab", x, 8)) != ""}
    assert seen == set(range(nb.index("end"))) and nb.index("end") == 20


# ---------------- 계단 탭 ----------------
from gui.stair_draft import UP_MINUS


def add_stair(app, floor=None, direction=None, **fields):
    """계단 탭에서 '+ 계단 추가'를 누른 뒤 입력칸에 값을 넣음. 마지막 계단의 인덱스를 반환"""
    tab = app.stair_tab
    tab.add_stair()
    app.root.update()
    i = len(tab.drafts.items) - 1
    if floor is not None:                        # 콤보박스를 직접 바꾸고 선택 이벤트를 보냄 (실제 입력과 같은 경로)
        tab._combos[(i, "floor")].current(floor - 1)
        tab._combos[(i, "floor")].event_generate("<<ComboboxSelected>>")
    if direction is not None:
        tab._combos[(i, "direction")].set(direction)
        tab._combos[(i, "direction")].event_generate("<<ComboboxSelected>>")
    for key, text in fields.items():
        tab._vars[(i, key)].set(text)
    app.root.update()
    return i


def test_stair_tab_exists_and_starts_empty(app):
    assert app.stair_tab.drafts.items == []
    assert TkAdapter.collect_entries(app.entries).stairs == []


def test_stair_input_becomes_spec_with_sta_converted(app):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_stair(app, floor=2, direction=UP_MINUS, sta_start="294.45", t_center="-6.5", width="2.5", name="S1")
    cfg = TkAdapter.collect_entries(app.entries)
    (sp,) = cfg.stairs
    assert (sp.name, sp.lower_floor, sp.direction) == ("S1", 2, -1)
    assert sp.s_start == pytest.approx(160.0) and (sp.t_lo, sp.t_hi) == (-7.75, -5.25)


def test_stair_floor_choices_follow_floor_count(app):
    set_floors(app, 3)
    add_stair(app, floor=2)
    tab = app.stair_tab
    assert tab.floor_choices() == ["B3F → B2F", "B2F → B1F"]
    assert tab._combos[(0, "floor")].get() == "B2F → B1F"
    set_floors(app, 2)
    assert tab.floor_choices() == ["B2F → B1F"] and tab.drafts.items[0].lower_floor == 1     # 없어진 층은 가능한 최상층으로
    assert tab._combos[(0, "floor")].get() == "B2F → B1F"


def test_stair_preview_updates_while_typing(app):
    set_floors(app, 2)
    set_heights(app, 6.0, 6.0)
    set_entry(app, "start_station", "0")
    i = add_stair(app, sta_start="100")
    (var, _), = app.stair_tab._info_vars
    assert "34단" in var.get() and "STA 100.00 ~ 111.10" in var.get()
    app.stair_tab._vars[(i, "riser_max")].set("abc")
    assert "확인" in var.get()


def test_bad_stair_input_names_the_stair(app):
    add_stair(app, name="EX", width="0")
    with pytest.raises(ValueError, match=r"계단 1\(EX\).*폭"):
        TkAdapter.collect_entries(app.entries)


def test_generate_with_stairs_end_to_end(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_stair(app, floor=1, sta_start="164.45", t_center="6.5", width="2.5")                 # 승강장 위
    add_stair(app, floor=2, sta_start="234.45", t_center="-6.5", width="2.5")
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert len(f.by_type("IfcStair")) == 2 and len(f.by_type("IfcStairFlight")) >= 4
    ops = f.by_type("IfcOpeningElement")
    assert sorted(o.Name.split("_")[1] for o in ops if "창고" not in o.Name) == ["ST1", "ST2"]     # 슬래브 오프닝
    assert any("창고_D1" in o.Name for o in ops)                                              # 계단 하부 창고 문


# ---------------- 에스컬레이터 탭 ----------------
def add_escalator(app, floor=None, direction=None, **fields):
    """에스컬레이터 탭에서 '+ 에스컬레이터 추가' 후 콤보박스·입력칸에 값을 넣음 (실제 입력과 같은 경로). 마지막 인덱스 반환"""
    tab = app.escalator_tab
    tab.add_escalator()
    app.root.update()
    i = len(tab.drafts.items) - 1
    if floor is not None:
        tab._combos[(i, "floor")].current(floor - 1)
        tab._combos[(i, "floor")].event_generate("<<ComboboxSelected>>")
    if direction is not None:
        tab._combos[(i, "direction")].set(direction)
        tab._combos[(i, "direction")].event_generate("<<ComboboxSelected>>")
    for key, text in fields.items():
        tab._vars[(i, key)].set(text)
    app.root.update()
    return i


def test_escalator_tab_exists_and_starts_empty(app):
    assert app.escalator_tab.drafts.items == []
    assert TkAdapter.collect_entries(app.entries).escalators == []


def test_escalator_input_becomes_spec(app):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_escalator(app, floor=2, direction=UP_MINUS, sta_wp="254.45", t_center="-6", name="E1", upper_flat_steps="2")
    cfg_specs = app.escalator_tab.drafts.to_specs(3, 134.45)
    (sp,) = cfg_specs
    assert (sp.name, sp.lower_floor, sp.direction, sp.upper_flat_steps) == ("E1", 2, -1, 2)
    assert sp.s_wp == pytest.approx(120.0) and app.escalator_tab._combos[(0, "floor")].get() == "B2F → B1F"


def test_escalator_floor_choices_and_preview(app):
    set_floors(app, 2)
    set_heights(app, 6.0, 6.0)
    set_entry(app, "start_station", "0")
    i = add_escalator(app, sta_wp="100")
    tab = app.escalator_tab
    assert tab.floor_choices() == ["B2F → B1F"]
    (var, _), = tab._info_vars
    assert "WP 간 10.39m" in var.get()
    tab._vars[(i, "angle_deg")].set("x")
    assert "확인" in var.get()


def test_bad_escalator_input_names_it(app):
    add_escalator(app, name="EX", truss_depth="0")
    with pytest.raises(ValueError, match=r"에스컬레이터 1\(EX\).*트러스 높이"):
        TkAdapter.collect_entries(app.entries)


def test_generate_with_escalators_end_to_end(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    set_entry(app, "mid_t", "1.2")                                                            # 2층 시작 에스컬레이터의 피트 깊이
    add_escalator(app, floor=1, sta_wp="174.45", t_center="6.5")                              # 승강장 위
    add_escalator(app, floor=2, direction=UP_MINUS, sta_wp="254.45", t_center="-6")
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    rails = f.by_type("IfcRailing")
    assert len(f.by_type("IfcTransportElement")) == 2
    assert len([r for r in rails if r.PredefinedType != "GUARDRAIL"]) == 8                    # ESC 난간·핸드레일
    assert sorted(r.Name for r in rails if r.PredefinedType == "GUARDRAIL") == ["RL_ES1", "RL_ES2"]   # 오프닝 유리난간
    assert sorted(o.Name for o in f.by_type("IfcOpeningElement") if "창고" not in o.Name) == [
        "OPEN_ES1_PIT_PLAT_B3F_R", "OPEN_ES1_SLAB_B2F_MID", "OPEN_ES2_PIT_SLAB_B2F_MID", "OPEN_ES2_SLAB_B1F_MID"]


# ---------------- 출구통로 탭 ----------------
from gui.passage_draft import MODE_WORLD


def add_passage(app, floor=None, mode=None, vertices=None, **fields):
    """출구통로 탭에서 '+ 출구통로 추가' 후 콤보박스·입력칸·꼭짓점 표에 값을 넣음 (실제 입력과 같은 경로). 마지막 인덱스 반환.
    vertices: [(x, y, z), ...] 문자열 — 기본 꼭짓점 2개보다 많으면 '+ 꼭짓점' 을 눌러 늘림"""
    tab = app.passage_tab
    tab.add_passage()
    app.root.update()
    i = len(tab.drafts.items) - 1
    if floor is not None:
        tab._combos[(i, "floor")].current(floor - 1)
        tab._combos[(i, "floor")].event_generate("<<ComboboxSelected>>")
    if mode is not None:
        tab._combos[(i, "mode")].set(mode)
        tab._combos[(i, "mode")].event_generate("<<ComboboxSelected>>")
        app.root.update()
    if vertices is not None:
        while len(tab.drafts.items[i].vertices) < len(vertices):
            tab.add_vertex(i)
        app.root.update()
        for j, xyz in enumerate(vertices):
            for attr, text in zip("xyz", xyz):
                tab._vars[(i, "v", j, attr)].set(text)
    for key, text in fields.items():
        tab._vars[(i, key)].set(text)
    app.root.update()
    return i


def test_passage_tab_default_is_valid_straight_at_top_floor(app):
    assert app.passage_tab.drafts.items == []
    assert TkAdapter.collect_entries(app.entries).passages == []
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_passage(app)
    tab = app.passage_tab
    it = tab.drafts.items[0]
    assert it.floor == 3 and tab._combos[(0, "floor")].get() == "B1F"
    assert [(v.x, v.y, v.z) for v in it.vertices] == [("164.45", "10", ""), ("164.45", "25", "0")]   # 외벽 바깥면 t = 9 + 1
    (sp,) = TkAdapter.collect_entries(app.entries).passages
    assert sp.path[0].x == pytest.approx(30.0) and sp.path[1].z == 0.0


def test_passage_vertex_table_add_remove_and_mode_headers(app):
    i = add_passage(app, vertices=[("100", "10", ""), ("100", "20", "0"), ("100", "25", "0.3")])
    tab = app.passage_tab
    assert len(tab.drafts.items[i].vertices) == 3
    tab.remove_vertex(i, 1); app.root.update()
    assert [v.y for v in tab.drafts.items[i].vertices] == ["10", "25"]
    tab.remove_vertex(i, 0); app.root.update()                                       # 2개 미만으로는 지워지지 않음
    assert len(tab.drafts.items[i].vertices) == 2
    tab._combos[(i, "mode")].set(MODE_WORLD)
    tab._combos[(i, "mode")].event_generate("<<ComboboxSelected>>"); app.root.update()
    assert tab.drafts.items[i].mode == MODE_WORLD
    box = tab.body.winfo_children()[0]                                               # 통로 1 LabelFrame
    labels = [lb.cget("text") for frame in box.winfo_children() for lb in frame.winfo_children()
              if lb.winfo_class() == "Label"]
    assert "EL" in labels and "STA" not in labels


def test_passage_input_becomes_path_spec(app):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_passage(app, floor=3, name="P", vertices=[("254.45", "-10", ""), ("254.45", "-15", "0"), ("254.45", "-20", "0.3"),
                                                  ("254.45", "-23", "0.3"), ("234.45", "-23", "0.3")])
    (sp,) = TkAdapter.collect_entries(app.entries).passages
    assert sp.name == "P" and sp.floor == 3 and len(sp.path) == 5
    assert [v.mode for v in sp.path] == ["station"] * 5
    assert (sp.path[0].x, sp.path[4].x) == pytest.approx((120.0, 100.0)) and sp.path[2].z == 0.3


def test_passage_preview_and_bad_input(app):
    set_entry(app, "start_station", "0")
    i = add_passage(app, name="Q", vertices=[("100", "10", ""), ("100", "25", "0")])
    (var, _), = app.passage_tab._info_vars
    assert "꼭짓점 2개" in var.get() and "STA 98.00 ~ 102.00" in var.get()
    app.passage_tab._vars[(i, "v", 1, "z")].set("")
    assert "확인" in var.get()
    with pytest.raises(ValueError, match=r"출구통로 1\(Q\) 꼭짓점 2"):
        TkAdapter.collect_entries(app.entries)


def test_generate_with_path_passages_end_to_end(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_passage(app, floor=3, vertices=[("184.45", "10", ""), ("184.45", "25", "0")])
    add_passage(app, floor=3, vertices=[("254.45", "-10", ""), ("254.45", "-22", "0"), ("234.45", "-22", "0")])
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert len([a for a in f.by_type("IfcElementAssembly") if a.ObjectType == "EXIT_PASSAGE"]) == 2   # GUI 기본은 PSD 도 켬
    assert sorted(o.Name for o in f.by_type("IfcOpeningElement") if "창고" not in o.Name) == ["OPEN_EX1_WALL_B1F_R", "OPEN_EX2_WALL_B1F_L"]


# ---------------- 출입구 탭 ----------------
from gui.entrance_draft import SIDE_RIGHT


def add_entrance(app, side=None, **fields):
    """출입구 탭에서 '+ 출입구 추가' 후 콤보박스·입력칸에 값을 넣음 (실제 입력과 같은 경로). 마지막 인덱스 반환"""
    tab = app.entrance_tab
    tab.add_entrance()
    app.root.update()
    i = len(tab.drafts.items) - 1
    if side is not None:
        tab._combos[(i, "side")].set(side)
        tab._combos[(i, "side")].event_generate("<<ComboboxSelected>>")
    for k, v in fields.items():
        tab._vars[(i, k)].set(v)
    app.root.update()
    return i


def test_entrance_tab_defaults_to_last_passage(app):
    assert app.entrance_tab.drafts.items == []
    assert TkAdapter.collect_entries(app.entries).entrances == []
    add_passage(app, name="P1")
    add_passage(app, name="P2")
    add_entrance(app)
    assert app.entrance_tab.drafts.items[0].passage == "P2"


def test_entrance_input_becomes_spec(app):
    add_passage(app)
    zp = TkAdapter.collect_entries(app.entries).passage_layouts()[0].vertices[-1].z
    i = add_entrance(app, side=SIDE_RIGHT, name="A", ground_el=f"{zp + 12:.3f}", tread="0.28", stair_offset="-2",
                     stair_width="4.6")
    app.entrance_tab._vars[(i, "escalator")].set(False)
    (sp,) = TkAdapter.collect_entries(app.entries).entrances
    assert (sp.name, sp.passage, sp.escalator_side, sp.tread, sp.stair_offset, sp.escalator) ==         ("A", "EX1", -1, 0.28, -2.0, False)
    assert sp.ground_el == pytest.approx(zp + 12, abs=1e-3)


def test_entrance_preview_and_bad_input(app):
    i = add_entrance(app)
    (var, _), = app.entrance_tab._info_vars
    assert "내공 폭 5.26m" in var.get()
    app.entrance_tab._vars[(i, "escalator")].set(False)
    assert "내공 폭 1.75m" in var.get()
    app.entrance_tab._vars[(i, "wall_t")].set("x")
    assert "확인" in var.get()
    with pytest.raises(ValueError, match="출입구 1: 벽·슬래브 두께"):
        TkAdapter.collect_entries(app.entries)
    app.entrance_tab.remove_entrance(0); app.root.update()
    assert app.entrance_tab.drafts.items == [] and app.entrance_tab.count_var.get() == ""


def test_generate_with_entrance_end_to_end(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_passage(app, floor=3, vertices=[("184.45", "10", ""), ("184.45", "25", "0"), ("204.45", "25", "0")])
    zp = TkAdapter.collect_entries(app.entries).passage_layouts()[0].vertices[-1].z
    add_entrance(app, ground_el=f"{zp + 15:.3f}")
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    asm = [a for a in f.by_type("IfcElementAssembly") if a.ObjectType == "ENTRANCE"]
    assert [a.Name for a in asm] == ["EN1"]
    assert len(f.by_type("IfcStair")) == 1 and len(f.by_type("IfcTransportElement")) == 1


# ---------------- 프로젝트 저장 / 불러오기 ----------------
from gui.project_file import open_project


class _FileDialogs:
    """프로젝트 메뉴용 대화상자 대체: 저장/열기 경로와 저장 확인 답을 정해 둠"""
    def __init__(self, save_path="", open_path="", answer=None):
        self.calls, self.save_path, self.open_path, self.answer = [], save_path, open_path, answer

    def asksaveasfilename(self, **kw): self.calls.append(("save_dialog",)); return self.save_path
    def askopenfilename(self, **kw): self.calls.append(("open_dialog",)); return self.open_path
    def askyesnocancel(self, title, msg, **kw): self.calls.append(("ask", msg)); return self.answer
    def showerror(self, title, msg, **kw): self.calls.append(("error", msg))
    def showwarning(self, title, msg, **kw): self.calls.append(("warning", msg))
    def showinfo(self, title, msg, **kw): self.calls.append(("info", msg))


def patch_files(monkeypatch, **kw):
    d = _FileDialogs(**kw)
    monkeypatch.setattr("gui.gui_app.filedialog", d)
    monkeypatch.setattr("gui.gui_app.messagebox", d)
    return d


def build_project(app):
    """여러 탭을 건드린 프로젝트: 층수·층고, 승강장, 기둥 2패턴, 오프닝, 계단, 통로, 출입구"""
    set_floors(app, 3)
    set_heights(app, 6.5, 5.8, 6.2)
    set_entry(app, "start_station", "134.45")
    set_entry(app, "plat_height", "1.15")
    app.entries["sync_all"].set(False)
    app.column_tab.add_pattern(1, 0)
    app.column_tab.set_shape(1, 0, 1, CIRCLE)
    app.root.update()
    add_opening(app, name="OP", sta_start="150", length="8")
    add_stair(app, name="ST", sta_start="160")
    add_passage(app, floor=3, vertices=[("184.45", "10", ""), ("184.45", "25", "0"), ("204.45", "25", "0")])
    zp = TkAdapter.collect_entries(app.entries).passage_layouts()[0].vertices[-1].z
    add_entrance(app, ground_el=f"{zp + 15:.3f}", side=SIDE_RIGHT)
    app.root.update()


def test_title_shows_project_name_and_dirty_mark(app, monkeypatch, tmp_path):
    assert app.root.title().startswith("새 프로젝트 — ") and not app.is_dirty()
    set_entry(app, "length", "150")
    app.refresh_title()
    assert app.root.title().startswith("새 프로젝트 * — ")
    patch_files(monkeypatch, save_path=str(tmp_path / "역사"))         # 확장자 없이 입력하면 .ssbim
    assert app.on_save() is True
    assert app.project_path == str(tmp_path / "역사.ssbim") and app.root.title().startswith("역사.ssbim — ")
    set_entry(app, "length", "150")                                     # 같은 값으로 되돌리면 변경 아님
    app.refresh_title()
    assert not app.is_dirty()


def test_save_new_open_restores_everything(app, monkeypatch, tmp_path):
    build_project(app)
    before_state = app.collect_state()
    before_cfg = TkAdapter.collect_entries(app.entries)
    path = str(tmp_path / "p.ssbim")
    d = patch_files(monkeypatch, save_path=path, answer=False)
    assert app.on_save() and os.path.exists(path)
    assert app.on_save() and d.calls.count(("save_dialog",)) == 1      # 두 번째 저장은 같은 파일에 바로
    assert app.on_new() and app.project_path is None
    assert app.entries["floors"].get() == "2" and app.stair_tab.drafts.items == [] and app.entrance_tab.drafts.items == []
    assert app.on_open(path) and app.project_path == path
    assert app.collect_state().key() == before_state.key() and not app.is_dirty()
    assert app.entries["floor_height_3"].get() == "6.2" and app.entries["floor_height_1"].get() == "6.5"
    assert app.station_tab.floor_count == 3 and app.column_tab.floor_count == 3
    assert app.column_tab.drafts.floors[1].rows[0].patterns[1].shape == CIRCLE
    assert app.entrance_tab._combos[(0, "side")].get() == SIDE_RIGHT    # 화면 위젯도 복원
    assert app.stair_tab._vars[(0, "sta_start")].get() == "160"
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.station == before_cfg.station and cfg.platform == before_cfg.platform and cfg.column == before_cfg.column
    assert (cfg.openings, cfg.stairs, cfg.passages, cfg.entrances) == \
        (before_cfg.openings, before_cfg.stairs, before_cfg.passages, before_cfg.entrances)
    assert app.recent.items[0] == os.path.abspath(path)


def test_new_project_restores_defaults_even_after_edits(app, monkeypatch):
    d = patch_files(monkeypatch, answer=False)
    start = app.collect_state().key()
    app.column_tab.drafts.floors[1].rows[0].interval = "99"            # 초안을 직접 고쳐도 기본값은 오염되지 않음
    set_entry(app, "width", "30")
    assert app.on_new() and ("ask", "'새 프로젝트' 의 변경 사항을 저장할까요?") in d.calls
    assert app.collect_state().key() == start


def test_unsaved_changes_prompt_on_exit(app, monkeypatch, tmp_path):
    set_entry(app, "length", "123")
    d = patch_files(monkeypatch, answer=None)                           # 취소 → 종료하지 않음
    assert app.on_exit() is False and app.root.winfo_exists()
    d.answer, d.save_path = True, ""                                    # 저장 → 저장 대화상자에서 취소 → 종료하지 않음
    assert app.on_exit() is False
    d.save_path = str(tmp_path / "x.ssbim")                             # 저장 후 종료
    monkeypatch.setattr(app.root, "destroy", lambda: d.calls.append(("destroyed",)))   # 테스트 뒤에는 실제 destroy 로 복원
    assert app.on_exit() is True and os.path.exists(d.save_path) and ("destroyed",) in d.calls
    assert open_project(d.save_path).fields["length"] == "123"


def test_open_without_changes_does_not_ask(app, monkeypatch, tmp_path):
    path = str(tmp_path / "a.ssbim")
    d = patch_files(monkeypatch, save_path=path)
    app.on_save()
    d.calls.clear()
    assert app.on_open(path) and not any(c[0] == "ask" for c in d.calls)


def test_open_bad_file_keeps_screen_and_drops_missing_recent(app, monkeypatch, tmp_path):
    bad = tmp_path / "bad.ssbim"
    bad.write_text('{"format": "x"}', encoding="utf-8")
    set_entry(app, "length", "77")
    app._saved_key = app.collect_state().key()
    d = patch_files(monkeypatch)
    assert app.on_open(str(bad)) is False and app.entries["length"].get() == "77"
    assert d.calls[-1][0] == "error" and "프로젝트 파일이 아닙니다" in d.calls[-1][1]
    gone = str(tmp_path / "gone.ssbim")
    app.recent.add(gone)
    assert app.on_open(gone) is False and app.recent.items == []
    assert app.recent_menu.entrycget(0, "label") == "(없음)"


def test_menu_and_recent_entries(app, monkeypatch, tmp_path):
    labels = [app.file_menu.entrycget(i, "label") for i in range(app.file_menu.index("end") + 1)
              if app.file_menu.type(i) != "separator"]
    assert labels == ["새 프로젝트", "열기…", "최근 프로젝트", "저장", "다른 이름으로 저장…", "종료"]
    assert app.file_menu.entrycget(0, "accelerator") == "Ctrl+N"
    patch_files(monkeypatch, save_path=str(tmp_path / "r.ssbim"))
    app.on_save()
    assert "r.ssbim" in app.recent_menu.entrycget(0, "label")


def test_project_embeds_loaded_alignment_file(app, monkeypatch, tmp_path):
    src = tmp_path / "src" / "curve_alignment_elements.json"
    src.parent.mkdir()
    shutil.copy(SAMPLE_EL, src)
    patch_dialogs(monkeypatch, open_path=str(src))
    app.station_tab.load_alignment_file()
    expect = TkAdapter.collect_entries(app.entries).align
    path = str(tmp_path / "c.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    shutil.rmtree(src.parent)                                            # 원본 선형 파일을 지워도
    app.on_new()
    assert app.entries["alignment_source"].alignment is None and str(app.entries["bp_x"].cget("state")) == "normal"
    assert app.on_open(path)
    a = TkAdapter.collect_entries(app.entries).align
    assert isinstance(a, CurvedAlignment) and a.end_station == pytest.approx(expect.end_station)
    assert str(app.entries["bp_x"].cget("state")) == "disabled" and "프로젝트에 포함된 선형" in app.station_tab.align_status.get()
    assert not app.is_dirty()
    app.station_tab.reset_alignment()                                    # 선형을 BP/EP 로 바꾸면 변경
    assert app.is_dirty()


# ---------------- 출력 탭 ----------------
def test_print_tab_floor_checks_follow_floor_count(app):
    tab = app.print_tab
    assert sorted(tab._floor_vars) == [1, 2] and tab.draft.plan_floors == {1, 2}
    set_floors(app, 3)
    assert sorted(tab._floor_vars) == [1, 2, 3] and all(v.get() for v in tab._floor_vars.values())
    tab._floor_vars[3].set(False)
    set_floors(app, 4)                                                    # 일부만 골랐으면 새 층은 고르지 않음
    assert tab.draft.plan_floors == {1, 2}
    labels = [w.cget("text") for w in tab.floor_frame.winfo_children() if w.winfo_class() == "Checkbutton"]
    assert labels == ["B1F", "B2F", "B3F", "B4F"]


def test_print_tab_input_becomes_options(app):
    set_floors(app, 3)
    tab = app.print_tab
    tab._floor_vars[1].set(False)
    for k, v in (("plan_cut_h", "1.5"), ("profile_offsets", "3"), ("section_stations", "0+050, 120"),
                 ("section_interval", "40")):
        tab._vars[k].set(v)
    tab._vars["profile_track_l"].set(True)
    tab._vars["section_continuous"].set(True)
    tab._vars["ifc"].set(False)
    cfg = TkAdapter.collect_entries(app.entries)
    opt = TkAdapter.collect_output(app.entries, cfg)
    assert (opt.plan_floors, opt.plan_cut_h, opt.ifc) == ([2, 3], 1.5, False)
    d = cfg.platform.track_spacing / 2.0
    assert opt.profile_offsets == pytest.approx([0.0, d, 3.0])
    assert opt.section_stations == [50.0, 120.0] and opt.section_interval == 40.0
    assert "평면: B2F, B1F" in tab.info_var.get()


def test_print_tab_ground_plan_and_outer_projection(app):
    tab = app.print_tab
    tab._vars["plan_ground"].set(False)
    tab._vars["profile_outer"].set("왼쪽 (+t)")
    o = tab.draft.to_options(4.4)
    assert (o.plan_ground, o.profile_outer) == (False, "left")
    tab._vars["profile"].set(False)
    assert str(tab.outer_combo.cget("state")) == "disabled"
    tab._vars["profile"].set(True)
    assert str(tab.outer_combo.cget("state")) == "readonly"
    tab.draft.profile_outer = "없음"
    tab.render()
    assert tab._vars["profile_outer"].get() == "없음"


def test_print_tab_disables_options_of_unchecked_outputs(app):
    tab = app.print_tab
    assert str(tab._cont_entries[0].cget("state")) == "disabled"          # 연속 단면 꺼짐
    tab._vars["section_continuous"].set(True)
    assert str(tab._cont_entries[0].cget("state")) == "normal"
    tab._vars["plan"].set(False)
    assert all(str(w.cget("state")) == "disabled" for w in tab._groups["plan"] + tab._floor_checks)
    tab._vars["section"].set(False)
    assert str(tab._cont_entries[0].cget("state")) == "disabled"


def test_generate_uses_print_options(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, directory=str(tmp_path))
    for k in ("dxf3d", "ifc", "profile"):
        app.print_tab._vars[k].set(False)
    app.print_tab._vars["section_stations"].set("10, 20")
    app.on_generate()
    assert sorted(os.listdir(tmp_path)) == ["정거장단면도.dxf", "정거장평면도.dxf"] and d.calls[-1][0] == "info"


def test_generate_texture_dae_only(app, monkeypatch, tmp_path):
    """출력 탭 '텍스처 DAE' 만 켜면 .dae 만 출력하고 완료 알림에 원점·텍스처 안내를 덧붙임"""
    d = patch_dialogs(monkeypatch, directory=str(tmp_path))
    assert app.print_tab._vars["dae"].get() is False
    for k in ("dxf3d", "ifc", "plan", "profile", "section"):
        app.print_tab._vars[k].set(False)
    app.print_tab._vars["dae"].set(True)
    app.on_generate()
    assert d.calls[-1][0] == "info" and "정거장3d모델.dae" in os.listdir(tmp_path)
    assert "텍스처 DAE: 원점" in d.calls[-1][2]


def test_generate_rejects_bad_print_options_before_asking_folder(app, monkeypatch, tmp_path):
    d = patch_dialogs(monkeypatch, directory=str(tmp_path / "out"))
    app.print_tab._vars["section_stations"].set("99999")
    app.on_generate()
    assert d.calls[-1][0] == "error" and "내공 범위" in d.calls[-1][2] and not (tmp_path / "out").exists()


def test_project_file_keeps_print_options(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    tab = app.print_tab
    tab._floor_vars[2].set(False)
    tab._vars["profile_offsets"].set("1.25")
    tab._vars["section_continuous"].set(True)
    tab._vars["dxf3d"].set(False)
    path = str(tmp_path / "o.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    app.on_new()
    assert tab.draft.plan_floors == {1, 2} and tab._vars["dxf3d"].get() is True
    app.on_open(path)
    assert tab.draft.plan_floors == {1, 3} and not tab._floor_vars[2].get() and tab._floor_vars[3].get()
    assert tab._vars["profile_offsets"].get() == "1.25" and tab._vars["dxf3d"].get() is False
    assert str(tab._cont_entries[0].cget("state")) == "normal" and not app.is_dirty()


# ---------------- 환기구 탭 ----------------
def add_vent(app, floor=None, vertices=None, **fields):
    """환기구 탭에서 '+ 환기구 추가' 후 콤보박스·입력칸·꼭짓점 표에 값을 넣음. 마지막 인덱스 반환"""
    tab = app.vent_tab
    tab.add_vent()
    app.root.update()
    i = len(tab.drafts.items) - 1
    if floor is not None:
        tab._combos[(i, "floor")].current(floor - 1)
        tab._combos[(i, "floor")].event_generate("<<ComboboxSelected>>")
    if vertices is not None:
        while len(tab.drafts.items[i].vertices) < len(vertices):
            tab.add_vertex(i)
        while len(tab.drafts.items[i].vertices) > len(vertices):
            tab.remove_vertex(i, len(tab.drafts.items[i].vertices) - 1)
        app.root.update()
        for j, xyz in enumerate(vertices):
            for attr, text in zip(("x", "y", "z"), xyz):
                tab._vars[(i, "v", j, attr)].set(text)
    for k, v in fields.items():
        tab._vars[(i, k)].set(v)
    app.root.update()
    return i


def test_vent_tab_default_is_valid_shaft_at_top_floor(app):
    assert app.vent_tab.drafts.items == [] and TkAdapter.collect_entries(app.entries).vents == []
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_vent(app)
    tab = app.vent_tab
    it = tab.drafts.items[0]
    assert it.floor == 3 and tab._combos[(0, "floor")].get() == "B1F" and len(it.vertices) == 3
    (sp,) = TkAdapter.collect_entries(app.entries).vents
    assert sp.cells == 4 and sp.path[0].x == pytest.approx(60.0) and sp.path[2].z == 10.0
    (var, _), = tab._info_vars
    assert "4련" in var.get() and "수직 구간 1곳" in var.get()


def test_vent_input_becomes_spec_and_bad_input(app):
    set_floors(app, 3)
    i = add_vent(app, cells="6", cell_width="2", shaft_depth="2.5", name="V")
    (sp,) = TkAdapter.collect_entries(app.entries).vents
    assert (sp.name, sp.cells, sp.cell_width, sp.shaft_depth) == ("V", 6, 2.0, 2.5)
    app.vent_tab._vars[(i, "cells")].set("x")
    with pytest.raises(ValueError, match=r"환기구 1\(V\): 련 수"):
        TkAdapter.collect_entries(app.entries)


def test_generate_with_vent_end_to_end_and_project_round_trip(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "134.45")
    add_vent(app, vertices=[("184.45", "10", ""), ("184.45", "30", "0"), ("184.45", "30", "8"), ("184.45", "45", "8")],
             cells="5")
    cfg = TkAdapter.collect_entries(app.entries)
    paths = BIMEngine.build(cfg, tmp_path / "out")
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert [a.Name for a in f.by_type("IfcElementAssembly") if a.ObjectType == "VENTILATION"] == ["VS1"]
    assert len([x for x in f.by_type("IfcAirTerminal") if x.PredefinedType == "GRILLE"]) == 5        # 천장 디퓨저(DIFFUSER)는 제외
    path = str(tmp_path / "v.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    app.on_new()
    assert app.vent_tab.drafts.items == []
    app.on_open(path)
    assert app.vent_tab._vars[(0, "cells")].get() == "5" and len(app.vent_tab.drafts.items[0].vertices) == 4
    assert TkAdapter.collect_entries(app.entries).vents == cfg.vents


# ---------------- 엘리베이터 탭 ----------------
def test_elevator_tab_add_and_floor_combos(app):
    assert app.elevator_tab.drafts.items == [] and TkAdapter.collect_entries(app.entries).elevators == []
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.elevator_tab
    tab.add_elevator(); app.root.update()
    it = tab.drafts.items[0]
    assert (it.lower_floor, it.upper_floor, it.car_floor) == (1, 3, 1) and tab._combos[(0, "upper")].get() == "B1F"
    tab._combos[(0, "car")].current(1)
    tab._combos[(0, "car")].event_generate("<<ComboboxSelected>>")
    tab._combos[(0, "lower")].current(2)                                    # 최하를 B1F 로 → 최하 < 최상 이 되도록 조정
    tab._combos[(0, "lower")].event_generate("<<ComboboxSelected>>"); app.root.update()
    assert (it.lower_floor, it.upper_floor, it.car_floor) == (2, 3, 2)
    assert tab._combos[(0, "lower")].get() == "B2F"


def test_elevator_input_becomes_spec_and_generates(app, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.elevator_tab
    tab.add_elevator(); app.root.update()
    tab._vars[(0, "sta_center")].set("160")
    tab._vars[(0, "t_center")].set("6.5")
    tab._vars[(0, "through")].set(True)
    tab._combos[(0, "door")].set("+s (종점 방향)")
    tab._combos[(0, "door")].event_generate("<<ComboboxSelected>>"); app.root.update()
    (sp,) = TkAdapter.collect_entries(app.entries).elevators
    assert (sp.s_center, sp.t_center, sp.door_side, sp.through) == (60.0, 6.5, "+s", True)
    (var, _), = tab._info_vars
    assert "정지 B3F ~ B1F (3개 층)" in var.get()
    paths = BIMEngine.build(TkAdapter.collect_entries(app.entries), tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert [a.Name for a in f.by_type("IfcElementAssembly") if a.ObjectType == "ELEVATOR"] == ["EV1"]


def test_project_file_keeps_elevators(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    tab = app.elevator_tab
    tab.add_elevator(); app.root.update()
    tab._vars[(0, "overhead")].set("4.5")
    tab._combos[(0, "car")].current(2)
    tab._combos[(0, "car")].event_generate("<<ComboboxSelected>>")
    path = str(tmp_path / "e.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    app.on_new()
    assert tab.drafts.items == []
    app.on_open(path)
    assert tab._vars[(0, "overhead")].get() == "4.5" and tab._combos[(0, "car")].get() == "B1F" and not app.is_dirty()


def test_external_elevator_is_separate_object_in_elevator_tab(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.elevator_tab
    tab.add_ext_ev(); app.root.update()
    it = tab.ext.items[0]
    assert it.host == "정거장 좌표" and tab.drafts.items == [] and ("ext", 0, "sta") in tab._vars   # 통로가 없으면 정거장 좌표
    tab._vars[("ext", 0, "sta")].set("130")
    tab._vars[("ext", 0, "t")].set("25")
    tab._vars[("ext", 0, "low_z")].set("3")
    tab._vars[("ext", 0, "ground_el")].set("20")
    (sp,) = TkAdapter.collect_entries(app.entries).ext_evs
    assert (sp.host, sp.u, sp.t, sp.low_z, sp.ground_el) == ("station", 30.0, 25.0, 3.0, 20.0)
    app.passage_tab.add_passage(); app.root.update()
    combo = tab._combos[("ext", 0, "host")]
    combo.set("출구통로 옆")
    combo.event_generate("<<ComboboxSelected>>"); app.root.update()
    assert it.host == "출구통로 옆" and it.host_name == "EX1"                                     # 첫 통로 이름 자동
    assert ("ext", 0, "along") in tab._vars and ("ext", 0, "sta") not in tab._vars              # 기준에 맞는 입력칸만
    tab._combos[("ext", 0, "side")].set("오른쪽 (−)")
    tab._combos[("ext", 0, "side")].event_generate("<<ComboboxSelected>>")
    tab._vars[("ext", 0, "along")].set("7.5")
    assert it.low_finish.startswith("투시형")
    tab._combos[("ext", 0, "low_finish")].set("폐쇄형 (문+문틀)")
    tab._combos[("ext", 0, "low_finish")].event_generate("<<ComboboxSelected>>")
    (var, _), = tab._ext_infos
    assert "폐쇄형" in var.get() and "7.5m" in var.get() and "오른쪽" in var.get()
    path = str(tmp_path / "x.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    app.on_new()
    assert tab.ext.items == []
    app.on_open(path)
    assert tab._vars[("ext", 0, "along")].get() == "7.5" and tab._combos[("ext", 0, "side")].get() == "오른쪽 (−)" and not app.is_dirty()
    it = tab.ext.items[0]                                                                       # 본체 측벽 옆: 층·STA·쪽
    tab.set_host(0, "본체 측벽 옆"); app.root.update()
    assert ("ext", 0, "along") not in tab._vars and ("ext", 0, "host_name") not in tab._vars
    tab._combos[("ext", 0, "floor")].current(2)
    tab._combos[("ext", 0, "floor")].event_generate("<<ComboboxSelected>>"); app.root.update()
    monkeypatch.setitem(app.entries, "pick", lambda req: req.on_done([(25.0, -8.0)]) or req.floor == 3)   # 고른 점 → STA·쪽
    tab.pick_ext(0)
    base = float(app.entries["start_station"].get())
    assert it.floor == 3 and float(tab._vars[("ext", 0, "sta")].get()) == base + 25.0 and it.side == "오른쪽 (−)"
    assert f"{base + 25.0:.2f}" in tab._ext_infos[0][0].get()
    tab.remove_ext_ev(0); app.root.update()
    assert tab.ext.items == []


# ---------------- 실 탭 ----------------
def test_room_tab_add_input_and_defaults(app):
    assert app.room_tab.drafts.items == []
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.rooms == [] and cfg.room_settings.partition_t == 0.2
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.room_tab
    assert [tab._combos[("default", n)].get() for n in (3, 2, 1)] == ["대합실", "대합실", "승강장층"]
    tab._combos[("default", 2)].set("기계실")
    tab.add_room(); app.root.update()
    for k, v in (("sta0", "110"), ("sta1", "130"), ("t0", "2"), ("t1", "9"), ("name", "OFF")):
        tab._vars[(0, k)].set(v)
    tab._combos[(0, "use")].set("역무실")
    tab._vars["partition_t"].set("0.15")
    cfg = TkAdapter.collect_entries(app.entries)
    (sp,) = cfg.rooms
    assert (sp.floor, sp.use, sp.s0, sp.s1, sp.t0, sp.t1, sp.name) == (3, "역무실", 10.0, 30.0, 2.0, 9.0, "OFF")
    assert cfg.room_settings.partition_t == 0.15 and cfg.room_settings.default_use(2) == "기계실"
    (var, _), = tab._info_vars
    assert "20 x 7 m = 140.0" in var.get()


def test_room_typed_use_and_bad_input(app):
    set_floors(app, 3)
    tab = app.room_tab
    tab.add_room(); app.root.update()
    tab._combos[(0, "use")].set("승무원실")                                   # 직접 입력과 같은 경로 (변수 변경)
    assert tab.drafts.items[0].use == "승무원실"
    tab._vars[(0, "t1")].set("abc")
    with pytest.raises(ValueError, match=r"실 1\(승무원실\): t 끝"):
        TkAdapter.collect_entries(app.entries)


def test_rooms_generate_and_project_round_trip(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.room_tab
    tab.add_room(); app.root.update()
    for k, v in (("sta0", "110"), ("sta1", "130"), ("t0", "2"), ("t1", "9")):
        tab._vars[(0, k)].set(v)
    tab._combos[("default", 3)].set("대합실(일반)")
    paths = BIMEngine.build(TkAdapter.collect_entries(app.entries), tmp_path / "out")
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert {s.LongName for s in f.by_type("IfcSpace")} == {"역무실", "대합실(일반)", "대합실", "승강장층"}
    path = str(tmp_path / "r.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save()
    app.on_new()
    assert tab.drafts.items == [] and sorted(tab._combos) == [("default", 1), ("default", 2)]    # 새 프로젝트 = 2개 층
    app.on_open(path)
    assert tab._vars[(0, "sta1")].get() == "130" and tab._combos[("default", 3)].get() == "대합실(일반)"
    assert not app.is_dirty()


def test_room_boundary_combo_and_project_round_trip(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    tab = app.room_tab
    tab.add_room(); app.root.update()
    assert str(tab._sep_entries[0].cget("state")) == "disabled"
    tab._combos[(0, "boundary")].set("구획분리")
    tab._combos[(0, "boundary")].event_generate("<<ComboboxSelected>>"); app.root.update()
    assert str(tab._sep_entries[0].cget("state")) == "normal"
    tab._vars[(0, "sep_t")].set("0.1")
    (sp,) = TkAdapter.collect_entries(app.entries).rooms
    assert (sp.boundary, sp.sep_t) == ("separation", 0.1)
    path = str(tmp_path / "s.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new(); app.on_open(path)
    assert tab._combos[(0, "boundary")].get() == "구획분리" and tab._vars[(0, "sep_t")].get() == "0.1"
    assert str(tab._sep_entries[0].cget("state")) == "normal"


def test_room_doors_in_gui(app, monkeypatch, tmp_path):
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.room_tab
    tab.add_room(); app.root.update()
    for k, v in (("sta0", "110"), ("sta1", "130"), ("t0", "4"), ("t1", "9")):
        tab._vars[(0, k)].set(v)
    tab.add_door(0); app.root.update()
    assert tab._vars[(0, "door", 0, "center")].get() == "120"                        # 실 가운데 STA 로 시작
    tab._combos[(0, "door", 0, "kind")].set("양개 여닫이")
    tab._combos[(0, "door", 0, "kind")].event_generate("<<ComboboxSelected>>")
    tab._vars[(0, "door", 0, "width")].set("1.8")
    tab.add_door(0); app.root.update()
    tab._combos[(0, "door", 1, "side")].set("+s 변 (종점 쪽)")
    tab._combos[(0, "door", 1, "side")].event_generate("<<ComboboxSelected>>"); app.root.update()
    assert tab._door_center_labels[(0, 1)].cget("text") == "중심 t"
    tab._vars[(0, "door", 1, "center")].set("6.5")
    cfg = TkAdapter.collect_entries(app.entries)
    assert [(d.side, d.center, d.width, d.kind) for d in cfg.rooms[0].doors] == [("-t", 20.0, 1.8, "양개 여닫이"), ("+s", 6.5, 0.9, "여닫이")]
    path = str(tmp_path / "d.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new(); app.on_open(path)
    assert tab._combos[(0, "door", 1, "side")].get() == "+s 변 (종점 쪽)" and tab._vars[(0, "door", 0, "width")].get() == "1.8"
    tab.remove_door(0, 0); app.root.update()
    assert len(tab.drafts.items[0].doors) == 1


# ---------------- 마감 탭 ----------------
def test_finish_tab_defaults_edit_and_room_override(app):
    tab = app.finish_tab
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.finish_settings.enabled and cfg.finish_settings.table["통신실"].ffl == 0.45
    i = next(k for k, it in enumerate(tab.drafts.items) if it.name == "역무실")
    tab._vars[(i, "ffl")].set("0.15")
    tab._vars[(i, "frame")].set("T바")
    tab._vars[(i, "ceiling")].set(False)
    tab._vars["enabled"].set(False)
    fs = TkAdapter.collect_entries(app.entries).finish_settings
    off = fs.table["역무실"]
    assert (fs.enabled, off.ffl, off.frame, off.ceiling) == (False, 0.15, "T", False)
    tab.add_type(); app.root.update()
    set_floors(app, 3)
    app.room_tab.add_room(); app.root.update()
    combo = app.room_tab._combos[(0, "finish")]
    assert "마감1" in combo.cget("values") and combo.get() == "(용도 기준)"
    combo.set("화장실")
    combo.event_generate("<<ComboboxSelected>>")
    assert TkAdapter.collect_entries(app.entries).rooms[0].finish == "화장실"


def test_finish_bad_input_and_project_round_trip(app, monkeypatch, tmp_path):
    tab = app.finish_tab
    tab._vars[(0, "wall_t")].set("x")
    with pytest.raises(ValueError, match=r"마감 1\(대합실\): 벽 마감 두께"):
        TkAdapter.collect_entries(app.entries)
    tab._vars[(0, "wall_t")].set("0.08")
    tab.remove_type(len(tab.drafts.items) - 1); app.root.update()                  # '기본' 삭제
    path = str(tmp_path / "f.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new()
    assert tab._vars[(0, "wall_t")].get() == "0.0016" and tab._vars[(0, "wall_face")].get() == "0.15" and tab.drafts.items[-1].name == "기본"
    app.on_open(path)
    assert tab._vars[(0, "wall_t")].get() == "0.08" and "기본" not in tab.drafts.names() and not app.is_dirty()


def test_finish_tab_stair_finish_edit_and_round_trip(app, monkeypatch, tmp_path):
    tab = app.finish_tab
    assert TkAdapter.collect_entries(app.entries).finish_settings.stair_finish().method == "plate"
    tab._vars[("stair", "method")].set("통석 + 깔 몰탈")
    tab._vars[("stair", "depth")].set("0.12")
    tab._vars[("stair", "nosing")].set(False)
    sf = TkAdapter.collect_entries(app.entries).finish_settings.stair
    assert (sf.method, sf.depth, sf.nosing) == ("solid", 0.12, False)
    tab._vars[("stair", "depth")].set("x")
    with pytest.raises(ValueError, match="계단 마감: 받침 두께"):
        TkAdapter.collect_entries(app.entries)
    tab._vars[("stair", "depth")].set("0.12")
    path = str(tmp_path / "s.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new()
    assert tab._vars[("stair", "depth")].get() == "0.1" and tab._vars[("stair", "nosing")].get()
    app.on_open(path)
    assert tab._vars[("stair", "depth")].get() == "0.12" and tab._vars[("stair", "method")].get() == "통석 + 깔 몰탈"
    assert not tab._vars[("stair", "nosing")].get() and not app.is_dirty()
    tab._vars[("stair", "enabled")].set(False)
    assert TkAdapter.collect_entries(app.entries).finish_settings.stair_finish() is None


def test_stair_tab_railing_edit_and_round_trip(app, monkeypatch, tmp_path):
    tab = app.stair_tab
    rs = TkAdapter.collect_entries(app.entries).railing_settings
    assert rs.enabled and rs.escalators and rs.glass_rgb == (150, 205, 190)
    tab._vars[("railing", "glass_rgb")].set("200, 10, 20")
    tab._vars[("railing", "rail_h1")].set("1.1")
    tab._vars[("railing", "escalators")].set(False)
    rs = TkAdapter.collect_entries(app.entries).railing_settings
    assert (rs.glass_rgb, rs.rail_h1, rs.escalators) == ((200, 10, 20), 1.1, False)
    tab._vars[("railing", "glass_rgb")].set("x")
    with pytest.raises(ValueError, match="유리난간: 유리 색"):
        TkAdapter.collect_entries(app.entries)
    tab._vars[("railing", "glass_rgb")].set("200, 10, 20")
    path = str(tmp_path / "r.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new()
    assert tab._vars[("railing", "glass_rgb")].get() == "150, 205, 190"
    app.on_open(path)
    assert tab._vars[("railing", "glass_rgb")].get() == "200, 10, 20" and not tab._vars[("railing", "escalators")].get()
    assert TkAdapter.collect_entries(app.entries).railing_settings.rail_h1 == 1.1 and not app.is_dirty()
    tab._vars[("railing", "enabled")].set(False)
    assert not TkAdapter.collect_entries(app.entries).railing_settings.enabled


def test_stair_tab_enclosure_edit_and_round_trip(app, monkeypatch, tmp_path):
    tab = app.stair_tab
    es = TkAdapter.collect_entries(app.entries).enclosure_settings
    assert es.enabled and es.storage and es.storage_use == "창고"
    tab._vars[("enclosure", "storage_use")].set("기계실")
    tab._vars[("enclosure", "storage")].set(False)
    tab._vars[("enclosure", "door_w")].set("1.2")
    es = TkAdapter.collect_entries(app.entries).enclosure_settings
    assert (es.storage_use, es.storage, es.door_w) == ("기계실", False, 1.2)
    tab._vars[("enclosure", "storage_h")].set("x")
    with pytest.raises(ValueError, match="계단 옆 벽체"):
        TkAdapter.collect_entries(app.entries)
    tab._vars[("enclosure", "storage_h")].set("2.4")
    path = str(tmp_path / "e.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new()
    assert tab._vars[("enclosure", "storage_use")].get() == "창고"
    app.on_open(path)
    assert tab._vars[("enclosure", "storage_h")].get() == "2.4" and not tab._vars[("enclosure", "storage")].get()
    assert not app.is_dirty()
    tab._vars[("enclosure", "enabled")].set(False)
    assert not TkAdapter.collect_entries(app.entries).enclosure_settings.enabled


def test_stair_tab_smoke_barrier_edit_and_round_trip(app, monkeypatch, tmp_path):
    tab = app.stair_tab
    sb = TkAdapter.collect_entries(app.entries).smoke_settings
    assert sb.enabled and sb.depth == 0.6
    tab._vars[("smoke", "depth")].set("0.8")
    tab._vars[("smoke", "glass_rgb")].set("10, 20, 30")
    sb = TkAdapter.collect_entries(app.entries).smoke_settings
    assert (sb.depth, sb.glass_rgb) == (0.8, (10, 20, 30))
    tab._vars[("smoke", "depth")].set("x")
    with pytest.raises(ValueError, match="제연경계벽"):
        TkAdapter.collect_entries(app.entries)
    tab._vars[("smoke", "depth")].set("0.8")
    path = str(tmp_path / "sb.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    app.on_save(); app.on_new()
    assert tab._vars[("smoke", "depth")].get() == "0.6"
    app.on_open(path)
    assert tab._vars[("smoke", "depth")].get() == "0.8" and not app.is_dirty()
    tab._vars[("smoke", "enabled")].set(False)
    assert not TkAdapter.collect_entries(app.entries).smoke_settings.enabled


def test_stair_and_escalator_t_ref_combo(app):
    set_floors(app, 3)
    app.stair_tab.add_stair(); app.root.update()
    c = app.stair_tab._combos[(0, "t_ref")]
    assert c.get() == "중심"
    c.set("왼쪽 벽 마감면")
    c.event_generate("<<ComboboxSelected>>")
    app.stair_tab._vars[(0, "t_center")].set("0.1")
    sp = TkAdapter.collect_entries(app.entries).stairs[0]
    assert sp.t_ref == "center" and sp.t_center > 0                 # 검증이 벽 마감면 기준을 중심 t 로 풀어 둠
    app.escalator_tab.add_escalator(); app.root.update()
    e = app.escalator_tab._combos[(0, "t_ref")]
    e.set("오른쪽 변(−t)")
    e.event_generate("<<ComboboxSelected>>")
    assert app.escalator_tab.drafts.items[0].t_ref == "오른쪽 변(−t)"


def test_generate_with_finishes_end_to_end(app, tmp_path):
    set_floors(app, 3)
    app.room_tab.add_room(); app.root.update()
    paths = BIMEngine.build(TkAdapter.collect_entries(app.entries), tmp_path)
    f = ifcopenshell.open(next(p for p in paths if p.endswith(".ifc")))
    assert {c.PredefinedType for c in f.by_type("IfcCovering")} >= {"FLOORING", "CLADDING", "CEILING"}
    assert f.by_type("IfcRelCoversSpaces") and f.by_type("IfcMember")


# ===================================================== 미리보기 창
class _Box:
    def __init__(self):
        self.calls = []

    def showerror(self, title, msg, **kw):
        self.calls.append(("error", msg))


def test_preview_window_draws_all_views_and_keeps_zoom(app, monkeypatch):
    box = _Box()
    monkeypatch.setattr("gui.preview_window.messagebox", box)
    app.on_preview()
    pv = app.preview
    assert pv.alive and pv.engine is not None and not box.calls
    assert pv.plan_floor["values"] and pv.profile_axis.get() == "선형 중심 (C.L.)"
    pv.draw_plan()
    assert not pv.plan.stale and pv.plan.key == ("plan", 1) and "평면" in pv.status.cget("text")
    pv.plan.ax.set_xlim(10, 30)
    pv.plan.ax.set_ylim(-5, 5)
    app.on_preview()                                   # F5: 다시 만들어도 같은 보기면 확대 상태 유지
    assert app.preview is pv
    pv.draw_plan()
    x0, x1 = pv.plan.ax.get_xlim()                    # 같은 자리 (가로세로 비율 맞춤으로 폭은 조정될 수 있음)
    y0, y1 = pv.plan.ax.get_ylim()
    assert (x0 + x1) / 2 == pytest.approx(20) and (y0 + y1) / 2 == pytest.approx(0, abs=1e-6) and x1 - x0 < 100
    pv.profile_axis.set("2.2")
    pv.draw_profile()
    assert "C.L.+2.2" in pv.status.cget("text")
    p = pv.cfg.station
    pv.section_sta.delete(0, "end"); pv.section_sta.insert(0, f"{p.start_station + 30:.2f}")
    pv.draw_section()
    pv.step_section(1)
    assert R_s(pv) == pytest.approx(35.0)
    pv.d3_floor.set(pv.d3_floor["values"][1])
    pv.d3_from.insert(0, f"{p.start_station:.2f}"); pv.d3_to.insert(0, f"{p.start_station + 20:.2f}")
    pv.draw_3d(keep_view=False)
    assert pv.mesh is not None and "3D 면" in pv.status.cget("text")
    pv.close()
    assert not pv.alive


def R_s(pv):
    from preview.preview_render import parse_section_s
    return parse_section_s(pv.section_sta.get(), pv.cfg)


def test_preview_errors_keep_previous_model(app, monkeypatch):
    box = _Box()
    monkeypatch.setattr("gui.preview_window.messagebox", box)
    app.on_preview()
    pv = app.preview
    eng = pv.engine
    set_entry(app, "length", "abc")
    assert pv.refresh() is False and pv.engine is eng and box.calls
    assert pv.status.cget("fg") == "#C62828"
    pv.plan_cut.delete(0, "end"); pv.plan_cut.insert(0, "99")
    pv.draw_plan()
    assert "내공 높이" in pv.status.cget("text")
    pv.close()


def test_preview_ground_plan_and_profile_outer_option(app, monkeypatch):
    """지상 평면(외부 EV 가 있을 때)과 종단 탭 외부 구조물 투영 선택"""
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    set_floors(app, 3)
    app.on_preview()
    pv = app.preview
    assert "지상" not in pv.plan_floor["values"]
    tab = app.elevator_tab
    tab.add_ext_ev(); tab.set_host(0, "본체 측벽 옆"); app.root.update()
    tab._vars[("ext", 0, "sta")].set(f"{float(app.entries['start_station'].get()) + 30:g}")
    cfg = pv.cfg
    tab._vars[("ext", 0, "ground_el")].set(f"{cfg.lv(30.0) - cfg.station.offset + cfg.station.height + 2.0:.3f}")
    app.on_preview()
    assert "지상" in pv.plan_floor["values"] and "지상" not in [v[:2] for v in pv.d3_floor["values"]]
    pv.plan_floor.set("지상")
    pv.draw_plan()
    assert pv.plan.key == ("plan", 4) and "GL+" in pv.status.cget("text")
    counts = {}
    real = pv.engine.build_profile_doc
    monkeypatch.setattr(pv.engine, "build_profile_doc", lambda off, outer="both": counts.setdefault(outer, real(off, outer)))
    pv.profile_axis.set("선형 중심 (C.L.)")
    for label, key in (("양쪽", "both"), ("왼쪽 (+t)", "left"), ("오른쪽 (−t)", "right"), ("없음", "none")):
        pv.profile_outer.set(label)
        pv.draw_profile()
        assert key in counts
    n = {k: len(d.modelspace().query('LWPOLYLINE[layer=="PROF_OUTER"]')) for k, d in counts.items()}
    assert n["both"] == n["left"] > 0 and n["right"] == n["none"] == 0
    monkeypatch.undo()
    pv.close()


# ===================================================== 미리보기에서 위치 선택
class _Ev:
    def __init__(self, ax, x, y, button=1):
        self.inaxes, self.xdata, self.ydata, self.button = ax, x, y, button


def test_pick_room_rect_and_door_from_preview(app, monkeypatch):
    from gui import pick_buttons as PB
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    rt = app.room_tab
    rt.add_room()
    base = float(app.entries["start_station"].get())
    PB.pick_room_rect(rt, 0)
    pv = app.preview
    assert pv.pick is not None and pv.nb.index(pv.nb.select()) == 0 and "첫 모서리" in pv.status.cget("text")
    # 마우스 이동: 커서 좌표·스냅 표시
    pv._on_motion(_Ev(pv.plan.ax, 30.04, 4.03))
    assert "STA" in pv.cursor_label.cget("text") and "격자" in pv.cursor_label.cget("text")
    pv._on_click(_Ev(pv.plan.ax, 30.04, 4.03))                # 격자 0.1 → (30.0, 4.0)
    assert pv.pick.points == [(pytest.approx(30.0), pytest.approx(4.0))]
    pv.command.insert(0, "@12, 5")                            # 명령줄 상대 좌표로 반대쪽 모서리
    pv.on_command()
    assert pv.pick is None
    it = rt.drafts.items[0]
    assert (float(it.sta0), float(it.sta1), float(it.t0), float(it.t1)) == pytest.approx((base + 30, base + 42, 4, 9))
    assert rt._vars[(0, "sta1")].get() == it.sta1
    assert any(r.s0 == pytest.approx(30.0) and r.t1 == pytest.approx(9.0) for r in pv.cfg.rooms)   # 반영 후 모델 갱신
    # 문: 가까운 변(+t)에 붙음
    rt.add_door(0)
    PB.pick_door(rt, 0, 0)
    pv.add_pick_point(35.0, 8.8)
    d = rt.drafts.items[0].doors[0]
    assert d.side == "+t 변 (왼쪽)" and float(d.center) == pytest.approx(base + 35.0)
    assert rt._combos[(0, "door", 0, "side")].get() == d.side
    app.preview.close()


def test_pick_path_and_cancel(app, monkeypatch):
    from gui import pick_buttons as PB
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    pt = app.passage_tab
    pt.add_passage()
    base = float(app.entries["start_station"].get())
    PB.pick_path(pt, 0, "출구통로")
    pv = app.preview
    p = pv.cfg.station
    face = p.width / 2 + p.wall_ts[0]
    pv._on_click(_Ev(pv.plan.ax, 80.0, face + 0.04))           # 부재 스냅: 외벽 바깥면
    assert pv.pick.points[0][1] == pytest.approx(face)
    pv.add_pick_point(80.0, face + 10.0)
    pv.add_pick_point(95.0, face + 10.0)
    pv._on_click(_Ev(pv.plan.ax, 0, 0, button=3))             # 오른쪽 클릭 = 끝
    vs = pt.drafts.items[0].vertices
    got = [float(c) for v in vs for c in (v.x, v.y)]
    assert got == pytest.approx([base + 80, face, base + 80, face + 10, base + 95, face + 10])
    assert vs[0].z == "" and vs[2].z == "0"
    assert len(pv.engine.passages.passage_packages) == 1
    # 취소
    PB.pick_path(pt, 0, "출구통로")
    pv.add_pick_point(10.0, face)
    pv.cancel_pick()
    assert pv.pick is None and "취소" in pv.status.cget("text") and len(pt.drafts.items[0].vertices) == 3
    pv.close()


def test_pick_point_tabs_fill_entries(app, monkeypatch):
    from gui import pick_buttons as PB
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    base = float(app.entries["start_station"].get())
    st = app.stair_tab
    st.add_stair()
    PB.pick_point(st, 0, "계단", 1, "sta_start")
    app.preview.command.insert(0, f"{base + 12:.2f}, 6.5")
    app.preview.on_command()
    assert float(st.drafts.items[0].sta_start) == pytest.approx(base + 12) and st.drafts.items[0].t_center == "6.5"
    assert len(app.preview.engine.stairs.stair_packages) == 1
    ot = app.opening_tab
    ot.add_opening()
    PB.pick_opening_rect(ot, 0)
    assert app.preview.pick is not None, app.preview.status.cget('text')
    app.preview.add_pick_point(100.0, -1.0)
    app.preview.add_pick_point(104.0, 2.0)
    o = ot.drafts.items[0]
    assert (float(o.sta_start), o.length, o.t_center, o.width) == (pytest.approx(base + 100), "4", "0.5", "3")
    app.preview.close()


def test_prop_tab_add_pick_copy_and_collect(app, monkeypatch, tmp_path):
    """비품 탭: 종류·층 골라 추가, 미리보기 위치 선택, 치수 펼치기, 복제·삭제, Config·프로젝트 파일"""
    from gui.prop_draft import ANGLES, KIND_CODES
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    tab = app.prop_tab
    base = float(app.entries["start_station"].get())
    tab.new_kind.current(KIND_CODES.index("TVM"))
    tab.new_floor.current(0)
    tab.pick_new()                                                       # 미리보기에서 고른 자리에 추가
    app.preview.command.insert(0, f"{base + 12:.2f}, 6.5")
    app.preview.on_command()
    it = tab.drafts.items[0]
    assert (it.kind, it.floor, float(it.sta), it.t) == ("TVM", 1, pytest.approx(base + 12), "6.5")
    tab.pick_position(0)
    app.preview.command.insert(0, f"{base + 15:.2f}, 6")
    app.preview.on_command()
    assert float(it.sta) == pytest.approx(base + 15) and it.t == "6"
    assert [e.name for e in app.preview.engine.props.elements] == ["발매기 1"]
    tab.toggle(0)
    tab._vars[(0, "v", "text")].set("표 사는 곳")
    tab._vars[(0, "angle")].set(ANGLES[3])
    tab._vars[(0, "name")].set("TVM-A")
    assert tab._titles[0].cget("text").strip() == "TVM-A"
    tab.copy_prop(0)
    assert len(tab.drafts.items) == 2 and tab.drafts.items[1].name == "" and tab.drafts.items[1].values["text"] == "표 사는 곳"
    tab._vars[(1, "sta")].set(f"{base + 30:.2f}")
    cfg = TkAdapter.collect_entries(app.entries)
    assert [(p.kind, p.angle, p.values["text"]) for p in cfg.props] == [("TVM", 270.0, "표 사는 곳")] * 2
    tab._combos[(1, "kind")].current(KIND_CODES.index("HYDRANT"))
    tab._combos[(1, "kind")].event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert tab.drafts.items[1].kind == "HYDRANT" and (1, "angle") not in tab._combos
    assert tab.body.winfo_reqwidth() <= app.root.winfo_width()
    st = app.collect_state()
    tab.remove_prop(0)
    assert [x.kind for x in tab.drafts.items] == ["HYDRANT"]
    app.apply_state(st)
    assert [x.kind for x in app.prop_tab.drafts.items] == ["TVM", "HYDRANT"] and app.prop_tab._vars[(0, "name")].get() == "TVM-A"
    app.preview.close()


def test_prop_tab_external_models(app, monkeypatch, tmp_path):
    """외부 모델 목록: 파일 등록·이름 바꾸면 비품도 따라감·삭제하면 코드 형상, 프로젝트 저장/열기(없는 파일 경고)"""
    from gui.prop_draft import CODE_SHAPE, KIND_CODES
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_prop_models import gltf
    path = gltf(tmp_path, "화분.glb")
    tab = app.prop_tab
    monkeypatch.setattr(tab, "ask_model_paths", lambda: (str(path),))
    tab.add_models()
    tab.add_models()
    assert tab.models.names() == ["화분", "화분 2"] and "면 12개" in tab._minfo[0].get()
    tab._mvars[(0, "scale")].set("0.4")
    assert "폭 0.80" in tab._minfo[0].get()
    tab.new_kind.current(KIND_CODES.index("MODEL_F"))
    tab.add_prop()
    tab.new_kind.current(KIND_CODES.index("BENCH"))
    tab.add_prop()
    assert [x.model for x in tab.drafts.items] == ["화분", ""]                    # 외부 모델 종류는 첫 모델
    c = tab._combos[(1, "model")]
    c.set("화분 2")
    c.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert tab.drafts.items[1].model == "화분 2"
    for text in ("나", "나무", "", "화분", "큰 나무"):                              # 치는 동안 비거나 겹쳐도 연결 유지
        tab._mvars[(1, "name")].set(text)
    assert tab.drafts.items[1].model == "큰 나무" and tab._combos[(1, "model")].get() == "큰 나무" and tab.drafts.items[0].model == "화분"
    tab.limit_var.set("10")
    tab._vars[(1, "sta")].set("1000")
    cfg = TkAdapter.collect_entries(app.entries)
    assert [(m.name, m.scale) for m in cfg.prop_models] == [("화분", 0.4), ("큰 나무", 1.0)] and cfg.prop_model_limit == 10
    st = app.collect_state()
    from gui.project_file import open_project, save_project
    save_project(tmp_path / "a.ssbim", st)
    tab.remove_model(1)
    assert tab.drafts.items[1].model == "" and tab._combos[(1, "model")].get() == CODE_SHAPE
    path.unlink()
    warns = app.apply_state(open_project(tmp_path / "a.ssbim"))
    assert len(warns) == 2 and app.prop_tab.limit_var.get() == "10" and "파일이 없습니다" in app.prop_tab._minfo[0].get()
    assert app.prop_tab._combos[(1, "model")].get() == "큰 나무"


def test_open_project_keeps_top_floor_of_props_and_tactile_paths(app, tmp_path):
    """층수가 화면과 다른 프로젝트를 열어도 맨 위층 비품·점자 경로의 층이 바뀌지 않음 (아래층으로 밀리던 결함)"""
    from gui.project_file import open_project, save_project
    from gui.prop_draft import new_draft
    from gui.tactile_draft import default_path
    st = app.collect_state()
    n = int(st.fields["floors"])
    st.fields["floors"] = str(n + 2)
    st.prop_drafts = [new_draft("BENCH", n + 2, 1000.0)]
    st.tactile_drafts = [default_path(n + 2, 1000.0, 3.0)]
    save_project(tmp_path / "a.ssbim", st)
    app.apply_state(open_project(tmp_path / "a.ssbim"))
    assert app.prop_tab.drafts.items[0].floor == n + 2 and app.tactile_tab.drafts.items[0].floor == n + 2
    assert app.prop_tab._combos[(0, "floor")].current() == n + 1


def test_annex_tab_and_room_zone(app, monkeypatch):
    """부속 박스 탭: 추가·위치 선택(STA·쪽), 실 탭 구역 = 박스 → 박스 좌표 실·문, Config·미리보기 모델"""
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    base = float(app.entries["start_station"].get())
    at = app.annex_tab
    at.add()
    app.root.update()
    it = at.drafts.items[0]
    at._combos[(0, "floor")].current(1)
    at._combos[(0, "floor")].event_generate("<<ComboboxSelected>>")
    at.pick(0)
    app.preview.command.insert(0, f"{base + 60:.2f}, -5")
    app.preview.on_command()
    assert float(it.sta) == pytest.approx(base + 60) and it.side == "오른쪽 (−t)" and it.floor == 2
    at._vars[(0, "name")].set("WC")
    at._vars[(0, "default_use")].set("복도")
    rt = app.room_tab
    rt.add_room()
    app.root.update()
    k = len(rt.drafts.items) - 1
    rt._combos[(k, "floor")].current(1)
    rt._combos[(k, "floor")].event_generate("<<ComboboxSelected>>")
    rt._combos[(k, "zone")].set("WC")
    rt._combos[(k, "zone")].event_generate("<<ComboboxSelected>>")
    app.root.update()
    for key, v in (("sta0", "0"), ("sta1", "5"), ("t0", "0"), ("t1", "3"), ("use", "화장실"), ("name", "남")):
        rt._vars[(k, key)].set(v)
    cfg = TkAdapter.collect_entries(app.entries)
    assert [a.name for a in cfg.annexes] == ["WC"] and cfg.annexes[0].rooms[0].s0 == 0.0 and cfg.rooms == [r for r in cfg.rooms if r.name != "남"]
    app.on_preview()
    assert app.preview.engine.annexes is not None, app.preview.status.cget("text")
    conv = app.annex_frame("WC")
    sub = app.preview.engine.cfg.annex_layouts()[0].sub
    import numpy as np
    p = conv((60.0, -12.0))
    assert np.allclose(sub.to_world(*p), app.preview.engine.cfg.to_world(60.0, -12.0), atol=1e-9)
    from gui import pick_buttons as PB
    PB.pick_room_rect(rt, k)                                                    # 미리보기 정거장 좌표 → 박스 좌표
    s_, t_ = app.preview.engine.cfg.to_station(*sub.to_world(1.0, -1.0))
    s2, t2 = app.preview.engine.cfg.to_station(*sub.to_world(4.0, 2.0))
    app.preview.add_pick_point(s_, t_)
    app.preview.add_pick_point(s2, t2)
    d = rt.drafts.items[k]
    assert (float(d.sta0), float(d.sta1), float(d.t0), float(d.t1)) == (pytest.approx(1.0, abs=1e-3), pytest.approx(4.0, abs=1e-3),
                                                                        pytest.approx(-1.0, abs=1e-3), pytest.approx(2.0, abs=1e-3))
    app.preview.close()


def test_pick_on_curved_alignment_uses_world_plan(app, monkeypatch):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from gui.preview_window import PreviewWindow
    from preview.pick import POINT, PickRequest
    from test_curved import curved_cfg
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    pv = PreviewWindow(app.root, curved_cfg)
    got = []
    assert pv.start_pick(PickRequest(POINT, 1, "점", got.append))
    cfg = pv.cfg
    assert pv._world
    x, y = cfg.to_world(57.0, 4.3)
    fs, ft = pv.to_st(x, y, fast=True)
    assert (fs, ft) == (pytest.approx(57.0, abs=0.02), pytest.approx(4.3, abs=0.02))
    pv._on_click(_Ev(pv.plan.ax, x, y))
    assert got and got[0][0] == (pytest.approx(57.0, abs=1e-6), pytest.approx(4.3, abs=1e-6))
    pv.close()


def test_pick_passage_by_clicks_with_ortho_builds_valid_passage(app, monkeypatch):
    """클릭만으로 통로 경로: 첫 점 = 외벽 바깥면 스냅, 직교 모드로 첫 구간이 본체에 직각 → 모델 생성 성공"""
    from gui import pick_buttons as PB
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    pt = app.passage_tab
    pt.add_passage()
    PB.pick_path(pt, 0, "출구통로")
    pv = app.preview
    p = pv.cfg.station
    face = p.width / 2 + p.wall_ts[pt.drafts.items[0].floor - 1]
    ax = pv.plan.ax
    assert pv._vars["ortho"].get()
    pv._on_click(_Ev(ax, 80.03, face + 0.05))
    pv._on_motion(_Ev(ax, 80.6, face + 12.04))                # 손이 조금 비뚤어도
    assert "직교 t" in pv.cursor_label.cget("text")
    pv._on_click(_Ev(ax, 80.6, face + 12.04))
    pv._on_click(_Ev(ax, 96.02, face + 12.5))
    pv._on_click(_Ev(ax, 0, 0, button=3))
    assert pv.pick is None and pv.last_error is None, pv.last_error
    pts = [(float(v.x) - p.start_station, float(v.y)) for v in pt.drafts.items[0].vertices]
    assert pts == [(pytest.approx(80.0), pytest.approx(face)), (pytest.approx(80.0), pytest.approx(face + 12.0)),
                   (pytest.approx(96.0), pytest.approx(face + 12.0))]
    assert len(pv.engine.passages.passage_packages) == 1
    pv.toggle_ortho()
    assert not pv._vars["ortho"].get() and "끔" in pv.status.cget("text")
    pv.close()


def test_stair_and_escalator_side_clear_fields(app):
    app.stair_tab.add_stair(); app.escalator_tab.add_escalator(); app.root.update()
    app.stair_tab._vars[(0, "side_clear")].set("0.3")
    app.escalator_tab._vars[(0, "side_clear")].set("0.2")
    app.escalator_tab._vars[(0, "t_center")].set("-6.5")          # 기본 위치는 기본 계단과 겹침
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.stairs[0].side_clear == 0.3 and cfg.escalators[0].side_clear == 0.2


def test_station_ground_el_field(app):
    """1.선형 탭 지표 EL: 비우면 없음(None), 값은 config 로, 프로젝트 상태로 저장·복원"""
    assert app.entries["ground_el"].get() == ""
    assert TkAdapter.collect_entries(app.entries).station.ground_el is None
    set_entry(app, "ground_el", "120.5")
    assert TkAdapter.collect_entries(app.entries).station.ground_el == 120.5
    st = app.collect_state()
    assert st.fields["ground_el"] == "120.5"
    set_entry(app, "ground_el", "")
    app.apply_state(st)
    assert app.entries["ground_el"].get() == "120.5"
    set_entry(app, "ground_el", "abc")
    with pytest.raises(ValueError, match="지표 EL"):
        TkAdapter.collect_entries(app.entries)


# ---------------- 점자블록 탭 ----------------
def test_tactile_tab_pick_path_collect_and_project_roundtrip(app, monkeypatch, tmp_path):
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    tt = app.tactile_tab
    assert tt.drafts.settings.enabled is True and tt.floor_count == 2
    tt._set_vars["edge_offset"].set("0.5")
    tt.add_path()
    tt.set_floor(0, 2)
    base = float(app.entries["start_station"].get())
    tt.pick_path(0)
    pv = app.preview
    pv.add_pick_point(30.0, 2.0)
    pv.add_pick_point(50.0, 2.0)
    pv.add_pick_point(50.0, -2.0)
    pv._on_click(_Ev(pv.plan.ax, 0, 0, button=3))               # 오른쪽 클릭 = 끝
    vs = tt.drafts.items[0].vertices
    assert [float(c) for v in vs for c in (v.x, v.y)] == pytest.approx([base + 30, 2, base + 50, 2, base + 50, -2])
    cfg = TkAdapter.collect_entries(app.entries)
    ts = cfg.tactile_settings
    assert ts.enabled and ts.edge_offset == 0.5 and ts.paths[0].floor == 2
    assert [c for p in ts.paths[0].points for c in p] == pytest.approx([30, 2, 50, 2, 50, -2])
    eng = pv.engine
    assert {e.name for e in eng.tactiles.elements} >= {"TB_B1F_WARN", "TB_B1F_GUIDE"}
    # 프로젝트 저장 → 새 프로젝트 → 다시 열기
    from gui.project_file import ProjectState
    st = app.collect_state()
    app.apply_state(ProjectState())
    assert app.tactile_tab.drafts.items == [] and app.tactile_tab._set_vars["edge_offset"].get() == "0.6"
    app.apply_state(st)
    assert app.tactile_tab._set_vars["edge_offset"].get() == "0.5"
    assert [(v.x, v.y) for v in app.tactile_tab.drafts.items[0].vertices] == [(v.x, v.y) for v in vs]
    assert app.tactile_tab._vars[(0, "v", 2, "y")].get() == "-2"


def test_platform_tab_train_section(app):
    pt = app.platform_tab
    assert pt.train_draft is app.entries["train_draft"] and pt.train_draft.enabled is True
    pt._train_vars["cars"].set("6")
    pt._train_vars["l_stop"].set(False)
    base = float(app.entries["start_station"].get())
    pt._train_vars["r_front"].set(f"{base + 150:g}")
    assert "6량 편성" in pt.train_info.get()
    cfg = TkAdapter.collect_entries(app.entries)
    ts = cfg.train_settings
    assert ts.enabled and ts.train.total_cars == 6 and [(s.track, s.front_s) for s in ts.stops] == [("R", pytest.approx(150.0))]
    from gui.project_file import ProjectState
    st = app.collect_state()
    app.apply_state(ProjectState())
    assert pt._train_vars["cars"].get() == "8" and pt._train_vars["l_stop"].get() is True
    app.apply_state(st)
    assert pt._train_vars["cars"].get() == "6" and pt.train_draft.l_stop is False


def test_platform_tab_psd_section(app):
    pt = app.platform_tab
    assert pt.psd_draft is app.entries["psd_draft"] and pt.psd_draft.enabled is True
    pt._psd_vars["edge_offset"].set("0.4")
    pt._psd_combo.set("없음")
    pt._psd_combo.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert pt.psd_draft.emergency == "없음" and "유닛 4.8m" in pt.psd_info.get()
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.psd_settings.enabled and cfg.psd_settings.edge_offset == 0.4 and cfg.psd_settings.emergency == ""
    from gui.project_file import ProjectState
    st = app.collect_state()
    app.apply_state(ProjectState())
    assert pt._psd_vars["edge_offset"].get() == "0.3" and pt._psd_combo.get() == "+s 쪽"
    app.apply_state(st)
    assert pt._psd_vars["edge_offset"].get() == "0.4" and pt.psd_draft.emergency == "없음"


def test_sign_tab_exits_follow_passages_and_roundtrip(app):
    st_tab = app.sign_tab
    assert st_tab.draft is app.entries["sign_draft"] and st_tab.draft.enabled is True
    add_passage(app, floor=2, vertices=[("184.45", "", ""), ("184.45", "25", "0")])
    app.passage_tab.drafts.items[-1].name = "EXA"
    st_tab.render_exits()
    st_tab._vars[("exit", "EXA", "number")].set("4")
    st_tab._vars[("exit", "EXA", "destinations")].set("가 / 나")
    st_tab._vars["kname"].set("검단3동")
    st_tab._vars["dest_l"].set("아라 방면")
    cfg = TkAdapter.collect_entries(app.entries)
    ss = cfg.sign_settings
    assert ss.enabled and ss.station.kname == "검단3동" and ss.dest_l == "아라 방면"
    assert [(e.passage, e.number, e.destinations) for e in ss.exit_info] == [("EXA", "4", "가\n나")]
    from gui.project_file import ProjectState
    state = app.collect_state()
    app.apply_state(ProjectState())
    assert st_tab._vars["kname"].get() == "정거장"
    app.apply_state(state)
    assert st_tab._vars["kname"].get() == "검단3동" and st_tab._vars[("exit", "EXA", "number")].get() == "4"


def test_passage_tab_branch_parent(app):
    pt = app.passage_tab
    add_passage(app, floor=2, vertices=[("184.45", "", ""), ("184.45", "30", "0")])
    add_passage(app, vertices=[("184.45", "", ""), ("174.45", "20", "0")])
    combo = pt._combos[(1, "parent")]
    assert list(combo.cget("values")) == ["본체", "EX1"]
    combo.set("EX1")
    combo.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert pt.drafts.items[1].parent == "EX1"
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.passages[1].parent == "EX1"
    lay = {l.name: l for l in cfg.passage_layouts()}["EX2"]
    assert lay.parent == "EX1" and lay.floor == 2
    combo.set("본체")
    combo.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert pt.drafts.items[1].parent == ""


def test_mouse_wheel_does_not_change_comboboxes(app):
    """스크롤하다가 콤보박스 값(분기·층 등)이 바뀌지 않도록 ttk 콤보박스 휠 바인딩을 지움"""
    assert app.root.bind_class("TCombobox", "<MouseWheel>") == ""
    pt = app.passage_tab
    add_passage(app, vertices=[("184.45", "", ""), ("184.45", "30", "0")])
    add_passage(app, vertices=[("184.45", "", ""), ("174.45", "20", "0")])
    combo = pt._combos[(1, "parent")]
    combo.event_generate("<MouseWheel>", delta=-120)
    app.root.update()
    assert combo.get() == "본체" and pt.drafts.items[1].parent == ""


def test_passage_tab_close_end_checkbox(app):
    pt = app.passage_tab
    add_passage(app, vertices=[("184.45", "", ""), ("184.45", "30", "0")])
    assert pt.drafts.items[0].close_end is False
    pt._vars[(0, "close_end")].set(True)
    assert pt.drafts.items[0].close_end is True
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.passages[0].close_end is True
    assert any(e.code == "S1_END" for e in cfg.passage_layouts()[0].elements)


def test_station_tab_widenings(app):
    st = app.station_tab
    assert st.widen_drafts is app.entries["widen_drafts"] and st.widen_drafts.items == []
    st.add_widening()
    base = float(app.entries["start_station"].get())
    st._widen_vars[(0, "s_start")].set(f"{base + 50:g}")
    st._widen_vars[(0, "s_end")].set(f"{base + 80:g}")
    st._widen_vars[(0, "floors")].set("B1F")
    combo = st._widen_vars[(0, "side")]
    combo.set("−t (오른쪽)")
    combo.event_generate("<<ComboboxSelected>>")
    kc = st._widen_vars[(0, "kind")]
    kc.set("벽체 두께")
    kc.event_generate("<<ComboboxSelected>>")
    app.root.update()
    cfg = TkAdapter.collect_entries(app.entries)
    (w,) = cfg.widenings
    assert (w.side, w.floors, w.s_start, w.s_end, w.amount) == (-1, [2], pytest.approx(50.0), pytest.approx(80.0), 2.0)
    assert w.kind == "wall"
    from gui.project_file import ProjectState
    state = app.collect_state()
    app.apply_state(ProjectState())
    assert st.widen_drafts.items == []
    app.apply_state(state)
    assert st._widen_vars[(0, "floors")].get() == "B1F" and st._widen_vars[(0, "side")].get() == "−t (오른쪽)"
    assert st._widen_vars[(0, "kind")].get() == "벽체 두께"


def test_widening_pick_floor_and_sta_from_preview(app, monkeypatch):
    """확폭 '선택': 지금 보는 평면 층에서 시작·끝 두 점 → 층·시작/끝 STA·쪽"""
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    st = app.station_tab
    st.add_widening()
    base = float(app.entries["start_station"].get())
    app.on_preview()
    pv = app.preview
    pv.plan_floor.set("B1F")                                    # 보고 있는 층 (선택 요청은 층을 바꾸지 않음)
    assert st.pick_widening(0)
    assert pv.plan_floor.get() == "B1F"
    pv.add_pick_point(80.0, -8.5)
    pv.add_pick_point(50.0, -8.6)                               # 두 번째 점에서 끝남 (s 순서와 상관없음)
    assert pv.pick is None
    v = st._widen_vars
    assert v[(0, "floors")].get() == "B1F" and float(v[(0, "s_start")].get()) == pytest.approx(base + 50.0)
    assert float(v[(0, "s_end")].get()) == pytest.approx(base + 80.0) and v[(0, "side")].get() == "−t (오른쪽)"
    assert st.widen_drafts.items[0].side == "−t (오른쪽)"
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.widenings[0].floors == [2] and cfg.widenings[0].side == -1


def test_line_pick_needs_different_sta():
    from preview.pick import LINE, PickRequest, PickSession
    got = []
    sess = PickSession(PickRequest(LINE, 0, "t", got.append))
    assert sess.add(10.0, 1.0) is False
    with pytest.raises(ValueError, match="STA"):
        sess.add(10.0, 3.0)
    assert sess.add(20.0, 1.0) is True
    sess.finish()
    assert got == [[(10.0, 1.0), (20.0, 1.0)]]


def test_preview_browser_3d_live(app, monkeypatch):
    """미리보기 '브라우저 3D (실시간)': 로컬 서버를 열고 지금 모델을 올림, 이후 갱신(F5)마다 새 버전"""
    from exporter import live_viewer
    monkeypatch.setattr("gui.preview_window.messagebox", _Box())
    monkeypatch.setattr(live_viewer, "_SHARED", None)
    app.on_preview()
    pv = app.preview
    url = pv.open_browser_3d(open_browser=False)
    lv = live_viewer.shared()
    try:
        assert url == lv.url and lv.running
        assert lv.wait(60) and lv.version == 0
        app.on_preview()
        assert lv.wait(60)
        import time
        for _ in range(100):
            if not lv._busy:
                break
            time.sleep(0.1)
        assert lv.version == 1
        for _ in range(20):
            app.root.update()
            time.sleep(0.05)
        assert pv.live_label.cget("text") == f"브라우저 3D v1 · {lv.url}"
    finally:
        lv.stop()


def test_tunnel_section_gui(app):
    """1.선형 탭 '본체 단면' = 터널 → 아치 제원으로 터널 정거장, 프로젝트 상태 저장·복원 (옛 파일 = 개착 박스)"""
    tab = app.station_tab
    assert app.entries["section"].get() == "개착 박스"
    assert TkAdapter.collect_entries(app.entries, validate=False).station.section == "box"
    tab._section_var.set("터널 (1-아치)")
    app.entries["tun_R1"].delete(0, "end")
    app.entries["tun_R1"].insert(0, "15")
    app.root.update()
    assert "내공 바닥 폭" in tab._section_info.get()
    st = TkAdapter.collect_entries(app.entries, validate=False).station
    assert st.section == "tunnel" and st.tunnel.R1 == 15.0
    state = app.collect_state()
    assert state.fields["section"] == "터널 (1-아치)" and state.fields["tun_R1"] == "15"
    tab._section_var.set("개착 박스")
    app.apply_state(state)
    assert app.entries["section"].get() == "터널 (1-아치)"
    old = copy.deepcopy(state)
    del old.fields["section"]
    app.apply_state(old)
    assert app.entries["section"].get() == "개착 박스"


def test_girder_input_in_opening_tab_and_project_file(app, monkeypatch, tmp_path):
    """오프닝 탭 '보강 거더': 자동 체크·폭·깊이 + 직접 입력 줄 → GirderSettings·GirderSpec (STA → s), 프로젝트 파일 저장·복원"""
    set_entry(app, "start_station", "100")
    tab = app.opening_tab
    tab._vars[("gs", "auto")].set(True)
    tab._vars[("gs", "depth")].set("0.7")
    tab.add_girder()
    app.root.update()
    for key, text in (("name", "GA"), ("sta0", "120"), ("t0", "-5"), ("sta1", "140"), ("t1", "-5"), ("depth", "0.8")):
        tab._vars[("g", 0, key)].set(text)
    app.root.update()
    cfg = TkAdapter.collect_entries(app.entries)
    assert cfg.girder_settings.auto and cfg.girder_settings.depth == pytest.approx(0.7)
    (g,) = cfg.girders
    assert (g.name, g.slab, g.s0, g.s1, g.t0, g.depth) == ("GA", 1, pytest.approx(20.0), pytest.approx(40.0), -5.0, 0.8)
    assert any(n == "GA" for n in (x.name for x in __import__("girders.girder_layout", fromlist=["x"]).layout_girders(cfg)))
    before = app.collect_state()
    path = str(tmp_path / "g.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    assert app.on_save() and app.on_new()
    assert tab.girders.items == [] and not tab.girders.settings.auto
    assert app.on_open(path)
    assert app.collect_state().key() == before.key()
    assert tab.girders.settings.auto and tab._vars[("g", 0, "sta1")].get() == "140"
    tab._vars[("g", 0, "t1")].set("-4")                                 # 사선 → 오류
    with pytest.raises(ValueError, match="s 방향"):
        TkAdapter.collect_entries(app.entries)


def test_ustair_input_in_stair_tab_and_project_file(app, monkeypatch, tmp_path):
    """계단 탭 '+ U자 계단': 층 범위·방향·둘째 런 쪽·첫 챌판 STA·치수 → UStairSpec (STA → s), 프로젝트 파일 저장·복원"""
    set_floors(app, 3)
    set_entry(app, "start_station", "100")
    tab = app.stair_tab
    tab.add_ustair()
    app.root.update()
    it = tab.ustairs.items[0]
    assert (it.lower_floor, it.upper_floor) == (1, 3)
    for key, text in (("name", "피난1"), ("sta_start", "120"), ("t_center", "-5"), ("width", "1.3")):
        tab._vars[("u", 0, key)].set(text)
    tab._combos[("u", 0, "turn")].set("오른쪽")
    tab._combos[("u", 0, "turn")].event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert "단" in tab._u_info[0][0].get()
    cfg = TkAdapter.collect_entries(app.entries, validate=False)
    (u,) = cfg.ustairs
    assert (u.name, u.lower_floor, u.upper_floor, u.turn, u.width) == ("피난1", 1, 3, -1, 1.3)
    assert u.s_start == pytest.approx(20.0) and u.t_center == -5.0
    assert (u.enclose, u.rail, u.wall_rail, u.front_len, u.vestibule_len) == (True, True, True, None, 2.0)   # GUI 기본 켬
    tab._vars[("u", 0, "wall_rail")].set(False)                          # 계단실 벽·난간 입력
    tab._vars[("u", 0, "front_len")].set("1.5")
    tab._vars[("u", 0, "vestibule_len")].set("0")
    tab._vars[("u", 0, "door_w")].set("1.0")
    app.root.update()
    assert "부속실" not in tab._u_info[0][0].get() and "가운데 난간" in tab._u_info[0][0].get()
    (u,) = TkAdapter.collect_entries(app.entries, validate=False).ustairs
    assert (u.wall_rail, u.front_len, u.vestibule_len, u.door_w) == (False, 1.5, 0.0, 1.0)
    before = app.collect_state()
    path = str(tmp_path / "u.ssbim")
    patch_files(monkeypatch, save_path=path, answer=False)
    assert app.on_save() and app.on_new() and tab.ustairs.items == []
    assert app.on_open(path)
    assert app.collect_state().key() == before.key()
    assert tab._vars[("u", 0, "sta_start")].get() == "120" and tab._combos[("u", 0, "turn")].get() == "오른쪽"
    assert tab._vars[("u", 0, "wall_rail")].get() is False and tab._vars[("u", 0, "front_len")].get() == "1.5"
