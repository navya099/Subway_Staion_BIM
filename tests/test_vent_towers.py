"""측벽·단부벽에서 나가는 덕트와 덕트 끝 탑 (통합환기수직구 2단계-2): 수직구 상부 박스 벽 개구부, 덕트 끝 넓힘, 칸을 나눈 끝 탑
(벽 두께 변화), 버림 콘크리트, 단부벽 환기구.

검증: 부재 체적 = 실무 치수 공식 = 3D 메쉬 = IFC, 무작위 점으로 본체·덕트·탑·마감 겹침 없음, 도면·오류·화면 입력·프로젝트 파일.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dataclasses
import json
import math

import ifcopenshell
import numpy as np
import pytest

from engine import outer_views as OV
from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from finishes.finish_layout import end_wall_holes
from helper import prism_member as PM
from passages.passage_spec import PathVertex, station_path
from test_curved import arc_cfg
from test_escalators import ifc_world_volume
from test_incline import _convex, _overlaps
from test_roof_exits import config as box_config
from test_roof_towers import frustum_ring, ring
from test_vent_shaft import HS, vent_cfg
from ventilations.vent_spec import EndTower, VentSpec
from walls.wall_shape_type import WallRole

FL = 60.0 + sum(HS[:4])                        # 상부 박스 층 FL
GL = 60.0 + sum(HS) + 5.4
H, FT, RT, WT = 4.7, 0.6, 0.5, 0.5             # 덕트 내공 높이 · 바닥 · 천장 · 벽
ZR = FL + H + RT                               # 덕트 천장 상면
TOP = GL + 0.5
BASE = dict(floor=5, cells=1, cell_width=3.5, cell_height=H, wall_t=WT, floor_t=FT, roof_t=RT, haunch_w=0.0, haunch_h=0.0, protrusion=0.5,
            lean_t=0.14, lean_ext=0.15)
A15 = math.radians(15.0)


def supply(align="left", side=1, **kw):
    """실무 #16 급기: 측벽에서 11.5m, 끝 9.4m 를 1.6 넓힘, 넓힌 쪽에 3.0 × 2.5 세 칸"""
    tw = EndTower(cells_u=[3.0, 3.0, 3.0], cells_v=[2.5], align=align, wide=1.6)
    f = side * (6.51 + 0.6)
    return VentSpec(path=station_path([(4.0, None, None), (4.0, f + side * 11.5, None)]), tower=tw, name="급기", **{**BASE, **kw})


def exhaust(turn=A15, wall="end", **kw):
    """실무 #16 배기: 단부벽에서 1.4m 뒤 15° 꺾여 7.5m, 2.0 × 3.5 세 칸"""
    d = 1.0 if wall == "end" else -1.0
    s0 = 12.6 if wall == "end" else -0.6
    p1 = (s0 + d * 1.4, 3.0)
    p2 = (p1[0] + d * 7.5 * math.cos(turn), p1[1] + 7.5 * math.sin(turn))
    tw = EndTower(cells_u=[2.0, 2.0, 2.0], cells_v=[3.5], align="center")
    return VentSpec(path=station_path([(0.0, 3.0, None), (*p1, 0), (*p2, None)]), wall=wall, tower=tw, name="배기", **{**BASE, **kw})


def cfg_with(*vents, finish=False, rooms=False):
    cfg = vent_cfg(stair=False, rooms=rooms, finish=finish)
    cfg.station.ground_el = GL
    cfg.vents = list(vents)
    return cfg


def tower_ring(w, d, tt=0.25, wt=0.4):
    z1 = GL - 1.0
    z0 = z1 - 0.3
    return ring(w, d, wt) * (z0 - ZR) + ring(w, d, tt) * (TOP - z0) + frustum_ring(w, d, tt, wt, 0.3)


def by_kind(vt):
    out = {}
    for e in vt.elements:
        out[e.kind.value] = out.get(e.kind.value, 0.0) + e.volume
    return out


