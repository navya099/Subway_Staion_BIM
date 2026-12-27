"""환기구 배치 계산 (경로 해석은 출구통로와 같음 + 연속박스 단면, 수직구, 끝 그릴, 본체 측벽 칸별 오프닝).

경로 구간은 두 종류:
- 덕트 구간(평면 길이 > 0): 출구통로처럼 곧은 축의 BoxPiece 들. 단면 = 바닥·천장 슬래브 + 좌·우 바깥 벽 + 칸 사이 중벽
  (+ 칸마다 상부 헌치). 꺾이는 꼭짓점은 연귀, 일직선 꼭짓점은 경사 변화점.
- 수직 구간(평면 위치 같음, 위로): 수직구. 아래 덕트 방향(u)을 그대로 쓰는 좌표에서 수직 꼭짓점이 수직구 내공 중심.
  * 아래 덕트: 내공이 꼭짓점 + D/2 까지 이어지고 끝 벽으로 막힘. 천장 슬래브는 [L − D/2, L + D/2] 에서 칸 자리만 비움
    (바깥 벽·중벽 위 띠는 남음), 헌치도 그 구간에서는 없음.
  * 수직구: 아래 덕트 천장 상면 ~ (위 덕트 바닥 하면 | 마지막이면 꼭짓점 높이). 앞·뒤 벽(두께 = 바깥 벽) + 좌·우 벽 + 중벽.
  * 위 덕트(있으면, 아래 덕트와 평면에서 같은 선): 내공이 꼭짓점 − D/2 부터 시작하고 시작 벽으로 막힘.
    바닥 슬래브는 [−D/2, D/2] 에서 칸 자리만 비움.
- 그릴: 경로 마지막 끝면의 칸마다. 수직구 끝이면 상단 수평(윗면 = 마지막 꼭짓점 높이), 덕트 끝이면 끝 단면(덕트는 개방).
  테두리 4개 + 일정 간격 살(덕트 끝 그릴은 연직 살, 수직구 그릴은 u 방향 살) — 모두 BoxPiece.
- 끝 탑(VentSpec.tower): 덕트 끝을 막고 천장 슬래브를 칸마다 뚫어 그 위에 탑 (벽 두께 변화 = 네 모서리 연귀 쐐기), 필요하면
  끝 부분을 한쪽으로 넓힘 (넓힌 자리 앞은 계단 벽 STEP).
- 붙는 벽: 측벽 또는 단부벽 (수직구 정거장은 박스 층만 — 원형 층은 오류).
"""
import dataclasses
import math
from dataclasses import dataclass, field

from helper.box_piece import BoxPiece
from openings.decompose import subtract_rects
from passages.passage_layout import lower_ledge, resolve_vertices, upper_wider
from passages.passage_spec import STATION
from ventilations.vent_spec import END, SIDE, START
from ventilations.vent_type import VentPartKind

_COLLINEAR = 1e-6
MAX_TURN_DEG = 135.0
_EPS = 1e-6


@dataclass
class VentElementLayout:
    code: str                    # 예: D1_FLOOR, D1_MID2, D1_END, V1_WALL_F, GRILL3 (D = 덕트 run, V = 수직구 번호)
    kind: VentPartKind
    pieces: list = field(default_factory=list)      # BoxPiece (local: seg = 경로 구간 번호)


@dataclass
class VentLayout:
    name: str
    spec: object                 # VentSpec
    floor: int
    side: int                    # 첫 꼭짓점이 붙은 측벽: +1 = t 큰 쪽
    vertices: list               # passages.passage_layout.ResolvedVertex
    z_floor: float               # 접합부 FL 표고
    elements: list               # VentElementLayout (콘크리트 부재)
    grills: list                 # VentElementLayout (kind GRILL, 칸마다)
    wall_openings: list          # [(이름, 층, side, s0, s1, z_rel0, z_rel1, 종류)] 칸마다
    corners: list                # 평면에서 꺾이는 꼭짓점 번호 (0 부터)
    shafts: list                 # 수직 구간 시작 꼭짓점 번호 (0 부터)
    grill_at_shaft: bool         # 그릴이 수직구·끝 탑 상단(True) / 덕트 끝 단면(False)
    end_openings: list = field(default_factory=list)     # 단부벽 개구부 [(이름, 층, 'START'|'END', t0, t1, z_rel0, z_rel1, 종류)]

    def pieces(self) -> list:
        return [p for e in self.elements + self.grills for p in e.pieces]

    def concrete_pieces(self) -> list:
        return [p for e in self.elements for p in e.pieces]


