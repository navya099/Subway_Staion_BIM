"""층마다 길이가 다른 정거장 (층별 시점·종점 줄임 — config.floor_trim)"""
import os
import random
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ifcopenshell
import pytest

from config.floor_trim import exposed, overhang
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from rooms.room_spec import RoomSpec
from test_curved import NO_COLS, curved_cfg
from test_finishes import ifc_world_volume
from test_patch import make_cfg, user_example

# make_cfg: 3개 층 각 6m, 내공 198 × 18, 바닥 1.2 · 중간 0.4 · 천장 0.4
# B1F(3층) 시점 40 줄임·종점 10 줄임, B2F(2층) 종점 30 줄임 → B1F 가 B2F 보다 종점 쪽으로 20 더 김 (내민 부분)
TRIMS = [(0.0, 0.0), (0.0, 30.0), (40.0, 10.0)]
WALLS = [1.2, 1.0, 0.8]


def cfg_t(curved=False, columns=None, roof_t=0.6, trims=TRIMS):
    cfg = curved_cfg(columns=columns or NO_COLS()) if curved else make_cfg(columns or NO_COLS())
    st = cfg.station
    st.wall_ts = list(WALLS)
    st.roof_t = roof_t
    st.trims = [tuple(t) for t in trims]
    return cfg


def slabs(eng):
    return {sl.name: sl for pk in eng.slabs.slab_packages for sl in pk.slabs}


def walls(eng):
    return {w.name: w for pk in eng.walls.wall_packages for w in pk.walls}


def s_span(o):
    return min(PM.s_range(m)[0] for m in o.members), max(PM.s_range(m)[1] for m in o.members)


# ===================================================== 형상 규칙
def test_layout_rules():
    cfg = cfg_t()
    cfg.validate()
    st = cfg.station
    assert st.trimmed and st.s_clear(3) == (40.0, 188.0) and st.s_outer(2) == (-1.0, 169.0)
    assert exposed(cfg, 2) == [(-1.0, 39.2)] and exposed(cfg, 1) == [(169.0, 199.2)]   # 같은 줄임이면 벽 두께가 달라도 없음
    assert overhang(cfg, 3) == [(169.0, 188.8)] and overhang(cfg, 2) == []
    eng = StationCADEngine(cfg)
    sl = slabs(eng)
    assert sorted(sl) == ["SLAB_B1F_FLOOR", "SLAB_B1F_MID", "SLAB_B1F_ROOF", "SLAB_B2F_MID", "SLAB_B2F_ROOF",
                          "SLAB_B3F_FLOOR", "SLAB_B3F_ROOF"]
    assert s_span(sl["SLAB_B1F_MID"]) == (pytest.approx(39.2), pytest.approx(168.0))     # B2F 내공 ∩ B1F 외곽
    assert s_span(sl["SLAB_B1F_FLOOR"]) == (pytest.approx(169.0), pytest.approx(188.8))  # 내민 부분 = 바닥 두께, 상면 = B1F FL
    ov = sl["SLAB_B1F_FLOOR"]
    assert ov.slab_no == 2 and ov.shape.thickness == pytest.approx(st.floor_t)
    assert PM.z_off(cfg, ov.members[0]) + st.floor_t == pytest.approx(st.floor_level(3))
    for name, n in (("SLAB_B2F_ROOF", 2), ("SLAB_B3F_ROOF", 1)):            # 노출 천장: 하면 = 중간 슬래브 하면, 두께 = 천장
        r = sl[name]
        assert r.slab_no == n and r.shape.thickness == pytest.approx(0.6)
        assert PM.z_off(cfg, r.members[0]) == pytest.approx(st.floor_level(n + 1) - st.mid_t)
    assert s_span(sl["SLAB_B2F_ROOF"]) == (pytest.approx(-1.0), pytest.approx(39.2))
    w = walls(eng)
    assert s_span(w["WALL_B1F_START"]) == (pytest.approx(39.2), pytest.approx(40.0))
    assert s_span(w["WALL_B2F_END"]) == (pytest.approx(168.0), pytest.approx(169.0))
    # 위층이 없는 구간의 벽 = 슬래브 하면까지 (B2F 측벽 0 ~ 39.2, B3F 측벽 169 ~ 198)
    hs = sorted((round(PM.s_range(m)[0], 3), round(m.shape.height, 3)) for m in w["WALL_B2F_L"].members)
    assert hs == [(0.0, 5.6), (39.2, 6.0)]
    hs = sorted((round(PM.s_range(m)[0], 3), round(m.shape.height, 3)) for m in w["WALL_B3F_END"].members)
    assert hs == [(198.0, 5.6)]


