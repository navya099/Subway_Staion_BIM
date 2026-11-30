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
    with pytest.raises(ValueError, match="승강장층"):        # 겹침 → 앞(기존) 정거장이 신규를 자름: 승강장층 절단은 아직 오류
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
    with pytest.raises(ValueError, match="승강장층"):        # 같은 깊이로 관통 → 기존이 신규를 자름 (승강장층 절단은 아직 오류)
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
    # 비스듬한 교차(50°): 붙은 정거장 +t 벽 단면 = 기준 선형 중심이 그 벽(t 6~7)을 지나는 구간
    e3 = StationCADEngine(_stacked())
    B = e3.cfg.linked[0].cfg
    prof = e3.linked.profile_items(0.0)
    wall = [it for it in prof if it.name == "WALL_1F_R"]
    lo, hi = min(it.u0 for it in wall), max(it.u1 for it in wall)
    ss = [s / 100.0 for s in range(8000, 12000)]
    inside = [s for s in ss if 6.0 <= B.to_station(*e3.cfg.to_world(s, 0.0))[1] <= 7.0]
    assert lo == pytest.approx(min(inside), abs=0.02) and hi == pytest.approx(max(inside), abs=0.02)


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


# ====================================================================== 2단계: 맞붙은 정거장 연결 개구부
def _wall_vol(cfg, w):
    return sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in w.members)


def test_wall_link_opening_cuts_both_walls():
    from config.station_link import LinkOpeningSpec
    cfg = parallel("box")
    cfg.link_openings = [LinkOpeningSpec(floor=1, side=1, s0=50.0, s1=58.0, z0=0.5, height=3.0)]
    cfg.validate()
    sub = cfg.linked[0].cfg
    assert len(sub.induced_wall) == 1
    name, n, sd, s0, s1, z0, z1, code = sub.induced_wall[0]
    assert (name, n, sd, code) == ("신규 정거장_LK1", 1, -1, "LINK")
    assert (s0, s1) == (pytest.approx(30.0, abs=1e-6), pytest.approx(38.0, abs=1e-6)) and (z0, z1) == (pytest.approx(0.5), pytest.approx(3.5))
    eng = StationCADEngine(cfg)
    ref = StationCADEngine(parallel("box"))
    for e0, e1, wname, t in ((ref, eng, "WALL_B2F_R", cfg.station.wall_t_at(1)),
                             (ref.linked.stations[0].engine, eng.linked.stations[0].engine, "WALL_B2F_L", sub.station.wall_t_at(1))):
        c = e1.cfg
        w0 = next(w for pk in e0.walls.wall_packages for w in pk.walls if w.name == wname)
        w1 = next(w for pk in e1.walls.wall_packages for w in pk.walls if w.name == wname)
        assert w1.openings and w1.openings[0].kind.code == "LINK"
        assert _wall_vol(c, w0) - _wall_vol(c, w1) == pytest.approx(8.0 * 3.0 * t, rel=1e-9)
    eng.generate_ifc(os.path.join(os.environ.get("TMP", "."), "_link_wall.ifc"))


def test_wall_link_needs_touching_station():
    from config.station_link import LinkOpeningSpec
    cfg = parallel("box", gap=2.0)
    cfg.link_openings = [LinkOpeningSpec(floor=1, side=1, s0=50.0, s1=58.0)]
    with pytest.raises(ValueError, match="맞닿은 다른 정거장 측벽이 없습니다"):
        cfg.validate()
    cfg = parallel("box")
    cfg.link_openings = [LinkOpeningSpec(floor=1, side=-1, s0=50.0, s1=58.0)]   # 반대쪽 벽 = 닿는 정거장 없음
    with pytest.raises(ValueError, match="맞닿은"):
        cfg.validate()
    cfg.link_openings = [LinkOpeningSpec(floor=1, side=1, s0=50.0, s1=58.0, height=99.0)]
    with pytest.raises(ValueError, match="내공 높이"):
        cfg.validate()


