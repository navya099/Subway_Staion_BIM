"""다중 정거장 BIM: 기준 정거장에 붙은 정거장(config.linked_station)마다 엔진을 따로 만들어 함께 냄.

상세(full) = StationCADEngine(그 정거장 설정) 그대로, 외곽만(box) = 벽·슬래브 엔진만(BoxStationEngine).
3D·IFC·DAE·웹 뷰어 = 그 엔진들의 부재(세계 좌표). 2D 는 기준 정거장 도면 좌표로:
평면 = 기준 정거장 층 n 의 절단 표고가 지나는 붙은 정거장 층의 평면 항목(세계 좌표 → 도면 좌표),
횡단 = 붙은 정거장 구조 부재를 측점 단면 조각(표본 측점 사이 = 볼록)으로 나눠 기준 횡단면으로 자름,
종단 = 같은 조각을 기준 종단 절단면(그 조각 측점의 선형 접선면을 t_cut 만큼 옮긴 연직면)으로 자름.
"""
import math
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np

from bim_data.common_bim_data import CommonBIMData
from helper import prism_member as PM
from helper.box_piece import cut_faces_by_plane
from helper.geometry_helper import CommonHelper
from helper.view_item import ViewItem


class BoxStationEngine:
    """외곽만 정거장: 벽·슬래브만 (승강장·기둥·실·마감 없음)"""

    def __init__(self, config):
        from slabs.slab_engine import SlabEngine
        from tunnels.tunnel_engine import TunnelEngine
        from walls.wall_engine import WallEngine
        self.cfg = config
        self.slabs = SlabEngine(config)
        self.walls = WallEngine(config)
        self.tunnel = TunnelEngine(config)                        # 터널 단면: 라이닝·단부 막이·중간 슬래브 날개
        from shafts.shaft_engine import ShaftEngine
        self.shaft = ShaftEngine(config)                          # 원형 수직구: 라이닝·박스 벽
        self.sub_engines = [self.slabs, self.walls] + ([self.tunnel] if self.tunnel.elements else []) + \
            ([self.shaft] if self.shaft.elements else [])
        self.warnings = []

    def _collect(self, hook: str, *args):
        from engine.cad_engine import StationCADEngine
        return StationCADEngine._collect(self, hook, *args)

    def _plan_items_world(self, items):
        from engine.cad_engine import StationCADEngine
        return StationCADEngine._plan_items_world(self, items)


def child_engines(engine, boxes: bool = False) -> list:
    """직접 자식 정거장 엔진: 부속 박스의 작은 정거장 + 붙은 상세 정거장 (boxes = 외곽만 정거장도)"""
    from annexes.annex_engine import AnnexEngine
    out = AnnexEngine.sub_engines_of(engine)
    lk = getattr(engine, "linked", None)
    if lk is not None:
        out += [s.engine for s in lk.stations if boxes or s.kind == "full"]
    return out


def all_engines(engine, boxes: bool = False) -> list:
    """engine 과 모든 자손 정거장 엔진 (붙은 정거장의 부속 박스까지)"""
    out = [engine]
    for c in child_engines(engine, boxes):
        out += all_engines(c, boxes)
    return out


def _chunks_of(cfg, m, step: float = 0.0) -> list:
    """선형 각기둥 부재 → 표본 측점 사이 볼록 조각의 면 목록 (step > 0 이면 조각 길이 ≤ step 으로 더 나눔)"""
    ss = PM.samples(cfg, m)
    if step > 0:
        fine = []
        for a, b in zip(ss, ss[1:]):
            k = max(1, int(math.ceil((b - a) / step - 1e-9)))
            fine += [a + (b - a) * i / k for i in range(k)]
        ss = fine + [ss[-1]]
    rs = []
    for s in ss:
        t0, t1 = PM.t_range_at(m, s)
        zb, zt = PM.z_range_at(cfg, m, s)
        (xa, ya), (xb, yb) = cfg.to_world(s, t0), cfg.to_world(s, t1)
        rs.append([(xa, ya, zb), (xb, yb, zb), (xb, yb, zt), (xa, ya, zt)])
    return [PM.sweep_quads([a, b]) for a, b in zip(rs, rs[1:])]


