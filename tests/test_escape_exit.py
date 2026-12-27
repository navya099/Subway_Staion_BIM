"""특별피난계단 지상 구간 (수직구 정거장 4단계-2): 층 바닥보다 높은 통로 시작 + 실 안 진입 계단·계단실 + 계단만 있는 출입구.
치수 = 실무 예 (개구부 1.5 × 2.3 이 바닥 위 2.7, 계단참 1.5, 통로 벽·슬래브 0.4, 단너비 0.27, 계단참 1.23, 지표까지 8.49)"""
import dataclasses
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifcopenshell
import numpy as np
import pytest

from config.master_config import StationProjectConfig
from engine.cad_engine import StationCADEngine
from entrances.entrance_spec import EntranceSpec
from helper import prism_member as PM
from helper.strip_member import strip_faces
from passages.passage_spec import EntryStairSpec, PassageSpec, PathVertex
from test_incline import _convex, _overlaps
from test_roof_exits import config, ifc_volume, mesh

W, WT, DZ, GROUND, S0 = 1.5, 0.4, 2.7, 8.49, 30.0
FACE = 15.8                                                   # 본체 외벽 바깥면


def passage(side=-1, entry=True, turn=1, **kw):
    t = side * (FACE + 3.869 - WT - W / 2)
    base = dict(name="EX", floor=1, start_dz=DZ, inner_width=W, inner_height=2.3, wall_t=WT, floor_t=WT, roof_t=WT, top_haunch_w=0.2,
                top_haunch_h=0.2, lean_t=0.14, lean_ext=0.15, entry_stair=EntryStairSpec(riser_max=0.176, tread=0.27) if entry else None,
                path=[PathVertex("station", S0, None, None), PathVertex("station", S0, t, 0.0), PathVertex("station", S0 + turn * 2.0, t, 0.0)])
    return PassageSpec(**{**base, **kw})


def entrance(**kw):
    base = dict(passage="EX", ground_el=GROUND, escalator=False, stair_width=W, wall_t=WT, haunch_w=0.2, haunch_h=0.2, lean_t=0.14,
                lean_ext=0.15, parapet=0.385, riser_max=0.176, tread=0.27, landing_len=1.23, lower_margin=0.65, top_margin=0.83, floor_follow=True)
    return EntranceSpec(**{**base, **kw})


def scene(finish=False, sp=None, en=None, **kw) -> StationProjectConfig:
    c = config(finish=finish, ev=False, **kw)
    c.roof_exits, c.escalators, c.stairs = [], [], []
    c.station.ground_el = None
    c.passages, c.entrances = [sp or passage()], [en or entrance()]
    return c


@pytest.fixture(scope="module", params=[False, True], ids=["구조", "마감"])
def eng(request):
    return StationCADEngine(scene(request.param))


def test_opening_and_stair(eng):
    """개구부 = FL + 2.7 ~ 5.0, 계단 도착·계단참 = 통로 바닥(마감면), 단높이 × 단수 = 높이차"""
    cfg = eng.cfg
    op, = cfg.wall_openings()
    assert op[1:7] == pytest.approx((1, -1, S0 - W / 2, S0 + W / 2, DZ, DZ + 2.3))
    pas = cfg.passage_layouts()[0]
    assert [v.z for v in pas.vertices] == pytest.approx([DZ] * 3)
    lay, = cfg.entry_stair_layouts()
    fs = cfg.finish_settings
    p_ffl = fs.for_room("통로").ffl if fs.enabled else 0.0
    r_ffl = fs.for_room("특별피난계단").ffl if fs.enabled else 0.0
    assert lay.n_risers * lay.riser == pytest.approx(DZ + p_ffl - r_ffl) and lay.riser <= 0.176 + 1e-9
    assert lay.s_at(lay.run) == pytest.approx(S0 - W / 2) and lay.landing_end == pytest.approx(S0 + W / 2)
    assert lay.t_range == pytest.approx((-15.0, -15.0 + W))
    land = next(p for p in lay.parts if p.kind.name == "LANDING")
    assert land.surfaces[0][2] == pytest.approx(DZ + p_ffl)
    band = 0.2 * math.hypot(1.0, lay.riser / 0.27)
    clear = land.strips[0].zb0
    assert clear == pytest.approx(DZ + p_ffl - (fs.stair.depth if fs.enabled else 0.0) - band)
    wall = next(w for pk in eng.walls.wall_packages for w in pk.walls if w.name.endswith("_L"))
    assert sum(mesh(PM.mesh_faces(cfg, m)) for m in wall.members) == pytest.approx((60 * 5.2 - W * 2.3) * 0.8, rel=1e-6)


