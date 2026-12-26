"""환승통로 접합부: 바닥 몰탈 채움·버림 콘크리트, 통로보다 작은 측벽 개구부, 보강 기둥·거더(측벽 속)·통로 끝 보강 틀.
치수 = 개착 대합실 ↔ 기존 노선 지하1층 개착박스 통로 실무 예 (통로 4.7 x 4.3, 벽·천장 0.6, 바닥 0.7, 몰탈 0.3, 버림 0.14)"""
import math
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ifcopenshell
import ifcopenshell.geom
import numpy as np
import pytest

from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from passages.passage_spec import STATION, JointSpec, PassageSpec, PathVertex, TransferSpec

GAP = 12.0
START = dict(open_h=4.0, girder_h=1.0)
END = dict(open_h=3.0, frame_d=0.6, col_w=0.8, girder_h=1.0)


def two(finish=False, kind="full", grade=0.0, a_walls=(0.8, 0.8), b_walls=(1.0, 1.0)):
    """신규(대합실 최상층 내공 5.0, 벽 0.8) 왼쪽에 GAP 떨어진 '6호선'(지하1층 내공 4.0, 벽 1.0). 최상층 FL 을 맞춤"""
    main = StationProjectConfig(station=StationParameters(
        length=150.0, width=18.0, floor_heights=[7.0, 6.0], wall_ts=list(a_walls), floor_t=1.0, mid_t=0.5, roof_t=1.0))
    a = main.align
    off = 9.0 + a_walls[1] + GAP + 6.0 + b_walls[1]
    th = main.theta_at(0.0)
    nx, ny = -math.sin(th), math.cos(th)
    a.ep_z = a.bp_z + grade * math.hypot(a.ep_x - a.bp_x, a.ep_y - a.bp_y)
    al = AlignmentConfig(bp_station=0.0, bp_x=a.bp_x + nx * off, bp_y=a.bp_y + ny * off, bp_z=a.bp_z,
                         ep_x=a.ep_x + nx * off, ep_y=a.ep_y + ny * off, ep_z=a.ep_z)
    sp = StationParameters(start_station=20.0, length=120.0, width=12.0, floor_heights=[7.0, 4.95], wall_ts=list(b_walls),
                           floor_t=1.0, mid_t=0.5, roof_t=0.95)
    main.linked = [LinkedStation("6호선", kind, StationProjectConfig(station=sp, align=al))]
    for c in (main, main.linked[0].cfg):
        c.finish_settings.enabled = finish
    return main


def spec(start=START, end=END, path=((60.0, None, None), (60.0, 14.0, None)), **kw):
    kw = {**dict(inner_width=4.7, inner_height=4.3, wall_t=0.6, floor_t=0.7, roof_t=0.6, fill_t=0.3, lean_t=0.14, lean_ext=0.15), **kw}
    return TransferSpec(floor=2, target="6호선", target_floor=2, path=[PathVertex(STATION, *p) for p in path],
                        start_joint=JointSpec(**start), end_joint=JointSpec(**end), **kw)


def make(sp=None, **kw):
    cfg = two(**kw)
    cfg.transfers = [sp or spec()]
    cfg.validate()
    return cfg, StationCADEngine(cfg)


def _wall(eng, name):
    return next(w for pk in eng.walls.wall_packages for w in pk.walls if w.name == name)


def _mesh(cfg, members):
    return sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in members)


def _parts(eng):
    ps = next(p for p in eng.passages.all_passages() if p.name == "TR1")
    return {e.name.replace("TR1_", ""): e for e in ps.elements}


def _solids(eng):
    """(이름, 조각 면 목록) — 통로 구조·통로 마감, 두 정거장의 벽·보강·슬래브·실 벽/바닥 마감"""
    out = [(e.name, p.faces()) for e in _parts(eng).values() for p in e.pieces]
    if eng.passage_finishes is not None:
        out += [(e.name, p.faces()) for e in eng.passage_finishes.elements for p in e.pieces]
    for e in (eng, eng.linked.stations[0].engine):
        out += [(w.name, PM.mesh_faces(e.cfg, m)) for pk in e.walls.wall_packages for w in pk.walls for m in w.members]
        out += [(x.name, PM.mesh_faces(e.cfg, x.piece)) for x in e.walls.frames]
        out += [(s.name, PM.mesh_faces(e.cfg, m)) for pk in e.slabs.slab_packages for s in pk.slabs for m in s.members]
        fin = getattr(e, "finishes", None)
        for x in (fin.all_elements() if fin is not None else []):
            if any(k in x.name for k in ("WALL", "SKIRT", "FLOOR", "CEILING")):
                out += [(x.name, PM.mesh_faces(e.cfg, p)) for p in x.pieces]
    return out


