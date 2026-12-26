"""원형 수직구 2단계 (1): 층마다 엇갈리는 에스컬레이터의 매단 피트 박스 + 보강 거더 (직접 입력 + 오프닝 둘레 자동).

검증: 피트 박스·거더 체적 = 공식 = 3D 메쉬 = IFC, 무작위 점으로 피트 박스·거더·트러스·슬래브 서로 겹침 없음, 자동 거더 자리
(오프닝 가장자리 바깥, 벽 쪽·다른 오프닝 위 제외), 자동 거더 깊이만큼 오프닝이 길어짐(입구 쪽 거더 아래 머리 높이), 제연경계벽이
거더 하면에 매달림, 거더가 천장보다 깊으면 천장판에서 빠짐, 오류.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import math

import ifcopenshell
import numpy as np
import pytest

from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from escalators.escalator_spec import EscalatorSpec
from elevators.elevator_spec import ElevatorSpec
from girders.girder_spec import GirderSettings, GirderSpec
from helper import prism_member as PM
from helper.strip_member import part_faces
from test_escalators import ifc_world_volume
from test_incline import _convex, _overlaps
from test_shaft import shaft_cfg


def zigzag(cfg, floors=range(2, 6), **kw):
    """층마다 좌우로 엇갈려 오르는 에스컬레이터 (홀수 층 +s, 짝수 층 −s) — 트러스 1.15 > 중간 슬래브 0.6 → 매단 피트"""
    cfg.escalators = [EscalatorSpec(lower_floor=f, s_wp=(4.6 if f % 2 else 25.4), direction=(1 if f % 2 else -1),
                                    t_center=(3.5 if f % 2 else -3.5), **kw) for f in floors]
    return cfg


def _members(cfg, e):
    out = []
    for esc in e.escalators.all_escalators():
        for p in esc.parts:
            if p.kind.value == "TRUSS":
                out += [(p.name, _convex(q)) for q in part_faces(cfg, p)]
        out += [(x.name, _convex(PM.mesh_faces(cfg, x.piece))) for x in esc.pit_box]
    out += [(g.name, _convex(PM.mesh_faces(cfg, g.piece))) for g in e.girders.girders]
    for pk in e.slabs.slab_packages:
        out += [(s.name, _convex(f)) for s in pk.slabs for m in s.members for f in _chunks_of(cfg, m)]
    return out


def _ifc_volumes(path, cls):
    f = ifcopenshell.open(path)
    return {el.Name: ifc_world_volume(el) for el in f.by_type(cls)}


def test_zigzag_pit_boxes_and_auto_girders(tmp_path):
    cfg = zigzag(shaft_cfg())
    cfg.girder_settings = GirderSettings(auto=True, width=0.6, depth=0.7)
    cfg.girders = [GirderSpec(slab=3, s0=6.0, t0=-9.0, s1=24.0, t1=-9.0, width=0.6, depth=0.8, name="GM")]
    e = StationCADEngine(cfg)
    st = cfg.station
    escs = e.escalators.all_escalators()
    assert [len(x.pit_box) for x in escs] == [5] * 4
    for esc, lay in zip(escs, cfg.escalator_layouts()):
        k = lay.lower_floor
        assert lay.pit_floor == k - 1 and esc.pit_box[0].level == st.level_name(k - 1)
        S0, S1, T0, T1 = lay.pit_box[0][1:5]
        op = lay.pit_opening
        w, f = lay.spec.pit_wall_t, lay.spec.pit_floor_t
        assert (S0, S1, T0, T1) == pytest.approx((op.s_start - w, op.s_end + w, op.t_lo - w, op.t_hi + w))
        zf = st.floor_level(k) - lay.spec.truss_depth
        soffit = st.floor_level(k) - st.mid_t
        L, W, H = op.s_end - op.s_start, op.t_hi - op.t_lo, soffit - zf
        vol = (L + 2 * w) * (W + 2 * w) * f + 2 * (L + 2 * w) * w * H + 2 * W * w * H     # 바닥 + 벽 (공식)
        assert sum(x.volume for x in esc.pit_box) == pytest.approx(vol, rel=1e-9)
        for x in esc.pit_box:
            assert PM.mesh_volume(PM.mesh_faces(cfg, x.piece)) == pytest.approx(x.volume, rel=1e-9)
    # 자동 거더: 오프닝마다 네 가장자리 바깥 (원 안이면) — s 방향 보가 모서리, t 방향 보는 사이
    gs = {g.name: g for g in e.girders.girders}
    for lay in cfg.escalator_layouts():
        op = lay.opening
        for code in ("N", "P", "S0", "S1"):
            g = gs[f"G_{op.name}_{code}"]
            assert g.level == st.level_name(op.slabs[0])
            if code in ("N", "P"):
                length, wid = op.s_end - op.s_start + 1.2, 0.6
            else:
                length, wid = op.t_hi - op.t_lo, 0.6
            assert g.volume == pytest.approx(length * wid * 0.7, rel=1e-9)
            assert PM.mesh_volume(PM.mesh_faces(cfg, g.piece)) == pytest.approx(g.volume, rel=1e-9)
    assert gs["GM"].volume == pytest.approx(18.0 * 0.6 * 0.8)
    # IFC: IfcBeam 체적, 피트 박스 IfcSlab/IfcWall 체적
    path = str(tmp_path / "g.ifc")
    e.generate_ifc(path)
    beams = _ifc_volumes(path, "IfcBeam")
    assert set(beams) == set(gs)
    for n, v in beams.items():
        assert v == pytest.approx(gs[n].volume, rel=1e-6), n
    walls = _ifc_volumes(path, "IfcWall")
    slabs = _ifc_volumes(path, "IfcSlab")
    for esc in escs:
        for x in esc.pit_box:
            v = slabs[x.name] if x.code == "FLOOR" else walls[x.name]
            assert v == pytest.approx(x.volume, rel=1e-6), x.name
    # 무작위 점: 트러스·피트 박스·거더·슬래브 서로 겹침 없음
    members = _members(cfg, e)
    rng = np.random.default_rng(5)
    n = 120000
    cx, cy = cfg.to_world(15.0, 0.0)
    P = np.column_stack([rng.uniform(cx - 15, cx + 15, n), rng.uniform(cy - 15, cy + 15, n), rng.uniform(80.0, 112.0, n)])
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any("_PIT_" in h for h in hit) and any(h.startswith("G_") for h in hit)


def test_auto_girder_lengthens_opening_for_headroom():
    """입구 쪽 가장자리 거더 아래에서도 머리 높이: 자동 거더를 켜면 오프닝이 길어지고, 입구 쪽 거더 하면 − 코 선 ≥ 머리 높이"""
    a = zigzag(shaft_cfg(), floors=[2])
    a.validate()
    op0 = a.escalator_layouts()[0].opening
    b = zigzag(shaft_cfg(), floors=[2])
    b.girder_settings = GirderSettings(auto=True, depth=0.7)
    b.validate()
    lay = b.escalator_layouts()[0]
    op1 = lay.opening
    d = lay.spec.direction                                              # 짝수 층 −s 로 오름 → 입구 쪽 = s 큰 쪽
    assert op1.s_end - op1.s_start > op0.s_end - op0.s_start + 0.1
    entry1, entry0 = (op1.s_start, op0.s_start) if d > 0 else (op1.s_end, op0.s_end)
    assert entry1 != pytest.approx(entry0)
    assert (op1.s_end if d > 0 else op1.s_start) == pytest.approx(op0.s_end if d > 0 else op0.s_start)
    from girders.girder_layout import layout_girders
    g = next(x for x in layout_girders(b) if x.name.endswith("_S0" if d > 0 else "_S1"))
    st = b.station
    nose_at = lay.nose((entry1 - lay.spec.s_wp) * d)                   # 입구 가장자리 거더 하면 ~ 스텝 코 선
    assert b.lv(entry1) - st.offset + g.z0 - nose_at >= lay.spec.headroom - 1e-6


def test_girder_errors():
    def bad(msg, **kw):
        cfg = zigzag(shaft_cfg(), floors=[2])
        cfg.girders = [GirderSpec(**kw)]
        with pytest.raises(ValueError, match=msg):
            cfg.validate()
    bad("s 방향", slab=3, s0=5.0, t0=-8.0, s1=20.0, t1=-6.0)               # 사선
    bad("범위", slab=0, s0=5.0, t0=-8.0, s1=20.0, t1=-8.0)                  # 바닥 슬래브 아래
    bad("내공을 벗어납니다", slab=3, s0=1.0, t0=-14.0, s1=29.0, t1=-14.0)   # 원 밖
    bad("오프닝", slab=2, s0=12.0, t0=-3.5, s1=20.0, t1=-3.5)               # ES1 위층 오프닝 아래
    bad("2.1m", slab=3, s0=8.0, t0=-8.0, s1=20.0, t1=-8.0, depth=4.5)      # 너무 깊음
    bad("0 보다", slab=3, s0=8.0, t0=-8.0, s1=20.0, t1=-8.0, width=0.0)
    bad("매단 피트", slab=1, s0=26.0, t0=3.5, s1=26.0, t1=-3.5, depth=0.3)  # ES1 피트 박스 자리 (B6F 천장)
    cfg = zigzag(shaft_cfg(), floors=[2])
    cfg.girders = [GirderSpec(slab=3, s0=5.0, t0=-8.0, s1=20.0, t1=-8.0), GirderSpec(slab=3, s0=5.0, t0=8.0, s1=20.0, t1=8.0)]
    cfg.girders[1].name = "G1"
    with pytest.raises(ValueError, match="중복"):
        cfg.validate()


def test_pit_box_errors():
    cfg = zigzag(shaft_cfg(), floors=[2], pit_floor_t=6.5)                  # 박스가 B6F 바닥까지 내려옴
    with pytest.raises(ValueError, match="매단 피트 박스 아래"):
        cfg.validate()
    cfg = zigzag(shaft_cfg(), floors=[2], pit_wall_t=0.0)
    with pytest.raises(ValueError, match="피트 벽 두께"):
        cfg.validate()
    cfg = zigzag(shaft_cfg(), floors=[1, 2])                                # ES1(B6F→B5F) 이 ES2 피트 박스 아래로 오름
    cfg.escalators[0].s_wp, cfg.escalators[0].direction, cfg.escalators[0].t_center = 4.6, 1, 3.5
    cfg.escalators[1].t_center = 3.5
    with pytest.raises(ValueError):
        cfg.validate()


def test_smoke_barrier_hangs_from_girder_and_ceiling_skips_deep_girder():
    """일반 개착 정거장: 제연경계벽이 입구 쪽 자동 거더 하면에 매달림, 천장 속보다 깊은 거더 자리는 천장판에서 빠짐"""
    from finishes.finish_spec import FinishSettings
    from smokewalls.smoke_layout import layout_smoke_barriers
    from smokewalls.smoke_spec import SmokeBarrierSettings
    from test_escalators import cfg_with, esc
    cfg = cfg_with(esc(2, s=120.0, d=-1, name="B"))
    cfg.smoke_settings = SmokeBarrierSettings(enabled=True)
    cfg.girder_settings = GirderSettings(auto=True, depth=0.5)
    cfg.validate()
    from girders.girder_layout import layout_girders
    gird = {g.name: g for g in layout_girders(cfg)}
    (sb,) = layout_smoke_barriers(cfg)
    hits = [g for g in gird.values() if g.slab == 2 and g.rect[0] < sb.parts["FRAME"][0][1] and sb.parts["FRAME"][0][0] < g.rect[1]
            and g.rect[2] < sb.parts["FRAME"][0][3] and sb.parts["FRAME"][0][2] < g.rect[3]]
    assert hits and sb.top == pytest.approx(min(g.z0 for g in hits))
    # 천장: 마감을 켜고 깊은 직접 거더 (천장 속 아래로) → 그 평면만큼 천장판 넓이가 줄어듦
    def ceiling_area(girders):
        c = cfg_with()
        c.finish_settings = FinishSettings(enabled=True)
        c.girders = girders
        e = StationCADEngine(c)
        return sum(p.shape.length * p.shape.width for r in e.finishes.rooms if r.floor == 1 and r.element("CEILING")
                   for p in r.element("CEILING").pieces)
    a0 = ceiling_area([])
    a1 = ceiling_area([GirderSpec(slab=1, s0=60.0, t0=-8.0, s1=70.0, t1=-8.0, width=0.6, depth=1.5)])
    assert a0 - a1 == pytest.approx(10.0 * 0.6, rel=1e-6)
    a2 = ceiling_area([GirderSpec(slab=1, s0=60.0, t0=-8.0, s1=70.0, t1=-8.0, width=0.6, depth=0.05)])   # 천장 속에 숨음
    assert a2 == pytest.approx(a0)


def test_girder_drawings():
    cfg = zigzag(shaft_cfg(), floors=[2])
    cfg.girders = [GirderSpec(slab=3, s0=6.0, t0=0.0, s1=24.0, t1=0.0, name="GM")]
    e = StationCADEngine(cfg)
    assert any(it.name == "GM" for it in e.girders.section_items(15.0))
    assert any(it.name == "GM" for it in e.girders.profile_items(0.0))
    assert any(it.name == "GM" for it in e.girders.plan_items(2.0, 3))
    assert any(it.name.endswith("_PIT_FLOOR") for it in e.escalators.plan_items(2.0, 1))
    assert any("_PIT_" in it.name for it in e.escalators.section_items(cfg.escalator_layouts()[0].pit_opening.s_start + 0.5))
    doc = e.build_3d_doc() if hasattr(e, "build_3d_doc") else None
    if doc is not None:
        layers = {x.dxf.layer for x in doc.modelspace()}
        assert "STRUCT_GIRDER" in layers


# ====================================================================== 2단계-2: U자 꺾임 계단 (특별피난계단)
from stairs.ustair_spec import UStairSpec                                     # noqa: E402
from stairs.stair_spec import StairSpec                                       # noqa: E402


def ucfg(**kw):
    cfg = shaft_cfg()
    args = dict(lower_floor=1, upper_floor=5, s_start=9.0, direction=1, t_center=-8.0, turn=1)
    args.update(kw)
    cfg.ustairs = [UStairSpec(**args)]
    return cfg


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, -1)])
def test_ustair_floors_geometry_volumes_ifc(tmp_path, d, turn):
    """층마다 A 런 → 반층 계단참 → B 런, 위층 도착 = 첫 챌판 선, 계단실 전체 오프닝, 위층 첫 런은 매달림.
    체적 띠 공식 = 메쉬 = IFC, 슬래브 체적 감소 = 계단실 넓이 × 중간 슬래브 두께, 무작위 점으로 계단·슬래브 겹침 없음"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ucfg(s_start=s0, direction=d, turn=turn)
    e = StationCADEngine(cfg)
    st = cfg.station
    lays = cfg.ustair_layouts()
    sp = cfg.ustairs[0]
    assert [x.name for x in lays] == [f"US1_{st.level_name(k)}" for k in range(1, 5)]
    ta, tb = sp.lane_t("A"), sp.lane_t("B")
    assert (tb - ta) * d * turn > 0                                     # 둘째 런 = 첫 런 왼쪽(turn +1) — 진행방향 기준
    lv = cfg.lv(s0) - st.offset
    for lay in lays:
        k = lay.lower_floor
        fa, land, fb = lay.parts
        na, nb = lay.flight_risers
        r, g = lay.riser, sp.tread
        assert na + nb == lay.n_risers and na - nb in (0, 1) and r <= sp.riser_max + 1e-12
        assert r * lay.n_risers == pytest.approx(st.floor_heights[k - 1])
        e0 = lv + st.floor_level(k)
        assert land.strips[0].zt == pytest.approx(e0 + na * r)
        band = sp.waist_t * math.hypot(1.0, r / g)
        assert land.strips[0].zb0 == pytest.approx(e0 + na * r - band)
        assert land.t_range == pytest.approx((sp.t_lo, sp.t_hi))
        assert fa.t_range == pytest.approx((ta - sp.width / 2, ta + sp.width / 2))
        top = max(fb.strips, key=lambda x: x.zt)                        # B 런 위층 도착 디딤판 끝 = 첫 챌판 선
        assert top.zt == pytest.approx(lv + st.floor_level(k + 1))
        assert (top.s0 if d > 0 else top.s1) == pytest.approx(s0)
        first = min(fa.strips, key=lambda x: x.zt)                       # A 런 첫 띠
        edge = first.zb0 if d > 0 else first.zb1
        if k == 1:
            assert edge == pytest.approx(e0)                            # 최하층: 바닥 위에서 잘림
        else:
            assert edge == pytest.approx(e0 - band)                     # 위층: 매달림 (그 아래 계단실 오프닝)
        op = lay.opening
        assert op.slabs == [k] and (op.s_start, op.s_end) == pytest.approx(lay.s_range)
        assert lay.s_range[1] - lay.s_range[0] == pytest.approx(na * g + sp.landing_len)
    stairs = {s.name: s for s in e.stairs.all_stairs()}
    for lay in lays:
        s = stairs[lay.name]
        assert s.family_name == "콘크리트-U자계단" and len(s.parts) == 3
        for p in s.parts:
            mesh = PM.mesh_volume([f for q in part_faces(cfg, p) for f in q])
            assert mesh == pytest.approx(p.shape.volume, rel=1e-9)
    path = str(tmp_path / "u.ifc")
    e.generate_ifc(path)
    f = ifcopenshell.open(path)
    us = [x for x in f.by_type("IfcStair") if x.PredefinedType == "HALF_TURN_STAIR"]
    assert len(us) == 4
    vols = {x.Name: ifc_world_volume(x) for t in ("IfcStairFlight", "IfcSlab") for x in f.by_type(t)}
    for s in stairs.values():
        for p in s.parts:
            assert vols[p.name] == pytest.approx(p.shape.volume, rel=1e-6), p.name
    # 슬래브 체적 감소 = Σ 계단실 넓이 × 중간 슬래브 두께
    base = StationCADEngine(shaft_cfg())

    def slab_vol(eng):
        return sum(s.net_volume for pk in eng.slabs.slab_packages for s in pk.slabs)
    holes = sum((x.s_range[1] - x.s_range[0]) * sp.well_width * st.mid_t for x in lays)
    assert slab_vol(base) - slab_vol(e) == pytest.approx(holes, rel=1e-9)
    # 무작위 점: U자 계단 띠(층마다)·슬래브 서로 겹침 없음
    members = [(p.name, _convex(q)) for s in stairs.values() for p in s.parts for q in part_faces(cfg, p)]
    members += [(sl.name, _convex(fc)) for pk in e.slabs.slab_packages for sl in pk.slabs for m in sl.members
                for fc in _chunks_of(cfg, m)]
    rng = np.random.default_rng(7)
    n = 150000
    lo = np.array(cfg.to_world(min(lay.s_range[0] for lay in lays), sp.t_lo))
    hi = np.array(cfg.to_world(max(lay.s_range[1] for lay in lays), sp.t_hi))
    a, b = np.minimum(lo, hi) - 0.5, np.maximum(lo, hi) + 0.5
    P = np.column_stack([rng.uniform(a[0], b[0], n), rng.uniform(a[1], b[1], n), rng.uniform(74.0, 106.0, n)])
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any("_FLIGHT2" in h for h in hit) and any("_LANDING1" in h for h in hit)


