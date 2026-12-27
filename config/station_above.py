"""수직구 위에 얹힌 정거장(개착 대합실)까지 오르는 설비 (사용자 지정: 에스컬레이터·엘리베이터·계단이 위 정거장 바닥까지 — 실무 주 출입수직구).

수직구 A 의 꼭대기(높이 H)에 다른 개착 정거장 B 의 바닥 슬래브 하면이 2cm 안으로 닿으면(A 가운데 점에서) B 를 A 의 '위 정거장'으로 봄:
- A 쪽: 가상의 한 층 F = 층수 + 1 (`StationParameters.upper` = UpperFloor, 바닥 = B 최하층 FL, 그 아래 슬래브 = B 바닥 슬래브).
  에스컬레이터·계단은 시작 층 = 최상층, U자 계단·엘리베이터는 끝 층 = F 로 입력. 도착 높이 = B 바닥 마감면 (`Above.finish_at`).
- B 쪽: `guests(B)` = A 설비가 B 바닥층에 내는 것을 B 좌표로 옮긴 것 — 바닥 슬래브 오프닝(all_openings 에 더함 → 슬래브·바닥 마감·기둥/실
  검사가 그대로), 난간을 둘 오프닝, 점자블록, 승강로(벽 마감·천장), U자 계단 계단실·부속실(자동 실).
- 사각형 부재를 그대로 옮기므로 두 정거장 축이 나란하거나 직각이어야 함(직접 입력한 단순 개구부는 아무 각도 — 다각형 induced_slab).
검증 순서: B 의 손님은 A 배치가 끝나야 나오므로 B 검증이 A 를 먼저 검증(`prepare_below`). A 가 보는 B 마감은 손님이 없는 사본(`plain`)에서.
"""
import dataclasses
import math

from config.layout_cache import ATTR, cached_layout

TOL = 0.02
ANGLE_TOL = 5e-4                 # 축이 나란함·직각 판정 (rad)
EDGE_DIR = {"S0": (-1, 0), "S1": (1, 0), "T0": (0, -1), "T1": (0, 1)}


@dataclasses.dataclass
class UpperFloor:
    """위 정거장 최하층 = 수직구의 한 층 위 (높이는 수직구 FL 기준)"""
    slab_t: float                # 수직구 꼭대기 ~ 위 정거장 FL (= 위 정거장 바닥 슬래브 두께)
    clear_h: float               # 위 정거장 최하층 내공 높이
    over_t: float                # 그 위 슬래브 두께
    name: str                    # 층 이름 (위 정거장 이름)
    roof: bool = False           # 지붕 위 출입구 중층 (roofexits/): slab_t = 천장 슬래브 상면 ~ 중층 상면, 뚫는 슬래브는 천장 슬래브


class Above:
    """수직구 A ↔ 위 정거장 B 좌표 변환과 B 바닥층 조회 (배치 함수가 A 좌표로 물음)"""

    def __init__(self, A, B, label: str, angle: float, problem: str = ""):
        self.lower, self.cfg, self.name, self.problem = A, B, label, problem
        L = A.station.length
        k = round(angle / (math.pi / 2.0))
        self.c, self.n = ((1, 0), (0, 1), (-1, 0), (0, -1))[k % 4]     # A 의 s 축 = B 좌표 (c, n)
        self.turns = k % 4
        self.mid = (L / 2.0, 0.0)
        # 1µm 로 맞춤: 칸막이벽 선(1e-6 반올림)과 개구부 변이 두 정거장 좌표에서 똑같이 맞닿게
        self.org = tuple(round(v, 6) for v in B.to_station(*A.to_world(*self.mid), extend=True))
        self._plain = None

    # ---------- 좌표 ----------
    def to_b(self, s, t):
        x, y = s - self.mid[0], t - self.mid[1]
        return self.org[0] + self.c * x - self.n * y, self.org[1] + self.n * x + self.c * y

    def to_a(self, s, t):
        x, y = s - self.org[0], t - self.org[1]
        return self.mid[0] + self.c * x + self.n * y, self.mid[1] - self.n * x + self.c * y

    @staticmethod
    def _box(f, rect):
        (a, b), (c, d) = f(rect[0], rect[2]), f(rect[1], rect[3])
        r = [round(v, 7) for v in (min(a, c), max(a, c), min(b, d), max(b, d))]
        return tuple(r)

    def rect_b(self, rect):
        return self._box(self.to_b, rect)

    def rect_a(self, rect):
        return self._box(self.to_a, rect)

    def dir_b(self, d):
        return self.c * d[0] - self.n * d[1], self.n * d[0] + self.c * d[1]

    # ---------- B 바닥층 조회 ----------
    @property
    def plain(self):
        """손님(자동 실)이 없는 B 사본 — 실 경계만 내공면에 붙임 (마감 높이 조회용, 배치 캐시 켬)"""
        if self._plain is None:
            from rooms.room_spec import snap_rooms_to_clear
            b = dataclasses.replace(self.cfg, rooms=[r for r in self.cfg.rooms if not getattr(r, "auto", "")], linked=[])
            b.rooms = snap_rooms_to_clear(b.rooms, b.station, b.room_settings, b)
            setattr(b, ATTR, {})
            self._plain = b
        return self._plain

    def finish_at(self, s, t):
        """그 자리 B 바닥층 실의 마감 종류 (마감 끔·실 없음 = None)"""
        from finishes.finish_clear import room_finish_at
        return room_finish_at(self.plain, 1, *self.to_b(s, t))

    def ffl_at(self, s, t) -> float:
        from finishes.finish_layout import floor_ffl_at
        return floor_ffl_at(self.plain, 1, *self.to_b(s, t))

    def contains(self, rect, tol=1e-6) -> bool:
        from config.widening import clear_contains_rect
        return clear_contains_rect(self.cfg, 1, self.rect_b(rect), tol)

    def inner(self, side: int) -> float:
        """A 좌표에서 B 내공면까지 |t| (side 쪽, 내공 사각형 — 구조물 확폭은 보지 않음)"""
        st = self.cfg.station
        r = self.rect_a((0.0, st.length, -st.width / 2.0, st.width / 2.0))
        return r[3] if side > 0 else -r[2]