def _hits(solids, n=60000, seed=5, tol=2e-3):
    """통로 둘레 상자 안 무작위 점 → 두 부재 안에 (tol 보다 깊이) 함께 든 경우 {(이름, 이름)}"""
    core = np.array([p for nm, fs in solids if nm.startswith("TR1") for f in fs for p in f], dtype=float)
    lo, hi = core.min(axis=0) - 1.2, core.max(axis=0) + 1.2
    planes = []
    for nm, fs in solids:
        P = np.array([p for f in fs for p in f], dtype=float)
        if (P.max(axis=0) < lo).any() or (P.min(axis=0) > hi).any():
            continue
        c, eq = P.mean(axis=0), []
        for f in fs:
            q = np.array(f, dtype=float)
            nv = sum(np.cross(q[i] - q[0], q[i + 1] - q[0]) for i in range(1, len(q) - 1))
            L = np.linalg.norm(nv)
            if L < 1e-10:
                continue
            nv = nv / L
            nv = nv if nv @ (c - q[0]) < 0 else -nv
            eq.append((*nv, -nv @ q[0]))
        planes.append((nm, P.min(axis=0), P.max(axis=0), np.array(eq)))
    rng = np.random.default_rng(seed)
    pts = [rng.uniform(lo, hi, (n, 3))]
    for nm, a, b, _ in planes:                                   # 얇은 마감도 맞도록 부재 상자 안 점 추가 (통로 둘레만)
        a, b = np.maximum(a, lo), np.minimum(b, hi)
        pts.append(rng.uniform(a, b, (60, 3)))
    Q = np.vstack(pts)
    owner, out = np.full(len(Q), -1), set()
    for k, (nm, a, b, eq) in enumerate(planes):
        idx = np.nonzero(((Q > a) & (Q < b)).all(axis=1))[0]
        if not len(idx):
            continue
        idx = idx[(Q[idx] @ eq[:, :3].T + eq[:, 3] < -tol).all(axis=1)]
        for i in idx[owner[idx] >= 0]:
            out.add((planes[owner[i]][0], nm))
        owner[idx] = k
    return out


# ---------------------------------------------------------------------- 구조
def test_defaults_unchanged():
    p = PassageSpec()
    assert (p.fill_t, p.lean_t, p.clear_height) == (0.0, 0.0, p.inner_height)
    assert p.joint_open(p.start_joint) == (p.half_in, p.inner_height) and not p.joint_reduced(p.start_joint)


def test_section_levels_and_volumes():
    cfg, eng = make()
    B = cfg.linked[0].cfg
    (lay,) = cfg.passage_layouts()
    L = lay.plan_length
    assert L == pytest.approx(GAP, abs=1e-9)
    fl = cfg.lv(60.0) + cfg.station.floor_level(2)
    e = _parts(eng)

    def zr(code):
        zs = [p[2] for pc in e[code].pieces for f in pc.faces() for p in f]
        return min(zs) - fl, max(zs) - fl
    assert zr("S1_FLOOR") == (pytest.approx(-1.0), pytest.approx(-0.3))       # 구조 바닥 = 몰탈 윗면 − 0.3
    assert zr("S1_FILL") == (pytest.approx(-0.3), pytest.approx(0.0))
    assert zr("S1_WALL_L") == (pytest.approx(-0.3), pytest.approx(4.0))
    assert zr("S1_ROOF")[1] == pytest.approx(4.6)
    assert zr("S1_LEAN") == (pytest.approx(-1.14), pytest.approx(-1.0))
    Lr = L - 0.6                                                               # 끝 보강 틀 자리
    want = {"S1_FLOOR": 5.9 * 0.7 * Lr, "S1_FILL": 4.7 * 0.3 * Lr, "S1_WALL_L": 0.6 * 4.3 * Lr, "S1_WALL_R": 0.6 * 4.3 * Lr,
            "S1_ROOF": (5.9 * 0.6 + 0.3 * 0.3) * Lr, "S1_LEAN": 6.2 * 0.14 * L,
            "S1_END_COL_L": 0.6 * 0.6 * 3.0, "S1_END_COL_R": 0.6 * 0.6 * 3.0,
            "S1_END_GIRDER_T": 5.9 * 0.6 * 1.6, "S1_END_GIRDER_B": 5.9 * 0.6 * 1.0}
    assert set(e) == set(want)
    for k, v in want.items():
        assert e[k].volume == pytest.approx(v, rel=1e-9), k
        assert sum(PM.mesh_volume(p.faces()) for p in e[k].pieces) == pytest.approx(v, rel=1e-6), k
    # 틀 + 개구부 = 통로 외곽 단면 (1.6 + 3.0 + 1.0 = 5.6)
    assert sum(want[k] for k in want if "_END_" in k) == pytest.approx((5.9 * 5.6 - 4.7 * 3.0) * 0.6)
    assert e["S1_END_GIRDER_T"].type_name == "600x1600" and e["S1_END_COL_L"].type_name == "600x600"
    assert e["S1_FILL"].material == "몰탈" and e["S1_LEAN"].material == "Lean_Concrete"
    # 측벽 개구부
    assert lay.wall_opening[3:] == (pytest.approx(57.65), pytest.approx(62.35), 7.0, pytest.approx(11.0))
    assert B.induced_wall[0][3:7] == (pytest.approx(37.65), pytest.approx(42.35), 7.0, pytest.approx(10.0))


