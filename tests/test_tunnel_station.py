"""대단면 터널 정거장 2단계: 본체 단면 = 1-아치 (tunnels/tunnel_layout.py · tunnel_engine.py).

검증: 단면 다각형 독립 성질(반시계·면적 = 외곽 − 내공 − 바닥), 무작위 점으로 부재끼리 겹침 없음·외곽 = 콘크리트,
체적 = 단면 면적 × 길이(곡선 보정) = 3D 메쉬 = IFC 형상, 내공 박스 검사·미지원 기능 오류, 2D 항목, GUI 수집.
"""
import os
import random

import numpy as np
import pytest

from config.station_config import StationParameters, TunnelParams
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from helper.section_sweep import SectionSweep, signed_area, triangulate
from passages.passage_spec import PassageSpec, PathVertex
from test_curved import curved_cfg
from test_patch import make_cfg
from tunnels import section_geom as S
from tunnels import tunnel_layout as T


def tunnel_cfg(floors=2, curved=False, **tp):
    cfg = curved_cfg() if curved else make_cfg(floors=floors)
    st = cfg.station
    st.section, st.tunnel = "tunnel", TunnelParams(**tp)
    st.floor_heights, st.wall_ts = [6.0] * floors, [1.0] * floors
    st.mid_t, st.roof_t = 1.0, 1.0
    cfg.column.floors = {}
    return cfg


def _in(poly, p):
    """점이 다각형 안 (짝홀 규칙 — 오목 다각형도)"""
    x, y = p
    c = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            c = not c
    return c


def _near(poly, p, d):
    """점이 다각형 변에서 d 이내"""
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = x1 - x0, y1 - y0
        k = max(0.0, min(1.0, ((p[0] - x0) * dx + (p[1] - y0) * dy) / (dx * dx + dy * dy or 1.0)))
        if (p[0] - x0 - k * dx) ** 2 + (p[1] - y0 - k * dy) ** 2 < d * d:
            return True
    return False


def test_section_polygons():
    cfg = tunnel_cfg()
    sec, st = T.tunnel_section(cfg), cfg.station
    g = sec.geom
    assert g.left_end[1] == pytest.approx(0.0, abs=1e-9) and g.right_end[1] == pytest.approx(0.0, abs=1e-9)   # 내공 바닥선 = FL
    assert sec.half == pytest.approx(-g.left_end[0], abs=1e-9)
    assert signed_area(sec.inner) > 0 and signed_area(sec.lining) > 0
    assert min(p[1] for p in sec.lining) == pytest.approx(-st.floor_t, abs=1e-9)
    # 라이닝 = 외곽 − 내공 − 바닥 슬래브 (같은 원호, 표본 간격만 다름)
    assert S.area(sec.lining) == pytest.approx(g.outer_area - g.area - 2 * sec.half * st.floor_t, rel=2e-3)
    # 삼각 분할 넓이 = 다각형 넓이 (오목 'C' 모양)
    for poly in (sec.lining, sec.inner):
        tris = triangulate(poly)
        assert len(tris) == len(poly) - 2
        assert sum(signed_area([poly[a], poly[b], poly[c]]) for a, b, c in tris) == pytest.approx(signed_area(poly), rel=1e-12)
        assert all(signed_area([poly[a], poly[b], poly[c]]) > 0 for a, b, c in tris)


@pytest.mark.parametrize("widths", [[], [28.0, 24.0, None]])
def test_members_disjoint_and_fill_outer(widths):
    """구간 가운데 단면: 외곽 안 & 내공(FL 위) 밖 = 정확히 라이닝 또는 바닥 슬래브, 내공 안 = 날개·중간 슬래브·빈 곳 중 하나
    (층별 내공 폭: 중간 슬래브 가운데 = 아래층 내공 폭)"""
    cfg = tunnel_cfg(floors=3, R1=18.0, R2=13.0)
    st, sec = cfg.station, T.tunnel_section(cfg)
    st.widths = widths
    cfg.validate()
    floor = [(-sec.half, -st.floor_t), (sec.half, -st.floor_t), (sec.half, 0.0), (-sec.half, 0.0)]
    mids = [[(-st.width_at(i) / 2, st.floor_level(i + 1) - st.mid_t), (st.width_at(i) / 2, st.floor_level(i + 1) - st.mid_t),
             (st.width_at(i) / 2, st.floor_level(i + 1)), (-st.width_at(i) / 2, st.floor_level(i + 1))] for i in range(1, st.floors)]
    slabs = {x.name: x for pk in StationCADEngine(cfg).slabs.slab_packages for x in pk.slabs}
    for i in range(1, st.floors):                                          # 엔진 중간 슬래브 = 아래층 내공 폭
        assert slabs[f"SLAB_{st.level_name(i + 1)}_MID"].shape.width == pytest.approx(st.width_at(i))
    wings = [p for i in range(1, st.floors) for _, p in T.mid_wings(cfg, i)]
    assert len(wings) == 2 * (st.floors - 1)
    rnd = random.Random(3)
    tb, zb = sec.outer_half + 0.5, sec.top + 0.5
    hits = 0
    for _ in range(40000):
        p = (rnd.uniform(-tb, tb), rnd.uniform(-st.floor_t - 0.5, zb))
        n = sum(_in(q, p) for q in [sec.lining, floor] + mids + wings)
        assert n <= 1, p
        outer, inner = _in(sec.geom.outer, p), _in(sec.inner, p)
        if _near(sec.lining, p, 0.02):                                      # 원호 표본 차이 (100점 ↔ 3° 현)
            continue
        if outer and not inner:
            assert n == 1, p
            hits += 1
        if not outer:
            assert n == 0, p
    assert hits > 1000


