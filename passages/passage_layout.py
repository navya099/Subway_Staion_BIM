"""출구통로 배치 계산 (경로 꼭짓점 해석, 구간별 부재 조각, 본체 측벽 오프닝).

경로 = 통로 중심선 폴리선. 꼭짓점은 선형 상대 (s, t) 또는 절대 (X, Y) 로 주고, 둘 다 세계 평면 좌표로 바꿔 쓴다.
구간(꼭짓점 사이)마다 곧은 축을 가진 BoxPiece 들로 단면(바닥·천장·좌우 벽·헌치)을 만든다.
- 바닥 상면 높이는 꼭짓점 사이 직선 보간 (구간 구배 = 높이차 / 평면 길이)
- 꺾이는 꼭짓점에서는 두 구간을 이등분선으로 맞대어 자른다 (연귀): 단면 v 위치에서 앞 구간 끝 = L − v·tan(δ/2),
  뒤 구간 시작 = v·tan(δ/2) (δ = 왼쪽 + 회전각). 앞뒤 구간이 수평이라 꺾임부 높이가 어긋나지 않는다
- 평면에서 일직선인 꼭짓점(경사 변화점)은 직각으로 잘라 잇는다
- 부재는 '평면 직선 구간(run)' 단위로 묶는다: 꺾이는 꼭짓점마다 run 번호가 바뀐다
"""
import math
from config.widening import outer_at, widened
from dataclasses import dataclass, field

from helper.box_piece import BoxPiece
from passages.passage_stair import check_stair_specs, layout_stair_segment, stair_spec_of
from passages.passage_arch import cap_above, is_arch, opening_slices, outer_line, ring_quads, spring
from passages.passage_spec import STATION, WORLD
from passages.passage_type import PassagePartKind

_COLLINEAR = 1e-6          # rad: 이보다 작게 꺾이면 일직선 (경사 변화점)
MAX_TURN_DEG = 135.0
_Z_TOL = 0.005             # 첫 꼭짓점 높이 허용 오차 (m)


@dataclass
class ResolvedVertex:
    x: float                 # 세계 평면 좌표
    y: float
    z: float                 # 바닥 상면 절대 표고
    s: float                 # 정거장 로컬
    t: float


@dataclass
class PassageElementLayout:
    code: str                    # 예: S1_FLOOR, S2_WALL_L (S = 평면 직선 구간 번호)
    run: int
    kind: PassagePartKind
    pieces: list                 # BoxPiece


@dataclass
class PassageSegment:
    """경로 구간 1개의 틀: 시작 꼭짓점 (x, y, z), 축 단위벡터 (ux, uy), 평면 길이 L, 구배, 시작·끝 연귀 (ks = tp, ke = −tn)"""
    index: int
    run: int
    x: float
    y: float
    z: float
    ux: float
    uy: float
    length: float
    slope: float
    tp: float
    tn: float
    stair: bool = False          # 계단 구간 (박스·계단·ESC = PassageLayout.stairs 의 출입구 모양 배치, 일반 조각 없음)


@dataclass
class PassageLayout:
    name: str
    spec: object                 # PassageSpec
    floor: int
    side: int                    # 첫 꼭짓점이 붙은 측벽: +1 = t 큰 쪽
    vertices: list               # ResolvedVertex
    z_floor: float               # 접합부(첫 꼭짓점) 바닥 상면 = 그 층 FL + 시작 높이(start_dz) 표고
    elements: list               # PassageElementLayout
    wall_opening: tuple          # (이름, 층, side, s0, s1, z_rel0, z_rel1)  z_rel = 바닥 슬래브 상면 기준. 분기 통로는 None
    corners: list                # 꺾이는 꼭짓점 번호 (0 부터)
    parent: str = ""             # 분기한 부모 통로 이름 ('' = 본체)
    branch_seg: int = -1         # 분기면 부모 구간 번호 (0 부터)
    branch_a: float = 0.0        # 분기면 부모 구간 축 위 접합 위치 (구간 시작 꼭짓점에서의 거리)
    segments: list = field(default_factory=list)   # PassageSegment — 구간마다 축·구배·연귀 (마감 배치가 같은 틀을 씀)
    shaft: bool = False          # 시작이 원형 수직구 라이닝 (wall_opening = None, 첫 꼭짓점 = 바깥 원의 현 가운데)
    stairs: list = field(default_factory=list)     # 계단 구간 배치 (출입구 배치 모양 — passages.passage_stair)

    def pieces(self) -> list:
        return [p for e in self.elements for p in e.pieces]

    @property
    def transfer(self) -> str:
        """환승통로면 끝이 닿는 상대 정거장 이름 (일반 출구통로는 '')"""
        return getattr(self.spec, "transfer", "")

    @property
    def plan_length(self) -> float:
        vs = self.vertices
        return sum(math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(vs, vs[1:]))


def _rect(v0, v1, d0, d1):
    return [(v0, d0), (v1, d0), (v1, d1), (v0, d1)]


def _haunch_top(v_face, into, hw, hh, H):
    """천장 하면(H) 과 벽 안쪽 면(v_face) 의 모서리 삼각형. into = 내공 쪽 방향(±1)"""
    return [(v_face, H - hh), (v_face, H), (v_face + into * hw, H)]


def _haunch_bottom(v_face, into, hw, hh):
    return [(v_face, 0.0), (v_face + into * hw, 0.0), (v_face, hh)]


