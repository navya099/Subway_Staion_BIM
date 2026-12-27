"""지붕 위 환기탑 · U자 계단 지상 출구 (통합환기수직구 2단계-1): 천장 슬래브 개구부, 벽 두께 변화(쐐기), 옆으로 옮긴 아래 방,
이웃 구조물과 함께 쓰는 벽, 계단 도착 높이·머리 높이, 그릴.

검증: 부재 체적 = 공식 = 3D 메쉬 = IFC, 무작위 점으로 지붕 위 구조물·계단·난간·마감·슬래브 겹침 없음, 함께 쓰는 벽에 틈 없음,
구배·곡선 정거장, 도면·오류, 화면 입력·프로젝트 파일.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dataclasses

import ifcopenshell
import numpy as np
import pytest

from engine import outer_views as OV
from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from helper import prism_member as PM
from helper.strip_member import part_faces
from openings.opening_kind import OpeningKind
from openings.opening_spec import OpeningSpec
from rooftowers.tower_spec import RoofTowerSpec
from stairs.ustair_spec import SurfaceExit
from test_escalators import ifc_world_volume
from test_incline import _convex, _overlaps
from test_roof_exits import config as box_config
from test_vent_shaft import HS, vent_cfg

ROOF = 60.0 + sum(HS)                          # 천장 슬래브 상면 EL
GL = ROOF + 5.4
CS = [2.86, 3.0, 2.86]                          # 실무 #16 본선환기구 칸
W = sum(CS) + 0.4


def tower_cfg(stair=True, vent=True, finish=False, surface=None, **kw):
    """실무 #16 배치: 계단 둘레 벽과 환기구 아래 방이 벽을 함께 씀 (계단실 t −4.59 ~ −1.65, 아래 방 바깥면 t = −1.65)"""
    cfg = vent_cfg(stair=stair, rooms=False, finish=finish)
    cfg.station.ground_el = GL
    if stair:
        cfg.ustairs[0].surface = surface or SurfaceExit()
    if vent:
        cfg.roof_towers = [dataclasses.replace(RoofTowerSpec(name="본선환기", s=6.0, t=0.0, cells_s=CS, cells_t=[2.5], shift=4.4, shift_axis="t"), **kw)]
    return cfg


def frustum_ring(w, d, tt, wt, h):
    """바깥면이 얇은 벽(tt) → 두꺼운 벽(wt) 으로 벌어지는 쐐기 고리: ∫ (외곽(x) − 얇은 외곽) dz"""
    k = wt - tt
    a, b = w + 2 * tt, d + 2 * tt
    return h * ((a + b) * k + 4.0 * k * k / 3.0)


def ring(w, d, t):
    return (w + 2 * t) * (d + 2 * t) - w * d