def _ifc_volumes(path):
    import ifcopenshell
    import ifcopenshell.geom
    f = ifcopenshell.open(path)
    s = ifcopenshell.geom.settings()
    s.set(s.USE_WORLD_COORDS, True)
    out = {}
    for el in f.by_type("IfcWall") + f.by_type("IfcSlab"):
        sh = ifcopenshell.geom.create_shape(s, el)
        v = np.array(sh.geometry.verts).reshape(-1, 3)
        fc = np.array(sh.geometry.faces).reshape(-1, 3)
        out[el.Name] = (np.einsum("ij,ij->i", v[fc[:, 0]], np.cross(v[fc[:, 1]], v[fc[:, 2]])).sum() / 6.0,
                        el.ContainedInStructure[0].RelatingStructure.Name, el.is_a())
    return out


@pytest.mark.parametrize("curved", [False, True])
def test_volume_formula_mesh_ifc(tmp_path, curved):
    cfg = tunnel_cfg(curved=curved)
    e = StationCADEngine(cfg)
    st, sec = cfg.station, T.tunnel_section(cfg)
    names = {x.name: x for x in e.tunnel.elements}
    assert set(names) == {"TUNNEL_LINING", "TUNNEL_BULKHEAD_START", "TUNNEL_BULKHEAD_END", "SLAB_B1F_MID_WL", "SLAB_B1F_MID_WR"}
    assert not e.walls.wall_packages                                      # 측벽·마감벽 없음
    slabs = {s.name: s for pk in e.slabs.slab_packages for s in pk.slabs}
    assert set(slabs) == {"SLAB_B2F_FLOOR", "SLAB_B1F_MID"}               # 천장 슬래브 없음
    w = st.wall_t_at(1)
    lin = names["TUNNEL_LINING"]
    exact = S.area(sec.lining) * (st.length + 2 * w)
    rel = 1e-4 if curved else 1e-9
    if not curved:
        assert lin.volume(cfg) == pytest.approx(exact, rel=1e-12)
        assert slabs["SLAB_B2F_FLOOR"].shape.volume == pytest.approx(2 * sec.half * st.floor_t * (st.length + 2 * w), rel=1e-12)
    for x in e.tunnel.elements:
        mesh = sum(PM.mesh_volume(sw.faces(cfg)) for sw in x.sweeps)
        assert mesh > 0                                                   # 바깥 법선
        assert mesh == pytest.approx(x.volume(cfg), rel=rel)
    path = str(tmp_path / "t.ifc")
    e.generate_ifc(path)
    iv = _ifc_volumes(path)
    for x in e.tunnel.elements:
        v, storey, cls = iv[x.name]
        assert v == pytest.approx(x.volume(cfg), rel=rel)
        assert storey == x.level
        assert cls == ("IfcSlab" if x.kind == "WING" else "IfcWall")
    assert iv["SLAB_B2F_FLOOR"][0] == pytest.approx(slabs["SLAB_B2F_FLOOR"].shape.volume, rel=rel)


