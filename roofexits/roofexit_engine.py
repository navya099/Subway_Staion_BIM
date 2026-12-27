import math
from dataclasses import dataclass, field

from bim_data.common_bim_data import CommonBIMData
from entrances.entrance_data import FINISH_LAYER
from helper.view_item import ViewItem

# 부재 종류 → (패밀리, 재질, IFC (엔티티, 종류))
ROOF_EXIT = {"WALL": ("콘크리트-지붕위출입구벽체", "Concrete_C24", ("IfcWall", "SOLIDWALL")),
             "MID": ("콘크리트-지붕위출입구중층슬래브", "Concrete_C24", ("IfcSlab", "FLOOR")),
             "SUPPORT": ("콘크리트-중층받침벽", "Concrete_C24", ("IfcWall", "SOLIDWALL")),
             "LANDING": ("콘크리트-출구도착슬래브", "Concrete_C24", ("IfcSlab", "LANDING")),
             "LANDWALL": ("콘크리트-도착슬래브받침벽", "Concrete_C24", ("IfcWall", "SOLIDWALL")),
             "FLOOR": ("콘크리트-앞마당접속슬래브", "Concrete_C24", ("IfcSlab", "FLOOR")),
             "LEAN": ("콘크리트-버림", "Lean_Concrete", ("IfcSlab", "BASESLAB")),
             "PAVE": ("출입구 앞마당 포장", "화강석", ("IfcCovering", "FLOORING"))}


@dataclass
class RoofExitElementData(CommonBIMData):
    """지붕 위 출입구 구조 부재 1개 (pieces = 세계 좌표 PlanPrism)"""
    kind: str = "WALL"
    code: str = ""
    pieces: list = field(default_factory=list)

    @property
    def volume(self) -> float:
        return sum(p.volume for p in self.pieces)


@dataclass
class RoofExitData(CommonBIMData):
    """지붕 위 출입구 1개 (IFC: IfcElementAssembly ROOF_EXIT ⊃ 벽·중층 슬래브·받침벽·도착 슬래브·앞마당).
    지상 구간의 계단·에스컬레이터는 출입구 엔진의 EntranceData (layout.roof_exit)"""
    elements: list = field(default_factory=list)
    layout: object = None

    def element(self, code: str) -> RoofExitElementData:
        return next(e for e in self.elements if e.code == code)


class RoofExitEngine:
    """지붕 위 출입구 구조 BIM — 3D DXF · 횡단 · 평면/종단(outer_views) · IFC 의 단일 데이터 원천 (배치 = cfg.roof_exit_layouts())"""

    def __init__(self, config):
        self.cfg = config
        level = config.station.level_name(config.station.floors)
        self.exits = []
        for lay in config.roof_exit_layouts():
            els = []
            for p in lay.parts:
                fam, mat, _ = ROOF_EXIT[p.kind]
                els.append(RoofExitElementData(name=f"{lay.name}_{p.code}", family_name=fam, type_name=f"{int(round(p.thick * 1000))}mm",
                                               level=level, pos_z=min(q.z_range[0] for q in p.pieces), material=mat, kind=p.kind,
                                               code=p.code, pieces=p.pieces))
            self.exits.append(RoofExitData(name=lay.name, family_name="지붕 위 출입구", type_name=f"지상 구간 {len(lay.legs)}", level=level,
                                           pos_z=min(e.pos_z for e in els), elements=els, layout=lay))

    def add_roof_exit_mesh(self, msp):
        """3D 메쉬. 한 번만 호출할 것"""
        for x in self.exits:
            for e in x.elements:
                layer = FINISH_LAYER.get(e.kind, "STRUCT_ENTRANCE")
                e.source_element = [msp.add_3dface(f, dxfattribs={"layer": layer}) for p in e.pieces for f in p.faces()]

    def section_items(self, sta):
        """횡단면도: 측점 sta 의 연직면으로 자른 단면 (콘크리트 해치)"""
        cx, cy = self.cfg.to_world(sta, 0.0)
        th = self.cfg.theta_at(sta)
        items = []
        for x in self.exits:
            label = True
            for e in x.elements:
                for p in e.pieces:
                    poly = p.cut_by_plane(cx, cy, math.cos(th), math.sin(th))
                    if poly is None:
                        continue
                    u, z = [q[0] for q in poly], [q[1] for q in poly]
                    fin = e.kind in FINISH_LAYER
                    items.append(ViewItem(e.name, "SEC_FINISH" if fin else "SEC_CONCRETE", u0=min(u), u1=max(u), pts=poly,
                                          hatch_layer=None if fin else "SEC_HATCH",
                                          label=(x.name, min(u), max(z) + 0.5, 0.4, "SEC_TEXT") if label else None))
                    label = False
        return items