def lower_ledge(station, floor_n: int, cfg=None, side: int = 1, s: float = 0.0) -> float:
    """아래층 외벽이 그 층보다 두꺼워 바깥으로 나온 턱의 폭 (m, 없으면 0).
    아래층 벽 상단 = 그 층 FL 이라, 접합부에서 나가는 통로·덕트의 바닥 슬래브(FL − 바닥 두께 ~ FL)와 이 폭만큼 겹친다.
    cfg 를 주고 구조물 확폭이 있으면 접합부(side, s)의 두 층 벽 바깥면 차이"""
    if floor_n <= 1:
        return 0.0
    if cfg is not None and widened(cfg):
        return max(0.0, outer_at(cfg, floor_n - 1, side, s) - outer_at(cfg, floor_n, side, s))
    return max(0.0, station.wall_t_at(floor_n - 1) - station.wall_t_at(floor_n))


def upper_wider(cfg, floor_n: int, side: int, s: float) -> bool:
    """접합부(side, s)에서 위층 벽 바깥면이 그 층보다 바깥인가 (구조물 확폭 — 통로·덕트 천장 슬래브와 겹침 검사)"""
    st = cfg.station
    if floor_n >= st.floors or not widened(cfg):
        return False
    return outer_at(cfg, floor_n + 1, side, s) > outer_at(cfg, floor_n, side, s) + 1e-6


def shaft_start(cfg, spec, name: str, what: str) -> tuple:
    """원형 수직구에서 시작하는 통로: 첫 꼭짓점 = 두 번째 꼭짓점에서 수직구 중심으로 가는 선 위, 라이닝 바깥 원에서 폭 = 통로 외곽 폭인
    현의 가운데 (통로 시작면 = 그 현 = 원 다각형 변, 라이닝과 맞닿음). 반환: ((x, y), 라이닝 개구부 (이름, φ0, φ1, [(f0, f1, z0, z1 절대)])).
    개구부 = 통로 내공 모양(바닥 채움 윗면 ~ 천장, v 조각마다 계단식) — 라이닝 안쪽 면에서도 내공 폭이 되도록 반지름 비만큼 벌림"""
    from shafts.shaft_layout import base_el, center, circular_floor, lining_chord, radii, world_angle, z_switch
    st, k = cfg.station, spec.floor
    if not isinstance(k, int) or not 1 <= k <= st.floors:
        raise ValueError(f"{what}: 층 번호 {k!r} 이(가) 범위(1 ~ {st.floors})를 벗어납니다")
    if not circular_floor(cfg, k):
        raise ValueError(f"{what}: {st.level_name(k)} 은(는) 수직구 박스 구간이라 통로를 붙일 수 없습니다 (원형 구간 층만)")
    p2 = _plain_xy(cfg, spec.path[1])
    if p2 is None:
        raise ValueError(f"{what}: 꼭짓점 2 의 t 를 입력하세요")
    ri, ro = radii(cfg)
    a, b, g = spec.half_in, spec.half_out, ro / ri
    if b >= ri - 1e-6:
        raise ValueError(f"{what}: 통로 외곽 폭({2 * b:g}m)이 수직구 내경({2 * ri:g}m)보다 큽니다")
    if a * g > b + 1e-9:
        raise ValueError(f"{what}: 통로 벽({spec.wall_t:g}m)이 수직구 라이닝에 비해 얇아 라이닝 개구부가 통로 밖으로 나갑니다 "
                         f"— 벽 두께를 {a * (g - 1.0):.3f}m 이상으로 하세요")
    cx, cy = cfg.to_world(*center(cfg))
    D = math.hypot(p2[0] - cx, p2[1] - cy)
    if D <= ro + 1e-3:
        raise ValueError(f"{what}: 두 번째 꼭짓점이 수직구 라이닝 안입니다 (중심에서 {D:.2f}m)")
    ux, uy = (p2[0] - cx) / D, (p2[1] - cy) / D
    dist = lining_chord(cfg, b)[0]
    x, y = cx + ux * dist, cy + uy * dist
    fl = st.floor_level(k)
    top = fl + max(z for _, z in outer_line(spec))
    if top > z_switch(cfg) + 1e-6:
        raise ValueError(f"{what}: 통로 꼭대기(FL 기준 {top:.3f}m)가 원형 → 박스 전환 높이({z_switch(cfg):.3f}m)보다 높습니다")
    z0 = base_el(cfg) + fl
    cuts = [(0.5 + v0 / (2.0 * b), 0.5 + v1 / (2.0 * b), z0, z0 + h) for v0, v1, h in opening_slices(spec, a, g)]
    ang = [world_angle(cfg, x - v * uy, y + v * ux) for v in (-b, b)]
    return (x, y), (name, ang[0], ang[1], cuts)


def _auto_side(cfg, spec, name: str, what: str) -> int:
    """첫 꼭짓점 t 를 비웠을 때 붙을 측벽: 두 번째 꼭짓점이 선형 중심의 어느 쪽인가"""
    if len(spec.path) < 2:
        raise ValueError(f"{what} {name}: 첫 꼭짓점 t 를 비우려면 두 번째 꼭짓점이 있어야 합니다")
    v = spec.path[1]
    t = v.y if v.mode == STATION else cfg.to_station(v.x, v.y)[1]
    if t is None or abs(t) < 1e-9:
        raise ValueError(f"{what} {name}: 첫 꼭짓점 t 를 비우면 두 번째 꼭짓점의 t 부호로 측벽을 정합니다 "
                         "(두 번째 꼭짓점 t 가 0 이 아니어야 함)")
    return 1 if t > 0 else -1


