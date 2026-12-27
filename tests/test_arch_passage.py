"""아치 단면 환승통로 + 원형 수직구에서 시작 + 상대 층 FL 보다 높은 개구부.
치수 = 수직구 ↔ 기존 노선 지하5층 환승통로 실무 예 (내공 7.8, R1 5.58 / 60°, R2 2.22, S.L 2.91, 꼭대기 5.58, 라이닝 0.4, 바닥 0.5, 몰탈 0.3)"""
import math
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pytest

from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from helper.box_piece import polygon_area
from passages import passage_arch as PA
from passages.passage_spec import STATION, JointSpec, PassageSpec, PathVertex, TransferSpec
from shafts import shaft_layout as SL
from test_incline import _convex as convex, _overlaps
from test_shaft import _ngon, shaft_cfg

ARCH = dict(section="arch", inner_width=7.8, inner_height=5.58, wall_t=0.4, floor_t=0.5, roof_t=0.4, top_haunch_w=0.0, top_haunch_h=0.0,
            fill_t=0.3, lean_t=0.1, lean_ext=0.0, arch_r=5.58, arch_angle=60.0)
END = dict(open_w=4.5, open_h=2.7, col_w=0.8, girder_h=1.2, girder_b=1.57)
U20 = (math.sin(math.radians(20.0)), math.cos(math.radians(20.0)))
EL_A, EL_B = 96.96, 95.71 + 1.57                               # 수직구 4층 FL, 상대 개구부 하단


def on_ray(d, z):
    return (15.0 + d * U20[0], d * U20[1], z)


BENT = ((0.0, None, None), on_ray(19.0, 0.0), on_ray(25.0, 0.32), on_ray(31.0, None))


def tspec(path=BENT, end=END, **kw):
    kw = {**ARCH, "end_dz": 1.57, "floor": 4, **kw}
    return TransferSpec(target="6호선", target_floor=1, path=[PathVertex(STATION, *p) for p in path], end_joint=JointSpec(**end), **kw)


def scene(sp=None, finish=False, kind="full"):
    """수직구(중심 (100, 60), 라이닝 0.9) 북쪽에 기존 정거장(선로 y = 125) — 최하층 벽 1.4, FL 95.71"""
    A = shaft_cfg()
    B = StationProjectConfig(
        station=StationParameters(start_station=0.0, length=80.0, width=14.5, floor_heights=[6.2, 5.0], wall_ts=[1.4, 1.0], floor_t=1.4, mid_t=0.4, roof_t=0.9),
        align=AlignmentConfig(bp_station=-30.0, bp_x=40.0, bp_y=125.0, bp_z=95.71, ep_x=240.0, ep_y=125.0, ep_z=95.71))
    A.linked = [LinkedStation("6호선", kind, B)]
    A.transfers = [sp or tspec()]
    for c in (A, B):
        c.finish_settings.enabled = finish
    return A, B


def make(sp=None, **kw):
    A, B = scene(sp, **kw)
    A.validate()
    return A, B, StationCADEngine(A)


def elements(e):
    return {x.name.replace("TR1_", ""): x for x in next(p for p in e.passages.all_passages() if p.name == "TR1").elements}


def members(e):
    from engine.linked_engine import _chunks_of
    A, be = e.cfg, e.linked.stations[0].engine
    core = np.array([q for x in elements(e).values() for p in x.pieces for f in p.faces() for q in f])
    lo, hi = core.min(axis=0) - 7.0, core.max(axis=0) + 7.0

    def _convex(faces):                                      # 통로 둘레 부재만 (나머지는 None)
        P = np.array([q for f in faces for q in f], dtype=float)
        return None if (P.max(axis=0) < lo).any() or (P.min(axis=0) > hi).any() else convex(faces)
    out = [(x.name, _convex(p.faces())) for x in elements(e).values() for p in x.pieces]
    if e.passage_finishes is not None:
        out += [(x.name, _convex(p.faces())) for x in e.passage_finishes.elements for p in x.pieces]
    for x in e.shaft.elements:
        out += [(x.name, _convex(p.world_faces(A))) for p in x.pieces]
    for g in (e, be):
        out += [(s.name + str(id(g)), _convex(f)) for pk in g.slabs.slab_packages for s in pk.slabs for m in s.members for f in _chunks_of(g.cfg, m)]
        out += [(w.name, _convex(f)) for pk in g.walls.wall_packages for w in pk.walls for m in w.members for f in _chunks_of(g.cfg, m)]
        out += [(x.name, _convex(PM.mesh_faces(g.cfg, x.piece))) for x in g.walls.frames]
        fin = getattr(g, "finishes", None)
        for x in fin.all_elements() if fin is not None else []:
            out += [(x.name + str(id(g)), _convex(PM.mesh_faces(g.cfg, p))) for p in x.pieces]
    return [m for m in out if m[1] is not None]


