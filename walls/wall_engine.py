from dataclasses import dataclass

from bim_data.common_bim_data import CommonBIMData
from config.master_config import StationProjectConfig
from tunnels.tunnel_layout import is_tunnel
from config.floor_trim import clip_s, exposed, trimmed
from config.station_cut import cut_parts, has_cut
from config.widening import outer_at, side_wall_traps, specs_for, widened
from helper import prism_member as PM
from walls.rectangular_wall import RectangularWall
from walls.wall_data import WallData
from walls.wall_package import WallPackage
from helper.view_item import ViewItem
from openings import decompose
from openings.opening_data import OpeningData
from openings.opening_kind import OpeningKind
from slabs.slab_piece import SlabPiece
from walls.wall_shape_type import WallRole, WallShapeType


@dataclass
class WallFrameData(CommonBIMData):
    """통로 접합부 측벽 속 보강 부재 (JointSpec.col_w·girder_h·girder_b): 개구부 양옆 기둥 / 위·아래 거더, 깊이 = 벽 두께. piece = RoomPiece"""
    kind: str = "COLUMN"                 # COLUMN | GIRDER
    floor: int = 1
    opening: str = ""
    piece: object = None

    @property
    def volume(self) -> float:
        return self.piece.shape.volume


def _joint_of(cfg, op_name: str):
    """측벽 오프닝 이름 → 통로 접합부 JointSpec (자기 통로의 시작 / 다른 정거장 환승통로의 끝), 아니면 None"""
    owner = getattr(cfg, "_transfer_ends", {}).get(op_name)
    if owner is not None:
        sp = next((x for x in owner[0].transfer_passages if x.name == owner[1]), None)
        return sp.end_joint if sp is not None else None
    lay = next((x for x in cfg.passage_layouts() if x.name == op_name and x.wall_opening), None)
    return lay.spec.start_joint if lay is not None else None


