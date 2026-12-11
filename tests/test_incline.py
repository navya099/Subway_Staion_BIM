"""경사갱 (inclines/): 깊은 터널 정거장(승강장) ↔ 개착 정거장(대합실) 에스컬레이터 경사 터널.

검증: 배치(위 끝 측벽·단부벽 자동, 직각 검사), 무작위 점으로 경사갱·터널 라이닝·인버트·개착 벽/슬래브 서로 겹침 없음,
체적 = 공식(띠·전단 조각) = 3D 메쉬 = IFC 형상, 라이닝 절단 단면, 개구부, 오류, 2D·IFC 출력.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pytest

from config.alignment_config import AlignmentConfig
from config.linked_station import LinkedStation
from config.master_config import StationProjectConfig
from config.station_config import StationParameters, TunnelParams
from engine.cad_engine import StationCADEngine
from helper import prism_member as PM
from helper.strip_member import strip_faces
from inclines.incline_layout import arch_section
from inclines.incline_spec import InclineSpec
from tunnels import section_geom as S
from tunnels import tunnel_layout as T


def _tunnel(al, length, floors=1):
    B = StationProjectConfig(station=StationParameters(start_station=0.0, length=length, width=12.0, floor_heights=[7.0] * floors,
                                                       wall_ts=[1.0] * floors, section="tunnel", tunnel=TunnelParams(),
                                                       mid_t=1.0, roof_t=1.0), align=al)
    B.column.floors = {}
    return B


def side_scene(off=80.0, depth=25.0, **kw):
    """개착 정거장(기준) 오른쪽(−t)에 나란한 깊은 터널 정거장 — 경사갱이 터널 +t 라이닝에서 개착 −t 측벽으로"""
    main = StationProjectConfig()
    a, p = main.align, main.station
    th = main.theta_at(0.0)
    nx, ny = -math.sin(th), math.cos(th)
    al = AlignmentConfig(bp_station=0.0, bp_x=a.bp_x - nx * off, bp_y=a.bp_y - ny * off, bp_z=a.bp_z - depth,
                         ep_x=a.ep_x - nx * off, ep_y=a.ep_y - ny * off, ep_z=a.ep_z - depth)
    B = _tunnel(al, p.length)
    B.station.start_station = p.start_station
    main.linked = [LinkedStation("터널", "full", B)]
    main.inclines = [InclineSpec(target="터널", side=1, s=p.length / 2, floor=1, **kw)]
    return main


def end_scene(gap=75.0, depth=25.0):
    """터널 정거장 +t 쪽 직각 방향으로 뻗은 개착 정거장 — 경사갱이 개착 시점 단부벽으로"""
    main = StationProjectConfig()
    p = main.station
    zA = main.align.bp_z
    al = AlignmentConfig(bp_station=0.0, bp_x=-100.0, bp_y=0.0, bp_z=zA - depth, ep_x=300.0, ep_y=0.0, ep_z=zA - depth)
    B = _tunnel(al, 200.0)
    main.align = AlignmentConfig(bp_station=0.0, bp_x=0.0, bp_y=gap - 10.0, bp_z=zA, ep_x=0.0, ep_y=gap + 400.0, ep_z=zA)
    p.start_station = 10.0
    main.linked = [LinkedStation("터널", "full", B)]
    main.inclines = [InclineSpec(target="터널", side=1, s=100.0, floor=1)]
    return main


# ====================================================================== 배치
def test_side_wall_attach_and_openings():
    cfg = side_scene()
    cfg.validate()
    lay = cfg.incline_layouts[0]
    B = cfg.linked[0].cfg
    assert lay.attach == "SIDE" and lay.attach_side == -1 and lay.floor == 1
    op = next(o for o in cfg.induced_wall if o[0] == "IS1")
    a = 2.5
    assert op[2] == -1 and op[4] - op[3] == pytest.approx(2 * a) and (op[3] + op[4]) / 2 == pytest.approx(100.0, abs=1e-6)
    assert op[7] == "INCLINE" and op[6] - op[5] == pytest.approx(lay.wall_h)
    # 위 끝 = 개착 −t 측벽 바깥면 (터널 중심에서 off − (W/2 + 벽))
    st = cfg.station
    assert lay.u["end"] == pytest.approx(80.0 - st.width / 2 - st.wall_t_at(1), abs=1e-6)
    # 아래 끝 걷는 면 = 터널 FL, 위 끝 = 개착 FL
    assert lay.z_floor == pytest.approx(B.lv(100.0) - B.station.offset, abs=1e-9)
    assert lay.ground == pytest.approx(cfg.lv(100.0) - st.offset, abs=1e-6)
    # 라이닝 절단: 경사갱 외곽 폭 = 측점 조각 합
    name, side, slices = B.lining_cuts[0]
    assert side == 1 and sum(s1 - s0 for s0, s1, *_ in slices) == pytest.approx(2 * (a + 0.6))
    assert all(abs(zf + 0.6) < 0.2 for _, _, zf, _ in slices)   # 조각 기준 높이 = 터널 종단구배를 따름
    # 개착 측벽 조각: 개구부 자리 비움
    e = StationCADEngine(cfg)
    wall = next(w for pk in e.walls.wall_packages for w in pk.walls if w.name.endswith("_L") and pk.level == st.level_name(1))
    assert any(o.kind.code == "INCLINE" for o in wall.openings)
    full = (wall.shape.length * wall.shape.width * wall.shape.height)
    assert sum(PM.mesh_volume(PM.sweep_quads(PM.rings(cfg, m))) for m in wall.pieces) == \
        pytest.approx(full - 2 * a * st.wall_t_at(1) * lay.wall_h, rel=1e-6)


def test_end_wall_attach():
    cfg = end_scene()
    cfg.validate()
    lay = cfg.incline_layouts[0]
    assert lay.attach == "START"
    name, fl, end, t0, t1, z0, z1 = cfg.induced_end[0]
    assert end == "START" and (t0 + t1) / 2 == pytest.approx(0.0, abs=1e-6) and z1 - z0 == pytest.approx(lay.wall_h)
    e = StationCADEngine(cfg)
    st = cfg.station
    wall = next(w for pk in e.walls.wall_packages for w in pk.walls if w.name == f"WALL_{st.level_name(1)}_START")
    assert wall.pieces and wall.openings[0].kind.code == "INCLINE"
    full = wall.shape.length * wall.shape.width * wall.shape.height
    got = sum(PM.mesh_volume(PM.sweep_quads(PM.rings(cfg, m))) for m in wall.pieces)
    assert got == pytest.approx(full - (t1 - t0) * st.wall_t_at(1) * (z1 - z0), rel=1e-6)
    assert lay.u["end"] == pytest.approx(75.0 - st.wall_t_at(1), abs=1e-6)


# ====================================================================== 겹침 (무작위 점)
def _convex(faces):
    pts = np.array([p for f in faces for p in f], dtype=float)
    c = pts.mean(axis=0)
    N, d = [], []
    for f in faces:
        f = np.asarray(f, dtype=float)
        n = np.zeros(3)
        for i in range(len(f)):
            n += np.cross(f[i] - f[0], f[(i + 1) % len(f)] - f[0])
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            continue
        n /= ln
        if n @ (c - f[0]) > 0:
            n = -n
        N.append(n)
        d.append(n @ f[0])
    return np.array(N), np.array(d), pts.min(axis=0), pts.max(axis=0)


def _members(cfg, e):
    """[(이름, 볼록 조각)] — 경사갱(바닥·벽·아치·트러스) · 터널(라이닝·막이·날개·인버트) · 개착 벽·슬래브"""
    from engine.linked_engine import _chunks_of
    out = []
    ent = next(x for x in e.entrances.entrances if x.name == "IS1")
    for el in ent.elements:
        out += [(el.name, _convex(strip_faces(ent.frame, st, *el.t_range))) for st in el.shape.strips]
        out += [(el.name, _convex(p.faces())) for p in el.pieces]
    for esc in ent.escalators:
        out += [(p.name, _convex(strip_faces(ent.frame, st, *p.t_range))) for p in esc.parts if p.kind.name == "TRUSS"
                for st in p.shape.strips]
    B = cfg.linked[0].cfg
    be = next(s.engine for s in e.linked.stations)
    for x in be.tunnel.elements:
        out += [(x.name, _convex(f)) for w in x.sweeps for f in w.convex_chunks(B)]
    for pk in be.slabs.slab_packages:
        out += [(s.name, _convex(f)) for s in pk.slabs for m in s.members for f in _chunks_of(B, m)]
    for pk in e.walls.wall_packages:
        out += [(w.name, _convex(f)) for w in pk.walls for m in w.members for f in _chunks_of(cfg, m)]
    for pk in e.slabs.slab_packages:
        out += [(s.name, _convex(f)) for s in pk.slabs for m in s.members for f in _chunks_of(cfg, m)]
    return ent, out


def _overlaps(members, P, eps=1e-4):
    owner = np.full(len(P), -1)
    bad = []
    names = [n for n, _ in members]
    for k, (name, (N, d, lo, hi)) in enumerate(members):
        m = np.all((P >= lo - eps) & (P <= hi + eps), axis=1)
        if not m.any():
            continue
        idx = np.nonzero(m)[0]
        inside = np.all(P[idx] @ N.T - d < -eps, axis=1)
        for i in idx[inside]:
            if owner[i] >= 0 and names[owner[i]] != name:
                bad.append((names[owner[i]], name, P[i]))
            owner[i] = k
    return owner, bad


@pytest.mark.parametrize("scene", ["side", "end"])
def test_no_overlap_random_points(scene):
    cfg = side_scene() if scene == "side" else end_scene()
    cfg.validate()
    e = StationCADEngine(cfg)
    ent, members = _members(cfg, e)
    fr, lay = ent.frame, ent.layout
    rng = np.random.default_rng(7)
    out = []
    for u0, u1, zc in ((5.0, 22.0, lay.z_floor), (lay.u["end"] - 8.0, lay.u["end"] + 4.0, lay.ground)):
        n = 30000
        u = rng.uniform(u0, u1, n)
        v = rng.uniform(-5.0, 5.0, n)
        z = zc + rng.uniform(-2.5, 8.0, n)
        out.append(np.column_stack([fr.px + u * fr.ux - v * fr.uy, fr.py + u * fr.uy + v * fr.ux, z]))
    P = np.vstack(out)
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {"IS1_FLOOR", "IS1_WALL_L", "IS1_WALL_R", "IS1_ROOF_ARCH"} <= hit
    assert any(h.startswith("TUNNEL_LINING") for h in hit)


# ====================================================================== 체적
def _ifc(path):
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
        out[el.Name] = np.einsum("ij,ij->i", v[fc[:, 0]], np.cross(v[fc[:, 1]], v[fc[:, 2]])).sum() / 6.0
    return f, out


def test_volume_formula_mesh_ifc(tmp_path):
    cfg = side_scene()
    cfg.validate()
    e = StationCADEngine(cfg)
    ent = next(x for x in e.entrances.entrances if x.name == "IS1")
    lay = ent.layout
    sec = arch_section(cfg.inclines[0])
    ring = sum(S.area(p) for p in sec.pieces)
    a, lt = 2.5, 0.6
    assert ring == pytest.approx(math.pi / 2 * ((a + lt) ** 2 - a ** 2), rel=2e-3)    # 반원 고리 (6° 현 근사)
    arch = next(x for x in ent.elements if x.code == "ROOF_ARCH")
    assert sum(p.volume for p in arch.pieces) == pytest.approx(ring * (lay.u["end"] - lay.u["arch"]), rel=1e-9)
    path = str(tmp_path / "i.ifc")
    e.generate_ifc(path)
    f, iv = _ifc(path)
    for x in ent.elements:
        formula = x.shape.volume + sum(p.volume for p in x.pieces)
        mesh = sum(PM.mesh_volume(strip_faces(ent.frame, st, *x.t_range)) for st in x.shape.strips) + \
            sum(PM.mesh_volume(p.faces()) for p in x.pieces)
        assert mesh > 0 and mesh == pytest.approx(formula, rel=1e-9)
        assert iv[x.name] == pytest.approx(formula, rel=1e-6)
    B = cfg.linked[0].cfg
    be = next(s.engine for s in e.linked.stations)
    lin = next(x for x in be.tunnel.elements if x.kind == "LINING")
    full = S.area(T.tunnel_section(B).lining) * (B.station.length + 2 * T.end_t(B))
    assert lin.volume(B) < full
    assert sum(PM.mesh_volume(w.faces(B)) for w in lin.sweeps) == pytest.approx(lin.volume(B), rel=1e-9)
    assert iv["TUNNEL_LINING"] == pytest.approx(lin.volume(B), rel=1e-6)
    asm = [x for x in f.by_type("IfcElementAssembly") if x.ObjectType == "INCLINE_SHAFT"]
    assert len(asm) == 1 and asm[0].Name == "IS1"
    assert any(o.ObjectType == "INCLINE" for o in f.by_type("IfcOpeningElement"))


# ====================================================================== 곡선 터널 선형
def curved_scene(R=300.0, left=True, off=80.0, depth=25.0):
    """원곡선 터널 정거장(반경 R, s 100 에서 접선 방향 0) + 그 측점 법선 쪽 off 에 나란한 개착 정거장.
    left = 곡선 중심이 경사갱 쪽(+t)"""
    from config.curved_alignment import CurvedAlignment, HElement, HorizontalAlignment, VerticalProfile
    main = StationProjectConfig()
    zA = main.align.bp_z
    k = (1 if left else -1) / R
    ha = HorizontalAlignment(0.0, 0.0, 0.0, -k * 100.0, [HElement(400.0, k, k)])
    B = _tunnel(CurvedAlignment(ha, VerticalProfile([(0, zA - depth, 0), (400, zA - depth + 0.4, 0)])), 200.0)
    x, y = B.to_world(100.0, 0.0)
    th = B.theta_at(100.0)
    px, py = x - math.sin(th) * off, y + math.cos(th) * off
    main.align = AlignmentConfig(bp_station=0.0, bp_x=px - 150 * math.cos(th), bp_y=py - 150 * math.sin(th), bp_z=zA,
                                 ep_x=px + 250 * math.cos(th), ep_y=py + 250 * math.sin(th), ep_z=zA)
    main.station.start_station = 50.0
    main.linked = [LinkedStation("터널", "full", B)]
    main.inclines = [InclineSpec(target="터널", side=1, s=100.0, floor=1)]
    return main


@pytest.mark.parametrize("left", [True, False])
def test_curved_tunnel(left):
    """곡선 터널: 아래 끝 끝면 모서리가 아치 내공 밖, 라이닝 절단 = 경사갱 외곽 선이 라이닝을 지나는 측점(두께 안 퍼짐은 2cm 안),
    무작위 점으로 경사갱 ↔ 라이닝·인버트·개착 벽/슬래브 겹침 없음, 체적 공식 = 메쉬"""
    from inclines.incline_layout import _edge_s, _tun
    cfg = curved_scene(left=left)
    cfg.validate()
    B = cfg.linked[0].cfg
    lay = cfg.incline_layouts[0]
    sec = T.tunnel_section(B)
    W0 = B.to_world(100.0, 0.0)
    q = B.to_world(100.0, 1.0)
    d0 = (q[0] - W0[0], q[1] - W0[1])
    ao = 2.5 + 0.6
    chord = max(T.inner_chord(B, z) for z in np.linspace(-0.6, 0.0, 7))
    for u0 in (lay.u["floor"],):
        assert min(_tun(B, W0, d0, 1, u0, v)[1] for v in np.linspace(-ao, ao, 21)) >= chord - 1e-6
    _, side, slices = B.lining_cuts[0]
    s_lo, s_hi = slices[0][0], slices[-1][1]
    assert all(x[1] == pytest.approx(y[0], abs=1e-12) for x, y in zip(slices, slices[1:]))   # 이어진 조각
    zt = lay.wall_h + lay.section.crown_out                  # 라이닝이 있는 t 범위: 경사갱 높이 띠의 아치 내공 반폭 최소 ~ 외곽
    t_in = min(min(lay.u[k] for k in ("floor", "wall", "arch")), min(T.inner_chord(B, z) for z in np.linspace(-0.6, zt, 17)))
    for v, end in ((ao, s_lo), (-ao, s_hi)):
        e0, e1 = _edge_s(B, W0, d0, 1, v, t_in, sec.outer_half, n=8)
        assert e0 >= s_lo - 1e-6 and e1 <= s_hi + 1e-6 and abs(end - (e0 if v > 0 else e1)) < 1e-6
        assert e1 - e0 < 0.02 and e1 - e0 > 1e-4                  # 곡선: 라이닝 두께 안에서 퍼짐 (직선이면 0)
    assert (s_hi - s_lo) - 2 * ao == pytest.approx(2 * ao * 13.0 / 300.0 * (1 if left else -1), abs=0.06)
    e = StationCADEngine(cfg)
    ent, members = _members(cfg, e)
    fr = ent.frame
    rng = np.random.default_rng(11)
    n = 60000
    u = rng.uniform(5.0, 22.0, n)
    v = rng.uniform(-5.0, 5.0, n)
    z = ent.layout.z_floor + rng.uniform(-2.5, 8.0, n)
    P = np.column_stack([fr.px + u * fr.ux - v * fr.uy, fr.py + u * fr.uy + v * fr.ux, z])
    owner, bad = _overlaps(members, P)
    bad = [b for b in bad if "IS1" in b[0] or "IS1" in b[1]]   # (라이닝 ↔ 인버트 조각의 곡선 현 근사 차이는 경사갱과 무관)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {"IS1_FLOOR", "IS1_WALL_L", "IS1_WALL_R", "IS1_ROOF_ARCH"} <= hit and "TUNNEL_LINING" in hit
    be = next(s.engine for s in e.linked.stations)
    lin = next(x for x in be.tunnel.elements if x.kind == "LINING")
    assert sum(PM.mesh_volume(w.faces(B)) for w in lin.sweeps) == pytest.approx(lin.volume(B), rel=1e-4)
    for x in ent.elements:
        assert sum(PM.mesh_volume(p.faces()) for p in x.pieces) == pytest.approx(sum(p.volume for p in x.pieces), rel=1e-9)


def test_lining_cut_polys_area():
    cfg = side_scene()
    cfg.validate()
    B = cfg.linked[0].cfg
    lin = T.tunnel_section(B).lining
    for zf, zt in ((-0.6, 6.1), (-0.3, 3.0)):
        parts = T.lining_cut_polys(lin, 1, zf, zt)
        band = T.clip_half(T.clip_half(T.clip_half(lin, -1, 0.0, 0.0), 0.0, -1.0, -zf), 0.0, 1.0, zt)
        assert sum(S.area(p) for p in parts) + S.area(band) == pytest.approx(S.area(lin), rel=1e-12)


# ====================================================================== 오류
def test_errors():
    cfg = side_scene()
    cfg.inclines[0].target = "없음"
    with pytest.raises(ValueError, match="없습니다"):
        cfg.validate()
    cfg = side_scene()
    cfg.linked[0].cfg.station.section = "box"
    with pytest.raises(ValueError, match="터널 단면"):
        cfg.validate()
    cfg = side_scene(off=40.0)
    with pytest.raises(ValueError, match="짧습니다"):
        cfg.validate()
    cfg = side_scene(wall_h=2.0)
    with pytest.raises(ValueError, match="머리 높이"):
        cfg.validate()
    cfg = side_scene()
    cfg.inclines[0].side = -1                                       # 반대쪽: 개착 정거장에 닿지 않음
    with pytest.raises(ValueError, match="닿지 않습니다"):
        cfg.validate()
    cfg = StationProjectConfig()
    cfg.inclines = [InclineSpec(target="x")]
    with pytest.raises(ValueError, match="터널 정거장이 없습니다"):
        cfg.validate()


def test_not_perpendicular():
    cfg = end_scene()
    al = cfg.align
    al.ep_x = al.bp_x + 60.0                                        # 개착 정거장을 기울임 → 단부벽이 경사갱과 직각이 아님
    with pytest.raises(ValueError, match="직각"):
        cfg.validate()


# ====================================================================== 출력
def test_outputs(tmp_path):
    cfg = side_scene()
    cfg.validate()
    e = StationCADEngine(cfg)
    doc = e.build_3d_doc()
    lay = {f.dxf.layer for f in doc.modelspace().query("3DFACE")}
    assert {"STRUCT_ESCALATOR", "STRUCT_ENTRANCE"} & lay
    sec = e.build_section_doc([100.0])
    assert any(x.dxf.layer == "SEC_CONCRETE" for x in sec.modelspace())
    plan = e.build_plan_doc(floors=[1])
    assert any(x.dxf.layer == "PLAN_PASSAGE" for x in plan.modelspace())
    e.build_profile_doc()


def test_draft_to_spec_and_sta():
    """탭 초안 → InclineSpec (상대 STA = 절대 → 상대 정거장 시점 기준), 아치 반경 비우면 반원, 잘못된 입력 오류"""
    from gui.incline_draft import InclineDraft, InclineDrafts
    d = InclineDrafts()
    d.items = [InclineDraft(target="터널", target_floor="1", side="오른쪽 (−t)", sta="100", floor=1, esc_count="2")]
    sp = d.to_specs()[0]
    assert sp.target == "터널" and sp.side == -1 and sp.sta == 100.0 and sp.arch_r is None and sp.escalator_count == 2
    d.items[0].arch_r = "3.5"
    assert d.to_specs()[0].arch_r == 3.5
    for attr, val in (("target", ""), ("esc_count", "1.5"), ("sta", "x")):
        bad = InclineDraft(target="터널", sta="100")
        setattr(bad, attr, val)
        with pytest.raises(ValueError):
            bad.to_spec("경사갱 1")
    # sta 는 상대 정거장 시점 STA 를 빼서 s 로 — s 를 엉뚱하게 줘도 sta 가 이김
    cfg = side_scene()
    sp = cfg.inclines[0]
    B = cfg.linked[0].cfg
    sc = sp.s
    sp.s, sp.sta = 5.0, sc + B.station.start_station
    cfg.validate()
    name, side, slices = B.lining_cuts[0]
    assert min(s0 for s0, *_ in slices) == pytest.approx(sc - (sp.inner_width / 2 + sp.lining_t))


@pytest.fixture
def app(tmp_path):
    import tkinter as tk
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    a = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    root.update()
    yield a
    root.destroy()


def test_incline_tab_gui(app, tmp_path):
    """20.경사갱 탭: 추가 → 상대 정거장 콤보 = 다른 정거장, 입력 → 상태 저장·열기"""
    app.add_station()
    app.station_name_var.set("깊은역")
    app.switch_station(0)
    tab = app.incline_tab
    assert app.notebook.tab(19, "text") == "20.경사갱"
    tab.add()
    it = tab.drafts.items[0]
    assert it.target == "깊은역" and tab._combos[(0, "target")].get() == "깊은역"
    tab._vars[(0, "sta")].set("120")
    tab._vars[(0, "inner_width")].set("6")
    assert it.sta == "120" and it.inner_width == "6"
    fc = tab._combos[(0, "finish")]                                # 마감 종류 콤보 ('(통로)' = 마감표 '통로')
    assert fc.get() == "(통로)" and "대합실" in fc["values"]
    fc.set("대합실")
    fc.event_generate("<<ComboboxSelected>>")
    assert it.finish == "대합실"
    st = app.collect_state()
    assert st.incline_drafts[0].target == "깊은역" and st.incline_drafts[0].sta == "120"
    path = str(tmp_path / "i.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert not app.incline_tab.drafts.items
    assert app.on_open(path)
    got = app.incline_tab.drafts.items[0]
    assert got.target == "깊은역" and got.sta == "120" and got.inner_width == "6" and got.finish == "대합실"


# ====================================================================== 경로 방식 (꺾임점, 양 끝 자동 직각)
def path_scene(points, esc_segment=0, off=120.0, mode="station"):
    """터널 정거장(개착 −t 쪽 off m)에서 꺾여 올라오는 경사갱 — points = 꺾임점 (개착 정거장 s, t)"""
    from passages.passage_spec import PathVertex
    cfg = side_scene(off=off)
    sp = cfg.inclines[0]
    if mode == "world":
        sp.path = [PathVertex("world", *cfg.to_world(s, t)) for s, t in points]
    else:
        sp.path = [PathVertex("station", s, t) for s, t in points]
    sp.esc_segment = esc_segment
    sp.s = -999.0                                                   # 경로 방식은 측점·쪽을 쓰지 않음
    return cfg


ZIG = [(100.0, -105.0), (115.0, -90.0)]                             # 왼쪽 45° → 오른쪽 45°
ZIG0 = [(100.0, -40.0), (115.0, -25.0)]


@pytest.mark.parametrize("pts,j", [(ZIG, 2), (ZIG0, 0)])
def test_path_route(pts, j):
    cfg = path_scene(pts, j)
    cfg.validate()
    lay = cfg.incline_layouts[0]
    route = [cfg.to_station(*p) for p in lay.route]
    assert route[0] == pytest.approx((100.0, -120.0), abs=1e-6)       # 첫 꺾임점에서 터널 선형에 내린 수선의 발
    assert route[1:3] == [pytest.approx(p, abs=1e-6) for p in pts]
    half = cfg.station.width / 2 + cfg.station.wall_t_at(1)
    assert route[3] == pytest.approx((115.0, -half), abs=1e-6)        # 마지막 꺾임점에서 측벽에 직각
    assert lay.attach == "SIDE" and lay.attach_side == -1 and lay.host_s == pytest.approx(115.0)
    L = sum(math.dist(p, q) for p, q in zip(lay.route, lay.route[1:]))
    assert lay.u["end"] == pytest.approx(L)
    op = cfg.induced_wall[0]
    assert op[3] == pytest.approx(115.0 - 2.5) and op[4] == pytest.approx(115.0 + 2.5)
    B = cfg.linked[0].cfg
    name, side, slices = B.lining_cuts[0]
    assert side == 1 and min(s0 for s0, *_ in slices) == pytest.approx(100.0 - 3.1)
    fr = lay.frame                                                  # 출입구 좌표 = 에스컬레이터 구간 (u = 펼친 거리)
    seg = (lay.route[j], lay.route[j + 1])
    d = (seg[1][0] - seg[0][0], seg[1][1] - seg[0][1])
    assert (fr.ux, fr.uy) == pytest.approx(tuple(c / math.hypot(*d) for c in d))
    U = sum(math.dist(p, q) for p, q in zip(lay.route[:j + 1], lay.route[1:j + 1]))
    assert fr.to_world(U, 0.0) == pytest.approx(seg[0])
    assert U < lay.u["truss_lo"] and lay.u["truss_hi"] < U + math.dist(*seg)


def test_path_world_vertices_same():
    a = path_scene(ZIG, 2)
    b = path_scene(ZIG, 2, mode="world")
    a.validate()
    b.validate()
    assert a.incline_layouts[0].route == [pytest.approx(p) for p in b.incline_layouts[0].route]


def test_path_mitre_faces_meet():
    """꺾임부 연귀: 앞 구간 끝 단면 = 뒤 구간 시작 단면 (같은 세계 꼭짓점)"""
    cfg = path_scene(ZIG, 2)
    cfg.validate()
    e = StationCADEngine(cfg)
    ent = next(x for x in e.entrances.entrances if x.name == "IS1")
    lay = ent.layout
    bends = [sum(math.dist(p, q) for p, q in zip(lay.route[:i + 1], lay.route[1:i + 1])) for i in (1, 2)]
    for el in ent.elements:
        for U in bends:
            ends = sorted(tuple(tuple(round(c, 6) for c in q) for q in p.rings()[1]) for p in el.pieces if abs(p.u1 - U) < 1e-9)
            starts = sorted(tuple(tuple(round(c, 6) for c in q) for q in p.rings()[0]) for p in el.pieces if abs(p.u0 - U) < 1e-9)
            assert ends and ends == starts, (el.name, U)


def test_path_no_overlap_random_points():
    cfg = path_scene(ZIG, 2)
    cfg.validate()
    e = StationCADEngine(cfg)
    ent, members = _members(cfg, e)
    lay = ent.layout
    rng = np.random.default_rng(11)
    out = []
    for (x0, y0), (x1, y1) in zip(lay.route, lay.route[1:]):
        n = 25000
        f = rng.uniform(-0.1, 1.1, n)
        v = rng.uniform(-4.5, 4.5, n)
        L = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        zc = lay.z_floor if (x0, y0) == lay.route[0] else lay.ground
        z = zc + rng.uniform(-2.0, 8.0, n)
        out.append(np.column_stack([x0 + f * (x1 - x0) - v * uy, y0 + f * (y1 - y0) + v * ux, z]))
    P = np.vstack(out)
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {"IS1_FLOOR", "IS1_WALL_L", "IS1_WALL_R", "IS1_ROOF_ARCH"} <= hit


def test_path_volume_formula_mesh_ifc(tmp_path):
    """연귀 조각 체적 = 메쉬 = IFC (조각마다 자기 구간 좌표계 — IFC 는 출입구 좌표로 옮김), 아치 = 고리 × 펼친 길이 (대칭 단면)"""
    cfg = path_scene(ZIG, 2)
    cfg.validate()
    e = StationCADEngine(cfg)
    ent = next(x for x in e.entrances.entrances if x.name == "IS1")
    lay = ent.layout
    ring = sum(S.area(p) for p in arch_section(cfg.inclines[0]).pieces)
    arch = next(x for x in ent.elements if x.code == "ROOF_ARCH")
    assert sum(p.volume for p in arch.pieces) == pytest.approx(ring * (lay.u["end"] - lay.u["arch"]), rel=1e-9)
    wl, wr = (next(x for x in ent.elements if x.code == c) for c in ("WALL_L", "WALL_R"))
    assert sum(p.volume for p in wl.pieces) == pytest.approx(sum(p.volume for p in wr.pieces), rel=1e-9)   # 왼·오른 꺾임이 상쇄
    path = str(tmp_path / "p.ifc")
    e.generate_ifc(path)
    f, iv = _ifc(path)
    for x in ent.elements:
        formula = sum(p.volume for p in x.pieces)
        assert PM.mesh_volume([f for p in x.pieces for f in p.faces()]) == pytest.approx(formula, rel=1e-9)
        assert iv[x.name] == pytest.approx(formula, rel=1e-6)


def test_path_errors():
    with pytest.raises(ValueError, match="꺾임각"):
        path_scene([(100.0, -105.0), (85.0, -110.0)], 2).validate()       # 108° 꺾임
    with pytest.raises(ValueError, match="외곽 안"):
        path_scene([(100.0, -105.0), (100.0, -5.0)], 0).validate()
    with pytest.raises(ValueError, match="에스컬레이터 구간 2"):
        path_scene(ZIG, 1).validate()                                  # 가운데 짧은 구간
    with pytest.raises(ValueError, match="라이닝 안"):
        path_scene([(100.0, -118.0)], 1).validate()
    with pytest.raises(ValueError, match="구간 4"):
        path_scene(ZIG, 3).validate()
    with pytest.raises(ValueError, match="첫 구간"):
        path_scene([(100.0, -106.0), (115.0, -91.0)], 2).validate()


def test_path_draft_and_tab(app, tmp_path):
    """경로 방식 초안 → PathVertex(STA → s), 탭: 방식 콤보·꺾임점 표, 저장·열기"""
    from gui.incline_draft import METHOD_PATH, InclineDraft
    from gui.passage_draft import VertexDraft
    d = InclineDraft(target="터널", method=METHOD_PATH, vertices=[VertexDraft("1100", "-105"), VertexDraft("1115", "-90")], esc_seg="3")
    sp = d.to_spec("경사갱 1", 1000.0)
    assert [(v.x, v.y) for v in sp.path] == [(100.0, -105.0), (115.0, -90.0)] and sp.esc_segment == 2 and sp.sta is None
    with pytest.raises(ValueError, match="꼭짓점"):
        InclineDraft(target="터널", method=METHOD_PATH).to_spec("경사갱 1")
    app.add_station()
    app.switch_station(0)
    tab = app.incline_tab
    tab.add()
    tab.set_method(0, METHOD_PATH)
    assert (0, "side") not in tab._combos and (0, "sta") not in tab._vars
    tab.add_vertex(0)
    tab.add_vertex(0)
    tab._vars[(0, "v0_x")].set("1100")
    tab._vars[(0, "v1_y")].set("-90")
    it = tab.drafts.items[0]
    assert it.vertices[0].x == "1100" and it.vertices[1].y == "-90"
    tab.remove_vertex(0, 1)
    assert len(it.vertices) == 1
    path = str(tmp_path / "p.ssbim")
    assert app._save_to(path)
    app.on_new()
    assert app.on_open(path)
    got = app.incline_tab.drafts.items[0]
    assert got.is_path and got.vertices[0].x == "1100" and isinstance(got.vertices[0], VertexDraft)


def test_path_edit_collect():
    """미리보기 경로 편집: 경사갱 꺾임점 (양 끝 자동 제외), 옮기면 초안 STA·t 가 바뀜"""
    from gui import path_edit as PE
    from gui.incline_draft import METHOD_PATH, InclineDraft, InclineDrafts
    from gui.passage_draft import VertexDraft
    cfg = path_scene(ZIG, 2)
    cfg.validate()
    base = cfg.station.start_station
    d = InclineDrafts()
    d.items = [InclineDraft(target="터널", method=METHOD_PATH, vertices=[VertexDraft(str(base + s), str(t)) for s, t in ZIG])]
    paths = [p for p in PE.collect_paths(cfg, {"incline_drafts": d}) if p.kind == PE.INCLINE]
    assert len(paths) == 1 and paths[0].points == [pytest.approx(p, abs=1e-6) for p in ZIG]
    PE.move({"incline_drafts": d}, paths[0], 1, 118.0, -88.0, base, None)
    assert float(d.items[0].vertices[1].x) == pytest.approx(base + 118.0) and d.items[0].vertices[1].y == "-88"


# ====================================================================== 터널 정거장 쪽 입력 (역할 바꿈)
def reverse_scene(main):
    """같은 배치를 터널 정거장(기준)에 입력 — 상대 = 개착 정거장, 층·상대 층 맞바꿈, 꺾임점은 터널 정거장 좌표"""
    import dataclasses
    from passages.passage_spec import PathVertex
    B = main.linked[0].cfg
    inc, main.linked, main.inclines = main.inclines, [], []
    B.name = "터널"
    B.linked = [LinkedStation("개착", "full", main)]
    B.inclines = [dataclasses.replace(sp, target="개착", floor=sp.target_floor, target_floor=sp.floor,
                                      path=[PathVertex("station", *B.to_station(*main.to_world(v.x, v.y))) for v in sp.path])
                  for sp in inc]
    return B


@pytest.mark.parametrize("make", [lambda: side_scene(), lambda: path_scene(ZIG, 2)])
def test_reverse_input_same_layout(make):
    a = make()
    a.validate()
    r = reverse_scene(make())
    r.validate()
    A2 = r.linked[0].cfg
    la, lb = a.incline_layouts[0], A2.incline_layouts[0]
    assert r.incline_layouts == [] and r.incline_own == [lb] and A2.incline_own == []   # 배치는 개착 정거장, 입력은 터널
    assert lb.owner == "터널" and lb.host == "개착" and lb.own_floor == 1
    assert lb.route == [pytest.approx(p, abs=1e-9) for p in la.route]
    assert A2.induced_wall == a.induced_wall
    (n1, s1, c1), (n2, s2, c2) = r.lining_cuts[0], a.linked[0].cfg.lining_cuts[0]   # 측점 = to_station 반복 (끝자리 차이)
    assert (n1, s1) == (n2, s2) and np.allclose(c1, c2, atol=1e-9) and len(r.lining_cuts) == 1
    e = StationCADEngine(r)                                        # 터널 정거장 평면(B1F)에 경사갱 아래쪽 + 개착 정거장 외곽 안내
    names = {i.name for i in e.linked.plan_world_items(1, 2.0)}
    assert any(n.startswith("IS1_") for n in names)
    from gui import path_edit as PE
    got = PE.incline_targets(r)
    assert [g[0] for g in got] == ["개착"]
    half = a.station.width / 2 + a.station.max_wall_t
    ts = [t for _, t in (A2.to_station(*r.to_world(*p), extend=True) for p in got[0][1])]
    assert max(ts) == pytest.approx(half, abs=1e-6) and min(ts) == pytest.approx(-half, abs=1e-6)


def test_reverse_errors():
    r = reverse_scene(side_scene())
    r.inclines[0].target = "터널2"
    with pytest.raises(ValueError, match="상대 정거장 '터널2'"):
        r.validate()
    r = reverse_scene(side_scene())
    r.linked[0].cfg.inclines = [InclineSpec(target="터널", side=1, s=100.0, floor=1)]   # 같은 이름 IS1 이 개착 쪽에도
    with pytest.raises(ValueError, match="이름이 중복"):
        r.validate()
    r = reverse_scene(side_scene())
    r.inclines[0].side = -1                                        # 반대쪽: 개착 정거장에 닿지 않음 — '개착 정거장 개착' 문구
    with pytest.raises(ValueError, match="개착 정거장 개착"):
        r.validate()


# ====================================================================== 실내 마감 (평천장 경사 천장판 + 조명)
def finish_scene(make=None):
    """마감 켬 + 마감표 모든 종류에 걸레받이·조명 (GUI 기본값과 같이)"""
    import dataclasses
    cfg = (make or side_scene)()
    fs = cfg.finish_settings
    fs.enabled = True
    for k, f in list(fs.table.items()):
        fs.table[k] = dataclasses.replace(f, skirt_h=0.2 if f.wall_t > 0 else 0.0, light_s=2.4, light_t=2.4, diff_gap=4.8)
    return cfg


def _fin(make=None):
    cfg = finish_scene(make)
    cfg.validate()
    e = StationCADEngine(cfg)
    return cfg, e, next(x for x in e.entrances.entrances if x.name == "IS1")


def test_finish_levels_ceiling_and_tail():
    """걷는 면 = 구조 바닥 + 마감 높이 (에스컬레이터 스텝 코 선도), 천장판 하면 = 아치 시작선 − (천장판 + 천장틀), 천장틀 윗면 = 시작선,
    에스컬레이터 위 천장 높이 ≥ 머리 높이, 위 끝 = 개착 정거장 실 벽 마감 표면까지, 실 벽 마감은 경사갱 마감 개구부만 비움"""
    from finishes.finish_layout import room_wall_holes
    cfg, e, ent = _fin()
    lay = ent.layout
    ft = cfg.finish_settings.for_room("통로")
    x = lay.finish_ctx
    assert lay.finish_type is ft and lay.ffl == ft.ffl > 0
    assert (x.zlf, x.zuf) == pytest.approx((x.zl + ft.ffl, x.zu + ft.ffl))
    assert lay.escalator.finish_levels == pytest.approx((x.zlf, x.zuf))
    assert lay.ceiling_drop == pytest.approx(ft.board_t + ft.frame_depth)
    by = {f.code: f for f in ent.finishes}
    top = lambda f, fn: max(fn(p) for p in f.pieces)
    zmax = lambda p: max(r[2] for ring in p.rings() for r in ring)
    zmin = lambda p: min(r[2] for ring in p.rings() for r in ring)
    assert top(by["FIN_FLOOR1"], zmax) == pytest.approx(x.zlf) and top(by["FIN_FLOOR2"], zmax) == pytest.approx(x.zuf)
    head = e.cfg.incline_layouts[0].spec.esc_headroom
    for u in np.linspace(x.truss_lo, x.truss_hi, 60):                # 천장판 하면 − 스텝 코 선 ≥ 에스컬레이터 머리 높이
        assert x.spring.at(u) - lay.ceiling_drop - x.nose(u) >= head - 1e-9
    frames = [p for f in ent.finishes if f.kind == "FRAME" for p in f.pieces]
    assert max(zmax(p) - x.spring.at(p.u1) for p in frames) == pytest.approx(0.0, abs=1e-9)   # 천장틀 윗면 = 아치 시작선
    from inclines.incline_finish import _tail
    wst, hface, hwall, hback = _tail(cfg, x)
    assert wst == pytest.approx(cfg.station.wall_t_at(1)) and hface > 0
    assert max(p.u1 for p in by["FIN_WALL_L"].pieces) == pytest.approx(x.L + wst + hface)
    assert max(p.u1 for p in by["FIN_FLOOR2"].pieces) == pytest.approx(x.L + wst)
    assert max(p.u1 for p in by["FIN_CEILING"].pieces) == pytest.approx(x.L + wst + hface - hwall)
    assert min(zmin(p) for p in by["FIN_HEAD"].pieces) == pytest.approx(x.spring.at(x.u_wall) - lay.ceiling_drop + ft.board_t)
    op = next(o for o in cfg.wall_openings() if o[0] == "IS1")
    holes = room_wall_holes(cfg, op, True)
    gap = ft.face - ft.wall_t
    assert holes[0] == pytest.approx((op[3] + gap, op[4] - gap, op[5], op[6] - lay.ceiling_drop))
    front = ft.skirt_span(ft.face)[1]
    assert holes[1] == pytest.approx((op[3] + front, op[4] - front, op[5], op[5] + ft.ffl + ft.skirt_h))
    assert len(lay.fixtures) > 10 and sum(f.host == "IS1" for f in e.corridor_fixtures.elements) == len(lay.fixtures)


def _faces_inside(faces, q, tol=1e-7):
    c = np.mean([np.mean(f, axis=0) for f in faces], axis=0)
    for f in faces:
        f = np.asarray(f, dtype=float)
        n = np.cross(f[1] - f[0], f[2] - f[0])
        if np.linalg.norm(n) < 1e-12 and len(f) > 3:
            n = np.cross(f[2] - f[0], f[3] - f[0])
        if np.linalg.norm(n) < 1e-12:
            continue
        n = n / np.linalg.norm(n)
        if np.dot(n, c - f[0]) > 0:
            n = -n
        if np.dot(n, q - f[0]) > tol:
            return False
    return True


@pytest.mark.parametrize("make", [side_scene, end_scene, lambda: path_scene(ZIG, 2)])
def test_finish_no_overlap(make):
    """마감 조각 안의 무작위 점이 다른 마감·조명·경사갱 구조·에스컬레이터·개착 벽·실 마감 안에 없음 (꺾임부 연귀 포함)"""
    import random
    from engine.linked_engine import _chunks_of
    cfg, e, ent = _fin(make)
    fin = [(f.name, p.faces()) for f in ent.finishes for p in f.pieces]
    fin += [(fx.name, fx.body.faces()) for fx in e.corridor_fixtures.elements if fx.host == "IS1"]
    others = list(fin)
    others += [(el.name, strip_faces(ent.frame, st, *el.t_range)) for el in ent.elements for st in el.shape.strips]
    others += [(el.name, p.faces()) for el in ent.elements for p in el.pieces]
    others += [(p.name, strip_faces(ent.frame, st, *p.t_range)) for esc in ent.escalators for p in esc.parts
               for st in p.shape.strips if st.s1 - st.s0 > 1e-6]
    others += [(x.name, PM.mesh_faces(cfg, p)) for x in e.finishes.all_elements() for p in x.pieces]
    others += [(w.name, f) for pk in e.walls.wall_packages for w in pk.walls for m in w.members for f in _chunks_of(cfg, m)]
    box = lambda fs: (np.min([v for f in fs for v in f], axis=0), np.max([v for f in fs for v in f], axis=0))
    boxes = [box(fs) for _, fs in others]
    rng = random.Random(5)
    n_in = 0
    for name, fs in fin[::2]:
        lo, hi = box(fs)
        near = [o for o, (l2, h2) in zip(others, boxes) if o[1] is not fs and np.all(l2 <= hi + 0.01) and np.all(h2 >= lo - 0.01)]
        for _ in range(12):
            q = lo + (hi - lo) * np.array([rng.random() for _ in range(3)])
            if not _faces_inside(fs, q):
                continue
            n_in += 1
            hit = next((n2 for n2, f2 in near if n2 != name and _faces_inside(f2, q)), None)
            assert hit is None, (name, hit, q)
    assert n_in > 50


def test_finish_volume_mesh_ifc(tmp_path):
    """마감 체적 = 조각 공식 = 메쉬 = IFC (IfcCovering·천장틀 IfcMember, 꺾인 구간 좌표계 조각), 바닥 = 폭 × 길이 × 두께"""
    import ifcopenshell.geom
    cfg, e, ent = _fin(lambda: path_scene(ZIG, 2))
    lay = ent.layout
    ft = lay.finish_type
    x = lay.finish_ctx
    by = {f.code: f for f in ent.finishes}
    from inclines.incline_finish import _tail
    wst = _tail(cfg, x)[0]
    fl = by["FIN_FLOOR1"].volume + by["FIN_FLOOR2"].volume
    assert fl == pytest.approx(2 * x.a * ft.floor_t * ((x.truss_lo - x.u_floor) + (x.L + wst - x.truss_hi)), rel=1e-9)
    for f in ent.finishes:
        assert PM.mesh_volume([q for p in f.pieces for q in p.faces()]) == pytest.approx(f.volume, rel=1e-6)
    path = str(tmp_path / "f.ifc")
    e.generate_ifc(path)
    import ifcopenshell
    fi = ifcopenshell.open(path)
    s = ifcopenshell.geom.settings()
    s.set(s.USE_WORLD_COORDS, True)
    iv = {}
    for el in fi.by_type("IfcCovering") + fi.by_type("IfcMember"):
        if el.Name.startswith("IS1_FIN"):
            sh = ifcopenshell.geom.create_shape(s, el)
            v = np.array(sh.geometry.verts).reshape(-1, 3)
            fc = np.array(sh.geometry.faces).reshape(-1, 3)
            iv[el.Name] = np.einsum("ij,ij->i", v[fc[:, 0]], np.cross(v[fc[:, 1]], v[fc[:, 2]])).sum() / 6.0
    assert set(iv) == {f.name for f in ent.finishes}
    for f in ent.finishes:
        assert iv[f.name] == pytest.approx(f.volume, rel=1e-6), f.name
    assert any(x.Name.startswith("LT_IS1_") for x in fi.by_type("IfcLightFixture"))
    doc = e.build_3d_doc()
    layers = {f.dxf.layer for f in doc.modelspace().query("3DFACE")}
    assert {"FIN_FLOOR", "FIN_WALL", "FIN_CEILING", "FIN_LIGHT"} <= layers


def test_finish_off_and_errors():
    """마감 끔 = 예전 그대로 (마감 없음, 걷는 면 = 구조), 벽 높이 − 천장판·천장틀 < 머리 높이 오류, 없는 마감 종류 오류"""
    cfg = side_scene()
    cfg.validate()
    lay = cfg.incline_layouts[0]
    assert lay.finish_type is None and lay.ffl == 0.0 and lay.finish_ctx.zlf == lay.finish_ctx.zl
    assert not next(x for x in StationCADEngine(cfg).entrances.entrances if x.name == "IS1").finishes
    cfg = finish_scene()
    cfg.inclines[0].wall_h = 2.32
    with pytest.raises(ValueError, match="천장판·천장틀"):
        cfg.validate()
    cfg = finish_scene()
    cfg.inclines[0].finish = "없는마감"
    with pytest.raises(ValueError, match="없는마감"):
        cfg.validate()
    from gui.incline_draft import InclineDraft
    assert InclineDraft(target="터널", sta="100").to_spec("경사갱 1").finish == ""
    assert InclineDraft(target="터널", sta="100", finish="대합실").to_spec("경사갱 1").finish == "대합실"
