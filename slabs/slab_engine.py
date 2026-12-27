from columns.circle_column import CircleColumn
from tunnels.tunnel_layout import end_t, is_tunnel, tunnel_section
from config.floor_trim import clip_s, exposed, overhang, trimmed
from config.widening import mid_slab_traps, outline_traps, widened
from config.master_config import StationProjectConfig
from helper import prism_member as PM
from helper.view_item import ViewItem
from openings import decompose
from openings.opening_data import OpeningData
from openings.opening_kind import OpeningKind
from openings.opening_spec import resolve_names
from slabs.rectangular_slab import RectangularSlab
from slabs.slab_data import SlabData
from slabs.slab_package import SlabPackage
from slabs.slab_piece import SlabPiece
from slabs.slab_shape_type import SlabKind, SlabShapeType


class SlabEngine:
    """바닥·중간·천장 슬래브 BIM 객체를 만들고, 3D DXF / IFC의 단일 데이터 원천이 된다.

    - 본체 바닥 슬래브는 최하층 외곽, 본체 천장 슬래브는 최상층 외곽과 같은 범위 (내공 + 양쪽 벽 두께)
    - 중간 슬래브: 내공 영역(L x W) 전체. 안쪽 면이 모든 층에서 같으므로 벽체와 체적이 겹치지 않음
    - 소속 층: 바닥 = 최하층, 중간 i = 그 위층(i+1), 천장 = 최상층
    - 오프닝(cfg.all_openings(): 직접 입력 + 계단 자동): 슬래브 번호 0 = 바닥, i = 중간 i, 층수 = 천장. 오프닝이 있는 슬래브는 직사각형 조각(SlabPiece)으로
      분해되어 3D / IFC 의 형상이 되고, 슬래브 1개는 그대로 1개의 BIM 객체로 남는다 (shape = 뚫기 전 전체 형상)
    """

    _FAMILY = {SlabKind.FLOOR: "콘크리트-바닥슬래브", SlabKind.MID: "콘크리트-중간슬래브", SlabKind.ROOF: "콘크리트-천장슬래브"}
    _CODE = {SlabKind.FLOOR: "FLOOR", SlabKind.MID: "MID", SlabKind.ROOF: "ROOF"}

    def __init__(self, config_params: StationProjectConfig):
        self.cfg = config_params
        self.sp = config_params.station
        self._wide = widened(config_params) and not is_tunnel(config_params)   # 터널 층별 내공 폭은 확폭 조각 경로를 쓰지 않음 (라이닝이 외곽)
        self.slab_packages: list[SlabPackage] = []
        self._build_slab_bim_objects()

    # ---------- 공통 ----------
    def level_name(self, floor_n: int) -> str:
        """floor_n: 1 = 최하층"""
        p = self.sp
        return p.level_name(floor_n)

    def slab_corners(self, slab: SlabData) -> tuple[float, float, float, float, float, float]:
        """(s0, s1, t0, t1, z_bot(s0), z_bot(s1))"""
        return PM.corners(self.cfg, slab)

    def _slab_defs(self):
        """(용도, 소속 층 번호, 하단 높이(바닥 슬래브 상면 기준), 두께, s0, s1, t0, t1)"""
        p = self.sp
        hw, L = p.width / 2.0, p.length
        w1, wn = p.wall_t_at(1), p.wall_t_at(p.floors)
        defs = [(SlabKind.FLOOR, 1, -p.floor_t, p.floor_t, -w1, L + w1, -hw - w1, hw + w1)]          # 최하층 외곽
        for i in range(1, p.floors):              # 중간층 바닥 슬래브: 상면이 윗층 바닥 높이, 내공 영역 전체
            hm = p.width_at(i) / 2.0 if is_tunnel(self.cfg) else hw    # 터널: 가운데 = 아래층 내공 폭 (그 밖은 날개)
            defs.append((SlabKind.MID, i + 1, p.floor_level(i + 1) - p.mid_t_at(i), p.mid_t_at(i), 0.0, L, -hm, hm))
        if is_tunnel(self.cfg):           # 터널 단면: 바닥 = 아치 내공 바닥 폭 × 단부 막이까지, 천장 슬래브 없음 (그 위는 라이닝)
            a, w = tunnel_section(self.cfg).half, end_t(self.cfg)
            defs[0] = (SlabKind.FLOOR, 1, -p.floor_t, p.floor_t, -w, L + w, -a, a)
            return defs
        from shafts.shaft_layout import center, is_shaft, slab_circle
        if is_shaft(self.cfg):            # 원형 수직구: 원형 구간 바닥·천장 = 라이닝 바깥 원 (외곽 사각형에서 귀를 뺌), 천장 두께 0 = 없음
            cs, ct = center(self.cfg)
            r = slab_circle(self.cfg, -p.floor_t, p.floor_t, True)
            if r is not None:
                defs[0] = (SlabKind.FLOOR, 1, -p.floor_t, p.floor_t, cs - r, cs + r, ct - r, ct + r)
            if p.roof_t <= 0:
                return defs
            r = slab_circle(self.cfg, p.height - p.roof_t, p.roof_t, True)
            if r is not None:
                defs.append((SlabKind.ROOF, p.floors, p.height - p.roof_t, p.roof_t, cs - r, cs + r, ct - r, ct + r))
                return defs
        defs.append((SlabKind.ROOF, p.floors, p.height - p.roof_t, p.roof_t, -wn, L + wn, -hw - wn, hw + wn))   # 최상층 외곽
        return defs

    def _trim_defs(self):
        """층별 길이 (config.floor_trim): (용도, 소속 층, 슬래브 번호, 하단 높이, 두께, 사다리꼴 조각).
        중간 = 아래층 내공 ∩ 위층 외곽 s 범위, 위층이 없는 아래층 부분 = 천장 두께(하면 = 중간 슬래브 하면) 아래층 외곽,
        아래층이 없는 위층 부분 = 바닥 두께(상면 = 위층 FL) 위층 외곽. 슬래브 번호는 그 높이의 번호 (오프닝이 같은 번호로 뚫음)"""
        p = self.sp
        n = p.floors
        defs = [(SlabKind.FLOOR, 1, 0, -p.floor_t, p.floor_t, outline_traps(self.cfg, 1, *p.s_outer(1)))]
        for i in range(1, n):
            up0, up1 = p.s_outer(i + 1)
            c0, c1 = p.s_clear(i)
            mid = clip_s(mid_slab_traps(self.cfg, i), max(c0, up0), min(c1, up1))
            z_mid = p.floor_level(i + 1) - p.mid_t_at(i)
            if mid:
                defs.append((SlabKind.MID, i + 1, i, z_mid, p.mid_t_at(i), mid))
            ex = [t for a, b in exposed(self.cfg, i) for t in outline_traps(self.cfg, i, a, b)]
            if ex:
                defs.append((SlabKind.ROOF, i, i, z_mid, p.roof_t, ex))
            ov = [t for a, b in overhang(self.cfg, i + 1) for t in outline_traps(self.cfg, i + 1, a, b)]
            if ov:
                defs.append((SlabKind.FLOOR, i + 1, i, p.floor_level(i + 1) - p.floor_t, p.floor_t, ov))
        defs.append((SlabKind.ROOF, n, n, p.height - p.roof_t, p.roof_t, outline_traps(self.cfg, n, *p.s_outer(n))))
        return defs

    def _build_trimmed(self, names, by_level):
        from helper import trap_region as TR
        for kind, floor_n, slab_no, z_lo, thick, traps in self._trim_defs():
            level = self.level_name(floor_n)
            package = by_level.setdefault(level, SlabPackage(level=level, package_id=f"PKG_{level}_SLABS"))
            s0, s1 = min(t[0] for t in traps), max(t[1] for t in traps)
            t0, t1 = min(min(t[2], t[4]) for t in traps), max(max(t[3], t[5]) for t in traps)
            pos_x, pos_y, pos_z, shape = self._member_dims(s0, s1, t0, t1, z_lo, thick)
            slab = SlabData(
                name=f"SLAB_{level}_{self._CODE[kind]}", family_name=self._FAMILY[kind], type_name=f"{int(round(thick * 1000))}mm",
                level=level, pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, rotation=0.0, material="Concrete_C24",
                kind=kind, shape_type=SlabShapeType.RECTANGLE, shape=shape, slab_no=slab_no)
            mine = lambda sp: TR.area(TR.intersect(traps, [TR.rect(sp.s_start, sp.s_end, sp.t_lo, sp.t_hi)])) > 1e-9
            self._cut_openings(slab, names, (0.0, 0.0, 0.0, 0.0), z_lo, thick, traps=traps, keep=mine)
            slab.cut_traps = True
            region = (s0, s1, t0, t1)
            polys = [(nm, poly) for nm, no, poly in self.cfg.induced_slab if no == slab_no]
            shared = [q for _, no, ts in self.cfg.shared_cut if no == slab_no for q in ts]
            if polys or shared:
                self._cut_polys(slab, polys, region, z_lo, thick, extra=shared)
            if self.cfg.cuts:
                self._cut_by_stations(slab, kind, floor_n, region, z_lo, thick)
            package.add_slab(slab)

    # ---------- 생성 ----------
    def _build_slab_bim_objects(self):
        p = self.sp
        from shafts.shaft_layout import is_shaft
        if min(p.floor_t, p.mid_t, *(p.mid_t_at(i) for i in range(1, p.floors))) <= 0 or p.roof_t < 0 or (p.roof_t == 0 and not is_shaft(self.cfg)):
            raise ValueError("슬래브 두께는 0보다 커야 합니다.")
        if any(p.clear_height(n) <= 0 for n in range(1, p.floors + 1)):
            raise ValueError("층 높이가 위쪽 슬래브 두께보다 작거나 같습니다.")

        self.openings = self.cfg.all_openings()          # 직접 입력 + 계단 자동 오프닝
        names = resolve_names(self.openings)
        by_level: dict[str, SlabPackage] = {}
        if trimmed(self.cfg):
            self._build_trimmed(names, by_level)
            self.slab_packages = sorted(by_level.values(), key=lambda k: -self._level_no(k.level))
            return
        for slab_no, (kind, floor_n, z_lo, thick, s0, s1, t0, t1) in enumerate(self._slab_defs()):
            level = self.level_name(floor_n)
            package = by_level.setdefault(level, SlabPackage(level=level, package_id=f"PKG_{level}_SLABS"))
            name = f"SLAB_{level}_{self._CODE[kind]}"
            type_name = f"{int(round(thick * 1000))}mm"
            pos_x, pos_y, pos_z, shape = self._member_dims(s0, s1, t0, t1, z_lo, thick)
            slab = SlabData(
                name=name, family_name=self._FAMILY[kind], type_name=type_name, level=level,
                pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, rotation=0.0, material="Concrete_C24",
                kind=kind, shape_type=SlabShapeType.RECTANGLE, shape=shape, slab_no=slab_no)
            if self._wide:
                self._widen(slab, kind, floor_n, names, z_lo, thick)
            else:
                self._cut_openings(slab, names, (s0, s1, t0, t1), z_lo, thick)
            polys = [(n, poly) for n, no, poly in self.cfg.induced_slab if no == slab_no]
            shared = [p for _, no, traps in self.cfg.shared_cut if no == slab_no for p in traps]
            if polys or shared:                                    # 다른 정거장 슬래브 오프닝이 닿는 자리 (기운 사각형), 공유 슬래브 영역
                self._cut_polys(slab, polys, (s0, s1, t0, t1), z_lo, thick, extra=shared)
            if self.cfg.cuts:
                self._cut_by_stations(slab, kind, floor_n, (s0, s1, t0, t1), z_lo, thick)
            if is_shaft(self.cfg):                                 # 원형 수직구: 원형 구간 슬래브는 원 밖(귀)을 뺌
                self._clip_circle(slab, kind, (s0, s1, t0, t1), z_lo, thick)
            package.add_slab(slab)
        # 최하층(바닥) → 최상층(천장) 순서 유지
        self.slab_packages = sorted(by_level.values(), key=lambda k: -self._level_no(k.level))

    def _member_dims(self, s0, s1, t0, t1, z_lo, thick):
        """(s0~s1) x (t0~t1) 직사각 부재의 (pos_x, pos_y, pos_z, 형상). z_lo = 바닥 슬래브 상면 기준 하단 높이"""
        p = self.sp
        lv0, lv1 = self.cfg.lv(s0) - p.offset, self.cfg.lv(s1) - p.offset
        shape = RectangularSlab(length=s1 - s0, width=t1 - t0, thickness=thick, rise=lv1 - lv0,
                                curve_factor=PM.curve_factor(self.cfg, s0, s1, (t0 + t1) / 2.0))
        return ((s0 + s1) / 2.0, (t0 + t1) / 2.0, self.cfg.lv((s0 + s1) / 2.0) - p.offset + z_lo, shape)

    def _widen(self, slab: SlabData, kind, floor_n: int, names: list, z_lo: float, thick: float):
        """확폭이 있으면 슬래브 = 사다리꼴 조각들: 바닥/천장 = 그 층 바깥면 사이(단부 벽 포함), 중간 = mid_slab_traps.
        오프닝은 직사각형 조각에서만 뺌 (사선 전이부에 걸리면 오류). 슬래브 shape 는 조각을 모두 담는 범위"""
        p = self.sp
        if kind == SlabKind.MID:
            traps = mid_slab_traps(self.cfg, floor_n - 1)
        else:
            w = p.wall_t_at(floor_n)
            traps = outline_traps(self.cfg, floor_n, -w, p.length + w)
        self._cut_openings(slab, names, (0.0, 0.0, 0.0, 0.0), z_lo, thick, traps=traps)
        s0, s1 = min(t[0] for t in traps), max(t[1] for t in traps)
        t0, t1 = min(min(t[2], t[4]) for t in traps), max(max(t[3], t[5]) for t in traps)
        slab.pos_x, slab.pos_y, slab.pos_z, slab.shape = self._member_dims(s0, s1, t0, t1, z_lo, thick)

    def _trap_piece(self, name, s0, s1, t0a, t1a, t0b, t1b, z_lo, thick) -> SlabPiece:
        pos_x, pos_y, pos_z, shape = self._member_dims(s0, s1, (t0a + t0b) / 2.0, (t1a + t1b) / 2.0, z_lo, thick)
        rect = abs(t0a - t0b) < 1e-9 and abs(t1a - t1b) < 1e-9
        return SlabPiece(name=name, pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, shape=shape,
                         trap=None if rect else (t0a, t1a, t0b, t1b))

    def _cut_openings(self, slab: SlabData, names: list, region: tuple, z_lo: float, thick: float, traps=None, keep=None):
        """이 슬래브를 뚫는 오프닝 BIM 객체를 만들고, 남은 부분을 직사각형 조각으로 분해.
        keep(오프닝 입력) = 이 슬래브에 닿는 오프닝만 (층별 길이: 같은 번호 슬래브가 여럿)"""
        specs = [(n, sp) for n, sp in zip(names, self.openings) if slab.slab_no in sp.slabs and (keep is None or keep(sp))]
        if not specs and traps is None:
            return
        holes = []
        for n, sp in specs:
            s0, s1, t0, t1 = sp.s_start, sp.s_end, sp.t_lo, sp.t_hi
            pos_x, pos_y, pos_z, shape = self._member_dims(s0, s1, t0, t1, z_lo, thick)
            slab.openings.append(OpeningData(
                name=f"OPEN_{n}_{slab.name}", family_name="슬래브 오프닝", type_name=sp.kind.label,
                level=slab.level, pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, kind=sp.kind, slab_name=slab.name,
                shape=shape, s_range=(s0, s1), t_range=(t0, t1)))
            holes.append((s0, s1, t0, t1))
        if traps is not None:                                  # 확폭: 사다리꼴 조각 (직사각형 조각에서만 오프닝을 뺌)
            k = 0
            for s0, s1, t0a, t1a, t0b, t1b in traps:
                rect = abs(t0a - t0b) < 1e-9 and abs(t1a - t1b) < 1e-9
                hit = [h for h in holes if decompose.overlap_area((s0, s1, min(t0a, t0b), max(t1a, t1b)), h) > 1e-9]
                if hit and not rect:
                    raise ValueError(f"{slab.name}: 오프닝이 확폭 사선 전이부(s {s0:.2f} ~ {s1:.2f})에 걸립니다")
                parts = decompose.subtract_rects((s0, s1, t0a, t1a), hit) if hit else [None]
                for r in parts:
                    k += 1
                    if r is None:
                        slab.pieces.append(self._trap_piece(f"{slab.name}_P{k}", s0, s1, t0a, t1a, t0b, t1b, z_lo, thick))
                    else:
                        slab.pieces.append(self._trap_piece(f"{slab.name}_P{k}", r[0], r[1], r[2], r[3], r[2], r[3], z_lo, thick))
            return
        for k, rect in enumerate(decompose.subtract_rects(region, holes), start=1):
            pos_x, pos_y, pos_z, shape = self._member_dims(*rect, z_lo, thick)
            slab.pieces.append(SlabPiece(name=f"{slab.name}_P{k}", pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, shape=shape))

    def _cut_polys(self, slab: SlabData, polys: list, region: tuple, z_lo: float, thick: float, extra=()):
        """다각형 개구부를 뺀 사다리꼴 조각으로 다시 나눔 (정거장 연결: 상대 정거장 오프닝, 상대 좌표에서 기운 사각형)"""
        from helper import trap_region as TR
        base = []
        for m in slab.pieces or [None]:
            if m is None:
                base.append(TR.rect(*region))
                continue
            s0, s1 = PM.s_range(m)
            tr = getattr(m, "trap", None)
            base.append((s0, s1, *tr) if tr else TR.rect(s0, s1, *PM.t_range(m)))
        holes = [p for _, poly in polys for p in TR.polygon(poly)] + list(extra)       # extra = 공유 슬래브 영역 (사다리꼴, 개구부 아님)
        left = TR.subtract(base, holes)
        if abs(TR.area(left) - TR.area(base)) < 1e-9:
            return
        slab.pieces = [self._trap_piece(f"{slab.name}_P{k}", *p, z_lo, thick) for k, p in enumerate(left, start=1)]
        slab.cut_traps = True
        for n, poly in polys:
            ss, ts = [p[0] for p in poly], [p[1] for p in poly]
            pos_x, pos_y, pos_z, shape = self._member_dims(min(ss), max(ss), min(ts), max(ts), z_lo, thick)
            slab.openings.append(OpeningData(
                name=f"OPEN_{n}_{slab.name}", family_name="슬래브 오프닝", type_name=OpeningKind.STATION_LINK.label,
                level=slab.level, pos_x=pos_x, pos_y=pos_y, pos_z=pos_z, kind=OpeningKind.STATION_LINK, slab_name=slab.name,
                shape=shape, s_range=(min(ss), max(ss)), t_range=(min(ts), max(ts)), poly=list(poly)))

    def _clip_circle(self, slab: SlabData, kind, region: tuple, z_lo: float, thick: float):
        """수직구 원형 구간 슬래브: 바닥·천장 = 라이닝 바깥 원, 중간 = 라이닝 안 원 (원 = 라이닝과 같은 꼭짓점 다각형)"""
        from helper import trap_region as TR
        from shafts.shaft_layout import circle_local, slab_circle
        r = slab_circle(self.cfg, z_lo, thick, kind != SlabKind.MID)
        if r is None:
            return
        corners = TR.subtract([TR.rect(*region)], TR.polygon(circle_local(self.cfg, r)))
        self._cut_polys(slab, [], region, z_lo, thick, extra=corners)

    def _cut_by_stations(self, slab: SlabData, kind, floor_n: int, region: tuple, z_lo: float, thick: float):
        """관통 절단 (config.station_cut): 바닥·천장 = 앞 정거장 외곽, 중간(아래층 위) = 외곽 + 아래층 새 벽 자리를 뺌.
        자르는 높이를 지나는 슬래브는 그 아래 부분을 남김"""
        from config.station_cut import cut_parts
        from helper import trap_region as TR
        below = floor_n - 1 if kind == SlabKind.MID else floor_n           # 중간 슬래브는 아래층 벽이 지나감
        mid = kind == SlabKind.MID

        def holes_of(c):                                                  # 자르는 높이 아래 슬래브는 cut_parts 가 그대로 둠
            return c.foot + (c.bands.get(below, []) if mid else [])
        new, hit = [], False
        for m in slab.pieces or [None]:
            if m is None:
                base = TR.rect(*region)
            else:
                ms0, ms1 = PM.s_range(m)
                tr = getattr(m, "trap", None)
                base = (ms0, ms1, *tr) if tr else TR.rect(ms0, ms1, *PM.t_range(m))
            parts = cut_parts(self.cfg, base, z_lo, z_lo + thick, holes_of)
            if parts is None:
                new.append(m if m is not None else self._trap_piece("", *base, z_lo, thick))
                continue
            hit = True
            new += [self._trap_piece("", *t, a, b - a) for t, a, b in parts if b - a > 1e-6 and t[1] - t[0] > 1e-6]
        if hit:
            for k, m in enumerate(new, start=1):
                m.name = f"{slab.name}_P{k}"
            slab.pieces = new
            slab.cut_traps = True

    @staticmethod
    def _rect_hits_column(rect, col, tol: float = 1e-6) -> bool:
        """직사각형 (s0, s1, t0, t1) 이 기둥 평면 단면과 겹치는가 (원기둥은 원, 사각기둥은 사각형으로 정확히 판정)"""
        s0, s1, t0, t1 = rect
        if isinstance(col.shape, CircleColumn):
            nx, ny = min(max(col.pos_x, s0), s1), min(max(col.pos_y, t0), t1)
            return ((col.pos_x - nx) ** 2 + (col.pos_y - ny) ** 2) ** 0.5 < col.shape.radius - tol
        hs, ht = col.shape.half_s, col.shape.half_t
        return min(s1, col.pos_x + hs) - max(s0, col.pos_x - hs) > tol and min(t1, col.pos_y + ht) - max(t0, col.pos_y - ht) > tol

    def check_columns(self, column_engine):
        """오프닝이 기둥을 관통하지 않는지 검사. 슬래브 번호 k 의 오프닝은 그 아래 k층과 위 k+1층 기둥과 만난다"""
        by_floor = {n: [c for pk in column_engine.column_packages if pk.level == self.level_name(n) for c in pk.columns]
                    for n in range(1, self.sp.floors + 1)}
        for package in self.slab_packages:
            for slab in package.slabs:
                for op in slab.openings:
                    rect = (*op.s_range, *op.t_range)
                    for floor_n in (slab.slab_no, slab.slab_no + 1):
                        for col in by_floor.get(floor_n, []):
                            if self._rect_hits_column(rect, col):
                                raise ValueError(f"{op.name}: 오프닝이 {self.level_name(floor_n)} 기둥 {col.name} 과(와) 겹칩니다 "
                                                 "(오프닝 위치 또는 기둥 배치를 확인하세요)")

    def _level_no(self, level: str) -> int:
        return next(n for n in range(1, self.sp.floors + 1) if self.level_name(n) == level)

    # ---------- 작도 ----------
    def add_slab_mesh(self, msp):
        """3D 절대 좌표계 메쉬 (직선: 각기둥, 곡선: 선형을 따르는 스윕). 한 번만 호출할 것"""
        for package in self.slab_packages:
            for slab in package.slabs:
                faces = [f for m in slab.members for f in PM.mesh_faces(self.cfg, m)]
                slab.source_element = [msp.add_3dface(f, dxfattribs={"layer": "STRUCT_SLAB"}) for f in faces]

    # ---------- 2D 도면 (BIM 객체에서 직접 생성) ----------
    def _holes_at_sta(self, slab: SlabData, sta: float):
        """측점 sta 의 횡단면이 자르는 오프닝의 t 구간"""
        tol = 1e-9
        return [op.t_range for op in slab.openings if op.s_range[0] - tol <= sta < op.s_range[1] - tol]

    def section_items(self, sta):
        """횡단면도: 측점 sta 의 절단면에 걸리는 슬래브 (오프닝이 잘리면 그 구간은 비움, 중간 슬래브는 층 이름 라벨 포함)"""
        items = []
        half_w = self.sp.width / 2.0 + self.sp.max_wall_t        # 라벨은 가장 바깥 벽 밖에
        for package in self.slab_packages:
            for sl in package.slabs:
                if self._wide or sl.cut_traps:              # 확폭·기운 연결 개구부: 조각마다 (오프닝은 조각에서 이미 빠짐)
                    for k, m in enumerate(m for m in sl.pieces if PM.section_rect(self.cfg, m, sta)):
                        t0, t1, zb = PM.section_rect(self.cfg, m, sta)
                        th = sl.shape.thickness
                        label = (f"{package.level} SLAB", half_w + 1.0, zb + th / 2.0, 0.4, "SEC_TEXT") \
                            if sl.kind == SlabKind.MID and k == 0 else None
                        items.append(ViewItem.rect(sl.name, "SEC_CONCRETE", t0, t1, zb, zb + th, hatch_layer="SEC_HATCH",
                                                   label=label))
                    continue
                cut = PM.section_rect(self.cfg, sl, sta)
                if not cut:
                    continue
                t0, t1, zb = cut
                th = sl.shape.thickness
                spans = decompose.subtract_intervals(t0, t1, self._holes_at_sta(sl, sta))
                for k, (a, b) in enumerate(spans):
                    label = (f"{package.level} SLAB", half_w + 1.0, zb + th / 2.0, 0.4, "SEC_TEXT") \
                        if sl.kind == SlabKind.MID and k == 0 else None
                    items.append(ViewItem.rect(sl.name, "SEC_CONCRETE", a, b, zb, zb + th,
                                               hatch_layer="SEC_HATCH", label=label))
        return items

    def profile_items(self, t_cut=0.0):
        """종단면도(t = t_cut 절단, 기본 선형 중심): 절단면을 지나는 슬래브 (절단면이 오프닝을 지나면 그 s 구간은 비움)"""
        items = []
        for package in self.slab_packages:
            for sl in package.slabs:
                if self._wide or sl.cut_traps:              # 확폭·기운 연결 개구부: 조각마다
                    items += [PM.profile_view(self.cfg, m, "PROF_CONCRETE", hatch_layer="PROF_HATCH")
                              for m in sl.pieces if PM.cut_by_centerline(m, t_cut)]
                    continue
                if not PM.cut_by_centerline(sl, t_cut):
                    continue
                holes = [op.s_range for op in sl.openings if op.t_range[0] - 1e-9 <= t_cut < op.t_range[1] - 1e-9]
                if not holes:
                    items.append(PM.profile_view(self.cfg, sl, "PROF_CONCRETE", hatch_layer="PROF_HATCH"))
                    continue
                s0, s1 = PM.s_range(sl)
                for a, b in decompose.subtract_intervals(s0, s1, holes):
                    mid = (a + b) / 2.0
                    part = SlabPiece(name=sl.name, pos_x=mid, pos_y=sl.pos_y,
                                     pos_z=self.cfg.lv(mid) - self.sp.offset + PM.z_off(self.cfg, sl),
                                     shape=RectangularSlab(length=b - a, width=sl.shape.width, thickness=sl.shape.thickness))
                    items.append(PM.profile_view(self.cfg, part, "PROF_CONCRETE", hatch_layer="PROF_HATCH"))
        return items