def resolve_vertices(cfg, spec, name: str, what: str = "출구통로", last_z=None, wall=None) -> tuple[list, int, float]:
    """꼭짓점을 세계 좌표·절대 표고로 해석하고 접합부 조건 검사. (꼭짓점, side, 접합부 FL 표고). what = 오류 문구의 구조물 이름.
    첫 꼭짓점(선형 상대)의 t 가 None 이면 그 층 외벽 바깥면(측벽은 두 번째 꼭짓점 t 의 부호)에 붙인다.
    last_z: 주면 마지막 꼭짓점 높이가 None 일 때 쓸 절대 표고 (환기구: 지표 EL + 지상 돌출 높이)
    wall: 환기구가 붙는 벽 (side = 측벽 | start·end = 단부벽 — 첫 꼭짓점 s 는 그 층 단부벽 바깥면 자동), None = 측벽(수직구면 라이닝)"""
    st = cfg.station
    k = spec.floor
    from shafts.shaft_layout import is_shaft
    level = is_shaft(cfg)                                       # 수직구 선형은 수평
    shaft = level and wall is None
    end = wall in ("start", "end")
    t_face = st.width / 2.0 + st.wall_t_at(k)
    wide = widened(cfg)

    def face_at(side, s):                                       # 외벽 바깥면 |t| (구조물 확폭이면 그 자리 값)
        return outer_at(cfg, k, side, s) if wide else t_face
    raw = []
    for i, v in enumerate(spec.path, start=1):
        if shaft and i == 1:                                    # 원형 수직구: 첫 꼭짓점은 라이닝 위 자동 (입력값은 쓰지 않음)
            x, y = shaft_start(cfg, spec, name, f"{what} {name}")[0]
            s, t = cfg.to_station(x, y, extend=True)
        elif end and i == 1:                                    # 단부벽 바깥면 (t 만 씀)
            s = st.s_outer(k)[0 if wall == "start" else 1]
            if v.mode == STATION:
                if v.y is None:
                    raise ValueError(f"{what} {name}: 단부벽에 붙이려면 첫 꼭짓점 t 를 입력하세요")
                t = v.y
            else:
                t = cfg.to_station(v.x, v.y, extend=True)[1]
            x, y = cfg.to_world(s, t)
        elif v.mode == STATION:
            s, t = v.x, v.y
            if t is None:
                if i > 1:
                    raise ValueError(f"{what} {name}: 꼭짓점 {i} 의 t 를 입력하세요 (비울 수 있는 것은 첫 꼭짓점뿐)")
                side = _auto_side(cfg, spec, name, what)
                t = side * face_at(side, s)
            x, y = cfg.to_world(s, t)
        elif v.mode == WORLD:
            x, y = v.x, v.y
            s, t = cfg.to_station(x, y)
        else:
            raise ValueError(f"{what} {name}: 꼭짓점 {i} 의 좌표 방식이 올바르지 않습니다 ({v.mode!r})")
        raw.append((x, y, s, t))
    x0, y0, s0, t0 = raw[0]
    face0 = face_at(1 if t0 > 0 else -1, s0)
    if end and abs(t0) > st.width / 2.0 + 1e-6:
        raise ValueError(f"{what} {name}: 첫 꼭짓점(t = {t0:.3f})이 단부벽 내공 폭(±{st.width / 2.0:g}m) 밖입니다")
    if not shaft and not end and abs(abs(t0) - face0) > 1e-3:
        raise ValueError(f"{what} {name}: 첫 꼭짓점(t = {t0:.3f})이 {st.level_name(k)} 외벽 바깥면(t = ±{face0:g})에 있지 않습니다")
    side = 1 if t0 > 0 else -1
    e0 = cfg.lv(st.length / 2.0 if level else s0) - st.offset + st.floor_level(k) + getattr(spec, "start_dz", 0.0)
    out = []
    end_z = getattr(spec, "end_z", None)
    n = len(spec.path)
    for i, ((x, y, s, t), v) in enumerate(zip(raw, spec.path), start=1):
        if end_z is not None and i >= n - 1 and i > 1 and (v.z is None or i == n):
            z = end_z                                       # 환승통로: 끝 꼭짓점 = 상대 FL, 마지막 입력 꼭짓점은 비우면 같은 높이
        elif v.z is None:
            if i == len(spec.path) and i > 1 and last_z is not None:
                z = last_z
            elif i > 1:
                raise ValueError(f"{what} {name}: 꼭짓점 {i} 의 바닥 높이를 입력하세요")
            else:
                z = e0
        else:
            z = e0 + v.z if v.mode == STATION else v.z
            if i == 1 and abs(z - e0) > _Z_TOL:
                raise ValueError(f"{what} {name}: 첫 꼭짓점 바닥 높이({z:.3f})가 접합부 FL({e0:.3f}{', 시작 높이 포함' if getattr(spec, 'start_dz', 0.0) else ''})과 다릅니다 "
                                 "(비워 두면 FL)")
        out.append(ResolvedVertex(x, y, e0 if i == 1 else z, s, t))
    if end_z is not None and n > 2 and abs(out[-2].z - out[-1].z) > _Z_TOL:
        raise ValueError(f"{what} {name}: 마지막 구간(상대 정거장 측벽으로 들어가는 구간)은 수평이어야 합니다 — "
                         f"마지막 꼭짓점 높이 {out[-2].z:.3f} ≠ 상대 FL {out[-1].z:.3f} (비우면 자동)")
    return out, side, e0