@dataclass
class SharedFillData(CommonBIMData):
    """공유 슬래브 채움 콘크리트 (아래 정거장 천장 상면 ~ 위 정거장 FL, 교차 영역 — config.station_link)
    solids = 볼록 조각마다 면 목록 (세계 좌표: 윗면 = 위 정거장 종단, 아랫면 = 아래 정거장 종단)"""
    upper: str = ""
    lower: str = ""
    solids: list = field(default_factory=list)

    @property
    def volume(self) -> float:
        return sum(PM.mesh_volume(f) for f in self.solids)


def shared_fill_elements(root) -> list:
    """기준 설정의 shared_fills → SharedFillData (사다리꼴을 s 2m 이하로 나눠, 꼭짓점마다 윗면 = 위 FL, 아랫면 = 아래 천장 상면)"""
    from config.station_link import _roof_z
    out = []
    for f in getattr(root, "shared_fills", []):
        U, D = f.upper, f.lower
        solids = []
        for s0, s1, lo0, hi0, lo1, hi1 in f.traps:
            k = max(1, int(math.ceil((s1 - s0) / PROFILE_STEP - 1e-9)))
            for i in range(k):
                a, b = s0 + (s1 - s0) * i / k, s0 + (s1 - s0) * (i + 1) / k
                at = lambda s, x0, x1: x0 + (x1 - x0) * ((s - s0) / (s1 - s0) if s1 > s0 else 0.0)
                plan = [(a, at(a, lo0, lo1)), (b, at(b, lo0, lo1)), (b, at(b, hi0, hi1)), (a, at(a, hi0, hi1))]   # 반시계
                bot, top = [], []
                for s, t in plan:
                    x, y = U.to_world(s, t)
                    bot.append((x, y, _roof_z(D, x, y)[0]))
                    top.append((x, y, U.lv(s) - U.station.offset))
                faces = [(bot[0], bot[3], bot[2]), (bot[0], bot[2], bot[1]), (top[0], top[1], top[2]), (top[0], top[2], top[3])]
                faces += [(bot[j], bot[(j + 1) % 4], top[(j + 1) % 4], top[j]) for j in range(4)]
                solids.append(faces)
        out.append(SharedFillData(name=f.name, family_name="공유 슬래브 채움", type_name="채움 콘크리트", level=U.station.level_name(1),
                                  material="Concrete_C24", upper=f.upper_name, lower=f.lower_name, solids=solids))
    return out


PROFILE_STEP = 2.0                  # 종단: 붙은 정거장 부재를 이 길이 이하 조각으로 (조각마다 그 자리 기준 접선면으로 자름)