def near_points(e, mem, n=60000, seed=4):
    """양 끝 접합부 둘레 + 통로 전체 무작위 점 + 얇은 부재 안 점"""
    (lay,) = [x for x in e.cfg.passage_layouts()]
    rng = np.random.default_rng(seed)
    v0, v1 = lay.vertices[0], lay.vertices[-1]
    P = [np.column_stack([v.x + rng.uniform(-6, 6, n), v.y + rng.uniform(-6, 6, n), v.z + rng.uniform(-2.5, 7, n)]) for v in (v0, v1)]
    core = [m for m in mem if m[0].startswith("TR1")]
    lo, hi = np.min([m[1][2] for m in core], axis=0) - 1.5, np.max([m[1][3] for m in core], axis=0) + 1.5
    P.append(rng.uniform(lo, hi, (n, 3)))
    for _, (_, _, a, b) in mem:
        a, b = np.maximum(a, lo), np.minimum(b, hi)
        if (b > a).all():
            P.append(rng.uniform(a, b, (40, 3)))
    return np.vstack(P)


# ====================================================================== 단면
def test_section_matches_standard_drawing():
    sp = PassageSpec(**ARCH)
    R1, h, R2, rise = PA.arch_radii(sp)
    assert R2 == pytest.approx(2.22, abs=1e-9)
    assert PA.spring(sp) + sp.fill_t == pytest.approx(2.91, abs=5e-4)       # S.L (구조 바닥 기준)
    inner, outer = PA.inner_line(sp), PA.outer_line(sp)
    assert inner[0] == pytest.approx((3.9, PA.spring(sp))) and outer[0] == pytest.approx((4.3, PA.spring(sp)))
    assert max(z for _, z in inner) == pytest.approx(5.28) and max(z for _, z in outer) == pytest.approx(5.68)
    assert [(-v, z) for v, z in reversed(inner)] == [pytest.approx(p) for p in inner]
    zc = PA.spring(sp) - (R1 - R2) * math.cos(h)
    for v, z in inner:                                                       # 꼭짓점은 두 원호 위
        r = math.hypot(v, z - zc) if abs(v) <= R1 * math.sin(h) + 1e-9 else math.hypot(abs(v) - (3.9 - R2), z - PA.spring(sp))
        assert r == pytest.approx(R1 if abs(v) <= R1 * math.sin(h) + 1e-9 else R2)
    # 라이닝 고리 = 바깥 − 안 다각형, 원호 넓이와 0.3% 안
    ring = sum(abs(polygon_area(q)) for q in PA.ring_quads(sp))
    assert ring == pytest.approx(abs(polygon_area(outer)) - abs(polygon_area(inner)), rel=1e-9)
    exact = h * ((R1 + .4) ** 2 - R1 ** 2) + (math.pi / 2 - h) * ((R2 + .4) ** 2 - R2 ** 2)
    assert ring == pytest.approx(exact, rel=3e-3)
    semi = PassageSpec(**{**ARCH, "arch_r": None, "inner_height": 7.0})
    assert PA.arch_radii(semi)[2:] == (3.9, 3.9)
    assert sum(abs(polygon_area(q)) for q in PA.cap_above(sp, PA.spring(sp), 3.9)) == pytest.approx(abs(polygon_area(inner)), rel=1e-9)


