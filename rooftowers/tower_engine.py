import math
from dataclasses import dataclass, field

from bim_data.common_bim_data import CommonBIMData
from helper.view_item import ViewItem
from rooftowers.tower_layout import VENT

# (구조물 종류, 부재 종류) → (패밀리, 재질, IFC (엔티티, 종류))
TOWER = {("VENT", "WALL"): ("콘크리트-환기탑벽체", "Concrete_C24", ("IfcWall", "SOLIDWALL")),
         ("VENT", "ROOF"): ("콘크리트-환기탑아래방지붕", "Concrete_C24", ("IfcSlab", "ROOF")),
         ("VENT", "GRILL"): ("금속-환기탑그릴", "Steel", ("IfcAirTerminal", "GRILLE")),
         ("STAIR", "WALL"): ("콘크리트-계단지상출구벽체", "Concrete_C24", ("IfcWall", "SOLIDWALL")),
         ("STAIR", "LANDING"): ("콘크리트-계단지상도착슬래브", "Concrete_C24", ("IfcSlab", "LANDING"))}


@dataclass
class TowerElementData(CommonBIMData):
    """지붕 위 구조물 부재 1개 (pieces = 세계 좌표 PlanPrism)"""
    group: str = VENT
    kind: str = "WALL"
    code: str = ""
    pieces: list = field(default_factory=list)

    @property
    def volume(self) -> float:
        return sum(p.volume for p in self.pieces)

    @property
    def layer(self) -> str:
        return "STRUCT_GRILL" if self.kind == "GRILL" else "STRUCT_VENT" if self.group == VENT else "STRUCT_ENTRANCE"


@dataclass
class TowerData(CommonBIMData):
    """지붕 위 구조물 1개 (IFC: IfcElementAssembly VENT_TOWER / STAIR_EXIT ⊃ 부재)"""
    elements: list = field(default_factory=list)
    layout: object = None

    @property
    def object_type(self) -> str:
        return "VENT_TOWER" if self.layout.kind == VENT else "STAIR_EXIT"

    def element(self, code: str) -> TowerElementData:
        return next(e for e in self.elements if e.code == code)


class RoofTowerEngine:
    """지붕 위 환기탑 · U자 계단 지상 출구 둘레 벽 — 3D DXF · 횡단 · 평면/종단(outer_views) · IFC 의 단일 데이터 원천"""

    def __init__(self, config):
        self.cfg = config
        level = config.station.level_name(config.station.floors)
        self.towers = []
        for lay in config.roof_tower_layouts():
            els = []
            for p in lay.parts:
                fam, mat, _ = TOWER[(lay.kind, p.kind)]
                els.append(TowerElementData(name=f"{lay.name}_{p.code}", family_name=fam, type_name=f"{int(round(p.thick * 1000))}mm",
                                            level=level, pos_z=min(q.z_range[0] for q in p.pieces), material=mat, group=lay.kind, kind=p.kind,
                                            code=p.code, pieces=p.pieces))
            vent = lay.kind == VENT
            self.towers.append(TowerData(name=lay.name, family_name="환기탑" if vent else "특별피난계단 지상 출구",
                                         type_name=f"{len(lay.cells)}칸" if vent else "둘레 벽", level=level,
                                         pos_z=min(e.pos_z for e in els), elements=els, layout=lay))

    def add_roof_tower_mesh(self, msp):
        """3D 메쉬. 한 번만 호출할 것"""
        for x in self.towers:
            for e in x.elements:
                e.source_element = [msp.add_3dface(f, dxfattribs={"layer": e.layer}) for p in e.pieces for f in p.faces()]

    def section_items(self, sta):
        """횡단면도: 측점 sta 의 연직면으로 자른 단면 (콘크리트 해치, 그릴은 윤곽)"""
        cx, cy = self.cfg.to_world(sta, 0.0)
        th = self.cfg.theta_at(sta)
        items = []
        for x in self.towers:
            label = True
            for e in x.elements:
                metal = e.kind == "GRILL"
                for p in e.pieces:
                    poly = p.cut_by_plane(cx, cy, math.cos(th), math.sin(th))
                    if poly is None:
                        continue
                    u = [q[0] for q in poly]
                    items.append(ViewItem(e.name, "SEC_GRILL" if metal else "SEC_CONCRETE", u0=min(u), u1=max(u), pts=poly,
                                          hatch_layer=None if metal else "SEC_HATCH",
                                          label=(x.name, min(u), x.layout.top + 0.5, 0.4, "SEC_TEXT") if label else None))
                    label = False
        return items