# ====================================================================== 환기탑
@pytest.mark.parametrize("shift,axis", [(0.0, "s"), (4.4, "t"), (-4.4, "t"), (2.0, "s")])
def test_vent_tower_volumes(tmp_path, shift, axis):
    cfg = tower_cfg(stair=False, shift=shift, shift_axis=axis)
    if axis == "s" and shift:
        cfg.roof_towers[0] = dataclasses.replace(cfg.roof_towers[0], s=4.0, cells_s=[3.0], cells_t=[2.0, 2.5], shift=5.0)
    sp = cfg.roof_towers[0]
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    x, = e.roof_towers.towers
    w = sum(sp.cells_s) + 0.2 * (len(sp.cells_s) - 1)
    d = sum(sp.cells_t) + 0.2 * (len(sp.cells_t) - 1)
    cells = sum(sp.cells_s) * sum(sp.cells_t)
    part = w * d - cells
    top = GL + 0.5
    vol = {el.code: el.volume for el in x.elements}
    base = ROOF
    if shift:
        base = ROOF + 2.9
        cw, cd = (w + 5.0, d) if axis == "s" else (w, d + abs(shift))
        rooms = (w + 5.0) * sum(sp.cells_t) if axis == "s" else sum(sp.cells_s) * cd
        assert vol["CHAMBER_WALL"] == pytest.approx((ring(cw, cd, 0.4) + cw * cd - rooms) * 2.5, rel=1e-9)
        assert vol["CHAMBER_ROOF"] == pytest.approx(((cw + 0.8) * (cd + 0.8) - cells) * 0.4, rel=1e-9)
        sc = x.layout.cells[0]
        assert min(c[2] for c in x.layout.cells) == pytest.approx(-d / 2 + (shift if axis == "t" else 0.0)) and sc is not None
    assert vol["WALL_1"] == pytest.approx((ring(w, d, 0.4) + part) * (GL - 1.3 - base), rel=1e-9)
    assert vol["WALL_2"] == pytest.approx((ring(w, d, 0.25) + part) * (top - GL + 1.3), rel=1e-9)
    assert vol["TAPER"] == pytest.approx(frustum_ring(w, d, 0.25, 0.4, 0.3), rel=1e-9)
    grills = [el for el in x.elements if el.kind == "GRILL"]
    assert len(grills) == len(sp.cells_s) * len(sp.cells_t)
    assert all(p.z_range == pytest.approx((top - 0.1, top)) for g in grills for p in g.pieces)
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "v.ifc"))
    by = {o.Name: o for c in ("IfcWall", "IfcSlab", "IfcAirTerminal") for o in f.by_type(c)}
    for el in x.elements:
        assert sum(PM.mesh_volume(p.faces()) for p in el.pieces) == pytest.approx(el.volume, rel=1e-6), el.name
        assert ifc_world_volume(by[el.name]) == pytest.approx(el.volume, rel=1e-6), el.name
    asm, = [a for a in f.by_type("IfcElementAssembly") if a.ObjectType == "VENT_TOWER"]
    assert asm.Name == sp.name and len(asm.IsDecomposedBy[0].RelatedObjects) == len(x.elements)
    # 천장 슬래브: 칸마다 개구부 (옮기기 전 자리)
    roof = next(s for pk in e.slabs.slab_packages for s in pk.slabs if s.name.endswith("ROOF"))
    assert roof.net_volume == pytest.approx((13.2 * 14.22 - cells) * 0.6, rel=1e-9)
    assert {o.name for o in cfg.all_openings()} == {f"{sp.name}_{k}" for k in range(1, len(grills) + 1)}


def test_thin_wall_cases():
    x = lambda **kw: tower_cfg(stair=False, shift=0.0, **kw)
    for kw, codes in ((dict(top_wall_t=None), {"WALL"}), (dict(top_wall_t=0.4), {"WALL"}), (dict(taper_h=0.0), {"WALL_1", "WALL_2"}),
                      (dict(thin_depth=5.2), {"WALL"}), (dict(grill=False), {"WALL_1", "WALL_2", "TAPER"})):
        cfg = x(**{"grill": False, **kw})
        cfg.validate()
        lay, = cfg.roof_tower_layouts()
        assert {p.code for p in lay.parts} == codes, kw
        if kw.get("thin_depth"):                                                       # 토피가 얕으면 처음부터 얇은 벽
            assert lay.parts[0].thick == 0.25