def test_ustair_plan_section_profile():
    cfg = ucfg()
    e = StationCADEngine(cfg)
    sp = cfg.ustairs[0]
    plan = [it for it in e.stairs.plan_items(2.0, 2) if it.name.startswith("US1_B5F_")]
    lanes = {round((it.pts[0][1] + it.pts[2][1]) / 2, 6) for it in plan if "FLIGHT" in it.name} if plan and plan[0].pts else None
    assert plan
    if lanes:
        assert lanes == {round(sp.lane_t("A"), 6), round(sp.lane_t("B"), 6)}
    assert any(it.name.startswith("US1_") for it in e.stairs.section_items(12.0))
    assert any(it.layer == "PROF_CONCRETE" for it in e.stairs.profile_items(sp.lane_t("A")) if it.name.startswith("US1_"))


def test_ustair_errors():
    def bad(msg, **kw):
        cfg = ucfg(**kw)
        with pytest.raises(ValueError, match=msg):
            cfg.validate()
    bad("범위", lower_floor=3, upper_floor=3)
    bad("범위", upper_floor=7)
    bad("내공", t_center=-12.5)                                         # 원 밖
    bad("계단참 길이", landing_len=1.0)
    bad("머리 높이", headroom=6.5)
    bad("둘째 런", turn=0)
    cfg = ucfg(lower_floor=3)
    cfg.stairs = [StairSpec(lower_floor=3, s_start=10.0, t_center=-8.0, width=2.0)]
    with pytest.raises(ValueError, match="서로 겹칩니다"):
        cfg.validate()
    cfg = ucfg(upper_floor=2)                                           # B6F 만 — B5F 계단이 계단실 오프닝 위
    cfg.stairs = [StairSpec(lower_floor=2, s_start=10.0, t_center=-8.0, width=2.0)]
    with pytest.raises(ValueError, match="계단실 오프닝 위"):
        cfg.validate()
    cfg = ucfg()
    cfg.ustairs.append(UStairSpec(lower_floor=2, upper_floor=4, s_start=9.0, t_center=-7.0, name="X"))
    with pytest.raises(ValueError, match="겹칩니다"):
        cfg.validate()


