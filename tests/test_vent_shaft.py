"""통합환기수직구 1단계 (수직구 내부): 콘크리트 내벽(실 경계, 원형 라이닝까지)·여러 층 실·한 층에서 여러 번 꺾는 U자 계단·
슬래브별 두께·직사각형 상부 박스.

검증: 슬래브·내벽·계단 체적 = 공식 = 3D 메쉬 = IFC, 내벽이 원 안에서 끝남, 무작위 점으로 구조·계단·난간·내벽·문·마감 겹침 없음,
바퀴마다 계단참 높이·단높이·머리 높이, 두 줄 핸드레일이 만남, 오류, 화면 입력·프로젝트 파일.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import math

import ifcopenshell
import numpy as np
import pytest

from columns.column_params import ColumnParameters, FloorColumnSpec
from config.alignment import HeadingAlignment
from config.master_config import StationProjectConfig
from config.station_config import ShaftParams, StationParameters
from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from helper import prism_member as PM
from helper.strip_member import part_faces
from rooms.room_spec import CONCRETE, DoorSpec, RoomSpec
from shafts import shaft_layout as SL
from stairs.ustair_layout import turn_risers
from stairs.ustair_spec import UStairSpec
from test_escalators import ifc_world_volume
from test_incline import _convex, _overlaps

HS = [6.4, 8.0, 3.75, 17.1, 5.6]               # 집수조 · 환기실 · 중층 · 높은 층 · 상부 박스
TS = [0.4, 0.4, 0.3, 0.6]


def vent_cfg(stair=True, rooms=True, off=0.51, finish=True, **kw):
    """내경 12, 상부 박스 12 × 13.02 (한쪽으로 1.02 더 긺 — 원 중심 t = ±0.51)"""
    st = StationParameters(length=12.0, width=13.02, floor_heights=list(HS), wall_ts=[0.6] * 5, floor_t=1.0, mid_t=0.4, mid_ts=list(TS),
                           roof_t=0.6, section="shaft",
                           shaft=ShaftParams(lining_t=0.5, switch_el=60.0 + sum(HS[:4]) - 0.6, inner_d=12.0, center_t=off))
    al = HeadingAlignment(bp_station=-10.0, bp_x=80.0, bp_y=60.0, bp_z=60.0, heading_deg=0.0, length=40.0)
    cfg = StationProjectConfig(station=st, align=al, column=ColumnParameters(floors={f: FloorColumnSpec(rows=[]) for f in range(1, 6)}))
    cfg.room_settings.default_uses = {f: "기계실" for f in range(1, 6)}
    cfg.finish_settings.enabled = finish
    if stair:
        cfg.ustairs = [UStairSpec(lower_floor=2, upper_floor=5, s_start=4.3, direction=1, t_center=off - 3.63, width=1.4, gap=0.14,
                                  riser_max=0.18, tread=0.27, landing_len=1.4, waist_t=0.2, flight_rise_max=2.4, rail=True, name="US1")]
    if rooms:
        c = dict(boundary=CONCRETE, sep_t=0.4)
        cfg.rooms = [RoomSpec(2, "기계실", 0.0, 12.0, off - 1.5, off + 1.5, "배기", floor_to=5,
                              doors=[DoorSpec("-t", 2.2, 1.0, 2.1, "방화문")], **c),
                     RoomSpec(2, "기계실", 0.0, 6.0, off + 1.5, 6.51, "급기", floor_to=5, doors=[DoorSpec("+s", off + 3.0, 1.0, 2.1, "방화문")], **c)]
    return cfg


# ====================================================================== 슬래브 두께 · 직사각형 박스
@pytest.mark.parametrize("off", [0.51, -0.51])
def test_slab_thickness_and_rect_box_volumes(tmp_path, off):
    cfg = vent_cfg(stair=False, rooms=False, off=off)
    cfg.validate()
    st = cfg.station
    assert [st.mid_t_at(k) for k in (1, 2, 3, 4)] == TS
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    ang = SL.angles(cfg)
    ri, ro = SL.radii(cfg)
    ngon = lambda r: 0.5 * r * r * sum(math.sin((b - a) % (2 * math.pi)) for a, b in zip(ang, ang[1:] + ang[:1]))
    box = lambda t: (12.0 + 2 * t) * (13.02 + 2 * t)
    want = [ngon(ro) * 1.0] + [ngon(ri) * t for t in TS[:3]]
    slabs = [s for pk in e.slabs.slab_packages for s in pk.slabs]
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "a.ifc"))
    ifc = {x.Name: ifc_world_volume(x) for x in f.by_type("IfcSlab")}
    by = {s.name: s for s in slabs}
    assert len(by) == 6
    for s in slabs:
        mesh = sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in s.members)
        assert mesh == pytest.approx(s.net_volume, rel=1e-6), s.name
        assert ifc[s.name] == pytest.approx(s.net_volume, rel=1e-6), s.name
    vols = [s.net_volume for s in slabs]
    for w in want:
        assert any(abs(v - w) < 1e-6 * w for v in vols), (w, vols)
    assert any(abs(v - 12.0 * 13.02 * 0.6) < 1e-6 for v in vols)                       # 박스 바닥 (내공)
    assert any(abs(v - box(0.6) * 0.6) < 1e-6 for v in vols)                           # 천장
    walls = [x for x in e.shaft.elements if x.kind != "LINING"]
    assert sum(x.volume() for x in walls) == pytest.approx((box(0.6) - 12.0 * 13.02) * (5.0 + 0.6), rel=1e-9)
    lin = next(x for x in e.shaft.elements if x.kind == "LINING")
    assert lin.volume() == pytest.approx((ngon(ro) - ngon(ri)) * (sum(HS[:4]) - 0.6), rel=1e-9)


def test_shaft_circle_errors():
    cfg = vent_cfg(stair=False, rooms=False, off=0.6)                                 # 원이 내공 사각형 밖
    with pytest.raises(ValueError, match="수직구"):
        cfg.validate()
    cfg = vent_cfg(stair=False, rooms=False)
    cfg.station.mid_ts = [0.4, 0.0]
    with pytest.raises(ValueError, match="슬래브"):
        cfg.validate()
    cfg.station.mid_ts = [0.4] * 5
    with pytest.raises(ValueError, match="슬래브"):
        cfg.validate()


# ====================================================================== 내벽
def test_concrete_walls_follow_lining(tmp_path):
    cfg = vent_cfg(stair=False)
    cfg.validate()
    names = [r.name for r in cfg.rooms]
    assert "배기_B3F" in names and "급기_B1F" in names and sum(bool(r.auto) for r in cfg.rooms) == 6
    cfg.validate()
    assert len(cfg.rooms) == 8                                                        # 두 번 검증해도 같음
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "w.ifc"))
    walls = {w.Name: w for w in f.by_type("IfcWall")}
    cs, ct = SL.center(cfg)
    ri, _ = SL.radii(cfg)
    pws = [p for p in e.rooms.partitions if p.kind == CONCRETE]
    assert {p.name for p in pws} == {f"CW_{lv}_{x}" for lv in ("B4F", "B3F", "B2F", "B1F") for x in ("S1", "S2", "T1")}
    ang = SL.angles(cfg)
    poly = [(cs + ri * math.cos(a), ct + ri * math.sin(a)) for a in ang]

    def chord(t):                                                                      # 원 다각형을 t 에서 자른 길이
        xs = [p[0] + (t - p[1]) * (q[0] - p[0]) / (q[1] - p[1]) for p, q in zip(poly, poly[1:] + poly[:1])
              if (p[1] - t) * (q[1] - t) < 0]
        return max(xs) - min(xs)
    for p in pws:
        assert p.material == "Concrete_C24"
        vol = sum(x.shape.volume for x in p.pieces)
        mesh = sum(PM.mesh_volume(PM.mesh_faces(cfg, x)) for x in p.pieces)
        assert mesh == pytest.approx(vol, rel=1e-6)
        door = 0.4 if p.level == "B4F" and p.name.endswith(("S1", "T1")) else 0.0     # 문 폭 1.0 × 두께 (높이는 마감면까지 더함)
        w = walls[p.name]
        assert w.PredefinedType == "SOLIDWALL"
        n = {"B4F": 2, "B3F": 3, "B2F": 4, "B1F": 5}[p.level]
        if n < 5 and "_S" in p.name and not door:
            tc = ct + (-1.5 if p.name.endswith("S1") else 1.5)
            m = 400
            area = sum(chord(tc - 0.2 + 0.4 * (k + 0.5) / m) for k in range(m)) * 0.4 / m
            h = HS[n - 1] - TS[n - 1]
            assert vol == pytest.approx(area * h, rel=1e-4), p.name
        for x in p.pieces:
            if n < 5:
                for q in PM.mesh_faces(cfg, x):
                    for X, Y, _ in q:
                        s, t = cfg.to_station(X, Y)[:2]
                        assert math.hypot(s - cs, t - ct) <= ri + 1e-6
    assert len([d for d in e.rooms.doors]) == 2
    assert {i.layer for i in e.rooms.plan_items(e.cfg.station.floor_level(2) + 1.0, 2) if i.layer.startswith("PLAN_OUT")}
    secs = [i for i in e.rooms.section_items(9.0) if i.layer == "SEC_CONCRETE"]
    assert secs


def test_concrete_wall_priority_and_errors():
    cfg = vent_cfg(stair=False)
    cfg.rooms.append(RoomSpec(2, "창고", 6.0, 12.0, 2.01, 6.51, "창고"))                  # 칸막이벽 실이 맞닿아도 콘크리트 내벽이 남음
    cfg.validate()
    fl = next(x for x in cfg.room_layouts() if x.floor == 2)
    assert all(p.kind == CONCRETE for p in fl.partitions if p.axis == "s")
    for edit, msg in ((lambda c: setattr(c.rooms[0], "sep_t", 0.0), "두께"), (lambda c: setattr(c.rooms[0], "floor_to", 6), "끝 층"),
                      (lambda c: setattr(c.rooms[0], "floor_to", 1), "끝 층"), (lambda c: setattr(c.rooms[1], "s1", 12.5), "벗어")):
        c = vent_cfg(stair=False)
        edit(c)
        with pytest.raises(ValueError, match=msg):
            c.validate()


# ====================================================================== 여러 번 꺾는 계단
def test_turn_risers():
    sp = UStairSpec(riser_max=0.18, flight_rise_max=None)
    assert turn_risers(sp, 8.0)[0] == 1
    for lim, h in ((2.4, 8.0), (2.4, 33.57), (1.8, 5.0), (3.0, 3.75), (2.275, 8.01)):
        m, n, na, nbs = turn_risers(UStairSpec(riser_max=0.18, flight_rise_max=lim), h)
        r = h / n
        assert len(nbs) == m and sum(nbs) + m * na == n and set(nbs) <= {na, na - 1}
        assert r <= 0.18 + 1e-9 and na * r <= lim + 1e-9


@pytest.mark.parametrize("finish", [True, False])
def test_multi_turn_stair_geometry(tmp_path, finish):
    cfg = vent_cfg(rooms=False, finish=finish)
    cfg.validate()
    sp = cfg.ustairs[0]
    lays = cfg.ustair_layouts()
    assert [x.lower_floor for x in lays] == [2, 3, 4]
    assert len(lays[0].flight_risers) == 4 and len(lays[1].flight_risers) == 2 and len(lays[2].flight_risers) == 8
    s0, d = sp.s_start, sp.direction
    for lay in lays:
        flights = [p for p in lay.parts if p.kind.value == "FLIGHT"]
        lands = [p for p in lay.parts if p.kind.value == "LANDING"]
        m = len(lay.flight_risers) // 2
        assert len(flights) == 2 * m and len(lands) == 2 * m - 1 and lay.landings == 2 * m - 1
        tops = sorted(z for p in flights + lands for _, _, z in p.surfaces)
        zs = sorted({round(z, 6) for z in tops})
        assert all(b - a == pytest.approx(lay.riser, abs=2e-6) for a, b in zip(zs, zs[1:]))   # 같은 단높이로 이어짐
        assert len(zs) == lay.n_risers - 1                                             # 마지막 챌판 위 = 위층 바닥
        fronts = [p for p in lands if d * (p.strips[0].s0 + p.strips[-1].s1 - 2 * s0) < 0]
        assert len(fronts) == m - 1
        for p in fronts:                                                               # 공중 층 계단참 = 계단실 폭 × 층 계단참 길이
            a, b = p.strips[0].s0, p.strips[-1].s1
            assert sorted((a, b)) == pytest.approx(sorted((s0, s0 - d * sp.front))) and p.t_range == pytest.approx((sp.t_lo, sp.t_hi))
        op = lay.opening
        assert op.length == pytest.approx(lay.length) and lay.length < lay.block_range[1] - lay.block_range[0] + 1e-9
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "u.ifc"))
    names = [p.name for s in e.stairs.all_stairs() for p in s.parts] + [r.name for r in e.stairs.railing_elements()]
    assert len(names) == len(set(names))
    vol = {x.Name: x for c in ("IfcStairFlight", "IfcSlab", "IfcMember") for x in f.by_type(c)}
    for p in [p for s in e.stairs.all_stairs() for p in s.parts] + e.stairs.railing_elements()[::9]:
        want = p.shape.volume
        mesh = PM.mesh_volume([q for x in part_faces(cfg, p) for q in x])
        assert mesh == pytest.approx(want, rel=1e-6), p.name
        assert ifc_world_volume(vol[p.name]) == pytest.approx(want, rel=1e-6, abs=1e-9), p.name
    # 두 줄 핸드레일: 바퀴가 이어지는 곳마다 B 끝과 다음 A 시작이 같은 자리·높이
    first = min if d > 0 else max
    for a, b in [(lay, lay) for lay in lays] + list(zip(lays, lays[1:])):
        rail = lambda lay, g: [p for p in lay.railing if p.group == g and p.code == "RAIL"]
        pairs = zip(rail(a, "GUARD_B"), rail(b, "GUARD_A")[1:]) if a is b else [(rail(a, "GUARD_B")[-1], rail(b, "GUARD_A")[0])]
        for x, y in pairs:
            sx, sy = first(x.strips, key=lambda q: q.s0), first(y.strips, key=lambda q: q.s0)
            assert sx.s0 == pytest.approx(sy.s0) and sx.zt_at(sx.s0) == pytest.approx(sy.zt_at(sy.s0), abs=1e-6)
    assert sum(p.group == "GUARD_TOP" and p.code == "RAIL" for x in lays for p in x.railing) == 1


@pytest.mark.parametrize("finish", [True, False])
def test_all_members_no_overlap(finish):
    cfg = vent_cfg(finish=finish)
    e = StationCADEngine(cfg)
    us = e.stairs.all_stairs()
    M = [(p.name, _convex(q)) for s in us for p in s.parts for q in part_faces(cfg, p)]
    M += [(x.name, _convex(q)) for s in us for x in s.finishes + s.railings for q in part_faces(cfg, x)]
    M += [(s.name, _convex(fc)) for pk in e.slabs.slab_packages for s in pk.slabs for m in s.members for fc in _chunks_of(cfg, m)]
    M += [(f"{pw.name}", _convex(PM.mesh_faces(cfg, p))) for pw in e.rooms.partitions for p in pw.pieces]
    M += [(dp.name, _convex(PM.mesh_faces(cfg, dp.piece))) for dr in e.rooms.doors for dp in dr.parts]
    M += [(x.name, _convex(p.world_faces(cfg))) for x in e.shaft.elements for p in x.pieces]
    if finish:
        M += [(el.name, _convex(PM.mesh_faces(cfg, p))) for r in e.finishes.rooms for el in r.elements
              if el.code in ("FLOOR", "FILL", "WALL", "SKIRT", "CEILING") for p in el.pieces]
    rng = np.random.default_rng(5)
    c0, c1 = np.array(cfg.to_world(-0.8, -7.3)), np.array(cfg.to_world(12.8, 7.3))
    a, b = np.minimum(c0, c1), np.maximum(c0, c1)
    n = 100000
    P = np.column_stack([rng.uniform(a[0], b[0], n), rng.uniform(a[1], b[1], n), rng.uniform(59.0, 103.0, n)])
    owner, bad = _overlaps(M, P)
    assert not bad, bad[:5]
    hit = {M[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any(x.startswith("CW_") for x in hit) and any("FLIGHT" in x for x in hit)


def test_no_smoke_barrier_in_concrete_stairwell():
    """콘크리트 내벽으로 막은 계단실(용도 특별피난계단) 안 U자 계단 오프닝에는 제연경계벽 없음"""
    from smokewalls.smoke_layout import layout_smoke_barriers
    for use, n in (("기계실", 3), ("특별피난계단", 0)):
        cfg = vent_cfg(finish=False)
        cfg.smoke_settings.enabled = True
        cfg.rooms.append(RoomSpec(2, use, 0.0, 12.0, -6.51, 0.51 - 1.5, "계단실", floor_to=5, boundary=CONCRETE, sep_t=0.4))
        cfg.validate()
        assert len(layout_smoke_barriers(cfg)) == n


def test_multi_turn_errors():
    cfg = vent_cfg(rooms=False)
    cfg.ustairs[0].flight_rise_max = 0.0
    with pytest.raises(ValueError, match="런 높이 상한"):
        cfg.validate()
    cfg = vent_cfg(rooms=False)
    cfg.ustairs[0].flight_rise_max = 1.1                                               # 바퀴 높이 2.2 − 두께 < 머리 높이
    with pytest.raises(ValueError, match="높이"):
        cfg.validate()
    cfg = vent_cfg(rooms=False)                                                        # 내벽이 공중 층 계단참을 지남
    cfg.rooms = [RoomSpec(4, "기계실", 0.0, 3.2, -6.51, 6.51, "앞", boundary=CONCRETE, sep_t=0.2)]
    with pytest.raises(ValueError, match="겹칩니다"):
        cfg.validate()


# ====================================================================== 화면 입력 · 프로젝트 파일
def test_gui_vent_shaft_inputs(tmp_path):
    import tkinter as tk
    from gui.gui_app import StationBIMApp
    from gui.room_draft import B_CONCRETE, RoomDraft
    from gui.tk_adapter import TkAdapter
    from gui.ustair_draft import UStairDraft, preview
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    try:
        app = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)

        def put(k, v):
            app._set_entry(app.entries[k], v)
        for k, v in (("section", "원형 수직구"), ("floors", "3"), ("length", "12"), ("width", "13.02"), ("roof_t", "0.6"),
                     ("shaft_lining_t", "0.5"), ("shaft_inner_d", "12"), ("shaft_center_t", "0.51"), ("start_station", "0")):
            put(k, v)
        app._on_floors_changed()
        root.update()
        assert "slab_t_1" in app.entries and "slab_t_2" in app.entries and "slab_t_3" not in app.entries
        put("slab_t_1", "0.3")
        root.update()
        assert "12.51" not in app.station_tab._section_info.get() and "원 내경 12" in app.station_tab._section_info.get()
        h1 = float(app.entries["floor_height_1"].get())
        assert f"내공 높이 {h1 - 0.3:.2f}" in app.station_tab._clear_labels[1][0].get()
        d = app.room_tab.drafts
        d.items.append(RoomDraft(name="배기", floor=1, sta0="0", sta1="12", t0="-1", t1="2"))
        app.room_tab.render()
        app.room_tab.set_boundary(0, B_CONCRETE)
        app.room_tab.set_floor_to(0, 2)
        assert d.items[0].sep_t == "0.4"
        us = app.stair_tab.ustairs
        us.items.append(UStairDraft(lower_floor=1, upper_floor=2, sta_start="4.3", t_center="-3", flight_rise_max="1.5"))
        app.stair_tab.render()
        assert "바퀴" in preview(us.items[0], [8.0], 0.0)
        cfg = TkAdapter.collect_entries(app.entries, validate=False)
        assert cfg.station.mid_ts == [0.3, None] and cfg.station.mid_t_at(1) == 0.3 and cfg.station.mid_t_at(2) == cfg.station.mid_t
        sh = cfg.station.shaft
        assert (sh.inner_d, sh.center_s, sh.center_t) == (12.0, None, 0.51)
        r = cfg.rooms[0]
        assert (r.boundary, r.sep_t, r.floor, r.floor_to) == (CONCRETE, 0.4, 1, 2)
        assert cfg.ustairs[0].flight_rise_max == 1.5
        from gui.project_file import ProjectState
        import json
        st = ProjectState.from_dict(json.loads(json.dumps(app.collect_state().to_dict(), ensure_ascii=False)))
        for k in ("slab_t_1", "shaft_inner_d", "shaft_center_t"):
            put(k, "9")
        app.apply_state(st)
        cfg2 = TkAdapter.collect_entries(app.entries, validate=False)
        assert cfg2.station.mid_ts == [0.3, None] and cfg2.station.shaft == sh and cfg2.rooms == cfg.rooms and cfg2.ustairs == cfg.ustairs
        for k in ("slab_t_1", "slab_t_2", "shaft_inner_d", "shaft_center_s", "shaft_center_t"):            # 옛 파일
            st.fields.pop(k, None)
        app.apply_state(st)
        cfg3 = TkAdapter.collect_entries(app.entries, validate=False)
        assert cfg3.station.mid_ts == [] and cfg3.station.shaft.inner_d is None and cfg3.station.shaft.center_t is None
    finally:
        root.destroy()
