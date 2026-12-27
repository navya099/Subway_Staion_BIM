import math
import os
import ezdxf

from tunnels.tunnel_engine import TunnelEngine
from shafts.shaft_engine import ShaftEngine
from tunnels.tunnel_layout import tunnel_section
from columns.column_engine import ColumnEngine
from config.cadconfig import LAYER_DEFINITIONS
from config.master_config import StationProjectConfig
from config.output_config import PLAN_CUT_H
from exporter.dae_exporter import export_dae
from exporter.ifc_exporter import IFCExporter
from helper.view_item import ViewItem, draw_view_items
from platforms.platform_engine import PlatformEngine
from rooms.room_engine import RoomEngine
from slabs.slab_engine import SlabEngine
from entrances.entrance_engine import EntranceEngine
from elevators.elevator_engine import ElevatorEngine
from elevators.ext_ev_engine import ExtEvEngine
from engine import outer_views as OV
from engine.face_sink import FaceSink
from escalators.escalator_engine import EscalatorEngine
from finishes.finish_engine import FinishEngine
from annexes.annex_engine import AnnexEngine
from engine.linked_engine import LinkedEngine
from fixtures.corridor_fixtures import CorridorFixtureEngine
from fixtures.fixture_engine import FixtureEngine
from props.prop_engine import PropEngine
from passages.passage_engine import PassageEngine
from roofexits.roofexit_engine import RoofExitEngine
from rooftowers.tower_engine import RoofTowerEngine
from passages.passage_finish_engine import PassageFinishEngine
from psds.psd_engine import PsdEngine
from railings.railing_engine import RailingEngine
from smokewalls.smoke_engine import SmokeBarrierEngine
from signs.sign_engine import SignEngine
from stairs.stair_engine import StairEngine
from tactiles.tactile_engine import TactileEngine
from ventilations.vent_engine import VentEngine
from walls.wall_engine import WallEngine



MESH_HOOKS = ("add_platform_mesh", "add_slab_mesh", "add_wall_mesh", "add_column_mesh", "add_girder_mesh", "add_stair_mesh", "add_escalator_mesh", "add_passage_mesh", "add_vent_mesh", "add_elevator_mesh", "add_partition_mesh", "add_finish_mesh", "add_entrance_mesh", "add_ext_ev_mesh", "add_roof_exit_mesh", "add_roof_tower_mesh", "add_tactile_mesh", "add_psd_mesh", "add_sign_mesh", "add_railing_mesh", "add_smoke_mesh", "add_passage_finish_mesh", "add_fixture_mesh", "add_prop_mesh", "add_annex_mesh", "add_linked_mesh", "add_tunnel_mesh", "add_shaft_mesh")


def add_engine_mesh(engine, msp):
    """엔진 하나의 3D 메쉬 (가진 add_*_mesh 를 모두 부름 — 부속 박스의 작은 정거장 엔진도 같은 길)"""
    for hook in MESH_HOOKS:
        if hasattr(engine, hook):
            getattr(engine, hook)(msp)