# ====================================================================== 2단계-3: 엘리베이터 6대 (RC 승강로)
def ev6_cfg():
    """+t 쪽 3대(문 −t) · −t 쪽 3대(문 +t), 최하층 ~ 최상층 모두 정지 — 지그재그 ESC·U자 계단과 함께"""
    cfg = zigzag(shaft_cfg())
    cfg.ustairs = [UStairSpec(lower_floor=1, upper_floor=5, s_start=9.0, direction=1, t_center=-8.0, turn=1)]
    cfg.elevators = ([ElevatorSpec(lower_floor=1, upper_floor=6, s_center=s, t_center=10.0, door_side="-t", shaft="rc")
                      for s in (10.5, 13.5, 16.5)]
                     + [ElevatorSpec(lower_floor=1, upper_floor=6, s_center=s, t_center=-12.0, door_side="+t", shaft="rc")
                        for s in (12.0, 15.0, 18.0)])
    return cfg


def test_shaft_six_elevators_volumes_ifc_no_overlap(tmp_path):
    """6대 모두 최하층 ~ 최상층 정지, 승강로 오프닝 = 바닥(내린 피트)·중간 슬래브 전부, 슬래브 체적 감소 = 6 × 외곽 넓이 × 두께 합,
    부재 체적 = 메쉬 = IFC, 무작위 점으로 승강로·카·라이닝·박스 벽·슬래브·트러스·피트 박스·거더 서로 겹침 없음"""
    from elevators.elevator_engine import ev_part_faces
    cfg = ev6_cfg()
    e = StationCADEngine(cfg)
    st = cfg.station
    lays = cfg.elevator_layouts()
    assert [x.name for x in lays] == [f"EV{k}" for k in range(1, 7)]
    fl = cfg.lv(15.0) - st.offset
    for lay in lays:
        assert lay.opening.slabs == list(range(0, st.floors))
        assert sorted(lay.stops) == list(range(1, 7))
        for n, z in lay.stops.items():
            assert z == pytest.approx(fl + st.floor_level(n))
    base = StationCADEngine(zigzag(shaft_cfg()))

    def slab_vol(eng):
        return sum(s.net_volume for pk in eng.slabs.slab_packages for s in pk.slabs)
    us = sum((x.s_range[1] - x.s_range[0]) * cfg.ustairs[0].well_width * st.mid_t for x in cfg.ustair_layouts())
    holes = 6 * 3.0 * 3.0 * (st.floor_t + (st.floors - 1) * st.mid_t)
    assert slab_vol(base) - slab_vol(e) == pytest.approx(holes + us, rel=1e-9)
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "ev.ifc"))
    by_name = {x.Name: x for x in f.by_type("IfcElement")}
    evs = e.elevators.all_elevators()
    assert len(evs) == 6
    for ev in evs[:2]:
        for el in ev.elements:
            mesh = sum(PM.mesh_volume(q) for p in el.parts for q in part_faces(cfg, p))
            assert mesh == pytest.approx(el.volume, rel=1e-7), el.name
            assert ifc_world_volume(by_name[el.name]) == pytest.approx(el.volume, rel=1e-6), el.name
    members = _members(cfg, e)
    for x in e.shaft.elements:
        members += [(f"{x.name}{k}", _convex(p.world_faces(cfg))) for k, p in enumerate(x.pieces)]
    for ev in evs:
        members += [(el.name, _convex(ev_part_faces(cfg, p))) for el, p in e.elevators.members(ev)]
    pts = np.vstack([np.vstack([m[1][2], m[1][3]]) for m in members])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    P = lo + np.random.default_rng(11).random((200000, 3)) * (hi - lo)
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any(h.startswith("EV6_") for h in hit) and any(h.startswith("SHAFT_LINING") for h in hit)


def test_shaft_elevator_errors():
    def bad(msg, k=0, **kw):
        cfg = ev6_cfg()
        for a, v in kw.items():
            setattr(cfg.elevators[k], a, v)
        with pytest.raises(ValueError, match=msg):
            cfg.validate()
    bad("EV1_SHAFT.*B6F 내공", t_center=13.0)                                           # 원 밖 (모서리)
    bad("EV1_SHAFT 와 EV2_SHAFT", s_center=12.0)                                  # EV1 ↔ EV2
    bad("US1_B6F 와 EV4_SHAFT", k=3, t_center=-8.0)                           # U자 계단 계단실 위
    bad("ES2 와 EV1_SHAFT", t_center=3.5, s_center=15.0)              # 지그재그 ESC


# ====================================================================== 3단계: 라이닝 벽 마감 (원형 층)
def _ring_area(cfg, d0, d1):
    from helper.box_piece import polygon_area
    from shafts import shaft_layout as SL
    return polygon_area(SL._offset_vertices(cfg, d0)) - polygon_area(SL._offset_vertices(cfg, d1))


