
from config.master_config import StationProjectConfig
from helper import prism_member as PM
from helper.geometry_helper import CommonHelper
from helper.view_item import ViewItem
from rooms.door_parts import AUTO, door_shape, in_sign
from rooms.room_data import DoorData, DoorPartData, PartitionData, RoomData, RoomPiece, SeparationLineData
from rooms.room_layout import ceiling_rel
from rooms.room_spec import CONCRETE, PARTITION
from shafts.shaft_layout import circular_floor


DOOR_PART_LABELS = {"FRAME": "문틀", "LEAF": "문짝", "GLASS": "유리", "HANDLE": "손잡이", "SILL": "문턱", "HEADER": "구동부"}

# 경계 벽 종류 → (3D, 횡단, 종단, 평면) 레이어 — 콘크리트 내벽은 구조 벽과 같은 레이어
LAYERS = {PARTITION: ("STRUCT_PARTITION", "SEC_PARTITION", "PROF_PARTITION", "PLAN_PARTITION"),
          CONCRETE: ("STRUCT_WALL", "SEC_CONCRETE", "PROF_CONCRETE", "PLAN_OUTLINE")}
_SEP = ("STRUCT_SEPARATION", "SEC_PARTITION", "PROF_PARTITION", "PLAN_SEPARATION")