def test_stairwell(eng):
    """계단실 = 첫 챌판 앞 계단 폭 ~ 계단참 끝, 본체 벽에 붙음, 앞 벽에 방화문"""
    cfg = eng.cfg
    lay, = cfg.entry_stair_layouts()
    room = next(r for r in cfg.rooms if r.auto == "EST:EX")
    h = cfg.room_settings.partition_t / 2
    ft = cfg.finish_settings.for_room("특별피난계단") if cfg.finish_settings.enabled else None
    f = ft.pface if ft is not None and ft.wall_t > 0 else 0.0
    assert (room.s0, room.s1) == pytest.approx((lay.spec.s_start - W - f - h, S0 + W / 2 + f + h))
    assert (room.t0, room.t1) == pytest.approx((-15.0, -15.0 + W + f + h))
    fl = cfg.room_layouts()[0]
    door, = fl.doors
    assert door.name == "EX_D1" and "방화문" in str(door.spec.kind if hasattr(door, "spec") else door.kind)
    # 두 번 검증해도 자동 실은 하나
    cfg.validate()
    assert [r.auto for r in cfg.rooms].count("EST:EX") == 1


def test_stair_only_entrance(eng):
    """계단을 따라가는 바닥: 첫 챌판 = 하부 여유, 바닥 상면 = 계단 슬래브 하면, 계단참 아래 수평, 천장 = 피치선 + 머리 높이"""
    lay = eng.cfg.entrance_layouts()[0]
    assert lay.u["stair0"] == pytest.approx(0.65)
    assert lay.stair.n_risers == 33 and lay.stair.flight_risers == [17, 16]
    assert lay.u["end"] == pytest.approx(0.65 + 31 * 0.27 + 1.23 + 0.27 + 0.83 + WT)
    floor = next(p for p in lay.box_parts if p.code == "FLOOR_S")
    under = [(s.s0, s.s1, s.zb0, s.zb1) for p in lay.stair.parts for s in p.strips]
    top = lambda u: next(s.zt_at(u) for s in floor.strips if s.s0 - 1e-9 <= u <= s.s1 + 1e-9)
    for a, b, z0, z1 in under:
        m = (a + b) / 2
        assert top(m) == pytest.approx((z0 + z1) / 2, abs=1e-6)
    u_l = 0.65 + 16 * 0.27 + 0.27 + 0.4                       # 계단참 아래 (꺾임 뒤): 상·하면 수평, 두께 = 바닥 두께
    st = next(s for s in floor.strips if s.s0 <= u_l < s.s1)
    assert st.zt_at(u_l) - st.zb_at(u_l) == pytest.approx(WT, abs=1e-6)
    # 천장 하면 − 디딤판 코 ≥ 머리 높이
    roof = next(p for p in lay.box_parts if p.code == "ROOF")
    for p in lay.stair.parts:
        for ua, _, z in p.surfaces:
            ua += lay.stair.start
            for s in roof.strips:
                if s.s0 - 1e-9 <= ua <= s.s1 + 1e-9:
                    assert s.zb_at(ua) - z >= 2.1 - 1e-6


@pytest.mark.parametrize("kw", [{}, dict(sp=dict(side=1, turn=-1, direction=-1)), dict(sp=dict(enclose=False)), dict(grade=8.0),
                                dict(sp=dict(landing_len=2.5, width=1.3))], ids=["기본", "반대", "계단실 없음", "구배", "긴 계단참"])