def test_lining_wall_finish_ring_panels_formula_mesh_ifc(tmp_path):
    """원형 층 라이닝 안쪽 면: 다각형 변마다 곧은 패널(이격 = face − wall_t, 꼭짓점 연귀) + 걸레받이 — 체적 = (띄운 다각형 넓이 차) × 높이
    = 메쉬 = IFC, 천장판은 패널 표면까지 (천장 넓이 = 표면 다각형 넓이), 박스 층(전환 높이 위)은 예전 측벽 띠"""
    import dataclasses as dc
    from finishes.finish_spec import FinishSettings
    from shafts import shaft_layout as SL
    from helper.box_piece import polygon_area
    cfg = shaft_cfg()
    fs = FinishSettings(enabled=True)
    fs.table = {k: (dc.replace(v, skirt_h=0.2) if v.wall_t > 0 else v) for k, v in fs.table.items()}
    cfg.finish_settings = fs
    e = StationCADEngine(cfg)
    assert cfg.finish_settings.enabled                                   # 수직구도 마감을 켤 수 있음
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "f.ifc"))
    cov = {x.Name: x for x in f.by_type("IfcCovering")}
    rooms = {r.floor: r for r in e.finishes.rooms}
    assert sorted(rooms) == list(range(1, 7))
    for n in range(1, 6):
        r = rooms[n]
        ft = r.finish
        assert SL.circular_floor(cfg, n) and ft.has_skirt
        panel = _ring_area(cfg, ft.face - ft.wall_t, ft.face) * (r.ceiling_rel - r.ffl_rel - ft.skirt_h)
        b, fr = ft.skirt_span(ft.face)
        skirt = _ring_area(cfg, b, fr) * ft.skirt_h
        for code, want in (("WALL", panel), ("SKIRT", skirt)):
            el = r.element(code)
            assert el.volume == pytest.approx(want, rel=1e-9), (n, code)
            mesh = sum(PM.mesh_volume(PM.mesh_faces(cfg, p)) for p in el.pieces)
            assert mesh == pytest.approx(want, rel=1e-7)
            assert ifc_world_volume(cov[el.name]) == pytest.approx(want, rel=1e-6)
        ceil = r.element("CEILING")
        area = sum(PM.mesh_volume(PM.mesh_faces(cfg, p)) for p in ceil.pieces) / ft.board_t
        assert area == pytest.approx(polygon_area(SL._offset_vertices(cfg, ft.face)), rel=1e-6)
    top = rooms[6]                                                       # 박스 층: 네 측벽 + 단부벽 마감
    assert not SL.circular_floor(cfg, 6) and top.element("WALL").volume > 0


