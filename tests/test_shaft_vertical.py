"""원형 수직구 2단계 (1): 층마다 엇갈리는 에스컬레이터의 매단 피트 박스 + 보강 거더 (직접 입력 + 오프닝 둘레 자동).

검증: 피트 박스·거더 체적 = 공식 = 3D 메쉬 = IFC, 무작위 점으로 피트 박스·거더·트러스·슬래브 서로 겹침 없음, 자동 거더 자리
(오프닝 가장자리 바깥, 벽 쪽·다른 오프닝 위 제외), 자동 거더 깊이만큼 오프닝이 길어짐(입구 쪽 거더 아래 머리 높이), 제연경계벽이
거더 하면에 매달림, 거더가 천장보다 깊으면 천장판에서 빠짐, 오류.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifcopenshell
import numpy as np
import pytest

from engine.cad_engine import StationCADEngine
from engine.linked_engine import _chunks_of
from escalators.escalator_spec import EscalatorSpec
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
