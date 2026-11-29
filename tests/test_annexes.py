"""부속 박스(본체 밖 구조물): 본체 측벽 옆·출구통로 끝 배치, 작은 정거장(벽·슬래브·실·문·마감·기구), 개구부, 겹침, 출력, 입력"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gzip

import ifcopenshell
import ifcopenshell.util.element as ue
import numpy as np
import pytest

from annexes.annex_layout import box_faces
from annexes.annex_spec import AnnexSpec
from engine.cad_engine import StationCADEngine
from entrances.entrance_spec import EntranceSpec
from gui.annex_draft import AnnexDraft, AnnexDrafts
from gui.project_file import ProjectState, open_project, save_project
from gui.room_draft import DoorDraft, RoomDraft, RoomDrafts
from helper import prism_member as PM
from rooms.room_spec import DoorSpec, RoomSpec
from test_finishes import cfg_with, ifc_world_volume
from test_fixtures import lit
from test_passage_finish import cfg_pf

TOILETS = [RoomSpec(2, "화장실", 0, 5, -0.5, 3.0, name="남", doors=[DoorSpec("-t", 2.5)]),
           RoomSpec(2, "화장실", 7, 12, -0.5, 3.0, name="여", doors=[DoorSpec("-t", 9.5)])]


def wall_cfg(curved=False, side=1, s=60.0, **kw):
    cfg = cfg_with(no_cols=not curved, curved=curved, table=lit())
    cfg.annexes = [AnnexSpec(name="WC", floor=2, s=s, side=side, default_use="복도", rooms=list(TOILETS), **kw)]
    return cfg


def passage_cfg(**kw):
    cfg = cfg_pf()
    cfg.passages = cfg.passages[:1]
    cfg.finish_settings.table = lit()
    cfg.annexes = [AnnexSpec(name="T", host="passage", length=10, width=6, **kw)]
    return cfg


@pytest.fixture(scope="module")
def eng():
    return StationCADEngine(wall_cfg())


def sub_of(eng, k=0):
    return eng.annexes.annexes[k]


# ===================================================== 배치
@pytest.mark.parametrize("side", [1, -1])
def test_wall_host_frame_floor_and_openings(side):
    cfg = wall_cfg(side=side)
    cfg.validate()
    a = cfg.annex_layouts()[0]
    st, sp, pl = cfg.station, a.spec, a.place
    out = st.width / 2 + st.wall_t_at(2)
    # 붙는 면(박스 −t 벽 바깥면) = 본체 측벽 바깥면, 박스 +t = 본체에서 멀어지는 쪽
    sub = a.sub
    c = sub.to_world(sp.length / 2 - sp.shift, -sp.width / 2 - sp.wall_t)
    assert np.allclose(c, cfg.to_world(60.0, side * out), atol=1e-9)
    far = sub.to_world(sp.length / 2, sp.width / 2)
    assert cfg.to_station(*far)[1] * side > out
    assert pl.fl == pytest.approx(cfg.lv(60.0) - st.offset + st.floor_level(2)) and sub.lv(3.0) - sub.station.offset == pytest.approx(pl.fl)
    assert [sub.station.level_name(k) for k in (1,)] == ["B2F"]
    assert ("WC", 2, side, 59.0, 61.0) == cfg.wall_openings()[-1][:5] and cfg.wall_openings()[-1][-1] == "ANNEX"
    assert sub.wall_openings() == [("WC_OPEN", 1, -1, 5.0, 7.0, 0.0, 2.5, "ANNEX")]


def test_passage_host_sits_at_end_perpendicular():
    cfg = passage_cfg(shift=1.0)
    cfg.validate()
    a = cfg.annex_layouts()[0]
    sg = cfg.passage_layouts()[0].segments[-1]
    end = (sg.x + sg.ux * sg.length, sg.y + sg.uy * sg.length)
    sp, sub = a.spec, a.sub
    assert a.place.open == pytest.approx((5 - 1 - 2.0, 5 - 1 + 2.0, cfg.passages[0].inner_height))
    assert np.allclose(sub.to_world(4.0, -sp.width / 2 - sp.wall_t), end, atol=1e-9)            # 통로 끝 = 개구부 중심의 벽 바깥면
    d = np.array(sub.to_world(4.0, 1.0)) - np.array(sub.to_world(4.0, 0.0))
    assert np.allclose(d, (sg.ux, sg.uy), atol=1e-9)                                           # 박스 +t = 통로 방향
    assert a.place.fl == pytest.approx(sg.z) and a.place.hole is None
    assert not [o for o in cfg.wall_openings() if o[-1] == "ANNEX"]


@pytest.mark.parametrize("mut, msg", [
    (lambda c: setattr(c.annexes[0], "host", "x"), "위치 기준"),
    (lambda c: setattr(c.annexes[0], "floor", 9), "층이"),
    (lambda c: setattr(c.annexes[0], "s", 0.5), "본체 길이"),
    (lambda c: setattr(c.annexes[0], "heights", [4.5, 4.5, 4.5]), "맨 위층"),
    (lambda c: setattr(c.annexes[0], "open_h", 4.3), "개구부 높이"),
    (lambda c: setattr(c.annexes[0], "shift", 6.0), "박스 내공 길이"),
    (lambda c: setattr(c.annexes[0], "width", 0.0), "내공 깊이"),
    (lambda c: c.annexes.append(AnnexSpec(name="WC", floor=2, s=150, side=1)), "중복"),
    (lambda c: c.annexes.append(AnnexSpec(floor=2, s=66, side=1)), "부속 박스 WC"),
    (lambda c: c.annexes[0].rooms.append(RoomSpec(3, "창고", 1, 2, 1, 2)), "박스 층"),
    (lambda c: c.annexes[0].rooms.append(RoomSpec(2, "창고", 4, 8, 1, 2)), "겹칩니다"),
])
def test_wall_host_errors(mut, msg):
    cfg = wall_cfg()
    mut(cfg)
    with pytest.raises(ValueError, match=msg):
        cfg.validate()


def test_thicker_neighbour_floor_wall_is_reported():
    cfg = wall_cfg()
    cfg.station.wall_ts = [1.2, 1.0, 1.0]
    with pytest.raises(ValueError, match="B3F 외벽이 B2F 보다 0.20m 두꺼워"):
        cfg.validate()
    cfg.annexes[0].heights = [7.0]
    cfg.station.wall_ts = [1.0, 1.0, 1.3]
    with pytest.raises(ValueError, match="B1F 외벽"):
        cfg.validate()


def test_overlaps_with_other_structures():
    cfg = wall_cfg(s=50.0)
    from passages.passage_spec import PassageSpec, station_path
    cfg.passages = [PassageSpec(floor=2, path=station_path([(52, 10, None), (52, 25, 0)]), name="P")]
    with pytest.raises(ValueError, match="출구통로 P"):
        cfg.validate()
    cfg.passages[0] = PassageSpec(floor=2, path=station_path([(80, 10, None), (80, 25, 0)]), name="P")
    cfg.validate()
    cfg = passage_cfg()
    cfg.validate()
    for mut, msg in ((lambda c: setattr(c.passages[0], "close_end", True), "끝 폐합"),
                     (lambda c: setattr(c.annexes[0], "host_name", "없음"), "찾을 수 없습니다"),
                     (lambda c: c.entrances.append(EntranceSpec(passage="A", ground_el=200.0)), "출입구"),
                     (lambda c: setattr(c.annexes[0], "heights", [3.0]), "통로 내공 높이")):
        c = passage_cfg()
        mut(c)
        with pytest.raises(ValueError, match=msg):
            c.validate()


def test_curved_station_wall_host_tolerates_bend():
    cfg = wall_cfg(curved=True, s=60.0)
    StationCADEngine(cfg)


# ===================================================== 작은 정거장 (벽·슬래브·실·문·마감·기구)
def test_annex_contents(eng):
    a = sub_of(eng)
    e = a.engine
    walls = [w for pk in e.walls.wall_packages for w in pk.walls]
    assert sorted(w.name for w in walls) == ["WC_WALL_B2F_END", "WC_WALL_B2F_L", "WC_WALL_B2F_R", "WC_WALL_B2F_START"]
    assert {w.level for w in walls} == {"B2F"}
    rooms = {r.name for fl in a.sub.room_layouts() for r in fl.rooms}
    assert rooms == {"남", "여", "B2F_복도"} and len(e.rooms.doors) == 2
    assert {f.room for f in e.finishes.rooms} == rooms and e.fixtures.elements
    sp = a.layout.spec
    vol_walls = sum(m.shape.volume for w in walls for m in w.members)
    clear_h = sp.heights[0] - sp.roof_t
    full = (2 * (sp.length + 2 * sp.wall_t) * sp.wall_t + 2 * sp.width * sp.wall_t) * clear_h
    assert vol_walls == pytest.approx(full - 2.0 * 2.5 * sp.wall_t, rel=1e-9)                  # 박스 벽 − 개구부
    # 본체 측벽도 같은 자리 개구부
    st_w = [w for pk in eng.walls.wall_packages for w in pk.walls if w.openings]
    assert sum(o.name.startswith("OPEN_WC_") for w in st_w for o in w.openings) == 1
    assert eng.warnings == []


def test_annex_room_finish_hole_and_no_station_hole_for_passage():
    eng = StationCADEngine(wall_cfg())
    e = sub_of(eng).engine
    wall = [p for f in e.finishes.all_elements() if f.code == "WALL" and f.room == "B2F_복도" for p in f.pieces]
    sp = sub_of(eng).layout.spec
    # 붙는 쪽(박스 −t) 벽 마감은 개구부 자리(s 5~7, 0 ~ 2.5)를 비움
    near = [p for p in wall if PM.t_range(p)[1] < -sp.width / 2 + 0.5]
    assert near
    for p in near:
        s0, s1 = PM.s_range(p)
        z0 = PM.z_off(e.cfg, p)
        assert not (s0 < 6.0 < s1 and z0 < 1.0 < z0 + p.shape.height)


# ===================================================== 출력
def test_ifc_volumes_storeys_and_spaces(tmp_path, eng):
    f = ifcopenshell.open(eng.generate_ifc(tmp_path / "a.ifc"))
    by = {x.Name: x for x in f.by_type("IfcProduct") if x.Name}
    e = sub_of(eng).engine
    for w in [w for pk in e.walls.wall_packages for w in pk.walls] + [s for pk in e.slabs.slab_packages for s in pk.slabs]:
        x = by[w.name]
        assert ue.get_container(x).Name == "B2F"
        vol = getattr(w, "net_volume", None) or w.volume
        assert ifc_world_volume(x) == pytest.approx(vol, rel=1e-6), w.name
    for nm in ("남", "여", "B2F_복도"):
        assert by[nm].is_a("IfcSpace") and ue.get_aggregate(by[nm]).Name == "B2F"
    assert {d.Name for d in f.by_type("IfcDoor")} >= {d.name for d in e.rooms.doors}
    ops = [o.Name for o in f.by_type("IfcOpeningElement")]
    assert {"OPEN_WC_WALL_B2F_R", "OPEN_WC_OPEN_WALL_B2F_L"} <= set(ops)                         # 본체 측벽 · 박스 벽 개구부


def test_3d_and_web_viewer(eng):
    doc = eng.build_3d_doc()
    box = np.array([v for q in box_faces(sub_of(eng).layout) for v in q])
    lo, hi = box.min(axis=0), box.max(axis=0)
    e = sub_of(eng).engine
    pts = np.array([v for w in [w for pk in e.walls.wall_packages for w in pk.walls] + [s for pk in e.slabs.slab_packages for s in pk.slabs] for x in w.source_element
                    for v in (x.dxf.vtx0, x.dxf.vtx1, x.dxf.vtx2)])
    assert pts.min(axis=0) == pytest.approx(lo, abs=1e-6) and pts.max(axis=0) == pytest.approx(hi, abs=1e-6)
    assert doc is not None
    from exporter.web_viewer import build_web_data
    data, packed = build_web_data(eng)
    names = {x["name"] for x in data["elements"]}
    assert {"WC_WALL_B2F_L", "남", "WC_PW_B2F_S1"} <= names or {"WC_WALL_B2F_L", "WC_PW_B2F_S1"} <= names
    assert {d["name"] for d in data["doors"]} >= {d.name for d in e.rooms.doors}
    buf = gzip.decompress(packed)
    fx = {x.name for x in e.fixtures.elements if x.kind == "LIGHT"}
    st = eng.cfg.station
    for it in (x for x in data["instances"] if x["layer"] == "FIN_LIGHT"):
        rows = np.frombuffer(buf, np.float32, it["count"] * 10, it["items"]).reshape(-1, 10).astype(float)
        for x, y, z, *_, s, h, eid in rows:
            nm = data["elements"][int(eid)]["name"]
            if nm in fx:
                from preview.preview_render import station_of
                sv = float(station_of(eng.cfg, np.array([[x + data["origin"][0], y + data["origin"][1]]]), -300, st.length + 300)[0])
                assert s == pytest.approx(sv, abs=2e-3) and 2.0 < h - st.floor_level(2) < 4.0
                fx.discard(nm)
    assert not fx
    from exporter.dae_exporter import element_materials
    mats = element_materials(eng)
    tile = {mats[x.dxf.handle].name for f in e.finishes.all_elements() if f.room == "남" and f.code == "WALL" for x in f.source_element}
    assert tile and "콘크리트" not in tile


def test_2d_views(eng):
    plan = eng.build_plan_doc(floors=[2])
    texts = [x.dxf.text for x in plan.modelspace().query("TEXT")]
    assert any("WC ANNEX" in t for t in texts) and any(t.startswith("남") for t in texts)
    assert not any("WC ANNEX" in x.dxf.text for x in eng.build_plan_doc(floors=[1]).modelspace().query("TEXT"))
    sec = eng.annexes.section_items(60.0)
    assert {i.layer for i in sec} >= {"SEC_CONCRETE", "SEC_FINISH"}
    out = eng.cfg.station.width / 2 + eng.cfg.station.wall_t_at(2)
    assert min(i.u0 for i in sec if "OPEN_FIN" not in i.name) >= out - 1e-6                        # 본체 왼쪽 바깥 (개구부 둘레 마감은 본체 벽 속)
    assert eng.annexes.section_items(30.0) == []
    from engine.outer_views import profile_outer_items
    assert any(i.label and "WC ANNEX" in i.label[0] for i in profile_outer_items(eng, "left"))
    assert not any(i.label and "WC ANNEX" in i.label[0] for i in profile_outer_items(eng, "right"))


def test_no_annex_changes_nothing():
    a, b = StationCADEngine(cfg_with(no_cols=True)), cfg_with(no_cols=True)
    assert a.annexes is None and "annexes" not in b.__dict__ or b.annexes == []


# ===================================================== 입력
def test_drafts_split_rooms_and_project_file(tmp_path):
    d = AnnexDraft(name="WC", floor=2, sta="160", side="오른쪽 (−t)", heights="4.5, 4", length="12")
    sp = d.to_spec("박스", 100.0, [RoomSpec(2, "화장실", 0, 5, 0, 3)])
    assert (sp.s, sp.side, sp.heights, sp.length, len(sp.rooms)) == (60.0, -1, [4.5, 4.0], 12.0, 1)
    d2 = AnnexDraft(host="출구통로 끝", host_name="A")
    assert d2.to_spec("박스", 0.0).host == "passage" and d2.to_spec("박스", 0.0).host_name == "A"
    rd = RoomDrafts()
    rd.items = [RoomDraft(sta0="110", sta1="120"), RoomDraft(zone="WC", sta0="1", sta1="4", doors=[DoorDraft(center="2")])]
    main, zones = rd.split_specs(100.0)
    assert [r.s0 for r in main] == [10.0] and zones["WC"][0].s0 == 1.0 and zones["WC"][0].doors[0].center == 2.0
    ad = AnnexDrafts()
    ad.items = [d]
    with pytest.raises(ValueError, match="구역 'X'"):
        ad.to_specs(0.0, {"X": []})
    st = ProjectState()
    st.annex_drafts = [d, d2]
    st.room_drafts = rd.items
    save_project(tmp_path / "a.ssbim", st)
    back = open_project(tmp_path / "a.ssbim")
    assert back.annex_drafts == [d, d2] and back.room_drafts[1].zone == "WC"
    for bad, msg in ((dict(heights=""), "층 높이"), (dict(length="0"), "내공 길이"), (dict(side="?"), "붙는 쪽")):
        with pytest.raises(ValueError, match=msg):
            AnnexDraft(**bad).to_spec("박스", 0.0)


# ===================================================== 개구부 둘레 마감
def _faces_inside(faces, q, tol):
    c = np.mean([np.mean(f, axis=0) for f in faces], axis=0)
    for f in faces:
        f = np.asarray(f, dtype=float)
        n = np.cross(f[1] - f[0], f[2] - f[0])
        if np.linalg.norm(n) < 1e-12:
            continue
        if np.dot(n, c - f[0]) > 0:
            n = -n
        if np.dot(n, q - f[0]) > tol:
            return False
    return True


def _no_overlap(mine, others, n=40, seed=3):
    import random
    rng = random.Random(seed)
    box = lambda fs: (np.min([v for f in fs for v in f], axis=0), np.max([v for f in fs for v in f], axis=0))
    obs = [(nm, fs, *box(fs)) for nm, fs in others]
    for name, fs in mine:
        lo, hi = box(fs)
        near = [(nm, f2) for nm, f2, l2, h2 in obs if f2 is not fs and np.all(l2 <= hi + 1e-6) and np.all(h2 >= lo - 1e-6)]
        for _ in range(n):
            q = lo + (hi - lo) * np.array([rng.random() for _ in range(3)])
            if not _faces_inside(fs, q, -1e-7):
                continue
            hit = next((nm for nm, f2 in near if _faces_inside(f2, q, -1e-6)), None)
            assert hit is None, (name, hit, q)


def _station_faces(eng):
    cfg = eng.cfg
    out = [(w.name, PM.mesh_faces(cfg, m)) for pk in eng.walls.wall_packages for w in pk.walls for m in w.members]
    out += [(s.name, PM.mesh_faces(cfg, m)) for pk in eng.slabs.slab_packages for s in pk.slabs for m in s.members]
    out += [(x.name, PM.mesh_faces(cfg, p)) for x in eng.finishes.all_elements() for p in x.pieces]
    return out


def test_reveal_finish_layout_and_band(eng):
    a = sub_of(eng)
    sp, pl = a.layout.spec, a.layout.place
    rv = {x.code + str(i): x for i, x in enumerate(a.reveal)}
    codes = [x.code for x in a.reveal]
    assert codes.count("WALL") == 2 and codes.count("BAND") == 2 and "FLOOR" in codes
    t_b = -sp.width / 2 - sp.wall_t
    out = eng.cfg.station.width / 2 + eng.cfg.station.wall_t_at(2)
    m_band, b_band = [x for x in a.reveal if x.code == "BAND"]                                     # 본체 벽 속 반 + 박스 벽 속 반
    assert m_band.cfg is eng.cfg and b_band.cfg is a.sub
    for p in m_band.pieces:
        assert PM.t_range(p) == pytest.approx((out - 0.1, out))                                    # 본체 좌표 (왼쪽 측벽)
    for p in b_band.pieces:
        assert PM.t_range(p) == pytest.approx((t_b, t_b + 0.1))
    ws = eng.cfg.station.wall_t_at(2)
    m_wall, b_wall = [x for x in a.reveal if x.code == "WALL"]
    f_st = eng.cfg.finish_settings.for_room("대합실")
    assert min(PM.t_range(p)[0] for p in m_wall.pieces) == pytest.approx(out - ws - f_st.face)       # 본체 실 벽 마감 표면부터
    u0, u1, h = pl.open
    assert max(PM.s_range(p)[1] for p in m_wall.pieces) == pytest.approx(61.0) and min(PM.s_range(p)[0] for p in m_wall.pieces) == pytest.approx(59.0)
    assert max(PM.s_range(p)[1] for p in b_wall.pieces) == pytest.approx(u1) and min(PM.s_range(p)[0] for p in b_wall.pieces) == pytest.approx(u0)
    assert rv and all(x.material for x in a.reveal) and m_band.material == "스테인리스"
    cfg = wall_cfg()
    cfg.finish_settings.enabled = False
    assert StationCADEngine(cfg).annexes.annexes[0].reveal == []


def test_reveal_no_overlap_and_volumes(tmp_path, eng):
    a = sub_of(eng)
    mine = [(x.name, PM.mesh_faces(x.cfg, p)) for x in a.reveal for p in x.pieces]
    _no_overlap(mine, mine + _station_faces(eng) + _station_faces(a.engine))
    f = ifcopenshell.open(eng.generate_ifc(tmp_path / "r.ifc"))
    by = {x.Name: x for x in f.by_type("IfcCovering")}
    for x in a.reveal:
        assert sum(PM.mesh_volume(PM.mesh_faces(x.cfg, p)) for p in x.pieces) == pytest.approx(x.volume, rel=1e-6)
        assert ifc_world_volume(by[x.name]) == pytest.approx(x.volume, rel=1e-6)
        assert ue.get_container(by[x.name]).Name == "B2F"
    from exporter.dae_exporter import element_materials
    eng.build_3d_doc()
    mats = element_materials(eng)
    band = next(x for x in a.reveal if x.code == "BAND")
    assert {mats[e.dxf.handle].name for e in band.source_element} == {"스테인리스"}
    sec = [i for i in eng.annexes.section_items(60.0) if "OPEN_FIN" in i.name]
    assert sec


def test_passage_finish_runs_into_box_and_box_wall_hole():
    eng = StationCADEngine(passage_cfg())
    a = sub_of(eng)
    sg = eng.cfg.passage_layouts()[0].segments[-1]
    ft_b = eng.cfg.finish_settings.for_room("화장실")
    wl = eng.passage_finishes.element("A", "WALL")
    L = sg.length
    assert max(p.a1 for p in wl.pieces) == pytest.approx(L + a.layout.spec.wall_t + ft_b.face)
    assert max(p.a1 for p in eng.passage_finishes.element("A", "FLOOR").pieces) == pytest.approx(L + a.layout.spec.wall_t)
    ft = eng.cfg.finish_settings.for_room("통로")
    u0, u1, _ = a.layout.place.open
    assert a.sub.annex_holes["T_OPEN"][0] == pytest.approx((u0 + ft.face - ft.wall_t, u1 - ft.face + ft.wall_t, 0.0, ft.ffl + ft.ceiling_h))
    # 박스 벽 마감은 통로 벽 마감 개구부만 비움 (패널 끝 = 통로 벽 마감재 뒷면)
    near = [p for x in a.engine.finishes.all_elements() if x.code == "WALL" for p in x.pieces if PM.t_range(p)[1] < -a.layout.spec.width / 2 + 0.2
            and PM.t_range(p)[1] - PM.t_range(p)[0] < 0.1]
    ends = sorted({round(v, 6) for p in near for v in PM.s_range(p)})
    assert pytest.approx(u0 + ft.face - ft.wall_t) in ends and pytest.approx(u1 - ft.face + ft.wall_t) in ends
    pf = [(x.name, p.faces()) for x in eng.passage_finishes.elements for p in x.pieces]
    _no_overlap(pf, pf + _station_faces(a.engine))
