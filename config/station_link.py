"""다중 정거장 2단계: 맞붙은 정거장 연결 개구부 (사용자 지정: 한쪽에 입력, 상대는 자동 / 측벽 개구부는 '정거장 연결' 탭 /
슬래브 오프닝은 닿으면 항상 상대 슬래브도 / 기운 개구부는 정확한 모양).

- 측벽 연결 개구부 `LinkOpeningSpec`(cfg.link_openings): 그 정거장 층·쪽 측벽에 s0 ~ s1 × 층 바닥 + z0 ~ + 높이.
  상대 = 그 개구부 바깥면 양 끝(측벽 바깥면 위 점)이 다른 정거장 측벽 바깥면에 닿는(2cm) 정거장 — 상대 측벽에 같은 자리
  (상대 s 구간 = 두 끝점의 상대 s, 높이 = 절대 표고를 상대 층 바닥 기준으로, 상대 층 경계에서 나눔). 닿는 정거장이 없으면 오류.
- 슬래브: 천장 슬래브(번호 = 층수) 오프닝 위에 다른 정거장 바닥 슬래브 하면이 닿으면(가운데 점에서 2cm) 그 바닥 슬래브에,
  바닥 슬래브(0) 오프닝 아래에 다른 정거장 천장 슬래브 상면이 닿으면 그 천장 슬래브에 같은 사각형(상대 좌표에서는 기운 사각형).
- 공유 슬래브(사용자 지정: 위아래로 교차하며 위 정거장 바닥 슬래브가 아래 정거장 천장 슬래브 안으로 파고들 때 — 종단구배가 달라 평면
  슬래브끼리 정확히 맞닿을 수 없음): 교차 영역(아래 천장 외곽 ∩ 위 바닥 외곽)에서 아래 천장 슬래브가 위 정거장을 받침 —
  위 바닥 슬래브는 그 영역을 빼고(shared_cut), 아래 천장 상면 ~ 위 FL 은 채움 콘크리트(기준 설정 shared_fills, 슬래브 오프닝 자리 비움).
  조건: 영역 꼭짓점 중 한 곳이라도 2cm 넘게 겹침, 모든 꼭짓점에서 위 바닥 하면이 아래 천장 하면보다 5cm 이상 위(아니면 오류).
  슬래브 오프닝 전달의 맞닿음도 이 겹침을 포함.
결과는 정거장마다 induced_wall(벽 오프닝 튜플, 종류 'LINK')·induced_slab([(이름, 슬래브 번호, [(s, t)])])·shared_cut([(이름, 슬래브 번호,
사다리꼴 목록)]), 기준 설정 shared_fills·_shared(공유 짝) — 기준 정거장 validate 가 처음에 apply_links 로 채움 (두 번 불러도 같음).
"""
from types import SimpleNamespace
import dataclasses

TOL = 0.02                      # 맞닿음 판정 (m)


@dataclasses.dataclass
class LinkOpeningSpec:
    floor: int = 1
    side: int = 1               # +1 = +t(왼쪽) 측벽, −1 = −t(오른쪽)
    s0: float = 0.0
    s1: float = 4.0
    z0: float = 0.0             # 층 바닥(FL) 기준 개구부 하단
    height: float = 3.0
    name: str = ""


def link_names(specs) -> list:
    return [sp.name.strip() or f"LK{i + 1}" for i, sp in enumerate(specs)]


