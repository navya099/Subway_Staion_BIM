"""다중 정거장 (환승 — 기존 노선 정거장): 붙은 정거장 모델·검사·출력, 화면 비의존 입력 변환, 편집 정거장 전환 GUI"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ifcopenshell
import ifcopenshell.util.element
import pytest

from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM


def _sub(al, **kw):
    p = dict(start_station=20.0, length=150.0, width=12.0, floor_heights=[6.0, 6.0])
    p.update(kw)
    return StationProjectConfig(station=StationParameters(**p), align=al)


def crossing(kind="full", depth=14.0):
    """기준 정거장 가운데(s = 100)를 직교로 지나는 깊은 정거장"""
    main = StationProjectConfig()
    mx, my = main.to_world(100.0, 0.0)
    th = main.theta_at(100.0) + math.pi / 2
    z = main.align.bp_z - depth
    al = AlignmentConfig(bp_station=0.0, bp_x=mx - math.cos(th) * 200, bp_y=my - math.sin(th) * 200, bp_z=z,
                         ep_x=mx + math.cos(th) * 200, ep_y=my + math.sin(th) * 200, ep_z=z)
    main.linked = [LinkedStation("기존", kind, _sub(al, start_station=100.0, length=200.0, floor_heights=[6.0]))]
    return main


def parallel(kind="full", gap=0.0):
    """기준 정거장 왼쪽(+t)에 나란히 붙은 정거장 (외벽 면 사이 gap)"""
    main = StationProjectConfig()
    a, p = main.align, main.station
    off = p.width / 2 + p.max_wall_t + 6.0 + 1.0 + gap
    th = main.theta_at(0.0)
    nx, ny = -math.sin(th), math.cos(th)
    al = AlignmentConfig(bp_station=0.0, bp_x=a.bp_x + nx * off, bp_y=a.bp_y + ny * off, bp_z=a.bp_z,
                         ep_x=a.ep_x + nx * off, ep_y=a.ep_y + ny * off, ep_z=a.ep_z)
    main.linked = [LinkedStation("기존", kind, _sub(al))]
    return main


# ====================================================================== 검사
def test_touching_ok_overlap_and_names_error():
    parallel(gap=0.0).validate()
    with pytest.raises(ValueError, match="본체가 겹칩니다"):
        parallel(gap=-0.05).validate()
    cfg = parallel()
    cfg.linked[0].name = ""
    with pytest.raises(ValueError, match="이름이 비어"):
        cfg.validate()
    cfg = parallel()
    cfg.linked[0].name = "신규 정거장"
    with pytest.raises(ValueError, match="중복"):
        cfg.validate()
    cfg = parallel()
    cfg.linked[0].kind = "x"
    with pytest.raises(ValueError, match="종류"):
        cfg.validate()
    cfg = parallel()
    cfg.linked[0].cfg.station.width = -1.0
    with pytest.raises(ValueError, match="정거장 기존"):
        cfg.validate()
    crossing(depth=14.0).validate()                          # 깊이가 떨어져 교차 — 겹침 없음
    with pytest.raises(ValueError, match="겹칩니다"):
        crossing(depth=0.0).validate()


def test_attached_structure_overlaps_other_station():
    from passages.passage_spec import PassageSpec, PathVertex
    cfg = parallel(gap=3.0)
    p = cfg.station
    cfg.passages = [PassageSpec(name="P1", floor=1, path=[PathVertex("station", 60.0, None, None), PathVertex("station", 60.0, 30.0, 0.0)])]
    with pytest.raises(ValueError, match="출구통로 P1"):
        cfg.validate()
    assert p.width > 0


# ====================================================================== 엔진·출력
@pytest.mark.parametrize("kind", ["full", "box"])
def test_engine_3d_ifc_buildings(kind, tmp_path):
    cfg = crossing(kind)
    eng = StationCADEngine(cfg)
    st = eng.linked.stations[0]
    sub = st.engine
    assert (hasattr(sub, "platform") and hasattr(sub, "columns")) == (kind == "full")
    faces = eng.build_3d_faces()
    alone = StationCADEngine(StationProjectConfig()).build_3d_faces()
    linked_faces = [f for pk in sub.walls.wall_packages for w in pk.walls for f in w.source_element]
    assert linked_faces and len(faces) > len(alone)
    out = eng.generate_ifc(str(tmp_path / "m.ifc"))
    f = ifcopenshell.open(out)
    bs = {b.Name: b for b in f.by_type("IfcBuilding")}
    assert set(bs) == {"지하철 정거장", "기존"}
    sts = {s.Name: ifcopenshell.util.element.get_aggregate(s) for s in f.by_type("IfcBuildingStorey")}
    assert sum(1 for b in sts.values() if b.Name == "기존") == 1
    # 붙은 정거장 벽: 그 정거장 층에 들어 있고 체적 = 메쉬
    import ifcopenshell.geom as G
    import numpy as np
    settings = G.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    walls = [w for pk in sub.walls.wall_packages for w in pk.walls]
    for w in walls[:3]:
        el = next(x for x in f.by_type("IfcWall") if x.Name == w.name and ifcopenshell.util.element.get_aggregate(
            ifcopenshell.util.element.get_container(x)).Name == "기존")
        sh = G.create_shape(settings, el)
        v = np.array(sh.geometry.verts).reshape(-1, 3)
        tri = np.array(sh.geometry.faces).reshape(-1, 3)
        vol = abs(sum(np.dot(v[a], np.cross(v[b], v[c])) for a, b, c in tri) / 6.0)
        mesh = sum(PM.mesh_volume(PM.mesh_faces(sub.cfg, m)) for m in w.members)
        assert vol == pytest.approx(mesh, rel=1e-6)
    eng.generate_web(str(tmp_path / "v.html"))
    eng.generate_dae(str(tmp_path / "m.dae"))


def test_section_profile_plan_of_linked():
    eng = StationCADEngine(parallel())
    sec = eng.linked.section_items(60.0)
    p = eng.cfg.station
    t_in = p.width / 2 + p.max_wall_t                         # 붙은 정거장 −t 벽 바깥면 = 기준 정거장 +t 벽 바깥면
    walls = [it for it in sec if "WALL" in it.name]
    assert min(min(u for u, _ in it.poly) for it in walls) == pytest.approx(t_in, abs=1e-6)
    assert max(max(u for u, _ in it.poly) for it in walls) == pytest.approx(t_in + 14.0, abs=1e-6)
    assert eng.linked.section_items(-30.0) == []                # 붙은 정거장 시점(STA 20) 앞
    # 평면: 같은 층(같은 표고) — 기준 정거장 층마다 붙은 정거장 같은 층 이름
    for n, lv in ((1, "B2F"), (2, "B1F")):
        items = eng.linked.plan_world_items(n, 2.0)
        assert any(it.label and lv in it.label[0] for it in items) and any(it.pts for it in items)
    doc = eng.build_plan_doc(floors=[1, 2])
    assert any("기존" in t.dxf.text for t in doc.modelspace().query("TEXT"))
    eng.build_section_doc([60.0])
    # 종단: 교차 정거장은 기준 종단면(선형 중심)에 단면(벽 두 개 + 슬래브)으로 나타남
    e2 = StationCADEngine(crossing())
    prof = e2.linked.profile_items(0.0)
    sub = e2.cfg.linked[0].cfg
    assert prof and all(abs(min(q[0] for q in it.poly) - 100.0) < 8.0 for it in prof)
    ws = [it for it in prof if "WALL" in it.name and it.hatch_layer]
    width = max(max(q[0] for q in it.poly) for it in ws) - min(min(q[0] for q in it.poly) for it in ws)
    assert width == pytest.approx(sub.station.width + 2 * sub.station.max_wall_t, abs=1e-6)
    e2.build_profile_doc([0.0])


def test_plan_floor_by_elevation():
    """기준 층 n 의 절단 표고가 붙은 정거장 어느 층에도 안 들면 그 정거장은 안 그림"""
    eng = StationCADEngine(crossing(depth=14.0))
    assert eng.linked.plan_world_items(1, 2.0) == [] and eng.linked.plan_world_items(2, 2.0) == []
    st = eng.linked.stations[0]
    z = st.cfg.lv(st.cfg.station.length / 2) - st.cfg.station.offset + 3.0
    assert eng.linked.floor_at(st, z) == (1, pytest.approx(3.0))


def test_web_viewer_element_index_includes_linked():
    from exporter.web_viewer import _element_index
    eng = StationCADEngine(parallel("box"))
    eng.build_3d_faces()
    names = {v[0] for v in _element_index(eng).values()}
    sub = eng.linked.stations[0].engine
    assert {f"기존/{w.name}" for pk in sub.walls.wall_packages for w in pk.walls} <= names
    assert {w.name for pk in eng.walls.wall_packages for w in pk.walls} <= names


# ====================================================================== 입력 (화면 비의존)
def test_project_state_round_trip_nested():
    from gui.project_file import ProjectState
    from gui.station_set import LinkedStationDraft
    a = ProjectState(fields={"length": "150"})
    st = ProjectState(fields={"length": "200"}, station_name="A역", stations=[LinkedStationDraft("B역", "box", a)])
    d = ProjectState.from_dict(st.to_dict())
    assert d.station_name == "A역" and d.stations[0].name == "B역" and d.stations[0].kind == "box"
    assert d.stations[0].state.fields["length"] == "150" and d.key() == st.key()
    bad = st.to_dict()
    bad["stations"][0]["kind"] = "?"
    with pytest.raises(ValueError, match="정거장 2"):
        ProjectState.from_dict(bad)


# ====================================================================== GUI
tk = pytest.importorskip("tkinter")


@pytest.fixture
def app(tmp_path):
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    a = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    root.update()
    yield a
    root.destroy()


def _set(app, key, text):
    e = app.entries[key]
    e.delete(0, "end")
    e.insert(0, str(text))


def _faces_key(cfg):
    return [tuple(round(c, 6) for p in (f.vtx0, f.vtx1, f.vtx2, f.vtx3) for c in p) for f in StationCADEngine(cfg).build_3d_faces()]


def test_state_entries_matches_screen(app):
    """저장된 상태에서 만든 설정 = 화면 입력으로 만든 설정 (편집하지 않는 정거장도 그대로)"""
    from gui.station_set import state_entries
    from gui.tk_adapter import TkAdapter
    app.stair_tab.add_stair()
    app.root.update()
    live = TkAdapter.collect_entries(app.entries)
    head = TkAdapter.collect_entries(state_entries(app._collect_live()))
    assert _faces_key(live) == _faces_key(head)


def test_station_switch_kind_save_open(app, tmp_path):
    from gui.tk_adapter import TkAdapter
    main_cfg = TkAdapter.collect_entries(app.entries)
    width0 = app.entries["width"].get()
    a, p = main_cfg.align, main_cfg.station
    k = app.add_station()
    assert k == 1 and app.cur == 1 and len(app.slots) == 2
    assert str(app.notebook.tab(1, "state")) == "normal"
    app.station_kind_combo.set("외곽만")
    app.station_kind_combo.event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert app.slots[1].kind == "box" and str(app.notebook.tab(1, "state")) == "disabled" and str(app.notebook.tab(13, "state")) == "normal"
    app.station_name_var.set("기존역")
    assert app.slots[1].name == "기존역" and "기존역" in app.station_combo.get()
    # 나란히 붙게: 선형을 +t 쪽으로 옮기고 내공 폭 12
    off = p.width / 2 + p.max_wall_t + 6.0 + p.max_wall_t
    th = main_cfg.theta_at(0.0)
    nx, ny = -math.sin(th), math.cos(th)
    for key, v in (("bp_x", a.bp_x + nx * off), ("bp_y", a.bp_y + ny * off), ("ep_x", a.ep_x + nx * off), ("ep_y", a.ep_y + ny * off),
                   ("width", 12.0), ("length", 170.0)):
        _set(app, key, f"{v:.6f}")
    cfg = app.build_config()
    assert cfg.name == "신규 정거장" and [(x.name, x.kind) for x in cfg.linked] == [("기존역", "box")]
    assert cfg.linked[0].cfg.station.width == 12.0 and cfg.station.width == p.width
    pv = app.build_config(preview=True)                       # 외곽만 정거장 편집 중 → 미리보기 기준은 신규 정거장
    assert pv.name == "신규 정거장"
    # 전환: 신규 정거장 입력 복원
    app.switch_station(0)
    assert app.entries["width"].get() == width0 and str(app.notebook.tab(1, "state")) == "normal"
    assert app.build_config().linked[0].cfg.station.width == 12.0
    # 저장 → 열기
    path = str(tmp_path / "multi.ssbim")
    assert app._save_to(path)
    assert not app.is_dirty()
    app.on_new()
    assert len(app.slots) == 1
    assert app.on_open(path)
    assert [s.name for s in app.slots] == ["신규 정거장", "기존역"] and app.slots[1].kind == "box" and not app.is_dirty()
    app.switch_station(1)
    assert app.entries["width"].get() == "12.000000" and app.is_dirty() is False
    # 미리보기 기준 = 편집 중인 상세 정거장
    app.set_station_kind("full")
    pv = app.build_config(preview=True)
    assert pv.name == "기존역" and pv.linked[0].name == "신규 정거장"
    assert app.on_delete_station(ask=False) and len(app.slots) == 1 and app.cur == 0