@pytest.mark.parametrize("off", [60.0, 75.0])
def test_lining_finish_passage_hole_no_overlap(off):
    """연결통로가 붙은 변은 현 비율 조각마다 통로 높이만큼 패널을 비움 — 무작위 점으로 마감·라이닝·통로·슬래브 겹침 없음,
    벽 마감 체적 감소 = 구멍 조각 넓이 × 구멍 높이"""
    from test_shaft import _members as shaft_members, scene
    from shafts import shaft_layout as SL
    from tunnels.section_geom import area as poly_area
    B, A = scene(off=off)
    A.finish_settings.enabled = True
    B.validate()
    e = StationCADEngine(B)
    ent, members = shaft_members(B, A, e)
    ae = e.linked.stations[0].engine
    r1 = next(r for r in ae.finishes.rooms if r.floor == 1)
    ft = r1.finish
    fin = [(f"{el.name}{k}", _convex(PM.mesh_faces(A, p))) for r in ae.finishes.rooms for el in r.elements if el.code != "FRAME"
           for k, p in enumerate(el.pieces)]
    rng = np.random.default_rng(5)
    n = 300000
    cx, cy = A.to_world(15.0, 0.0)
    P = np.column_stack([rng.uniform(cx - 16, cx + 16, n), rng.uniform(cy - 16, cy + 16, n), rng.uniform(73.0, 90.0, n)])
    owner, bad = _overlaps(members + fin, P)
    assert not bad, bad[:5]
    hit = {(members + fin)[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any("_WALL" in h and h.startswith("FIN_") for h in hit)
    full = _ring_area(A, ft.face - ft.wall_t, ft.face) * (r1.ceiling_rel - r1.ffl_rel)
    z0, z1 = r1.ffl_rel, r1.ceiling_rel
    lost = 0.0
    for poly, holes in SL.ring_bands(A, ft.face - ft.wall_t, ft.face):
        h = sum(max(0.0, min(b, z1) - max(a, z0)) for a, b in holes)
        lost += poly_area(poly) * h
    assert lost > 0
    assert r1.element("WALL").volume == pytest.approx(full - lost, rel=1e-9)


# ====================================================================== 3단계: U자 계단 마감 (계단석 분리 구조)
@pytest.mark.parametrize("method,d,turn", [("plate", 1, 1), ("solid", -1, -1), ("concrete", 1, -1)])
def test_ustair_finish_levels_stack_volumes(tmp_path, method, d, turn):
    """마감을 켜면 디딤판 = 아래층 ~ 위층 바닥 마감면을 같은 단높이로, 구조 = 매끈한 경사 슬래브 + 계단석·채움·논슬립, 계단참 = 계단실
    폭 전체 판석, 두 줄 사이 틈 쪽 옆면 마감. 무작위 (s, t) 에서 연직으로 겹침·빈틈 없고 맨 위 = 디딤판 높이, 체적 띠 = 메쉬 = IFC"""
    import random
    cfg = ucfg(s_start=9.0 if d > 0 else 21.0, direction=d, turn=turn)
    cfg.finish_settings.enabled = True
    cfg.finish_settings.stair.method = method
    cfg.validate()
    st = cfg.station
    sp = cfg.ustairs[0]
    g = sp.tread
    lv = cfg.lv(sp.s_start) - st.offset
    ta, tb = sp.lane_t("A"), sp.lane_t("B")
    gap_side_b = 1 if tb < sp.t_center else 0
    rnd = random.Random(3)
    for lay in cfg.ustair_layouts():
        k = lay.lower_floor
        e0 = lv + lay.finish_base
        assert lay.finish_base == pytest.approx(st.floor_level(k) + 0.1)                # 대합실·승강장층 바닥 마감 0.1
        assert e0 + lay.n_risers * lay.riser == pytest.approx(lv + st.floor_level(k + 1) + 0.1)
        na, nb = lay.flight_risers
        r = lay.riser
        e_land = e0 + na * r
        sides = [f for f in lay.finish if f.code == "SIDE"]
        gap_edge = tb + sp.width / 2 if gap_side_b else tb - sp.width / 2         # B 줄 틈 쪽 변
        assert any(abs(f.t_range[gap_side_b] - gap_edge) < 1e-9 for f in sides)
        boxes = [(x, *p.t_range) for p in lay.parts for x in p.strips] + [(x, *f.t_range) for f in lay.finish for x in f.strips]
        s0 = sp.s_start
        sb0 = s0 + d * nb * g

        def expect(s, t):
            ua, ub = (s - s0) * d, (sb0 - s) * d
            if abs(t - ta) < sp.width / 2 and 0 <= ua < na * g:
                return e0 + min(int(ua // g) + 1, na) * r
            if abs(t - tb) < sp.width / 2 and 0 <= ub < nb * g:
                return e_land + min(int(ub // g) + 1, nb) * r
            if na * g <= ua < na * g + sp.landing_len or (abs(t - tb) < sp.width / 2 and ub < 0 and ua < na * g):
                return e_land
            return None
        n_hit = 0
        for _ in range(2500):
            s = rnd.uniform(*lay.s_range)
            t = rnd.uniform(sp.t_lo, sp.t_hi)
            z = expect(s, t)
            if z is None:
                continue
            hits = [b for b in boxes if b[0].s0 <= s < b[0].s1 and b[1] <= t < b[2] and b[0].zt_at(s) - b[0].zb_at(s) > 1e-12]
            assert hits, (s, t)
            tops = [b[0].zt_at(s) for b in hits]
            assert max(tops) == pytest.approx(z, abs=1e-9), (lay.name, s, t)
            tot = sum(b[0].zt_at(s) - b[0].zb_at(s) for b in hits)
            assert tot == pytest.approx(max(tops) - min(b[0].zb_at(s) for b in hits), abs=1e-9)
            n_hit += 1
        assert n_hit > 1000
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "uf.ifc"))
    cov = {c.Name: c for c in f.by_type("IfcCovering")}
    us = [s for s in e.stairs.all_stairs() if s.family_name == "콘크리트-U자계단"]
    if method != "concrete":                                             # 디딤판 텍스처 틀: v = 앞 코 → 안쪽 (B 줄은 반대 방향)
        seen = set()
        for fe in us[0].finishes:
            if fe.code not in ("TREAD", "STONE"):
                continue
            for _, (o, u, v, w, dep) in fe.face_frames.items():
                lane = "A" if abs((fe.t_range[0] + fe.t_range[1]) / 2 - ta) < sp.width / 2 else "B"
                assert v[0] * d * (1 if lane == "A" else -1) > 0.99           # 수직구 선형 방위 0 = 세계 +x
                seen.add(lane)
        assert seen == {"A", "B"}
    for s in us[:2]:
        assert s.finishes
        for fe in s.finishes:
            mesh = PM.mesh_volume([q for p in part_faces(cfg, fe) for q in p])
            assert mesh == pytest.approx(fe.volume, rel=1e-7, abs=1e-9), fe.name
            assert ifc_world_volume(cov[fe.name]) == pytest.approx(fe.volume, rel=1e-6, abs=1e-8), fe.name


def test_ustair_finish_no_overlap_with_slabs_and_floor_finish():
    """무작위 점: U자 계단 구조·마감, 슬래브, 바닥·벽 마감 서로 겹침 없음 (층 도착부 맞닿음)"""
    cfg = ucfg()
    cfg.finish_settings.enabled = True
    e = StationCADEngine(cfg)
    sp = cfg.ustairs[0]
    us = [s for s in e.stairs.all_stairs() if s.family_name == "콘크리트-U자계단"]
    members = [(p.name, _convex(q)) for s in us for p in s.parts for q in part_faces(cfg, p)]
    members += [(fe.name, _convex(q)) for s in us for fe in s.finishes for q in part_faces(cfg, fe)]
    members += [(sl.name, _convex(fc)) for pk in e.slabs.slab_packages for sl in pk.slabs for m in sl.members
                for fc in _chunks_of(cfg, m)]
    members += [(f"{el.name}{k}", _convex(PM.mesh_faces(cfg, p))) for r in e.finishes.rooms for el in r.elements
                if el.code in ("FLOOR", "FILL", "WALL", "SKIRT") for k, p in enumerate(el.pieces)]
    lays = cfg.ustair_layouts()
    lo = np.array(cfg.to_world(min(x.s_range[0] for x in lays) - 1.5, sp.t_lo - 0.5))
    hi = np.array(cfg.to_world(max(x.s_range[1] for x in lays) + 1.5, sp.t_hi + 0.5))
    a, b = np.minimum(lo, hi), np.maximum(lo, hi)
    rng = np.random.default_rng(9)
    n = 200000
    P = np.column_stack([rng.uniform(a[0], b[0], n), rng.uniform(a[1], b[1], n), rng.uniform(74.0, 106.0, n)])
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert any("_FIN_TREAD" in h for h in hit) and any("_FIN_SIDE" in h for h in hit)


# ====================================================================== U자 계단 계단실 벽·부속실·난간
from stairs.ustair_spec import (BAR_D, BAR_GAP, POST_D, POST_SPACING, RAIL_D, STAIRWELL_USE,           # noqa: E402
                                VESTIBULE_USE, WALL_GAP)


def ecfg(**kw):
    cfg = ucfg(**kw)
    cfg.finish_settings.enabled = True
    sp = cfg.ustairs[0]
    sp.enclose, sp.rail = True, True
    return cfg


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, -1)])
def test_ustair_enclosure_rooms_walls_doors(tmp_path, d, turn):
    """층마다 계단실(층 계단참 + 그 층을 지나는 계단실 오프닝) + 첫 챌판 앞 부속실, 칸막이벽 면 = 계단실 변(도장 — 마감 표면 거리 0),
    방화문 2개(부속실 앞 벽·계단실 앞 벽 가운데, 계단 쪽으로 열림). 계단실 실 바닥 마감 = 디딤판 기준, IFC IfcSpace·IfcDoor"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ecfg(s_start=s0, direction=d, turn=turn)
    cfg.validate()
    st, sp = cfg.station, cfg.ustairs[0]
    tw = cfg.room_settings.partition_t
    lays = {x.lower_floor: x for x in cfg.ustair_layouts()}
    rooms = {r.name: r for r in cfg.rooms if r.auto == "UST:US1"}
    assert len(rooms) == 2 * 5
    for n in range(1, 6):
        lvl = st.level_name(n)
        well, vest = rooms[f"US1_{lvl}_계단실"], rooms[f"US1_{lvl}_부속실"]
        assert (well.use, vest.use) == (STAIRWELL_USE, VESTIBULE_USE)
        assert (well.t0, well.t1) == pytest.approx((sp.t_lo - tw / 2, sp.t_hi + tw / 2))
        far = max(abs(x.s_range[1] - x.s_range[0]) for k, x in lays.items() if k in (n - 1, n))
        front, back = s0 - d * (sp.front + tw / 2), s0 + d * (far + tw / 2)
        assert (well.s0, well.s1) == pytest.approx(tuple(sorted((front, back))))
        vs = sorted((front, front - d * (sp.vestibule_len + tw)))
        assert (vest.s0, vest.s1) == pytest.approx(tuple(vs))
        for r, nm in ((well, "D1"), (vest, "D2")):
            (door,) = r.doors
            assert (door.name, door.kind, door.swing, door.side) == (f"US1_{lvl}_{nm}", "방화문", "in", "-s" if d > 0 else "+s")
            assert door.center == pytest.approx(sp.t_center)
    # 계단실 오프닝 위에 벽이 서지 않음 (실 검사 통과) + 디딤판 기준 = 계단실 바닥 마감 (도장 실 ffl)
    ffl = cfg.finish_settings.for_room(STAIRWELL_USE).ffl
    for k, lay in lays.items():
        assert lay.finish_base == pytest.approx(st.floor_level(k) + ffl)
    e = StationCADEngine(cfg)
    walls = [pw for pw in e.rooms.partitions if any(p.name.startswith("PW_") for p in [pw])]
    lvl1 = st.level_name(1)
    w1 = [pw for pw in walls if pw.floor == 1]
    assert any(abs(min(p.pos_y for p in pw.pieces) - (sp.t_lo - tw / 2)) < 1e-6 for pw in w1 if pw.axis == "s")
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "enc.ifc"))
    doors = {x.Name for x in f.by_type("IfcDoor")}
    assert {f"US1_{lvl1}_D1", f"US1_{lvl1}_D2"} <= doors
    assert {f"US1_{lvl1}_계단실", f"US1_{lvl1}_부속실"} <= {x.Name for x in f.by_type("IfcSpace")}


def _pitch(lay, lane, s):
    """코 선 (디딤판 앞 코를 잇는 선) — 독립 계산: 걷는 면 칸에서"""
    sp = lay.spec
    g, d = sp.tread, sp.direction
    p = lay.parts[0] if lane == "A" else lay.parts[2]
    nos = []
    z_land = lay.parts[1].surfaces[0][2]
    for a, b, z in p.surfaces:
        if abs(z - z_land) < 1e-9:                                       # B 첫 챌판 앞 계단참 높이 칸
            continue
        nos.append(((a if d > 0 else b) if lane == "A" else (b if d > 0 else a), z))
    nos.sort()
    for (s1, z1), (s2, z2) in zip(nos, nos[1:]):
        if s1 - 1e-9 <= s <= s2 + 1e-9 and abs(z2 - z1) > 1e-9 and abs(abs(s2 - s1) - g) < 1e-9:
            return z1 + (z2 - z1) * (s - s1) / (s2 - s1)
    return None


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, 1)])
def test_ustair_railing_geometry_volumes_ifc(tmp_path, d, turn):
    """가운데 난간: 핸드레일 윗면 = 코 선 + 높이(경사부), 기둥 간격 ≤ 1.2, 살대 빈 간격 ≤ 0.1, 두 줄 기둥은 틈 안,
    꺾임 = 두 핸드레일 사이. 벽 핸드레일 = 벽 마감 표면(계단실 변)에서 WALL_GAP. 체적 띠 = 메쉬 = IFC (IfcRailing ⊃ IfcMember)"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ecfg(s_start=s0, direction=d, turn=turn)
    cfg.validate()
    sp = cfg.ustairs[0]
    ta, tb = sp.lane_t("A"), sp.lane_t("B")
    gs = 1.0 if ta < sp.t_center else -1.0
    for lay in cfg.ustair_layouts():
        top = lay.lower_floor == 4
        parts = {(p.group, p.code): p for p in lay.railing if p.group != "GUARD_TOP"}
        assert any(p.group == "GUARD_TOP" for p in lay.railing) == top
        assert set(parts) - {("GUARD_B", "CROSS")} == {(f"{g}_{x}", c) for g, x in (("GUARD", "A"), ("GUARD", "B")) for c in ("POST", "RAIL", "BOTTOM", "BAR")} \
            | {(f"WALL_{x}", c) for x in "AB" for c in ("WALL_RAIL", "BRACKET")} | {("GUARD_A", "CROSS")}
        for lane, tc, sg in (("A", ta, gs), ("B", tb, -gs)):
            post = parts[(f"GUARD_{lane}", "POST")]
            edge = tc + sg * sp.width / 2
            assert sorted(post.t_range) == pytest.approx(sorted((edge, edge + sg * POST_D)))
            rail = parts[(f"GUARD_{lane}", "RAIL")]
            n_chk = 0
            for x in rail.strips:
                for s in (x.s0 + 0.3 * (x.s1 - x.s0), x.s0 + 0.7 * (x.s1 - x.s0)):
                    z = _pitch(lay, lane, s)
                    if z is not None:
                        assert x.zt_at(s) == pytest.approx(z + sp.rail_h, abs=1e-9)
                        n_chk += 1
            assert n_chk >= 2
            centers = sorted((x.s0 + x.s1) / 2 for x in post.strips)
            cs = sorted({round(c, 6) for c in centers})
            assert max(b - a for a, b in zip(cs, cs[1:])) <= POST_SPACING + 1e-9
            bars = sorted({(round(x.s0, 9), round(x.s1, 9)) for x in parts[(f"GUARD_{lane}", "BAR")].strips})
            posts = sorted({(round(x.s0, 9), round(x.s1, 9)) for x in post.strips})
            solid = sorted(bars + posts)
            merged = [list(solid[0])]
            for a, b in solid[1:]:
                if a <= merged[-1][1] + 1e-9:
                    merged[-1][1] = max(merged[-1][1], b)
                else:
                    merged.append([a, b])
            assert max(b[0] - a[1] for a, b in zip(merged, merged[1:])) <= BAR_GAP + 1e-9
            assert all(abs(b - a - BAR_D) < 1e-9 for a, b in bars)
            wr = parts[(f"WALL_{lane}", "WALL_RAIL")]
            out = tc - sg * sp.width / 2
            assert sorted(wr.t_range) == pytest.approx(sorted((out + sg * WALL_GAP, out + sg * (WALL_GAP + RAIL_D))))
        cross = parts[("GUARD_A", "CROSS")]
        a_post, b_post = parts[("GUARD_A", "POST")].t_range, parts[("GUARD_B", "POST")].t_range
        lo_p, hi_p = sorted((a_post, b_post))
        assert cross.t_range == pytest.approx((lo_p[1], hi_p[0]))          # 두 핸드레일 줄 사이 (틈 가로)
    e = StationCADEngine(cfg)
    e.build_3d_doc()
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "rail.ifc"))
    mem = {m.Name: m for m in f.by_type("IfcMember")}
    rails = e.stairs.railing_elements()
    assert len({r.Name for r in f.by_type("IfcRailing")}) == 4 * 4 + 1
    for rl in rails[:13]:
        mesh = PM.mesh_volume([q for p in part_faces(cfg, rl) for q in p])
        assert mesh == pytest.approx(rl.volume, rel=1e-6, abs=1e-10), rl.name
        assert ifc_world_volume(mem[rl.name]) == pytest.approx(rl.volume, rel=1e-6, abs=1e-9), rl.name
    assert all(rl.source_element for rl in rails)
    secs = [i for i in e.stairs.section_items(s0 + d * 2.0) if i.layer == "SEC_RAILING"]
    plan = [i for i in e.stairs.plan_items(2.0, 1) if i.layer == "PLAN_RAILING"]
    prof = [i for i in e.stairs.profile_items((ta + tb) / 2 + gs * (sp.gap / 2 - POST_D / 2)) if i.layer == "SEC_RAILING"]
    assert secs and plan and prof