def _base(cfg, s) -> float:
    return cfg.lv(s) - cfg.station.offset


def find_above(A, stations, label):
    """수직구 A 꼭대기에 바닥 슬래브 하면이 닿는 개착 정거장 → Above (없으면 None)"""
    ast = A.station
    if ast.section != "shaft":
        return None
    from shafts.shaft_layout import center
    c = ast.length / 2.0
    for B in stations:
        bst = B.station
        if B is A or bst.section != "box":
            continue
        try:
            sb, tb = B.to_station(*A.to_world(*center(A)))
        except ValueError:
            continue
        if not (0.0 <= sb <= bst.length and abs(tb) <= bst.width / 2.0):
            continue
        top = _base(A, c) + ast.height
        fl = _base(B, sb)
        if abs(top - (fl - bst.floor_t)) > TOL:
            continue
        d = A.theta_at(c) - B.theta_at(sb)
        off = d - round(d / (math.pi / 2.0)) * (math.pi / 2.0)
        problem = ""
        if not B.align.is_straight:
            problem = f"위 정거장 {label(B)} 의 선형이 곡선이라 수직구 설비를 올릴 수 없습니다 (직선이어야 함)"
        elif abs(off) > ANGLE_TOL:
            problem = (f"위 정거장 {label(B)} 의 축이 수직구 축과 나란하거나 직각이어야 합니다 "
                       f"(지금 {math.degrees(off):+.3f}° 어긋남 — 수직구 선형 방향을 맞추세요)")
        elif B.platform.exists:
            problem = f"위 정거장 {label(B)} 의 최하층에 승강장이 있어 수직구 설비를 올릴 수 없습니다 (승강장 슬래브 두께를 0 으로)"
        elif ast.roof_t > 0:
            problem = "수직구 천장 슬래브가 있으면 위 정거장까지 설비를 올릴 수 없습니다 (천장 슬래브 두께를 0 으로)"
        ast.upper = UpperFloor(slab_t=round(fl - top, 6), clear_h=bst.clear_height(1), over_t=bst.slab_above_t(1), name=label(B))
        return Above(A, B, label(B), d, problem)
    return None


def link_above(stations, label):
    """정거장마다 위 정거장(above)·아래 수직구(below) 를 정함 — apply_links 가 맨 앞에서"""
    for c in stations:
        c.above, c.below, c._ready = None, [], False
        c.station.upper = None
        c._label = label(c)
    for A in stations:
        A.above = find_above(A, stations, label)
        if A.above is not None:
            A.above.cfg.below.append(A)


