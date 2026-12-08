"""대단면 터널 정거장 본체 부재 (tunnels/tunnel_layout.py): 라이닝 · 단부 막이 · 중간 슬래브 날개.

바닥 슬래브(인버트)·가운데 중간 슬래브는 SlabEngine 이 (오프닝과 함께), 측벽·천장 슬래브는 만들지 않음 (터널 모드).
부재 = 단면 스윕(helper/section_sweep.py) — 3D·횡단·종단·평면·IFC(면 집합) 모두 이 객체에서.
"""
from dataclasses import dataclass, field

from bim_data.common_bim_data import CommonBIMData
from helper.section_sweep import SectionSweep
from tunnels.tunnel_layout import end_t, is_tunnel, mid_wings, tunnel_section

LAYER = {"LINING": "STRUCT_WALL", "BULKHEAD": "STRUCT_WALL", "WING": "STRUCT_SLAB"}


@dataclass
class TunnelElementData(CommonBIMData):
    """kind: LINING(라이닝) | BULKHEAD(단부 막이) | WING(중간 슬래브 날개), sweeps = 단면 스윕 덩어리"""
    kind: str = "LINING"
    sweeps: list = field(default_factory=list)
    floor_n: int = 1

    def volume(self, cfg) -> float:
        return sum(w.volume(cfg) for w in self.sweeps)


class TunnelEngine:
    def __init__(self, config):
        self.cfg = config
        self.elements: list[TunnelElementData] = []
        if not is_tunnel(config):
            return
        st, sec = config.station, tunnel_section(config)
        L, w = st.length, end_t(config)
        lv1 = st.level_name(1)
        t = st.tunnel

        def add(name, kind, family, type_name, level, floor_n, sweeps):
            self.elements.append(TunnelElementData(name=name, family_name=family, type_name=type_name, level=level,
                                                   material="Concrete_C24", kind=kind, sweeps=sweeps, floor_n=floor_n,
                                                   pos_x=L / 2.0))

        add("TUNNEL_LINING", "LINING", "콘크리트-터널 라이닝", f"{int(round(t.ts * 1000))}mm", lv1, 1,
            [SectionSweep("TUNNEL_LINING", sec.lining, -w, L + w)])
        add("TUNNEL_BULKHEAD_START", "BULKHEAD", "콘크리트-단부 막이", f"{int(round(w * 1000))}mm", lv1, 1,
            [SectionSweep("TUNNEL_BULKHEAD_START", sec.inner, -w, 0.0)])
        add("TUNNEL_BULKHEAD_END", "BULKHEAD", "콘크리트-단부 막이", f"{int(round(w * 1000))}mm", lv1, 1,
            [SectionSweep("TUNNEL_BULKHEAD_END", sec.inner, L, L + w)])
        for i in range(1, st.floors):
            lv = st.level_name(i + 1)
            for side, poly in mid_wings(config, i):
                nm = f"SLAB_{lv}_MID_W{side}"
                add(nm, "WING", "콘크리트-중간슬래브 날개", f"{int(round(st.mid_t * 1000))}mm", lv, i + 1,
                    [SectionSweep(nm, poly, 0.0, L)])

    # ---------- 3D ----------
    def add_tunnel_mesh(self, msp):
        for x in self.elements:
            x.source_element = [msp.add_3dface(f, dxfattribs={"layer": LAYER[x.kind]}) for w in x.sweeps for f in w.faces(self.cfg)]

    # ---------- 2D ----------
    def section_items(self, sta):
        out = []
        for x in self.elements:
            for w in x.sweeps:
                it = w.section_item(self.cfg, sta)
                if it is not None:
                    out.append(it)
        return out

    def profile_items(self, t_cut=0.0):
        return [it for x in self.elements for w in x.sweeps for it in w.profile_items(self.cfg, t_cut)]

    def plan_items(self, cut_h, floor=1):
        return [it for x in self.elements for w in x.sweeps for it in w.plan_items(cut_h)]