def check_link_openings(cfg):
    st = cfg.station
    names = link_names(cfg.link_openings)
    if len(set(names)) != len(names):
        raise ValueError(f"정거장 연결 개구부 이름이 중복됩니다: {names}")
    for nm, sp in zip(names, cfg.link_openings):
        w = f"정거장 연결 개구부 {nm}"
        if not 1 <= sp.floor <= st.floors:
            raise ValueError(f"{w}: 층이 범위(1~{st.floors}) 밖입니다 ({sp.floor})")
        if sp.side not in (1, -1):
            raise ValueError(f"{w}: 쪽은 +1 / −1 이어야 합니다 ({sp.side})")
        if not sp.s1 - sp.s0 > 0.1:
            raise ValueError(f"{w}: 끝 STA 가 시작 STA 보다 0.1m 이상 커야 합니다")
        if sp.s0 < -1e-6 or sp.s1 > st.length + 1e-6:
            raise ValueError(f"{w}: STA 구간이 정거장 내공 범위 밖입니다 (s {sp.s0:.2f} ~ {sp.s1:.2f}, 내공 0 ~ {st.length:.2f})")
        if sp.z0 < 0 or sp.height <= 0:
            raise ValueError(f"{w}: 하단 높이는 0 이상, 높이는 0보다 커야 합니다")
        if sp.z0 + sp.height > st.clear_height(sp.floor) + 1e-6:
            raise ValueError(f"{w}: 개구부 윗면(FL+{sp.z0 + sp.height:.2f})이 층 내공 높이({st.clear_height(sp.floor):.2f})를 넘습니다")


def own_wall_openings(cfg) -> list:
    """이 정거장에 입력한 측벽 연결 개구부 → 벽 오프닝 튜플"""
    st = cfg.station
    return [(nm, sp.floor, sp.side, sp.s0, sp.s1, st.floor_level(sp.floor) + sp.z0, st.floor_level(sp.floor) + sp.z0 + sp.height, "LINK")
            for nm, sp in zip(link_names(cfg.link_openings), cfg.link_openings)]


def _wall_top(st, n) -> float:
    return st.floor_level(n + 1) if n < st.floors else st.height - st.roof_t


def _base(cfg, s) -> float:
    return cfg.lv(s) - cfg.station.offset


def _wall_target(A, B, op):
    """A 의 측벽 개구부 op 가 닿는 B 측벽의 개구부 목록 [(이름, 층, 쪽, s0, s1, z0, z1, 'LINK')] (닿지 않으면 None)"""
    from config.widening import outer_at
    from tunnels.tunnel_layout import is_tunnel
    name, n, sd, s0, s1, z0, z1, _ = op
    if is_tunnel(B) or B.station.section == "shaft":         # 터널·수직구: 측벽 없음
        return None
    pts = []
    for s in (s0, s1):
        x, y = A.to_world(s, sd * outer_at(A, n, sd, s))
        try:
            sb, tb = B.to_station(x, y)
        except ValueError:
            return None
        pts.append((s, sb, tb))
    sb_ = [p[1] for p in pts]
    sgn = 1 if pts[0][2] > 0 else -1
    if any((p[2] > 0) != (sgn > 0) for p in pts) or min(sb_) < -1e-6 or max(sb_) > B.station.length + 1e-6:
        return None
    zabs = [(_base(A, s) + z0, _base(A, s) + z1) for s, _, _ in pts]
    out = []
    bst = B.station
    for m in range(1, bst.floors + 1):
        if any(abs(abs(tb) - outer_at(B, m, sgn, sb)) > TOL for _, sb, tb in pts):
            continue
        # 높이: 두 끝점 표고의 공통 구간 (상대 층 바닥 기준), 상대 층 벽 높이 구간으로 자름
        lo = max(za - _base(B, sb) for (za, _), sb in zip(zabs, sb_))
        hi = min(zb - _base(B, sb) for (_, zb), sb in zip(zabs, sb_))
        lo, hi = max(lo, bst.floor_level(m)), min(hi, _wall_top(bst, m))
        if hi - lo > 1e-3:
            out.append((name, m, sgn, min(sb_), max(sb_), lo, hi, "LINK"))
    return out or None