def _boxes(eng):
    cfg = eng.cfg
    out = []
    for o in [w for pk in eng.walls.wall_packages for w in pk.walls] + [s for pk in eng.slabs.slab_packages for s in pk.slabs]:
        for m in o.members:
            z0 = PM.z_off(cfg, m)
            out.append((o.name, *PM.s_range(m), *PM.t_range(m), z0, z0 + m.shape.vertical))
    return out


def _expected_solid(cfg, s, t, z):
    """본체 콘크리트여야 하는 점인가 (None = 상관없음: 승강장층 내공 — 승강장)"""
    st = cfg.station
    F = st.floors
    inside = False
    for n in range(1, F + 1):
        o0, o1 = st.s_outer(n)
        if not (o0 < s < o1 and abs(t) < st.width / 2.0 + st.wall_t_at(n)):
            continue
        lo = -st.floor_t if n == 1 else st.floor_level(n)
        if any(a < s < b for a, b in overhang(cfg, n)):
            lo = st.floor_level(n) - st.floor_t
        hi = st.height if n == F else st.floor_level(n + 1)
        if any(a < s < b for a, b in exposed(cfg, n)):
            hi = st.floor_level(n + 1) - st.mid_t + st.roof_t
        if lo < z < hi:
            inside = True
        c0, c1 = st.s_clear(n)
        if c0 < s < c1 and abs(t) < st.width / 2.0 and st.floor_level(n) < z < st.floor_level(n + 1) - st.slab_above_t(n):
            return None if n == 1 else False
    return inside


def test_no_overlap_and_no_gap():
    """벽·슬래브: 서로 겹치지 않고, 층별 외곽(노출 천장·내민 바닥 포함) − 내공 = 정확히 콘크리트"""
    cfg = cfg_t()
    cfg.validate()
    eng = StationCADEngine(cfg)
    boxes = _boxes(eng)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            ov = [min(a[k + 1], b[k + 1]) - max(a[k], b[k]) for k in (1, 3, 5)]
            assert min(ov) < 1e-7, (a[0], b[0], ov)
    rnd = random.Random(7)
    st = cfg.station
    for _ in range(40000):
        s, t, z = rnd.uniform(-3, 202), rnd.uniform(-12, 12), rnd.uniform(-2, 19)
        want = _expected_solid(cfg, s, t, z)
        if want is None:
            continue
        got = any(b[1] < s < b[2] and b[3] < t < b[4] and b[5] < z < b[6] for b in boxes)
        assert got == want, (s, t, z, want)
    assert st.height == pytest.approx(18.0)


@pytest.mark.parametrize("curved", [False, True])
def test_volumes_mesh_and_ifc_agree(tmp_path, curved):
    cfg = cfg_t(curved=curved)
    cfg.validate()
    eng = StationCADEngine(cfg)
    eng.build_3d_doc()
    f = ifcopenshell.open(eng.generate_ifc(tmp_path / "t.ifc"))
    by = {e.Name: e for e in f.by_type("IfcElement") if e.Name}
    tol = 1e-4 if curved else 1e-7
    for o in [w for pk in eng.walls.wall_packages for w in pk.walls] + [s for pk in eng.slabs.slab_packages for s in pk.slabs]:
        quads = [q for m in o.members for q in PM.sweep_quads(PM.rings(eng.cfg, m))]
        assert PM.mesh_volume(quads) == pytest.approx(o.net_volume, rel=tol), o.name
        assert ifc_world_volume(by[o.name]) == pytest.approx(o.net_volume, rel=tol), o.name


def test_rooms_columns_and_drawings():
    cfg = cfg_t(columns=user_example())
    cfg.validate()
    eng = StationCADEngine(cfg)
    cols = {pk.level: pk.columns for pk in eng.columns.column_packages}
    assert all(40.0 < c.pos_x < 188.0 for c in cols["B1F"]) and all(c.pos_x < 168.0 for c in cols["B2F"])
    from rooms.room_check import layout_rooms
    lays = {fl.floor: fl for fl in layout_rooms(cfg)}
    for n, (a, b) in ((2, (0.0, 168.0)), (3, (40.0, 188.0))):
        (room,) = lays[n].rooms                                    # 기본 실 하나 = 그 층 내공
        assert room.area == pytest.approx((b - a) * 18.0)
    eng.build_plan_doc(floors=[1, 2, 3], cut_h=2.0)
    plan = eng.walls.plan_items(st_cut(cfg, 3), floor=3)
    assert min(min(p[0] for p in it.pts) for it in plan) == pytest.approx(39.2)
    eng.build_profile_doc([0.0])
    eng.build_section_doc([20.0, 100.0, 180.0])
    sec = eng.slabs.section_items(20.0)
    assert any(it.name == "SLAB_B2F_ROOF" for it in sec)
    # 줄인 자리에 실을 두면 오류 (내공 밖)
    bad = cfg_t()
    bad.rooms = [RoomSpec(floor=3, use="역무실", s0=10.0, s1=30.0, t0=-5.0, t1=5.0)]
    with pytest.raises(ValueError):
        bad.validate()