def _stacked():
    """평탄 기준 정거장 천장 위에 50° 로 맞닿아 지나는 정거장 + 기준 천장 오프닝"""
    from openings.opening_kind import OpeningKind
    from openings.opening_spec import OpeningSpec
    a0 = AlignmentConfig()
    main = StationProjectConfig(align=AlignmentConfig(bp_x=a0.bp_x, bp_y=a0.bp_y, bp_z=100.0, ep_x=a0.ep_x, ep_y=a0.ep_y, ep_z=100.0))
    p = main.station
    mx, my = main.to_world(100.0, 0.0)
    th = main.theta_at(100.0) + math.radians(50)
    sp = StationParameters(start_station=100.0, length=200.0, width=12.0, floor_heights=[6.0])
    z = 100.0 + p.height + sp.floor_t
    al = AlignmentConfig(bp_x=mx - math.cos(th) * 200, bp_y=my - math.sin(th) * 200, bp_z=z,
                         ep_x=mx + math.cos(th) * 200, ep_y=my + math.sin(th) * 200, ep_z=z)
    B = StationProjectConfig(station=sp, align=al)
    main.linked = [LinkedStation("기존", "box", B)]
    main.openings = [OpeningSpec(kind=OpeningKind.STAIR, s_start=96.0, length=8.0, t_center=5.0, width=4.0, slabs=[p.floors])]
    return main


def test_slab_opening_cuts_touching_station_exact_shape(tmp_path):
    from helper import trap_region as TR
    cfg = _stacked()
    cfg.validate()
    B = cfg.linked[0].cfg
    (name, no, poly), = B.induced_slab
    assert name == "신규 정거장_STAIR1" and no == 0
    # 다각형 = 기준 오프닝 네 모서리 (세계 좌표 같음), 넓이 8 × 4
    assert TR.area(TR.polygon(poly)) == pytest.approx(32.0, rel=1e-9)
    corners = [(96.0, 3.0), (104.0, 3.0), (104.0, 7.0), (96.0, 7.0)]
    for (s, t), q in zip(corners, poly):
        assert B.to_world(*q) == pytest.approx(cfg.to_world(s, t), abs=1e-6)
    eng = StationCADEngine(cfg)
    sub = eng.linked.stations[0].engine
    sl = next(x for pk in sub.slabs.slab_packages for x in pk.slabs if x.slab_no == 0)
    sp = B.station
    w = sp.width / 2 + sp.max_wall_t
    clipped = TR.area(TR.intersect(TR.polygon(poly), [TR.rect(-sp.max_wall_t, sp.length + sp.max_wall_t, -w, w)]))
    vol = sum(PM.mesh_volume(PM.mesh_faces(B, m)) for m in sl.members)
    assert sl.cut_traps and sl.shape.length * sl.shape.width * sl.shape.thickness - vol == pytest.approx(clipped * sp.floor_t, rel=1e-9)
    assert any(op.poly for op in sl.openings)
    # 기준 정거장 천장 슬래브도 뚫림 (자기 오프닝), 위·아래 구멍이 같은 자리: 오프닝 가운데 점이 두 슬래브 조각 밖
    x, y = cfg.to_world(100.0, 5.0)
    sb, tb = B.to_station(x, y)
    assert not any(TR.contains([(*PM.s_range(m), *(m.trap or (*PM.t_range(m), *PM.t_range(m))))], sb, tb) for m in sl.pieces)
    out = eng.generate_ifc(str(tmp_path / "s.ifc"))
    f = ifcopenshell.open(out)
    assert any(o.Name.startswith("OPEN_신규 정거장_STAIR1") for o in f.by_type("IfcOpeningElement"))
    eng.build_section_doc([100.0])
    eng.build_profile_doc([5.0])
    # 2D: 붙은 정거장 바닥 슬래브 횡단은 조각마다 (구멍 자리 비움)
    assert sub.slabs.section_items(sb)


def test_slab_opening_not_touching_does_nothing():
    cfg = _stacked()
    B = cfg.linked[0].cfg
    B.align.bp_z += 0.5
    B.align.ep_z += 0.5
    cfg.validate()
    assert B.induced_slab == []


def _tab_at(nb, x):
    try:
        return nb.index(f"@{x},8")
    except tk.TclError:
        return -1


