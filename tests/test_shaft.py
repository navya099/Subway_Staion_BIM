"""원형 수직구 정거장 (shafts/) + 에스컬레이터 없는 아치 연결통로 (inclines/, escalator_count = 0).

검증: 라이닝·박스 벽·원형 슬래브 체적 = 공식(다각형 넓이 × 높이) = 3D 메쉬 = IFC, 무작위 점으로 수직구 부재·연결통로·터널 라이닝
서로 겹침 없음, 연결통로 끝 = 라이닝 바깥 원의 현(꼭짓점 = 원 다각형 꼭짓점), 원형 층 실·기둥 = 원 안, 오류, 출력, GUI 입력.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dataclasses

import numpy as np
import pytest

from columns.column_params import ColumnParameters, ColumnRowSpec, FloorColumnSpec
from config.alignment import HeadingAlignment
from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import ShaftParams, StationParameters, TunnelParams
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from helper.box_piece import polygon_area
from helper.strip_member import strip_faces
from inclines.incline_spec import InclineSpec
from shafts import shaft_layout as SL
from test_incline import _convex, _ifc, _overlaps, side_scene

HS = [9.1, 6.4, 6.4, 6.4, 6.4, 7.6]          # 실무 도면: FL 75.06 · 84.16 · 90.56 · 96.96 · 103.36 · 109.76 (+ 개착 대합실 117.36)


def shaft_cfg(switch=104.6, cx=100.0, cy=60.0, heading=0.0, rows=None, **kw):
    st = StationParameters(length=30.0, width=30.0, floor_heights=list(HS), wall_ts=[1.0] * 6, floor_t=1.0, mid_t=0.6, roof_t=0.0,
                           section="shaft", shaft=ShaftParams(lining_t=0.9, switch_el=switch), **kw)
    h = math.radians(heading)
    al = HeadingAlignment(bp_station=-10.0, bp_x=cx - 25.0 * math.cos(h), bp_y=cy - 25.0 * math.sin(h), bp_z=75.06,
                          heading_deg=heading, length=50.0)
    cols = ColumnParameters(floors={f: FloorColumnSpec(rows=list(rows) if rows and f == 2 else []) for f in range(1, 7)})
    return StationProjectConfig(station=st, align=al, column=cols)


def scene(off=60.0, esc=0, path=None, **kw):
    """터널 정거장(x 축, FL 75.08) 옆 +y 쪽 수직구(중심 (100, off)) — 터널 +t 라이닝에서 수직구 최하층으로 연결통로"""
    B = StationProjectConfig(station=StationParameters(start_station=0.0, length=200.0, width=12.0, floor_heights=[7.0], wall_ts=[1.0],
                                                       section="tunnel", tunnel=TunnelParams(), mid_t=1.0, roof_t=1.0),
                             align=AlignmentConfig(bp_station=0.0, bp_x=0.0, bp_y=0.0, bp_z=75.08, ep_x=300.0, ep_y=0.0, ep_z=75.08))
    B.column.floors = {}
    B.name = "터널"
    A = shaft_cfg(cy=off)
    A.name = "수직구"
    A.inclines = [InclineSpec(target="터널", side=1, s=100.0, floor=1, escalator_count=esc, inner_width=12.0, wall_h=6.6,
                              arch_r=22.9, lining_t=0.5, floor_t=0.6, path=path or [], **kw)]
    B.linked = [LinkedStation("수직구", "full", A)]
    return B, A


def _ngon(r, angles):
    return 0.5 * r * r * sum(math.sin((b - a) % (2 * math.pi)) for a, b in zip(angles, angles[1:] + angles[:1]))


# ====================================================================== 본체
def test_body_volumes_formula_mesh_ifc(tmp_path):
    cfg = shaft_cfg()
    cfg.validate()
    e = StationCADEngine(cfg)
    assert not e.walls.wall_packages or not any(pk.walls for pk in e.walls.wall_packages)   # 개착 측벽 없음
    ang = SL.angles(cfg)
    ri, ro = SL.radii(cfg)
    zs = SL.z_switch(cfg)
    assert zs == pytest.approx(104.6 - 75.06)
    lin = next(x for x in e.shaft.elements if x.kind == "LINING")
    ring = _ngon(ro, ang) - _ngon(ri, ang)
    assert lin.volume() == pytest.approx(ring * zs, rel=1e-9)
    walls = {x.name: x for x in e.shaft.elements if x.kind == "WALL"}
    assert set(walls) == {"WALL_B2F_SHAFT", "WALL_B1F_SHAFT"}         # 전환 높이 위 층만 (B2F 는 일부)
    top = cfg.station.height
    b2 = walls["WALL_B2F_SHAFT"]
    assert min(p.z0 for p in b2.pieces) == pytest.approx(zs) and max(p.z1 for p in b2.pieces) == pytest.approx(cfg.station.floor_level(6))
    perim = 4 * 30.0 * 1.0 + 4 * 1.0 * 1.0                           # 내공 30 정사각 둘레 × 벽 1.0 (+ 네 모서리)
    assert b2.volume() == pytest.approx(perim * (cfg.station.floor_level(6) - zs), rel=1e-9)
    assert walls["WALL_B1F_SHAFT"].volume() == pytest.approx(perim * (top - cfg.station.floor_level(6)), rel=1e-9)
    for x in e.shaft.elements:
        assert sum(PM.mesh_volume(p.world_faces(cfg)) for p in x.pieces) == pytest.approx(x.volume(), rel=1e-9)
    # 슬래브: 원형 구간 = 원 다각형 넓이 × 두께, 박스 구간 = 내공 정사각, 천장 슬래브 없음 (두께 0)
    slabs = {s.name: s for pk in e.slabs.slab_packages for s in pk.slabs}
    assert "SLAB_B1F_ROOF" not in slabs
    expect = {"SLAB_B6F_FLOOR": _ngon(ro, ang) * 1.0, "SLAB_B1F_MID": 30.0 * 30.0 * 0.6}
    expect.update({f"SLAB_B{k}F_MID": _ngon(ri, ang) * 0.6 for k in (2, 3, 4, 5)})
    path = str(tmp_path / "s.ifc")
    e.generate_ifc(path)
    f, iv = _ifc(path)
    for name, v in expect.items():
        assert iv[name] == pytest.approx(v, rel=1e-6), name
    assert iv["SHAFT_LINING"] == pytest.approx(lin.volume(), rel=1e-6)
    assert iv["WALL_B2F_SHAFT"] == pytest.approx(b2.volume(), rel=1e-6)
    assert {w.ObjectType for w in f.by_type("IfcWall")} == {"SHAFT_LINING", "SHAFT_WALL"}


def test_rooms_and_columns_inside_circle():
    cfg = shaft_cfg(rows=[ColumnRowSpec(t_offset=12.0, interval=3.0, start_offset=1.0)])
    cfg.validate()
    ang = SL.angles(cfg)
    ri = SL.radii(cfg)[0]
    floors = {fl.floor: fl for fl in cfg.room_layouts()}
    for n in range(1, 7):
        area = sum(r.area for r in floors[n].rooms)
        assert area == pytest.approx(_ngon(ri, ang) if SL.circular_floor(cfg, n) else 900.0, rel=1e-9), n
    e = StationCADEngine(cfg)
    cols = [c for pk in e.columns.column_packages for c in pk.columns]
    assert cols                                                       # 원 안의 기둥만 남음 (t = 12 → s 15 ± 9)
    for c in cols:
        s = c.pos_x
        assert math.hypot(s - 15.0, 12.0) < ri
    assert len(cols) < 10


def test_shaft_errors():
    def bad(msg, **kw):
        cfg = shaft_cfg(**kw)
        with pytest.raises(ValueError, match=msg):
            cfg.validate()
    cfg = shaft_cfg()
    cfg.station.length = 31.0
    with pytest.raises(ValueError, match="같아야"):
        cfg.validate()
    bad("전환 표고에 걸칩니다", switch=103.0)                          # B5F 바닥 슬래브(102.76 ~ 103.36) 안
    cfg = shaft_cfg()
    cfg.station.wall_ts = [0.5] * 6
    with pytest.raises(ValueError, match="라이닝 두께"):
        cfg.validate()
    cfg = shaft_cfg()
    cfg.align = HeadingAlignment(bp_station=-10.0, bp_x=75.0, bp_y=60.0, bp_z=75.06, grade_permil=5.0, length=50.0)
    with pytest.raises(ValueError, match="수평"):
        cfg.validate()
    cfg = shaft_cfg()
    cfg.station.roof_t = -1.0
    with pytest.raises(ValueError, match="0 이상"):
        cfg.validate()
    # 승강장 기능은 꺼짐
    cfg = shaft_cfg()
    cfg.validate()
    assert cfg.platform.plat_thick == 0.0 and not cfg.train_settings.enabled


def test_no_switch_all_circular_with_roof():
    cfg = shaft_cfg(switch=None)
    cfg.station.roof_t = 1.0
    cfg.validate()
    e = StationCADEngine(cfg)
    assert [x.kind for x in e.shaft.elements] == ["LINING"]
    roof = next(s for pk in e.slabs.slab_packages for s in pk.slabs if s.name.endswith("_ROOF"))
    assert roof.cut_traps


# ====================================================================== 연결통로 (에스컬레이터 0대)
def _members(B, A, e):
    from engine.linked_engine import _chunks_of
    ae = e.linked.stations[0].engine
    ent = ae.entrances.entrances[0]
    out = []
    for el in ent.elements:
        out += [(el.name, _convex(strip_faces(ent.frame, st, *el.t_range))) for st in el.shape.strips]
        out += [(el.name, _convex(p.faces())) for p in el.pieces]
    for x in e.tunnel.elements:
        out += [(x.name, _convex(f)) for w in x.sweeps for f in w.convex_chunks(B)]
    for pk in e.slabs.slab_packages:
        out += [(s.name, _convex(f)) for s in pk.slabs for m in s.members for f in _chunks_of(B, m)]
    for x in ae.shaft.elements:
        out += [(f"{x.name}{k}", _convex(p.world_faces(A))) for k, p in enumerate(x.pieces)]
    for pk in ae.slabs.slab_packages:
        out += [(s.name, _convex(f)) for s in pk.slabs for m in s.members for f in _chunks_of(A, m)]
    return ent, out


@pytest.mark.parametrize("off", [60.0, 75.0])
def test_passage_no_overlap_random_points(off):
    B, A = scene(off=off)
    B.validate()
    e = StationCADEngine(B)
    ent, members = _members(B, A, e)
    fr, lay = ent.frame, ent.layout
    rng = np.random.default_rng(3)
    n = 50000
    P = []
    for u0, u1, zc in ((lay.u["end"] - 6.0, lay.u["end"] + 8.0, lay.ground), (0.0, 14.0, lay.z_floor)):
        u, v = rng.uniform(u0, u1, n), rng.uniform(-8.0, 8.0, n)
        P.append(np.column_stack([fr.px + u * fr.ux - v * fr.uy, fr.py + u * fr.uy + v * fr.ux, zc + rng.uniform(-3.0, 10.0, n)]))
    cx, cy = A.to_world(15.0, 0.0)
    P.append(np.column_stack([rng.uniform(cx - 18, cx + 18, n), rng.uniform(cy - 18, cy + 18, n), rng.uniform(73.0, 118.0, n)]))
    owner, bad = _overlaps(members, np.vstack(P))
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {"IS1_FLOOR", "IS1_WALL_L", "IS1_WALL_R", "IS1_ROOF_ARCH"} <= hit
    assert any(h.startswith("SHAFT_LINING") for h in hit) and any(h.startswith("TUNNEL_LINING") for h in hit)


def test_passage_end_on_circle_and_lining_cut():
    B, A = scene()
    B.validate()
    lay = A.incline_layouts[0]
    assert lay.attach == "SHAFT" and not lay.escalators
    assert lay.ground == pytest.approx(75.06) and lay.z_floor == pytest.approx(75.08)
    (name, p0, p1, slices), = A.shaft_cuts
    ang = SL.angles(A)
    assert any(abs(a - p0) < 1e-9 for a in ang) and any(abs(a - p1) < 1e-9 for a in ang)
    ro = SL.radii(A)[1]
    ao = 6.0 + 0.5
    assert abs(math.remainder(p1 - p0, 2 * math.pi)) == pytest.approx(2 * math.asin(ao / ro), rel=1e-9)
    cx, cy = A.to_world(15.0, 0.0)
    e = StationCADEngine(B)
    ent = e.linked.stations[0].engine.entrances.entrances[0]
    for el in ent.elements:                                           # 모든 부재 끝 = 현 (끝점의 원 중심 거리 ≤ 바깥 반지름, v = ±ao 는 원 위)
        last = max(el.pieces, key=lambda p: p.u1)
        d = [math.hypot(q[0] - cx, q[1] - cy) for q in last.rings()[1]]
        assert max(d) <= ro + 1e-9
        if el.code == "FLOOR":
            assert max(d) == pytest.approx(ro, abs=1e-9)                # v = ±ao 모서리 = 원 다각형 꼭짓점
        xe = math.sqrt(ro * ro - ao * ao)                              # 현 = 중심에서 축 방향 xe 인 연직면 (통로가 중심을 향함)
        for q in last.rings()[1]:
            assert -((q[0] - cx) * ent.frame.ux + (q[1] - cy) * ent.frame.uy) == pytest.approx(xe, abs=1e-9)
    # 걷는 면 = 직선 (아래 75.08 → 위 75.06), 에스컬레이터 없음
    assert ent.escalators == [] and ent.stair is None
    # 라이닝: 통로 자리를 뺀 만큼 줄어듦, 메쉬 = 조각
    lin = next(x for x in e.linked.stations[0].engine.shaft.elements if x.kind == "LINING")
    full = (_ngon(ro, ang) - _ngon(SL.radii(A)[0], ang)) * SL.z_switch(A)
    assert lin.volume() < full - 1.0
    assert sum(PM.mesh_volume(p.world_faces(A)) for p in lin.pieces) == pytest.approx(lin.volume(), rel=1e-9)


def test_passage_path_bent_not_radial_error():
    from passages.passage_spec import WORLD, PathVertex
    B, A = scene(path=[PathVertex(WORLD, 100.0, 20.0), PathVertex(WORLD, 108.0, 30.0)])
    B.validate()
    assert A.incline_layouts[0].attach == "SHAFT"
    B, A = scene()
    A.align = HeadingAlignment(bp_station=-10.0, bp_x=80.0, bp_y=60.0, bp_z=75.06, length=50.0)   # 중심 (105, 60) — 축이 비켜감
    with pytest.raises(ValueError, match="중심을 향하지"):
        B.validate()
    B, A = scene()
    A.inclines[0].inner_width, A.inclines[0].arch_r = 30.0, None
    with pytest.raises(ValueError, match="내경"):
        B.validate()
    B, A = scene()
    A.inclines[0].wall_h = 7.5
    with pytest.raises(ValueError, match="전환 높이"):
        B.validate()


def test_passage_ifc_and_outputs(tmp_path):
    B, A = scene()
    B.validate()
    e = StationCADEngine(B)
    path = str(tmp_path / "p.ifc")
    e.generate_ifc(path)
    f, iv = _ifc(path)
    asm = [x for x in f.by_type("IfcElementAssembly") if x.ObjectType == "INCLINE_SHAFT"]
    assert len(asm) == 1
    ae = e.linked.stations[0].engine
    lin = next(x for x in ae.shaft.elements if x.kind == "LINING")
    assert iv["SHAFT_LINING"] == pytest.approx(lin.volume(), rel=1e-6)
    ent = ae.entrances.entrances[0]
    for x in ent.elements:
        formula = x.shape.volume + sum(p.volume for p in x.pieces)
        assert iv[x.name] == pytest.approx(formula, rel=1e-6)
        assert sum(PM.mesh_volume(p.faces()) for p in x.pieces) == pytest.approx(sum(p.volume for p in x.pieces), rel=1e-9)
    # 2D: 수직구 단면·종단·평면 (단독)
    ea = StationCADEngine(A)
    assert any(it.name.startswith("SHAFT_LINING") for it in ea.shaft.section_items(15.0))
    assert any(it.name.startswith("WALL_B1F") for it in ea.shaft.profile_items(0.0))
    assert len(ea.shaft.plan_items(2.0)) == len(SL.angles(A)) - 1      # 통로 자리 고리 조각은 2m 높이에서 비어 있음
    ea.build_section_doc([15.0])
    ea.build_profile_doc()
    ea.build_plan_doc(floors=[1, 6])
    e.build_plan_doc(floors=[1])


def test_escalator_zero_box_station():
    """개착 정거장 위 끝 + 에스컬레이터 0대 (마감 켬): 걷는 면이 직선, 바닥 마감이 전 길이"""
    from test_incline import _members as inc_members
    from finishes.finish_spec import FinishSettings
    from engine.cad_engine import StationCADEngine as E
    cfg = side_scene(escalator_count=0)
    cfg.finish_settings = dataclasses.replace(FinishSettings(), enabled=True)
    cfg.validate()
    lay = cfg.incline_layouts[0]
    assert not lay.escalators
    e = E(cfg)
    ent = next(x for x in e.entrances.entrances if x.name == "IS1")
    names = {f.name for f in ent.finishes}
    assert "IS1_FIN_FLOOR1" in names and "IS1_FIN_FLOOR2" not in names
    _, members = inc_members(cfg, e)
    fin = [(f.name, _convex(p.faces())) for f in ent.finishes for p in f.pieces]
    rng = np.random.default_rng(5)
    fr = ent.frame
    n = 40000
    u, v = rng.uniform(0.0, lay.u["end"], n), rng.uniform(-3.5, 3.5, n)
    zc = np.array([lay.finish_ctx.nose(x) for x in u])
    P = np.column_stack([fr.px + u * fr.ux - v * fr.uy, fr.py + u * fr.uy + v * fr.ux, zc + rng.uniform(-1.0, 4.0, n)])
    owner, bad = _overlaps(members + fin, P)
    assert not bad, bad[:5]


def test_gui_section_collect():
    from gui.tk_adapter import TkAdapter

    class _E:
        def __init__(self, v):
            self.v = v

        def get(self):
            return self.v
    got = TkAdapter._collect_section({"section": _E("원형 수직구"), "shaft_lining_t": _E("0.9"), "shaft_switch_el": _E("104.6")})
    assert got["section"] == "shaft" and got["shaft"] == ShaftParams(lining_t=0.9, switch_el=104.6)
    got = TkAdapter._collect_section({"section": _E("원형 수직구"), "shaft_lining_t": _E("1.0"), "shaft_switch_el": _E("")})
    assert got["shaft"].switch_el is None
    from gui.incline_draft import InclineDraft
    sp = InclineDraft(target="터널", sta="100", esc_count="0").to_spec("경사갱 1")
    assert sp.escalator_count == 0
    assert polygon_area([(0, 0), (1, 0), (1, 1)]) > 0