# ====================================================================== 계단 지상 출구
@pytest.mark.parametrize("finish", [True, False])
def test_surface_stair(tmp_path, finish):
    cfg = tower_cfg(vent=False, finish=finish, surface=SurfaceExit(arrive_dz=0.04, wall_dz=0.2))
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    st, sp = cfg.station, cfg.ustairs[0]
    assert sp.upper_floor == 6 and st.level_name(6) == "지상"
    last = cfg.ustair_layouts()[-1]
    assert last.lower_floor == 5 and [x.lower_floor for x in cfg.ustair_layouts()] == [2, 3, 4, 5]
    lo = 60.0 + last.finish_base if finish else ROOF - HS[4]                                  # 시작면(마감이면 마감면) ~ 도착
    assert lo + last.n_risers * last.riser == pytest.approx(GL + 0.04)
    op = last.opening                                                                  # 천장 슬래브: 층 계단참까지 계단실 전체
    assert op.s_start == pytest.approx(sp.s_start - sp.front) and op.s_end == pytest.approx(last.s_range[1])
    x, = e.roof_towers.towers
    assert (x.name, x.object_type) == ("US1_지상", "STAIR_EXIT")
    w, d = op.length, op.width
    vol = {el.code: el.volume for el in x.elements}
    assert vol == pytest.approx({"WALL_1": ring(w, d, 0.4) * (GL - 1.3 - ROOF), "WALL_2": ring(w, d, 0.25) * 1.5,
                                 "TAPER": frustum_ring(w, d, 0.25, 0.4, 0.3), "LANDING": sp.front * d * 0.2}, rel=1e-9)
    assert x.element("LANDING").pieces[0].z_range == pytest.approx((GL - 0.16, GL + 0.04))
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "s.ifc"))
    by = {o.Name: o for c in ("IfcWall", "IfcSlab") for o in f.by_type(c)}
    for el in x.elements:
        assert ifc_world_volume(by[el.name]) == pytest.approx(el.volume, rel=1e-6)
    guard = [p for p in last.railing if p.group == "GUARD_TOP" and p.code == "POST"]
    assert guard and all(s.zb0 == pytest.approx(GL + 0.04) for p in guard for s in p.strips)     # 난간 기둥은 도착 슬래브 위
    cfg.validate()                                                                     # 두 번 검증해도 같음
    assert len(cfg.ustair_layouts()) == 4


def test_exit_gap():
    cfg = tower_cfg(vent=False, surface=SurfaceExit(arrive_dz=0.1, wall_dz=1.1, exit_w=1.2))
    cfg.validate()
    x, = cfg.roof_tower_layouts()
    w, d = cfg.ustair_layouts()[-1].opening.length, cfg.ustairs[0].well_width
    v = {p.code: sum(q.volume for q in p.pieces) for p in x.parts}
    assert v["WALL_2"] == pytest.approx(ring(w, d, 0.25) * 2.4 - 1.2 * 0.25 * 1.0, rel=1e-9)     # 앞 벽: 도착 바닥 위로 비움
    assert v["WALL_1"] == pytest.approx(ring(w, d, 0.4) * (GL - 1.3 - ROOF), rel=1e-9)


# ====================================================================== 함께 쓰는 벽 · 겹침
def _members(cfg, e):
    us = e.stairs.all_stairs()
    M = [(p.name, _convex(q)) for s in us for p in s.parts for q in part_faces(cfg, p)]
    M += [(x.name, _convex(q)) for s in us for x in s.finishes + s.railings for q in part_faces(cfg, x)]
    M += [(s.name, _convex(fc)) for pk in e.slabs.slab_packages for s in pk.slabs for m in s.members for fc in _chunks_of(cfg, m)]
    M += [(el.name, _convex(p.faces())) for x in e.roof_towers.towers for el in x.elements for p in el.pieces]
    return M


@pytest.mark.parametrize("finish", [True, False])
def test_shared_wall_no_overlap_no_gap(finish):
    cfg = tower_cfg(finish=finish)
    e = StationCADEngine(cfg)
    assert [x.name for x in e.roof_towers.towers] == ["본선환기", "US1_지상"]
    M = _members(cfg, e)
    op = cfg.ustair_layouts()[-1].opening
    assert op.t_hi == pytest.approx(-1.65)
    rng = np.random.default_rng(3)
    c = np.array([cfg.to_world(s, t) for s in (-0.8, 12.8) for t in (-7.3, 7.3)])
    a, b = c.min(axis=0), c.max(axis=0)
    n = 150000
    P = np.column_stack([rng.uniform(a[0], b[0], n), rng.uniform(a[1], b[1], n), rng.uniform(ROOF - 1.0, GL + 1.5, n)])
    owner, bad = _overlaps(M, P)
    assert not bad, bad[:5]
    # 계단실과 환기구 사이: 계단실 안쪽 면에서 0.25 는 어느 높이에서나 콘크리트 (아래 = 환기구 벽, 위 = 계단 둘레 벽)
    k = 20000
    s, t = rng.uniform(op.s_start, op.s_end, k), rng.uniform(op.t_hi + 0.001, op.t_hi + 0.249, k)
    Q = np.array([(*cfg.to_world(x, y), z) for x, y, z in zip(s, t, rng.uniform(ROOF + 0.001, GL + 0.199, k))])
    owner, bad = _overlaps(M, Q, 1e-7)                                                 # 작은 여유 = 조각 경계 점도 안쪽으로
    assert not bad and (owner >= 0).all()
    assert {M[i][0].split("_")[0] for i in set(owner.tolist())} == {"본선환기", "US1"}