class RoomEngine:
    """실(IfcSpace)과 실 경계 칸막이벽(IfcWall PARTITIONING)을 만들고 3D DXF / 2D 도면 / IFC 의 단일 데이터 원천이 된다.

    - 배치는 cfg.room_layouts() 결과를 그대로 쓴다 (층별 입력 실 + 기본 실, 칸막이벽 조각)
    - 조각은 벽체·슬래브와 같은 선형 각기둥(helper.prism_member): 하면이 종단을 따르고 곡선에서는 스윕
    - 3D DXF 에는 칸막이벽만 그린다 (공간은 IFC·평면도 표기용)
    """

    def __init__(self, config: StationProjectConfig):
        self.cfg = config
        self.sp = config.station
        self.rooms: list[RoomData] = []
        self.partitions: list[PartitionData] = []        # 칸막이벽 + 구획분리 벽(두께 > 0)
        self.separations: list[SeparationLineData] = []  # 두께 없는 구획분리 경계선
        self.doors: list[DoorData] = []
        self._build()

    def _piece(self, name, s0, s1, t0, t1, z0, z1, trap=None) -> RoomPiece:
        from finishes.finish_engine import room_piece
        return room_piece(self.cfg, name, s0, s1, t0, t1, z0, z1, trap)

    def _face(self, floor, d, sm, tm, wall_t, k) -> float:
        """문 벽 구조면 → 벽 마감 표면 (k = 1 실 안쪽, −1 바깥쪽, 마감 없으면 0)"""
        from finishes.finish_clear import room_finish_at
        off = in_sign(d.side) * k * (wall_t / 2.0 + 0.05)
        p = (sm + off, tm) if d.side in ("+s", "-s") else (sm, tm + off)
        ft = room_finish_at(self.cfg, floor, *p)
        return ft.pface if ft is not None and ft.wall_t > 1e-9 else 0.0

    def _build(self):
        for fl in self.cfg.room_layouts():
            level = self.sp.level_name(fl.floor)
            z0, z1 = self.sp.floor_level(fl.floor), ceiling_rel(self.sp, fl.floor)
            for r in fl.rooms:
                if r.traps is not None:                       # 구조물 확폭 층: 사다리꼴 조각
                    from helper import trap_region as T
                    pieces = [self._piece(f"{r.name}_P{k}", *T.bbox(p), z0, z1, T.trap_of(p))
                              for k, p in enumerate(r.traps, start=1)]
                else:
                    pieces = [self._piece(f"{r.name}_P{k}", *rect, z0, z1) for k, rect in enumerate(r.rects, start=1)]
                self.rooms.append(RoomData(name=r.name, family_name="실", type_name=r.use, level=level,
                                           pos_x=pieces[0].pos_x, pos_y=pieces[0].pos_y, pos_z=pieces[0].pos_z,
                                           use=r.use, floor=fl.floor, is_default=r.is_default, pieces=pieces))
            rs = self.cfg.room_settings
            for pw in fl.partitions:
                pieces = [self._piece(f"{pw.name}_P{k}", *p) for k, p in enumerate(pw.pieces, start=1)]
                family, mat = {PARTITION: ("칸막이벽", rs.partition_material), CONCRETE: ("콘크리트-내벽", "Concrete_C24")}.get(
                    pw.kind, ("구획분리벽", rs.separation_material))
                self.partitions.append(PartitionData(
                    name=pw.name, family_name=family,
                    type_name=f"{int(round(pw.thickness * 1000))}mm", level=level,
                    pos_x=pieces[0].pos_x, pos_y=pieces[0].pos_y, pos_z=pieces[0].pos_z,
                    material=mat, floor=fl.floor, axis=pw.axis,
                    kind=pw.kind, thickness=pw.thickness, pieces=pieces))
            walls = {pw.name: pw for pw in fl.partitions}
            for d in fl.doors:
                o = d.opening
                wall_t = (o[1] - o[0]) if d.side in ("+s", "-s") else (o[3] - o[2])
                sm, tm = (o[0] + o[1]) / 2.0, (o[2] + o[3]) / 2.0
                shape = door_shape(d, *(self._face(fl.floor, d, sm, tm, wall_t, k) for k in (1, -1)))
                fire = d.kind == "방화문"
                mats = {"FRAME": "문틀", "LEAF": "방화문" if fire else ("알루미늄 프레임" if d.kind == AUTO else "문짝"), "GLASS": "문 유리",
                        "HANDLE": "스테인리스", "SILL": "화강석", "HEADER": "알루미늄 프레임"}
                parts, cnt = [], {}
                for p in shape.parts:
                    key = p.code + (str(p.leaf) if p.leaf else "")
                    cnt[key] = cnt.get(key, 0) + 1
                    name = f"{d.name}_{key}_{cnt[key]}"
                    parts.append(DoorPartData(name=name, family_name="문", type_name=f"{d.kind} {DOOR_PART_LABELS[p.code]}", level=level,
                                              material=mats[p.code], code=p.code, leaf=p.leaf, piece=self._piece(name, *p.box)))
                self.doors.append(DoorData(
                    name=d.name, family_name="문", type_name=f"{d.kind} {d.width:g}x{d.height:g}", level=level,
                    pos_x=sm, pos_y=tm, pos_z=self.cfg.lv(sm) - self.sp.offset + o[4] + d.ffl,
                    material="Steel" if fire else "Door_Panel", room=d.room, wall=d.wall, floor=fl.floor,
                    side=d.side, kind=d.kind, operation=shape.operation, width=d.width, height=d.height,
                    wall_t=wall_t if d.wall in walls else 0.0, ffl=d.ffl, opening=self._piece(f"OPEN_{d.name}", *o),
                    parts=parts, motions=shape.motions, symbol=shape.symbol))
            for sl in fl.separations:
                s0, s1, t0, t1 = sl.rect
                self.separations.append(SeparationLineData(
                    name=sl.name, family_name="구획분리선", type_name="가상 경계", level=level, pos_x=(s0 + s1) / 2.0,
                    pos_y=(t0 + t1) / 2.0, pos_z=self.cfg.lv((s0 + s1) / 2.0) - self.sp.offset + sl.z_rel,
                    floor=fl.floor, axis=sl.axis, rect=sl.rect, z_rel=sl.z_rel))

    def rooms_on(self, floor: int) -> list[RoomData]:
        return [r for r in self.rooms if r.floor == floor]

    # ---------- 작도 ----------
    def add_partition_mesh(self, msp):
        """3D 메쉬 (칸막이벽 = STRUCT_PARTITION). 한 번만 호출할 것"""
        for pw in self.partitions:
            layer = LAYERS.get(pw.kind, _SEP)[0]
            faces = [f for p in pw.pieces for f in PM.mesh_faces(self.cfg, p)]
            pw.source_element = [msp.add_3dface(f, dxfattribs={"layer": layer}) for f in faces]
        for d in self.doors:
            for p in d.parts:
                layer = "STRUCT_DOOR_GLASS" if p.code == "GLASS" else "STRUCT_DOOR"
                p.source_element = [msp.add_3dface(f, dxfattribs={"layer": layer}) for f in PM.mesh_faces(self.cfg, p.piece)]

    # ---------- 2D 도면 ----------
    def section_items(self, sta):
        """횡단면도: 측점 sta 가 자르는 칸막이벽 (해치) + 문짝 (윤곽)"""
        items = []
        for pw in self.partitions:
            for p in pw.pieces:
                cut = PM.section_rect(self.cfg, p, sta)
                if cut:
                    t0, t1, zb = cut
                    items.append(ViewItem.rect(pw.name, LAYERS.get(pw.kind, _SEP)[1], t0, t1, zb, zb + p.shape.height,
                                               hatch_layer="SEC_HATCH"))
        for d in self.doors:
            for p in d.parts:
                cut = PM.section_rect(self.cfg, p.piece, sta) if p.code not in ("HANDLE", "SILL") else None
                if cut:
                    t0, t1, zb = cut
                    items.append(ViewItem.rect(p.name, "SEC_DOOR", t0, t1, zb, zb + p.piece.shape.height))
        return items

    def profile_items(self, t_cut=0.0):
        """종단면도(t = t_cut 절단): 절단면을 지나는 칸막이벽 (해치) + 문짝 (윤곽)"""
        items = []
        for pw in self.partitions:
            for p in pw.pieces:
                if CommonHelper.cut_by_t(*PM.t_range(p), t_cut):
                    items.append(PM.profile_view(self.cfg, p, LAYERS.get(pw.kind, _SEP)[2], hatch_layer="PROF_HATCH"))
        for d in self.doors:
            for p in d.parts:
                if p.code not in ("HANDLE", "SILL") and CommonHelper.cut_by_t(*PM.t_range(p.piece), t_cut):
                    items.append(PM.profile_view(self.cfg, p.piece, "PROF_DOOR"))
        return items

    @staticmethod
    def _door_symbol(d: DoorData) -> list:
        """평면 문 기호 (door_parts): 여닫이 = 열리는 쪽으로 90° 연 문짝 + 호 (부채꼴), 양개 = 반폭 둘, 미닫이·자동문 = 벽면에 걸린 문짝"""
        return [ViewItem(d.name, "PLAN_DOOR", u0=min(p[0] for p in pts), u1=max(p[0] for p in pts), pts=pts) for pts in d.symbol]

    def plan_items(self, cut_h, floor=1):
        """평면도(floor 층): 칸막이벽·구획분리 벽 윤곽 + 가상 경계선 + 실 이름·면적 글자(PLAN_ROOM, 실 조각 중 가장 큰 것의 중심, 윤곽선 없음)"""
        items = []
        for pw in self.partitions:
            if pw.floor == floor:
                layer = LAYERS.get(pw.kind, _SEP)[3]
                for p in pw.pieces:
                    z0 = PM.z_off(self.cfg, p)                     # 절단 높이를 지나는 조각만 (문 위 인방은 안 보임)
                    if not z0 - 1e-9 <= cut_h < z0 + p.shape.height - 1e-9:
                        continue
                    items.append(PM.plan_item(pw.name, layer, p))
        for d in self.doors:
            if d.floor == floor:
                items += self._door_symbol(d)
        for sl in self.separations:                       # 가상 경계선 = 선 하나
            if sl.floor == floor:
                s0, s1, t0, t1 = sl.rect
                items.append(ViewItem(sl.name, "PLAN_SEPARATION", u0=s0, u1=s1, pts=[(s0, t0), (s1, t1)]))
        for r in self.rooms_on(floor):
            big = max(r.pieces, key=lambda p: p.shape.length * p.shape.width)
            text = f"{r.use if r.is_default else r.name} ({r.area:.1f}m2)"
            x, y = big.pos_x, big.pos_y
            if any(p.trap for p in r.pieces) and circular_floor(self.cfg, floor):      # 원에 잘린 실은 조각이 잘아 넓이 가운데에
                vol = sum(p.shape.volume for p in r.pieces)
                x, y = (sum(p.shape.volume * getattr(p, a) for p in r.pieces) / vol for a in ("pos_x", "pos_y"))
            items.append(ViewItem(r.name, "PLAN_ROOM", u0=x, u1=x, pts=[],
                                  label=(text, x - 0.15 * len(text), y, 0.6, "PLAN_ROOM")))
        return items