def test_3d_and_2d_items(tmp_path):
    cfg = tunnel_cfg()
    e = StationCADEngine(cfg)
    doc = e.build_3d_doc()
    layers = {f.dxf.layer for f in doc.modelspace().query("3DFACE")}
    assert {"STRUCT_WALL", "STRUCT_SLAB"} <= layers
    assert all(x.source_element for x in e.tunnel.elements)
    sec = T.tunnel_section(cfg)
    items = [it for it in e.tunnel.section_items(50.0)]
    lin = next(it for it in items if it.name == "TUNNEL_LINING")
    base = cfg.lv(50.0) - cfg.station.offset
    assert len(lin.pts) == len(sec.lining) and lin.pts[0][1] == pytest.approx(base + sec.lining[0][1])
    assert {it.name for it in items} == {"TUNNEL_LINING", "SLAB_B1F_MID_WL", "SLAB_B1F_MID_WR"}   # 막이는 단부에만
    plan = e.tunnel.plan_items(2.0)
    assert len([it for it in plan if it.name.startswith("TUNNEL_LINING")]) == 2   # 양옆 라이닝
    assert len([it for it in plan if it.name.startswith("TUNNEL_BULKHEAD")]) == 2
    prof = [it.name for it in e.tunnel.profile_items(0.0)]
    assert prof.count("TUNNEL_LINING") == 1 and "TUNNEL_BULKHEAD_START" in prof
    for fn, args in (("generate_section_dxf", ([50.0],)), ("generate_plan_dxf", ()), ("generate_profile_dxf", ())):
        assert os.path.exists(getattr(e, fn)(*args, str(tmp_path / f"{fn}.dxf")) if args else getattr(e, fn)(str(tmp_path / f"{fn}.dxf")))


def test_top_floor_has_no_columns():
    from columns.column_params import ColumnParameters
    from test_patch import user_example
    cfg = tunnel_cfg(floors=3, R1=18.0, R2=13.0)
    cfg.column = user_example()
    assert isinstance(cfg.column, ColumnParameters)
    e = StationCADEngine(cfg)
    levels = {pk.level for pk in e.columns.column_packages if pk.columns}
    assert "B1F" not in levels and "B3F" in levels


def test_box_must_fit_and_params_checked():
    cfg = tunnel_cfg(R1=9.0, R2=6.0)
    cfg.station.width = 14.0
    with pytest.raises(ValueError, match="아치 내공 밖"):
        cfg.validate()
    cfg = tunnel_cfg()
    cfg.station.width = 40.0
    with pytest.raises(ValueError, match="내공 바닥 폭"):
        cfg.validate()
    for bad, msg in (({"R2": 20.0}, "R2"), ({"ts": 0.0}, "라이닝 두께"), ({"top_angle": 120.0, "r2_angle": 130.0}, "180°")):
        with pytest.raises(ValueError, match=msg):
            tunnel_cfg(**bad).validate()
    with pytest.raises(ValueError, match="본체 단면 종류"):
        StationParameters(section="arch").validate()


def test_unsupported_features():
    cfg = tunnel_cfg()
    cfg.passages = [PassageSpec(floor=1, path=[PathVertex("station", 50.0, None, 0.0), PathVertex("station", 50.0, -30.0, 0.0)])]
    with pytest.raises(ValueError, match="출구통로"):
        cfg.validate()


def test_box_mode_unchanged():
    cfg = make_cfg(floors=2)
    e = StationCADEngine(cfg)
    assert not e.tunnel.elements and e.tunnel not in e.sub_engines
    assert len(e.walls.wall_packages) == 2


def test_sweep_cut_intervals():
    sw = SectionSweep("X", [(0, 0), (4, 0), (4, 3), (3, 3), (3, 1), (1, 1), (1, 3), (0, 3)], 0.0, 10.0)   # U 자
    assert SectionSweep._cuts(sw.poly, 1, 2.0) == [(0, 1), (3, 4)]
    assert SectionSweep._cuts(sw.poly, 0, 2.0) == [(0, 1)]
    assert SectionSweep._cuts(sw.poly, 1, 5.0) == []


def test_gui_collect_section():
    from gui.tk_adapter import TkAdapter

    class V:
        def __init__(self, v):
            self.v = v

        def get(self):
            return self.v
    e = {"section": V("터널 (1-아치)"), "tun_R1": V("15"), "tun_top_angle": V("90"), "tun_R2": V("11"),
         "tun_r2_angle": V("69"), "tun_ts": V("0.7")}
    d = TkAdapter._collect_section(e)
    assert d["section"] == "tunnel" and d["tunnel"] == TunnelParams(15.0, 90.0, 11.0, 69.0, 0.7)
    assert TkAdapter._collect_section({"section": V("개착 박스")}) == {}
    assert TkAdapter._collect_section({}) == {}
    e["tun_R1"] = V("x")
    with pytest.raises(ValueError, match="R1"):
        TkAdapter._collect_section(e)