def test_shared_wall_direct_tower():
    """옮기지 않은 탑 두 개가 한 벽을 함께 씀: 쐐기 자리도 틈 없이 뒤 구조물 벽이 이어받음"""
    cfg = vent_cfg(stair=False, rooms=False, finish=False)
    cfg.station.ground_el = GL
    a = RoofTowerSpec(name="A", s=6.0, t=-2.0, cells_s=[3.0], cells_t=[2.0], grill=False)
    cfg.roof_towers = [a, dataclasses.replace(a, name="B", t=-1.0 + 0.4 + 1.0, rise=0.8)]      # B 속 t −0.6 ~ 1.4
    e = StationCADEngine(cfg)
    M = [(el.name, _convex(p.faces())) for x in e.roof_towers.towers for el in x.elements for p in el.pieces]
    rng = np.random.default_rng(4)
    k = 20000
    Q = np.array([(*cfg.to_world(x, y), z) for x, y, z in zip(rng.uniform(4.51, 7.49, k), rng.uniform(-0.999, -0.601, k),
                                                              rng.uniform(ROOF + 0.001, GL + 0.499, k))])
    owner, bad = _overlaps(M, Q, 1e-7)
    assert not bad and (owner >= 0).all()                                              # 벽 0.4 전체가 콘크리트
    P = np.array([(*cfg.to_world(x, y), z) for x, y, z in zip(rng.uniform(3.5, 8.5, k), rng.uniform(-4.0, 2.5, k), rng.uniform(ROOF, GL + 1, k))])
    assert not _overlaps(M, P)[1]


# ====================================================================== 개착 정거장 (구배·곡선), 도면
@pytest.mark.parametrize("grade", [0.0, 8.0])
def test_box_station_with_grade(grade):
    cfg = box_config(grade=grade, ev=False, roof_exits=[], stairs=[], escalators=[])
    cfg.roof_towers = [RoofTowerSpec(s=30.0, t=3.0, shift=4.0), RoofTowerSpec(s=12.0, t=-8.0, cells_s=[2.0, 2.0], cells_t=[2.0])]
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    M = [(s.name, _convex(fc)) for pk in e.slabs.slab_packages for s in pk.slabs for m in s.members for fc in _chunks_of(cfg, m)]
    M += [(el.name, _convex(p.faces())) for x in e.roof_towers.towers for el in x.elements for p in el.pieces]
    rng = np.random.default_rng(5)
    n = 40000
    P = np.array([(*cfg.to_world(s, t), cfg.lv(s) + z) for s, t, z in zip(rng.uniform(8, 38, n), rng.uniform(-11, 9, n), rng.uniform(5.0, 10.0, n))])
    assert not _overlaps(M, P)[1]
    for x in e.roof_towers.towers:                                                     # 맨 아래 = 천장 슬래브 상면 (종단을 따름)
        for p in x.elements[0].pieces:
            for X, Y, z in p.bottom:
                s = cfg.to_station(X, Y)[0]
                assert z == pytest.approx(cfg.lv(s) - cfg.station.offset + 6.0, abs=1e-6)