def check_mesh_ifc(eng, tmp_path):
    f = ifcopenshell.open(eng.generate_ifc(tmp_path / "v.ifc"))
    ifc = {x.Name: x for x in f.by_type("IfcSlab") + f.by_type("IfcWall") + f.by_type("IfcAirTerminal")}
    for vt in eng.vents.vents:
        for e in vt.elements + vt.grills:
            assert sum(PM.mesh_volume(p.faces()) for p in e.pieces) == pytest.approx(e.volume, rel=1e-6), e.name
            assert ifc_world_volume(ifc[e.name]) == pytest.approx(e.volume, rel=1e-6), e.name
    return f


# ====================================================================== 실무 치수
@pytest.mark.parametrize("align,side", [("left", 1), ("right", 1), ("left", -1)])
def test_supply_duct_volumes(tmp_path, align, side):
    eng = StationCADEngine(cfg_with(supply(align, side)))
    vt, = eng.vents.vents
    k = by_kind(vt)
    area = 1.6 * 4.5 + 9.9 * 6.1                                       # 끝 벽 앞까지 외곽 (좁은 부분 1.6 + 넓은 부분)
    assert k["FLOOR"] == pytest.approx(area * FT, rel=1e-9)
    assert k["ROOF"] == pytest.approx((area - 3 * 3.0 * 2.5) * RT, rel=1e-9)
    assert k["WALL"] == pytest.approx((11.5 + 11.5 + 1.6) * WT * H, rel=1e-9)            # 두 벽 + 넓힘 계단 벽
    assert k["END_WALL"] == pytest.approx(WT * 6.1 * (FT + H + RT), rel=1e-9)
    assert k["LEAN"] == pytest.approx(0.14 * ((1.6 - 0.15) * 4.8 + (9.9 + 0.15 + WT + 0.15) * 6.4), rel=1e-9)
    assert k["TOWER_WALL"] == pytest.approx(tower_ring(9.4, 2.5) + 2 * 0.2 * 2.5 * (TOP - ZR), rel=1e-9)
    assert len(vt.grills) == 3 and vt.grill_at_shaft
    assert max(p.z_range[1] for e in vt.elements + vt.grills for p in e.pieces) == pytest.approx(TOP)
    lay, = eng.cfg.vent_layouts()
    uv = [(side * (t - side * 7.11), s) for s, t in (eng.cfg.to_station(*q[:2], extend=True) for e in vt.elements if e.code.startswith("T_")
                                                     for p in e.pieces for q in p.footprint())]
    left = 1 if align == "left" else -1                                # 진행방향 왼쪽: +t 로 나가면 −s
    far = [-side * left * (s - 4.0) for _, s in uv]
    assert max(far) == pytest.approx(1.75 + 1.6 + 0.4) and max(u for u, _ in uv) == pytest.approx(11.5 + 0.4)
    # 상부 박스 측벽: 칸 개구부만큼 줄어듦
    walls = sum(x.volume() for x in eng.shaft.elements if x.kind == "WALL")
    full = ((12.0 + 1.2) * (13.02 + 1.2) - 12.0 * 13.02) * 5.6
    assert walls == pytest.approx(full - 3.5 * H * 0.6, rel=1e-9)
    check_mesh_ifc(eng, tmp_path)


@pytest.mark.parametrize("wall,turn", [("end", A15), ("start", -A15), ("end", -A15)])
def test_exhaust_duct_volumes(tmp_path, wall, turn):
    eng = StationCADEngine(cfg_with(exhaust(turn, wall)))
    vt, = eng.vents.vents
    k = by_kind(vt)
    assert k["FLOOR"] == pytest.approx(4.5 * 8.9 * FT, rel=1e-9)                          # 연귀는 재료를 더하지 않음
    assert k["ROOF"] == pytest.approx((4.5 * 8.9 - 3 * 2.0 * 3.5) * RT, rel=1e-9)
    assert k["WALL"] == pytest.approx(2 * 8.9 * WT * H, rel=1e-9)
    assert k["TOWER_WALL"] == pytest.approx(tower_ring(6.4, 3.5) + 2 * 0.2 * 3.5 * (TOP - ZR), rel=1e-9)
    op, = eng.cfg.vent_layouts()[0].end_openings
    assert op[2] == ("END" if wall == "end" else "START") and op[3:7] == pytest.approx((1.25, 4.75, sum(HS[:4]), sum(HS[:4]) + H))
    walls = sum(x.volume() for x in eng.shaft.elements if x.kind == "WALL")
    assert walls == pytest.approx(((12.0 + 1.2) * (13.02 + 1.2) - 12.0 * 13.02) * 5.6 - 3.5 * H * 0.6, rel=1e-9)
    check_mesh_ifc(eng, tmp_path)