def _slab_targets(A, B, sp, name):
    """A 의 슬래브 오프닝 sp(직접 입력)가 닿는 B 슬래브 [(이름, 슬래브 번호, 다각형 (s, t))]"""
    from tunnels.tunnel_layout import is_tunnel
    ast, bst = A.station, B.station
    out = []
    if A.above is not None and A.above.cfg is B:              # 수직구 위 정거장 (축이 나란하면 station_above.guests 가 전달)
        from config.station_above import slab_polys
        return slab_polys(A, B, sp, name)
    if is_tunnel(A) or is_tunnel(B) or "shaft" in (ast.section, bst.section):   # 터널·수직구: 그 밖의 슬래브 맞닿음 전달 없음
        return out
    corners = [(sp.s_start, sp.t_lo), (sp.s_end, sp.t_lo), (sp.s_end, sp.t_hi), (sp.s_start, sp.t_hi)]
    cs, ct = (sp.s_start + sp.s_end) / 2.0, (sp.t_lo + sp.t_hi) / 2.0
    for no in sp.slabs:
        if no == ast.floors:                                  # A 천장 상면 ↔ B 바닥 슬래브 하면 (겹침 = A 천장 상면 − B 바닥 하면)
            za, target, zb = _base(A, cs) + ast.height, 0, lambda s: _base(B, s) - bst.floor_t
            over, limit = (lambda zz: za - zz), ast.roof_t
        elif no == 0:                                         # A 바닥 하면 ↔ B 천장 상면
            za, target, zb = _base(A, cs) - ast.floor_t, bst.floors, lambda s: _base(B, s) + bst.height
            over, limit = (lambda zz: zz - za), bst.roof_t
        else:
            continue
        try:
            poly = [B.to_station(*A.to_world(s, t)) for s, t in corners]
            sb, tb = B.to_station(*A.to_world(cs, ct))
        except ValueError:
            continue
        w = bst.width / 2.0 + bst.max_wall_t
        if not (-bst.max_wall_t <= sb <= bst.length + bst.max_wall_t and abs(tb) <= w) or not -TOL <= over(zb(sb)) <= limit:
            continue
        out.append((name, target, poly))
    return out


def _roof_traps(D, U) -> list:
    """D 천장 슬래브 외곽 평면 → U 좌표 사다리꼴 (측점 표본 사이 볼록 사각형마다)"""
    from helper import trap_region as TR
    from config.station_cut import boxes_meet, world_box
    st = D.station
    w = st.wall_t_at(st.floors)
    T = st.width / 2.0 + w
    ub = world_box(U, 1.0)
    out = []
    for a, b in zip(*(lambda ss: (ss, ss[1:]))(D.sample_s(-w, st.length + w))):
        ws = [D.to_world(s, t) for s, t in ((a, -T), (b, -T), (b, T), (a, T))]
        if not boxes_meet(ub, (min(p[0] for p in ws), min(p[1] for p in ws), max(p[0] for p in ws), max(p[1] for p in ws))):
            continue
        try:
            quad = [U.to_station(*D.to_world(s, t), extend=True) for s, t in ((a, -T), (b, -T), (b, T), (a, T))]
        except ValueError:
            continue
        out += TR.polygon(quad)
    return TR.union(out) if out else []


def _roof_z(D, x, y):
    """세계 점 아래 D 천장 슬래브 (상면, 하면) 절대 표고"""
    sd, _ = D.to_station(x, y)
    top = _base(D, sd) + D.station.height
    return top, top - D.station.roof_t


