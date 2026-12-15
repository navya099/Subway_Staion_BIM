"""다중 정거장 절단 (관통 구조물 — 김포공항: 기존 5호선이 9호선 B1~B3 를 비스듬히 관통, 9호선은 잘린 부분 구조물).

시공 순서 = 붙은 정거장 목록 순서, 신규(기준) 정거장은 항상 마지막. 앞 정거장 E 의 외곽(본체 상자, 외벽 최대 두께)이
뒤 정거장 X 본체와 겹치면 (공유 슬래브 짝 제외) X 를 E 바닥 슬래브 하면 위로 E 외곽 자리만큼 잘라 냄 (사용자 지정):
- X 좌표로 옮긴 E 외곽 사다리꼴 = foot (X 외곽 상자 안), 자르는 높이 z = foot 꼭짓점에서 E 바닥 하면의 X FL 기준 최솟값
  (두 종단구배가 달라 생기는 차이만큼은 아래에 남음 — 단순화), 그 위로 X 지붕까지 전부
- 잘린 면에는 X 벽 신설: 층 n 마다 E 외곽을 X 층 벽 두께만큼 바깥으로 넓힌 띠 − foot (bands[n]), 높이 = max(층 바닥, z) ~ 층 벽 윗면
- 슬래브: 바닥·천장 = foot, 중간(k층 위) = foot ∪ bands[k] (아래층 벽이 지나감), z 를 지나는 슬래브는 아래 부분을 남김
- 측벽·단부 벽: foot ∪ bands[n] 를 뺌 (z 아래 부분은 그대로), 기둥·실·마감: 잘린 층(층 벽 윗면 > z)은 그 자리를 뺌
- E 외곽은 측점 표본 사이 현(곡선 근사), 외벽 두께는 E 의 최대값 (층별 계단 무시)
"""
from dataclasses import dataclass, field

TOL = 0.02


@dataclass
class StationCut:
    name: str                     # 자르는(앞) 정거장 이름
    z: float                      # 자르는 높이 (이 정거장 FL 기준) — 위로 전부
    foot: list = field(default_factory=list)      # 앞 정거장 외곽 (이 정거장 좌표 사다리꼴)
    bands: dict = field(default_factory=dict)     # 층 → 새 벽 자리 사다리꼴