def test_ustair_enclosure_railing_no_overlap():
    """무작위 점: U자 계단 구조·마감·난간, 슬래브, 계단실·부속실 칸막이벽·문, 실 바닥·벽 마감 서로 겹침 없음"""
    cfg = ecfg()
    e = StationCADEngine(cfg)
    sp = cfg.ustairs[0]
    us = [s for s in e.stairs.all_stairs() if s.family_name == "콘크리트-U자계단"]
    members = [(p.name, _convex(q)) for s in us for p in s.parts for q in part_faces(cfg, p)]
    members += [(fe.name, _convex(q)) for s in us for fe in s.finishes for q in part_faces(cfg, fe)]
    members += [(f"{rl.name}{k}", _convex(q)) for s in us for rl in s.railings for k, q in enumerate(part_faces(cfg, rl))]
    members += [(sl.name, _convex(fc)) for pk in e.slabs.slab_packages for sl in pk.slabs for m in sl.members
                for fc in _chunks_of(cfg, m)]
    members += [(f"{pw.name}{k}", _convex(PM.mesh_faces(cfg, p))) for pw in e.rooms.partitions for k, p in enumerate(pw.pieces)]
    members += [(f"{dp.name}", _convex(PM.mesh_faces(cfg, dp.piece))) for dr in e.rooms.doors for dp in dr.parts]
    members += [(f"{el.name}{k}", _convex(PM.mesh_faces(cfg, p))) for r in e.finishes.rooms for el in r.elements
                if el.code in ("FLOOR", "FILL", "WALL", "SKIRT", "CEILING") for k, p in enumerate(el.pieces)]
    lays = cfg.ustair_layouts()
    lo = np.array(cfg.to_world(min(x.s_range[0] for x in lays) - 4.5, sp.t_lo - 0.6))
    hi = np.array(cfg.to_world(max(x.s_range[1] for x in lays) + 0.8, sp.t_hi + 0.6))
    a, b = np.minimum(lo, hi), np.maximum(lo, hi)
    rng = np.random.default_rng(11)
    n = 250000
    P = np.column_stack([rng.uniform(a[0], b[0], n), rng.uniform(a[1], b[1], n), rng.uniform(74.0, 106.0, n)])
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    for key in ("_RAIL_GUARD_A_POST", "_RAIL_GUARD_B_BAR", "_RAIL_WALL_A_WALL_RAIL", "PW_", "US1_B6F_D1"):
        assert any(key in h for h in hit), key
    # 핸드레일·기둥 조각만 따로: 좁은 상자 안 점으로 다시 (난간은 가늘어 무작위로 잘 안 맞음)
    rails = [m for m in members if "_RAIL_" in m[0]]
    others = [m for m in members if "_RAIL_" not in m[0]]
    pts = []
    for s in us:
        for rl in s.railings:
            for st_ in rl.shape.strips[:4] + rl.shape.strips[-4:]:          # 양 끝 (연장부·잇기·맨 위층 가로 난간 포함)
                for _ in range(40):
                    ss = rng.uniform(st_.s0, st_.s1)
                    tt = rng.uniform(*rl.t_range)
                    zz = rng.uniform(st_.zb_at(ss) - 0.02, st_.zt_at(ss) + 0.02)     # 띠 표고 = 절대 표고
                    x, y = cfg.to_world(ss, tt)
                    pts.append((x, y, zz))
    owner, bad = _overlaps(rails + others, np.array(pts))
    assert not bad, bad[:5]


def test_ustair_enclosure_errors():
    cfg = ecfg()
    cfg.ustairs[0].front_len = 0.5
    with pytest.raises(ValueError, match="층 계단참 길이"):
        cfg.validate()
    cfg = ecfg()
    cfg.ustairs[0].gap = 0.1
    with pytest.raises(ValueError, match="가운데 난간"):
        cfg.validate()
    cfg = ecfg()
    cfg.ustairs[0].vestibule_len = 12.0                                  # 부속실이 원(내공) 밖
    with pytest.raises(ValueError):
        cfg.validate()
    cfg = ecfg()
    cfg.ustairs[0].door_w = 0.0
    with pytest.raises(ValueError, match="방화문 폭"):
        cfg.validate()


def _ends(part):
    """핸드레일 띠 묶음의 (s 최소, 윗면), (s 최대, 윗면)"""
    a, b = min(part.strips, key=lambda x: x.s0), max(part.strips, key=lambda x: x.s1)
    return (a.s0, a.zt), (b.s1, b.zt_end)


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, 1), (1, -1)])
def test_ustair_rail_join_at_floors_and_landings(d, turn):
    """층 도착부: 아래층 B 끝 = 위층 A 시작 (첫 챌판에서 한 단너비 앞, 높이 = 층 바닥 마감면 + rail_h) + 틈 가로 CROSS.
    계단참: 단수가 같든 다르든 두 줄 끝이 같은 자리·같은 높이. 연장 기둥은 바닥·계단참 위에 섬"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ecfg(s_start=s0, direction=d, turn=turn)
    cfg.validate()
    st, sp = cfg.station, cfg.ustairs[0]
    ffl = cfg.finish_settings.for_room(STAIRWELL_USE).ffl
    lays = cfg.ustair_layouts()
    assert {x.flight_risers[0] == x.flight_risers[1] for x in lays} == {True, False}      # 두 경우 모두 시험
    get = lambda lay, g, c: next(p for p in lay.railing if (p.group, p.code) == (g, c))
    first, last = (0, 1) if d > 0 else (1, 0)                              # _ends 에서 첫 챌판 쪽 / 계단참 쪽
    for lay in lays:                                                       # 계단참
        ea, eb = (_ends(get(lay, g, "RAIL"))[last] for g in ("GUARD_A", "GUARD_B"))
        na, nb = lay.flight_risers
        z_land = lay.parts[1].surfaces[0][2]
        assert ea == pytest.approx(eb) and ea[1] == pytest.approx(z_land + sp.rail_h)
        assert ea[0] == pytest.approx(s0 + d * sp.tread * (na + (na == nb)))
        (c,) = get(lay, "GUARD_A", "CROSS").strips
        assert c.zt == pytest.approx(ea[1]) and (c.s1 if d > 0 else c.s0) == pytest.approx(ea[0])
        if na == nb:
            far = [x for g in ("GUARD_A", "GUARD_B") for x in get(lay, g, "POST").strips if d * ((x.s0 + x.s1) / 2 - s0) > na * sp.tread]
            assert len(far) == 2 and all(x.zb0 == pytest.approx(z_land) for x in far)
    for lo, up in zip(lays, lays[1:]):                                     # 층 도착부
        eb, ea = _ends(get(lo, "GUARD_B", "RAIL"))[first], _ends(get(up, "GUARD_A", "RAIL"))[first]
        z_floor = cfg.lv(s0) - st.offset + st.floor_level(up.lower_floor) + ffl
        assert ea == pytest.approx(eb) and ea == pytest.approx((s0 - d * sp.tread, z_floor + sp.rail_h))
        (c,) = get(lo, "GUARD_B", "CROSS").strips
        assert c.zt == pytest.approx(ea[1]) and (c.s0 if d > 0 else c.s1) == pytest.approx(ea[0])
        near = [x for lay, g in ((lo, "GUARD_B"), (up, "GUARD_A")) for x in get(lay, g, "POST").strips
                if d * ((x.s0 + x.s1) / 2 - s0) < 0]
        assert len(near) == 2 and all(x.zb0 == pytest.approx(z_floor) for x in near)
    assert _ends(get(lays[0], "GUARD_A", "RAIL"))[first][0] == pytest.approx(s0)          # 최하층 시작·맨 위 도착은 연장 없음
    assert _ends(get(lays[-1], "GUARD_B", "RAIL"))[first][0] == pytest.approx(s0)


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, 1), (1, -1)])
def test_ustair_top_guard(tmp_path, d, turn):
    """맨 위층: A 줄 쪽 오프닝 끝을 첫 챌판 선 바깥 바닥 위 가로 난간으로 막음 — B 핸드레일과 같은 높이, B 런 도착 폭은 열림,
    기둥 ≤ 1.2 · 살대 빈 간격 ≤ 0.1, 체적 = 메쉬 = IFC, 맨 위층 평면에 표시"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ecfg(s_start=s0, direction=d, turn=turn)
    cfg.validate()
    sp, st = cfg.ustairs[0], cfg.station
    lay = cfg.ustair_layouts()[-1]
    g = [p for p in lay.railing if p.group == "GUARD_TOP"]
    z = cfg.lv(s0) - st.offset + st.floor_level(5) + cfg.finish_settings.for_room(STAIRWELL_USE).ffl
    (rail,) = [p for p in g if p.code == "RAIL"]
    (x,) = rail.strips
    assert (x.s0, x.s1) == pytest.approx(tuple(sorted((s0, s0 - d * POST_D)))) and x.zt == pytest.approx(z + sp.rail_h)
    ta, tb, hw = sp.lane_t("A"), sp.lane_t("B"), sp.width / 2
    sg = 1 if ta > tb else -1
    assert rail.t_range == pytest.approx(tuple(sorted((tb + sg * hw, ta + sg * hw))))
    posts = sorted(p.t_range for p in g if p.code == "POST")
    solid = sorted(posts + [p.t_range for p in g if p.code == "BAR"])
    assert all(p.strips[0].zb0 == pytest.approx(z) for p in g if p.code == "POST")
    assert max(b[0] - a[0] for a, b in zip(posts, posts[1:])) <= POST_SPACING + 1e-9
    assert max(b[0] - a[1] for a, b in zip(solid, solid[1:])) <= BAR_GAP + 1e-9
    e = StationCADEngine(cfg)
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "top.ifc"))
    mem = {m.Name: m for m in f.by_type("IfcMember")}
    els = [r for r in e.stairs.railing_elements() if r.group == "GUARD_TOP" or r.code == "CROSS"]
    assert len({r.name for r in els}) == len(els) >= 15
    for rl in els:
        mesh = PM.mesh_volume([q for p in part_faces(cfg, rl) for q in p])
        assert mesh == pytest.approx(rl.volume, rel=1e-6, abs=1e-10), rl.name
        assert ifc_world_volume(mem[rl.name]) == pytest.approx(rl.volume, rel=1e-6, abs=1e-9), rl.name
    names = lambda n: {i.name for i in e.stairs.plan_items(st.floor_level(n) + 2.0, n) if i.layer == "PLAN_RAILING"}
    assert any("GUARD_TOP_RAIL" in n for n in names(5)) and not any("GUARD_TOP" in n for n in names(4))