def _shared(root, U, D, label):
    """U 바닥 슬래브가 D 천장 슬래브 안으로 파고들면 공유 슬래브 (U.shared_cut + root.shared_fills)"""
    from helper import trap_region as TR
    from openings.opening_spec import resolve_names
    from config.station_cut import boxes_meet, world_box
    from tunnels.tunnel_layout import is_tunnel
    if is_tunnel(U) or is_tunnel(D) or "shaft" in (U.station.section, D.station.section) or not boxes_meet(world_box(U, 1.0), world_box(D, 1.0)):
        return
    ust = U.station
    w = ust.wall_t_at(1)
    T = ust.width / 2.0 + w
    region = TR.intersect(_roof_traps(D, U), [TR.rect(-w, ust.length + w, -T, T)])
    if TR.area(region) < 1e-6:
        return
    over, clear = [], []
    for p in region:
        for s, t in ((p[0], p[2]), (p[0], p[3]), (p[1], p[4]), (p[1], p[5])):
            try:
                top, bot = _roof_z(D, *U.to_world(s, t))
            except ValueError:                              # D 선형 범위 밖 (멀리 나란한 정거장)
                continue
            ub = _base(U, s) - ust.floor_t
            over.append(top - ub)
            clear.append(ub - bot)
    if not over or max(over) <= TOL or min(over) >= D.station.roof_t + ust.floor_t:
        return                                              # 맞닿음·떨어짐, 또는 U 가 D 천장 위가 아님 (아래로 지남)
    if min(clear) < 0.05:
        return                                              # U 바닥이 D 천장 슬래브 아래(− 0.05)로 내려감 → 관통 절단 (config.station_cut)
    holes = []
    for nm, sp in zip(resolve_names(U.openings), U.openings) if U.openings else []:
        if 0 in sp.slabs:
            holes.append(TR.rect(sp.s_start, sp.s_end, sp.t_lo, sp.t_hi))
    for nm, sp in zip(resolve_names(D.openings), D.openings) if D.openings else []:
        if D.station.floors in sp.slabs:
            corners = [(sp.s_start, sp.t_lo), (sp.s_end, sp.t_lo), (sp.s_end, sp.t_hi), (sp.s_start, sp.t_hi)]
            holes += TR.polygon([U.to_station(*D.to_world(s, t)) for s, t in corners])
    name = f"SHARED_{label(D)}"
    U.shared_cut.append((name, 0, region))
    root.shared_fills.append(SimpleNamespace(name=f"{label(U)}_{name}", upper=U, lower=D, upper_name=label(U), lower_name=label(D),
                                             traps=TR.subtract(region, holes)))
    root._shared.add((id(U), id(D)))


def apply_links(root):
    """기준 정거장과 붙은 정거장들 사이 연결 개구부를 정거장마다 induced_wall · induced_slab 에 채움"""
    from openings.opening_spec import resolve_names
    stations = [root] + [ls.cfg for ls in root.linked]
    for c in stations:
        c.induced_wall, c.induced_slab, c.shared_cut, c.cuts, c.shaft_cuts = [], [], [], [], []
    root.shared_fills, root._shared, root._cut = [], set(), set()
    labels = {id(root): root.name or "신규 정거장"}
    labels.update({id(ls.cfg): ls.name for ls in root.linked})
    label = lambda c: labels[id(c)]
    from config.station_above import link_above
    link_above(stations, label)                             # 수직구 위에 얹힌 정거장
    for U in stations:                                      # 공유 슬래브 (위 바닥이 아래 천장 안으로)
        for D in stations:
            if U is not D:
                _shared(root, U, D, label)
    from config.station_cut import apply_cuts
    apply_cuts(root, label)
    from config.station_transfer import resolve_transfers
    resolve_transfers(stations, label)                      # 환승통로: 끝 꼭짓점 자동 + 상대 측벽 개구부
    from inclines.incline_layout import resolve_inclines
    resolve_inclines(stations, label)                       # 경사갱: 개착 벽 개구부 + 터널 라이닝 절단                                 # 관통 절단 (앞 정거장 외곽만큼 뒤 정거장을 자름)
    for A in stations:
        check_link_openings(A)
        for op in own_wall_openings(A):
            hit = False
            for B in stations:
                if B is A:
                    continue
                got = _wall_target(A, B, op)
                if got:
                    hit = True
                    B.induced_wall += [(f"{label(A)}_{o[0]}", *o[1:]) for o in got]
            if not hit:
                raise ValueError(f"정거장 {label(A)} 의 정거장 연결 개구부 {op[0]}: 맞닿은 다른 정거장 측벽이 없습니다 "
                                 f"(두 정거장 측벽 바깥면이 {TOL * 100:.0f}cm 안에서 만나야 함)")
        names = resolve_names(A.openings) if A.openings else []
        for nm, sp in zip(names, A.openings):
            for B in stations:
                if B is not A:
                    B.induced_slab += [(f"{label(A)}_{n}", no, poly) for n, no, poly in _slab_targets(A, B, sp, nm)]