@pytest.mark.parametrize("finish", [False, True], ids=["구조", "마감"])
def test_no_overlap_and_volumes(kw, finish):
    kw = dict(kw)
    s = dict(kw.pop("sp", {}))
    es = {k: s.pop(k) for k in ("direction", "enclose", "landing_len", "width") if k in s}
    p = passage(**s)
    p.entry_stair = dataclasses.replace(p.entry_stair, **es)
    if finish and not es.get("enclose", True):               # 천장 마감이 있는 실에서는 머리 높이가 모자람 → 층을 높임
        with pytest.raises(ValueError, match="머리 높이"):
            StationCADEngine(scene(True, p, **kw))
        return
    e = StationCADEngine(scene(finish, p, **kw))
    mem = members(e)
    rng = np.random.default_rng(3)
    P = np.vstack([rng.uniform(lo, hi, (60, 3)) for _, (_, _, lo, hi) in mem])
    got, bad = _overlaps(mem, P, 0.02 if kw.get("grade") else 1e-4)     # 구배: 수평 통로 ↔ 구배를 따르는 실 부재 수 mm
    assert not bad, sorted({b[:2] for b in bad})[:12]
    hit = " ".join({mem[k][0] for k in set(got.tolist()) if k >= 0})      # 시험이 실제로 부재를 지남
    assert all(x in hit for x in ("EX_계단_LANDING", "S1_FLOOR", "EN1_FLOOR_S", "EN1_STAIR"))
    for x in e.stairs.all_stairs():
        for q in x.parts + x.finishes:
            assert q.shape.volume == pytest.approx(sum(mesh(strip_faces(e.cfg, st, *q.t_range)) for st in q.shape.strips), rel=1e-6)


def members(e):
    """[(이름, 볼록 조각)] — 본체(측벽·바닥)·진입 계단·통로 구조/마감·출입구·실 마감·칸막이벽·문, 통로 시작 둘레만"""
    from engine.linked_engine import _chunks_of
    cfg = e.cfg
    v0 = cfg.passage_layouts()[0].vertices[0]
    lo, hi = np.array([v0.x - 12, v0.y - 12, -2.0]), np.array([v0.x + 12, v0.y + 12, 12.0])
    out = []

    def add(name, faces):
        P = np.array([q for f in faces for q in f], dtype=float)
        if (P.max(axis=0) < lo).any() or (P.min(axis=0) > hi).any() or np.ptp(P, axis=0).min() < 1e-9:
            return
        N, d, a, b = _convex(faces)
        out.append((name, (N, d, np.maximum(a, lo), np.minimum(b, hi))))

    def strips(name, frame, t_range, ss):
        for s in ss:
            if max(s.zt - s.zb0, s.zt_end - s.zb1) > 1e-6:
                add(name, strip_faces(frame, s, *t_range))
    for pk in e.slabs.slab_packages:
        for x in pk.slabs:
            for m in x.members:
                for f in _chunks_of(cfg, m):
                    add(x.name, f)
    for pk in e.walls.wall_packages:
        for w in pk.walls:
            for m in w.members:
                for f in _chunks_of(cfg, m):
                    add(w.name, f)
    for x in e.stairs.all_stairs():
        for q in x.parts + x.finishes:
            strips(q.name, cfg, q.t_range, q.shape.strips)
    for p in e.passages.all_passages():
        for x in p.elements:
            for q in x.pieces:
                add(x.name, q.faces())
    for x in e.passage_finishes.elements:
        for q in x.pieces:
            add(x.name, q.faces())
    for ent in e.entrances.entrances:
        for n, m in e.entrances.strip_members(ent):
            strips(n, ent.frame, m.t_range, m.shape.strips)
        for x in ent.elements:
            for q in x.pieces:
                add(x.name, q.faces())
    room = [(x.name, x.pieces) for x in e.finishes.all_elements()] + [(x.name, x.pieces) for x in e.rooms.partitions]
    room += [(d.name, [p.piece]) for d in e.rooms.doors for p in d.parts]
    for n, pcs in room:
        for p in pcs:
            for f in ([p.faces()] if hasattr(p, "faces") else _chunks_of(cfg, p)):
                add(n, f)
    return out


