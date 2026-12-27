"""나란한 에스컬레이터의 슬래브 개구부 합치기: 피트·위층 오프닝 공유, 어긋난 두 대의 사이 띠, 덮개판, 한 묶음 난간·제연경계벽·거더.

검증: 슬래브 체적 감소 = 합집합 넓이(독립 계산) × 두께 = 메쉬 = IFC, 덮개판 체적 = 메쉬 = IFC, 무작위 점으로 부재·마감 겹침 없음.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pytest

from engine.cad_engine import StationCADEngine
from escalators.escalator_spec import LANDING_PLATE_T, EscalatorSpec
from exporter.web_viewer import _element_index
from girders.girder_layout import layout_girders
from girders.girder_spec import GirderSettings
from helper import prism_member as PM
from helper.strip_member import part_faces
from platforms.platform_type import PlatformPart
from railings.railing_layout import layout_railings
from railings.railing_spec import RailingSettings
from smokewalls.smoke_layout import layout_smoke_barriers
from smokewalls.smoke_spec import SmokeBarrierSettings
from test_finishes import cfg_with
from test_incline import _convex, _overlaps
from test_shaft_vertical import _ifc_volumes, _pair


def pair(gap=0.1, n=2, curved=False, finish=True, lower=2, t=-7.0, **second):
    """개착 정거장 2층 → 3층 나란한 에스컬레이터 n 대 (t 음수 쪽부터, 둘째 대만 second 로 바꿈)"""
    kw = dict(lower_floor=lower, s_wp=60.0, direction=1)
    escs = [EscalatorSpec(t_center=t + j * (1.6 + gap), name=f"E{j + 1}", **{**kw, **(second if j == 1 else {})}) for j in range(n)]
    cfg = cfg_with(curved=curved, no_cols=True, escalators=escs)
    cfg.station.mid_t = 1.2
    cfg.finish_settings.enabled = finish
    return cfg


def rect(o):
    return o.s_start, o.s_end, o.t_lo, o.t_hi


def slab(e, k):
    return next(s for pk in e.slabs.slab_packages for s in pk.slabs if s.slab_no == k)


def mesh_volume(cfg, s):
    return sum(PM.mesh_volume(PM.mesh_faces(cfg, m)) for m in s.members)


def union_area(rects):
    """격자 좌표로 센 합집합 넓이 (구현과 무관한 계산)"""
    ss, ts = sorted({v for r in rects for v in r[:2]}), sorted({v for r in rects for v in r[2:]})
    return sum((b - a) * (d - c) for a, b in zip(ss, ss[1:]) for c, d in zip(ts, ts[1:])
               if any(r[0] <= (a + b) / 2 <= r[1] and r[2] <= (c + d) / 2 <= r[3] for r in rects))


@pytest.mark.parametrize("n", [2, 3])
def test_same_position_shares_one_opening(n, tmp_path):
    cfg = pair(n=n)
    e = StationCADEngine(cfg)
    lays = cfg.escalator_layouts()
    names = "·".join(f"E{j + 1}" for j in range(n))
    a = lays[0]
    assert all(x.opening is a.opening and x.pit_opening is a.pit_opening for x in lays)
    assert (a.opening.name, a.pit_opening.name) == (names, names + "_PIT")
    assert [o.name for o in cfg.all_openings()] == [names, names + "_PIT"]
    for op in (a.opening, a.pit_opening):
        assert rect(op)[2:] == pytest.approx((lays[0].t_range[0], lays[-1].t_range[1]))
    L, W = cfg.station.length, cfg.station.width
    path = str(tmp_path / "s.ifc")
    e.generate_ifc(path)
    ifc = _ifc_volumes(path, "IfcSlab")
    for op in (a.opening, a.pit_opening):
        s = slab(e, op.slabs[0])
        assert len(s.openings) == 1
        thick = cfg.station.mid_t
        full = L * W
        vol = (full - (op.s_end - op.s_start) * (op.t_hi - op.t_lo)) * thick
        assert s.net_volume == pytest.approx(vol, rel=1e-9) and mesh_volume(cfg, s) == pytest.approx(vol, rel=1e-9)
        assert ifc[s.name] == pytest.approx(vol, rel=1e-6)
    covers = [c for x in e.escalators.all_escalators() for c in x.covers]
    assert len(covers) == 2 * (n - 1)
    ic = _ifc_volumes(path, "IfcCovering")
    for c in covers:
        assert PM.mesh_volume(PM.mesh_faces(cfg, c.piece)) == pytest.approx(c.volume, rel=1e-6)
        assert ic[c.name] == pytest.approx(c.volume, rel=1e-6)


def test_covers_fill_gap_at_finish_level():
    cfg = pair()
    a, b = cfg.validate() or cfg.escalator_layouts()
    lo, up = a.gap_covers
    assert b.gap_covers == [] and (lo.end, lo.floor, up.end, up.floor) == ("L", 2, "U", 3)
    for c, z in ((lo, a.finish_levels[0]), (up, a.finish_levels[1])):
        assert c.rect[2:] == pytest.approx((a.t_range[1], b.t_range[0])) and (c.z0, c.z1) == pytest.approx((z - LANDING_PLATE_T, z))
    assert a.finish_levels[0] > cfg.station.floor_level(2)                       # 구조 바닥이 아니라 마감면
    assert lo.rect[:2] == pytest.approx(rect(a.pit_opening)[:2])
    assert up.rect[1] == pytest.approx(a.opening.s_end) and up.rect[0] > a.opening.s_start + 1.0     # 위층은 승강구만


@pytest.mark.parametrize("curved", [False, True])
def test_shifted_pair_opens_only_common_strip(curved):
    cfg = pair(curved=curved, s_wp=62.0)
    e = StationCADEngine(cfg)
    a, b = cfg.escalator_layouts()
    assert a.opening is not b.opening and a.pit_opening is not b.pit_opening
    for own, gaps in (("opening", "gap_openings"), ("pit_opening", "gap_pits")):
        oa, ob = getattr(a, own), getattr(b, own)
        (g,) = getattr(a, gaps)
        assert getattr(b, gaps)[0] is g
        assert rect(g) == pytest.approx((max(oa.s_start, ob.s_start), min(oa.s_end, ob.s_end), oa.t_hi, ob.t_lo))
        s = slab(e, oa.slabs[0])
        if not curved:
            area = cfg.station.length * cfg.station.width - union_area([rect(o) for o in (oa, ob, g)])
            assert s.net_volume == pytest.approx(area * cfg.station.mid_t, rel=1e-9)
        assert mesh_volume(cfg, s) == pytest.approx(s.net_volume, rel=1e-4 if curved else 1e-9)
    assert len(cfg.all_openings()) == 6
    lo, up = a.gap_covers                                    # 위층: 먼저 끝나는 A 의 승강구 옆도 막음
    assert lo.rect[:2] == pytest.approx(rect(a.gap_pits[0])[:2]) and up.rect[1] == pytest.approx(a.opening.s_end)


def test_apart_or_opposite_keep_own_openings():
    for cfg in (pair(gap=0.6), pair(gap=1.0), pair(direction=-1, s_wp=72.0)):
        cfg.validate()
        assert len(cfg.all_openings()) == 4 and not any(x.gap_covers for x in cfg.escalator_layouts())
    touching = pair(gap=0.0)                                                      # 붙은 트러스: 합치고 덮개판 없음
    touching.validate()
    assert len(touching.all_openings()) == 2 and not any(x.gap_covers for x in touching.escalator_layouts())


def test_side_clearance_no_longer_overlaps():
    """옆 여유 때문에 개구부끼리 겹치던 나란한 두 대도 하나로 (예전엔 오류)"""
    cfg = pair()
    for sp in cfg.escalators:
        sp.side_clear = 0.1
    cfg.validate()
    a, b = cfg.escalator_layouts()
    assert a.opening is b.opening
    assert rect(a.opening)[2:] == pytest.approx((a.t_range[0] - 0.1, b.t_range[1] + 0.1))


def test_platform_pit_shared():
    cfg = pair(lower=1, t=5.4, n=2)
    e = StationCADEngine(cfg)
    a, b = cfg.escalator_layouts()
    assert a.on_platform and a.platform_hole is b.platform_hole and cfg.platform_holes() == [a.platform_hole]
    plat = [p for pk in e.platform.platform_packages for p in pk.platforms if p.part == PlatformPart.SLAB and p.openings]
    assert len(plat) == 1 and len(plat[0].openings) == 1
    assert a.gap_covers[0].floor == 1 and a.gap_covers[0].z1 == pytest.approx(a.finish_levels[0])
    shifted = pair(lower=1, t=5.4, s_wp=61.0)
    shifted.validate()
    assert len(shifted.platform_holes()) == 3


def test_one_ring_of_railing_smoke_and_girders():
    cfg = pair(finish=False)
    cfg.railing_settings = RailingSettings(enabled=True)
    cfg.smoke_settings = SmokeBarrierSettings(enabled=True)
    cfg.girder_settings = GirderSettings(auto=True)
    cfg.validate()
    op = cfg.escalator_layouts()[0].opening
    (rl,), (sb,) = layout_railings(cfg), layout_smoke_barriers(cfg)
    assert rl.opening == sb.opening == op.name and {"T0", "T1", "S0"} == set(rl.edges)      # 도착 쪽만 없음
    for parts in sb.parts.values():
        assert all(p[2:4] == pytest.approx((op.t_lo, op.t_hi)) for p in parts)
    assert len([g for g in layout_girders(cfg) if g.auto == op.name]) == 4


def _all_members(cfg, e):
    out = []
    for esc in e.escalators.all_escalators():
        out += [(p.name, _convex(q)) for p in esc.parts if p.kind.value in ("TRUSS", "CLAD_SIDE", "OUTER_PLATE", "OUTER_DECK")
                for q in part_faces(cfg, p)]
        out += [(x.name, _convex(PM.mesh_faces(cfg, x.piece))) for x in esc.pit_box + esc.covers]
    for pk in e.slabs.slab_packages:
        out += [(s.name, _convex(PM.mesh_faces(cfg, m))) for s in pk.slabs for m in s.members]
    for r in e.finishes.rooms:
        for el in r.elements:
            for p in el.pieces:
                s0, s1 = PM.s_range(p)
                t0, t1 = PM.t_range(p)
                if s1 > 50 and s0 < 80 and t1 > -9 and t0 < -3 and getattr(p, "ztrap", None) is None:
                    out.append((el.name, _convex(PM.mesh_faces(cfg, p))))
    return out


@pytest.mark.parametrize("second", [{}, {"s_wp": 62.0}])
def test_no_overlap_with_finishes(second):
    cfg = pair(**second)
    e = StationCADEngine(cfg)
    a, b = cfg.escalator_layouts()
    members = _all_members(cfg, e)
    rng = np.random.default_rng(5)
    P = []
    for c in a.gap_covers:                                                        # 덮개판 둘레 + 사이 띠의 슬래브 높이
        s0, s1, t0, t1 = c.rect
        for _ in range(6000):
            s, t = rng.uniform(s0 - 1.5, s1 + 1.5), rng.uniform(t0 - 0.3, t1 + 0.3)
            P.append((*cfg.to_world(s, t), cfg.lv(s) - cfg.station.offset + rng.uniform(c.z0 - 1.5, c.z1 + 0.05)))
    owner, bad = _overlaps(members, np.array(P))
    assert not bad, bad[:5]
    hit = {members[k][0] for k in set(owner.tolist()) if k >= 0}
    assert {c.name for c in a.gap_covers} <= hit and any("FLOOR" in n for n in hit)


def test_drawings_and_materials():
    cfg = pair()
    e = StationCADEngine(cfg)
    a = cfg.escalator_layouts()[0]
    lo, up = a.gap_covers
    s = sum(lo.rect[:2]) / 2
    assert any(i.name == lo.name for i in e.escalators.section_items(s))
    assert any(i.name == up.name for i in e.escalators.profile_items(sum(up.rect[2:]) / 2))
    assert [i.name for i in e.escalators.plan_items(1.0, 3) if "COVER" in i.name] == [up.name]
    e.build_3d_faces()
    info = {v[0]: v[2] for v in _element_index(e).values()}
    assert info[lo.name] == info[up.name] == "Aluminium_FloorPlate"


def test_hanging_pit_box_still_shared():
    cfg = _pair()
    cfg.validate()
    a, b = cfg.escalator_layouts()
    assert a.pit_opening is b.pit_opening and a.pit_shared == [a.name, b.name] and len(a.pit_box) == 5
    w = a.spec.pit_wall_t
    S0, S1, T0, T1 = a.pit_box[0][1:5]
    assert rect(a.pit_opening) == pytest.approx((S0 + w, S1 - w, T0 + w, T1 - w))       # 오프닝 = 박스 안쪽