class StationCADEngine:
    def __init__(self, config: StationProjectConfig):
        config.validate()
        self.cfg = config
        # --- [서브 부재 엔진 등록 리스트] ---
        # 추후 ColumnEngine, StairEngine 구현 시 이 리스트에 추가만 하면 자동 연동!
        self.platform = PlatformEngine(config)
        self.slabs = SlabEngine(config)
        self.walls = WallEngine(config)
        self.columns = ColumnEngine(config)
        from girders.girder_engine import GirderEngine
        self.girders = GirderEngine(config)                      # 보강 거더 (슬래브 아래 보)
        self.stairs = StairEngine(config)
        self.escalators = EscalatorEngine(config)
        self.elevators = ElevatorEngine(config)
        self.passages = PassageEngine(config)
        self.entrances = EntranceEngine(config)
        self.ext_evs = ExtEvEngine(config)
        self.roof_exits = RoofExitEngine(config)                 # 지붕 위 출입구 구조 (지상 구간 계단·ESC 는 출입구 엔진)
        self.roof_towers = RoofTowerEngine(config)               # 지붕 위 환기탑·U자 계단 지상 출구 둘레 벽
        self.vents = VentEngine(config)
        self.rooms = RoomEngine(config)
        self.finishes = FinishEngine(config, self.columns)
        self.fixtures = FixtureEngine(config, self.finishes)
        self.tactiles = TactileEngine(config, self.columns, self.finishes)
        self.psds = PsdEngine(config)
        self.signs = SignEngine(config)
        self.railings = RailingEngine(config)
        self.smokes = SmokeBarrierEngine(config)
        self.passage_finishes = PassageFinishEngine(config)
        self.corridor_fixtures = CorridorFixtureEngine(config, self.passage_finishes, self.entrances)
        self.annexes = AnnexEngine(config) if config.annexes else None
        self.tunnel = TunnelEngine(config)                       # 터널 단면 본체 (라이닝·단부 막이·슬래브 날개 — 개착 박스면 빈 엔진)
        self.shaft = ShaftEngine(config)                         # 원형 수직구 본체 (라이닝·박스 벽 — 그 밖이면 빈 엔진)
        self.props = PropEngine(config, self)
        self.slabs.check_columns(self.columns)
        self.stairs.check_columns(self.columns)
        self.escalators.check_columns(self.columns)
        self.sub_engines = [self.platform, self.slabs, self.walls, self.columns, self.girders, self.stairs, self.escalators, self.elevators,
                            self.passages, self.entrances, self.ext_evs, self.roof_exits, self.roof_towers, self.vents, self.rooms, self.finishes, self.tactiles, self.psds, self.signs,
                            self.railings, self.smokes, self.passage_finishes, self.fixtures, self.corridor_fixtures, self.props]
        if self.tunnel.elements:
            self.sub_engines.insert(3, self.tunnel)
        if self.shaft.elements:
            self.sub_engines.insert(3, self.shaft)
        if self.annexes is not None:
            self.sub_engines.append(self.annexes)
        self.linked = LinkedEngine(config) if config.linked else None     # 다중 정거장 (환승 — 붙은 정거장)
        if self.linked is not None:
            self.sub_engines.append(self.linked)
    @property
    def warnings(self) -> list:
        """모델은 만들었지만 사용자가 알아야 할 경고 (예: 출구통로 천장이 내공에 들어가지 않음 — 통로 확대 필요)"""
        return [w for e in self.sub_engines for w in getattr(e, "warnings", None) or []]

    @staticmethod
    def _save(doc, filename):
        filename = str(filename)
        os.makedirs(os.path.dirname(os.path.abspath(filename)), exist_ok=True)
        doc.saveas(filename)

    def _init_doc(self) -> tuple[ezdxf.document.Drawing, ezdxf.layouts.Modelspace]:
        doc = ezdxf.new('R2000')
        msp = doc.modelspace()
        for name, attribs in LAYER_DEFINITIONS.items():
            if name not in doc.layers:
                doc.layers.add(name, **attribs)
        return doc, msp

    # --- [1. 3D 메쉬 생성 엔진] ---
    def generate_3d_dxf(self, filename="output/정거장3d모델.dxf") -> str:
        doc = self.build_3d_doc()
        self._save(doc, filename)
        return os.path.abspath(filename)

    def build_3d_doc(self) -> ezdxf.document.Drawing:
        """3D 모델 DXF 문서 (저장 안 함 — 미리보기도 이 문서를 그림)"""
        doc, msp = self._init_doc()

        # 선형은 Alignment 인터페이스로만 접근: 중심선은 선형 전 구간, 부재 배치는 world(s, t) 변환
        a = self.cfg.align
        msp.add_polyline3d([(*a.point_at(st), a.elevation_at(st)) for st in a.polyline_stations()],
                           dxfattribs={"layer": "ALIGNMENT_CL"})

        self._add_3d(msp)
        return doc

    def build_3d_faces(self) -> list:
        """3D 모델의 3DFACE 목록 (FaceRef) — DXF 문서를 만들지 않아 빠름 (웹 뷰어 자료). 순서·좌표는 build_3d_doc 과 같음"""
        sink = FaceSink()
        self._add_3d(sink)
        return sink.faces

    def _add_3d(self, msp):
        # 모든 부재는 객체당 1회 작도 (구배는 부재 자체의 rise로 표현)
        for engine in self.sub_engines:
            add_engine_mesh(engine, msp)

    # --- [2D 공통] ---
    PLAN_CUT_H = PLAN_CUT_H   # 평면도 절단 높이 기본값 (각 층 바닥 슬래브 상면 기준, m)

    def _fmt_sta(self, s: float) -> str:
        """정거장 로컬 거리 s → 절대 측점 문자열 (예: 134.45 → 0+134.45)"""
        sta = self.cfg.station.start_station + s
        km = int(sta // 1000)
        return f"{km}+{sta - km * 1000:06.2f}"

    def _collect(self, hook: str, *args):
        """서브 엔진 중 hook 메서드를 가진 엔진의 ViewItem 을 모두 모음"""
        items = []
        for engine in self.sub_engines:
            if hasattr(engine, hook):
                items.extend(getattr(engine, hook)(*args))
        return items

    # --- [2. 2D 횡단면도 생성 엔진] --- (측점 sta 의 절단면을 BIM 객체에서 직접 추출)
    def generate_section_dxf(self, sta_list: list[float], filename="output/정거장단면도.dxf") -> str:
        doc = self.build_section_doc(sta_list)
        self._save(doc, filename)
        return os.path.abspath(filename)

    def build_section_doc(self, sta_list: list[float]) -> ezdxf.document.Drawing:
        """횡단면도 DXF 문서 (sta_list = 정거장 로컬 거리 s 목록, 가로로 늘어놓음)"""
        doc, msp = self._init_doc()
        p = self.cfg.station
        half_w = p.width / 2.0 + p.max_wall_t                    # 가장 바깥 외곽 기준 (내공 + 가장 두꺼운 벽)
        top_h = p.height
        if p.section == "tunnel":                                 # 터널 단면: 라이닝 외곽
            sec = tunnel_section(self.cfg)
            half_w, top_h = sec.outer_half, sec.top
        drawing_spacing = 2 * half_w * 2.5
        for idx, sta in enumerate(sta_list):
            x_offset = idx * drawing_spacing
            align_lv = self.cfg.lv(sta)

            floor_top_z = align_lv - p.offset
            floor_bot_z = floor_top_z - p.floor_t
            roof_top_z = max([floor_top_z + top_h] + [x.layout.top for x in self.roof_towers.towers])   # 제목은 지붕 위 환기탑 위로

            # 주석 및 중심선
            msp.add_text(f"SECTION STA. {self._fmt_sta(sta)} (SLOPE {self.cfg.grade_permil(sta):.2f}‰)", dxfattribs={'height': 1.0, 'layer': 'SEC_TEXT'}).set_placement((x_offset, roof_top_z + 3.0))
            msp.add_line((x_offset, floor_bot_z - 2.0), (x_offset, roof_top_z + 2.0), dxfattribs={'layer': 'SEC_CENTER'})
            msp.add_text("C.L.", dxfattribs={'height': 0.6, 'layer': 'SEC_TEXT'}).set_placement((x_offset + 0.2, roof_top_z + 1.0))

            msp.add_text(f"Align.L = {align_lv:.2f}m", dxfattribs={'height': 0.5, 'layer': 'SEC_TEXT'}).set_placement((x_offset + half_w + 1.0, align_lv))
            msp.add_line((x_offset - half_w - 0.5, align_lv), (x_offset + half_w + 0.5, align_lv), dxfattribs={'layer': 'SEC_CENTER'})

            # 부재 단면: 각 엔진(벽체·슬래브·승강장·기둥)이 자기 객체의 절단면을 제공
            draw_view_items(msp, self._collect('section_items', sta), du=x_offset)
        return doc

    # --- [3. 2D 평면도 생성 엔진] --- (층별 절단 높이 FL+cut_h 기준)
    def generate_plan_dxf(self, filename="output/정거장평면도.dxf", mode="auto", floors=None, cut_h=None) -> str:
        """평면도. mode: 'developed' = 선형을 곧게 편 전개 평면도 (s → x, t → y),
        'world' = WCS 실제 평면도 (곡선을 따라 휜 모양), 'auto' = 직선 선형은 전개, 곡선 선형은 WCS.
        floors: 출력할 층 번호 목록 (1 = 최하층, 기본 [1]). 여러 층이면 아래층부터 위로 세로로 늘어놓음
        (첫 층만 실제 좌표, 나머지는 위로 평행 이동). cut_h: 각 층 바닥(FL) 기준 절단 높이 (기본 PLAN_CUT_H)"""
        doc = self.build_plan_doc(mode, floors, cut_h)
        self._save(doc, filename)
        return os.path.abspath(filename)

    def build_plan_doc(self, mode="auto", floors=None, cut_h=None) -> ezdxf.document.Drawing:
        """평면도 DXF 문서 (인자는 generate_plan_dxf 와 같음)"""
        if mode not in ("auto", "developed", "world"):
            raise ValueError(f"평면도 mode 는 auto / developed / world 중 하나여야 합니다 ({mode!r})")
        p = self.cfg.station
        floors = sorted(set(floors)) if floors else [1]
        ground = OV.ground_floor(self.cfg)                        # 지상 평면 (층수 + 1) — 지상 구조물이 있을 때만
        hi = ground if OV.has_ground(self.cfg) else p.floors
        bad = [n for n in floors if not (isinstance(n, int) and 1 <= n <= hi)]
        if bad:
            raise ValueError(f"평면도 층 번호가 범위(1~{hi}) 밖입니다: {bad}")
        cut_h = self.PLAN_CUT_H if cut_h is None else float(cut_h)
        if cut_h <= 0:
            raise ValueError(f"평면도 절단 높이는 0보다 커야 합니다 ({cut_h})")
        curved = not self.cfg.align.is_straight
        world_mode = mode == "world" or (mode == "auto" and curved)
        doc, msp = self._init_doc()
        half_w = p.width / 2.0 + p.max_wall_t                    # 가장 바깥 외곽 기준
        xy = self.cfg.to_world if world_mode else (lambda s, t: (s, t))
        if world_mode:     # 도면 윤곽(측점선 끝 포함)
            edge = [self.cfg.to_world(s, t) for s in self.cfg.sample_s(-p.max_wall_t, p.length + p.max_wall_t) for t in (-half_w - 2.0, half_w + 2.5)]
            y_lo, y_hi = min(y for _, y in edge), max(y for _, y in edge)
            title_at = (min(x for x, _ in edge), y_hi + 6.0)
        else:
            y_lo, y_hi = -half_w - 2.0, half_w + 2.5
            title_at = (0, half_w + 6.0)
        step = (y_hi - y_lo) + 20.0                               # 층 사이 세로 간격 (제목 포함)
        suffix = (" [WCS]" if world_mode else " [DEVELOPED]") if curved else ""

        for k, n in enumerate(floors):
            dv = k * step
            self._plan_frame(msp, xy, world_mode, half_w, dv)
            if n == ground:
                items = OV.body_outline_items(self.cfg)
                if p.upper is not None and p.upper.roof:                       # 지붕 위 출입구: 중층에 도착하는 에스컬레이터·계단도 (층 = 층수 + 1)
                    up = tuple(x.name for x in self.cfg.stair_layouts() + self.cfg.ustair_layouts() + self.cfg.escalator_layouts() if x.lower_floor == p.floors)
                    for eng in (self.stairs, self.escalators):
                        items += eng.plan_items(p.arrive_level(n) + cut_h, n)       # 중층에 서는 볼라드
                        items += [q for q in eng.plan_items(cut_h, p.floors) if up and q.name.startswith(up) and q.layer != "PLAN_BEYOND"
                                  and "_BOLLARD_L" not in q.name]
            else:
                items = self._collect('plan_items', p.floor_level(n) + cut_h, n)
            items = self._plan_items_world(items) if world_mode else items
            outer = OV.plan_outer_items(self, n, cut_h) + (self.annexes.plan_world_items(n, cut_h) if self.annexes is not None and n != ground else [])
            outer += self.linked.plan_world_items(n, cut_h) if self.linked is not None and n != ground else []
            items += OV.to_plan_coords(self.cfg, outer, world_mode)
            draw_view_items(msp, items, dv=dv)
            level = " GROUND" if n == ground else f" {p.level_name(n)}" if p.floors > 1 else ""
            c0, c1 = p.s_clear(n) if n != ground else (0.0, p.length)          # 층별 길이: 그 층 내공 범위
            msp.add_text(f"STATION PLAN VIEW{level} (CUT LEVEL: {'GL' if n == ground else 'FL'}+{cut_h:.1f}m, CLEAR L={c1 - c0}m, W={p.width}m, STA {self._fmt_sta(c0)} ~ {self._fmt_sta(c1)}){suffix}",
                         dxfattribs={'height': 1.5, 'layer': 'PLAN_TEXT'}).set_placement((title_at[0], title_at[1] + dv))
        return doc

    def _plan_frame(self, msp, xy, world_mode, half_w, dv):
        """평면도 바탕: 중심선 + 측점선(선형에 직교) + 측점 글자. dv = 세로 평행 이동량"""
        p = self.cfg.station
        sh = (lambda q: (q[0], q[1] + dv))
        if world_mode:
            a, base = self.cfg.align, p.start_station
            lo, hi = max(a.start_station, base - 10.0), min(a.end_station, base + p.length + 10.0)
            msp.add_lwpolyline([sh(a.point_at(st)) for st in a.sample_stations(lo, hi)], dxfattribs={'layer': 'PLAN_CENTER'})
        else:
            msp.add_line((-10.0, dv), (p.length + 10.0, dv), dxfattribs={'layer': 'PLAN_CENTER'})
        msp.add_text("C.L.", dxfattribs={'height': 1.0, 'layer': 'PLAN_TEXT'}).set_placement(sh(xy(p.length + 12.0, -0.5)))
        for i in range(int(p.length / p.sta_tick + 1e-9) + 1):   # sta_tick > 0 은 StationParameters.validate 가 보장
            cur_sta = i * p.sta_tick
            msp.add_line(sh(xy(cur_sta, -half_w - 2.0)), sh(xy(cur_sta, half_w + 2.0)), dxfattribs={'layer': 'PLAN_SECTION_LINE'})
            attribs = {'height': 0.6, 'layer': 'PLAN_TEXT'}
            if world_mode:      # 글자를 선형 방향으로 돌리되 뒤집히지 않게
                rot = math.degrees(self.cfg.theta_at(cur_sta)) % 360.0
                attribs['rotation'] = rot + 180.0 if 90.0 < rot < 270.0 else rot
            msp.add_text(f"STA.{self._fmt_sta(cur_sta)}", dxfattribs=attribs).set_placement(sh(xy(cur_sta - 1.5, half_w + 2.5)))

    def _plan_items_world(self, items):
        """전개 평면(u=s, v=t)의 윤곽을 WCS 로 변환: 직사각형은 선형을 따라 표본 측점마다 휜 다각형, 원은 중심 이동, 다각형은 꼭짓점 이동"""
        cfg, out = self.cfg, []
        for it in items:
            label = None
            if it.label:
                text, u, v, h, layer = it.label
                label = (text, *cfg.to_world(u, v), h, layer)
            if it.circle is not None:
                cu, cv, r = it.circle
                out.append(ViewItem(it.name, it.layer, circle=(*cfg.to_world(cu, cv), r), label=label))
                continue
            if it.pts is not None:                          # 다각형(출구통로 등 세계 좌표의 곧은 부재): 꼭짓점만 옮김
                out.append(ViewItem(it.name, it.layer, u0=it.u0, u1=it.u1,
                                    pts=[cfg.to_world(u, v) for u, v in it.pts], label=label))
                continue
            ss = cfg.sample_s(it.u0, it.u1)
            du = it.u1 - it.u0
            k = (lambda s: 0.0) if abs(du) < 1e-12 else (lambda s: (s - it.u0) / du)
            # 아래·위 변이 기운 사각형(구조물 확폭 사다리꼴 조각)은 측점마다 보간
            pts = [cfg.to_world(s, it.vb0 + (it.vb1 - it.vb0) * k(s)) for s in ss] + \
                  [cfg.to_world(s, it.vt0 + (it.vt1 - it.vt0) * k(s)) for s in reversed(ss)]
            out.append(ViewItem(it.name, it.layer, u0=it.u0, u1=it.u1, pts=pts, label=label))
        return out

    # --- [4. 2D 종단면도 생성 엔진] --- (선형 중심에서 offset 떨어진 연직면 절단, 기본 선형 중심)
    def generate_profile_dxf(self, filename="output/정거장종단면도.dxf", offsets=None, outer="both") -> str:
        """종단면도. offsets: 절단 축 목록 = 선형 중심에서의 직교 거리 t (m, 진행방향 왼쪽 +, 기본 [0]).
        여러 축이면 입력 순서대로 아래로 늘어놓음 (첫 축만 실제 표고, 나머지는 아래로 평행 이동)"""
        doc = self.build_profile_doc(offsets, outer)
        self._save(doc, filename)
        return os.path.abspath(filename)

    def build_profile_doc(self, offsets=None, outer="both") -> ezdxf.document.Drawing:
        """종단면도 DXF 문서 (offsets 는 generate_profile_dxf 와 같음).
        outer: 본체 밖 구조물(통로·출입구·외부 EV·환기구) 투영 both | left(+t) | right(−t) | none"""
        doc, msp = self._init_doc()
        p = self.cfg.station
        start_lv = self.cfg.lv(0)
        offsets = [0.0] if not offsets else [float(t) for t in offsets]
        lo = min(self.cfg.lv(s) for s in self.cfg.sample_s(-10.0, p.length + 10.0)) - p.offset - p.floor_t
        hi = max(self.cfg.lv(s) for s in self.cfg.sample_s(-10.0, p.length + 10.0)) - p.offset + p.height
        outer_items = OV.profile_outer_items(self, outer)
        for it in outer_items:
            lo, hi = min(lo, min(z for _, z in it.pts)), max(hi, max(z for _, z in it.pts))
        step = (hi - lo) + 15.0                                   # 축 사이 세로 간격 (제목 포함)
        label = "SLOPE" if self.cfg.align.is_straight else "GRADE AT START"

        for k, t in enumerate(offsets):
            dv = -k * step
            msp.add_line((-10.0, self.cfg.lv(-10.0) + dv), (p.length + 10.0, self.cfg.lv(p.length + 10.0) + dv), dxfattribs={'layer': 'PROF_CENTER'})
            draw_view_items(msp, self._collect('profile_items', t) + outer_items, dv=dv)
            axis = "" if t == 0 and len(offsets) == 1 else f", AXIS: C.L.{t:+.3f}m" if t else ", AXIS: C.L."
            msp.add_text(f"STATION PROFILE VIEW ({label}: {self.cfg.grade_permil(0.0):.2f}‰{axis})", dxfattribs={'height': 1.5, 'layer': 'PROF_TEXT'}).set_placement((0, max(start_lv + p.height, hi if outer_items else -1e9) + 5.0 + dv))
        return doc

    def build_path_profile_doc(self, names=None, t_off: float = 0.0) -> ezdxf.document.Drawing:
        """통로 경로 종단 DXF 문서 (통로마다 경로를 따라 펼친 종단 + 끝에 붙은 출입구, 여러 통로는 아래로 쌓음).
        names = 통로 이름 목록 (None = 모든 통로), t_off = 중심선에서 절단면까지 거리 (진행방향 왼쪽 +)"""
        from engine.path_profile import passage_profile_items, profile_bounds
        doc, msp = self._init_doc()
        names = [p.name for p in self.passages.all_passages()] if names is None else list(names)
        dv = 0.0
        prev_lo = None
        for name in names:
            items = passage_profile_items(self, name, t_off)
            x0, x1, z0, z1 = profile_bounds(items)
            if prev_lo is not None:
                dv = prev_lo - 10.0 - z1                      # 앞 그림 아래로 (제목 포함 여유)
            draw_view_items(msp, items, dv=dv)
            axis = f", AXIS: C.L.{t_off:+.3f}m" if t_off else ", AXIS: C.L."
            msp.add_text(f"PASSAGE PROFILE VIEW: {name} (developed along path{axis})",
                         dxfattribs={'height': 1.2, 'layer': 'PROF_TEXT'}).set_placement((x0, z1 + 3.0 + dv))
            prev_lo = z0 + dv
        return doc

    def generate_path_profile_dxf(self, filename="output/통로종단면도.dxf", names=None, t_off: float = 0.0) -> str:
        doc = self.build_path_profile_doc(names, t_off)
        self._save(doc, filename)
        return os.path.abspath(filename)

    def generate_dae(self, filename="output/정거장3d모델.dae", texture_dir=None) -> str:
        """텍스처 3D 모델 (COLLADA, 스케치업 둘러보기용). 결과 요약(원점·재질·텍스처 없는 재질)은 self.dae_result"""
        kw = {} if texture_dir is None else {"texture_dir": texture_dir}
        self.dae_result = export_dae(self, filename, **kw)
        return self.dae_result.path

    def generate_web(self, filename="output/정거장3d뷰어.html", frames: bool = False) -> str:
        """3D 웹 뷰어 (three.js HTML 한 파일, 인터넷 없이 열림). 결과 요약은 self.web_result"""
        from exporter.web_viewer import export_web_viewer
        self.web_result = export_web_viewer(self, filename, frames)
        return self.web_result.path

    def generate_ifc(self, output_path: str = "output/station_model.ifc") -> str:
        exporter = IFCExporter(self.cfg)
        self.export_ifc_parts(exporter)
        fills = self.linked.fills if self.linked is not None else []
        label = self.cfg.name or "신규 정거장"
        exporter.export_shared_fills([x for x in fills if x.upper == label])          # 공유 슬래브 채움 = 위 정거장 건물
        for st in (self.linked.stations if self.linked is not None else []):     # 붙은 정거장: 정거장마다 IfcBuilding
            with exporter.building(st.cfg, st.name):
                if st.kind == "full":
                    st.engine.export_ifc_parts(exporter)
                else:
                    exporter.export_slabs(st.engine.slabs)
                    exporter.export_walls(st.engine.walls)
                    exporter.export_tunnel(st.engine.tunnel)
                    exporter.export_shaft(st.engine.shaft)
                exporter.export_shared_fills([x for x in fills if x.upper == st.name])
        exporter.save(str(output_path))
        return os.path.abspath(output_path)

    def export_ifc_parts(self, exporter):
        """이 정거장의 모든 부재를 exporter 에 (exporter.config = 이 정거장 설정일 때)"""
        exporter.export_platforms(self.platform)
        exporter.export_slabs(self.slabs)
        exporter.export_walls(self.walls)
        exporter.export_tunnel(self.tunnel)
        exporter.export_shaft(self.shaft)
        exporter.export_columns(self.columns)
        exporter.export_girders(self.girders)
        exporter.export_stairs(self.stairs)
        exporter.export_escalators(self.escalators)
        exporter.export_passages(self.passages)
        exporter.export_vents(self.vents)
        exporter.export_elevators(self.elevators)
        exporter.export_rooms(self.rooms)
        exporter.export_finishes(self.finishes)
        exporter.export_passage_finishes(self.passage_finishes)
        exporter.export_tactiles(self.tactiles)
        exporter.export_fixtures(self.fixtures)
        exporter.export_fixtures(self.corridor_fixtures)
        exporter.export_props(self.props)
        exporter.export_psds(self.psds)
        exporter.export_railings(self.railings)
        exporter.export_smoke_barriers(self.smokes)
        exporter.export_signs(self.signs)
        exporter.export_entrances(self.entrances)
        exporter.export_ext_evs(self.ext_evs)
        exporter.export_roof_exits(self.roof_exits)
        exporter.export_roof_towers(self.roof_towers)
        if self.annexes is not None:
            exporter.export_annexes(self.annexes)