def test_curved_station():
    """곡선(R 300): 속·벽이 선형을 따라 휨 — 부재끼리 겹침 없음, 메쉬 = 조각 체적, 칸 환기 면적"""
    from test_curved import arc_cfg
    cfg = arc_cfg(300.0)
    cfg.station.roof_t = cfg.station.roof_t or 0.8
    top = cfg.station.height
    cfg.station.ground_el = cfg.lv(30.0) - cfg.station.offset + top + 6.0
    cfg.roof_towers = [RoofTowerSpec(s=30.0, t=0.0, cells_s=[6.0, 6.0], cells_t=[2.5], shift=4.0, shift_axis="t")]
    e = StationCADEngine(cfg)
    x, = e.roof_towers.towers
    for el in x.elements:
        assert sum(PM.mesh_volume(p.faces()) for p in el.pieces) == pytest.approx(el.volume, rel=1e-6)
    lay = x.layout
    flat = ring(12.2, 2.5, 0.25) + 0.2 * 2.5
    tc = 4.0                                                                           # 탑 중심 t: 길이 보정 1 − κt
    assert x.element("WALL_2").volume == pytest.approx(flat * (lay.top - x.element("WALL_2").pieces[0].z_range[0]) * (1 - tc / 300.0), rel=2e-3)
    M = [(el.name, _convex(p.faces())) for el in x.elements for p in el.pieces]
    rng = np.random.default_rng(6)
    n = 20000
    P = np.array([(*cfg.to_world(s, t), z) for s, t, z in zip(rng.uniform(22, 38, n), rng.uniform(-2.5, 6.5, n), rng.uniform(lay.top - 6.6, lay.top, n))])
    assert not _overlaps(M, P)[1]


def test_drawings(tmp_path):
    cfg = tower_cfg()
    e = StationCADEngine(cfg)
    assert OV.has_ground(cfg)
    names = {i.name for i in e.roof_towers.section_items(6.0)}
    assert "본선환기_CHAMBER_ROOF" in names and "US1_지상_WALL_1" in names and "본선환기_GRILL2" in names
    ground = OV.plan_outer_items(e, OV.ground_floor(cfg), 2.0)
    assert {"PLAN_VENT", "PLAN_PASSAGE"} <= {i.layer for i in ground}
    prof = [i for i in OV.profile_outer_items(e, "both") if i.name.startswith("본선환기_WALL_2")]
    assert prof and max(p[1] for i in prof for p in i.pts) == pytest.approx(GL + 0.5)
    doc = e.build_plan_doc(floors=[OV.ground_floor(cfg)])
    assert any(q.dxf.layer == "PLAN_STAIR" for q in doc.modelspace())
    e.build_section_doc([6.0])
    e.build_profile_doc()
    from exporter.web_viewer import build_web_data
    head, _ = build_web_data(e)[:2]
    assert head


def test_errors():
    def bad(msg, edit, **kw):
        cfg = tower_cfg(**kw)
        edit(cfg)
        with pytest.raises(ValueError, match=msg):
            cfg.validate()
    T = lambda **kw: (lambda c: c.roof_towers.__setitem__(0, dataclasses.replace(c.roof_towers[0], **kw)))
    S = lambda **kw: (lambda c: setattr(c.ustairs[0], "surface", SurfaceExit(**kw)))
    bad("지표 EL", lambda c: setattr(c.station, "ground_el", None))
    bad("지표 EL", lambda c: setattr(c.station, "ground_el", None), stair=False)
    bad("높아야", lambda c: setattr(c.station, "ground_el", ROOF + 0.1))
    bad("아래 방", lambda c: setattr(c.station, "ground_el", ROOF + 2.0), stair=False)
    bad("천장 슬래브\\(", T(shift=5.5), stair=False)
    bad("속 공간", T(t=-0.2))                                                           # 환기구가 계단실로 파고듦
    bad("칸 크기|칸", T(cells_s=[]), stair=False)
    bad("벽 두께", T(top_wall_t=0.6), stair=False)
    bad("축", T(shift_axis="x"), stair=False)
    bad("테두리", T(cells_t=[0.2]), stair=False)
    bad("오프닝 구멍 위", lambda c: c.openings.append(OpeningSpec(OpeningKind.VENT, 5.0, 1.0, 1.8, 0.8, [5], "구멍")), stair=False)
    bad("이름이 중복", lambda c: c.roof_towers.append(dataclasses.replace(c.roof_towers[0], s=1.0)), stair=False)
    bad("낮습니다", S(arrive_dz=0.5, wall_dz=0.2), vent=False)
    bad("출구 폭", S(exit_w=9.0), vent=False)
    bad("천장 슬래브가 없", lambda c: setattr(c.station, "roof_t", 0.0), stair=False)
    from elevators.elevator_spec import ElevatorSpec
    bad("도착 층|지상까지는", lambda c: c.elevators.append(ElevatorSpec(lower_floor=2, upper_floor=6, s_center=9.0, t_center=3.0)), vent=False)


