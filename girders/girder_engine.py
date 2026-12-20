"""보강 거더 BIM: GirderLayout → GirderData (RoomPiece 각기둥, 하면이 종단을 따름) → 3D DXF STRUCT_GIRDER, 횡단·종단 콘크리트
해치, 평면 PLAN_BEYOND(위 윤곽, 매달린 슬래브 아래 층), IFC IfcBeam(BEAM, 아래 층 storey)."""
from dataclasses import dataclass

from bim_data.common_bim_data import CommonBIMData
from helper import prism_member as PM
from helper.view_item import ViewItem


@dataclass
class GirderData(CommonBIMData):
    slab: int = 1
    axis: str = "s"
    auto: str = ""
    piece: object = None

    @property
    def volume(self) -> float:
        return self.piece.shape.volume


class GirderEngine:
    def __init__(self, cfg):
        from finishes.finish_engine import room_piece
        from girders.girder_layout import layout_girders
        self.cfg = cfg
        st = cfg.station
        self.girders = []
        for g in layout_girders(cfg):
            p = room_piece(cfg, g.name, *g.rect, g.z0, g.z1)
            self.girders.append(GirderData(
                name=g.name, family_name="보강거더", type_name=f"{g.width * 1000:.0f}x{g.depth * 1000:.0f}",
                level=st.level_name(g.slab), pos_x=p.pos_x, pos_y=p.pos_y, pos_z=p.pos_z, material="Concrete",
                slab=g.slab, axis=g.axis, auto=g.auto, piece=p))

    def add_girder_mesh(self, msp):
        for g in self.girders:
            g.source_element = [msp.add_3dface(f, dxfattribs={"layer": "STRUCT_GIRDER"}) for f in PM.mesh_faces(self.cfg, g.piece)]

    def section_items(self, sta):
        items = []
        for g in self.girders:
            cut = PM.section_rect(self.cfg, g.piece, sta)
            if cut:
                items.append(ViewItem.rect(g.name, "SEC_CONCRETE", cut[0], cut[1], cut[2], cut[2] + g.piece.shape.height,
                                           hatch_layer="SEC_HATCH", merge=True))
        return items

    def profile_items(self, t_cut=0.0):
        return [PM.profile_view(self.cfg, g.piece, "PROF_CONCRETE", hatch_layer="PROF_HATCH", merge=True)
                for g in self.girders if PM.cut_by_centerline(g.piece, t_cut)]

    def plan_items(self, cut_h, floor=1):
        return [PM.plan_item(g.name, "PLAN_BEYOND", g.piece) for g in self.girders if g.slab == floor]