def test_floor_widths_rooms_finishes_volumes(tmp_path):
    """층별 내공 폭 (터널): 넓은 층 = 양쪽 전 길이 내공 확폭 → 실·승강장·마감이 넓은 내공, 날개는 그 밖, 체적 = 메쉬 = IFC"""
    from config.widening import platform_ranges, widenings_of
    cfg = tunnel_cfg()
    st = cfg.station
    st.widths = [23.0, None]
    cfg.finish_settings.enabled = True
    cfg.validate()
    ws = widenings_of(cfg)
    assert {(w.side, tuple(w.floors), w.amount) for w in ws} == {(1, (1,), 2.5), (-1, (1,), 2.5)} and not cfg.widenings
    rooms = {r.name: r for fl in cfg.room_layouts() for r in fl.rooms}
    assert rooms["B2F_승강장층"].rects == [(0.0, st.length, -11.5, 11.5)]
    assert rooms["B1F_대합실"].rects == [(0.0, st.length, -9.0, 9.0)]
    (l0, _), (_, r1) = platform_ranges(cfg)
    assert (l0, r1) == (pytest.approx(-11.5), pytest.approx(11.5))
    e = StationCADEngine(cfg)
    sec = [it for it in e.platform.section_items(100.0) if it.name.startswith("PLAT_")]   # 2D 도 넓어진 승강장 (조각)
    assert min(p[0] for it in sec for p in it.poly) == pytest.approx(-11.5)
    assert max(p[0] for it in sec for p in it.poly) == pytest.approx(11.5)
    plan = [it for it in e.platform.plan_items(2.0) if it.name.startswith("PLAT_")]
    assert len(plan) == 2 and sum(1 for it in plan if it.label) == 2
    wings = {x.name: x for x in e.tunnel.elements if x.kind == "WING"}
    for _, poly in T.mid_wings(cfg, 1):
        assert min(abs(p[0]) for p in poly) == pytest.approx(11.5)
    fin = {r.name: r for r in e.finishes.rooms}
    fl = next(el for el in fin["FIN_B2F_승강장층"].elements if el.name.endswith("_FLOOR"))
    vol = sum(PM.mesh_volume(PM.mesh_faces(cfg, p)) for p in fl.pieces)
    w_pl = 11.5 - cfg.platform.slab_t_ranges(st.width)[1][0]               # 한쪽 승강장 슬래브 폭 (넓어짐)
    t_fl = cfg.finish_settings.for_room("승강장층").floor_t
    assert vol == pytest.approx(2 * w_pl * st.length * t_fl, rel=1e-6)
    path = str(tmp_path / "w.ifc")
    e.generate_ifc(path)
    iv = _ifc_volumes(path)
    for x in wings.values():
        assert iv[x.name][0] == pytest.approx(x.volume(cfg), rel=1e-9)
        assert sum(PM.mesh_volume(sw.faces(cfg)) for sw in x.sweeps) == pytest.approx(x.volume(cfg), rel=1e-9)
    mid = next(x for pk in e.slabs.slab_packages for x in pk.slabs if x.name == "SLAB_B1F_MID")
    assert iv["SLAB_B1F_MID"][0] == pytest.approx(mid.shape.volume, rel=1e-9)
    assert mid.shape.volume == pytest.approx(23.0 * st.mid_t * st.length, rel=1e-9)


def test_floor_widths_checked():
    cfg = tunnel_cfg()
    cfg.station.widths = [16.0, None]
    with pytest.raises(ValueError, match="기준 내공 폭 W"):
        cfg.validate()
    cfg.station.widths = [None, 22.0]                                       # 위층은 아치가 좁음
    with pytest.raises(ValueError, match="B1F 내공 박스"):
        cfg.validate()
    cfg.station.widths = [40.0, None]
    with pytest.raises(ValueError, match="B2F 내공 폭"):
        cfg.validate()
    cfg.station.widths = [23.0]
    with pytest.raises(ValueError, match="개수"):
        cfg.validate()
    box = make_cfg(floors=2)
    box.station.widths = [20.0, None]
    with pytest.raises(ValueError, match="터널 단면 정거장만"):
        box.validate()


def test_floor_widths_gui(tmp_path):
    import tkinter as tk
    from gui.gui_app import StationBIMApp
    from gui.tk_adapter import TkAdapter
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    try:
        app = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
        root.update()
        e = app.entries
        assert e["clear_w_1"].get() == "" and "clear_w_2" in e
        assert TkAdapter.collect_entries(e, validate=False).station.widths == []
        e["clear_w_1"].insert(0, "23")
        st = TkAdapter.collect_entries(e, validate=False).station
        assert st.widths == [23.0, None] and st.width_at(1) == 23.0 and st.width_at(2) == st.width
        path = str(tmp_path / "w.ssbim")
        assert app._save_to(path)
        app.on_new()
        assert app.entries["clear_w_1"].get() == ""
        assert app.on_open(path)
        assert app.entries["clear_w_1"].get() == "23"
    finally:
        root.destroy()