class LinkedEngine:
    def __init__(self, config):
        from config.linked_station import KIND_LABELS
        from engine.cad_engine import StationCADEngine
        self.cfg = config
        self.stations = []
        self.warnings = []
        for ls in config.linked:
            eng = StationCADEngine(ls.cfg) if ls.kind == "full" else BoxStationEngine(ls.cfg)
            fx = getattr(eng, "fixtures", None)
            for x in (fx.elements if fx is not None else []):     # 웹 뷰어 배치: 측점·높이를 세계 좌표에서 (기준 정거장 측점)
                x.host = x.host or ls.name
            self.stations.append(SimpleNamespace(name=ls.name, kind=ls.kind, cfg=ls.cfg, engine=eng, label=KIND_LABELS[ls.kind]))
            self.warnings += [f"정거장 {ls.name}: {w}" for w in eng.warnings]
        self._solid_memo = {}
        self.fills = shared_fill_elements(config)                # 공유 슬래브 채움 (교차부)

    # ---------- 3D ----------
    def add_linked_mesh(self, msp):
        from engine.cad_engine import add_engine_mesh
        for st in self.stations:
            for e in st.engine.sub_engines:
                add_engine_mesh(e, msp)
        for x in self.fills:
            x.source_element = [msp.add_3dface(f, dxfattribs={"layer": "STRUCT_SLAB"}) for so in x.solids for f in so]

    # ---------- 구조 조각 ----------
    def solids(self, st, step: float = 0.0) -> list:
        """[(부재 이름, 횡단 레이어, 해치, 면 목록)] — 벽·슬래브·승강장·기둥·칸막이벽, 측점 사이 볼록 조각
        (step > 0: 조각 길이 ≤ step — 종단처럼 기준 선형을 따라 휘는 절단면으로 자를 때)"""
        key = (id(st), step)
        if key in self._solid_memo:
            return self._solid_memo[key]
        _chunks = lambda c, m: _chunks_of(c, m, step)
        cfg, e, out = st.cfg, st.engine, []
        for pk in e.walls.wall_packages:
            out += [(w.name, "SEC_CONCRETE", True, f) for w in pk.walls for m in w.members for f in _chunks(cfg, m)]
        out += [(x.name, "SEC_CONCRETE", True, f) for x in e.walls.frames for f in _chunks(cfg, x.piece)]
        for pk in e.slabs.slab_packages:
            out += [(s.name, "SEC_CONCRETE", True, f) for s in pk.slabs for m in s.members for f in _chunks(cfg, m)]
        plat = getattr(e, "platform", None)
        for pk in (plat.platform_packages if plat is not None else []):
            out += [(p.name, "SEC_CONCRETE", True, f) for p in pk.platforms for m in p.members for f in _chunks(cfg, m)]
        cols = getattr(e, "columns", None)
        for pk in (cols.column_packages if cols is not None else []):
            for c in pk.columns:
                if c.shape:
                    out.append((c.name, "SEC_CONCRETE", True,
                                CommonHelper.create_prism_faces_global(cols._world_footprint(c), c.pos_z, c.pos_z + c.shape.height)))
        tun = getattr(e, "tunnel", None)
        for x in (tun.elements if tun is not None else []):
            out += [(x.name, "SEC_CONCRETE", True, f) for w in x.sweeps for f in w.convex_chunks(cfg, step)]
        sh = getattr(e, "shaft", None)
        for x in (sh.elements if sh is not None else []):
            out += [(x.name, "SEC_CONCRETE", True, p.world_faces(cfg)) for p in x.pieces]
        rooms = getattr(e, "rooms", None)
        for pw in (rooms.partitions if rooms is not None else []):
            out += [(pw.name, "SEC_CONCRETE" if pw.kind == "concrete" else "SEC_PARTITION", True, f) for p in pw.pieces for f in _chunks(cfg, p)]
        self._solid_memo[key] = out
        return out

    # ---------- 2D ----------
    def section_items(self, sta):
        """횡단면도: 기준 정거장 측점 sta 의 횡단 연직면으로 자른 붙은 정거장 구조"""
        cfg = self.cfg
        cx, cy = cfg.to_world(sta, 0.0)
        th = cfg.theta_at(sta)
        nx, ny = math.cos(th), math.sin(th)
        items = []
        fill = [(x.name, "SEC_CONCRETE", True, f) for x in self.fills for f in x.solids]
        for sol in [self.solids(st) for st in self.stations] + [fill]:
            for name, layer, hatch, faces in sol:
                poly = cut_faces_by_plane(faces, cx, cy, nx, ny)
                if poly and len(poly) >= 3:
                    items.append(ViewItem(name, layer, u0=min(w for w, _ in poly), u1=max(w for w, _ in poly), pts=poly,
                                          hatch_layer="SEC_HATCH" if hatch else None))
        return items

    def profile_items(self, t_cut=0.0):
        """종단면도: 기준 선형 중심에서 t_cut 떨어진 연직 절단면으로 자른 붙은 정거장 구조 (u = 기준 s, v = 절대 표고)"""
        from engine.outer_views import _station_s
        cfg, st0 = self.cfg, self.cfg.station
        items = []
        fill = [(x.name, "SEC_CONCRETE", True, f) for x in self.fills for f in x.solids]
        for sol in [self.solids(st, PROFILE_STEP) for st in self.stations] + [fill]:
            if not sol:
                continue
            cen = np.array([np.mean(np.array([p[:2] for f in faces for p in f], dtype=float), axis=0) for *_, faces in sol])
            ss = _station_s(cfg, cen)
            for (name, layer, hatch, faces), s in zip(sol, ss):
                s = float(s)
                if not -60.0 <= s <= st0.length + 60.0:
                    continue
                px, py = cfg.to_world(s, t_cut)
                th = cfg.theta_at(s)
                poly = cut_faces_by_plane(faces, px, py, -math.sin(th), math.cos(th))   # 법선 = 왼쪽 → w = −(접선 방향 거리)
                if poly and len(poly) >= 3:
                    pts = [(s - w, z) for w, z in reversed(poly)]
                    items.append(ViewItem(name, "PROF_CONCRETE" if layer == "SEC_CONCRETE" else "PROF_PARTITION",
                                          u0=min(p[0] for p in pts), u1=max(p[0] for p in pts), pts=pts,
                                          hatch_layer="PROF_HATCH" if hatch else None))
        return items

    def plan_items(self, cut_h, floor=1):
        return []                                                  # 평면은 plan_world_items (기준 정거장 도면 좌표로 옮김)

    def floor_at(self, st, z: float):
        """절대 표고 z 가 지나는 붙은 정거장 층 (층 번호, 그 층 바닥 기준 높이) 또는 None — 정거장 가운데 측점 기준"""
        p = st.cfg.station
        base = st.cfg.lv(p.length / 2.0) - p.offset
        for k in range(1, p.floors + 1):
            h = z - (base + p.floor_level(k))
            if 0.0 < h < p.floor_heights[k - 1]:
                return k, h
        if p.upper is not None:                                    # 수직구 설비가 올라간 위 정거장 바닥층
            h = z - (base + p.arrive_level(p.floors + 1))
            if 0.0 < h < p.upper.clear_h:
                return p.floors + 1, h
        return None

    def plan_world_items(self, n: int, cut_h: float) -> list:
        """기준 정거장 층 n 평면도의 붙은 정거장 항목 (세계 평면 좌표). 절단 표고 = 기준 정거장 가운데 측점의 층 n 바닥 + cut_h"""
        from engine import outer_views as OV
        cfg, p0 = self.cfg, self.cfg.station
        zc = cfg.lv(p0.length / 2.0) - p0.offset + p0.floor_level(n) + cut_h
        zp = None if n == 1 else zc - p0.floor_heights[n - 2]
        root = cfg.name or "신규 정거장"
        out = []
        for st in self.stations:
            if st.kind == "full" and n <= p0.floors:               # 기준 정거장에 닿는 경사갱 (터널 쪽에서 넣은 것 — 배치는 개착 정거장에)
                out += OV.incline_cut_items(st.engine, root, zc, zp)
            hit = self.floor_at(st, zc)
            if hit is None:
                continue
            k, h = hit
            e, sub = st.engine, st.cfg
            items = e._plan_items_world(e._collect("plan_items", sub.station.arrive_level(k) + h, k))
            if k > sub.station.floors:                             # 위 정거장 바닥층: 수직구 설비만
                out += items
                continue
            if st.kind == "full":                                  # 그 정거장의 본체 밖 구조물·부속 박스 (세계 좌표)
                items += OV.plan_outer_items(e, k, h, skip_target=root)
                if getattr(e, "annexes", None) is not None:
                    items += e.annexes.plan_world_items(k, h)
            out += items
            c = sub.to_world(sub.station.length / 2.0, 0.0)
            lv = sub.station.level_name(k)
            out.append(ViewItem(st.name, "PLAN_TEXT", u0=c[0], u1=c[0], pts=[],
                                label=(f"{st.name} ({st.label}) {lv}", c[0], c[1], 1.0, "PLAN_TEXT")))
        return out
