"""지붕 위 출입구 (수직구 정거장 4단계-1): 대합실 → 중층 → 지상, 정거장 안에 선 외부 엘리베이터"""
import dataclasses
import math
import random

import ifcopenshell
import ifcopenshell.geom
import pytest

from columns.column_params import ColumnParameters, FloorColumnSpec
from config.alignment import HeadingAlignment
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from elevators.ext_ev import ExtEvSpec
from engine.cad_engine import StationCADEngine
from escalators.escalator_spec import EscalatorSpec
from finishes.finish_spec import FinishSettings
from helper import prism_member as PM
from helper import trap_region as TR
from platforms.platform_params import PlatformParameters
from roofexits.roofexit_layout import layout_roof_exits, offset_poly, poly_traps, signed_area
from roofexits.roofexit_spec import RoofExitSpec, RoofLeg, SupportWall
from stairs.stair_spec import StairSpec

G = 9.27                 # 지표 (천장 슬래브 상면 = 6.0, 중층 = 7.5)


def config(finish=False, ev=True, **kw):
    a = 10.0 if finish else 16.5                          # 천장 마감이 있으면 머리 높이 기준이 낮아 개구부가 길어짐
    out = [(a, -4.0), (46.0, -4.0), (46.0, 9.0), (34.0, 9.0), (34.0, 13.0), (a, 13.0)]      # ㄱ 자 외곽
    spec = RoofExitSpec(outline=out, supports=[SupportWall(42.0, -2.0, 42.0, 2.0)],
                        legs=[RoofLeg("escalator", 34.0, -1.0, 30.0, count=2, forecourt=False), RoofLeg("stair", 30.0, 9.3, 180.0, width=3.0)])
    spec = dataclasses.replace(spec, **kw.pop("exit", {}))
    base = dict(
        align=HeadingAlignment(bp_x=300.0, bp_y=-50.0, heading_deg=25.0, grade_permil=kw.pop("grade", 0.0), length=90.0),
        station=StationParameters(start_station=10.0, length=60.0, width=30.0, floor_heights=[6.0], wall_ts=[0.8], floor_t=1.0, roof_t=0.8, ground_el=G),
        platform=PlatformParameters(plat_thick=0.0), column=ColumnParameters(floors={1: FloorColumnSpec(rows=[])}),
        escalators=[EscalatorSpec(lower_floor=1, s_wp=13.0, t_center=0.0), EscalatorSpec(lower_floor=1, s_wp=13.0, t_center=1.7)],
        stairs=[StairSpec(lower_floor=1, s_start=10.5, t_center=5.0, width=3.0)], roof_exits=[spec],
        finish_settings=FinishSettings(enabled=finish))
    if ev:
        base["ext_evs"] = [ExtEvSpec(host="inside", floor=1, u=53.0, t=4.0, face="-t", low_face="-u")]
    base.update(kw)
    return StationProjectConfig(**base)


def mesh(faces) -> float:
    return PM.mesh_volume(faces)


def ifc_volume(el) -> float:
    s = ifcopenshell.geom.settings()
    g = ifcopenshell.geom.create_shape(s, el).geometry
    v, f = g.verts, g.faces
    p = [v[i:i + 3] for i in range(0, len(v), 3)]
    o = p[0]
    d = lambda q: [q[k] - o[k] for k in range(3)]
    vol = 0.0
    for i in range(0, len(f), 3):
        a, b, c = d(p[f[i]]), d(p[f[i + 1]]), d(p[f[i + 2]])
        vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return abs(vol)


@pytest.fixture(scope="module")
def eng():
    return StationCADEngine(config())


