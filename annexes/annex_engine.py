"""부속 박스 BIM: 박스마다 작은 정거장(StationCADEngine(sub))의 벽·슬래브·실·문·마감·천장 기구를 그대로 씀.

3D·IFC·DAE·웹 뷰어는 그 엔진들의 부재(박스 좌표 = 세계 좌표 직선 선형)를 쓰고, 2D 는 본체 도면 좌표로 옮긴다:
평면 = 박스 엔진의 평면 항목을 세계 좌표로 (본체 층 → 박스 층, 절단 높이는 층 바닥 기준 그대로), 횡단 = 부재 조각을 본체 횡단면으로 자름,
종단 = 본체 밖 구조물 투영(outer_views). 부재 이름 앞에 박스 이름을 붙임(벽·슬래브·칸막이벽·문) — 본체 부재와 구분.
"""
import math
from types import SimpleNamespace

from helper import prism_member as PM
from helper.box_piece import cut_faces_by_plane
from helper.view_item import ViewItem

# 부재 종류 → (평면 레이어, 횡단 레이어, 해치)
_STRUCT, _PART, _FIN = ("PLAN_PASSAGE", "SEC_CONCRETE", True), ("PLAN_PARTITION", "SEC_PARTITION", True), (None, "SEC_FINISH", False)


