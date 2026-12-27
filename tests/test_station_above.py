"""수직구 ↔ 위에 얹힌 개착 정거장(대합실): 에스컬레이터·엘리베이터·계단·U자 계단이 위 정거장 바닥까지, 단순 개구부도 함께 뚫림.

검증: 도착 높이 = 위 정거장 바닥 마감면, 위 정거장 바닥 슬래브 체적 감소 = 개구부 넓이 × 두께 = 메쉬 = IFC, 두 정거장 축이 나란하거나 직각인
네 방향, 무작위 점으로 두 정거장 부재 겹침 없음, 난간·점자·승강로 마감·계단실이 위 정거장에, 오류.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import math

import ifcopenshell
import numpy as np
import pytest

from config.alignment import HeadingAlignment
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from platforms.platform_params import PlatformParameters
from config.station_config import StationParameters
from elevators.elevator_engine import ev_part_faces
from elevators.elevator_spec import ElevatorSpec
from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from escalators.escalator_spec import EscalatorSpec
from helper import prism_member as PM
from helper.strip_member import part_faces
from openings.opening_kind import OpeningKind
from openings.opening_spec import OpeningSpec
from stairs.ustair_spec import UStairSpec
from test_escalators import ifc_world_volume
from test_incline import _convex, _overlaps
from test_shaft import shaft_cfg

FL_B = 75.06 + 41.0 + 1.3          # 위 정거장 FL = 수직구 꼭대기 + 바닥 슬래브


def scene(heading=90.0, gap=0.0, root="B", finish=True, equip=True):
    """수직구(축 x 방향, 중심 (100, 60), 꼭대기 EL 116.06) 위 개착 대합실 44 × 40 (축 heading)"""
    A = shaft_cfg()
    A.station.floor_heights[-1] = 6.3                      # 꼭대기 = 대합실 바닥 슬래브 하면
    A.name = "수직구"
    h = math.radians(heading)
    st = StationParameters(length=44.0, width=40.0, floor_heights=[5.8], wall_ts=[0.9], floor_t=1.3, mid_t=0.6, roof_t=0.8)
    # 내공 가운데가 수직구 중심에서 (1.5, −1.0) 만큼 비켜남 (정거장 좌표) → 방향마다 좌표 변환을 구분
    cx, cy = 100.0 + 1.5 * math.cos(h) + 1.0 * math.sin(h), 60.0 + 1.5 * math.sin(h) - 1.0 * math.cos(h)
    al = HeadingAlignment(bp_station=0.0, bp_x=cx - 22.0 * math.cos(h), bp_y=cy - 22.0 * math.sin(h), bp_z=FL_B + gap,
                          heading_deg=heading, length=44.0)
    B = StationProjectConfig(station=st, align=al, platform=PlatformParameters(plat_thick=0.0))
    B.column.floors = {}
    B.name = "대합실"
    for c in (A, B):
        c.finish_settings.enabled = finish
    if equip:
        A.escalators = [EscalatorSpec(lower_floor=6, s_wp=6.0, direction=1, t_center=t, name=n) for n, t in (("E1", 2.0), ("E2", 3.7))]
        A.elevators = [ElevatorSpec(lower_floor=5, upper_floor=7, s_center=13.0, t_center=-10.0, door_side="+t", shaft="rc", overhead=4.3,
                                    name="EV1", fixtures=True)]
        A.ustairs = [UStairSpec(lower_floor=5, upper_floor=7, s_start=10.0, direction=1, t_center=9.5, enclose=True, rail=True,
                                name="US1")]
        A.openings = [OpeningSpec(kind=OpeningKind.VENT, s_start=24.0, length=2.0, t_center=-3.0, width=3.5, slabs=[6], name="DUCT")]
    r, o = (B, A) if root == "B" else (A, B)
    r.linked = [LinkedStation(o.name, "full", o)]
    return r, A, B


def settings(*cfgs):
    for c in cfgs:
        c.railing_settings.enabled = c.tactile_settings.enabled = c.smoke_settings.enabled = True


def engines(r, A, B):
    e = StationCADEngine(r)
    o = e.linked.stations[0].engine
    return (o, e) if r is B else (e, o)


def members(cfg, e, tag):
    """[(이름, 볼록 조각)] — 한 정거장의 구조·설비·마감 (이름 앞에 정거장 표시)"""
    out = []
    put = lambda n, f: out.append((f"{tag}:{n}", _convex(f)))
    for s in e.stairs.all_stairs():
        for p in s.parts + s.finishes + s.railings:
            for q in part_faces(cfg, p):
                put(p.name, q)
    for x in e.escalators.all_escalators():
        for p in x.parts:
            if p.kind.name in ("TRUSS", "CLAD_SIDE", "OUTER_DECK", "FLOOR_PLATE", "OUTER_PLATE", "COMB"):
                for q in part_faces(cfg, p):
                    put(p.name, q)
        for b in x.bollards:
            for p in b.pieces:
                put(b.name, PM.mesh_faces(cfg, p))
        for c in x.covers + x.pit_box:
            put(c.name, PM.mesh_faces(cfg, c.piece))
    for ev in e.elevators.all_elevators():
        for el, p in e.elevators.members(ev):
            put(el.name, ev_part_faces(cfg, p))
    for pk in e.slabs.slab_packages:
        for s in pk.slabs:
            for m in s.members:
                for f in _chunks_of(cfg, m):
                    put(s.name, f)
    for pw in e.rooms.partitions:
        for p in pw.pieces:
            put(pw.name, PM.mesh_faces(cfg, p))
    for d in e.rooms.doors:
        for p in d.parts:
            put(p.name, PM.mesh_faces(cfg, p.piece))
    for els in ([el for rm in e.finishes.rooms for el in rm.elements], e.railings.elements, e.tactiles.elements,
                [p for b in e.smokes.barriers for p in b.parts] if e.smokes is not None else []):
        for el in els:
            for p in el.pieces:
                if hasattr(p, "shape"):
                    put(el.name, PM.mesh_faces(cfg, p))
    return out


HEADINGS = [0.0, 90.0, 180.0, 270.0]


def floor_slab(eng):
    return next(s for pk in eng.slabs.slab_packages for s in pk.slabs if s.slab_no == 0)


def corners(cfg, op):
    return {tuple(round(v, 5) for v in cfg.to_world(s, t)) for s in (op.s_start, op.s_end) for t in (op.t_lo, op.t_hi)}


@pytest.mark.parametrize("heading", HEADINGS)
def test_levels_openings_and_slab_volume(heading):
    """도착 높이 = 위 정거장 바닥 마감면, 개구부는 세계 좌표에서 같은 자리, 바닥 슬래브 체적 = 공식 = 메쉬 (네 방향)"""
    r, A, B = scene(heading, root="B" if heading % 180 else "A")
    settings(A, B)
    ea, eb = engines(r, A, B)
    fl = FL_B + B.finish_settings.for_room("승강장층").ffl
    base = A.lv(15.0) - A.station.offset
    for lay in A.escalator_layouts():
        assert base + lay.finish_levels[1] == pytest.approx(fl)
    assert A.elevator_layouts()[0].stops[7] == pytest.approx(fl)
    us = A.ustair_layouts()[-1]
    top = us.finish_base + base + us.n_risers * us.riser
    assert us.lower_floor == 6 and top == pytest.approx(fl)
    mine = {o.name: o for o in A.all_openings() if 6 in o.slabs}
    got = {o.name[len("수직구_"):]: o for o in B.all_openings()}
    assert set(got) == set(mine) == {"DUCT", "E1·E2", "EV1_SHAFT", "US1_B1F"}
    for n, o in mine.items():
        assert corners(B, got[n]) == corners(A, o), n
    s = floor_slab(eb)
    area = 45.8 * 41.8 - sum(o.length * o.width for o in mine.values())
    assert s.net_volume == pytest.approx(area * 1.3, rel=1e-9)
    assert sum(PM.mesh_volume(PM.mesh_faces(B, m)) for m in s.members) == pytest.approx(s.net_volume, rel=1e-9)
    # 위 정거장 쪽 부속: 난간은 세 변(도착 쪽 없음), 도착 쪽 변 = 수직구 +s 방향
    rl = {x.opening: x for x in eb.railings.railings}["수직구_E1·E2"]
    lay = A.escalator_layouts()[0]
    end = A.to_world(lay.s_at(lay.u_range[1]), 2.85)
    op = got["E1·E2"]
    edge = {"S0": (op.s_start, op.t_center), "S1": (op.s_end, op.t_center), "T0": ((op.s_start + op.s_end) / 2, op.t_lo),
            "T1": ((op.s_start + op.s_end) / 2, op.t_hi)}
    near = min(edge, key=lambda k: math.dist(B.to_world(*edge[k]), end))
    assert set(rl.edges) == set(edge) - {near} and rl.floor == 1
    assert sum(e.area for e in eb.tactiles.elements) > 1.0
    names = {x.name for x in B.rooms}
    assert {"US1_대합실_계단실", "US1_대합실_부속실"} <= names
    assert not any("대합실" in x.name for x in A.rooms)


@pytest.mark.parametrize("heading,root", [(90.0, "B"), (180.0, "A")])
def test_no_overlap_between_stations(heading, root):
    r, A, B = scene(heading, root=root)
    settings(A, B)
    ea, eb = engines(r, A, B)
    M = [m for m in members(A, ea, "A") + members(B, eb, "B") if m[1][3][2] > 114.0]
    P = np.random.default_rng(3).uniform([84, 44, 114.5], [116, 76, 123.3], (60000, 3))
    owner, bad = _overlaps(M, P)
    assert not bad, bad[:5]
    hit = " ".join({M[k][0] for k in set(owner.tolist()) if k >= 0})
    for key in ("A:E1_", "A:EV1_", "A:US1_", "B:SLAB_1F_FLOOR", "B:PW_", "B:FIN_"):
        assert key in hit, key


def test_ifc_storeys_and_volume(tmp_path):
    r, A, B = scene(90.0)
    settings(A, B)
    e = StationCADEngine(r)
    eb, ea = e, e.linked.stations[0].engine
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "a.ifc"))
    assert [b.Name for b in f.by_type("IfcBuilding")] == ["대합실", "수직구"]
    s = floor_slab(eb)
    el = next(x for x in f.by_type("IfcSlab") if x.Name == s.name and abs(ifc_world_volume(x) - s.net_volume) < 1.0)
    assert ifc_world_volume(el) == pytest.approx(s.net_volume, rel=1e-6)
    names = {x.Name for x in f.by_type("IfcElement")}
    for x in ea.escalators.all_escalators():
        assert {b.name for b in x.bollards} <= names          # 위 정거장 바닥에 서는 볼라드도 (수직구 최상층 storey)
    assert e.build_3d_faces()


def test_plan_shows_shaft_equipment_on_station_above():
    r, A, B = scene(90.0)
    e = StationCADEngine(r)
    names = {i.name for i in e.linked.plan_world_items(1, 2.0)}
    assert "EV1_OUTER" in names and any("BOLLARD_U" in n for n in names)
    assert not any("BOLLARD_L" in n for n in names)


def test_columns_in_openings_are_dropped_with_warning():
    r, A, B = scene(90.0)
    B.column = type(A.column).uniform(1)
    e = StationCADEngine(r)
    cols = [c for pk in e.columns.column_packages for c in pk.columns]
    assert cols and len(e.columns.warnings) == 1 and "기둥" in e.columns.warnings[0]
    for c in cols:
        for o in B.all_openings():
            assert not e.slabs._rect_hits_column((o.s_start, o.s_end, o.t_lo, o.t_hi), c)


def test_errors():
    r, A, B = scene(gap=0.5)                                   # 떨어진 정거장
    with pytest.raises(ValueError, match="도착 층 7.*맞추세요"):
        r.validate()
    A.linked = []
    B.linked = []
    with pytest.raises(ValueError, match="도착 층 7"):
        A.validate()
    r, A, B = scene(heading=93.0)
    with pytest.raises(ValueError, match="나란하거나 직각"):
        r.validate()
    r, A, B = scene()
    B.platform.plat_thick = 0.3
    with pytest.raises(ValueError, match="승강장"):
        r.validate()
    r, A, B = scene()
    A.elevators[0].overhead = 5.0                              # 대합실 내공 5.0 을 넘음 (+ 천장 슬래브)
    with pytest.raises(ValueError, match="승강로 천장 슬래브"):
        r.validate()
    r, A, B = scene()
    B.openings = [OpeningSpec(kind=OpeningKind.VENT, s_start=22.0, length=2.0, t_center=2.0, width=2.0, slabs=[0], name="X")]
    with pytest.raises(ValueError, match="서로 겹칩니다"):
        r.validate()


def test_skewed_station_cuts_manual_opening_only():
    """축이 어긋나면 설비는 못 올리지만 직접 입력한 단순 개구부는 기운 사각형으로 뚫림"""
    r, A, B = scene(heading=97.0, equip=False)
    A.openings = [OpeningSpec(kind=OpeningKind.VENT, s_start=24.0, length=2.0, t_center=-3.0, width=3.5, slabs=[6], name="DUCT")]
    e = StationCADEngine(r)
    assert B.induced_slab and not [o for o in B.all_openings()]
    assert floor_slab(e).net_volume == pytest.approx((45.8 * 41.8 - 7.0) * 1.3, rel=1e-9)


def test_touching_shafts_finish_does_not_enter_neighbour():
    """맞닿은 승강로 두 대: 둘레 벽 마감이 옆 승강로로 들어가지 않고 서로 겹치지 않음 (기존 결함)"""
    r, A, B = scene(equip=False)
    A.elevators = [ElevatorSpec(lower_floor=1, upper_floor=7, s_center=s, t_center=6.0, door_side="+t", shaft="rc", name=n,
                                overhead=4.3) for s, n in ((12.0, "EA"), (15.0, "EB"))]
    ea, eb = engines(r, A, B)
    for cfg, eng, evs in ((A, ea, A.elevator_layouts()), (B, eb, B.shaft_layouts())):
        for rm in eng.finishes.rooms:
            ps = [p for el in rm.elements if el.code == "COLUMN" for p in el.pieces if hasattr(p, "shape")]
            boxes = [(*PM.s_range(p), *PM.t_range(p), p.pos_z, p.pos_z + p.shape.height) for p in ps]
            assert boxes
            for i, a in enumerate(boxes):
                for x in evs:
                    q = x.outer_rect()
                    assert min(a[1], q[1]) - max(a[0], q[0]) < 1e-6 or min(a[3], q[3]) - max(a[2], q[2]) < 1e-6
                for b in boxes[i + 1:]:
                    assert any(min(a[k + 1], b[k + 1]) - max(a[k], b[k]) < 1e-6 for k in (0, 2, 4))


# ====================================================================== 화면
@pytest.fixture
def app(tmp_path):
    tk = pytest.importorskip("tkinter")
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이 없음")
    root.withdraw()
    a = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    yield a
    root.destroy()


def test_gui_station_above_choice_and_reopen(app, tmp_path):
    """본체 단면이 원형 수직구면 층 목록 끝에 '위 정거장' — 저장·열기 뒤에도 유지, 개착 박스로 바꾸면 최상층으로"""
    from gui.escalator_draft import EscalatorDraft
    from gui.ustair_draft import UStairDraft
    esc, ev, st = app.escalator_tab, app.elevator_tab, app.stair_tab
    n = esc.floor_count
    assert "위 정거장" not in ev.stop_names()
    app.entries["section"].set("원형 수직구")
    app._on_tab_changed()
    assert ev.stop_names()[-1] == "위 정거장" and esc.floor_choices()[-1] == "B1F → 위 정거장"
    esc.drafts.items.append(EscalatorDraft(lower_floor=n))
    st.ustairs.items.append(UStairDraft(lower_floor=1, upper_floor=n + 1))
    ev.add_elevator()
    ev.set_floor(0, "upper", n + 1)
    esc.render()
    st.render()
    assert esc._combos[(0, "floor")].get() == "B1F → 위 정거장" and st._combos[("u", 0, "upper_floor")].get() == "위 정거장"
    path = str(tmp_path / "s.ssbim")
    assert app._save_to(path)
    app.apply_state(app._default_state)
    app._mark_saved(path)
    assert app.on_open(path)
    assert esc.drafts.items[0].lower_floor == n and ev.drafts.items[0].upper_floor == n + 1 == st.ustairs.items[0].upper_floor
    app.entries["section"].set("개착 박스")
    app._on_tab_changed()
    assert esc.drafts.items[0].lower_floor == n - 1 and ev.drafts.items[0].upper_floor == n == st.ustairs.items[0].upper_floor


def test_finish_off_arrives_at_structural_floor_without_overlap():
    r, A, B = scene(270.0, finish=False)
    ea, eb = engines(r, A, B)
    base = A.lv(15.0) - A.station.offset
    assert base + A.escalator_layouts()[0].finish_levels[1] == pytest.approx(FL_B)
    assert A.elevator_layouts()[0].stops[7] == pytest.approx(FL_B)
    M = [m for m in members(A, ea, "A") + members(B, eb, "B") if m[1][3][2] > 114.0]
    P = np.random.default_rng(5).uniform([84, 44, 114.5], [116, 76, 123.3], (60000, 3))
    _, bad = _overlaps(M, P)
    assert not bad, bad[:5]