def solids(eng):
    cfg = eng.cfg
    M = [(e.name, _convex(p.faces())) for vt in eng.vents.vents for e in vt.elements + vt.grills for p in e.pieces]
    M += [(x.name, _convex(p.world_faces(cfg))) for x in eng.shaft.elements for p in x.pieces]
    M += [(o.name, _convex(f)) for o in [s for pk in eng.slabs.slab_packages for s in pk.slabs]
          + [w for pk in eng.walls.wall_packages for w in pk.walls] for f in _chunks_of(cfg, o)]
    return M


def test_no_overlap():
    """급기·배기(헌치 포함)와 수직구 본체: 무작위 점이 두 부재에 들지 않음"""
    eng = StationCADEngine(cfg_with(supply(haunch_w=0.2, haunch_h=0.2), exhaust(haunch_w=0.2, haunch_h=0.2)))
    M = solids(eng)
    rng = np.random.default_rng(3)
    n = 60000
    boxes = [((-4, 9), (6.0, 20.5)), ((11.5, 23.5), (-1.0, 8.5))]
    for (s0, s1), (t0, t1) in boxes:
        P = np.array([(*eng.cfg.to_world(s, t), z) for s, t, z in zip(rng.uniform(s0, s1, n), rng.uniform(t0, t1, n), rng.uniform(FL - 1.0, TOP + 0.1, n))])
        owner, bad = _overlaps(M, P)
        assert not bad and (owner >= 0).sum() > 2000


def test_haunch_keeps_cells_open():
    """칸이 붙은 벽에는 헌치가 없음 (천장 개구부를 막지 않음)"""
    lay, = cfg_with(supply(haunch_w=0.3, haunch_h=0.3)).vent_layouts()
    roof = next(e for e in lay.elements if e.code == "D1_ROOF")
    tri = [p for p in roof.pieces if len(p.sect) == 3]
    assert sorted((round(p.a0, 6), round(p.a1, 6)) for p in tri) == [(0.0, 2.1), (0.0, 11.5)]


def test_thin_and_plain_tower_walls():
    """지표 부근 두께가 없으면 한 두께, 토피가 얕으면 처음부터 얇은 벽"""
    a = supply()
    a.tower.top_wall_t = None
    va = by_kind(StationCADEngine(cfg_with(a)).vents.vents[0])["TOWER_WALL"]
    assert va == pytest.approx((ring(9.4, 2.5, 0.4) + 2 * 0.2 * 2.5) * (TOP - ZR), rel=1e-9)
    b = supply()
    b.tower.thin_depth = 20.0
    vb = by_kind(StationCADEngine(cfg_with(b)).vents.vents[0])["TOWER_WALL"]
    assert vb == pytest.approx((ring(9.4, 2.5, 0.25) + 2 * 0.2 * 2.5) * (TOP - ZR), rel=1e-9)