def test_link_tab_gui(app, tmp_path):
    lt = app.link_tab
    lt.add()
    app.root.update()
    it = lt.drafts.items[0]
    base = float(app.entries["start_station"].get())
    lt._vars[(0, "sta0")].set(str(base + 40))
    lt._vars[(0, "sta1")].set(str(base + 46))
    lt._combos[(0, "side")].set("오른쪽 (−t)")
    lt._combos[(0, "side")].event_generate("<<ComboboxSelected>>")
    from gui.tk_adapter import TkAdapter
    cfg = TkAdapter.collect_entries(app.entries, validate=False)
    (sp,) = cfg.link_openings
    assert (sp.side, sp.s0, sp.s1, sp.height) == (-1, pytest.approx(40.0), pytest.approx(46.0), 3.0) and it.side == "오른쪽 (−t)"
    cfg.linked = [LinkedStation("x", "box", parallel(gap=2.0).linked[0].cfg)]
    with pytest.raises(ValueError, match="맞닿은"):
        cfg.validate()
    app.root.update()
    nb = app.notebook
    last = max(x for x in range(0, 1200, 2) if _tab_at(nb, x) == len(nb.tabs()) - 1)
    assert last < nb.winfo_width(), "탭 18개 머리가 창 폭 안에"
    path = str(tmp_path / "l.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert not app.link_tab.drafts.items
    app.on_open(path)
    assert app.link_tab.drafts.items[0].side == "오른쪽 (−t)"


# ====================================================================== 공유 슬래브 (위 정거장 바닥이 아래 천장 안으로 파고듦)
def _sunk(over=0.25, opening=False, angle=90.0):
    """평탄 기준 정거장 천장 위를 angle 로 지나는 정거장: 바닥 슬래브 하면이 기준 천장 상면보다 over 아래"""
    from openings.opening_kind import OpeningKind
    from openings.opening_spec import OpeningSpec
    a0 = AlignmentConfig()
    main = StationProjectConfig(align=AlignmentConfig(bp_x=a0.bp_x, bp_y=a0.bp_y, bp_z=100.0, ep_x=a0.ep_x, ep_y=a0.ep_y, ep_z=100.0))
    p = main.station
    mx, my = main.to_world(100.0, 0.0)
    th = main.theta_at(100.0) + math.radians(angle)
    sp = StationParameters(start_station=100.0, length=200.0, width=12.0, floor_heights=[6.0])
    z = 100.0 + p.height + sp.floor_t - over
    al = AlignmentConfig(bp_x=mx - math.cos(th) * 200, bp_y=my - math.sin(th) * 200, bp_z=z,
                         ep_x=mx + math.cos(th) * 200, ep_y=my + math.sin(th) * 200, ep_z=z)
    B = StationProjectConfig(station=sp, align=al)
    main.linked = [LinkedStation("기존", "box", B)]
    if opening:
        main.openings = [OpeningSpec(kind=OpeningKind.STAIR, s_start=96.0, length=8.0, t_center=5.0, width=4.0, slabs=[p.floors])]
    return main


def test_shared_slab_region_cut_and_fill():
    from helper import trap_region as TR
    cfg = _sunk(0.25)
    cfg.validate()                                            # 겹쳐도 오류 아님 (공유 슬래브)
    B = cfg.linked[0].cfg
    (fill,) = cfg.shared_fills
    area = (cfg.station.width + 2 * cfg.station.max_wall_t) * (B.station.width + 2 * B.station.max_wall_t)   # 90° 교차
    assert fill.upper is B and fill.lower is cfg and TR.area(fill.traps) == pytest.approx(area, rel=1e-6)
    assert [(n, no) for n, no, _ in B.shared_cut] == [("SHARED_신규 정거장", 0)] and cfg.shared_cut == []
    eng = StationCADEngine(cfg)
    (x,) = eng.linked.fills
    assert x.volume == pytest.approx(area * (B.station.floor_t - 0.25), rel=1e-6)
    sub = eng.linked.stations[0].engine
    sl = next(s for pk in sub.slabs.slab_packages for s in pk.slabs if s.slab_no == 0)
    vol = sum(PM.mesh_volume(PM.mesh_faces(B, m)) for m in sl.members)
    assert sl.shape.length * sl.shape.width * sl.shape.thickness - vol == pytest.approx(area * B.station.floor_t, rel=1e-6)
    assert not sl.openings                                    # 공유 영역은 개구부가 아님
    # 채움 윗면 = 위 FL, 아랫면 = 아래 천장 상면
    zs = sorted({round(p[2], 6) for f in x.solids[0] for p in f})
    assert zs == [pytest.approx(100.0 + cfg.station.height), pytest.approx(100.0 + cfg.station.height + B.station.floor_t - 0.25)]
    assert any(it.name == x.name for it in eng.linked.section_items(100.0))
    assert any(it.name == x.name for it in eng.linked.profile_items(0.0))


def test_shared_slab_ifc_and_opening(tmp_path):
    import ifcopenshell.geom as G
    import numpy as np
    from helper import trap_region as TR
    cfg = _sunk(0.25, opening=True)
    eng = StationCADEngine(cfg)
    B = cfg.linked[0].cfg
    assert [n for n, _, _ in B.induced_slab] == ["신규 정거장_STAIR1"]        # 겹쳐도 맞닿음 → 위 바닥 슬래브로 전달
    (x,) = eng.linked.fills
    area = TR.area(cfg.shared_fills[0].traps)
    full = (cfg.station.width + 2 * cfg.station.max_wall_t) * (B.station.width + 2 * B.station.max_wall_t)
    assert area == pytest.approx(full - 32.0, rel=1e-6)                     # 채움에서 오프닝 8 × 4 자리 비움
    assert x.volume == pytest.approx(area * (B.station.floor_t - 0.25), rel=1e-6)
    out = eng.generate_ifc(str(tmp_path / "f.ifc"))
    f = ifcopenshell.open(out)
    (el,) = [e for e in f.by_type("IfcSlab") if e.ObjectType == "SHARED_FILL"]
    assert ifcopenshell.util.element.get_aggregate(ifcopenshell.util.element.get_container(el)).Name == "기존"
    settings = G.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    sh = G.create_shape(settings, el)
    v = np.array(sh.geometry.verts).reshape(-1, 3)
    tri = np.array(sh.geometry.faces).reshape(-1, 3)
    assert abs(sum(np.dot(v[a], np.cross(v[b], v[c])) for a, b, c in tri) / 6.0) == pytest.approx(x.volume, rel=1e-6)


def test_shared_slab_limits():
    cfg = _sunk(0.0)                                          # 맞닿음 → 공유 아님
    cfg.validate()
    assert cfg.shared_fills == []
    cfg = _sunk(-0.5)                                         # 떨어짐
    cfg.validate()
    assert cfg.shared_fills == []
    cfg = _sunk(0.98)                                         # 천장 두께 1.0 − 0.05 넘음 → 공유 아님, 기존이 신규를 자름
    cfg.validate()
    assert cfg.shared_fills == [] and [c.name for c in cfg.cuts] == ["기존"]
    _sunk(0.3, angle=50.0).validate()


# ====================================================================== 관통 절단 (김포공항: 기존 정거장이 신규 정거장을 관통)
def _through(dz=6.5, angle=90.0, n=1, floors=(6.0, 6.0)):
    """기준 정거장 s = 100 을 angle 로 지나는 기존 정거장 (바닥 슬래브 하면 = 기준 FL + dz, 평탄)"""
    a0 = AlignmentConfig()
    main = StationProjectConfig(station=StationParameters(floor_heights=list(floors)),
                                align=AlignmentConfig(bp_x=a0.bp_x, bp_y=a0.bp_y, bp_z=100.0, ep_x=a0.ep_x, ep_y=a0.ep_y, ep_z=100.0))
    out = []
    for k in range(n):
        mx, my = main.to_world(100.0 + 40.0 * k, 0.0)
        th = main.theta_at(100.0) + math.radians(angle)
        sp = StationParameters(start_station=100.0, length=200.0, width=12.0, floor_heights=[6.0])
        z = 100.0 + dz + sp.floor_t
        al = AlignmentConfig(bp_x=mx - math.cos(th) * 200, bp_y=my - math.sin(th) * 200, bp_z=z,
                             ep_x=mx + math.cos(th) * 200, ep_y=my + math.sin(th) * 200, ep_z=z)
        out.append(LinkedStation(f"기존{k + 1}", "box", StationProjectConfig(station=sp, align=al)))
    main.linked = out
    return main


def _vol(cfg, members):
    return sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in members)