def test_arrival_and_openings(eng):
    cfg = eng.cfg
    e, s = cfg.escalator_layouts(), cfg.stair_layouts()[0]
    assert cfg.station.level_name(2) == "중층"
    assert e[0].finish_levels[1] == pytest.approx(7.5) and s.n_risers * s.riser == pytest.approx(7.5)
    # 천장 슬래브 개구부 끝 = 트러스 하면(코 선 − 1.15)이 천장 슬래브 상면(6.0)에 닿는 곳 (경사 30° 직선 구간)
    assert e[0].opening is e[1].opening
    assert e[0].opening.s_end == pytest.approx(13.0 + (6.0 + 1.15) / math.tan(math.radians(30.0)), abs=1e-6)
    assert e[0].mid_open[1] == pytest.approx(13.0 + 7.5 / math.tan(math.radians(30.0)) + 2.8)
    # 계단: 개구부 끝에서 하면이 천장 슬래브 상면
    at = [x.zb_at(s.opening.s_end) for p in s.parts for x in p.strips if x.s0 - 1e-9 <= s.opening.s_end <= x.s1 + 1e-9]
    assert min(abs(z - 6.0) for z in at) < 1e-6
    # 개구부 앞 머리 높이 (스텝 코 선 ~ 천장 슬래브 하면 5.2)
    assert 2.3 <= 5.2 - e[0].nose(e[0].opening.s_start - 13.0) < 2.3 + 0.24
    roof = next(p for pk in eng.slabs.slab_packages for p in pk.slabs if p.name.endswith("ROOF"))
    ev = 3.17 * 3.13
    want = 61.6 * 31.6 - sum(o.length * o.width for o in (e[0].opening, s.opening)) - ev
    assert roof.net_volume == pytest.approx(want * 0.8)


def test_structure_volumes(eng):
    """외곽 벽·중층 슬래브 체적 = 다각형 공식 = 메쉬"""
    cfg, x = eng.cfg, eng.roof_exits.exits[0]
    lay, sp = x.layout, x.layout.spec
    inner = [(16.5, -4.0), (46.0, -4.0), (46.0, 9.0), (34.0, 9.0), (34.0, 13.0), (16.5, 13.0)]
    A = signed_area(inner)
    assert A == pytest.approx(29.5 * 13 + 17.5 * 4)
    per = 29.5 + 13 + 12 + 4 + 17.5 + 17
    ring = per * 0.4 + 4 * 0.4 ** 2                     # 볼록 5 − 오목 1 꼭짓점
    assert signed_area(offset_poly(inner, 0.4)) - A == pytest.approx(ring)
    h, low = G + 0.9 - 6.0, 0.6                          # 벽 높이, 출구 자리에서 낮아진 높이 (0.9 − 0.3)
    wes, wst = 2 * 1.6 + 0.25, 3.0
    walls = [e for e in x.elements if e.kind == "WALL" and e.code.startswith("WALL_")]
    assert sum(e.volume for e in walls) == pytest.approx(ring * h - (wes / math.cos(math.radians(30.0)) + wst) * 0.4 * low)
    lays = cfg.escalator_layouts()
    st = cfg.stair_layouts()[0]
    end = 30.0 - 0.0
    mid_low = sum(TR.area(TR.intersect([(*m, a, b, a, b)], poly_traps(inner)))
                  for m, a, b in ((lays[0].mid_open, lays[0].opening.t_lo, lays[0].opening.t_hi), (st.mid_open, st.opening.t_lo, st.opening.t_hi)))
    leg = lay.legs[0]
    assert end and leg.escalators[0].rise == pytest.approx(G + 0.3 - 7.5)
    pit = 2.4 + 1.15 / math.tan(math.radians(30.0))      # 트러스 하단 끝 ~ 하면이 중층 상면에 닿는 곳
    assert x.element("MID").volume == pytest.approx((A - mid_low - pit * wes) * sp.mid_t, rel=1e-9)
    assert x.element("SUPPORT_1").volume == pytest.approx(4.0 * 0.2 * 1.3)
    for e in x.elements:
        assert e.volume == pytest.approx(sum(mesh(p.faces()) for p in e.pieces), rel=1e-6), e.code
        assert all(mesh(p.faces()) > 0 for p in e.pieces)