# ====================================================================== 수직구 ↔ 상대 정거장
def test_levels_start_chord_and_openings():
    A, B, e = make()
    (lay,) = A.passage_layouts()
    vs = lay.vertices
    assert lay.shaft and lay.wall_opening is None
    ro, ri = SL.radii(A)[1], SL.radii(A)[0]
    D = math.sqrt(ro ** 2 - 4.3 ** 2)
    assert (vs[0].x, vs[0].y) == (pytest.approx(100 + D * U20[0]), pytest.approx(60 + D * U20[1]))
    assert [v.z for v in vs] == [pytest.approx(z) for z in (EL_A, EL_A, EL_B, EL_B, EL_B)]
    assert (vs[-1].x, vs[-1].y) == (pytest.approx(vs[-2].x), pytest.approx(125.0 - 7.25 - 1.4))
    (nm, p0, p1, sl), = A.shaft_cuts
    assert nm == "TR1" and any(abs(a - p0) < 1e-9 for a in SL.angles(A)) and any(abs(a - p1) < 1e-9 for a in SL.angles(A))
    assert min(s[2] for s in sl) == pytest.approx(EL_A) and max(s[3] for s in sl) == pytest.approx(EL_A + 5.28)
    # 라이닝 안쪽 면에서 개구부 폭 = 내공 폭
    assert (max(s[1] for s in sl) - min(s[0] for s in sl)) * 8.6 * ri / ro == pytest.approx(7.8)
    lin = next(x for x in e.shaft.elements if x.kind == "LINING")
    ang = SL.angles(A)
    full = (_ngon(ro, ang) - _ngon(ri, ang)) * SL.z_switch(A)
    half = math.asin(4.3 / ro)
    edge = (ro * ro - ri * ri) * math.sin(2 * half) / 2.0                       # 그 변의 고리 사다리꼴 넓이
    want = 0.0
    for f0, f1, z0, z1 in sl:                                                  # 현 비율 조각 = 넓이 비율
        want += edge * (f1 - f0) * (z1 - z0)
    assert full - lin.volume() == pytest.approx(want, rel=1e-9)
    # 상대 측벽: 하단 FL + 1.57
    s = vs[-1].x - 70.0
    assert B.induced_wall[0][1:7] == (1, -1, pytest.approx(s - 2.25), pytest.approx(s + 2.25), pytest.approx(1.57), pytest.approx(4.27))


def test_volumes_formula_mesh_ifc(tmp_path):
    import ifcopenshell
    import ifcopenshell.geom
    A, B, e = make()
    (lay,) = A.passage_layouts()
    L, sp = lay.plan_length, lay.spec
    x = elements(e)
    assert {k.split("_", 1)[1] for k in x} == {"FLOOR", "ROOF", "WALL_L", "WALL_R", "FILL", "LEAN"}
    tot = {}
    for k, v in x.items():
        assert sum(PM.mesh_volume(p.faces()) for p in v.pieces) == pytest.approx(v.volume, rel=1e-6), k
        c = k.split("_", 1)[1]
        tot[c] = tot.get(c, 0.0) + v.volume
    ring = sum(abs(polygon_area(q)) for q in PA.ring_quads(sp))
    H = PA.spring(sp) + 0.3
    for c, area in (("FLOOR", 8.6 * 0.5), ("ROOF", ring), ("FILL", 7.8 * 0.3), ("LEAN", 8.6 * 0.1)):   # 좌우 대칭 단면: 연귀 상쇄
        assert tot[c] == pytest.approx(area * L, rel=1e-9), c
    assert tot["WALL_L"] + tot["WALL_R"] == pytest.approx(2 * 0.4 * H * L, rel=1e-9)
    be = e.linked.stations[0].engine
    fr = {f.name.split("TR1_")[1]: f for f in be.walls.frames}
    want = {"COL1": 0.8 * 2.7 * 1.4, "COL2": 0.8 * 2.7 * 1.4, "GIRDER": 6.1 * 1.2 * 1.4, "GIRDER_B": 6.1 * 1.57 * 1.4}
    assert set(fr) == set(want)
    for k, v in want.items():
        assert fr[k].volume == pytest.approx(v) and PM.mesh_volume(PM.mesh_faces(B, fr[k].piece)) == pytest.approx(v, rel=1e-6)
    assert PM.z_off(B, fr["GIRDER_B"].piece) == pytest.approx(0.0)
    path = str(tmp_path / "a.ifc")
    e.generate_ifc(path)
    f = ifcopenshell.open(path)
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    by = {o.Name: o for t in ("IfcSlab", "IfcWall", "IfcCovering", "IfcBeam", "IfcColumn") for o in f.by_type(t)}

    def vol(o):
        g = ifcopenshell.geom.create_shape(s, o).geometry
        V = np.array(g.verts).reshape(-1, 3)
        V = V - V.mean(axis=0)
        T = np.array(g.faces).reshape(-1, 3)
        return abs(np.einsum("ij,ij->i", V[T[:, 0]], np.cross(V[T[:, 1]], V[T[:, 2]])).sum() / 6.0)
    lin = next(q for q in e.shaft.elements if q.kind == "LINING")
    for nm, v in [(q.name, q.volume) for q in list(x.values()) + list(fr.values())] + [("SHAFT_LINING", lin.volume())]:
        assert vol(by[nm]) == pytest.approx(v, rel=1e-5), nm


BOX = dict(section="box", inner_width=4.7, inner_height=4.3, wall_t=0.6, roof_t=0.6, floor_t=0.7, top_haunch_w=0.3, top_haunch_h=0.3)