def test_cut_station_walls_slabs_columns():
    from helper import trap_region as TR
    cfg = _through(6.5)
    cfg.validate()                                            # 겹쳐도 오류 아님 (앞 정거장이 신규 정거장을 자름)
    (c,) = cfg.cuts
    assert c.name == "기존1" and c.z == pytest.approx(6.5) and cfg.linked[0].cfg.cuts == []
    assert TR.area(c.foot) == pytest.approx(14.0 * 20.0, rel=1e-9)            # 기존 외곽 폭 14 × 신규 외곽 폭 20
    assert sorted(c.bands) == [2] and TR.area(c.bands[2]) == pytest.approx(2 * 1.0 * 20.0, rel=1e-9)   # 1층 벽 윗면 6 ≤ 6.5
    ref = StationCADEngine(_through(30.0))                    # 높이가 떨어진 같은 배치 (안 자름)
    eng = StationCADEngine(cfg)
    walls = {w.name: w for pk in eng.walls.wall_packages for w in pk.walls}
    rwalls = {w.name: w for pk in ref.walls.wall_packages for w in pk.walls}
    h = 11.0 - 6.5
    for nm in ("WALL_B1F_L", "WALL_B1F_R"):
        assert rwalls[nm].pieces == []
        assert _vol(cfg, rwalls[nm].members) - _vol(cfg, walls[nm].members) == pytest.approx(16.0 * 1.0 * h, rel=1e-9)
    cw = walls["WALL_B1F_CUT_기존1"]
    assert _vol(cfg, cw.members) == pytest.approx(2 * 1.0 * 20.0 * h, rel=1e-9)
    assert "WALL_B2F_CUT_기존1" not in walls
    for nm in ("WALL_B2F_L", "WALL_B2F_R"):
        assert _vol(cfg, walls[nm].members) == pytest.approx(_vol(cfg, rwalls[nm].members), rel=1e-12)
    slabs = {s.name: s for pk in eng.slabs.slab_packages for s in pk.slabs}
    rslabs = {s.name: s for pk in ref.slabs.slab_packages for s in pk.slabs}
    roof = slabs["SLAB_B1F_ROOF"]
    assert roof.cut_traps and not roof.openings
    assert _vol(cfg, rslabs["SLAB_B1F_ROOF"].members) - _vol(cfg, roof.members) == pytest.approx(280.0 * 1.0, rel=1e-9)
    for nm in ("SLAB_B1F_MID", "SLAB_B2F_FLOOR"):             # 자르는 높이 아래
        assert slabs[nm].pieces == []
    cols = {pk.level: [k.name for k in pk.columns] for pk in eng.columns.column_packages}
    rcols = {pk.level: [k.name for k in pk.columns] for pk in ref.columns.column_packages}
    gone = set(rcols["B1F"]) - set(cols["B1F"])
    assert gone and cols["B2F"] == rcols["B2F"]
    for col in (k for pk in ref.columns.column_packages for k in pk.columns if k.name in gone):
        assert 92.0 - 0.5 < col.pos_x < 108.0 + 0.5              # 외곽 + 새 벽 자리 (s 92 ~ 108)
    # 2D: 횡단면은 절단 자리에서 1층(위) 벽이 자르는 높이 아래만, 새 벽은 평면에 사다리꼴 조각
    sec = [it for it in eng.walls.section_items(100.0) if it.name.startswith("WALL_B1F_L")]
    assert sec and max(max(it.vt0, it.vt1) for it in sec) == pytest.approx(100.0 + 6.5)
    plan = [it for it in eng.walls.plan_items(9.0) if it.name.startswith("WALL_B1F_CUT")]
    assert len(plan) >= 2