def solids(eng):
    """[(이름, 세계 볼록 조각)] — 천장 슬래브·지붕 위 출입구·지상 구간·중층 설비·외부 EV"""
    from elevators.ext_ev_overlap import Convex
    from helper.strip_member import strip_faces
    from engine.linked_engine import _chunks_of
    cfg, out = eng.cfg, []
    for pk in eng.slabs.slab_packages:
        out += [(s.name, Convex(s.name, f)) for s in pk.slabs for m in s.members for f in _chunks_of(cfg, m)]
    for pk in eng.walls.wall_packages:
        out += [(w.name, Convex(w.name, f)) for w in pk.walls for m in w.members for f in _chunks_of(cfg, m)]
    for x in eng.roof_exits.exits:
        out += [(e.name, Convex(e.name, p.faces())) for e in x.elements for p in e.pieces]
    for ent in eng.entrances.entrances:
        out += [(n, Convex(n, strip_faces(ent.frame, s, *m.t_range))) for n, m in eng.entrances.strip_members(ent)
                for s in m.shape.strips if min(s.zt - s.zb0, s.zt_end - s.zb1) > 1e-6]
    for esc in eng.escalators.all_escalators():
        out += [(p.name, Convex(p.name, strip_faces(cfg, s, *p.t_range))) for p in esc.parts + esc.steps for s in p.shape.strips
                if min(s.zt - s.zb0, s.zt_end - s.zb1) > 1e-6]
    for st in eng.stairs.all_stairs():
        out += [(p.name, Convex(p.name, strip_faces(cfg, s, *p.t_range))) for p in st.parts + st.finishes for s in p.shape.strips
                if min(s.zt - s.zb0, s.zt_end - s.zb1) > 1e-6]
    for x in eng.ext_evs.ext_evs:
        for e in x.elements:
            out += [(e.name, Convex(e.name, strip_faces(e.frame, s, *e.t_range))) for s in e.shape.strips]
            out += [(e.name, Convex(e.name, p.faces())) for p in e.pieces]
    for f in eng.finishes.all_elements() if eng.cfg.finish_settings.enabled else []:
        out += [(f.name, Convex(f.name, g)) for p in f.pieces for g in ([p.faces()] if hasattr(p, "faces") else _chunks_of(cfg, p))]
    return out


def inside(c, p, tol=1e-4) -> bool:
    if any(p[k] < c.lo[k] + tol or p[k] > c.hi[k] - tol for k in range(3)):
        return False
    for n in c.normals:
        w = c.pts @ n
        q = float(p[0] * n[0] + p[1] * n[1] + p[2] * n[2])
        if q < w.min() + tol or q > w.max() - tol:
            return False
    return True