def _rect(v0, v1, d0, d1):
    return [(v0, d0), (v1, d0), (v1, d1), (v0, d1)]


def _subtract(lo, hi, holes):
    """[lo, hi] 에서 구멍 구간들을 뺀 구간 목록"""
    out, cur = [], lo
    for a, b in sorted(holes):
        a, b = max(a, lo), min(b, hi)
        if b <= a:
            continue
        if a > cur + _EPS:
            out.append((cur, a))
        cur = max(cur, b)
    if hi > cur + _EPS:
        out.append((cur, hi))
    return out


def _bars(lo, hi, bar, gap):
    """[lo, hi] 안에 폭 bar 의 살을 간격 약 gap 으로 고르게 (양 끝 틈 포함 등간격) → [(a, b)]"""
    span = hi - lo
    n = int((span - gap) / (bar + gap) + 1e-9)
    if n <= 0:
        return []
    clear = (span - n * bar) / (n + 1)
    return [(lo + clear * (k + 1) + bar * k, lo + clear * (k + 1) + bar * (k + 1)) for k in range(n)]


def _end_z(spec, name):
    """끝 탑: 비운 마지막 꼭짓점 높이 = 앞 꼭짓점 높이"""
    p, q = spec.path[-2], spec.path[-1]
    if q.z is not None:
        return spec
    if p.z is None and q.mode == STATION:
        z = 0.0                                             # 첫 꼭짓점(비움 = FL) 다음
    elif p.z is not None and p.mode == q.mode:
        z = p.z
    else:
        raise ValueError(f"환기구 {name}: 마지막 꼭짓점의 바닥 높이를 입력하세요")
    return dataclasses.replace(spec, path=list(spec.path[:-1]) + [dataclasses.replace(q, z=z)])


def _end_ledge(cfg, k: int, wall: str) -> tuple:
    """단부벽에 붙을 때 (아래층 단부벽 턱 폭, 위층 단부벽이 더 바깥인가)"""
    st = cfg.station

    def face(n):
        a, b = st.s_outer(n)
        return -a if wall == START else b
    lo = max(0.0, face(k - 1) - face(k)) if k > 1 else 0.0
    return lo, k < st.floors and face(k + 1) > face(k) + 1e-6


_TOP_TOL = 0.005            # 수직구 상단 높이 허용 오차 (m)