def test_cut_station_skew_and_slab_straddle():
    cfg = _through(10.5, angle=55.0)                          # 비스듬히, 자르는 높이가 천장 슬래브(11 ~ 12) 아래 0.5
    cfg.validate()
    (c,) = cfg.cuts
    eng = StationCADEngine(cfg)
    roof = next(s for pk in eng.slabs.slab_packages for s in pk.slabs if s.name == "SLAB_B1F_ROOF")
    assert roof.cut_traps and any(m.shape.thickness == pytest.approx(1.0) for m in roof.members)
    ws = [w for pk in eng.walls.wall_packages for w in pk.walls if w.name == "WALL_B1F_CUT_기존1"]
    assert ws and all(m.shape.height == pytest.approx(0.5) for m in ws[0].members)
    cfg = _through(11.5, floors=(6.0, 6.0, 6.0))              # 2·3층 사이 중간 슬래브(11 ~ 12) 두께 안 → 아래 0.5 남김
    cfg.validate()
    eng = StationCADEngine(cfg)
    mid = next(s for pk in eng.slabs.slab_packages for s in pk.slabs if s.name == "SLAB_B1F_MID")
    th = sorted({round(m.shape.thickness, 6) for m in mid.members})
    assert th == [0.5, 1.0]
    assert sorted(cfg.cuts[0].bands) == [2, 3]                # 2층 벽 윗면 12 > 11.5