# ====================================================================== 개착 정거장 단부벽
def test_open_cut_end_wall(tmp_path):
    """개착 정거장 종점 단부벽 (구배 20‰, 마감): 벽 조각·IFC 개구부·실 벽 마감 개구부, 2련 + 수직구"""
    cfg = box_config(finish=True, ev=False, grade=20.0)
    cfg.roof_exits, cfg.stairs, cfg.escalators = [], [], []
    cfg.vents = [VentSpec(floor=1, wall="end", cells=2, cell_width=2.0, cell_height=3.0, path=station_path([(0.0, 5.0, None), (70.0, 5.0, 0), (70.0, 5.0, None)]))]
    eng = StationCADEngine(cfg)
    wall = next(w for pk in eng.walls.wall_packages for w in pk.walls if w.role == WallRole.END)
    full = wall.shape.length * wall.shape.width * wall.shape.height
    assert len(wall.openings) == 2
    got = sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in wall.members)
    assert got == pytest.approx(full - 2 * 2.0 * 3.0 * 0.8, rel=1e-6)
    holes = end_wall_holes(cfg, 1, "END", False)
    assert sorted(h[:2] for h in holes) == [pytest.approx((2.8, 4.8)), pytest.approx((5.2, 7.2))]
    f = check_mesh_ifc(eng, tmp_path)
    assert len([o for o in f.by_type("IfcOpeningElement") if "VS1_C" in o.Name]) == 2
    fin = [e for e in eng.finishes.all_elements() if e.name.endswith("_WALL")]
    assert fin
    n = 40000
    rng = np.random.default_rng(1)
    P = np.array([(s, t, z) for s, t, z in zip(rng.uniform(58.0, 60.0, n), rng.uniform(2.9, 4.7, n), rng.uniform(0.3, 2.9, n))])
    for e in fin:                                                     # 개구부 자리(s 58 ~ 60)에 벽 마감 없음
        for p in e.pieces:
            s0, s1 = PM.s_range(p)
            t0, t1 = PM.t_range(p)
            if s1 > 59.0:
                z0 = PM.z_off(cfg, p)
                m = (P[:, 0] > s0) & (P[:, 0] < s1) & (P[:, 1] > t0) & (P[:, 1] < t1) & (P[:, 2] > z0) & (P[:, 2] < z0 + p.shape.height)
                assert not m.any(), e.name


def test_curved_side_and_end_towers():
    """곡선(R 300) 개착 정거장: 측벽·단부벽 모두 접합면에서 직각, 메쉬 = 체적"""
    cfg = arc_cfg(300.0)
    st = cfg.station
    k = st.floors
    st.ground_el = cfg.lv(100.0) - st.offset + st.height + 6.0
    base = dict(floor=k, cells=1, cell_width=3.0, cell_height=3.0, haunch_w=0.0, haunch_h=0.0, protrusion=0.5)
    tw = EndTower(cells_u=[2.0, 2.0], cells_v=[2.5], align="left")
    th = cfg.theta_at(st.length)
    x, y = cfg.to_world(st.s_outer(k)[1], 0.0)
    a = VentSpec(path=station_path([(60.0, None, None), (60.0, 25.0, None)]), tower=tw, name="A", **base)
    b = VentSpec(path=[PathVertex("station", 0.0, 0.0, None), PathVertex("world", x + 8 * math.cos(th), y + 8 * math.sin(th),
                                                                         cfg.lv(st.s_outer(k)[1]) - st.offset + st.floor_level(k))],
                 wall="end", tower=tw, name="B", **base)
    cfg.vents = [a, b]
    eng = StationCADEngine(cfg)
    for vt in eng.vents.vents:
        for e in vt.elements + vt.grills:
            assert sum(PM.mesh_volume(p.faces()) for p in e.pieces) == pytest.approx(e.volume, rel=1e-6)
    assert [len(vt.grills) for vt in eng.vents.vents] == [2, 2]


# ====================================================================== 도면 · 오류 · 화면
def test_drawings():
    eng = StationCADEngine(cfg_with(supply(), exhaust()))
    cfg = eng.cfg
    G = OV.ground_floor(cfg)
    assert OV.has_ground(cfg)
    ground = OV.plan_outer_items(eng, G, 2.0)
    assert any("T_WALL" in x.name for x in ground) and not any("FLOOR" in x.name for x in ground)
    body = eng.vents.plan_items(0.0, floor=5)
    assert body and not any("_T_" in x.name for x in body)                          # 덕트 층 평면에는 탑 벽 없음
    sec = eng.vents.section_items(2.0)
    assert any("T_MID" in x.name for x in sec) and max(max(z for _, z in x.pts) for x in sec) == pytest.approx(TOP)
    assert any(x.name.startswith("배기") for x in OV.profile_outer_items(eng, OV.OUTER_BOTH))