def clashes(eng, n=40000, seed=1) -> set:
    """부재마다 안쪽 점이 다른 부재 안에 드는 짝 (같은 부재의 조각끼리 제외). 볼록 조각의 면 법선으로 판정"""
    sol = solids(eng)
    rnd = random.Random(seed)
    lo = [min(c.lo[k] for _, c in sol) for k in range(3)]
    hi = [max(c.hi[k] for _, c in sol) for k in range(3)]
    grid = {}
    for i, (_, c) in enumerate(sol):
        for gx in range(int(c.lo[0] // 2), int(c.hi[0] // 2) + 1):
            for gy in range(int(c.lo[1] // 2), int(c.hi[1] // 2) + 1):
                grid.setdefault((gx, gy), []).append(i)
    bad = set()
    for _ in range(n):
        p = [rnd.uniform(lo[k], hi[k]) for k in range(3)]
        hit = {sol[i][0] for i in grid.get((int(p[0] // 2), int(p[1] // 2)), []) if inside(sol[i][1], p)}
        if len(hit) > 1:
            bad.add(tuple(sorted(hit)))
    return bad


@pytest.mark.parametrize("kw", [{}, dict(finish=True), dict(grade=4.0, finish=True), dict(grade=-3.0)], ids=str)
def test_no_overlap(kw, eng):
    """무작위 점 9만 개: 구조·설비·실 마감·외부 EV 가 서로 겹치지 않음"""
    assert clashes(StationCADEngine(config(**kw)) if kw else eng, 90000) == set()


def test_graded_volume():
    """종단구배: 중층은 정거장 구배를 따르고 출구·벽 윗면은 수평 — 체적 공식(평균 높이)"""
    e = StationCADEngine(config(grade=5.0, ev=False, exit=dict(legs=[], supports=[])))
    x = e.roof_exits.exits[0]
    ring = signed_area(x.layout.outer) - signed_area(x.layout.inner)
    region = TR.subtract(poly_traps(x.layout.outer), poly_traps(x.layout.inner))
    sm = sum(TR.area([p]) * _cs(p) for p in region) / ring
    walls = [w for w in x.elements if w.kind == "WALL"]
    assert sum(w.volume for w in walls) == pytest.approx(ring * (G + 0.9 - 6.0 - 0.05 - 0.005 * sm), rel=1e-6)      # 측점 0 표고 = 10 × 5‰


def _cs(p) -> float:
    """사다리꼴 조각의 도심 s"""
    s0, s1, l0, h0, l1, h1 = p
    a, b = h0 - l0, h1 - l1
    return s0 + (s1 - s0) * (a + 2 * b) / (3 * (a + b))


def test_inside_ev(eng):
    x = eng.ext_evs.ext_evs[0]
    assert x.stops[1] == pytest.approx(0.0) and x.stops[2] == pytest.approx(G + 0.26)
    ops = [o for o in eng.cfg.all_openings() if o.name == "OEV1_SHAFT"]
    assert ops[0].slabs == [0, 1]                        # 바닥(피트) · 천장
    e = StationCADEngine(config(finish=True))
    x = e.ext_evs.ext_evs[0]
    from finishes.finish_layout import floor_ffl_at
    assert x.stops[1] == pytest.approx(floor_ffl_at(e.cfg, 1, 50.0, 4.0)) and x.stops[1] > 0.0
    frame = [p for p in x.elements if p.kind == "DOOR_FRAME" and p.code.startswith("LFRAME")]
    assert min(s.s1 - s.s0 for f in frame for s in f.shape.strips) >= 0.25      # 문틀 = RC 벽 두께 + 벽 마감 표면까지


def test_ifc(eng, tmp_path):
    path = eng.generate_ifc(str(tmp_path / "m.ifc"))
    f = ifcopenshell.open(path)
    asm = {a.Name: a for a in f.by_type("IfcElementAssembly")}
    assert asm["RE1"].ObjectType == "ROOF_EXIT" and asm["RE1_ES1"].ObjectType == "ROOF_EXIT_LEG"
    els = {e.Name: e for e in asm["RE1"].IsDecomposedBy[0].RelatedObjects}
    for e in eng.roof_exits.exits[0].elements:
        assert ifc_volume(els[e.name]) == pytest.approx(e.volume, rel=1e-4), e.name
    assert asm["RE1"].ContainedInStructure[0].RelatingStructure.Name == "1F"
    assert len([e for e in f.by_type("IfcTransportElement") if e.Name.startswith("RE1_ES1")]) == 2


def test_drawings(eng):
    from exporter.web_viewer import build_web_data
    doc = eng.build_plan_doc(floors=[1, 2])
    text = " ".join(t.dxf.text for t in doc.modelspace().query("TEXT"))
    assert "GROUND" in text and "RE1 ROOF EXIT" in text and "RE1_ST1" in text and "ES1 ESC" in text
    text = " ".join(t.dxf.text for t in eng.build_plan_doc(floors=[2]).modelspace().query("TEXT"))
    assert "ES1 ESC" in text and "ST1" in text                 # 지상 평면에도 아래쪽 설비
    text = " ".join(t.dxf.text for t in eng.build_profile_doc().modelspace().query("TEXT"))
    assert "RE1 ROOF EXIT" in text
    cut = eng.roof_exits.section_items(40.0)
    mid = [i for i in cut if i.name == "RE1_MID"]
    assert max(z for i in mid for _, z in i.pts) == pytest.approx(7.5)
    data = build_web_data(eng)[0]
    assert any("RE1_MID" in str(e) for e in data["elements"])
    assert {e["name"] for e in data["escs"]} >= {"ES1", "RE1_ES1_ESC1", "RE1_ES1_ESC2"}


def test_all_accessories():
    """화면 기본처럼 난간·제연·점자·옆 벽체·사인·자동 거더를 모두 켜도 중층 때문에 오류가 없고, 중층에는 난간·타는 곳 사인이 없음"""
    from girders.girder_spec import GirderSettings
    from railings.railing_spec import RailingSettings
    from signs.sign_spec import SignSettings
    from smokewalls.smoke_spec import SmokeBarrierSettings
    from stairs.stair_enclosure import EnclosureSettings
    from tactiles.tactile_spec import TactileSettings
    e = StationCADEngine(config(finish=True, railing_settings=RailingSettings(enabled=True), smoke_settings=SmokeBarrierSettings(enabled=True),
                                enclosure_settings=EnclosureSettings(enabled=True), tactile_settings=TactileSettings(enabled=True),
                                sign_settings=SignSettings(enabled=True), girder_settings=GirderSettings(auto=True)))
    assert not e.railings.railings and not e.signs.elements
    assert all(q.level == "1F" for q in e.tactiles.elements)
    assert {r.name for r in e.cfg.rooms if r.auto} >= {"ENC_ST1"} or any("ST1" in r.name for r in e.cfg.rooms if r.auto)
    assert clashes(e, 30000) == set()


BAD = [(dict(exit=dict(outline=[(16.5, -4), (46, -4), (46, 13), (34, 13), (34, 8), (30, 8), (30, 13), (16.5, 13)],
                       legs=[RoofLeg("stair", 24.5, 10.5, 0.0, width=3.0)])), "앞마당이"),
       (dict(exit=dict(outline=[(0, 0), (1, 1)])), "3개 이상"),
       (dict(exit=dict(outline=[(17, -4), (46, 9), (46, -4), (17, 9)])), "겹칩니다"),
       (dict(exit=dict(outline=[(20, -4), (46, -4), (46, 9), (20, 9)], legs=[])), "외곽(RE1) 안에"),
       (dict(exit=dict(outline=[(16, -4), (70, -4), (70, 13), (16, 13)])), "천장 슬래브"),
       (dict(exit=dict(mid_h=1.0)), "트러스 높이"),
       (dict(exit=dict(ground_el=7.4, legs=[])), "0.3m 이상"),
       (dict(exit=dict(parapet=0.2)), "출구 높이"),
       (dict(exit=dict(legs=[RoofLeg("escalator", 30.0, 1.0, 0.0)])), "평면에서 겹칩니다"),
       (dict(exit=dict(legs=[RoofLeg("escalator", 34.0, 2.5, 30.0)])), "모서리"),
       (dict(exit=dict(legs=[RoofLeg("stair", 45.0, 1.0, 0.0)])), "외곽 벽 밖"),
       (dict(exit=dict(supports=[SupportWall(20.0, 1.0, 22.0, 1.0)])), "받침벽 1"),
       (dict(ext_evs=[ExtEvSpec(host="inside", floor=1, u=40.0, t=3.0)]), "OEV1"),
       (dict(ext_evs=[ExtEvSpec(host="inside", floor=2, u=53.0, t=3.0)]), "층이 1 ~ 1"),
       (dict(ext_evs=[ExtEvSpec(host="inside", floor=1, u=14.5, t=1.0)]), "OEV1"),
       (dict(roof_exits=[]), "시작 층|층수")]


@pytest.mark.parametrize("kw,msg", BAD, ids=[m for _, m in BAD])
def test_errors(kw, msg):
    kw = dict(kw)
    if "ext_evs" not in kw:
        kw["ev"] = False
    with pytest.raises(ValueError, match=msg.replace("(", "\\(").replace(")", "\\)")):
        config(**kw).validate()


def test_revalidate_and_remove(eng):
    """두 번 검증해도 같고, 지붕 위 출입구를 빼면 중층이 없어짐"""
    cfg = eng.cfg
    a = [(o.name, o.s_start, o.s_end) for o in cfg.all_openings()]
    cfg.validate()
    assert a == [(o.name, o.s_start, o.s_end) for o in cfg.all_openings()]
    c = config(ev=False)
    c.validate()
    c.roof_exits, c.escalators, c.stairs = [], [], []
    c.validate()
    assert c.station.upper is None and layout_roof_exits(c) == []


# ====================================================================== 화면
@pytest.fixture
def app(tmp_path):
    tk = pytest.importorskip("tkinter")
    from gui.gui_app import StationBIMApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("디스플레이가 없어 GUI 테스트를 건너뜀")
    root.withdraw()
    a = StationBIMApp(root, recent_file=str(tmp_path / "recent.json"), watch=False)
    yield a
    root.destroy()


def test_gui_roof_exit(app, tmp_path):
    """출입구 탭 입력 → RoofExitSpec, 계단·ESC 탭의 '중층', 저장·열기, 지우면 최상층으로"""
    from gui.escalator_draft import EscalatorDraft
    from gui.roofexit_draft import LEG_ST
    from gui.tk_adapter import TkAdapter
    from gui.ustair_draft import UStairDraft
    tab, esc, st, ev = app.entrance_tab, app.escalator_tab, app.stair_tab, app.elevator_tab
    n = esc.floor_count
    st.ustairs.items.append(UStairDraft(lower_floor=1, upper_floor=n))
    tab.roof.add()
    app._on_tab_changed()
    assert esc.floor_choices()[-1].endswith("→ 중층") and st.floor_choices()[-1].endswith("→ 중층")
    assert "중층" not in ev.stop_names() and "중층" not in st._combos[("u", 0, "upper_floor")].cget("values")
    esc.drafts.items.append(EscalatorDraft(lower_floor=n))
    esc.render()
    assert esc._combos[(0, "floor")].get().endswith("→ 중층")
    start = float(app.entries["start_station"].get())
    picks = []

    def pick(req):                                         # 미리보기 선택 흉내 (정거장 s, t)
        picks.append((req.title, req.floor))
        req.on_done([(5.0, -4.0), (30.0, -4.0), (30.0, 6.0), (5.0, 6.0)] if "외곽" in req.title else [(12.5, 1.25), (12.5, 3.0)][:2 if "받침벽" in req.title else 1])
        return True
    app.entries["pick"] = pick
    r = tab.roof
    r.pick_outline(0)
    r.add_row(0, "supports")
    r.pick_support(0, 0)
    r.add_row(0, "legs")
    r.add_row(0, "legs", LEG_ST)
    r.pick_leg(0, 0)
    r._vars[(0, "legs", 0, "angle")].set("30")
    r._vars[(0, "legs", 0, "count")].set("2")
    r._vars[(0, "legs", 1, "width")].set("3.4")
    r._vars[(0, "legs", 1, "forecourt")].set(False)
    r._vars[(0, "mid_h")].set("1.6")
    assert {f for _, f in picks} == {n} and "지상 구간 2" in r._infos[0][0].get()
    cfg = TkAdapter.collect_entries(app.entries, validate=False)
    sp = cfg.roof_exits[0]
    assert [v for p in sp.outline for v in p] == pytest.approx([5.0, -4.0, 30.0, -4.0, 30.0, 6.0, 5.0, 6.0]) and sp.mid_h == 1.6 and sp.ground_el is None
    assert (sp.supports[0].s0, sp.supports[0].t1) == pytest.approx((12.5, 3.0))
    a, b = sp.legs
    assert (a.kind, a.count, a.angle, a.width, a.s, a.t) == ("escalator", 2, 30.0, None, pytest.approx(12.5), pytest.approx(1.25))
    assert (b.kind, b.width, b.forecourt) == ("stair", 3.4, False) and start == cfg.station.start_station
    path = str(tmp_path / "r.ssbim")
    assert app._save_to(path)
    app.apply_state(app._default_state)
    app._mark_saved(path)
    assert not tab.roof.drafts.items and not esc.floor_choices()[-1].endswith("중층")
    assert app.on_open(path)
    assert TkAdapter.collect_entries(app.entries, validate=False).roof_exits == cfg.roof_exits
    assert esc.drafts.items[0].lower_floor == n and st.ustairs.items[0].upper_floor == n
    r._vars[(0, "legs", 0, "count")].set("x")
    with pytest.raises(ValueError, match="지상 구간 1: 대수"):
        TkAdapter.collect_entries(app.entries, validate=False)
    tab.roof.remove(0)
    app._on_tab_changed()
    assert esc.drafts.items[0].lower_floor == n - 1
    app.root.update_idletasks()


def test_gui_inside_ev(app):
    """엘리베이터 탭 '정거장 안': 층·STA·t·지하 문 → ExtEvSpec(host inside)"""
    from gui import ext_ev_draft as X
    from gui.tk_adapter import TkAdapter
    tab = app.elevator_tab
    tab.add_ext_ev()
    tab.set_host(0, X.HOST_INSIDE)
    assert ("ext", 0, "floor") in tab._combos and ("ext", 0, "low_face") in tab._combos
    app.entries["pick"] = lambda req: bool(req.on_done([(20.0, 3.5)])) or True
    tab.pick_ext(0)
    tab.ext.items[0].low_face = "-u"
    tab.ext.items[0].floor = 2
    sp = TkAdapter.collect_entries(app.entries, validate=False).ext_evs[0]
    assert (sp.host, sp.floor, sp.u, sp.t, sp.low_face) == ("inside", 2, pytest.approx(20.0), pytest.approx(3.5), "-u")
    assert "정거장 안" in X.preview(tab.ext.items[0], 0.0)


def test_gui_mid_slab_survives_one_floor_station(app):
    """1개 층 정거장을 보다가 여러 층 정거장으로 바꿔도(다시 열어도) 중간층 슬래브 두께가 남음"""
    many = app.collect_state()
    many.fields.update(floors="2", mid_t="0.65")
    one = app.collect_state()
    one.fields.update(floors="1", mid_t="0.5")
    app.apply_state(one)
    app.apply_state(many)
    assert app.entries["floors"].get() == "2" and app.entries["mid_t"].get() == "0.65"
