"""다중 정거장 4단계 B: 통로 안 계단 구간 (높이차가 큰 환승·출구통로 — 계단·칸막이벽·ESC, 박스는 출입구 규칙)"""
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.shape
import pytest

from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from helper.strip_member import part_faces
from passages.passage_spec import PassageSpec, station_path
from passages.passage_stair import StairSegmentSpec
from test_transfer import tr, two

UP = [(60.0, None, None), (60.0, 14.0, 0.0), (60.0, 36.0, 6.0), (60.0, 38.0, None)]
DOWN = [(60.0, None, None), (60.0, 14.0, 0.0), (60.0, 36.0, -6.0), (60.0, 38.0, None)]


def model(path=UP, dz=6.0, finish=False, **kw):
    cfg = two(30.0, dz=dz)
    cfg.finish_settings.enabled = finish
    cfg.linked[0].cfg.finish_settings.enabled = finish
    seg = StairSegmentSpec(segment=2, **kw)
    cfg.transfers = [tr(path, inner_width=6.0, inner_height=3.6, stairs=[seg])]
    return cfg


def ifc_world_volume(el):
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    return ifcopenshell.util.shape.get_volume(ifcopenshell.geom.create_shape(st, el).geometry)


@pytest.mark.parametrize("finish", [False, True])
def test_stair_segment_up_geometry_and_ifc(tmp_path, finish):
    cfg = model(finish=finish)
    cfg.validate()
    (lay,) = cfg.passage_layouts()
    (st,) = lay.stairs
    assert st.name == "TR1_ST2" and st.segment == 1 and not st.reversed
    assert not any(pc.local["seg"] == 1 for pc in lay.pieces())          # 계단 구간 = 일반 조각 없음
    z0, z1 = lay.vertices[1].z, lay.vertices[2].z
    assert st.stair.n_risers * st.stair.riser == pytest.approx(z1 - z0, rel=1e-9)      # 마감을 켜도 마감면 ~ 마감면 (같은 ffl)
    assert st.escalator.rise == pytest.approx(z1 - z0, rel=1e-9)
    assert st.roof_clear >= 2.3 - 1e-9                                    # 스텝 코 선 위 머리 높이 (ESC)
    # 앞뒤 통로와 이어짐: 바닥 상면·천장 하면 = 양 끝 통로 높이
    roof = next(p for p in st.box_parts if p.code == "ROOF")
    assert roof.strips[0].zb0 == pytest.approx(z0 + 3.6) and roof.strips[-1].zb1 == pytest.approx(z1 + 3.6)
    eng = StationCADEngine(cfg)
    (ent,) = [e for e in eng.entrances.entrances if e.name == "TR1_ST2"]
    assert ent.stair is not None and len(ent.escalators) == 1
    f = ifcopenshell.open(eng.generate_ifc(str(tmp_path / "s.ifc")))
    (asm,) = [a for a in f.by_type("IfcElementAssembly") if a.ObjectType == "PASSAGE_STAIR"]
    by_name = {e.Name: e for e in f.by_type("IfcElement")}
    assert f.by_type("IfcStair") and f.by_type("IfcTransportElement")
    for name, m in eng.entrances.strip_members(ent):                      # 체적: 공식 = 메쉬 = IFC
        if name.startswith("TR1_ST2_ESC_STEP"):
            continue
        formula = m.shape.volume
        mesh = sum(PM.mesh_volume(q) for q in part_faces(ent.frame, m))
        assert mesh == pytest.approx(formula, rel=1e-7, abs=1e-8)
        if name in by_name:
            assert ifc_world_volume(by_name[name]) == pytest.approx(formula, rel=1e-6, abs=1e-8)


def test_stair_segment_down_and_profile():
    from engine.path_profile import passage_profile_items
    cfg = model(path=DOWN, dz=-6.0, stair=True, escalator=False)
    cfg.validate()
    (lay,) = cfg.passage_layouts()
    (st,) = lay.stairs
    assert st.reversed and st.escalator is None and st.stair is not None
    assert st.frame.px == pytest.approx(lay.vertices[2].x) and st.frame.py == pytest.approx(lay.vertices[2].y)   # 원점 = 낮은 쪽
    eng = StationCADEngine(cfg)
    items = passage_profile_items(eng, "TR1", 0.0)
    xs = [p[0] for it in items if it.name.startswith("TR1_ST2_STAIR") for p in it.pts]
    seg0 = lay.segments[0].length
    assert xs and seg0 - 1e-6 <= min(xs) and max(xs) <= seg0 + lay.segments[1].length + 1e-6
    # 내려가는 구간: 펼친 X 가 클수록 낮음 (계단 첫 디딤판은 오른쪽 끝 쪽)
    zs = sorted((p for it in items if it.name.startswith("TR1_ST2_STAIR") for p in it.pts), key=lambda q: q[0])
    assert zs[0][1] > zs[-1][1]