@pytest.mark.parametrize("kind", ["full", "box"])
def test_wall_frames(kind, tmp_path):
    cfg, eng = make(kind=kind)
    B = cfg.linked[0].cfg
    ref = StationCADEngine(two(kind=kind))
    sub, rsub = eng.linked.stations[0].engine, ref.linked.stations[0].engine
    for e, r, c, nm, hole, frames in (
            (eng, ref, cfg, "WALL_B1F_R", 4.7 * 5.0 * 0.8, {"GIRDER": 4.7 * 1.0 * 0.8}),
            (sub, rsub, B, "WALL_B1F_L", 6.3 * 4.0 * 1.0, {"COL1": 0.8 * 3.0, "COL2": 0.8 * 3.0, "GIRDER": 6.3 * 1.0})):
        assert _mesh(c, _wall(r, nm).members) - _mesh(c, _wall(e, nm).members) == pytest.approx(hole, rel=1e-6)
        got = {x.name.rsplit("_", 1)[1]: x for x in e.walls.frames}
        assert set(got) == set(frames)
        for k, v in frames.items():
            assert got[k].volume == pytest.approx(v, rel=1e-9) and _mesh(c, [got[k].piece]) == pytest.approx(v, rel=1e-6)
    assert {x.type_name for x in sub.walls.frames} == {"800x1000", "1000x1000"}
    f = ifcopenshell.open(eng.generate_ifc(str(tmp_path / "j.ifc")))
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)

    def vol(o):
        g = ifcopenshell.geom.create_shape(st, o).geometry
        V = np.array(g.verts).reshape(-1, 3)
        V = V - V.mean(axis=0)
        T = np.array(g.faces).reshape(-1, 3)
        return abs(np.einsum("ij,ij->i", V[T[:, 0]], np.cross(V[T[:, 1]], V[T[:, 2]])).sum() / 6.0)
    by = {o.Name: o for t in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcCovering", "IfcWall") for o in f.by_type(t)}
    for x in eng.walls.frames + sub.walls.frames:
        assert by[x.name].is_a() == ("IfcColumn" if x.kind == "COLUMN" else "IfcBeam")
        assert vol(by[x.name]) == pytest.approx(x.volume, rel=1e-6)
    for code, e in _parts(eng).items():
        assert vol(by[e.name]) == pytest.approx(e.volume, rel=1e-6), code
    assert by["TR1_S1_FILL"].is_a("IfcCovering") and by["TR1_S1_LEAN"].PredefinedType == "BASESLAB"
    assert by["TR1_S1_END_COL_L"].is_a("IfcColumn") and by["TR1_S1_END_GIRDER_T"].is_a("IfcBeam")


@pytest.mark.parametrize("finish,start,end,path", [
    (False, START, END, ((60.0, None, None), (60.0, 14.0, None))),
    (True, START, END, ((60.0, None, None), (60.0, 14.0, None))),
    (True, dict(open_w=3.5, open_h=3.2, frame_d=0.6, col_w=0.5, girder_h=0.8), dict(open_w=4.0, open_h=3.0, frame_d=0.5),
     ((60.0, None, None), (60.0, 14.0, 0.0), (70.0, 14.0, None))),
])
def test_no_overlap(finish, start, end, path):
    _, eng = make(spec(start, end, path), finish=finish)
    sol = _solids(eng)
    assert _hits(sol) == set()
    nm, fs = next(x for x in sol if x[0].endswith("GIRDER_T"))            # 검사 자체 확인: 5cm 옮긴 거더는 걸려야 함
    assert _hits(sol + [("SHIFTED", [[(p[0], p[1], p[2] - 0.05) for p in f] for f in fs])])


def test_ledge_both_ends():
    """아래층 벽이 더 두꺼운 두 정거장: 바닥·채움·버림·틀 아래 거더는 턱만큼 비움"""
    cfg, eng = make(a_walls=(1.3, 0.8), b_walls=(1.4, 1.0))
    e = _parts(eng)
    L = GAP
    assert e["S1_FLOOR"].volume == pytest.approx(5.9 * 0.7 * (L - 0.5 - 0.6))
    assert e["S1_FILL"].volume == pytest.approx(4.7 * 0.3 * (L - 0.5 - 0.6))
    assert e["S1_WALL_L"].volume == pytest.approx(0.6 * 4.0 * (L - 0.6) + 0.6 * 0.3 * (L - 0.5 - 0.6))
    assert e["S1_LEAN"].volume == pytest.approx(6.2 * 0.14 * (L - 0.5 - 0.4))
    assert e["S1_END_GIRDER_B"].volume == pytest.approx(5.9 * 1.0 * (0.6 - 0.4))
    assert e["S1_END_GIRDER_T"].volume == pytest.approx(5.9 * 1.6 * 0.6)
    assert _hits(_solids(eng)) == set()


def test_frames_follow_grade_and_2d():
    cfg, eng = make(grade=0.003)
    B = cfg.linked[0].cfg
    sub = eng.linked.stations[0].engine
    g = next(x for x in sub.walls.frames if x.kind == "GIRDER")
    assert PM.z_off(B, g.piece) == pytest.approx(10.0)
    assert _hits(_solids(eng), tol=0.02) == set()                        # 수평 통로 ↔ 구배 진 정거장: 폭 안 구배 차 이내
    names = [i.name for i in eng.walls.section_items(60.0)]
    assert any("FRAME_TR1_GIRDER" in n for n in names)
    assert any("COL1" in i.name for i in sub.walls.plan_items(8.0, 2))
    assert not any("GIRDER" in i.name for i in sub.walls.plan_items(8.0, 2))
    layers = {x.dxf.layer for w in sub.walls.frames for x in w.source_element or []}
    eng.build_3d_faces()
    layers |= {x.dxf.layer for w in sub.walls.frames for x in w.source_element}
    assert layers == {"STRUCT_COLUMN", "STRUCT_GIRDER"}
    eng.build_path_profile_doc(["TR1"], 0.0)


def test_branch_keeps_sill_beside_fill():
    """채움이 있는 부모 통로에서 분기: 개구부 아래 채움 옆 벽은 남음"""
    def run(branch):
        cfg = two()
        cfg.passages = [PassageSpec(floor=2, name="A", fill_t=0.3, path=[PathVertex(STATION, 60.0, None, None), PathVertex(STATION, 60.0, -40.0, 0.0)])]
        if branch:
            cfg.passages.append(PassageSpec(floor=2, name="B", parent="A", inner_width=3.0, inner_height=2.5,
                                            path=[PathVertex(STATION, 0.0, None, None), PathVertex(STATION, 75.0, -25.0, 0.0)]))
        cfg.validate()
        eng = StationCADEngine(cfg)
        ps = next(p for p in eng.passages.all_passages() if p.name == "A")
        return sum(e.volume for e in ps.elements)
    assert run(False) - run(True) == pytest.approx(3.0 * 2.5 * 0.6, rel=1e-6)


def test_finish_end_panel_and_opening():
    from passages.passage_finish import FLOOR, room_wall_hole
    cfg, eng = make(finish=True)
    (lay,) = cfg.passage_layouts()
    B = cfg.linked[0].cfg
    fl = eng.passage_finishes.element("TR1", FLOOR)
    ft = next(x for x in eng.passage_finishes.elements if x.passage == "TR1")
    assert ft is not None
    from passages.passage_finish import passage_finish_type
    t = passage_finish_type(cfg, lay.spec)
    assert fl.volume == pytest.approx(4.7 * t.floor_t * (GAP + 0.8 + 1.0), rel=1e-9)       # 두 측벽 개구부 안까지 이어짐
    (op,) = B.induced_wall
    _, _, z0, z1 = room_wall_hole(B, op)
    assert (z0, z1) == (7.0, pytest.approx(10.0))                                        # 실 벽 마감 구멍 = 개구부 높이


def test_errors():
    def err(match, sp, **kw):
        cfg = two(**kw)
        cfg.transfers = [sp]
        with pytest.raises(ValueError, match=match):
            cfg.validate()
    err("끝 접합부.*내공 높이", spec(end={}, inner_height=4.5))              # 상대 지하1층 내공 4.0 보다 높은 개구부
    err("개구부 폭", spec(start=dict(open_w=5.0)))
    err("통로 내공 높이", spec(end=dict(open_h=4.2)))
    err("측벽 높이", spec(end=dict(open_h=3.0, girder_h=2.0)))
    err("0 이상", spec(end=dict(open_h=3.0, col_w=-1.0)))
    err("너무 짧습니다", spec(end=dict(open_h=3.0, frame_d=11.9)))
    err("하부 헌치", spec(bottom_haunch_w=0.2, bottom_haunch_h=0.2))
    err("첫 구간은 수평", spec(start=dict(open_h=3.5), path=((60.0, None, None), (60.0, 14.0, 0.5), (60.0, 18.0, None))))


def test_lean_ext_blocks_ev_beside_passage():
    from elevators.ext_ev import ExtEvSpec
    from passages.passage_layout import ext_ev_hosts
    cfg = two()
    cfg.passages = [PassageSpec(floor=2, name="A", lean_t=0.14, path=[PathVertex(STATION, 60.0, None, None), PathVertex(STATION, 60.0, -40.0, 0.0)])]
    cfg.ext_evs = [ExtEvSpec(host="passage", host_name="A", along=15.0)]
    with pytest.raises(ValueError, match="버림 내민 폭"):
        ext_ev_hosts(cfg)
    cfg.passages[0].lean_ext = 0.0
    assert len(ext_ev_hosts(cfg)) == 1


# ---------------------------------------------------------------------- GUI
def test_drafts_and_project_roundtrip():
    from gui.passage_draft import PassageDraft, VertexDraft
    from gui.project_file import _build
    from gui.transfer_draft import TransferDraft, preview
    d = TransferDraft(target="6호선", vertices=[VertexDraft("60", "", ""), VertexDraft("60", "14", "")], inner_width="4.7", inner_height="4.3",
                      fill_t="0.3", lean_t="0.14", s_open_h="4", s_girder_h="1", e_open_h="3", e_frame_d="0.6", e_col_w="0.8", e_girder_h="1")
    sp = d.to_spec("환승통로 1", 0.0)
    assert sp.start_joint == JointSpec(open_h=4.0, girder_h=1.0) and sp.end_joint == JointSpec(None, 3.0, 0.6, 0.8, 1.0)
    assert sp.clear_height == pytest.approx(4.0)
    assert "개구부 4.7 x 3" in preview(d, 0.0)
    old = _build(PassageDraft, {"name": "EX1", "vertices": []}, "t")          # 옛 파일: 채움·접합부 없음
    s = old.to_spec("통로", 0.0)
    assert s.start_joint == JointSpec() and s.fill_t == s.lean_t == 0.0
    d.e_col_w = "abc"
    with pytest.raises(ValueError, match="끝 접합부"):
        d.to_spec("환승통로 1", 0.0)


def test_tab_inputs(tmp_path):
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    app = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    try:
        app.transfer_tab.add_passage()
        app.passage_tab.add_passage()
        app.transfer_tab._vars[(0, "e_open_h")].set("3")
        app.transfer_tab._vars[(0, "fill_t")].set("0.3")
        it = app.transfer_tab.drafts.items[0]
        assert (it.e_open_h, it.fill_t) == ("3", "0.3")
        assert (0, "s_open_h") in app.passage_tab._vars and (0, "e_open_h") not in app.passage_tab._vars
        path = str(tmp_path / "j.ssbim")
        assert app._save_to(path)
        app.on_new()
        assert app.on_open(path) and app.transfer_tab.drafts.items[0].e_open_h == "3"
    finally:
        root.destroy()