def _plain_xy(cfg, v):
    """꼭짓점 → 세계 평면 좌표 (선형 상대 t 가 비면 None)"""
    if v.mode == STATION:
        return None if v.y is None else cfg.to_world(v.x, v.y)
    return (v.x, v.y)


def resolve_branch(cfg, spec, name: str, parent) -> tuple:
    """분기 통로의 꼭짓점 해석. 부모 구간 = 첫 꼭짓점(t 를 비우면 두 번째 꼭짓점)에 가장 가까운 부모 구간,
    접합점 = 두 번째 꼭짓점에서 그 구간에 내린 수선의 발을 부모 측벽 바깥면으로 옮긴 점 (첫 구간이 부모에 직각).
    반환: (꼭짓점, side(+1 = 부모 진행방향 왼쪽), 접합부 바닥 표고, 부모 구간 번호, 구간 축 위 위치)"""
    what = f"출구통로 {name}"
    if len(spec.path) < 2:
        raise ValueError(f"{what}: 분기 통로는 꼭짓점이 2개 이상이어야 합니다")
    p2 = _plain_xy(cfg, spec.path[1])
    if p2 is None:
        raise ValueError(f"{what}: 꼭짓점 2 의 t 를 입력하세요")
    probe = _plain_xy(cfg, spec.path[0]) or p2
    pv = parent.vertices
    best = None
    for i, (p, q) in enumerate(zip(pv, pv[1:])):
        L = math.hypot(q.x - p.x, q.y - p.y)
        ux, uy = (q.x - p.x) / L, (q.y - p.y) / L
        a = max(0.0, min(L, (probe[0] - p.x) * ux + (probe[1] - p.y) * uy))
        d = math.hypot(probe[0] - (p.x + ux * a), probe[1] - (p.y + uy * a))
        if best is None or d < best[0] - 1e-9:
            best = (d, i, ux, uy)
    _, i, ux, uy = best
    p, q = pv[i], pv[i + 1]
    if abs(q.z - p.z) > 1e-6:
        raise ValueError(f"{what}: 분기하는 부모 통로 {parent.name} 의 구간 {i + 1}–{i + 2} 이(가) 수평이 아닙니다 "
                         "(분기는 수평 구간에서만)")
    a = (p2[0] - p.x) * ux + (p2[1] - p.y) * uy
    seg_len = math.hypot(q.x - p.x, q.y - p.y)
    if not -1e-6 <= a <= seg_len + 1e-6:
        raise ValueError(f"{what}: 두 번째 꼭짓점에서 부모 통로 {parent.name} 구간 {i + 1}–{i + 2} 에 내린 수선의 발이 "
                         f"구간 밖({a:.2f}m, 구간 길이 {seg_len:.2f}m)입니다 — T자 분기는 부모 측벽 중간에서 직각으로만 "
                         "나갑니다 (부모 끝에서 이어 나가는 분기는 아직 지원하지 않음)")
    side_d = -(p2[0] - p.x) * uy + (p2[1] - p.y) * ux          # 부모 진행방향 왼쪽(+v) 거리
    side = 1 if side_d > 0 else -1
    reach = parent.spec.half_out
    if abs(side_d) <= reach + 1e-6:
        raise ValueError(f"{what}: 두 번째 꼭짓점이 부모 통로 {parent.name} 바깥에 있어야 합니다 (측벽에서 직각으로 나감)")
    jx, jy = p.x + ux * a - side * uy * reach, p.y + uy * a + side * ux * reach
    js, jt = cfg.to_station(jx, jy)
    e0 = p.z
    out = [ResolvedVertex(jx, jy, e0, js, jt)]
    for j, v in enumerate(spec.path[1:], start=2):
        xy = _plain_xy(cfg, v)
        if xy is None:
            raise ValueError(f"{what}: 꼭짓점 {j} 의 t 를 입력하세요")
        if v.z is None:
            raise ValueError(f"{what}: 꼭짓점 {j} 의 바닥 높이를 입력하세요")
        s, t = (v.x, v.y) if v.mode == STATION else cfg.to_station(*xy)
        out.append(ResolvedVertex(xy[0], xy[1], e0 + v.z if v.mode == STATION else v.z, s, t))
    if spec.path[0].z is not None:
        z = e0 + spec.path[0].z if spec.path[0].mode == STATION else spec.path[0].z
        if abs(z - e0) > _Z_TOL:
            raise ValueError(f"{what}: 첫 꼭짓점 바닥 높이({z:.3f})가 분기점 부모 바닥({e0:.3f})과 다릅니다 (비워 두면 부모 바닥)")
    return out, side, e0, i, a


