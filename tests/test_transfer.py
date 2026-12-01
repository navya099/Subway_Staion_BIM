"""다중 정거장 3단계: 환승통로 (떨어진 두 정거장을 잇는 통로 — 끝 꼭짓점 자동, 양 끝 측벽 개구부 자동)"""
import math
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifcopenshell
import pytest

from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from passages.passage_spec import STATION, PathVertex, TransferSpec


def two(gap=20.0, dz=0.0, b_walls=(1.0, 1.0)):
    """기준 정거장 왼쪽(+t)에 gap 떨어져 나란한 정거장 '기존' (B 의 −t 외벽 바깥면 = 기준 t 10 + gap), B 는 dz 높음"""
    main = StationProjectConfig()
    a = main.align
    off = 10.0 + gap + 6.0 + b_walls[0]
    th = main.theta_at(0.0)
    nx, ny = -math.sin(th), math.cos(th)
    al = AlignmentConfig(bp_station=0.0, bp_x=a.bp_x + nx * off, bp_y=a.bp_y + ny * off, bp_z=a.bp_z + dz,
                         ep_x=a.ep_x + nx * off, ep_y=a.ep_y + ny * off, ep_z=a.ep_z + dz)
    sp = StationParameters(start_station=20.0, length=150.0, width=12.0, floor_heights=[6.0, 6.0], wall_ts=list(b_walls))
    main.linked = [LinkedStation("기존", "full", StationProjectConfig(station=sp, align=al))]
    return main


def tr(path, floor=2, target="기존", target_floor=2, **kw):
    return TransferSpec(floor=floor, target=target, target_floor=target_floor,
                        path=[PathVertex(STATION, s, t, z) for s, t, z in path], **kw)


def _wall(eng, name):
    return next(w for pk in eng.walls.wall_packages for w in pk.walls if w.name == name)


def _vol(cfg, members):
    return sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in members)


def test_transfer_end_vertex_and_openings(tmp_path):
    cfg = two(20.0)
    cfg.transfers = [tr([(60.0, None, None), (60.0, 20.0, None)])]
    cfg.validate()
    B = cfg.linked[0].cfg
    (sp,) = cfg.transfer_passages
    assert sp.name == "TR1" and sp.transfer == "기존" and sp.end_ledge == 0.0
    (lay,) = cfg.passage_layouts()
    assert lay.transfer == "기존" and lay.plan_length == pytest.approx(20.0, abs=1e-9)
    ex, ey = B.to_world(40.0, -(6.0 + 1.0))                  # 끝 = B −t 외벽 바깥면, B s = 60 − 20
    assert (lay.vertices[-1].x, lay.vertices[-1].y) == (pytest.approx(ex), pytest.approx(ey))
    assert lay.vertices[-1].z == pytest.approx(B.lv(40.0) + B.station.floor_level(2))
    assert lay.wall_opening[3:5] == (pytest.approx(58.0), pytest.approx(62.0))
    assert B.induced_wall == [("신규 정거장_TR1", 2, -1, pytest.approx(38.0), pytest.approx(42.0), 6.0, 9.0, "PASSAGE")]
    eng = StationCADEngine(cfg)
    sub = eng.linked.stations[0].engine
    ref = StationCADEngine(two(20.0))
    ref_sub = ref.linked.stations[0].engine
    for e, r, c, nm in ((eng, ref, cfg, "WALL_B1F_R"), (sub, ref_sub, B, "WALL_B1F_L")):
        w = _wall(e, nm)
        assert [o.kind.name for o in w.openings] == ["PASSAGE"]
        assert _vol(c, _wall(r, nm).members) - _vol(c, w.members) == pytest.approx(4.0 * 3.0 * 1.0, rel=1e-9)
    out = eng.generate_ifc(str(tmp_path / "t.ifc"))
    f = ifcopenshell.open(out)
    names = {o.Name for o in f.by_type("IfcOpeningElement")}
    assert any("TR1" in n and "신규 정거장_TR1" not in n for n in names) and any("신규 정거장_TR1" in n for n in names)


def test_transfer_slope_ledge_and_errors():
    cfg = two(20.0, dz=0.8, b_walls=(1.5, 1.0))               # B 가 0.8 높고, B 아래층(1층) 벽이 0.5 두꺼움 → 턱
    cfg.transfers = [tr([(60.0, None, None), (60.0, 14.0, 0.0), (60.0, 24.0, None)])]
    cfg.validate()
    (sp,) = cfg.transfer_passages
    assert sp.end_ledge == pytest.approx(0.5)
    (lay,) = cfg.passage_layouts()
    zs = [v.z for v in lay.vertices]
    assert zs[2] == pytest.approx(zs[3]) and zs[3] - zs[1] == pytest.approx(0.8)    # 가운데 경사, 마지막 구간 수평 (자동)
    last = max(p.local["seg"] for p in lay.pieces())
    floor = [p for e in lay.elements if e.code.endswith("FLOOR") for p in e.pieces
             if p.local["seg"] == last and p.sect[0][1] < 0.0]
    L = math.hypot(lay.vertices[-1].x - lay.vertices[-2].x, lay.vertices[-1].y - lay.vertices[-2].y)
    assert floor and all(p.a1 == pytest.approx(L - 0.5) for p in floor)
    StationCADEngine(cfg)

    def err(transfers, match, **kw):
        c = two(20.0, **kw)
        c.transfers = transfers
        with pytest.raises(ValueError, match=match):
            c.validate()
    err([tr([(60.0, None, None), (60.0, 20.0, None)], target="")], "상대 정거장을 고르세요")
    err([tr([(60.0, None, None), (60.0, 20.0, None)], target="없음")], "'없음'")
    err([tr([(60.0, None, None), (60.0, 20.0, None)], target="신규 정거장")], "자기 자신")
    err([tr([(60.0, None, None), (60.0, 20.0, None)], target_floor=3)], "층수")
    err([tr([(60.0, None, None), (60.0, 31.0, None)])], "안쪽")                            # B 외벽 안
    err([tr([(60.0, None, None), (60.0, 20.0, 1.0)])], "수평")                             # 마지막 높이 ≠ 상대 FL
    err([tr([(15.0, None, None), (15.0, 20.0, None)])], "내공 길이")                       # B 개구부가 B 시점 밖
    alone = StationProjectConfig()
    alone.transfers = [tr([(60.0, None, None), (60.0, 20.0, None)])]
    with pytest.raises(ValueError, match="다른 정거장이 없습니다"):
        alone.validate()