# ====================================================================== 접합부 벽 마감 자리 (계단실 벽을 끄면 대합실 벽 마감이 구조 벽에서 떨어져 있음)
@pytest.mark.parametrize("side", [-1, 1])
def test_landing_reaches_wall_behind_panel(side):
    """계단실 없음 + 마감: 계단은 벽 마감 표면에 붙고, 계단참은 벽 마감을 비운 자리로 구조 벽까지 이어짐"""
    p = passage(side=side, turn=1)
    p.entry_stair = dataclasses.replace(p.entry_stair, enclose=False)
    c = scene(True, p)
    c.station.floor_heights = [8.0]                           # 천장 마감 아래 머리 높이
    c.finish_settings.table = {k: dataclasses.replace(t, ceiling_h=5.6) if t.ceiling and k != "통로" else t
                               for k, t in c.finish_settings.table.items()}
    c.entrances = [entrance(ground_el=10.0)]
    e = StationCADEngine(c)
    lay, = c.entry_stair_layouts()
    face = c.finish_settings.for_room("대합실").face
    assert face > 0 and max(abs(t) for t in lay.t_range) == pytest.approx(15.0 - face)
    ext = lay.parts[-1]
    assert sorted(abs(t) for t in ext.t_range) == pytest.approx([15.0 - face, 15.0])
    mem = members(e)
    rng = np.random.default_rng(5)
    got, bad = _overlaps(mem, np.vstack([rng.uniform(lo, hi, (80, 3)) for _, (_, _, lo, hi) in mem]), 1e-4)
    assert not bad, sorted({b[:2] for b in bad})[:12]


# ====================================================================== 출력
def test_ifc(eng, tmp_path):
    f = ifcopenshell.open(eng.generate_ifc(str(tmp_path / "m.ifc")))
    st = next(s for s in f.by_type("IfcStair") if s.Name == "EX_계단")
    subs = [o for r in st.IsDecomposedBy for o in r.RelatedObjects]
    assert sorted(o.is_a() for o in subs) == ["IfcSlab", "IfcStairFlight"]
    data = next(s for s in eng.stairs.all_stairs() if s.name == "EX_계단")
    for o in subs:
        assert ifc_volume(o) == pytest.approx(next(p for p in data.parts if p.name == o.Name).shape.volume, rel=1e-5)
    assert any(d.Name == "EX_D1" for d in f.by_type("IfcDoor"))
    assert any(s.Name == "EX_계단실" for s in f.by_type("IfcSpace"))
    ent = next(a for a in f.by_type("IfcElementAssembly") if a.Name == "EN1")
    fl = next(o for r in ent.IsDecomposedBy for o in r.RelatedObjects if o.Name.endswith("FLOOR_S"))
    data = next(x for x in eng.entrances.entrances[0].elements if x.name == fl.Name)
    assert ifc_volume(fl) == pytest.approx(data.volume, rel=1e-5)


def test_drawings_and_viewer(eng, tmp_path):
    from exporter.web_viewer import build_web_data
    names = lambda items: {i.name for i in items}
    assert "EX_계단" in names(eng.stairs.plan_items(2.0, 1))
    assert any(n.startswith("EX_계단") for n in names(eng.stairs.section_items(S0 - 2.0)))
    eng.build_plan_doc()
    eng.build_profile_doc()
    eng.build_path_profile_doc(["EX"])
    data = build_web_data(eng)[0]
    assert any("EX_계단" in str(x) for x in data["elements"])


def test_transfer_passage_entry():
    """환승통로도 시작 높이 + 진입 계단 (끝은 상대 층 그대로)"""
    from config.alignment_config import AlignmentConfig
    from config.linked_station import LinkedStation
    from config.station_config import StationParameters
    from passages.passage_spec import TransferSpec
    A = scene(False)
    A.passages, A.entrances = [], []
    x, y = A.to_world(S0, 45.0)
    ux, uy = math.cos(A.theta_at(0)), math.sin(A.theta_at(0))
    B = StationProjectConfig(station=StationParameters(start_station=0.0, length=40.0, width=14.0, floor_heights=[6.0], wall_ts=[0.8]),
                             align=AlignmentConfig(bp_station=-30.0, bp_x=x - 50 * ux, bp_y=y - 50 * uy, bp_z=DZ + 0.5,
                                                   ep_x=x + 100 * ux, ep_y=y + 100 * uy, ep_z=DZ + 0.5))
    A.linked = [LinkedStation("상대", "box", B)]
    A.transfers = [TransferSpec(target="상대", target_floor=1, floor=1, start_dz=DZ, inner_width=W, inner_height=2.3,
                                entry_stair=EntryStairSpec(), path=[PathVertex("station", S0, None, None), PathVertex("station", S0, 20.0, 0.0),
                                                                    PathVertex("station", S0, 30.0, None)])]
    A.validate()
    lay, = A.entry_stair_layouts()
    assert lay.passage == "TR1" and lay.side == 1 and lay.n_risers * lay.riser == pytest.approx(DZ)
    pas, = A.passage_layouts()
    assert pas.vertices[0].z == pytest.approx(DZ) and pas.vertices[-1].z == pytest.approx(B.lv(20.0) - B.station.offset)