def world_box(cfg, pad: float = 0.0) -> tuple:
    """본체 외곽(외벽 최대 두께)의 세계 평면 상자 (x0, y0, x1, y1) + pad — 멀리 떨어진 정거장 짝을 빨리 거름 (to_station 이 느림)"""
    from tunnels.tunnel_layout import is_tunnel, tunnel_section
    st = cfg.station
    w = st.max_wall_t
    T = tunnel_section(cfg).outer_half if is_tunnel(cfg) else st.width / 2.0 + w
    pts = [cfg.to_world(s, t) for s in cfg.sample_s(-w, st.length + w) for t in (-T, T)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def boxes_meet(a: tuple, b: tuple) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _quads(E, X, grow: float) -> list:
    """E 본체 외곽(외벽 최대 두께 + grow)을 X 좌표 볼록 사각형 사다리꼴로 (X 외곽 상자에서 먼 조각은 건너뜀)"""
    from helper import trap_region as TR
    st = E.station
    w = st.max_wall_t + grow
    T = st.width / 2.0 + w
    xb = world_box(X, 1.0)
    out = []
    ss = E.sample_s(-w, st.length + w)
    for a, b in zip(ss, ss[1:]):
        ws = [E.to_world(s, t) for s, t in ((a, -T), (b, -T), (b, T), (a, T))]
        if not boxes_meet(xb, (min(p[0] for p in ws), min(p[1] for p in ws), max(p[0] for p in ws), max(p[1] for p in ws))):
            continue
        try:
            quad = [X.to_station(*E.to_world(s, t), extend=True) for s, t in ((a, -T), (b, -T), (b, T), (a, T))]
        except ValueError:
            continue
        out += TR.polygon(quad)
    return TR.union(out) if out else []


def wall_top(st, n: int) -> float:
    """층 n 벽 윗면 (FL 기준) — WallEngine.z_offsets 와 같음"""
    return st.floor_level(n + 1) if n < st.floors else st.height - st.roof_t


def _base(cfg, s):
    return cfg.lv(s) - cfg.station.offset


def outline(X, n: int) -> list:
    """X 층 n 바깥 외곽 (단부 벽 포함, 확폭 포함)"""
    from config.widening import outline_traps
    return outline_traps(X, n, *X.station.s_outer(n))       # 층별 길이: 그 층 외곽 s 범위


def make_cut(E, X, name: str):
    """E 가 X 를 관통하면 StationCut, 아니면 None"""
    from helper import trap_region as TR
    xst = X.station
    if not boxes_meet(world_box(E, 1.0), world_box(X, 1.0)):
        return None
    box = TR.union([p for n in range(1, xst.floors + 1) for p in outline(X, n)])
    foot = TR.intersect(_quads(E, X, 0.0), box)
    if TR.area(foot) < 1e-4:
        return None
    est = E.station
    bots, tops = [], []
    for p in foot:
        for s, t in ((p[0], p[2]), (p[0], p[3]), (p[1], p[4]), (p[1], p[5])):
            try:
                se, _ = E.to_station(*X.to_world(s, t), extend=True)
            except ValueError:
                continue
            se = min(max(se, -est.max_wall_t), est.length + est.max_wall_t)
            bots.append(_base(E, se) - est.floor_t - _base(X, s))
            tops.append(_base(E, se) + est.height - _base(X, s))
    if not bots:
        return None
    z = min(bots)
    if max(tops) <= -xst.floor_t + TOL or z >= xst.height - TOL:
        return None                                       # 높이가 안 겹침 (위·아래로 지남)
    cut = StationCut(name=name, z=z, foot=foot)
    for n in range(1, xst.floors + 1):
        if wall_top(xst, n) <= z + TOL:
            continue
        grown = _quads(E, X, xst.wall_t_at(n))
        cut.bands[n] = TR.intersect(TR.subtract(grown, foot), outline(X, n))
    return cut


def apply_cuts(root, label):
    """시공 순서(붙은 정거장 목록 순서, 신규 = 마지막)대로 앞 정거장이 뒤 정거장을 자름 → 정거장마다 cuts, root._cut"""
    from tunnels.tunnel_layout import is_tunnel
    order = [ls.cfg for ls in root.linked] + [root]
    pos = {id(c): k for k, c in enumerate(order)}
    order.sort(key=lambda c: getattr(c, "_rank", pos[id(c)]))   # GUI 미리보기는 편집 중 정거장이 기준이라 정거장 목록 순번(_rank)으로
    shared = getattr(root, "_shared", set())
    for i, E in enumerate(order):
        for X in order[i + 1:]:
            if (id(E), id(X)) in shared or (id(X), id(E)) in shared:
                continue
            if is_tunnel(E) or is_tunnel(X) or "shaft" in (E.station.section, X.station.section):   # 터널·수직구는 관통 절단 없음 (겹치면 겹침 검사가 알림)
                continue
            c = make_cut(E, X, label(E))
            if c is not None:
                X.cuts.append(c)
                root._cut.add((id(E), id(X)))
                check_cut(X, label(X), c)


def check_cut(X, xname: str, c: StationCut):
    """지원하지 않는 경우 오류: 승강장층(최하층) 내공까지 잘림"""
    from helper import trap_region as TR
    st = X.station
    if 1 in c.bands:
        clear = [TR.rect(0.0, st.length, -st.width / 2.0, st.width / 2.0)]
        if TR.area(TR.intersect(clear, c.foot + c.bands[1])) > 1e-4:
            raise ValueError(f"정거장 {xname}: 정거장 {c.name} 이(가) 최하층(승강장층) 내공까지 관통합니다 "
                             f"(자르는 높이 FL{c.z:+.2f}m) — 승강장층 절단은 아직 지원하지 않습니다")


# ---------------------------------------------------------------- 이 정거장 쪽 질의
def has_cut(cfg) -> bool:
    return bool(getattr(cfg, "cuts", None))


def cut_floor(cfg, n: int) -> bool:
    """층 n 이 잘리나 (층 벽 윗면이 자르는 높이 위)"""
    return any(n in c.bands for c in getattr(cfg, "cuts", ()))


def floor_holes(cfg, n: int) -> list:
    """층 n 에서 빼는 자리 (foot ∪ 새 벽 띠) — 잘리지 않는 층은 빈 목록.
    층별 길이(config.floor_trim)로 줄인 시점·종점 쪽도 (내공에서 빠짐)"""
    from config.floor_trim import trim_holes
    from helper import trap_region as TR
    out = list(trim_holes(cfg, n)) if cfg.station.trimmed else []
    if getattr(cfg.station, "section", "box") == "shaft":         # 원형 수직구: 원형 층은 내공 정사각의 원 밖 네 귀
        from shafts.shaft_layout import corner_holes
        out += corner_holes(cfg, n)
    for c in getattr(cfg, "cuts", ()):
        if n in c.bands:
            out += c.foot + c.bands[n]
    return TR.union(out) if out else []


def cut_parts(cfg, base, z0: float, z1: float, holes_of) -> list:
    """부재 조각(사다리꼴 base, z0 ~ z1, FL 기준)을 절단마다 차례로 자름 → [(사다리꼴, z0, z1)], 안 걸리면 None.
    holes_of(c) = 그 절단에서 빼는 사다리꼴. 자르는 높이 아래 부분은 그대로, 위 부분은 구멍을 뺌"""
    from helper import trap_region as TR
    parts = [(base, z0, z1)]
    hit = False
    for c in getattr(cfg, "cuts", ()):
        holes = holes_of(c)
        if not holes:
            continue
        nxt = []
        for tr, a, b in parts:
            if b <= c.z + 1e-6:
                nxt.append((tr, a, b))
                continue
            left = TR.subtract([tr], holes)
            if abs(TR.area(left) - TR.area([tr])) < 1e-9:
                nxt.append((tr, a, b))
                continue
            hit = True
            zc = max(a, c.z)
            nxt += [(p, a, b) for p in left]                    # 구멍 밖: 높이 그대로
            if zc > a + 1e-6:                                   # 구멍 자리: 자르는 높이 아래만 남김
                nxt += [(p, a, zc) for p in TR.intersect([tr], holes)]
        parts = nxt
    return parts if hit else None