def test_transfer_with_passages_names_and_paths():
    from gui.path_edit import PASSAGE, TRANSFER, collect_paths
    from gui.passage_draft import PassageDraft, PassageDrafts, VertexDraft
    from gui.transfer_draft import TransferDraft, TransferDrafts
    from passages.passage_spec import PassageSpec, station_path
    cfg = two(20.0)
    cfg.passages = [PassageSpec(floor=2, path=station_path([(100.0, -10.0, None), (100.0, -25.0, 0.0)]))]
    cfg.transfers = [tr([(60.0, None, None), (60.0, 20.0, None)], name="환승A")]
    cfg.validate()
    assert [l.name for l in cfg.passage_layouts()] == ["EX1", "환승A"]
    pd, td = PassageDrafts(), TransferDrafts()
    pd.items = [PassageDraft(vertices=[VertexDraft("100", "-10", ""), VertexDraft("100", "-25", "0")])]
    td.items = [TransferDraft(vertices=[VertexDraft("60", "", ""), VertexDraft("60", "20", "")], target="기존", target_floor="2")]
    paths = collect_paths(cfg, {"passage_drafts": pd, "transfer_drafts": td})
    assert [(p.kind, p.name, len(p.points)) for p in paths] == [(PASSAGE, "EX1", 2), (TRANSFER, "환승A", 2)]
    c2 = two(20.0)
    c2.passages = [PassageSpec(floor=2, name="X", path=station_path([(100.0, -10.0, None), (100.0, -25.0, 0.0)]))]
    c2.transfers = [tr([(60.0, None, None), (60.0, 20.0, None)], name="X")]
    with pytest.raises(ValueError, match="중복"):
        c2.validate()
    spec = td.items[0].to_spec("환승통로 1", 0.0)
    assert isinstance(spec, TransferSpec) and spec.target_floor == 2 and spec.path[-1].z is None


# ---------------------------------------------------------------------- GUI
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


def test_transfer_tab_gui(app, tmp_path):
    app.add_station()
    app.station_name_var.set("기존역")
    app.switch_station(0)
    tab = app.transfer_tab
    assert app.notebook.tab(18, "text") == "19.환승"
    tab.add_passage()
    it = tab.drafts.items[0]
    assert it.target == "기존역" and it.vertices[-1].z == ""
    assert tab._combos[(0, "target")].get() == "기존역"
    tab._vars[(0, "target_floor")].set("1")
    assert it.target_floor == "1"
    st = app.collect_state()
    assert st.transfer_drafts[0].target == "기존역"
    path = str(tmp_path / "t.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert app.on_open(path)
    assert app.transfer_tab.drafts.items[0].target == "기존역" and app.transfer_tab.drafts.items[0].target_floor == "1"


def test_transfer_end_junction_finish():
    """4단계 A: 상대 쪽 접합부 마감 — 시작 쪽과 같은 규칙 (바닥은 상대 구조 벽 안쪽 면까지, 상대 실 벽 마감은 통로 마감 개구부만 비움)"""
    from passages.passage_finish import FLOOR, room_wall_hole
    cfg = two(20.0)
    cfg.finish_settings.enabled = True
    B = cfg.linked[0].cfg
    B.finish_settings.enabled = True
    cfg.transfers = [tr([(60.0, None, None), (60.0, 20.0, None)])]
    cfg.validate()
    eng = StationCADEngine(cfg)
    (lay,) = cfg.passage_layouts()
    from passages.passage_finish import ceiling_fit, passage_finish_type
    ft = passage_finish_type(cfg, lay.spec)
    a = lay.spec.half_in
    Lp = lay.plan_length + 1.0 + 1.0                           # 기준 측벽 1.0 + 상대 측벽 1.0 (B2F 벽)
    assert eng.passage_finishes.element("TR1", FLOOR).volume == pytest.approx(2 * a * ft.floor_t * Lp, rel=1e-9)
    (op,) = B.induced_wall
    h = room_wall_hole(B, op)
    gap = ft.face - ft.wall_t
    top = op[5] + ft.ffl + ft.ceiling_h if (ft.ceiling and ceiling_fit(lay.spec, ft)[0]) else op[6]   # 천장이 안 들어가면 개구부 높이
    assert h == (pytest.approx(op[3] + gap), pytest.approx(op[4] - gap), op[5], pytest.approx(top))