def test_ustair_rail_extension_clears_fire_door():
    """층 계단참으로 연장한 핸드레일이 안으로 열리는 방화문에 걸리면 오류 (필요 길이 안내대로 고치면 통과), 난간을 끄면 검사 없음"""
    cfg = ecfg()
    cfg.ustairs[0].door_w = 1.1
    with pytest.raises(ValueError, match="방화문을 열면") as err:
        cfg.validate()
    need = float(str(err.value).split("층 계단참 길이를 ")[1].split("m")[0])
    cfg = ecfg()
    cfg.ustairs[0].door_w, cfg.ustairs[0].front_len = 1.1, need
    cfg.validate()
    cfg = ecfg()
    cfg.ustairs[0].door_w, cfg.ustairs[0].rail = 1.1, False
    cfg.validate()


def _tactile_rects(cfg, n):
    from tactiles.tactile_layout import layout_tactile
    return [b for b in layout_tactile(cfg) if b.floor == n and b.source == "US1"]


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, 1), (1, -1)])
def test_ustair_tactile_at_floor_landings(tmp_path, d, turn):
    """층 계단참 점형: 첫 챌판 선에서 0.3 ~ 0.9 앞 — 최하층은 A 줄, 중간 층은 두 줄 한 띠(계단실 폭), 맨 위층은 B 줄.
    바닥 마감재를 대체(높이·두께 같음), 체적 = 넓이 × 마감재 두께 = 메쉬 = IFC"""
    s0 = 9.0 if d > 0 else 21.0
    cfg = ecfg(s_start=s0, direction=d, turn=turn)
    cfg.tactile_settings.enabled = True
    e = StationCADEngine(cfg)
    sp, hw = cfg.ustairs[0], cfg.ustairs[0].width / 2
    ft = cfg.finish_settings.for_room(STAIRWELL_USE)
    want = {1: (sp.lane_t("A") - hw, sp.lane_t("A") + hw), 5: (sp.lane_t("B") - hw, sp.lane_t("B") + hw)}
    s_rng = tuple(sorted((s0 - d * 0.3, s0 - d * 0.9)))
    vol = 0.0
    for n in range(1, 6):
        (b,) = _tactile_rects(cfg, n)
        assert b.rect == pytest.approx((*s_rng, *want.get(n, (sp.t_lo, sp.t_hi)))), n
        vol += (b.rect[1] - b.rect[0]) * (b.rect[3] - b.rect[2]) * ft.floor_t
    els = [x for x in e.tactiles.elements if "WARN" in x.name]
    assert sum(x.volume for x in els) == pytest.approx(vol)
    assert sum(PM.mesh_volume(PM.mesh_faces(cfg, p)) for x in els for p in x.pieces) == pytest.approx(vol, rel=1e-6)
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "t.ifc"))
    cov = {c.Name: c for c in f.by_type("IfcCovering")}
    assert sum(ifc_world_volume(cov[x.name]) for x in els) == pytest.approx(vol, rel=1e-6)


def test_ustair_tactile_stays_in_landing_and_clears_rail_posts():
    """계단실 벽이 있으면 층 계단참 길이 안에서 끝남(부속실로 넘지 않음), 이격 0 이면 연장 난간·맨 위층 난간 기둥 자리를 비움"""
    cfg = ecfg()
    cfg.tactile_settings.enabled = True
    cfg.tactile_settings.stair_clear, cfg.tactile_settings.stair_depth = 0.0, 2.0
    cfg.validate()
    sp = cfg.ustairs[0]
    lays = cfg.ustair_layouts()
    for n in range(1, 6):
        blocks = _tactile_rects(cfg, n)
        assert min(b.rect[0] for b in blocks) == pytest.approx(sp.s_start - sp.front)
        assert max(b.rect[1] for b in blocks) == pytest.approx(sp.s_start)
        posts = [(x.s0, x.s1, *p.t_range) for lay in lays for p in lay.railing for x in p.strips
                 if p.code == "POST" and (x.s0 + x.s1) / 2 < sp.s_start
                 and lay.lower_floor == (n if p.group == "GUARD_A" else n - 1)]
        assert bool(posts) == (n > 1)
        for q in posts:
            for b in blocks:
                r = b.rect
                assert min(r[1], q[1]) - max(r[0], q[0]) < 1e-9 or min(r[3], q[3]) - max(r[2], q[2]) < 1e-9
    cfg.tactile_settings.stair = False
    cfg.validate()
    assert not any(_tactile_rects(cfg, n) for n in range(1, 6))


def _smoke_cfg(**kw):
    cfg = ecfg(**kw)
    cfg.ustairs[0].enclose = False
    cfg.smoke_settings.enabled = True
    return cfg