def climbing(cfg) -> list:
    """위 정거장까지 오르는 설비 이름표 (없으면 빈 목록)"""
    n = cfg.station.floors
    is_ = lambda v: isinstance(v, int) and not isinstance(v, bool)
    return ([f"에스컬레이터 {sp.name}".strip() for sp in cfg.escalators if is_(sp.lower_floor) and sp.lower_floor == n]
            + [f"계단 {sp.name}".strip() for sp in cfg.stairs if is_(sp.lower_floor) and sp.lower_floor == n]
            + [f"U자 계단 {sp.name}".strip() for sp in cfg.ustairs if sp.surface is None and is_(sp.upper_floor) and sp.upper_floor == n + 1]
            + [f"엘리베이터 {sp.name}".strip() for sp in cfg.elevators if is_(sp.upper_floor) and sp.upper_floor == n + 1])


def check_above(cfg):
    """위 정거장까지 오르는 설비가 있으면: 위 정거장이 있고, 옮길 수 있는 자리(축·승강장·천장 슬래브)인지"""
    if cfg.station.section != "shaft":
        return
    names = climbing(cfg)
    if not names:
        return
    if cfg.above is None:
        n = cfg.station.floors
        raise ValueError(f"{names[0]}: 도착 층 {n + 1} 이(가) 범위(1 ~ {n})를 벗어납니다 — 위 정거장까지 올리려면 정거장 줄에서 개착 정거장을 붙이고, "
                         "그 바닥 슬래브 하면을 수직구 꼭대기 높이에 맞추세요")
    if cfg.above.problem:
        raise ValueError(f"{names[0]}: {cfg.above.problem}")


def prepare_below(cfg):
    """아래 수직구를 먼저 검증 (손님은 수직구 배치 결과에서 나옴)"""
    for A in cfg.below:
        if not A._ready:
            try:
                A.validate()
            except ValueError as e:
                raise ValueError(f"정거장 {A._label}: {e}") from None


@dataclasses.dataclass
class GuestShaft:
    """위 정거장 바닥층에 솟은 수직구 엘리베이터 승강로 (ElevatorLayout 처럼: 바닥층 하나)"""
    name: str
    rect: tuple
    door_openings: list          # [(이름, 벽 코드, 층, 사각형, z0, z1)] 절대 표고
    spec: object
    lower_floor: int = 1
    upper_floor: int = 1

    def outer_rect(self) -> tuple:
        return self.rect


@dataclasses.dataclass
class _ShaftSpec:
    s_center: float
    t_center: float
    shaft: str


@dataclasses.dataclass
class Guests:
    openings: list = dataclasses.field(default_factory=list)       # OpeningSpec (바닥 슬래브 = 번호 0)
    rails: list = dataclasses.field(default_factory=list)          # [(OpeningSpec, 도착 쪽 변 | None, 에스컬레이터인가)]
    tactile: list = dataclasses.field(default_factory=list)        # [(출처, 사각형)]
    tactile_holes: list = dataclasses.field(default_factory=list)  # 난간 기둥 자리
    shafts: list = dataclasses.field(default_factory=list)         # GuestShaft
    rooms: list = dataclasses.field(default_factory=list)          # RoomSpec (자동 실)
    blocks: list = dataclasses.field(default_factory=list)         # [(이름, 사각형, z0, z1)] 개구부 밖 바닥에 서는 부재 (비품이 피함, FL 기준)