def layout_vent(cfg, spec, name: str) -> VentLayout:
    """환기구 1개의 배치 (spec 의 기본 범위 검사는 vent_check.check_vent_spec 이 먼저 한다)"""
    st = cfg.station
    k = spec.floor
    ground = st.ground_el
    tw = spec.tower
    if tw is not None:
        spec = _end_z(spec, name)
        if ground is None:
            raise ValueError(f"환기구 {name}: 끝 탑은 정거장 공통 지표 EL 이 필요합니다 (1.선형 탭 지표 EL)")
    top_auto = len(spec.path) > 1 and spec.path[-1].z is None          # 마지막 꼭짓점 높이 비움 = 지표 + 돌출
    if top_auto and ground is None:
        raise ValueError(f"환기구 {name}: 마지막 꼭짓점 높이를 비우려면 정거장 공통 지표 EL 을 입력하세요 "
                         "(수직구 상단 = 지표 EL + 지상 돌출 높이)")
    top_el = None if ground is None else ground + spec.protrusion
    vs, side, e0 = resolve_vertices(cfg, spec, name, "환기구", last_z=top_el, wall=spec.wall)
    nseg = len(vs) - 1
    ends_vertical = math.hypot(vs[-1].x - vs[-2].x, vs[-1].y - vs[-2].y) < 1e-3
    if tw is not None and (ends_vertical or abs(vs[-1].z - vs[-2].z) > 1e-6):
        raise ValueError(f"환기구 {name}: 끝 탑을 세우려면 마지막 구간이 수평 덕트여야 합니다 (탑 높이는 지표 EL 로 정함)")
    if top_auto and not ends_vertical:
        raise ValueError(f"환기구 {name}: 마지막 꼭짓점 높이를 비울 수 있는 것은 수직구로 끝날 때뿐입니다 "
                         "(덕트 끝 그릴은 높이를 입력하세요)")
    if ends_vertical and not top_auto and top_el is not None and abs(vs[-1].z - top_el) > _TOP_TOL:
        raise ValueError(f"환기구 {name}: 수직구 상단(EL {vs[-1].z:.3f})이 지표 EL {ground:g} + 지상 돌출 "
                         f"{spec.protrusion:g} = {top_el:.3f} 과 다릅니다 (마지막 꼭짓점 높이를 비우면 자동)")

    # ---- 구간 분류: ('H', ux, uy, L) 덕트 / ('V', dz) 수직
    segs = []
    for i, (p, q) in enumerate(zip(vs, vs[1:]), start=1):
        L = math.hypot(q.x - p.x, q.y - p.y)
        dz = q.z - p.z
        if L >= 1e-3:
            segs.append(("H", (q.x - p.x) / L, (q.y - p.y) / L, L))
        elif abs(dz) < 1e-3:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i} 와 {i + 1} 의 위치가 같습니다")
        elif dz < 0:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i}→{i + 1} 은 아래로 내려가는 수직 구간입니다 (수직 구간은 위로만)")
        else:
            segs.append(("V", dz))
    if segs[0][0] != "H":
        raise ValueError(f"환기구 {name}: 첫 구간은 본체 측벽에서 수평으로 나가야 합니다 (수직 구간 불가)")
    at_end = spec.wall != SIDE
    if at_end:                                              # 단부벽: 바깥 = 선형 접선 방향 (시점은 뒤로)
        th = cfg.theta_at(min(max(vs[0].s, 0.0), st.length))
        d = -1.0 if spec.wall == START else 1.0
        nx, ny = d * math.cos(th), d * math.sin(th)
    else:
        th = cfg.theta_at(vs[0].s)
        nx, ny = -side * math.sin(th), side * math.cos(th)
    _, ux, uy, _ = segs[0]
    if ux * nx + uy * ny <= 0 or abs(ux * ny - uy * nx) > 1e-3:
        raise ValueError(f"환기구 {name}: 첫 구간은 본체 측벽에서 직각으로 나가야 합니다 (꼭짓점 1→2 방향 확인)")

    def level(i):              # 덕트 구간 i 가 수평인가
        return abs(vs[i + 1].z - vs[i].z) < 1e-6

    shafts = []
    for i, sg in enumerate(segs):
        if sg[0] != "V":
            continue
        if i + 1 < nseg and segs[i + 1][0] == "V":
            raise ValueError(f"환기구 {name}: 수직 구간이 연속됩니다 (꼭짓점 {i + 1}~{i + 3}) — 하나로 합치세요")
        if not level(i - 1):
            raise ValueError(f"환기구 {name}: 수직 구간(꼭짓점 {i + 1}) 앞 덕트 구간은 수평이어야 합니다")
        if i + 1 < nseg:
            if not level(i + 1):
                raise ValueError(f"환기구 {name}: 수직 구간(꼭짓점 {i + 2}) 뒤 덕트 구간은 수평이어야 합니다")
            a, b = segs[i - 1], segs[i + 1]
            if abs(a[1] * b[2] - a[2] * b[1]) > 1e-3:
                raise ValueError(f"환기구 {name}: 수직구 위 덕트(꼭짓점 {i + 2}→{i + 3})는 아래 덕트와 평면에서 같은 선"
                                 "(같은 방향 또는 반대 방향)이어야 합니다")
        shafts.append(i)

    # ---- 평면 꺾임 (연속한 덕트 구간 사이)
    turns = [0.0] * len(vs)
    corners = []
    for i in range(1, nseg):
        if segs[i - 1][0] != "H" or segs[i][0] != "H":
            continue
        (_, ax, ay, _), (_, bx, by, _) = segs[i - 1], segs[i]
        d = math.atan2(ax * by - ay * bx, ax * bx + ay * by)
        if abs(d) < _COLLINEAR:
            continue
        if abs(math.degrees(d)) > MAX_TURN_DEG + 1e-9:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i + 1} 의 꺾임각({abs(math.degrees(d)):.1f}°)이 {MAX_TURN_DEG:g}° 를 넘습니다")
        if not (level(i - 1) and level(i)):
            raise ValueError(f"환기구 {name}: 꺾이는 꼭짓점 {i + 1} 앞뒤 구간은 수평이어야 합니다 "
                             "(경사 시작점은 일직선 위 꼭짓점으로 따로 넣으세요)")
        turns[i] = d
        corners.append(i)

    # ---- 단면
    a, b, H = spec.half_in, spec.half_out, spec.cell_height
    ft, rt, wt, D = spec.floor_t, spec.roof_t, spec.wall_t, spec.depth
    cells, mids, solid = spec.cell_ranges(), spec.mid_ranges(), spec.solid_ranges()
    hw, hh = spec.haunch_w, spec.haunch_h
    haunches = []
    if hw > 0 and hh > 0:
        for c0, c1 in cells:
            haunches += [[(c0, H - hh), (c0, H), (c0 + hw, H)], [(c1, H - hh), (c1 - hw, H), (c1, H)]]
    last_is_shaft = segs[-1][0] == "V"

    if at_end:
        ledge, wider = _end_ledge(cfg, k, spec.wall)
    else:
        ledge = lower_ledge(st, k, cfg, side, vs[0].s)        # 아래층 벽 턱 위는 첫 덕트 바닥 슬래브를 빼고 벽 상단이 바닥 (겹침 제거)
        wider = upper_wider(cfg, k, side, vs[0].s)
    if k > 1 and st.section == "shaft":
        from shafts.shaft_layout import circular_floor
        ledge = 0.0 if circular_floor(cfg, k - 1) else ledge      # 원형 층에는 박스 벽이 없음
    if wider and st.floor_level(k) + spec.cell_height + spec.roof_t > st.floor_level(k + 1) + 1e-6:
        raise ValueError(f"환기구 {name}: 위층({st.level_name(k + 1)}) 외벽(구조물 확폭·층별 길이)이 더 바깥이라 덕트 천장 슬래브와 겹칩니다")
    if ledge > 0 and segs[0][3] <= ledge + 1e-6:
        raise ValueError(f"환기구 {name}: 첫 구간({segs[0][3]:.3f}m)이 아래층 외벽 턱({ledge:g}m)에 비해 너무 짧습니다")
    elements: dict = {}

    def add(code, kind, piece):
        elements.setdefault(code, VentElementLayout(code, kind)).pieces.append(piece)

    lt, le = spec.lean_t, spec.lean_ext
    chamber = None
    run = 0
    for i, sg in enumerate(segs):
        if sg[0] != "H":
            continue
        if i == 0 or i in corners or segs[i - 1][0] == "V":
            run += 1
        _, ux, uy, L = sg
        p, q = vs[i], vs[i + 1]
        slope = (q.z - p.z) / L
        after_shaft = i > 0 and segs[i - 1][0] == "V"
        before_shaft = i + 1 < nseg and segs[i + 1][0] == "V"
        last = i == nseg - 1
        a0 = -D / 2.0 if after_shaft else 0.0
        a1 = L + D / 2.0 if before_shaft else L
        tp = 0.0 if after_shaft else math.tan(turns[i] / 2.0)
        tn = 0.0 if (before_shaft or last) else math.tan(turns[i + 1] / 2.0)
        roof_hole = [(L - D / 2.0, L + D / 2.0)] if before_shaft else []
        floor_hole = [(-D / 2.0, D / 2.0)] if after_shaft else []
        free_lo = D / 2.0 + wt if after_shaft else a0                 # 수직구 벽이 차지하지 않는 덕트 구간
        free_hi = L - D / 2.0 - wt if before_shaft else a1
        if (after_shaft or before_shaft) and free_hi < free_lo - _EPS:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i + 1}→{i + 2} 덕트 구간({L:.3f}m)이 수직구에 비해 너무 짧습니다")
        if L <= b * abs(tp + tn) + 1e-6:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i + 1}→{i + 2} 구간({L:.3f}m)이 꺾임부 연귀 접합에 비해 너무 짧습니다")
        dcode = f"D{run}"

        def piece(lo, hi, sect, first_ks=True, last_ke=True):
            return BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=sect, z0=p.z + slope * lo, slope=slope,
                            ks=tp if (first_ks and abs(lo - a0) < _EPS) else 0.0,
                            ke=-tn if (last_ke and abs(hi - a1) < _EPS) else 0.0, local={"seg": i, "run": run})

        def strips(kind, code, d0, d1, hole, start=a0):
            """슬래브: 구멍 구간 밖은 전체 폭, 구멍 구간에서는 벽 위 띠만. start = 슬래브 시작 (아래층 벽 턱이면 뒤로)"""
            for lo, hi in _subtract(start, a1, hole):
                add(code, kind, piece(lo, hi, _rect(-b, b, d0, d1)))
            for lo, hi in hole:
                for v0, v1 in solid:
                    add(code, kind, piece(lo, hi, _rect(v0, v1, d0, d1)))

        if tw is not None and last:                                   # 끝 탑이 서는 덕트 (넓힘·끝 벽·천장 칸 개구부 포함)
            chamber = _chamber(name, spec, tw, L, a0, tp, ledge if i == 0 else a0)
            for code, kind, r, d0, d1 in chamber.boxes:
                add(f"{dcode}_{code}", kind, piece(r[0], r[1], _rect(r[2], r[3], d0, d1), last_ke=False))
            for lo, hi, sect in chamber.haunches:
                add(f"{dcode}_ROOF", VentPartKind.ROOF, piece(lo, hi, sect, last_ke=False))
            continue
        if lt > 0 and not any(j < i for j in shafts):                 # 버림 콘크리트 (첫 수직구 앞까지)
            add(f"{dcode}_LEAN", VentPartKind.LEAN, piece(ledge if i == 0 else a0, a1 + (wt + le if before_shaft else 0.0),
                                                          _rect(-b - le, b + le, -ft - lt, -ft)))
        strips(VentPartKind.FLOOR, f"{dcode}_FLOOR", -ft, 0.0, floor_hole, ledge if i == 0 else a0)
        strips(VentPartKind.ROOF, f"{dcode}_ROOF", H, H + rt, roof_hole)
        add(f"{dcode}_WALL_L", VentPartKind.WALL, piece(a0, a1, _rect(a, b, 0.0, H)))      # L = 진행방향 왼쪽(+v)
        add(f"{dcode}_WALL_R", VentPartKind.WALL, piece(a0, a1, _rect(-b, -a, 0.0, H)))
        for m, (v0, v1) in enumerate(mids, start=1):
            add(f"{dcode}_MID{m}", VentPartKind.MID_WALL, piece(a0, a1, _rect(v0, v1, 0.0, H)))
        h_hi = a1 - (spec.grill_t if last and not last_is_shaft else 0.0)            # 덕트 끝 그릴 자리는 헌치 없음
        for lo, hi in _subtract(a0, h_hi, roof_hole):
            for sect in haunches:
                add(f"{dcode}_ROOF", VentPartKind.ROOF, piece(lo, hi, sect, last_ke=hi >= a1 - _EPS))
        if after_shaft:
            add(f"{dcode}_END_S", VentPartKind.END_WALL, piece(a0 - wt, a0, _rect(-b, b, -ft, H + rt)))
        if before_shaft:
            add(f"{dcode}_END_E", VentPartKind.END_WALL, piece(a1, a1 + wt, _rect(-b, b, -ft, H + rt)))

    # ---- 수직구
    for j, i in enumerate(shafts, start=1):
        _, ux, uy, L = segs[i - 1]
        v = vs[i]
        z_bot = v.z + H + rt                                    # 아래 덕트 천장 상면
        z_top = vs[i + 1].z - (0.0 if i + 1 == nseg else ft)    # 마지막이면 그릴 윗면, 아니면 위 덕트 바닥 하면
        if z_top <= z_bot + _EPS:
            raise ValueError(f"환기구 {name}: 수직 구간(꼭짓점 {i + 1}→{i + 2})이 너무 낮습니다 "
                             f"(수직구 바닥 {z_bot:.3f} ≥ 위 끝 {z_top:.3f}; 덕트 높이 + 천장" + ("" if i + 1 == nseg else " + 바닥") + " 두께 이상 올라가야 함)")
        h = z_top - z_bot

        def box(lo, hi, v0, v1, z0=z_bot, height=h, seg=i):
            return BoxPiece(ox=v.x, oy=v.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=_rect(v0, v1, 0.0, height), z0=z0,
                            local={"seg": seg, "shaft": j})
        code = f"V{j}"
        add(f"{code}_WALL_B", VentPartKind.SHAFT_WALL, box(-D / 2.0 - wt, -D / 2.0, -b, b))     # 뒤 (아래 덕트 쪽)
        add(f"{code}_WALL_F", VentPartKind.SHAFT_WALL, box(D / 2.0, D / 2.0 + wt, -b, b))       # 앞 (아래 덕트 진행 쪽)
        add(f"{code}_WALL_L", VentPartKind.SHAFT_WALL, box(-D / 2.0, D / 2.0, a, b))
        add(f"{code}_WALL_R", VentPartKind.SHAFT_WALL, box(-D / 2.0, D / 2.0, -b, -a))
        for m, (v0, v1) in enumerate(mids, start=1):
            add(f"{code}_MID{m}", VentPartKind.SHAFT_WALL, box(-D / 2.0, D / 2.0, v0, v1))

    # ---- 그릴 (경로 마지막 끝면, 칸마다)
    g, fw, bw, gap = spec.grill_t, spec.grill_frame, spec.grill_bar, spec.grill_gap
    grills = []
    if tw is not None:
        i = nseg - 1
        _, ux, uy, _ = segs[i]
        p = vs[i]
        zr, top = p.z + H + rt, top_el
        if top - zr < (g if tw.grill else 0.0) + 0.1:
            raise ValueError(f"환기구 {name}: 끝 탑 윗면(EL {top:.3f})이 덕트 천장 상면(EL {zr:.3f})보다 높아야 합니다 (지표 EL·지상 돌출 확인)")

        def tbox(r, z0, z1, **kw):
            return BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=r[0], a1=r[1], sect=_rect(r[2], r[3], 0.0, z1 - z0), z0=z0,
                            local={"seg": i, **kw})
        for code, piece_ in _tower_walls(chamber.cells, tw, ground, zr, top, tbox, (p.x, p.y, ux, uy, i)):
            add(code, VentPartKind.TOWER_WALL, piece_)
        for c, (u0, u1, c0, c1) in enumerate(chamber.cells if tw.grill else [], start=1):
            bars = [(u0, u1, c0, c0 + fw), (u0, u1, c1 - fw, c1), (u0, u0 + fw, c0 + fw, c1 - fw), (u1 - fw, u1, c0 + fw, c1 - fw)]
            bars += [(u0 + fw, u1 - fw, s0, s1) for s0, s1 in _bars(c0 + fw, c1 - fw, bw, gap)]
            grills.append(VentElementLayout(f"GRILL{c}", VentPartKind.GRILL, [tbox(r, top - g, top, grill=c) for r in bars]))
    elif last_is_shaft:
        i = nseg - 1
        _, ux, uy, _ = segs[i - 1]
        v = vs[i]
        z0 = vs[-1].z - g
        u0, u1 = -D / 2.0, D / 2.0
        for c, (c0, c1) in enumerate(cells, start=1):
            el = VentElementLayout(f"GRILL{c}", VentPartKind.GRILL)

            def gbox(lo, hi, v0, v1):
                return BoxPiece(ox=v.x, oy=v.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=_rect(v0, v1, 0.0, g), z0=z0,
                                local={"seg": i, "grill": c})
            el.pieces += [gbox(u0, u1, c0, c0 + fw), gbox(u0, u1, c1 - fw, c1),                 # 테두리 (u 방향 2개)
                          gbox(u0, u0 + fw, c0 + fw, c1 - fw), gbox(u1 - fw, u1, c0 + fw, c1 - fw)]
            el.pieces += [gbox(u0 + fw, u1 - fw, s0, s1) for s0, s1 in _bars(c0 + fw, c1 - fw, bw, gap)]   # 살 (u 방향)
            grills.append(el)
    else:
        i = nseg - 1
        _, ux, uy, L = segs[i]
        p, q = vs[i], vs[i + 1]
        slope = (q.z - p.z) / L
        lo, hi = L - g, L
        for c, (c0, c1) in enumerate(cells, start=1):
            el = VentElementLayout(f"GRILL{c}", VentPartKind.GRILL)

            def gpiece(v0, v1, d0, d1):
                return BoxPiece(ox=p.x, oy=p.y, ux=ux, uy=uy, a0=lo, a1=hi, sect=_rect(v0, v1, d0, d1),
                                z0=p.z + slope * lo, slope=slope, local={"seg": i, "grill": c})
            el.pieces += [gpiece(c0, c0 + fw, 0.0, H), gpiece(c1 - fw, c1, 0.0, H),            # 테두리 (연직 2개)
                          gpiece(c0 + fw, c1 - fw, 0.0, fw), gpiece(c0 + fw, c1 - fw, H - fw, H)]
            el.pieces += [gpiece(s0, s1, fw, H - fw) for s0, s1 in _bars(c0 + fw, c1 - fw, bw, gap)]   # 살 (연직)
            grills.append(el)

    # ---- 본체 측벽 칸별 오프닝 (첫 구간이 측벽에 직각: v = −side·(s − s0))
    s0, fl = vs[0].s, st.floor_level(k)
    openings, ends = [], []
    for n, (c0, c1) in enumerate(cells, start=1):
        if at_end:                                          # 단부벽: v = 진행방향 왼쪽 (종점 +t, 시점 −t)
            ta, tb = sorted(vs[0].t + (c if spec.wall == END else -c) for c in (c0, c1))
            ends.append((f"{name}_C{n}", k, "END" if spec.wall == END else "START", ta, tb, fl, fl + H, "VENT_DUCT"))
            continue
        sa, sb = sorted((s0 - side * c0, s0 - side * c1))
        openings.append((f"{name}_C{n}", k, side, sa, sb, fl, fl + H, "VENT_DUCT"))
    return VentLayout(name=name, spec=spec, floor=k, side=side, vertices=vs, z_floor=e0, elements=list(elements.values()),
                      grills=grills, wall_openings=openings, corners=corners, shafts=shafts,
                      grill_at_shaft=last_is_shaft or tw is not None, end_openings=ends)