@pytest.mark.parametrize("d,turn", [(1, 1), (-1, -1)])
def test_ustair_smoke_barrier_ring(tmp_path, d, turn):
    """계단실 벽이 없으면 층마다 오프닝 네 변 경계벽: 프레임 = 둘레 띠, 유리 = 띠 가운데 고리. 윗면 = 천장판 하면,
    체적 공식 = 메쉬 = IFC, 평면에 네 변, 경계벽·계단·난간·슬래브·마감 겹침 없음. 계단실 벽이 있으면 없음"""
    from finishes.finish_layout import ceiling_bottom_under
    from smokewalls.smoke_layout import layout_smoke_barriers
    cfg = _smoke_cfg(s_start=9.0 if d > 0 else 21.0, direction=d, turn=turn)
    e = StationCADEngine(cfg)
    sb = cfg.smoke_settings
    lays = {x.opening.name: x for x in cfg.ustair_layouts()}
    smokes = layout_smoke_barriers(cfg)
    assert {x.opening for x in smokes} == set(lays) and len(lays) == 4
    f = ifcopenshell.open(e.generate_ifc(tmp_path / "s.ifc"))
    walls = {w.Name: w for w in f.by_type("IfcCurtainWall")}
    ifc_parts = {x.Name: x for x in f.by_type("IfcMember") + f.by_type("IfcPlate")}
    for x, b in zip(smokes, e.smokes.barriers):
        lay, op = lays[x.opening], lays[x.opening].opening
        assert x.floor == lay.lower_floor and x.name in walls
        W, T = op.s_end - op.s_start, op.t_hi - op.t_lo
        fd, g = sb.frame_d, sb.glass_t
        ring = lambda a, w: (W + a + w) * (T + a + w) - (W + a - w) * (T + a - w)      # 가장자리 a/2 바깥 중심, 폭 w 고리
        assert b.part("FRAME").volume == pytest.approx(2 * sb.frame_h * ring(fd, fd))
        assert b.part("GLASS").volume == pytest.approx((sb.depth - 2 * sb.frame_h) * ring(fd, g))
        assert x.top == pytest.approx(ceiling_bottom_under(cfg, x.floor, (op.s_start - fd, op.s_end + fd, op.t_lo - fd, op.t_hi + fd)))
        for p in b.parts:
            mesh = sum(PM.mesh_volume(PM.mesh_faces(cfg, q)) for q in p.pieces)
            assert mesh == pytest.approx(p.volume, rel=1e-6)
            assert ifc_world_volume(ifc_parts[p.name]) == pytest.approx(p.volume, rel=1e-6)
        assert len([i for i in e.smokes.plan_items(0.0, x.floor)]) == 4
    us = e.stairs.all_stairs()
    members = [(f"{p.name}{k}", _convex(PM.mesh_faces(cfg, q))) for b in e.smokes.barriers for p in b.parts
               for k, q in enumerate(p.pieces)]
    n_smoke = len(members)
    members += [(p.name, _convex(q)) for s in us for p in list(s.parts) + list(s.finishes) + list(s.railings) for q in part_faces(cfg, p)]
    members += [(sl.name, _convex(fc)) for pk in e.slabs.slab_packages for sl in pk.slabs for m in sl.members
                for fc in _chunks_of(cfg, m)]
    members += [(f"{el.name}{k}", _convex(PM.mesh_faces(cfg, p))) for r in e.finishes.rooms for el in r.elements
                for k, p in enumerate(el.pieces)]
    rng = np.random.default_rng(5)
    pts = []
    for b in e.smokes.barriers:                                    # 얇아서 경계벽 조각 상자 안(+ 2cm)에서 뽑음
        for p in b.parts:
            for q in p.pieces:
                v = np.array([c for fc in PM.mesh_faces(cfg, q) for c in fc])
                pts.append(rng.uniform(v.min(0) - 0.02, v.max(0) + 0.02, (1500, 3)))
    owner, bad = _overlaps(members, np.vstack(pts))
    assert not bad, bad[:5]
    assert len({k for k in owner.tolist() if 0 <= k < n_smoke}) == n_smoke
    cfg.ustairs[0].enclose = True
    cfg.validate()
    assert layout_smoke_barriers(cfg) == []


def test_ustair_smoke_barrier_wall_side_neighbours_and_headroom():
    """개착 정거장: 본체 벽 마감 표면에 붙은 변은 경계벽 없음(이웃 변은 거기서 끝남), 칸막이벽 자리는 비움, 경계벽 아래 머리 높이 부족 = 오류"""
    from finishes.finish_clear import wall_surface
    from rooms.room_spec import RoomSpec
    from smokewalls.smoke_layout import layout_smoke_barriers
    from test_escalators import cfg_with

    def make(t=None, rooms=(), depth=0.6):
        cfg = cfg_with()
        cfg.finish_settings.enabled = cfg.smoke_settings.enabled = True
        cfg.smoke_settings.depth = depth
        cfg.rooms = list(rooms)
        cfg.ustairs = [UStairSpec(lower_floor=2, upper_floor=3, s_start=100.0, t_center=0.0)]
        if t is not None:
            cfg.validate()
            sp = cfg.ustairs[0]
            sp.t_center = wall_surface(cfg, 2, 1, 100.0, 110.0) - (sp.t_hi - sp.t_center) - t
        cfg.validate()
        return cfg, cfg.ustair_layouts()[0].opening, layout_smoke_barriers(cfg)[0]
    cfg, op, x = make()
    fd = cfg.smoke_settings.frame_d
    tops = lambda x: x.parts["FRAME"][:len(x.parts["FRAME"]) // 2]
    assert len(tops(x)) == 4
    cfg, op, x = make(t=0.0)                                                # +t 벽에 붙음
    assert len(tops(x)) == 3 and max(p[3] for p in tops(x)) == pytest.approx(op.t_hi)
    assert max(p[3] for p in x.parts["GLASS"]) == pytest.approx(op.t_hi)
    assert min(p[2] for p in tops(x)) == pytest.approx(op.t_lo - fd)
    assert len(tops(make(t=0.5)[2])) == 4
    cfg, op, x = make(rooms=[RoomSpec(floor=2, use="창고", s0=op.s_end + 0.12, s1=op.s_end + 6.0, t0=-3.0, t1=3.0)])
    pw = [p for w in cfg.room_layouts()[1].partitions for p in w.pieces]
    for p in tops(x) + x.parts["GLASS"]:
        assert all(min(p[1], q[1]) - max(p[0], q[0]) < 1e-9 or min(p[3], q[3]) - max(p[2], q[2]) < 1e-9 for q in pw)
    with pytest.raises(ValueError, match="경계벽 아래 유효 높이"):
        make(depth=2.0)


def _pair(gap=0.1, floors=(2,), **second):
    """나란히 붙은 에스컬레이터 두 대 (트러스 사이 gap)"""
    cfg = shaft_cfg()
    kw = dict(s_wp=25.4, direction=-1)
    cfg.escalators = [EscalatorSpec(lower_floor=f, t_center=-1.5 - j * (1.6 + gap), **{**kw, **(second if j else {})})
                      for f in floors for j in (0, 1)]
    return cfg


@pytest.mark.parametrize("second", [{}, {"s_wp": 25.0, "truss_depth": 1.25, "pit_wall_t": 0.4, "pit_floor_t": 0.35}])
def test_parallel_escalators_share_one_pit_box(second, tmp_path):
    """나란한 두 대의 피트 박스가 겹치면 하나: 안쪽 = 두 피트 오프닝을 담는 사각형, 체적 공식 = 메쉬 = IFC, 트러스·슬래브와 겹침 없음"""
    cfg = _pair(**second)
    e = StationCADEngine(cfg)
    a, b = cfg.escalator_layouts()
    assert a.pit_shared == b.pit_shared == [a.name, b.name] and len(a.pit_box) == 5 and b.pit_box == []
    oa, ob = a.pit_opening, b.pit_opening
    w, f = max(a.spec.pit_wall_t, b.spec.pit_wall_t), max(a.spec.pit_floor_t, b.spec.pit_floor_t)
    s0, s1 = min(oa.s_start, ob.s_start), max(oa.s_end, ob.s_end)
    t0, t1 = min(oa.t_lo, ob.t_lo), max(oa.t_hi, ob.t_hi)
    st = cfg.station
    zf = st.floor_level(2) - max(a.spec.truss_depth, b.spec.truss_depth)
    assert a.pit_box[0][1:] == pytest.approx((s0 - w, s1 + w, t0 - w, t1 + w, zf - f, zf))
    L, W, H = s1 - s0, t1 - t0, st.floor_level(2) - st.mid_t - zf
    vol = (L + 2 * w) * (W + 2 * w) * f + 2 * (L + 2 * w) * w * H + 2 * W * w * H
    box = [x for q in e.escalators.all_escalators() for x in q.pit_box]
    assert len(box) == 5 and sum(x.volume for x in box) == pytest.approx(vol, rel=1e-9)
    assert sum(PM.mesh_volume(PM.mesh_faces(cfg, x.piece)) for x in box) == pytest.approx(vol, rel=1e-9)
    path = str(tmp_path / "p.ifc")
    e.generate_ifc(path)
    ifc = {**_ifc_volumes(path, "IfcWall"), **_ifc_volumes(path, "IfcSlab")}
    pits = {n: v for n, v in ifc.items() if "_PIT_" in n}
    assert len(pits) == 5 and sum(pits.values()) == pytest.approx(vol, rel=1e-6)
    members = _members(cfg, e)
    rng = np.random.default_rng(3)
    n = 80000
    cx, cy = cfg.to_world((s0 + s1) / 2, (t0 + t1) / 2)
    z = cfg.lv(15.0) - st.offset + zf
    P = np.column_stack([rng.uniform(cx - 5, cx + 5, n), rng.uniform(cy - 5, cy + 5, n), rng.uniform(z - 0.6, z + 1.5, n)])
    owner, bad = _overlaps(members, P)
    assert not bad, bad[:5]
    assert {x.name for x in box} <= {members[k][0] for k in set(owner.tolist()) if k >= 0}


def test_pit_boxes_apart_stay_separate():
    """벽 바깥면이 맞닿거나 떨어지면 따로, 세 대는 이어서 하나, 다른 층은 따로"""
    cfg = _pair(gap=0.6)
    cfg.validate()
    assert [len(x.pit_box) for x in cfg.escalator_layouts()] == [5, 5] and not cfg.escalator_layouts()[0].pit_shared
    cfg = _pair(gap=0.2)
    cfg.escalators.append(EscalatorSpec(lower_floor=2, t_center=-5.1, s_wp=25.4, direction=-1))
    cfg.validate()
    lays = cfg.escalator_layouts()
    assert [len(x.pit_box) for x in lays] == [5, 0, 0] and len(lays[2].pit_shared) == 3


def test_shared_pit_box_errors_use_merged_box():
    cfg = _pair(pit_floor_t=6.5)                                            # 둘째 대만 깊어도 합친 박스로 검사
    with pytest.raises(ValueError, match="2.1m"):
        cfg.validate()