@cached_layout("guests")
def guests(cfg) -> Guests:
    """아래 수직구(cfg.below)에서 이 정거장 바닥층까지 올라온 설비 (이 정거장 좌표)"""
    from escalators.escalator_share import unique
    out = Guests()
    for A in cfg.below:
        up = A.above
        if up.problem:
            continue
        n, F = A.station.floors, A.station.floors + 1
        moved = {}
        for op in unique([o for o in A.all_openings() if n in o.slabs]):
            s0, s1, t0, t1 = up.rect_b((op.s_start, op.s_end, op.t_lo, op.t_hi))
            new = dataclasses.replace(op, s_start=s0, length=round(s1 - s0, 7), t_center=(t0 + t1) / 2.0, width=round(t1 - t0, 7),
                                      slabs=[0], name=f"{A._label}_{op.name or op.kind.label}")
            moved[id(op)] = new
            out.openings.append(new)

        def rail(lay, arrive, esc):
            op = lay.opening
            if n not in op.slabs or any(r[0] is moved[id(op)] for r in out.rails):
                return
            d = up.dir_b(EDGE_DIR["S0" if abs(arrive - op.s_start) < abs(arrive - op.s_end) else "S1"])
            out.rails.append((moved[id(op)], next(k for k, v in EDGE_DIR.items() if v == d), esc))
        for lay in A.stair_layouts():
            rail(lay, lay.s_at(lay.length), False)
        for lay in A.escalator_layouts():
            rail(lay, lay.s_at(lay.u_range[1]), True)
        for lay in A.elevator_layouts():
            if lay.upper_floor != F:
                continue
            rect = up.rect_b(lay.outer_rect())
            sc, tc = up.to_b(lay.spec.s_center, lay.spec.t_center)
            doors = [(nm, code, 1, up.rect_b(r), z0, z1) for nm, code, k, r, z0, z1 in lay.door_openings if k == F]
            out.shafts.append(GuestShaft(f"{A._label}_{lay.name}", rect, doors, _ShaftSpec(sc, tc, lay.spec.shaft)))
        fl = A.station.arrive_level(F)
        for lay in A.escalator_layouts():
            r = lay.spec.bollard_d / 2.0
            out.blocks += [(f"에스컬레이터 {lay.name} 볼라드", up.rect_b((b.s - r, b.s + r, b.t - r, b.t + r)), b.z0 - fl,
                            b.z0 - fl + lay.spec.bollard_h) for b in lay.bollards if b.floor == F]
        for lay in A.ustair_layouts():
            if lay.lower_floor == n:
                base = _base(A, lay.spec.s_start) + fl
                out.blocks += [(f"U자 계단 {lay.name} 난간", up.rect_b((x.s0, x.s1, *p.t_range)), x.zb0 - base, x.zt - base)
                               for p in lay.railing if p.group == "GUARD_TOP" for x in p.strips]
        ts = cfg.tactile_settings
        if ts is not None and ts.enabled:
            from tactiles.tactile_layout import _auto_blocks, _ustair_holes
            got = _auto_blocks(A, ts, F, A.stair_layouts(), A.escalator_layouts(), A.elevator_layouts())
            out.tactile += [(f"{A._label}_{src}", up.rect_b(r)) for src, r in got]
            out.tactile_holes += [up.rect_b(r) for r in _ustair_holes(F, A.ustair_layouts())]
        from stairs.ustair_enclosure import ustair_rooms
        out.rooms += [_move_room(up, r) for r in ustair_rooms(A, A.ustair_layouts()) if r.floor == F]
    return out


def _move_room(up, r):
    """A 좌표 자동 실 → B 바닥층 실 (문의 변·중심도 옮김, 경첩은 실 안에서 본 좌우라 그대로)"""
    s0, s1, t0, t1 = up.rect_b((r.s0, r.s1, r.t0, r.t1))
    doors = []
    for d in r.doors:
        ax, sg = d.side[1], 1 if d.side[0] == "+" else -1
        v = up.dir_b((sg, 0) if ax == "s" else (0, sg))
        p = up.to_b(*((r.s1 if sg > 0 else r.s0, d.center) if ax == "s" else (d.center, r.t1 if sg > 0 else r.t0)))
        side = ("+" if sum(v) > 0 else "-") + ("s" if v[0] else "t")
        doors.append(dataclasses.replace(d, side=side, center=round(p[1] if v[0] else p[0], 7)))
    return dataclasses.replace(r, floor=1, s0=s0, s1=s1, t0=t0, t1=t1, doors=doors)


def slab_polys(A, B, sp, name) -> list:
    """축이 어긋난 위 정거장: 수직구 맨 위에 직접 넣은 개구부만 다각형으로 (설비는 check_above 가 막음)"""
    up = A.above
    if up is None or up.cfg is not B or not up.problem or A.station.floors not in sp.slabs:
        return []
    c = [(sp.s_start, sp.t_lo), (sp.s_end, sp.t_lo), (sp.s_end, sp.t_hi), (sp.s_start, sp.t_hi)]
    return [(name, 0, [B.to_station(*A.to_world(s, t)) for s, t in c])]


def check_guests(cfg, items: list):
    """위 정거장 자기 설비(items = [(종류, 배치)], 바닥층에서 오르는 것)가 아래 수직구가 낸 바닥 개구부 위에 서지 않을 것"""
    from openings.decompose import overlap_area
    for op in guests(cfg).openings:
        r = (op.s_start, op.s_end, op.t_lo, op.t_hi)
        for what, lay in items:
            if lay.lower_floor == 1 and overlap_area(r, (*lay.s_range, *lay.t_range)) > 1e-9:
                raise ValueError(f"{what} {lay.name} 이(가) 아래 수직구가 낸 바닥 개구부 {op.name} 위에 놓입니다")