class AnnexEngine:
    def __init__(self, config):
        from engine.cad_engine import StationCADEngine
        self.cfg = config
        self.annexes = []
        self.warnings = []
        for a in config.annex_layouts():
            eng = StationCADEngine(a.sub)
            pre = f"{a.name}_"
            for x in [w for pk in eng.walls.wall_packages for w in pk.walls] + [s for pk in eng.slabs.slab_packages for s in pk.slabs] \
                    + list(eng.rooms.partitions) + list(eng.rooms.doors):
                x.name = pre + x.name
            for d in eng.rooms.doors:                                     # 문이 서는 벽 이름도
                d.wall = pre + d.wall
            for x in eng.fixtures.elements:                               # 웹 뷰어 배치: 측점·높이를 세계 좌표에서
                x.host = a.name
            from annexes.annex_finish import reveal_elements
            self.annexes.append(SimpleNamespace(name=a.name, layout=a, engine=eng, sub=a.sub, reveal=reveal_elements(config, a)))
            self.warnings += [f"부속 박스 {a.name}: {w}" for w in eng.warnings]

    @staticmethod
    def sub_engines_of(engine) -> list:
        """본체 엔진에 붙은 박스의 작은 정거장 엔진 목록 (없으면 [])"""
        ax = getattr(engine, "annexes", None)
        return [a.engine for a in ax.annexes] if ax is not None else []

    @staticmethod
    def parts(a) -> list:
        """박스 엔진 중 쓰는 것 (벽·슬래브·실·마감·천장 기구)"""
        e = a.engine
        return [e.walls, e.slabs, e.rooms, e.finishes, e.fixtures]

    def engines(self, attr: str) -> list:
        """모든 박스의 같은 종류 엔진 (예: 'finishes', 'fixtures', 'rooms')"""
        return [getattr(a.engine, attr) for a in self.annexes]

    # ---------- 3D ----------
    def add_annex_mesh(self, msp):
        from engine.cad_engine import add_engine_mesh
        for a in self.annexes:
            for e in self.parts(a):
                add_engine_mesh(e, msp)
            for x in a.reveal:                                     # 개구부 둘레 마감
                layer = "FIN_FLOOR" if x.code in ("FLOOR", "FILL") else "FIN_WALL"
                x.source_element = [msp.add_3dface(f, dxfattribs={"layer": layer}) for p in x.pieces for f in PM.mesh_faces(x.cfg, p)]

    # ---------- 조각 (볼록 면 목록) ----------
    def solids(self, a) -> list:
        """[(부재 이름, (평면 레이어, 횡단 레이어, 해치), 면 목록)] — 박스 좌표가 직선이라 조각마다 볼록"""
        cfg, e, out = a.sub, a.engine, []
        for pk in e.walls.wall_packages:
            out += [(w.name, _STRUCT, PM.mesh_faces(cfg, m)) for w in pk.walls for m in w.members]
        for pk in e.slabs.slab_packages:
            out += [(s.name, (None, "SEC_CONCRETE", True), PM.mesh_faces(cfg, m)) for s in pk.slabs for m in s.members]
        out += [(pw.name, _PART, PM.mesh_faces(cfg, p)) for pw in e.rooms.partitions for p in pw.pieces]
        out += [(d.name, ("PLAN_DOOR", "SEC_DOOR", False), PM.mesh_faces(cfg, p.piece)) for d in e.rooms.doors for p in d.parts
                if p.code not in ("HANDLE", "SILL")]
        for x in e.finishes.all_elements():
            out += [(x.name, _FIN, PM.mesh_faces(cfg, p)) for p in x.pieces] + [(x.name, _FIN, b.faces()) for b in x.boxes]
        out += [(x.name, _FIN, PM.mesh_faces(cfg, p)) for x in e.fixtures.elements for p in (x.body, x.face)]
        out += [(x.name, ("PLAN_FINISH", "SEC_FINISH", False), PM.mesh_faces(x.cfg, p)) for x in a.reveal for p in x.pieces]
        return out

    # ---------- 2D ----------
    def plan_world_items(self, n: int, cut_h: float) -> list:
        """본체 층 n 평면도의 박스 항목 (세계 평면 좌표). cut_h = 층 바닥 기준 절단 높이"""
        out = []
        for a in self.annexes:
            k = n - a.layout.place.floor + 1
            sub = a.sub
            if not 1 <= k <= sub.station.floors:
                continue
            z = sub.station.floor_level(k) + cut_h
            items = []
            for eng in (a.engine.walls, a.engine.rooms, a.engine.finishes):
                items += eng.plan_items(z, k)
            if k == 1:                                             # 개구부 둘레 벽 마감·띠 (절단 높이를 지나는 조각, 조각마다 제 좌표 설정)
                for x in a.reveal:
                    base = 0.0 if x.cfg is sub else self.cfg.station.floor_level(n)
                    for p in x.pieces:
                        z0 = PM.z_off(x.cfg, p) - base
                        if x.code in ("WALL", "BAND") and z0 - 1e-9 <= cut_h < z0 + p.shape.height - 1e-9:
                            it = PM.plan_item(x.name, "PLAN_FINISH", p)
                            pts = [x.cfg.to_world(*q) for q in it.poly]
                            out.append(ViewItem(x.name, "PLAN_FINISH", u0=min(q[0] for q in pts), u1=max(q[0] for q in pts), pts=pts))
            for it in items:
                pts = [sub.to_world(*p) for p in it.poly]
                lab = None if it.label is None else (it.label[0], *sub.to_world(*it.label[1:3]), *it.label[3:])
                if not pts and lab is None:
                    continue
                if not pts:
                    out.append(ViewItem(it.name, it.layer, u0=lab[1], u1=lab[1], pts=[], label=lab))
                    continue
                layer = "PLAN_PASSAGE" if it.layer in ("STRUCT_WALL", "PLAN_WALL") else it.layer
                out.append(ViewItem(it.name, layer, u0=min(p[0] for p in pts), u1=max(p[0] for p in pts), pts=pts, label=lab))
            c = sub.to_world(sub.station.length / 2.0, -sub.station.width / 2.0 - a.layout.spec.wall_t - 1.2)
            out.append(ViewItem(a.name, "PLAN_TEXT", u0=c[0], u1=c[0], pts=[], label=(f"{a.name} ANNEX", c[0], c[1], 0.5, "PLAN_TEXT")))
        return out

    def section_items(self, sta):
        """횡단면도: 본체 측점 sta 의 횡단 연직면으로 자른 박스 부재"""
        cfg = self.cfg
        cx, cy = cfg.to_world(sta, 0.0)
        th = cfg.theta_at(sta)
        nx, ny = math.cos(th), math.sin(th)
        items = []
        for a in self.annexes:
            for name, (_, layer, hatch), faces in self.solids(a):
                poly = cut_faces_by_plane(faces, cx, cy, nx, ny)
                if poly and len(poly) >= 3:
                    items.append(ViewItem(name, layer, u0=min(w for w, _ in poly), u1=max(w for w, _ in poly), pts=poly,
                                          hatch_layer="SEC_HATCH" if hatch else None))
        return items

    def plan_items(self, cut_h, floor=1):
        return []                                                  # 평면은 plan_world_items (본체 밖 구조물과 함께 좌표 변환)

    def profile_items(self, t_cut=0.0):
        return []                                                  # 종단은 본체 밖 구조물 투영 (outer_views)