def layout_passage(cfg, spec, name: str, parent=None) -> PassageLayout:
    """통로 1개의 배치 (spec 의 기본 범위 검사는 passage_check.check_passage_spec 이 먼저 한다).
    parent: 분기면 부모 PassageLayout (먼저 배치되어 있어야 함)"""
    from shafts.shaft_layout import is_shaft
    st = cfg.station
    shaft = is_shaft(cfg) and parent is None                    # 시작 = 원형 수직구 라이닝
    what = "환승통로" if getattr(spec, "transfer", "") else "출구통로"
    k = parent.floor if parent is not None else spec.floor
    if parent is not None:
        vs, side, e0, bseg, ba = resolve_branch(cfg, spec, name, parent)
    else:
        vs, side, e0 = resolve_vertices(cfg, spec, name, what)

    # 구간 방향·길이
    segs = []
    for i, (p, q) in enumerate(zip(vs, vs[1:]), start=1):
        L = math.hypot(q.x - p.x, q.y - p.y)
        if L < 1e-3:
            raise ValueError(f"{what} {name}: 꼭짓점 {i} 와 {i + 1} 의 평면 위치가 같습니다")
        segs.append(((q.x - p.x) / L, (q.y - p.y) / L, L))

    # 첫 구간: 본체에서 직각으로 나감 (분기는 접합점을 수선의 발로 잡아 늘 직각)
    if parent is None and not shaft:
        th = cfg.theta_at(vs[0].s)
        nx, ny = -side * math.sin(th), side * math.cos(th)
        ux, uy, _ = segs[0]
        if ux * nx + uy * ny <= 0 or abs(ux * ny - uy * nx) > 1e-3:
            raise ValueError(f"{what} {name}: 첫 구간은 본체 측벽에서 직각으로 나가야 합니다 (꼭짓점 1→2 방향 확인)")

    # 꺾임각 (꼭짓점 i: 구간 i-1 → i), 꺾임부 수평 검사
    turns = [0.0] * len(vs)
    corners = []
    for i in range(1, len(vs) - 1):
        (ax, ay, _), (bx, by, _) = segs[i - 1], segs[i]
        d = math.atan2(ax * by - ay * bx, ax * bx + ay * by)
        if abs(d) < _COLLINEAR:
            continue
        if abs(math.degrees(d)) > MAX_TURN_DEG + 1e-9:
            raise ValueError(f"{what} {name}: 꼭짓점 {i + 1} 의 꺾임각({abs(math.degrees(d)):.1f}°)이 "
                             f"{MAX_TURN_DEG:g}° 를 넘습니다")
        if abs(vs[i].z - vs[i - 1].z) > 1e-6 or abs(vs[i + 1].z - vs[i].z) > 1e-6:
            raise ValueError(f"{what} {name}: 꺾이는 꼭짓점 {i + 1} 앞뒤 구간은 수평이어야 합니다 "
                             "(경사 시작점은 일직선 위 꼭짓점으로 따로 넣으세요)")
        turns[i] = d
        corners.append(i)

    a, b, H = spec.half_in, spec.half_out, spec.clear_height    # 높이 0 = 꼭짓점 높이 = 바닥 채움 윗면
    ft, rt, f = spec.floor_t, spec.roof_t, spec.fill_t
    K = PassagePartKind
    arch, Hw = is_arch(spec), spring(spec)                      # 아치 단면: 벽은 아치 시작선까지, 천장 = 라이닝 고리 조각
    th_w, th_h, bh_w, bh_h = spec.top_haunch_w, spec.top_haunch_h, spec.bottom_haunch_w, spec.bottom_haunch_h
    sections = [(PassagePartKind.FLOOR, "FLOOR", _rect(-b, b, -ft - f, -f)),
                *([(K.ROOF, "ROOF", q) for q in ring_quads(spec)] if arch else [(K.ROOF, "ROOF", _rect(-b, b, H, H + rt))]),
                (PassagePartKind.WALL, "WALL_L", _rect(a, b, -f, Hw)),       # L = 진행방향 왼쪽(+v)
                (PassagePartKind.WALL, "WALL_R", _rect(-b, -a, -f, Hw))]
    if th_w > 0 and th_h > 0:
        sections += [(PassagePartKind.ROOF, "ROOF", _haunch_top(-a, 1, th_w, th_h, H)),
                     (PassagePartKind.ROOF, "ROOF", _haunch_top(a, -1, th_w, th_h, H))]
    if f > 0:
        sections.append((K.FILL, "FILL", _rect(-a, a, -f, 0.0)))
    if spec.lean_t > 0:
        bl = b + spec.lean_ext
        sections.append((K.LEAN, "LEAN", _rect(-bl, bl, -ft - f - spec.lean_t, -ft - f)))
    if bh_w > 0 and bh_h > 0:
        sections += [(PassagePartKind.FLOOR, "FLOOR", _haunch_bottom(-a, 1, bh_w, bh_h)),
                     (PassagePartKind.FLOOR, "FLOOR", _haunch_bottom(a, -1, bh_w, bh_h))]

    ledge = lower_ledge(st, k, cfg, side, vs[0].s) if parent is None and not shaft and spec.start_dz < spec.under - 1e-9 else 0.0     # 아래층 벽 턱 위는 바닥 슬래브를 빼고 벽 상단이 바닥
    if parent is None and not shaft and upper_wider(cfg, k, side, vs[0].s) and \
            st.floor_level(k) + spec.start_dz + spec.clear_height + spec.roof_t > st.floor_level(k + 1) + 1e-6:
        raise ValueError(f"{what} {name}: 위층({st.level_name(k + 1)}) 외벽(구조물 확폭)이 더 바깥이라 통로 천장 슬래브와 겹칩니다")
    if ledge > 0 and segs[0][2] <= ledge + b * abs(math.tan(turns[1] / 2.0)) + 1e-6:
        raise ValueError(f"{what} {name}: 첫 구간({segs[0][2]:.3f}m)이 아래층 외벽 턱({ledge:g}m)에 비해 너무 짧습니다")
    last = len(segs) - 1
    end_ledge = getattr(spec, "end_ledge", 0.0)
    d0 = spec.start_joint.frame_d if parent is None else 0.0        # 통로 끝 보강 틀 길이 (시작·끝)
    d1 = spec.end_joint.frame_d if getattr(spec, "transfer", "") else 0.0
    if arch and (d0 > 0 or d1 > 0):
        raise ValueError(f"{what} {name}: 아치 단면 통로에는 통로 끝 보강 틀을 쓸 수 없습니다 (측벽 속 기둥·거더만)")
    j0 = parent is None and spec.joint_reduced(spec.start_joint)
    if j0 and abs(vs[1].z - vs[0].z) > 1e-6:
        raise ValueError(f"{what} {name}: 시작 접합부 개구부를 따로 정하거나 보강 틀을 두면 첫 구간은 수평이어야 합니다")
    for i, d, nm in ((0, d0, "시작"), (last, d1, "끝")):
        room = segs[i][2] - b * (abs(math.tan(turns[i] / 2.0)) + abs(math.tan(turns[i + 1] / 2.0)))
        if d > 0 and room < (d0 if i == 0 else 0.0) + (d1 if i == last else 0.0) + 0.3:
            raise ValueError(f"{what} {name}: {nm} 접합부 구간({segs[i][2]:.3f}m)이 보강 틀({d:g}m)에 비해 너무 짧습니다")
    lean0 = parent.spec.lean_ext if parent is not None and parent.spec.lean_t > 0 else 0.0   # 부모 버림이 내민 폭 뒤부터
    elements: dict = {}
    seg_frames = []

    def add(run_, code, kind, pc):
        key = f"S{run_}_{code}"
        elements.setdefault(key, PassageElementLayout(key, run_, kind, [])).pieces.append(pc)
    run = 1
    for i, (ux, uy, L) in enumerate(segs):
        if i in corners:
            run += 1
        tp = math.tan(turns[i] / 2.0)                    # 시작 꼭짓점(i)의 연귀
        tn = math.tan(turns[i + 1] / 2.0)                # 끝 꼭짓점(i+1)의 연귀
        reach = b + (spec.lean_ext if spec.lean_t > 0 else 0.0)      # 버림 콘크리트가 내민 폭 포함
        if L <= reach * abs(tp + tn) + 1e-6:
            raise ValueError(f"{what} {name}: 꼭짓점 {i + 1}→{i + 2} 구간({L:.3f}m)이 꺾임부 연귀 접합에 비해 너무 짧습니다")
        p, q = vs[i], vs[i + 1]
        slope = (q.z - p.z) / L
        seg_frames.append(PassageSegment(i, run, p.x, p.y, p.z, ux, uy, L, slope, tp, tn, stair=stair_spec_of(spec, i) is not None))
        if seg_frames[-1].stair:                         # 계단 구간: 일반 박스 조각 대신 출입구 모양 배치 (아래)
            continue
        for kind, code, sect in sections:
            g0 = ledge if i == 0 else 0.0                # 아래층 벽 턱: FL 아래(바닥·채움·버림·채움 옆 벽)만 뺌 (헌치는 FL 위)
            g1 = end_ledge if i == last else 0.0         # 환승통로 끝: 상대 아래층 벽 턱
            r0, r1 = (d0 if i == 0 else 0.0), (d1 if i == last else 0.0)      # 보강 틀 자리 (버림은 틀 아래로 이어짐)
            parts = [sect]
            if kind == K.WALL and f > 0 and (g0 > r0 or g1 > r1):    # 턱이 틀보다 길면 채움 옆 벽을 따로
                parts = [_rect(sect[0][0], sect[1][0], 0.0, Hw), _rect(sect[0][0], sect[1][0], -f, 0.0)]
            for sc in parts:
                below = max(dz for _, dz in sc) <= 1e-9
                lo = max(g0 if below else 0.0, 0.0 if kind == K.LEAN else r0)
                hi = L - max(g1 if below else 0.0, 0.0 if kind == K.LEAN else r1)
                if kind == K.LEAN and i == 0:
                    lo = max(lo, lean0)
                add(run, code, kind, BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=sc, z0=p.z + slope * lo, slope=slope,
                                              ks=tp if lo == 0.0 else 0.0, ke=-tn if hi == L else 0.0,
                                              local={"seg": i, "run": run, **({"ring": True} if arch and kind == K.ROOF else {})}))
        for on, d, g, joint, nm in ((i == 0, d0, ledge, spec.start_joint, "START"), (i == last, d1, end_ledge, spec.end_joint, "END")):
            if not on or d <= 0:
                continue
            w, h = spec.joint_open(joint)                # 통로 끝 보강 틀: 외곽 − 개구부 (양옆 기둥 + 위·아래 거더)
            ring = [(K.COLUMN, "COL_L", _rect(w, b, 0.0, h)), (K.COLUMN, "COL_R", _rect(-b, -w, 0.0, h)),
                    (K.GIRDER, "GIRDER_T", _rect(-b, b, h, H + rt)), (K.GIRDER, "GIRDER_B", _rect(-b, b, -ft - f, 0.0))]
            for kind, code, sc in ring:
                g_ = g if code == "GIRDER_B" else 0.0
                if d - g_ <= 1e-6:
                    continue
                lo, hi = (g_, d) if nm == "START" else (L - d, L - g_)
                add(run, f"{nm}_{code}", kind, BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=sc, z0=p.z + slope * lo,
                                                        slope=slope, local={"seg": i, "run": run}))

    if spec.close_end:                                   # 끝 벽: 마지막 구간 끝 [L − 벽 두께, L], 헌치 삼각 조각은 끝 벽 앞까지
        wt = spec.wall_t
        ux, uy, L = segs[last]
        p, q = vs[last], vs[last + 1]
        slope = (q.z - p.z) / L
        tp = math.tan(turns[last] / 2.0)
        if L - wt <= b * abs(tp) + 1e-6:
            raise ValueError(f"{what} {name}: 마지막 구간({L:.3f}m)이 끝 벽({wt:g}m)에 비해 너무 짧습니다")
        run = max(e.run for e in elements.values())
        for e in elements.values():
            for pc in e.pieces:
                if pc.local.get("seg") == last and (len(pc.sect) == 3 or e.kind == K.FILL):
                    pc.a1, pc.ke = L - wt, 0.0
        end = BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=L - wt, a1=L, sect=_rect(-a, a, -f, Hw), z0=p.z + slope * (L - wt),
                       slope=slope, local={"seg": last, "run": run, "end": True})
        elements[f"S{run}_END"] = PassageElementLayout(f"S{run}_END", run, PassagePartKind.WALL, [end])
        if arch:                                         # 아치 부분 (시작선 위)
            elements[f"S{run}_END"].pieces += [BoxPiece(end.ox, end.oy, ux, uy, L - wt, L, q, end.z0, slope, local=dict(end.local))
                                               for q in cap_above(spec, Hw, a)]

    check_stair_specs(spec, name, len(segs))
    stairs = [layout_stair_segment(cfg, spec, name, stair_spec_of(spec, sg.index), sg, vs, turns) for sg in seg_frames if sg.stair]
    if parent is not None:
        return PassageLayout(name=name, spec=spec, floor=k, side=side, vertices=vs, z_floor=e0,
                             elements=list(elements.values()), wall_opening=None, corners=corners,
                             parent=parent.name, branch_seg=bseg, branch_a=ba, segments=seg_frames, stairs=stairs)
    if shaft:
        return PassageLayout(name=name, spec=spec, floor=k, side=side, vertices=vs, z_floor=e0, elements=list(elements.values()),
                             wall_opening=None, corners=corners, segments=seg_frames, stairs=stairs, shaft=True)
    s0 = vs[0].s
    fl = st.floor_level(k) + spec.start_dz
    jw, jh = spec.joint_open(spec.start_joint)
    opening = (name, k, side, s0 - jw, s0 + jw, fl, fl + jh)
    return PassageLayout(name=name, spec=spec, floor=k, side=side, vertices=vs, z_floor=e0,
                         elements=list(elements.values()), wall_opening=opening, corners=corners, segments=seg_frames, stairs=stairs)


