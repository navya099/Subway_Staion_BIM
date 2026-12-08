"""터널 단면 계산 (tunnels/section_geom.py — tunnel_designer 에서 옮김).

기준값 = 원본(test/tunnel_designer, shapely·scipy)으로 계산한 값. 독립 검증 = 원호 활꼴 공식으로 낸 면적.
"""
import math

import pytest

from tunnels import section_geom as S

CASES = [
    ({}, [92.5537584965, 2.7185616214, 6.2107974615, 8.538, 107.8869932775, 15.333234781, -0.0035653764, 0.5755653764]),
    ({"R1": 10.5, "top_angle": 100, "R2": 8.0, "r2_angle": 60, "R1_Y": 3.0, "ts": 0.8, "ts_slab": 1.2},
     [191.1974692753, 4.6069690242, 9.4326520741, 13.3, 244.3764739885, 53.1790047132, 1.3988078776, 0.6011921224]),
    ({"R1": 6.0, "top_angle": 80, "R2": 4.5, "r2_angle": 75, "R1_Y": 0.5, "ts": 0.5, "ts_slab": 0.6, "cx": 1.3},
     [61.9539410174, 1.6490666647, 5.0425664562, 6.3, 78.9576981648, 17.0037571474, -0.7247155132, 0.2247155132]),
]


@pytest.mark.parametrize("params, ref", CASES)
def test_single_arch_matches_original(params, ref):
    a = S.ArchParams(**params)
    g = S.compute_geometry_from_arch(a, FL=0.2)
    got = [g.area, g.SL, g.A, g.top_of_tunnel, g.outer_area, g.lining_area,
           S.compute_fl(a, 0.472), S.fit_arch_R1_Y_to_FL(a, -1.0, 0.472)[0]]
    assert got == pytest.approx(ref, abs=1e-8)


def _segment_area(R, deg, n=S.POLYGON_ARC_POINTS):
    """원호를 n 점(n − 1 현)으로 나눈 다각형과 그 원호의 현 사이 면적"""
    th = math.radians(deg)
    return R * R / 2.0 * ((n - 1) * math.sin(th / (n - 1)) - math.sin(th))


@pytest.mark.parametrize("params, ref", CASES)
def test_area_independent_formula(params, ref):
    """내공 = 네 꼭짓점(바닥 양끝·위 원호 양끝) 다각형 + 세 원호의 활꼴 (표본 다각형 그대로)"""
    a = S.ArchParams(**params)
    g = S.compute_geometry_from_arch(a)
    quad = S.area([g.left_end, g.right_end, g.top_end, g.top_start])
    exact = quad + _segment_area(a.R1, a.top_angle) + 2 * _segment_area(a.R2, a.r2_angle)
    assert g.area == pytest.approx(exact, rel=1e-12)
    # 연속 원호 면적과는 표본 오차만큼 (n = 100)
    cont = quad + a.R1 ** 2 / 2 * (math.radians(a.top_angle) - math.sin(math.radians(a.top_angle))) \
        + a.R2 ** 2 * (math.radians(a.r2_angle) - math.sin(math.radians(a.r2_angle)))
    assert g.area == pytest.approx(cont, rel=1e-3)


def test_arcs_tangent_and_symmetric():
    a = S.ArchParams()
    g = S.compute_geometry_from_arch(a)
    # 위 원호와 옆 원호가 접함: 접점이 두 중심을 잇는 선 위, 중심 거리 = R1 − R2
    for c, p in ((g.left_center, g.top_start), (g.right_center, g.top_end)):
        assert math.dist(g.center_top, c) == pytest.approx(a.R1 - a.R2, abs=1e-12)
        assert math.dist(c, p) == pytest.approx(a.R2, abs=1e-12)
    assert g.left_end[1] == pytest.approx(g.right_end[1], abs=1e-12)
    assert g.left_end[0] == pytest.approx(-g.right_end[0], abs=1e-12)
    assert S.signed_area(g.inner) > 0 and S.signed_area(g.outer) > 0     # 반시계


def test_lining_contains_inner_and_bottom():
    a = S.ArchParams(ts=0.6, ts_slab=1.0)
    g = S.compute_geometry_from_arch(a)
    ob, ib = S.bounds(g.outer), S.bounds(g.inner)
    assert ob[1] == pytest.approx(g.floor_y - 1.0, abs=1e-12)            # 바닥 = 내공 바닥선 − ts_slab
    assert ob[3] == pytest.approx(a.R1_Y + a.R1 + 0.6, abs=1e-3)         # 꼭대기 = 위 원호 + ts
    assert ob[0] < ib[0] and ob[2] > ib[2]
    assert len(S.clip_convex(g.inner, g.outer)) >= 3
    assert S.area(S.clip_convex(g.inner, g.outer)) == pytest.approx(g.area, rel=1e-9)   # 내공이 외곽 안
    assert g.lining_area == pytest.approx(g.outer_area - g.area)
    c = S.chord_at(g.inner, g.floor_y + 1.0)
    assert c[0] < 0 < c[1] and c[1] == pytest.approx(-c[0], abs=1e-9)
    assert S.chord_at(g.inner, ib[3] + 1.0) is None


def test_no_lining():
    g = S.compute_geometry_from_arch(S.ArchParams(), show_lining=False)
    assert g.outer is None and g.lining_area == 0.0


def test_fit_fl():
    a = S.ArchParams()
    y, ok = S.fit_arch_R1_Y_to_FL(a, 2.5, 0.472)
    assert ok and S.compute_fl(S.ArchParams(R1_Y=y), 0.472) == pytest.approx(2.5, abs=1e-9)
    assert S.fit_arch_R1_Y_to_FL(a, 500.0, 0.472) == (a.R1_Y, False)


MULTI = [
    ("2arch", [-10.0326520741, 10.0326520741], 283.7512277719, [], 3.460514897, [3.0, 2.974373254]),
    ("3arch", [0.0, -15.9434495356, 13.9752185303], 345.7051687893, [1.2737228392, 2.4205532209], -1.404073992,
     [3.0, 2.974373254, 2.6235233908]),
]


@pytest.mark.parametrize("kind, cx, total, areas, gap, new_r", MULTI)
def test_multi_arch_matches_original(kind, cx, total, areas, gap, new_r):
    arch = [S.ArchParams(**p) for p, _ in CASES]
    arr = [arch[1], arch[0], arch[2]][:2 if kind == "2arch" else 3]
    mg = S.compute_multi_arch(arr, kind, pillar_w=1.2, gap_L=0.3, gap_R=-0.5)
    ov = S.check_multi_arch_overlap(mg)
    al = S.align_multi_arch_fl(arr, 0.472)
    assert [a.cx for a in mg.layout] == pytest.approx(cx, abs=1e-8)
    assert mg.total_area == pytest.approx(total, abs=1e-8)
    assert ov.overlap_areas == pytest.approx(areas, abs=1e-8)
    assert ov.has_overlap == bool(areas)
    assert ov.min_gap == pytest.approx(gap, abs=1e-8)
    assert al.new_R1Y == pytest.approx(new_r, abs=1e-8)
    assert al.new_FL == pytest.approx([al.target_FL] * len(arr), abs=1e-9)
    with pytest.raises(ValueError):
        S.compute_multi_arch(arr, "box")