@pytest.mark.parametrize("finish,kw,end", [
    (False, {}, END), (True, {}, END),
    (True, BOX, dict(open_h=2.7, girder_h=1.0)),
    (True, dict(inner_height=4.6), dict(open_w=5.0, open_h=3.0)),               # 천장이 안 들어가는 아치 (경고) — 벽은 아치까지
])
def test_no_overlap(finish, kw, end):
    A, B, e = make(tspec(end=end, **kw), finish=finish)
    if finish:
        assert any("TR1" in w for w in e.warnings) == ("inner_height" in kw and "section" not in kw)
    mem = members(e)
    owner, bad = _overlaps(mem, near_points(e, mem), eps=2e-4)
    assert not bad, sorted({(a, b) for a, b, _ in bad})[:8]
    hit = {mem[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {"TR1_S1_ROOF", "TR1_S2_ROOF", "TR1_S1_WALL_L", "SHAFT_LINING"} <= hit
    if finish:
        assert any("_FIN" in h or "FIN" in h for h in hit)


def test_shaft_panel_hole_matches_passage_finish():
    A, B, e = make(finish=True)
    (lay,) = A.passage_layouts()
    from passages.passage_finish import CEILING, FLOOR, passage_finish_type, shaft_panel_slices
    ft = passage_finish_type(A, lay.spec)
    (v0, v1, h), = shaft_panel_slices(A, lay, False)
    assert v1 - v0 == pytest.approx(7.8 - 2 * ft.wall_gap) and h == pytest.approx(ft.ffl + ft.ceiling_h)
    fl = e.passage_finishes.element("TR1", FLOOR)
    ri, ro = SL.radii(A)
    wst = (ro - ri) * math.cos(math.asin(4.3 / ro))                              # 시작 현 ~ 라이닝 안쪽 면
    assert fl.volume == pytest.approx((7.8 * (lay.plan_length + wst) + 4.5 * 1.4) * ft.floor_t, rel=1e-9)   # 수직구 벽 안쪽 ~ 상대 벽 개구부 안
    assert e.passage_finishes.element("TR1", CEILING) is not None
    holes = [x for _, x in SL.ring_bands(A, 0.1, 0.15) if x]
    assert holes == [[(pytest.approx(EL_A - 75.06), pytest.approx(EL_A - 75.06 + h))]]


def test_arch_passage_from_box_station_and_end_wall():
    """개착 정거장 출구통로도 아치 단면: 끝 폐합 벽 = 내공 단면 전체"""
    cfg = StationProjectConfig(station=StationParameters(length=100.0, width=18.0, floor_heights=[7.0, 7.0], wall_ts=[0.8, 0.8], floor_t=1.0, mid_t=0.5, roof_t=1.0))
    cfg.passages = [PassageSpec(floor=2, name="E", path=[PathVertex(STATION, 50.0, None, None), PathVertex(STATION, 50.0, 30.0, 0.0)], close_end=True, **ARCH)]
    for on in (False, True):
        cfg.finish_settings.enabled = on
        cfg.validate()
        e = StationCADEngine(cfg)
    ps = next(p for p in e.passages.all_passages())
    end = next(x for x in ps.elements if x.name.endswith("_END"))
    sp = cfg.passages[0]
    area = 7.8 * (PA.spring(sp) + 0.3) + abs(polygon_area(PA.inner_line(sp)))
    assert end.volume == pytest.approx(area * 0.4, rel=1e-9)
    assert sum(PM.mesh_volume(p.faces()) for p in end.pieces) == pytest.approx(end.volume, rel=1e-6)
    mem = [(x.name, convex(p.faces())) for x in ps.elements for p in x.pieces] + \
          [(x.name, convex(p.faces())) for x in e.passage_finishes.elements for p in x.pieces]
    lo, hi = np.min([m[1][2] for m in mem], axis=0), np.max([m[1][3] for m in mem], axis=0)
    _, bad = _overlaps(mem, np.random.default_rng(1).uniform(lo, hi, (60000, 3)))
    assert not bad, bad[:3]


def test_drawings_and_viewer():
    from exporter.web_viewer import build_web_data
    A, B, e = make(finish=True, kind="box")
    e.build_3d_faces()
    from engine.path_profile import passage_profile_items
    e.build_path_profile_doc(["TR1"], 0.0)
    roof = [i for i in passage_profile_items(e, "TR1") if i.name.endswith("_ROOF")]
    assert len([i for i in roof if i.layer == "PROF_BEYOND"]) == len(A.passage_layouts()[0].segments)   # 너머 윤곽은 구간마다 하나
    assert any(i.layer == "PROF_CONCRETE" for i in roof)
    e.build_profile_doc()
    items = e.passages.plan_items(A.station.floor_level(4) + 1.5, 4)
    assert items and all(len(i.pts) >= 3 for i in items)
    assert e.passages.section_items(15.0 + 17.0 * U20[0])
    assert build_web_data(e)


def test_errors():
    def err(match, sp, prep=None):
        A, B = scene(sp)
        if prep:
            prep(A, B)
        with pytest.raises(ValueError, match=match):
            A.validate()
    err("헌치를 쓸 수 없습니다", tspec(top_haunch_w=0.3, top_haunch_h=0.3))
    err("벽 두께.*와 같게", tspec(roof_t=0.6))
    err("절반.*보다 작습니다", tspec(arch_r=3.0))
    err("넓습니다", tspec(arch_r=9.0))
    err("내공 높이를 늘리세요", tspec(inner_height=2.9))
    err("단면 종류", tspec(section="oval"))
    err("보강 틀을 쓸 수 없습니다", tspec(end={**END, "frame_d": 0.5}))
    err("아래 거더.*보다 큽니다", tspec(end={**END, "girder_b": 1.6}))
    err("하단 높이 1.57m", tspec(end={**END, "open_h": 4.5}))
    err("0 이상", tspec(end_dz=-0.1))
    err("시작 접합부", tspec(start_joint=JointSpec(open_h=2.0)))
    err("박스 구간", tspec(floor=6))
    err("라이닝에 비해 얇아", tspec(wall_t=0.1, roof_t=0.1))
    err("라이닝 안입니다", tspec(path=(BENT[0], on_ray(12.0, 0.0), on_ray(31.0, None))))

    def flip(A, B):                                                             # 기존 정거장 쪽에서 수직구로
        B.transfers, A.transfers = [TransferSpec(floor=1, target="신규 정거장", path=[PathVertex(STATION, 30.0, None, None), PathVertex(STATION, 30.0, -20.0, None)])], []
    err("원형 수직구입니다", None, flip)

    def twice(A, B):
        A.transfers = [tspec(), tspec(floor=3, end_dz=0.0, end=dict(open_w=4.5, open_h=2.7))]
    err("같은 방향", None, twice)


# ====================================================================== GUI
def test_drafts():
    from gui.passage_draft import PassageDraft, VertexDraft
    from gui.project_file import _build
    from gui.transfer_draft import TransferDraft, preview
    d = TransferDraft(target="6호선", vertices=[VertexDraft("0", "", ""), VertexDraft("20", "14", "")], section="아치", inner_width="7.8", inner_height="5.58",
                      wall_t="0.4", floor_t="0.5", arch_r="5.58", fill_t="0.3", e_open_w="4.5", e_open_h="2.7", e_col_w="0.8", e_girder_h="1.2",
                      e_girder_b="1.57", end_dz="1.57")
    sp = d.to_spec("환승통로 1", 0.0)
    assert (sp.section, sp.arch_r, sp.arch_angle, sp.roof_t, sp.top_haunch_w, sp.end_dz) == ("arch", 5.58, 60.0, 0.4, 0.0, 1.57)
    assert sp.end_joint == JointSpec(4.5, 2.7, 0.0, 0.8, 1.2, 1.57)
    text = preview(d, 0.0)
    assert "옆 원호 반경 2.220" in text and "하단 FL + 1.57" in text
    assert "수직구 라이닝" in preview(d, 0.0, True) and "측벽 오프닝 STA" not in preview(d, 0.0, True)
    d.arch_r = "3"
    assert "⚠" in preview(d, 0.0)
    old = _build(TransferDraft, {"name": "TR1", "vertices": []}, "t").to_spec("통로", 0.0)      # 옛 파일
    assert (old.section, old.end_dz, old.end_joint.girder_b) == ("box", 0.0, 0.0)
    assert PassageDraft().to_spec("통로", 0.0).section == "box"


def test_tab_inputs(tmp_path):
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    app = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    try:
        t = app.transfer_tab
        t.add_passage()
        app.passage_tab.add_passage()
        assert (0, "arch_r") not in t._vars
        t.set_section(0, "아치")
        for k, v in (("arch_r", "5.58"), ("end_dz", "1.57"), ("e_girder_b", "1.5")):
            t._vars[(0, k)].set(v)
        assert (0, "s_girder_b") not in t._vars and (0, "end_dz") not in app.passage_tab._vars
        path = str(tmp_path / "a.ssbim")
        assert app._save_to(path)
        app.on_new()
        assert app.on_open(path)
        it = app.transfer_tab.drafts.items[0]
        assert (it.section, it.arch_r, it.end_dz, it.e_girder_b) == ("아치", "5.58", "1.57", "1.5")
    finally:
        root.destroy()