def st_cut(cfg, n):
    return cfg.station.floor_level(n) + 2.0


def test_finishes_build():
    cfg = cfg_t(columns=user_example())
    cfg.finish_settings.enabled = True
    cfg.validate()
    eng = StationCADEngine(cfg)
    eng.build_3d_doc()


@pytest.mark.parametrize("trims, msg", [
    ([(5.0, 0.0), (0.0, 0.0), (0.0, 0.0)], "최하층"),
    ([(0.0, 0.0), (-1.0, 0.0), (0.0, 0.0)], "0 이상"),
    ([(0.0, 0.0), (100.0, 98.0), (0.0, 0.0)], "1m 미만"),
    ([(0.0, 0.0), (0.0, 0.0)], "개수"),
    ([(0.0, 0.0), (150.0, 0.0), (0.0, 160.0)], "겹치지 않습니다"),
])
def test_invalid(trims, msg):
    cfg = cfg_t(trims=trims)
    with pytest.raises(ValueError, match=msg):
        cfg.validate()


def test_passage_outside_floor_rejected():
    from passages.passage_spec import PassageSpec, station_path
    cfg = cfg_t()
    cfg.passages = [PassageSpec(floor=3, path=station_path([(20.0, None, None), (20.0, -25.0, 0.0)]))]
    with pytest.raises(ValueError, match=r"내공 길이\(40 ~ 188m\)"):
        cfg.validate()
    cfg.passages = [PassageSpec(floor=3, path=station_path([(100.0, None, None), (100.0, -25.0, 0.0)]))]
    cfg.validate()
    StationCADEngine(cfg)


def test_untrimmed_same_as_default():
    a = make_cfg(NO_COLS())
    b = make_cfg(NO_COLS())
    b.station.trims = [(0.0, 0.0)] * 3
    assert not b.station.trimmed
    ea, eb = StationCADEngine(a), StationCADEngine(b)
    assert sorted(slabs(ea)) == sorted(slabs(eb))
    assert [m.shape.volume for o in slabs(ea).values() for m in o.members] == [m.shape.volume for o in slabs(eb).values() for m in o.members]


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


def test_trim_gui(app, tmp_path):
    from gui.tk_adapter import TkAdapter
    e = app.entries
    assert e["trim_s_1"].get() == "" and "trim_e_2" in e
    cfg = TkAdapter.collect_entries(e, validate=False)
    assert cfg.station.trims == []
    e["trim_s_2"].insert(0, "30")
    cfg = TkAdapter.collect_entries(e, validate=False)
    assert cfg.station.trim_at(2) == (30.0, 0.0) and cfg.station.trim_at(1) == (0.0, 0.0)
    path = str(tmp_path / "t.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert app.entries["trim_s_2"].get() == ""
    assert app.on_open(path)
    assert app.entries["trim_s_2"].get() == "30"


def test_with_widening_and_overlap_solids(tmp_path):
    from config.widening import WidenSpec
    from elevators.ext_ev_overlap import station_solids
    cfg = cfg_t()
    cfg.widenings = [WidenSpec(side=1, floors=[2, 3], s_start=80.0, s_end=110.0, amount=2.0)]
    cfg.validate()
    eng = StationCADEngine(cfg)
    f = ifcopenshell.open(eng.generate_ifc(tmp_path / "w.ifc"))
    by = {e.Name: e for e in f.by_type("IfcElement") if e.Name}
    for o in [w for pk in eng.walls.wall_packages for w in pk.walls] + [s for pk in eng.slabs.slab_packages for s in pk.slabs]:
        quads = [q for m in o.members for q in PM.sweep_quads(PM.rings(eng.cfg, m))]
        assert PM.mesh_volume(quads) == pytest.approx(o.net_volume, rel=1e-7), o.name
        assert ifc_world_volume(by[o.name]) == pytest.approx(o.net_volume, rel=1e-7), o.name
    b1 = [c for c in station_solids(cfg) if c.label == "B1F"]
    ss = [cfg.to_station(x, y)[0] for c in b1 for x, y, _ in c.pts]
    assert min(ss) == pytest.approx(39.2, abs=1e-6) and max(ss) == pytest.approx(188.8, abs=1e-6)