def _add_sill(new: list, pc, o0: float, o1: float, z: float):
    """측벽 개구부 아래: 바닥 채움 옆 벽(기준 높이 아래)은 남김"""
    bot = min(dz for _, dz in pc.sect)
    if bot < -1e-9:
        vv = [v for v, _ in pc.sect]
        new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, o0, o1, _rect(min(vv), max(vv), bot, 0.0), z, pc.slope, 0.0, 0.0,
                            dict(pc.local, lintel="sill")))


def cut_branch_opening(parent: PassageLayout, child: PassageLayout):
    """부모 통로 측벽에 분기 통로 내공 크기의 개구부: 그 구간의 WALL_L/R 조각을 개구부 앞·뒤 + 위 인방으로 나눔"""
    sp, cs = parent.spec, child.spec
    seg, side = child.branch_seg, child.side
    o0, o1 = child.branch_a - cs.half_in, child.branch_a + cs.half_in
    code = "WALL_L" if side > 0 else "WALL_R"
    if sp.close_end and seg == len(parent.vertices) - 2:
        L = parent.vertices[-1]
        L = math.hypot(L.x - parent.vertices[-2].x, L.y - parent.vertices[-2].y)
        if o1 > L - sp.wall_t + 1e-6:
            raise ValueError(f"출구통로 {child.name}: 분기 개구부가 부모 통로 {parent.name} 의 끝 벽과 겹칩니다 — 부모 경로 끝을 "
                             f"{o1 + sp.wall_t - L:.3f}m 이상 늘리거나(분기 바깥 벽 면까지면 "
                             f"{child.branch_a + cs.half_out - L:.3f}m) 끝 폐합을 끄세요")
    hit = False
    for e in parent.elements:
        if not e.code.endswith(code):
            continue
        new = []
        for pc in e.pieces:
            if pc.local.get("seg") != seg or not (pc.a0 - 1e-9 <= child.branch_a <= pc.a1 + 1e-9) or max(z for _, z in pc.sect) <= 1e-9:
                new.append(pc)
                continue
            lo = max(pc.a_start(sp.half_out * side), pc.a_start(sp.half_in * side))
            hi = min(pc.a_end(sp.half_out * side), pc.a_end(sp.half_in * side))
            if o0 < lo + 1e-6 or o1 > hi - 1e-6:
                raise ValueError(f"출구통로 {child.name}: 분기 개구부가 부모 통로 {parent.name} 구간 {seg + 1}–{seg + 2} 의 "
                                 "측벽 범위(꺾임부 연귀 포함)를 벗어납니다 (분기 위치를 구간 가운데 쪽으로 옮기세요)")
            hit = True

            def z_at(a, pc=pc):
                return pc.z0 + pc.slope * (a - pc.a0)
            new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, pc.a0, o0, pc.sect, pc.z0, pc.slope, pc.ks, 0.0, dict(pc.local)))
            new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, o1, pc.a1, pc.sect, z_at(o1), pc.slope, 0.0, pc.ke, dict(pc.local)))
            top = max(dz for _, dz in pc.sect)
            _add_sill(new, pc, o0, o1, z_at(o0))
            if cs.clear_height < top - 1e-6:                           # 개구부 위 인방
                vv = sorted({v for v, _ in pc.sect})
                lintel = [(vv[0], cs.clear_height), (vv[-1], cs.clear_height), (vv[-1], top), (vv[0], top)]
                new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, o0, o1, lintel, z_at(o0), pc.slope, 0.0, 0.0,
                                    dict(pc.local, lintel=child.name)))
        e.pieces = new
    if not hit:
        raise ValueError(f"출구통로 {child.name}: 부모 통로 {parent.name} 의 분기 위치에서 측벽 조각을 찾지 못했습니다")