def test_cut_station_order_and_limits(tmp_path):
    import ifcopenshell.geom as G
    import numpy as np
    cfg = _through(6.5, n=2)                                  # 기존1·기존2 가 따로 신규를 관통 (서로는 안 겹침)
    cfg.validate()
    assert [c.name for c in cfg.cuts] == ["기존1", "기존2"]
    with pytest.raises(ValueError, match="승강장층"):
        _through(3.0).validate()                              # 1층 내공까지 관통
    cfg = _through(6.5, angle=0.0)                            # 나란히 겹침 → 신규 정거장이 거의 다 잘림
    cfg.linked[0].cfg.station.length = 40.0
    cfg.validate()
    assert cfg.cuts
    # 신규 정거장이 앞이 되면 (GUI 미리보기: 순번 _rank) 기존이 잘림
    cfg = _through(6.5)
    cfg._rank, cfg.linked[0].cfg._rank = 0, 1
    with pytest.raises(ValueError, match="승강장층"):        # 기존(1층) 이 신규 바닥까지 관통 → 기존 승강장층 절단
        cfg.validate()
    cfg = _through(6.5)
    eng = StationCADEngine(cfg)
    out = eng.generate_ifc(str(tmp_path / "c.ifc"))
    f = ifcopenshell.open(out)
    (el,) = [e for e in f.by_type("IfcWall") if e.Name == "WALL_B1F_CUT_기존1"]
    settings = G.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    sh = G.create_shape(settings, el)
    v = np.array(sh.geometry.verts).reshape(-1, 3)
    tri = np.array(sh.geometry.faces).reshape(-1, 3)
    w = next(x for pk in eng.walls.wall_packages for x in pk.walls if x.name == el.Name)
    assert abs(sum(np.dot(v[a], np.cross(v[b], v[c])) for a, b, c in tri) / 6.0) == pytest.approx(_vol(cfg, w.members), rel=1e-6)


def test_cut_station_rooms_finishes():
    from helper import trap_region as TR
    from rooms.room_check import layout_rooms
    cfg = _through(6.5)
    cfg.finish_settings.enabled = True
    cfg.validate()
    lay = layout_rooms(cfg)
    (fl,) = [x for x in lay if x.floor == 2]
    rooms = fl.rooms
    area = sum(r.area for r in rooms)
    assert area == pytest.approx(200.0 * 18.0 - 16.0 * 18.0, rel=1e-9)
    assert len(rooms) == 2                                    # 잘린 자리로 기본 실이 둘로
    eng = StationCADEngine(cfg)
    assert eng.finishes is not None


def test_station_move_buttons(app):
    """정거장 줄 ▲▼ = 붙은 정거장 순서(시공 순서) 바꾸기, 신규 정거장(1번)은 고정"""
    assert str(app.station_up_btn["state"]) == "disabled" and str(app.station_down_btn["state"]) == "disabled"
    app.add_station()
    app.station_name_var.set("가")
    app.add_station()
    app.station_name_var.set("나")
    assert [s.name for s in app.slots] == ["신규 정거장", "가", "나"] and app.cur == 2
    assert str(app.station_up_btn["state"]) == "normal" and str(app.station_down_btn["state"]) == "disabled"
    app.station_up_btn.invoke()
    assert [s.name for s in app.slots] == ["신규 정거장", "나", "가"] and app.cur == 1
    assert app.station_name_var.get() == "나" and app.station_combo.get().startswith("2. 나")
    assert str(app.station_up_btn["state"]) == "disabled" and not app.move_station(-1)
    assert app.move_station(1) and [s.name for s in app.slots] == ["신규 정거장", "가", "나"] and app.cur == 2
    app.switch_station(0)
    assert not app.move_station(1) and str(app.station_down_btn["state"]) == "disabled"
    st = app.collect_state()
    assert [s.name for s in st.stations] == ["가", "나"]