# ====================================================================== 끝 탑
@dataclass
class _Chamber:
    boxes: list                  # [(코드, 종류, (u0, u1, v0, v1), d0, d1)] 덕트 부재 (d = 바닥 상면 기준 높이)
    haunches: list               # [(u0, u1, 단면)]
    cells: list                  # 탑 칸 [(u0, u1, v0, v1)]


def _spans(sizes, part, start) -> list:
    out = []
    for w in sizes:
        out.append((start, start + w))
        start += w + part
    return out


def _chamber(name, spec, tw, L, a0, tp, start) -> _Chamber:
    """끝 탑이 서는 마지막 덕트 구간 (u = 구간 시작에서, 내공 끝 L). tp = 시작 꺾임 연귀, start = 바닥 슬래브 시작 (아래층 벽 턱)"""
    K = VentPartKind
    a, b, H, ft, rt, wt = spec.half_in, spec.half_out, spec.cell_height, spec.floor_t, spec.roof_t, spec.wall_t
    lt, le = spec.lean_t, spec.lean_ext
    sg = {"left": 1, "right": -1}.get(tw.align, 0)
    e = tw.wide
    vlo, vhi = -a - (e if sg < 0 else 0.0), a + (e if sg > 0 else 0.0)       # 끝 부분 내공
    uc = L - tw.length
    v0 = vhi - tw.width if sg > 0 else vlo if sg < 0 else -tw.width / 2.0
    cells = [(*x, *y) for x in _spans(tw.cells_u, tw.part_t, uc) for y in _spans(tw.cells_v, tw.part_t, v0)]
    if v0 < vlo - _EPS or v0 + tw.width > vhi + _EPS:
        raise ValueError(f"환기구 {name}: 끝 탑 칸 폭({tw.width:g}m)이 덕트 내공 폭({vhi - vlo:g}m)보다 넓습니다")
    uw = (uc if tw.wide_len is None else L - tw.wide_len) if e > 0 else L     # 넓어진 내공의 시작
    us = uw - wt if e > 0 else L                                            # 넓어진 외곽의 시작
    m = b * abs(tp)                                                         # 시작 연귀가 차지하는 길이
    if e > 0 and us < a0 + m - _EPS:
        raise ValueError(f"환기구 {name}: 마지막 구간({L:.3f}m)이 덕트 넓힘(길이 {L - uw:g}m + 벽 {wt:g}m)보다 짧습니다"
                         + (" (꺾임부 연귀 포함)" if m > _EPS else ""))
    if e > 0 and uc < uw - _EPS and (v0 < -a - _EPS or v0 + tw.width > a + _EPS):
        raise ValueError(f"환기구 {name}: 끝 탑 칸(길이 {tw.length:g}m)이 덕트를 넓힌 길이({L - uw:g}m)보다 깁니다")
    if uc - tw.wall_t < a0 + m - _EPS:
        raise ValueError(f"환기구 {name}: 마지막 구간({L:.3f}m)이 끝 탑(칸 {tw.length:g}m + 벽 {tw.wall_t:g}m)보다 짧습니다"
                         + (" (꺾임부 연귀 포함)" if m > _EPS else ""))
    out = (us if e > 0 else a0, L + wt, vlo - wt, vhi + wt)                  # 끝 부분 덕트 외곽: 탑 벽이 그 위에 서야 함
    t = (uc - tw.wall_t, L + tw.wall_t, v0 - tw.wall_t, v0 + tw.width + tw.wall_t)
    narrow = (a0, L, -b, b)
    ok = t[1] <= out[1] + _EPS and t[2] >= out[2] - _EPS and t[3] <= out[3] + _EPS
    if ok and t[0] < out[0] - _EPS:
        ok = t[2] >= narrow[2] - _EPS and t[3] <= narrow[3] + _EPS
    if not ok:
        raise ValueError(f"환기구 {name}: 끝 탑 둘레 벽({tw.wall_t:g}m)이 덕트 외곽 밖으로 나갑니다 (탑 벽 두께·자리·넓힘 확인)")

    def plan(beg, x, end):
        """슬래브·버림 평면: 좁은 부분 + 넓어진 부분 (x = 외곽 밖으로 내민 폭)"""
        cut = max(us - x, beg + (b + x) * abs(tp)) if e > 0 else end
        rs = [(beg, cut, -b - x, b + x)] if cut - beg > _EPS else []
        return rs + ([(cut, end, out[2] - x, out[3] + x)] if end - cut > _EPS else [])
    boxes = [("FLOOR", K.FLOOR, r, -ft, 0.0) for r in plan(start, 0.0, L)]
    if lt > 0:
        boxes += [("LEAN", K.LEAN, r, -ft - lt, -ft) for r in plan(start, le, L + wt + le)]
    for r in plan(a0, 0.0, L):
        boxes += [("ROOF", K.ROOF, q, H, H + rt) for q in subtract_rects(r, cells)]
    haunches = []
    for side, code in ((1, "WALL_L"), (-1, "WALL_R")):
        spans = [(a0, uw, a), (uw, L, a + e)] if e > 0 and side == sg else [(a0, L, a)]
        for u0, u1, f in spans:
            if u1 - u0 <= _EPS:
                continue
            boxes.append((code, K.WALL, (u0, u1, *sorted((side * f, side * (f + wt)))), 0.0, H))
            if spec.haunch_w > 0 and spec.haunch_h > 0:           # 칸이 그 벽에 붙은 구간은 헌치 없음 (개구부를 막지 않게)
                w = sorted((side * f, side * (f - spec.haunch_w)))
                over = [(uc, L)] if v0 < w[1] - _EPS and v0 + tw.width > w[0] + _EPS else []
                sect = [(side * f, H - spec.haunch_h), (side * f, H), (side * (f - spec.haunch_w), H)]
                haunches += [(x0, x1, sect if side < 0 else [sect[0], sect[2], sect[1]]) for x0, x1 in _subtract(u0, u1, over)]
    if e > 0:
        boxes.append(("STEP", K.WALL, (us, uw, *sorted((sg * b, sg * (b + e)))), 0.0, H))
    boxes.append(("END_E", K.END_WALL, (L, L + wt, vlo - wt, vhi + wt), -ft, H + rt))
    return _Chamber(boxes, haunches, cells)