@pytest.mark.parametrize("change, msg", [
    (dict(start_dz=0.0), "시작 높이"), (dict(start_dz=-1.0), "시작 높이"), (dict(start_dz=3.2), "내공 높이"),
    (dict(es=dict(direction=0)), "오르는 방향"), (dict(es=dict(landing_len=1.0)), "계단참 길이"),
    (dict(es=dict(headroom=3.0)), "머리 높이"), (dict(es=dict(width=0.9)), "방화문"),
    (dict(s=3.0), "내공을 벗어납니다"), (dict(en=dict(escalator=True)), "에스컬레이터가 없을 때"),
    (dict(en=dict(stair_offset=-0.5)), "하부 여유"), (dict(stair=True), "겹칩니다")], ids=str)
def test_errors(change, msg):
    from stairs.stair_spec import StairSpec
    ch = dict(change)
    es, en, s, stair = ch.pop("es", {}), ch.pop("en", {}), ch.pop("s", None), ch.pop("stair", False)
    p = passage(**ch)
    p.entry_stair = dataclasses.replace(p.entry_stair, **es)
    if s is not None:
        for v in p.path:
            v.x += s - S0
    c = scene(False, p, entrance(**en))
    if stair:
        from openings.opening_kind import OpeningKind
        from openings.opening_spec import OpeningSpec
        c.openings = [OpeningSpec(OpeningKind.STAIR, s_start=S0 - 3, length=2.0, t_center=-14.0, width=1.5, slabs=[0], name="구멍")]
        msg = "오프닝 구멍 위"
    with pytest.raises(ValueError, match=msg):
        c.validate()
    assert StairSpec


def test_branch_and_plain_passage_unchanged():
    """시작 높이 0 = 예전 그대로 (개구부 하단 = FL), 분기 통로에는 쓸 수 없음"""
    c = scene(False, passage(entry=False, start_dz=0.0), entrance(ground_el=5.79))
    c.validate()
    assert c.wall_openings()[0][5] == 0.0 and c.entry_stair_layouts() == [] and not [r for r in c.rooms if r.auto]
    sub = passage(entry=False, name="EX2", parent="EX", path=[PathVertex("station", S0 + 1, None, None), PathVertex("station", S0 + 1, -24.0, 0.0)])
    c = scene(False, passage(entry=False), entrance())
    c.passages.append(sub)
    with pytest.raises(ValueError, match="분기 통로"):
        c.validate()


# ====================================================================== 화면
from test_gui import app                                      # noqa: E402,F401


def test_gui(app, tmp_path):                                  # noqa: F811
    from gui import project_file as PF
    app.passage_tab.add_passage()
    it = app.passage_tab.drafts.items[0]
    assert (it.start_dz, it.entry) == ("0", False)
    assert (0, "en_width") not in app.passage_tab._vars
    app.passage_tab.set_entry(0, True)
    v = app.passage_tab._vars
    for key, text in (("start_dz", "2.7"), ("en_riser", "0.176"), ("en_tread", "0.27"), ("en_landing", "1.6"), ("inner_width", "1.5")):
        v[(0, key)].set(text)
    c = app.passage_tab._combos[(0, "en_dir")]
    c.current(1)
    c.event_generate("<<ComboboxSelected>>")
    app.root.update()
    sp, = app.passage_tab.drafts.to_specs(0.0)
    assert (sp.start_dz, sp.entry_stair) == (2.7, EntryStairSpec(direction=-1, landing_len=1.6, riser_max=0.176, tread=0.27))
    assert "진입 계단: 약 16단" in app.passage_tab._info_vars[0][0].get()
    app.entrance_tab.add_entrance()
    ev = app.entrance_tab._vars
    ev[(0, "floor_follow")].set(True)
    assert not app.entrance_tab.drafts.to_specs()[0].floor_follow            # 에스컬레이터가 있으면 쓰지 않음
    ev[(0, "escalator")].set(False)
    assert app.entrance_tab.drafts.to_specs()[0].floor_follow
    path = str(tmp_path / "p.ssbim")
    PF.save_project(path, app.collect_state())
    st = PF.open_project(path)
    assert (st.passage_drafts[0].start_dz, st.passage_drafts[0].entry, st.entrance_drafts[0].floor_follow) == ("2.7", True, True)