class WallEngine:
    """외벽(좌/우)과 시·종점 마감벽 BIM 객체를 층별로 만들고, 3D DXF / IFC의 단일 데이터 원천이 된다.

    - 벽체는 층별로 분할: 각 층 외벽은 그 층의 층 높이 구간 (바닥 슬래브 상면 ~ 위 슬래브 상면, 최상층은 천장 슬래브 하면까지).
      중간층 바닥 슬래브는 아래층 외벽의 안쪽 면 사이에 놓이므로 층마다 두께가 달라도 겹치거나 비지 않는다
    - 외벽 두께는 층별: 안쪽 면은 내공(±W/2, 0~L)에 고정이고 벽은 그 바깥쪽에 붙으므로 바깥면이 층마다 계단식으로 달라진다
    - 모서리 체적이 겹치지 않도록 측벽은 내공 길이 구간(0 ~ L)만 차지하고, 마감벽이 모서리를 포함한 전폭을 차지
    """

    def __init__(self, config_params: StationProjectConfig):
        self.cfg = config_params
        self.sp = config_params.station
        self.wall_packages: list[WallPackage] = []
        self.frames: list[WallFrameData] = []                    # 통로 접합부 보강 기둥·거더
        self._build_wall_bim_objects()

    # ---------- 공통 ----------
    def level_name(self, floor_n: int) -> str:
        """floor_n: 1 = 최하층"""
        p = self.sp
        return p.level_name(floor_n)

    def z_offsets(self, floor_n: int) -> tuple[float, float]:
        """층 floor_n 벽체의 하단/상단 (바닥 슬래브 상면 기준 상대 높이)"""
        p = self.sp
        top = p.floor_level(floor_n + 1) if floor_n < p.floors else p.height - p.roof_t
        return p.floor_level(floor_n), top

    def wall_corners(self, wall: WallData) -> tuple[float, float, float, float, float, float]:
        """(s0, s1, t0, t1, z_bot(s0), z_bot(s1))"""
        return PM.corners(self.cfg, wall)

    def _wall_defs(self, floor_n: int):
        """층 floor_n 의 (코드, 역할, 계열명, s0, s1, t0, t1) — 안쪽 면(내공)은 고정, 외벽 두께는 그 층의 값만큼 바깥쪽으로.
        확폭(cfg.widenings)이 단부까지 이어지면 마감벽은 그 단부의 넓어진 바깥면까지. 측벽 범위는 확폭이 없을 때의 값
        (확폭이 있으면 측벽은 사다리꼴 조각으로 나뉨 — _widen_sides)"""
        p = self.sp
        hw, wt = p.width / 2.0, p.wall_t_at(floor_n)
        a, e = p.s_clear(floor_n)                          # 층별 길이: 줄인 층은 단부 벽이 그 층 끝에
        o_s = (-outer_at(self.cfg, floor_n, -1, a), outer_at(self.cfg, floor_n, 1, a)) if widened(self.cfg) \
            else (-hw - wt, hw + wt)
        o_e = (-outer_at(self.cfg, floor_n, -1, e), outer_at(self.cfg, floor_n, 1, e)) if widened(self.cfg) \
            else (-hw - wt, hw + wt)
        return [
            ("START", WallRole.START, "콘크리트-마감벽", a - wt, a, *o_s),
            ("L", WallRole.LEFT, "콘크리트-외벽", a, e, -hw - wt, -hw),
            ("R", WallRole.RIGHT, "콘크리트-외벽", a, e, hw, hw + wt),
            ("END", WallRole.END, "콘크리트-마감벽", e, e + wt, *o_e),
        ]

    def _widen_sides(self, package, floor_n: int, z_lo: float, z_hi: float):
        """확폭이 있는 쪽 측벽을 사다리꼴 조각(내공면 ~ 바깥면, 내공 확폭의 사선 벽도 같은 두께)으로 바꿈"""
        for side, role in ((1, WallRole.RIGHT), (-1, WallRole.LEFT)):
            if not specs_for(self.cfg, floor_n, side):
                continue
            wall = next(w for w in package.walls if w.role == role)
            pieces = []
            traps = side_wall_traps(self.cfg, floor_n, side)
            if trimmed(self.cfg):                                   # 층별 길이: 그 층 내공 s 범위만 (+t 쪽 좌표로 잘라 되돌림)
                traps = clip_s(traps, *self.sp.s_clear(floor_n))
            for k, (s0, s1, i0, o0, i1, o1) in enumerate(traps, start=1):
                t0a, t1a, t0b, t1b = (i0, o0, i1, o1) if side > 0 else (-o0, -i0, -o1, -i1)
                dims = self._piece_dims(s0, s1, (t0a + t0b) / 2.0, (t1a + t1b) / 2.0, z_lo, z_hi)
                rect = abs(t0a - t0b) < 1e-9 and abs(t1a - t1b) < 1e-9
                pieces.append(SlabPiece(name=f"{wall.name}_P{k}", trap=None if rect else (t0a, t1a, t0b, t1b), **dims))
            wall.pieces = pieces

    # ---------- 생성 ----------
    def _build_wall_bim_objects(self):
        p = self.sp
        if any(wt <= 0 for wt in p.wall_ts):
            raise ValueError("외벽 두께는 0보다 커야 합니다.")
        if is_tunnel(self.cfg) or self.sp.section == "shaft":    # 터널 단면: 측벽·마감벽 대신 라이닝·단부 막이 (tunnels/tunnel_engine), 수직구: shafts/
            return

        for floor_n in range(1, p.floors + 1):
            level = self.level_name(floor_n)
            package = WallPackage(level=level, package_id=f"PKG_{level}_WALLS")
            z_lo, z_hi = self.z_offsets(floor_n)
            if z_hi - z_lo <= 0:
                raise ValueError(f"{level} 벽체 높이가 0 이하입니다. 층 높이/슬래브 두께를 확인하세요.")

            for code, role, family, s0, s1, t0, t1 in self._wall_defs(floor_n):
                lv0, lv1 = self.cfg.lv(s0) - p.offset, self.cfg.lv(s1) - p.offset
                shape = RectangularWall(
                    wall_type=WallShapeType.RECTANGLE,
                    length=s1 - s0, width=t1 - t0, height=z_hi - z_lo, rise=lv1 - lv0,
                    curve_factor=PM.curve_factor(self.cfg, s0, s1, (t0 + t1) / 2.0))
                package.add_wall(WallData(
                    name=f"WALL_{level}_{code}",
                    family_name=family,
                    type_name=f"{int(round(p.wall_t_at(floor_n) * 1000))}mm",
                    level=level,
                    role=role,
                    pos_x=(s0 + s1) / 2.0,
                    pos_y=(t0 + t1) / 2.0,
                    pos_z=self.cfg.lv((s0 + s1) / 2.0) - p.offset + z_lo,   # 중심 s 에서의 하단 표고
                    rotation=0.0,
                    material="Concrete_C24",
                    shape_type=WallShapeType.RECTANGLE,
                    shape=shape,
                ))
            self._widen_sides(package, floor_n, z_lo, z_hi)
            self.wall_packages.append(package)
        self._cut_openings()
        if trimmed(self.cfg):
            self._trim_tops()
        if has_cut(self.cfg):
            self._cut_by_stations()

    def _trap_wall_piece(self, name, tr, z0, z1) -> SlabPiece:
        s0, s1, t0a, t1a, t0b, t1b = tr
        dims = self._piece_dims(s0, s1, (t0a + t0b) / 2.0, (t1a + t1b) / 2.0, z0, z1)
        rect = abs(t0a - t0b) < 1e-9 and abs(t1a - t1b) < 1e-9
        return SlabPiece(name=name, trap=None if rect else (t0a, t1a, t0b, t1b), **dims)

    @staticmethod
    def _base_trap(m) -> tuple:
        from helper import trap_region as TR
        s0, s1 = PM.s_range(m)
        tr = getattr(m, "trap", None)
        return (s0, s1, *tr) if tr else TR.rect(s0, s1, *PM.t_range(m))

    def _trim_tops(self):
        """층별 길이 (config.floor_trim): 위층이 없는 s 구간(exposed)의 벽은 천장 두께 슬래브 하면(= 중간 슬래브 하면)까지"""
        p = self.sp
        for floor_n, package in enumerate(self.wall_packages, start=1):
            spans = exposed(self.cfg, floor_n)
            if not spans:
                continue
            top = p.floor_level(floor_n + 1) - p.mid_t_at(floor_n)
            for wall in package.walls:
                new, hit = [], False
                for m in wall.members:
                    ms0, ms1 = PM.s_range(m)
                    if not any(a < ms1 - 1e-9 and ms0 < b - 1e-9 for a, b in spans):
                        new.append(m)
                        continue
                    hit = True
                    base = self._base_trap(m)
                    zb = PM.z_off(self.cfg, m)
                    cuts = sorted({ms0, ms1, *[x for a, b in spans for x in (a, b) if ms0 < x < ms1]})
                    for a, b in zip(cuts, cuts[1:]):
                        zt = zb + m.shape.height
                        if any(x - 1e-9 <= (a + b) / 2.0 <= y + 1e-9 for x, y in spans):
                            zt = min(zt, top)
                        if zt - zb <= 1e-6:
                            continue
                        new += [self._trap_wall_piece("", t, zb, zt) for t in clip_s([base], a, b) if t[1] - t[0] > 1e-6]
                if hit:
                    for k, m in enumerate(new, start=1):
                        m.name = f"{wall.name}_P{k}"
                    wall.pieces = new

    def _cut_by_stations(self):
        """관통 절단 (config.station_cut): 벽마다 앞 정거장 외곽 + 새 벽 자리를 자르는 높이 위에서 빼고,
        잘린 면을 따라 그 층 벽 두께의 새 벽(WALL_{층}_CUT_{정거장}) — 높이 = max(층 바닥, 자르는 높이) ~ 층 벽 윗면"""
        from helper import trap_region as TR
        p = self.sp
        for floor_n, package in enumerate(self.wall_packages, start=1):
            z_lo, z_hi = self.z_offsets(floor_n)
            holes_of = lambda c, n=floor_n: (c.foot + c.bands[n]) if n in c.bands else []
            for wall in package.walls:
                new, hit = [], False
                for m in wall.members:
                    s0, s1 = PM.s_range(m)
                    tr = getattr(m, "trap", None)
                    base = (s0, s1, *tr) if tr else TR.rect(s0, s1, *PM.t_range(m))
                    zb = PM.z_at(self.cfg, m, (s0 + s1) / 2.0) - (self.cfg.lv((s0 + s1) / 2.0) - p.offset)
                    parts = cut_parts(self.cfg, base, zb, zb + m.shape.height, holes_of)
                    if parts is None:
                        new.append(m)
                        continue
                    hit = True
                    new += [self._trap_wall_piece("", t, a, b) for t, a, b in parts if b - a > 1e-6 and t[1] - t[0] > 1e-6]
                if hit:
                    for k, m in enumerate(new, start=1):
                        m.name = f"{wall.name}_P{k}"
                    wall.pieces = new
            for c in self.cfg.cuts:
                band = c.bands.get(floor_n)
                if not band or TR.area(band) < 1e-6:
                    continue
                za = max(z_lo, c.z)
                if z_hi - za <= 1e-6:
                    continue
                name = f"WALL_{package.level}_CUT_{c.name}"
                pieces = [self._trap_wall_piece(f"{name}_P{k}", t, za, z_hi) for k, t in enumerate(band, start=1)]
                s0, s1 = min(t[0] for t in band), max(t[1] for t in band)
                t0, t1 = min(min(t[2], t[4]) for t in band), max(max(t[3], t[5]) for t in band)
                dims = self._piece_dims(s0, s1, t0, t1, za, z_hi)
                package.add_wall(WallData(
                    name=name, family_name="콘크리트-관통 절단면 벽",
                    type_name=f"{int(round(p.wall_t_at(floor_n) * 1000))}mm", level=package.level, role=WallRole.CUT,
                    rotation=0.0, material="Concrete_C24", shape_type=WallShapeType.RECTANGLE, pieces=pieces, **dims))

    def _cut_end_openings(self):
        """단부벽 개구부 (cfg.end_openings(): 경사갱 위 끝·환기구 칸): 단부벽을 t–z 면에서 조각으로"""
        cut: dict = {}
        for name, floor_n, end, t0, t1, z0, z1, code in self.cfg.end_openings():
            kind = OpeningKind.VENT_DUCT if code == "VENT_DUCT" else OpeningKind.INCLINE
            who = "환기구" if code == "VENT_DUCT" else "경사갱"
            level = self.level_name(floor_n)
            package = next(pk for pk in self.wall_packages if pk.level == level)
            wall = next(w for w in package.walls if w.role == (WallRole.START if end == "START" else WallRole.END))
            if wall.pieces and wall.name not in cut:
                raise ValueError(f"{who} {name}: {wall.name} 에 다른 개구부·확폭 조각이 있어 단부벽 개구부를 낼 수 없습니다")
            s0, s1 = PM.s_range(wall)
            wt0, wt1 = PM.t_range(wall)
            if t0 < wt0 - 1e-6 or t1 > wt1 + 1e-6:
                raise ValueError(f"{who} {name}: 단부벽 개구부 t {t0:.3f} ~ {t1:.3f} 이(가) {wall.name} 범위 밖입니다")
            z_lo, z_hi = self.z_offsets(floor_n)
            if z1 > z_hi + 1e-6:
                raise ValueError(f"{who} {name}: 단부벽 개구부 높이가 {level} 벽 높이보다 큽니다")
            holes = cut.setdefault(wall.name, [])
            if any(decompose.overlap_area((t0, t1, z0, z1), h) > 1e-9 for h in holes):
                raise ValueError(f"{who} {name}: {wall.name} 의 다른 개구부와 겹칩니다")
            holes.append((t0, t1, z0, z1))
            wall.openings.append(OpeningData(
                name=f"OPEN_{name}_{wall.name}", family_name="단부벽 오프닝", type_name=kind.label, level=level,
                kind=kind, slab_name=wall.name, s_range=(s0, s1), t_range=(t0, t1),
                **self._piece_dims(s0, s1, t0, t1, z0, z1)))
            new = [SlabPiece(name="", **self._piece_dims(s0, s1, a, b, zl, zh))
                   for a, b, zl, zh in decompose.subtract_rects((wt0, wt1, z_lo, z_hi), holes)]
            for k, m in enumerate(new, start=1):
                m.name = f"{wall.name}_P{k}"
            wall.pieces = new

    def _cut_openings(self):
        """출구통로 접합부: 그 층 측벽을 s–z 면에서 오프닝만큼 조각으로 나누고 오프닝 객체를 만든다"""
        self._cut_end_openings()
        openings = self.cfg.wall_openings()
        if not openings:
            return
        p = self.sp
        for name, floor_n, side, s0, s1, z0, z1, code in openings:
            joint = _joint_of(self.cfg, name) if code == "PASSAGE" else None
            members = []
            if joint is not None and (joint.col_w > 0 or joint.girder_h > 0 or joint.girder_b > 0):      # 보강 부재 자리까지 벽을 비우고 그 자리에 기둥·거더
                a, c, zt = s0 - joint.col_w, s1 + joint.col_w, z1 + joint.girder_h
                if joint.col_w > 0:
                    members += [("COLUMN", "COL1", (a, s0, z0, z1)), ("COLUMN", "COL2", (s1, c, z0, z1))]
                if joint.girder_h > 0:
                    members.append(("GIRDER", "GIRDER", (a, c, z1, zt)))
                if joint.girder_b > 0:
                    members.append(("GIRDER", "GIRDER_B", (a, c, z0 - joint.girder_b, z0)))
                s0, s1, z0, z1 = a, c, z0 - joint.girder_b, zt
            kind = {"VENT_DUCT": OpeningKind.VENT_DUCT, "ELEVATOR": OpeningKind.ELEVATOR, "LINK": OpeningKind.STATION_LINK,
                    "INCLINE": OpeningKind.INCLINE}.get(code, OpeningKind.PASSAGE)
            level = self.level_name(floor_n)
            package = next(pk for pk in self.wall_packages if pk.level == level)
            role = WallRole.RIGHT if side > 0 else WallRole.LEFT          # 벽체 코드 R 이 t 큰 쪽 (_wall_defs)
            wall = next(w for w in package.walls if w.role == role)
            ws0, ws1 = PM.s_range(wall)
            if s0 < ws0 - 1e-6 or s1 > ws1 + 1e-6:
                raise ValueError(f"{kind.label} {name}: 측벽 개구부 s {s0:.3f} ~ {s1:.3f} 이(가) {level} 측벽 범위"
                                 f"({ws0:g} ~ {ws1:g}m — 층별 길이) 밖입니다")
            if any(decompose.overlap_area((s0, s1, z0, z1), (*o.s_range, *o.t_range)) > 1e-9 for o in wall.openings):
                raise ValueError(f"{kind.label} {name}: {wall.name} 의 다른 통로·환기구·외부 EV·연결 오프닝과 겹칩니다")
            t0, t1 = PM.t_range(wall)
            wall.openings.append(OpeningData(
                name=f"OPEN_{name}_{wall.name}", family_name="측벽 오프닝", type_name=kind.label, level=level,
                kind=kind, slab_name=wall.name, s_range=(s0, s1), t_range=(z0, z1),
                **self._piece_dims(s0, s1, t0, t1, z0, z1)))
            for kd, cd, (a, c, zb, zt) in members:
                from finishes.finish_engine import room_piece
                b = next((m for m in wall.members if PM.s_range(m)[0] - 1e-6 <= a and c <= PM.s_range(m)[1] + 1e-6), wall)   # 확폭 측벽이면 그 자리 조각
                pc = room_piece(self.cfg, f"FRAME_{name}_{cd}", a, c, *PM.t_range(b), zb, zt)
                size = (c - a, pc.shape.width) if kd == "COLUMN" else (pc.shape.width, zt - zb)
                self.frames.append(WallFrameData(
                    name=pc.name, family_name="콘크리트-접합부보강" + ("기둥" if kd == "COLUMN" else "거더"),
                    type_name=f"{size[0] * 1000:.0f}x{size[1] * 1000:.0f}", level=level, material="Concrete_C24",
                    pos_x=pc.pos_x, pos_y=pc.pos_y, pos_z=pc.pos_z, kind=kd, floor=floor_n, opening=name, piece=pc))
        for package in self.wall_packages:
            for wall in package.walls:
                if not wall.openings or wall.role in (WallRole.START, WallRole.END):   # 단부벽 개구부는 _cut_end_openings
                    continue
                floor_n = next(n for n in range(1, p.floors + 1) if self.level_name(n) == package.level)
                z_lo, z_hi = self.z_offsets(floor_n)
                holes = [(*o.s_range, *o.t_range) for o in wall.openings]       # 오프닝의 t_range 자리에 (z0, z1) 보관
                bases = wall.pieces or [wall]                                    # 확폭 측벽이면 그 조각들
                new = []
                for b in bases:
                    bs0, bs1 = PM.s_range(b)
                    hit = [h for h in holes if h[0] < bs1 - 1e-9 and bs0 < h[1] - 1e-9]
                    if hit and getattr(b, "trap", None):
                        raise ValueError(f"{wall.name}: 측벽 오프닝(통로·환기구·외부 EV)이 확폭 사선 전이부(s {bs0:.2f} ~ {bs1:.2f})에 걸립니다")
                    t0, t1 = PM.t_range(b)
                    if not hit:
                        new.append(b)
                        continue
                    bz0 = PM.z_off(self.cfg, b) if b is not wall else z_lo
                    bz1 = bz0 + b.shape.height if b is not wall else z_hi
                    new += [SlabPiece(name="", **self._piece_dims(a, c, t0, t1, zl, zh))
                            for a, c, zl, zh in decompose.subtract_rects((bs0, bs1, bz0, bz1), hit)]
                for k, m in enumerate(new, start=1):
                    m.name = f"{wall.name}_P{k}"
                wall.pieces = new

    def _piece_dims(self, s0, s1, t0, t1, z0, z1) -> dict:
        """(s0~s1) x (t0~t1) x (z0~z1, 바닥 슬래브 상면 기준) 벽체 조각의 위치·형상"""
        p = self.sp
        lv0, lv1 = self.cfg.lv(s0) - p.offset, self.cfg.lv(s1) - p.offset
        return dict(pos_x=(s0 + s1) / 2.0, pos_y=(t0 + t1) / 2.0, pos_z=self.cfg.lv((s0 + s1) / 2.0) - p.offset + z0,
                    shape=RectangularWall(wall_type=WallShapeType.RECTANGLE, length=s1 - s0, width=t1 - t0,
                                          height=z1 - z0, rise=lv1 - lv0,
                                          curve_factor=PM.curve_factor(self.cfg, s0, s1, (t0 + t1) / 2.0)))

    # ---------- 작도 ----------
    def add_wall_mesh(self, msp):
        """3D 절대 좌표계 메쉬 (직선: 각기둥, 곡선: 선형을 따르는 스윕). 한 번만 호출할 것"""
        for package in self.wall_packages:
            for wall in package.walls:
                faces = [f for m in wall.members for f in PM.mesh_faces(self.cfg, m)]
                wall.source_element = [msp.add_3dface(f, dxfattribs={"layer": "STRUCT_WALL"}) for f in faces]
        for x in self.frames:
            layer = "STRUCT_COLUMN" if x.kind == "COLUMN" else "STRUCT_GIRDER"
            x.source_element = [msp.add_3dface(f, dxfattribs={"layer": layer}) for f in PM.mesh_faces(self.cfg, x.piece)]

    # ---------- 2D 도면 (BIM 객체에서 직접 생성) ----------
    def section_items(self, sta):
        """횡단면도: 측점 sta 의 절단면에 걸리는 벽체 (층별로 나뉜 벽체는 하나로 합쳐 그림)"""
        items = []
        for package in self.wall_packages:
            for w in package.walls:
                if w.role == WallRole.END and sta <= PM.s_range(w)[0] + 1e-9:   # 내공 끝(s = L)의 단면은 일반 단면 (마감벽은 그 바깥)
                    continue
                for m in w.members:                                 # 통로 오프닝이 있으면 조각별 (오프닝 위 인방 등)
                    cut = PM.section_rect(self.cfg, m, sta)
                    if cut:
                        t0, t1, zb = cut
                        items.append(ViewItem.rect(w.name, "SEC_CONCRETE", t0, t1, zb, zb + m.shape.height,
                                                   hatch_layer="SEC_HATCH", merge=True))
        for x in self.frames:
            cut = PM.section_rect(self.cfg, x.piece, sta)
            if cut:
                items.append(ViewItem.rect(x.name, "SEC_CONCRETE", cut[0], cut[1], cut[2], cut[2] + x.piece.shape.height, hatch_layer="SEC_HATCH"))
        return items

    def profile_items(self, t_cut=0.0):
        """종단면도(t = t_cut 절단, 기본 선형 중심): 절단면을 지나는 벽 (중심이면 마감벽, 측벽 위치면 측벽 전체)"""
        items = []
        for package in self.wall_packages:
            for w in package.walls:
                parts = w.pieces if (w.pieces and (widened(self.cfg) or has_cut(self.cfg) or trimmed(self.cfg))) else [w]   # 확폭·관통 절단 벽은 조각별
                for m in parts:
                    if PM.cut_by_centerline(m, t_cut):
                        items.append(PM.profile_view(self.cfg, m, "PROF_CONCRETE", hatch_layer="PROF_HATCH", merge=True))
        items += [PM.profile_view(self.cfg, x.piece, "PROF_CONCRETE", hatch_layer="PROF_HATCH") for x in self.frames
                  if PM.cut_by_centerline(x.piece, t_cut)]
        return items

    def plan_items(self, cut_h, floor=1):
        out = self._wall_plan(cut_h)
        for x in self.frames:                                        # 접합부 보강 기둥·거더: 절단 높이를 지나는 것
            zb = PM.z_off(self.cfg, x.piece)
            if zb - 1e-9 <= cut_h < zb + x.piece.shape.height - 1e-9:
                out.append(PM.plan_item(x.name, "PLAN_OUTLINE", x.piece))
        return out

    def _wall_plan(self, cut_h):
        """평면도: 본체 바닥 슬래브 상면(FL=0) + cut_h 높이에서 절단되는 벽체의 바깥/안쪽 윤곽 (층은 높이로 정해짐).
        확폭 사다리꼴 조각이 있으면 조각마다 다각형"""
        if widened(self.cfg) or has_cut(self.cfg) or trimmed(self.cfg):
            out = []
            for pk in self.wall_packages:
                for w in pk.walls:
                    for m in w.members:
                        ms0, ms1 = PM.s_range(m)
                        zb = PM.z_at(self.cfg, m, (ms0 + ms1) / 2.0)
                        zc = self.cfg.lv((ms0 + ms1) / 2.0) - self.sp.offset + cut_h
                        if not (zb - 1e-9 <= zc < zb + m.shape.height - 1e-9):
                            continue
                        (a0, a1), (b0, b1) = PM.t_range_at(m, ms0), PM.t_range_at(m, ms1)
                        out.append(ViewItem(m.name, "PLAN_OUTLINE", u0=ms0, u1=ms1,
                                            pts=[(ms0, a0), (ms1, b0), (ms1, b1), (ms0, a1)]))
            return out
        cut = []
        for package in self.wall_packages:
            for w in package.walls:
                s0, s1, t0, t1, z0, z1 = self.wall_corners(w)
                zc = self.cfg.lv((s0 + s1) / 2.0) - self.sp.offset + cut_h
                zb = PM.z_at(self.cfg, w, (s0 + s1) / 2.0)
                if zb - 1e-9 <= zc < zb + w.shape.height - 1e-9:
                    cut.append((w, (s0, s1, t0, t1)))
        by_role = {w.role: c for w, c in cut}
        gaps = [w for w, _ in cut if w.openings]
        if gaps:                                                     # 통로 오프닝이 절단 높이에 걸리면 조각별로 그림
            out = []
            for w, c in cut:
                for m in w.members:
                    ms0, ms1 = PM.s_range(m)
                    zb = PM.z_at(self.cfg, m, (ms0 + ms1) / 2.0)
                    zc = self.cfg.lv((ms0 + ms1) / 2.0) - self.sp.offset + cut_h
                    if zb - 1e-9 <= zc < zb + m.shape.height - 1e-9:
                        out.append(ViewItem.rect(m.name, "PLAN_OUTLINE", ms0, ms1, c[2], c[3]))
            return out
        if len(by_role) == 4:
            st, en, lf, rt = (by_role[WallRole.START], by_role[WallRole.END],
                              by_role[WallRole.LEFT], by_role[WallRole.RIGHT])
            return [ViewItem.rect("WALL_OUTER", "PLAN_OUTLINE", st[0], en[1], lf[2], rt[3]),
                    ViewItem.rect("WALL_INNER", "PLAN_OUTLINE", st[1], en[0], lf[3], rt[2])]
        return [ViewItem.rect(w.name, "PLAN_OUTLINE", c[0], c[1], c[2], c[3]) for w, c in cut]