def cut_wall_opening(lay: PassageLayout, seg: int, side: int, o0: float, o1: float, height: float, what: str):
    """통로 lay 의 구간 seg(0 부터) side 쪽(+1 = 진행방향 왼쪽) 측벽에 축 o0 ~ o1 × 바닥 ~ height 개구부 (외부 엘리베이터 문 등).
    그 구간 WALL_L/R 조각을 개구부 앞·뒤 + 위 인방으로 나눔 (cut_branch_opening 과 같은 방식)"""
    sp = lay.spec
    if height > sp.clear_height + 1e-6:
        raise ValueError(f"{what}: 문 높이({height:g}m)가 출구통로 {lay.name} 내공 높이({sp.clear_height:g}m)보다 큽니다")
    code = "WALL_L" if side > 0 else "WALL_R"
    hit = False
    for e in lay.elements:
        if not e.code.endswith(code):
            continue
        new = []
        for pc in e.pieces:
            if pc.local.get("seg") != seg or not (pc.a0 - 1e-9 <= (o0 + o1) / 2.0 <= pc.a1 + 1e-9) or pc.local.get("lintel") \
                    or max(z for _, z in pc.sect) <= 1e-9:
                new.append(pc)
                continue
            lo = max(pc.a_start(sp.half_out * side), pc.a_start(sp.half_in * side))
            hi = min(pc.a_end(sp.half_out * side), pc.a_end(sp.half_in * side))
            if o0 < lo + 1e-6 or o1 > hi - 1e-6:
                raise ValueError(f"{what}: 출구통로 {lay.name} 구간 {seg + 1}–{seg + 2} 측벽 개구부가 측벽 범위(꺾임부 연귀·다른 개구부 "
                                 "포함)를 벗어납니다 (위치를 구간 가운데 쪽으로 옮기세요)")
            hit = True

            def z_at(a, pc=pc):
                return pc.z0 + pc.slope * (a - pc.a0)
            new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, pc.a0, o0, pc.sect, pc.z0, pc.slope, pc.ks, 0.0, dict(pc.local)))
            new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, o1, pc.a1, pc.sect, z_at(o1), pc.slope, 0.0, pc.ke, dict(pc.local)))
            top = max(dz for _, dz in pc.sect)
            _add_sill(new, pc, o0, o1, z_at(o0))
            if height < top - 1e-6:
                vv = sorted({v for v, _ in pc.sect})
                lintel = [(vv[0], height), (vv[-1], height), (vv[-1], top), (vv[0], top)]
                new.append(BoxPiece(pc.ox, pc.oy, pc.ux, pc.uy, o0, o1, lintel, z_at(o0), pc.slope, 0.0, 0.0,
                                    dict(pc.local, lintel=what)))
        e.pieces = new
    if not hit:
        raise ValueError(f"{what}: 출구통로 {lay.name} 구간 {seg + 1}–{seg + 2} 에서 측벽 조각을 찾지 못했습니다")