def bad(match, vent=None, cfg=None):
    with pytest.raises(ValueError, match=match):
        (cfg or cfg_with(vent)).validate()


def tw(v, **kw):
    v.tower = dataclasses.replace(v.tower, **kw)
    return v


def test_errors():
    bad("원형 구간", dataclasses.replace(supply(), floor=4))
    c = cfg_with(supply())
    c.station.ground_el = None
    bad("지표 EL", cfg=c)
    bad("1련 덕트", supply(cells=2, cell_width=1.5))
    bad("왼쪽이나 오른쪽", tw(supply(), align="center"))
    bad("덕트 넓힘", tw(supply(), wide_len=11.4))
    bad("넓힌 길이\\(5m\\)보다 깁니다", tw(supply(), wide_len=5.0))
    bad("끝 탑.*보다 짧습니다", tw(exhaust(), cells_u=[2.5, 2.5, 2.5]))
    bad("덕트 내공 폭", tw(supply(), cells_v=[5.2]))
    bad("덕트 외곽 밖", tw(supply(), wall_t=0.7, wide_len=11.0, cells_u=[3.0, 3.0]))
    bad("지표 부근 벽", tw(supply(), top_wall_t=0.5))
    bad("칸 사이 벽", tw(supply(), part_t=0.0))
    bad("진행방향 칸", tw(supply(), cells_u=[]))
    bad("자리", tw(supply(), align="up"))
    bad("윗면", supply(roof_t=6.7))
    bad("붙는 벽", dataclasses.replace(supply(), wall="top"))
    v = exhaust()
    v.path[0] = PathVertex("station", 0.0, None, None)
    bad("첫 꼭짓점 t", v)
    v = exhaust()
    v.path[0] = PathVertex("station", 0.0, 5.5, None)
    v.path[1] = PathVertex("station", 14.0, 5.5, 0)
    bad("단부벽 오프닝", v)
    v = supply()
    v.path = station_path([(4.0, None, None), (4.0, 18.61, 0), (4.0, 18.61, 6.0)])
    bad("수평 덕트", v)
    bad("서로 겹칩니다", cfg=cfg_with(supply(), dataclasses.replace(supply(), name="둘")))


def test_gui(tmp_path):
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이 없음")
    root.withdraw()
    from gui.gui_app import StationBIMApp
    from gui.project_file import ProjectState
    try:
        app = StationBIMApp(root, recent_file=str(tmp_path / "r.json"), watch=False)
        tab = app.vent_tab
        tab.add_vent()
        it = tab.drafts.items[0]
        assert it.to_spec("환기구", 0.0).tower is None
        tab._vars[(0, "tower")].set(True)
        it.tower = True
        tab.render()
        for k, v in (("cells", "1"), ("tw_cells_u", "3, 3, 3"), ("tw_wide", "1.6"), ("lean_t", "0.14")):
            tab._vars[(0, k)].set(v)
        it.wall, it.tw_align = "종점 단부벽", "오른쪽"
        assert "수직 구간을 빼세요" in tab._info_vars[0][0].get()
        sp = it.to_spec("환기구", 0.0)
        assert sp.wall == "end" and sp.tower == EndTower(align="right", wide=1.6) and sp.lean_t == 0.14
        d = json.loads(json.dumps(app.collect_state().to_dict(), ensure_ascii=False))
        app.apply_state(ProjectState.from_dict(d))
        assert app.vent_tab.drafts.items[0].to_spec("환기구", 0.0) == sp
        app.vent_tab.drafts.items[0].tw_cells_u = ""
        with pytest.raises(ValueError, match="진행방향 칸"):
            app.vent_tab.drafts.items[0].to_spec("환기구", 0.0)
    finally:
        root.destroy()