def test_stair_segment_errors_and_exit_passage():
    def err(match, path=UP, dz=6.0, **kw):
        cfg = model(path=path, dz=dz, **kw)
        with pytest.raises(ValueError, match=match):
            cfg.validate()
    cfg = model()
    cfg.transfers[0].stairs[0].segment = 1
    with pytest.raises(ValueError, match="첫 구간"):
        cfg.validate()
    err("짧습니다", path=[(60.0, None, None), (60.0, 14.0, 0.0), (60.0, 20.0, 6.0), (60.0, 38.0, None)])
    err("좁습니다", escalator_zone=5.0)
    err("하나는", stair=False, escalator=False)
    cfg = model()
    cfg.transfers[0].inner_height = 2.2                                  # ESC 머리 높이 2.3 보다 낮음
    with pytest.raises(ValueError, match="머리 높이"):
        cfg.validate()
    cfg = model(path=[(60.0, None, None), (60.0, 14.0, 0.0), (60.0, 36.0, 0.2), (60.0, 38.0, None)], dz=0.2)
    with pytest.raises(ValueError, match="높이차"):
        cfg.validate()
    # 출구통로에도 (정거장 하나)
    from config.master_config import StationProjectConfig
    c = StationProjectConfig()
    c.passages = [PassageSpec(floor=2, inner_width=6.0, inner_height=3.6,
                              path=station_path([(100.0, -10.0, None), (100.0, -14.0, 0.0), (100.0, -36.0, 5.0), (100.0, -40.0, 5.0)]),
                              stairs=[StairSegmentSpec(segment=2, escalator_side=-1)])]
    c.validate()
    (lay,) = c.passage_layouts()
    assert [s.name for s in lay.stairs] == ["EX1_ST2"]
    StationCADEngine(c)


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


def test_stair_segment_gui(app, tmp_path):
    tab = app.passage_tab
    tab.add_passage()
    it = tab.drafts.items[0]
    it.vertices[1].z = "0"
    tab.add_vertex(0)
    tab.add_vertex(0)
    it.vertices[2].z = "5"
    it.vertices[3].z = "5"
    tab.add_stair(0)
    assert [s.segment for s in it.stairs] == ["2"]
    tab._vars[(0, "st", 0, "escalator")].set(False)
    assert it.stairs[0].escalator is False
    tab._vars[(0, "st", 0, "esc_count")].set("2")
    assert it.stairs[0].esc_count == "2"
    spec = it.to_spec("출구통로 1", 0.0)
    assert spec.stairs[0].segment == 2 and spec.stairs[0].escalator is False and spec.stairs[0].escalator_count == 2
    path = str(tmp_path / "s.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert app.on_open(path)
    sd = app.passage_tab.drafts.items[0].stairs[0]
    assert sd.segment == "2" and sd.escalator is False
    app.passage_tab.remove_stair(0, 0)
    assert app.passage_tab.drafts.items[0].stairs == []


@pytest.mark.parametrize("kw", [{}, dict(escalator_count=2), dict(stair=False, escalator_count=2), dict(path=DOWN, dz=-6.0, escalator=False)])
def test_stair_segment_finish_lights_and_multi_esc(tmp_path, kw):
    """계단 구간 실내 마감: 겹침 없음, 천장판이 앞뒤 통로 천장판과 같은 높이에서 이어짐, 천장 조명(조명만), 여러 대 ESC"""
    from elevators.ext_ev_overlap import _hit, _strip
    from entrances.entrance_data import EntranceFinishData
    from passages.passage_finish import CEILING, passage_finish_type
    cfg = model(finish=True, **kw)
    cfg.transfers[0].inner_width = 8.0
    for c in (cfg, cfg.linked[0].cfg):
        ft = c.finish_settings.for_room("통로", "")
        ft.light_s, ft.light_t, ft.diff_gap = 2.4, 2.4, 4.8
    cfg.validate()
    eng = StationCADEngine(cfg)
    ent = next(e for e in eng.entrances.entrances if e.name == "TR1_ST2")
    lay = ent.layout
    n_esc = kw.get("escalator_count", 1) if kw.get("escalator", True) else 0
    assert len(ent.escalators) == n_esc
    fin, other = [], []
    for name, m in eng.entrances.strip_members(ent):
        t0, t1 = m.t_range
        (fin if isinstance(m, EntranceFinishData) else other).extend(_strip(name, ent.frame, st, t0, t1) for st in m.shape.strips)
    assert fin and _hit(fin, other, 1e-3) is None
    ft = passage_finish_type(cfg, cfg.passage_layouts()[0].spec)
    (pl,) = cfg.passage_layouts()
    ceil = next(f for f in ent.finishes if f.code == "FIN_CEILING")
    strips = sorted(ceil.shape.strips, key=lambda s: s.s0)
    z_lo, z_hi = sorted((pl.vertices[1].z, pl.vertices[2].z))
    assert strips[0].zb0 == pytest.approx(z_lo + ft.ffl + ft.ceiling_h) and strips[-1].zb1 == pytest.approx(z_hi + ft.ffl + ft.ceiling_h)
    assert eng.passage_finishes.element("TR1", CEILING) is not None
    assert lay.fixtures and {f[0] for f in lay.fixtures} == {"LIGHT"}          # 조명만 (출입구와 같은 규칙)
    assert len([e for e in eng.corridor_fixtures.elements if e.host == "TR1_ST2"]) == len(lay.fixtures)
    # 바닥 마감 체적 = 평탄부 넓이 × 마감재 두께 (띠 공식)
    floors = [f for f in ent.finishes if f.kind == "FLOOR"]
    assert sum(f.shape.volume for f in floors) == pytest.approx(
        sum((s.s1 - s.s0) * (f.t_range[1] - f.t_range[0]) * ft.floor_t for f in floors for s in f.shape.strips), rel=1e-9)


def test_stair_segment_errors_multi_and_ceiling():
    cfg = model(escalator_count=3)                               # 계단 + ESC 3대 → 폭 6 에 안 들어감
    with pytest.raises(ValueError, match="좁습니다"):
        cfg.validate()
    cfg = model(escalator_count=7)
    with pytest.raises(ValueError, match="대수"):
        cfg.validate()
    cfg = model(finish=True)
    ft = cfg.finish_settings.for_room("통로", "")
    ft.ceiling_h = 2.2                                           # 천장 높이 < ESC 머리 높이 2.3
    with pytest.raises(ValueError, match="천장 높이"):
        cfg.validate()