def _tower_walls(cells, tw, G, zr, top, tbox, axes):
    """탑 벽 [(코드, BoxPiece)]: 둘레 벽(지표 부근은 얇게, 사이는 네 모서리 연귀 쐐기) + 칸 사이 벽"""
    r = (min(c[0] for c in cells), max(c[1] for c in cells), min(c[2] for c in cells), max(c[3] for c in cells))
    wt, tt = tw.wall_t, tw.top_wall_t
    z1 = min(G - tw.thin_depth, top)
    z0 = z1 - tw.taper_h
    if tt is None or tt >= wt - 1e-9:
        bands = [(zr, top, wt)]
    elif z0 <= zr + _EPS:                                       # 토피가 얕음: 처음부터 얇은 벽
        bands = [(zr, top, tt)]
    else:
        bands = [(zr, z0, wt), (z1, top, tt)]
    out = []
    for lo, hi, t in bands:
        if hi - lo > _EPS:
            out += [("T_WALL_B", tbox((r[0] - t, r[0], r[2] - t, r[3] + t), lo, hi)), ("T_WALL_F", tbox((r[1], r[1] + t, r[2] - t, r[3] + t), lo, hi)),
                    ("T_WALL_L", tbox((r[0], r[1], r[3], r[3] + t), lo, hi)), ("T_WALL_R", tbox((r[0], r[1], r[2] - t, r[2]), lo, hi))]
    if len(bands) == 2 and z1 - z0 > _EPS:
        px, py, ux, uy, seg = axes
        vx, vy = -uy, ux

        def wedge(u, v, dx, dy, length, sg):                    # (u, v) = 안쪽 면 시작 모서리, 축 (dx, dy) = (u, v) 방향, 바깥 = 축의 왼쪽 × sg
            s = [(0.0, 0.0), (sg * wt, 0.0), (sg * tt, z1 - z0), (0.0, z1 - z0)]
            return BoxPiece(ox=px + u * ux + v * vx, oy=py + u * uy + v * vy, ux=dx * ux + dy * vx, uy=dx * uy + dy * vy, a0=0.0, a1=length,
                            sect=s if sg > 0 else s[::-1], z0=z0, ks=-sg, ke=sg, local={"seg": seg})
        du, dv = r[1] - r[0], r[3] - r[2]
        out += [("T_WALL_L", wedge(r[0], r[3], 1, 0, du, 1)), ("T_WALL_R", wedge(r[0], r[2], 1, 0, du, -1)),
                ("T_WALL_B", wedge(r[0], r[2], 0, 1, dv, 1)), ("T_WALL_F", wedge(r[1], r[2], 0, 1, dv, -1))]
    return out + [("T_MID", tbox(q, zr, top)) for q in subtract_rects(r, cells) if len(cells) > 1]