def test_no_surface_unchanged():
    cfg = vent_cfg(rooms=False)
    cfg.station.ground_el = GL
    e = StationCADEngine(cfg)
    assert not e.roof_towers.towers and cfg.station.upper is None and cfg.ustairs[0].upper_floor == 5
    cfg = tower_cfg(vent=False)
    cfg.validate()
    cfg.ustairs = [dataclasses.replace(cfg.ustairs[0], surface=None, upper_floor=5)]     # 지상 출구를 끄면 되돌아감
    cfg.validate()
    assert cfg.station.upper is None and not cfg.roof_tower_layouts()


# ====================================================================== 화면 입력 · 프로젝트 파일
def test_gui_inputs(tmp_path):
    import json
    import tkinter as tk

    from gui.gui_app import StationBIMApp
    from gui.project_file import ProjectState
    from gui.roof_tower_draft import SHIFT_T, RoofTowerDraft, preview
    from gui.tk_adapter import TkAdapter
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    try:
        app = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
        base = float(app.entries["start_station"].get())
        tab = app.vent_tab
        tab.towers.add()
        assert "지붕 위 환기탑 1개" in tab.count_var.get()
        v = tab.towers._vars
        v[(0, "cells_t")].set("2.86, 3, 2.86")
        v[(0, "shift")].set("4.4")
        v[(0, "top_wall_t")].set("")
        v[(0, "grill")].set(False)
        it = tab.towers.drafts.items[0]
        it.shift_axis = SHIFT_T
        assert "3칸" in preview(it) and "옮겨" in preview(it)
        assert preview(RoofTowerDraft(cells_s="x")).startswith("→ s 방향 칸")
        app.stair_tab.add_ustair()
        app.stair_tab._vars[("u", 0, "surface")].set(True)
        root.update()
        app.stair_tab._vars[("u", 0, "x_wall_dz")].set("0.5")
        assert "지상 출구" in app.stair_tab._u_info[0][0].get()
        cfg = TkAdapter.collect_entries(app.entries, validate=False)
        sp, = cfg.roof_towers
        assert (sp.s, sp.cells_t, sp.shift, sp.shift_axis, sp.top_wall_t, sp.grill) == (10.0, [2.86, 3.0, 2.86], 4.4, "t", None, False)
        assert base == cfg.station.start_station and cfg.ustairs[0].surface == SurfaceExit(wall_dz=0.5)
        d = json.loads(json.dumps(app.collect_state().to_dict(), ensure_ascii=False))
        app.apply_state(ProjectState.from_dict(d))
        cfg2 = TkAdapter.collect_entries(app.entries, validate=False)
        assert cfg2.roof_towers == cfg.roof_towers and cfg2.ustairs == cfg.ustairs
        d.pop("roof_tower_drafts")                                                     # 옛 파일
        for x in d["ustair_drafts"]:
            for k in [k for k in x if k == "surface" or k.startswith("x_")]:
                x.pop(k)
        app.apply_state(ProjectState.from_dict(d))
        cfg3 = TkAdapter.collect_entries(app.entries, validate=False)
        assert cfg3.roof_towers == [] and cfg3.ustairs[0].surface is None
    finally:
        root.destroy()