def host_position(lay: PassageLayout, along: float, what: str) -> tuple:
    """통로 중심선을 따라 첫 꼭짓점에서 along 떨어진 점 → (구간 번호, 구간 축 위치 a, PassageSegment). 수평 구간이어야 함"""
    acc = 0.0
    for seg in lay.segments:
        if acc - 1e-9 <= along <= acc + seg.length + 1e-9:
            if abs(seg.slope) > 1e-9:
                raise ValueError(f"{what}: 출구통로 {lay.name} 구간 {seg.index + 1}–{seg.index + 2} 이(가) 경사라 붙일 수 없습니다")
            return seg.index, along - acc, seg
        acc += seg.length
    raise ValueError(f"{what}: 통로 거리 {along:g}m 가 출구통로 {lay.name} 경로 길이({acc:.3f}m)를 벗어납니다")


def ext_ev_hosts(cfg) -> list:
    """출구통로 옆 박스형 외부 엘리베이터 [(이름, ExtEvSpec, 통로 이름)] — 통로 이름을 비우면 통로가 하나일 때 그 통로"""
    from passages.passage_spec import resolve_passage_names
    names = resolve_passage_names(cfg.passages)
    out = []
    for i, xs in enumerate(getattr(cfg, "ext_evs", []) or [], start=1):
        if getattr(xs, "host", "") == "passage":
            pn = (xs.host_name or "").strip() or (names[0] if len(names) == 1 else "")
            host = next((p for p, n in zip(cfg.passages, names) if n == pn), None)
            if host is not None and host.lean_t > 0 and host.lean_ext > 0:
                raise ValueError(f"외부 엘리베이터 {(xs.name or '').strip() or f'OEV{i}'}: 출구통로 {pn} 의 버림 콘크리트가 외곽 밖으로 "
                                 f"{host.lean_ext:g}m 나와 승강로와 겹칩니다 — 버림 내민 폭을 0 으로 하세요")
            out.append(((xs.name or "").strip() or f"OEV{i}", xs, pn))
    return out
