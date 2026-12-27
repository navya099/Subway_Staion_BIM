import dataclasses
import math

from columns.column_params import ColumnParameters
from config.alignment import Alignment
from config.alignment_config import AlignmentConfig
from config.station_config import StationParameters
from elevators.elevator_check import check_elevator_layouts, layout_elevators
from elevators.ext_ev import layout_ext_evs
from elevators.ext_ev_overlap import check_ext_ev_overlaps
from entrances.entrance_check import layout_entrances
from finishes.finish_check import check_finishes
from finishes.finish_spec import FinishSettings
from escalators.escalator_check import check_escalator_layouts, layout_escalators
from openings.opening_check import check_openings
from passages.passage_check import check_passage_layouts, layout_passages
from platforms.platform_params import PlatformParameters
from rooms.room_check import check_room_layouts, layout_rooms
from rooms.room_spec import RoomSettings, expand_floors, snap_rooms_to_clear
from stairs.stair_check import check_stair_layouts, layout_stairs
from ventilations.vent_check import check_vent_layouts, layout_vents
from tactiles.tactile_layout import check_tactile
from tactiles.tactile_spec import TactileSettings
from config.widening import check_widenings
from tunnels.tunnel_layout import check_tunnel, is_tunnel, tunnel_section
from props.prop_spec import check_props
from psds.psd_layout import check_psd
from signs.sign_layout import check_signs
from railings.railing_layout import check_railings
from railings.railing_spec import RailingSettings
from girders.girder_spec import GirderSettings
from stairs.stair_enclosure import EnclosureSettings, enclosure_rooms
from smokewalls.smoke_layout import check_smoke_barriers
from smokewalls.smoke_spec import SmokeBarrierSettings
from signs.sign_spec import SignSettings
from psds.psd_spec import PsdSettings
from trains.train_layout import check_train
from trains.train_spec import TrainSettings


@dataclasses.dataclass
class StationProjectConfig:
    """전체 BIM 프로젝트 마스터 컨피그 (모든 서브 요소 수집)"""
    station: StationParameters = dataclasses.field(default_factory=StationParameters)
    platform: PlatformParameters = dataclasses.field(default_factory=PlatformParameters)
    column: ColumnParameters = dataclasses.field(default_factory=ColumnParameters)
    align: Alignment = dataclasses.field(default_factory=AlignmentConfig)
    openings: list = dataclasses.field(default_factory=list)      # list[OpeningSpec]: 슬래브 오프닝 (직접 입력)
    stairs: list = dataclasses.field(default_factory=list)        # list[StairSpec]: 직선 계단 (위층 슬래브 오프닝 자동 생성)
    escalators: list = dataclasses.field(default_factory=list)    # list[EscalatorSpec]: 에스컬레이터 (위층 오프닝·하부 피트 자동 생성)
    passages: list = dataclasses.field(default_factory=list)      # list[PassageSpec]: 출구통로 (본체 측벽 오프닝 자동 생성)
    entrances: list = dataclasses.field(default_factory=list)     # list[EntranceSpec]: 출입구 (출구통로 끝에 이어 지표까지)
    elevators: list = dataclasses.field(default_factory=list)     # list[ElevatorSpec]: 엘리베이터 (승강로 슬래브 오프닝 자동)
    roof_exits: list = dataclasses.field(default_factory=list)    # list[RoofExitSpec]: 지붕 위 출입구 (개착 천장 슬래브 위 외부출입구, roofexits/)
    roof_towers: list = dataclasses.field(default_factory=list)   # list[RoofTowerSpec]: 지붕 위 환기탑 (천장 슬래브 개구부 자동, rooftowers/)
    ext_evs: list = dataclasses.field(default_factory=list)       # list[ExtEvSpec]: 외부 엘리베이터 (통로·출입구와 별개 객체)
    props: list = dataclasses.field(default_factory=list)         # list[PropSpec]: 배치 객체 (비품)
    prop_models: list = dataclasses.field(default_factory=list)   # list[PropModel]: 비품에 쓰는 외부 3D 모델 (파일 경로)
    prop_model_limit: int = 5000                                  # 3D DXF·IFC 에 실제 모양을 쓰는 면 수 한도 (넘으면 외곽 상자)
    rooms: list = dataclasses.field(default_factory=list)         # list[RoomSpec]: 실(구획) — 나머지는 층별 기본 실, 경계 칸막이벽 자동
    room_settings: RoomSettings = dataclasses.field(default_factory=RoomSettings)
    finish_settings: FinishSettings = dataclasses.field(default_factory=FinishSettings)   # 용도별 마감표
    train_settings: TrainSettings = dataclasses.field(default_factory=TrainSettings)        # 열차 편성·선로별 정차 (승하차 위치)
    psd_settings: PsdSettings = dataclasses.field(default_factory=PsdSettings)              # 스크린도어 (열차 문 위치에 유닛)
    sign_settings: SignSettings = dataclasses.field(default_factory=SignSettings)          # 역명판·안내사인
    railing_settings: RailingSettings = dataclasses.field(default_factory=RailingSettings)   # 계단·ESC 오프닝 유리난간
    enclosure_settings: EnclosureSettings = dataclasses.field(default_factory=EnclosureSettings)   # 계단·ESC 옆 벽체 + 하부 창고
    smoke_settings: SmokeBarrierSettings = dataclasses.field(default_factory=SmokeBarrierSettings)   # 계단·ESC 입구 천장 제연경계벽
    ustairs: list = dataclasses.field(default_factory=list)       # list[UStairSpec]: U자 꺾임 계단 (특별피난계단, 층마다 두 런)
    girders: list = dataclasses.field(default_factory=list)       # list[GirderSpec]: 보강 거더 (슬래브 아래 보, 직접 입력)
    girder_settings: GirderSettings = dataclasses.field(default_factory=GirderSettings)   # 계단·ESC 오프닝 둘레 자동 거더
    tactile_settings: TactileSettings = dataclasses.field(default_factory=TactileSettings)   # 점자블록 (자동 경고 + 유도 경로)
    widenings: list = dataclasses.field(default_factory=list)     # list[WidenSpec]: 구조물 확폭 (층·쪽별 측벽 내공면 구간 확폭)
    annexes: list = dataclasses.field(default_factory=list)       # list[AnnexSpec]: 부속 박스 (외부 화장실 등, 본체 측벽·통로 끝에 붙음)
    extra_wall_openings: list = dataclasses.field(default_factory=list)   # 부속 박스 자기 벽 개구부 (박스 = 작은 정거장 설정일 때)
    vents: list = dataclasses.field(default_factory=list)         # list[VentSpec]: 환기구 (연속박스 덕트 + 수직구 + 그릴, 측벽 칸별 오프닝)
    name: str = ""                                                # 정거장 이름 (다중 정거장에서 구분, 비우면 '신규 정거장')
    linked: list = dataclasses.field(default_factory=list)        # list[LinkedStation]: 붙은 정거장 (환승 — 기존 노선 정거장, config.linked_station)
    link_openings: list = dataclasses.field(default_factory=list) # list[LinkOpeningSpec]: 맞붙은 정거장 측벽 연결 개구부 (config.station_link)
    induced_wall: list = dataclasses.field(default_factory=list)  # 다른 정거장 연결 개구부가 이 정거장 측벽에 내는 개구부 (apply_links 가 채움)
    induced_slab: list = dataclasses.field(default_factory=list)  # 다른 정거장 슬래브 오프닝이 이 정거장 슬래브에 내는 다각형 개구부 [(이름, 슬래브 번호, [(s, t)])]
    shared_cut: list = dataclasses.field(default_factory=list)    # 공유 슬래브: 이 정거장 바닥 슬래브에서 빼는 영역 [(이름, 슬래브 번호, 사다리꼴 목록)]
    shared_fills: list = dataclasses.field(default_factory=list)  # 공유 슬래브 채움 (기준 설정만: upper·lower 설정 + U 좌표 사다리꼴)
    transfers: list = dataclasses.field(default_factory=list)     # list[TransferSpec]: 환승통로 (다른 정거장 측벽까지 — config.station_transfer)
    transfer_passages: list = dataclasses.field(default_factory=list)  # 환승통로가 만든 통로 (끝 꼭짓점 자동, apply_links 가 채움 — 입력 아님)
    inclines: list = dataclasses.field(default_factory=list)      # list[InclineSpec]: 경사갱 (개착 → 터널 정거장, inclines/)
    incline_layouts: list = dataclasses.field(default_factory=list)   # 경사갱 배치 (apply_links 가 채움 — 입력 아님)
    incline_own: list = dataclasses.field(default_factory=list)   # 이 정거장에 입력한 경사갱 배치 (터널 쪽 입력이면 상대 개착 정거장 배치)
    induced_end: list = dataclasses.field(default_factory=list)   # 단부벽 개구부 [(이름, 층, 'START'|'END', t0, t1, z0, z1)] (경사갱 위 끝)
    lining_cuts: list = dataclasses.field(default_factory=list)   # 터널 라이닝 경사갱 개구부 [(이름, 쪽, [(s0, s1, zf, ztop)])]
    shaft_cuts: list = dataclasses.field(default_factory=list)    # 수직구 라이닝 연결통로·환승통로 개구부 [(이름, φ0, φ1, [(f0, f1, z0, z1 절대)])] (shafts/)
    cuts: list = dataclasses.field(default_factory=list)          # 관통 절단: 앞(먼저 시공) 정거장이 이 정거장을 자르는 자리 [StationCut] (config.station_cut)

    # 수직구 ↔ 위에 얹힌 정거장 (config.station_above — apply_links 가 정하는 실행 값, 입력 필드 아님)
    above = None                   # 이 수직구 위의 정거장 (Above)
    below = ()                     # 이 정거장 바닥 아래 수직구 설정들
    _ready = False                 # 이번 검증에서 배치까지 끝났나
    _label = ""                    # 정거장 이름표

    def __post_init__(self):
        # 층별 기둥 설정이 비어 있으면 전 층 기본 1열 배치로 채움
        if not self.column.floors:
            self.column.floors = ColumnParameters.uniform(self.station.floors).floors

    def validate(self):
        """모든 제원 검사 (GUI 입력 변환 직후, 엔진 생성 직전에 호출). 배치 캐시(config.layout_cache)는 처음에 끄고,
        입력 정규화(실 붙임) 뒤에 켜서 입력이 바뀔 때마다(계단 t 기준점, 자동 실) 비움 — 끝나면 최종 입력의 배치가 남아
        이후 엔진들이 다시 계산하지 않음. 오류로 끝나면 캐시는 꺼진 채"""
        from config.layout_cache import ATTR
        setattr(self, ATTR, None)
        if self.linked:                                                        # 다중 정거장: 맞붙은 정거장 연결 개구부 (상대 자동)
            from config.station_link import apply_links
            apply_links(self)
        elif self.link_openings:
            from config.station_link import check_link_openings
            check_link_openings(self)
        if self.transfers and not getattr(self, "_transfers_ok", False):
            raise ValueError("환승통로: 이을 다른 정거장이 없습니다 (정거장 줄에서 기존 정거장을 붙이세요)")
        if self.inclines and not getattr(self, "_inclines_ok", False):
            raise ValueError("경사갱: 이을 터널 정거장이 없습니다 (정거장 줄에서 터널 단면 정거장을 붙이세요)")
        try:
            self._validate()
        except Exception:
            setattr(self, ATTR, None)                  # 검증 실패 → 반쯤 채운 캐시를 쓰지 않음
            raise

    def _validate(self):
        self.station.validate()
        from roofexits.roofexit_layout import set_upper
        set_upper(self)                                                       # 지붕 위 출입구: 중층 = 층수 + 1
        from shafts.shaft_layout import check_shaft, is_shaft, normalize_shaft
        if is_shaft(self):                                                    # 원형 수직구: 승강장 기능 끔 + 제원 검사
            normalize_shaft(self)
            check_shaft(self)
            from config.station_above import check_above
            check_above(self)                                                   # 위 정거장까지 오르는 설비: 맞닿은 정거장·축
        self.platform.validate()
        self.align.validate()
        st, a = self.station, self.align
        eps = 1e-6
        if st.start_station < a.start_station - eps or st.start_station + st.length > a.end_station + eps:
            raise ValueError(
                f"정거장 구간 STA {st.start_station:.2f} ~ {st.start_station + st.length:.2f} 이(가) "
                f"선형 범위 STA {a.start_station:.2f} ~ {a.end_station:.2f} 를 벗어납니다")
        from rooftowers.tower_layout import set_surface
        set_surface(self)                                                     # 지상까지 오르는 U자 계단: 지상 = 층수 + 1
        if not a.is_straight:
            # 곡선 안쪽 가장자리가 곡률 중심을 넘지 않도록: |곡률| * 반폭 < 0.5 (곡선반경 > 정거장 폭)
            half_w = st.width / 2.0 + st.max_wall_t + max((w.amount for w in self.widenings), default=0.0)   # 가장 바깥 외곽 기준
            if is_tunnel(self):
                half_w = tunnel_section(self).outer_half
            k_max = max(abs(self.curvature_at(s)) for s in self.sample_s(0.0, st.length, 2.0))
            if k_max * half_w >= 0.5:
                raise ValueError(f"곡선반경({1.0 / k_max:.1f}m)이 정거장 외곽 폭({2 * half_w:g}m)에 비해 너무 작아 "
                                 "곡선 안쪽 벽체가 겹칩니다 (반경 > 외곽 폭 필요)")
        # 실 경계가 내공면에서 경계 벽 두께 이내면 내공면에 붙임 (입력 정규화: 이후 엔진·도면·마감은 붙인 값을 씀).
        # 계단·에스컬레이터 자동 오프닝이 아래층 천장 높이를 실 배치에서 찾으므로 그 전에
        check_widenings(self)
        if is_tunnel(self):
            check_tunnel(self)                                                  # 아치 제원·내공 박스가 아치 안·미지원 기능
        self.rooms = [r for r in self.rooms if not getattr(r, "auto", "")]      # 자동 실(계단 옆 벽체)은 아래에서 다시 만듦
        self.rooms += expand_floors(self.rooms, self.station)                   # 여러 층에 걸친 실 (floor_to)
        self.rooms = snap_rooms_to_clear(self.rooms, self.station, self.room_settings, self)
        from config.layout_cache import ATTR
        setattr(self, ATTR, {})                                                 # 배치 캐시 켬 (입력이 바뀌면 비움)
        from config.station_above import check_guests, guests, prepare_below
        prepare_below(self)                                                     # 아래 수직구 먼저 (그 설비가 이 정거장 바닥을 뚫음)
        # 계단·ESC t 기준점(변·벽 마감면) → 중심 t (이슈 #32: 벽 쪽에 놓는 계단은 벽 마감면 기준으로)
        from finishes.finish_clear import normalize_t_refs
        self.stairs = normalize_t_refs(self, self.stairs, lambda sp: sp.width)
        self.escalators = normalize_t_refs(self, self.escalators, lambda sp: sp.truss_width)
        setattr(self, ATTR, {})
        # 계단·에스컬레이터·오프닝은 선형 표고를 쓰므로 정거장 구간 검사 뒤에 (자동 오프닝도 함께 검사)
        stairs, escs, evs = layout_stairs(self), layout_escalators(self), layout_elevators(self)
        from stairs.ustair_layout import check_ustair_layouts, layout_ustairs
        ustairs = layout_ustairs(self)                                         # U자 계단 (층마다 한 배치 — 계단처럼 검사)
        from stairs.entry_stair import check_entry_layouts, entry_rooms, layout_entry_stairs
        entries = layout_entry_stairs(self)                                    # 통로 진입 계단 (시작이 층 바닥보다 높은 통로)
        # 계단·ESC 옆 벽체 + 하부 창고 = 자동 실 (계단 시작 앞·도착 지점의 실과 천장은 바뀌지 않아 배치는 그대로)
        from stairs.ustair_enclosure import ustair_rooms
        self.rooms = self.rooms + enclosure_rooms(self, stairs, escs, evs) + \
            [r for r in ustair_rooms(self, ustairs) if r.floor <= st.floors] + \
            list(guests(self).rooms) + entry_rooms(self, entries)              # U자 계단 계단실·부속실, 통로 진입 계단 계단실
        setattr(self, ATTR, {})
        got = guests(self)                                                      # 아래 수직구에서 올라온 설비 (이 정거장 좌표)
        from elevators.ext_ev import inside_openings, inside_shafts
        in_evs = inside_shafts(self)                                            # 정거장 안에 선 외부 엘리베이터 승강로
        from rooftowers.tower_layout import check_roof_towers, tower_openings
        all_ops = self.openings + self._auto_openings(stairs, escs, evs, ustairs) + got.openings + inside_openings(self) + tower_openings(self)
        check_openings(self.station, all_ops, self)
        check_stair_layouts(self, stairs)
        check_ustair_layouts(self, ustairs, stairs, all_ops)
        entries = layout_entry_stairs(self)
        check_entry_layouts(self, entries, stairs + ustairs, all_ops)
        ustairs = ustairs + entries                                            # 아래 겹침 검사는 같은 계단으로 봄
        check_escalator_layouts(self, escs, stairs + ustairs)
        check_elevator_layouts(self, evs + got.shafts + in_evs, stairs + ustairs, escs)
        check_guests(self, [("계단", x) for x in stairs] + [("U자 계단", x) for x in ustairs] + [("에스컬레이터", x) for x in escs])
        from girders.girder_layout import layout_girders
        layout_girders(self)                                                    # 보강 거더 (직접 입력 + 오프닝 둘레 자동) 검사
        check_room_layouts(self, layout_rooms(self), all_ops, stairs + ustairs, escs, evs + got.shafts + in_evs)
        check_finishes(self)
        check_train(self)
        check_psd(self)
        check_tactile(self)
        check_signs(self)
        check_railings(self)
        check_props(self)
        check_smoke_barriers(self)
        passages = layout_passages(self)
        check_passage_layouts(self, passages)
        layout_entrances(self, passages)
        check_vent_layouts(self, layout_vents(self), passages)
        check_ext_ev_overlaps(self, layout_ext_evs(self))
        from roofexits.roofexit_layout import check_roof_exit_overlaps
        check_roof_exit_overlaps(self)
        check_roof_towers(self, all_ops)
        from annexes.annex_layout import check_annex_overlaps, layout_annexes
        for a in layout_annexes(self):                                         # 박스 = 작은 정거장 (실·문·마감 검사)
            try:
                a.sub.validate()
            except ValueError as e:
                raise ValueError(f"부속 박스 {a.name}: {e}") from None
        check_annex_overlaps(self)
        self._ready = True
        from config.linked_station import check_linked
        check_linked(self)                                                     # 다중 정거장: 붙은 정거장 검사·정거장끼리 겹침

    def annex_layouts(self) -> list:
        """부속 박스마다 (이름, 입력, 위치, 작은 정거장 설정)"""
        from annexes.annex_layout import layout_annexes
        return layout_annexes(self)

    def stair_layouts(self) -> list:
        """계단별 배치 계산 결과 (StairLayout). 계단 엔진·슬래브 엔진이 같은 결과를 쓴다"""
        return layout_stairs(self)

    def escalator_layouts(self) -> list:
        """에스컬레이터별 배치 계산 결과 (EscalatorLayout). 에스컬레이터·슬래브·승강장 엔진이 같은 결과를 쓴다"""
        return layout_escalators(self)

    def room_layouts(self) -> list:
        """층별 실 배치 (FloorRoomsLayout: 입력 실 + 기본 실 + 칸막이벽). 실 엔진이 쓴다"""
        return layout_rooms(self)

    def elevator_layouts(self) -> list:
        """엘리베이터별 배치 계산 결과 (ElevatorLayout). 엘리베이터·슬래브·승강장 엔진이 같은 결과를 쓴다"""
        return layout_elevators(self)

    def ustair_layouts(self) -> list:
        """U자 계단(특별피난계단) 층별 배치 (UStairLayout — 직선 계단 배치와 같은 속성, 계단 엔진이 함께 씀)"""
        from stairs.ustair_layout import layout_ustairs
        return layout_ustairs(self)

    def entry_stair_layouts(self) -> list:
        """통로 진입 계단 배치 (EntryStairLayout — 직선 계단 배치와 같은 속성, 슬래브 오프닝 없음)"""
        from stairs.entry_stair import layout_entry_stairs
        return layout_entry_stairs(self)

    def shaft_layouts(self) -> list:
        """이 정거장 층을 지나는 승강로: 자기 엘리베이터 + 아래 수직구에서 올라온 것 + 정거장 안에 선 외부 엘리베이터 (GuestShaft)"""
        from config.station_above import guests
        from elevators.ext_ev import inside_shafts
        return list(self.elevator_layouts()) + list(guests(self).shafts) + list(inside_shafts(self))

    @staticmethod
    def _auto_openings(stairs: list, escs: list, evs: list = (), ustairs: list = ()) -> list:
        from escalators.escalator_share import unique
        out = [lay.opening for lay in list(stairs) + list(ustairs)]
        for lay in escs:
            out += [lay.opening] + lay.gap_openings + ([lay.pit_opening] if lay.pit_opening else []) + lay.gap_pits
        out = unique(out)                                    # 나란한 에스컬레이터가 함께 쓰는 오프닝은 한 번만
        out += [lay.opening for lay in evs if lay.opening]
        return out

    def all_openings(self) -> list:
        """직접 입력한 오프닝 + 계단·에스컬레이터·엘리베이터가 자동으로 뚫는 오프닝 + 아래 수직구 설비·개구부가 바닥 슬래브에
        내는 오프닝 (슬래브 엔진이 이 목록으로 슬래브를 뚫는다)"""
        from config.station_above import guests
        from elevators.ext_ev import inside_openings
        from rooftowers.tower_layout import tower_openings
        return list(self.openings) + self._auto_openings(self.stair_layouts(), self.escalator_layouts(),
                                                         self.elevator_layouts(), self.ustair_layouts()) + list(guests(self).openings) + inside_openings(self) + tower_openings(self)

    def passage_layouts(self) -> list:
        """출구통로별 배치 계산 결과 (PassageLayout). 통로·벽체 엔진이 같은 결과를 쓴다"""
        return layout_passages(self)

    def entrance_layouts(self) -> list:
        """출입구별 배치 계산 결과 (EntranceLayout). 출입구 엔진이 쓴다"""
        return layout_entrances(self, self.passage_layouts())

    def roof_exit_layouts(self) -> list:
        """지붕 위 출입구별 배치 (RoofExitLayout). 지붕 위 출입구·출입구 엔진이 쓴다"""
        from roofexits.roofexit_layout import layout_roof_exits
        return layout_roof_exits(self)

    def roof_tower_layouts(self) -> list:
        """지붕 위 환기탑·U자 계단 지상 출구 배치 (RoofTowerLayout)"""
        from rooftowers.tower_layout import layout_roof_towers
        return layout_roof_towers(self)

    def ext_ev_layouts(self) -> list:
        """외부 엘리베이터별 배치 계산 결과 (ExtEvLayout). 외부 엘리베이터 엔진이 쓴다"""
        return layout_ext_evs(self)

    def vent_layouts(self) -> list:
        """환기구별 배치 계산 결과 (VentLayout). 환기구·벽체 엔진이 같은 결과를 쓴다"""
        return layout_vents(self)

    def wall_openings(self) -> list:
        """본체 측벽 오프닝 [(이름, 층, side, s0, s1, z_rel0, z_rel1, 종류)]: 출구통로 접합부 + 환기구 칸별 + 본체 측벽 옆 외부 EV
        (z_rel = 바닥 슬래브 상면 기준, 종류 = 'PASSAGE' | 'VENT_DUCT' | 'ELEVATOR')"""
        out = [(*lay.wall_opening, "PASSAGE") for lay in self.passage_layouts() if lay.wall_opening]   # 분기 통로는 없음
        from elevators.ext_ev import wall_openings
        from annexes.annex_layout import wall_openings as annex_openings
        from config.station_link import own_wall_openings
        return (out + [o for lay in self.vent_layouts() for o in lay.wall_openings] + wall_openings(self) + annex_openings(self)
                + list(self.extra_wall_openings) + own_wall_openings(self) + list(self.induced_wall))

    def end_openings(self) -> list:
        """단부벽 개구부 [(이름, 층, 'START'|'END', t0, t1, z_rel0, z_rel1, 종류)]: 경사갱 위 끝 + 단부벽에 붙은 환기구 칸별"""
        return [(*o, "INCLINE") for o in self.induced_end] + [o for lay in self.vent_layouts() for o in lay.end_openings]

    def platform_holes(self) -> list:
        """승강장 슬래브에 뚫는 구멍 [(이름, s0, s1, t0, t1)]: 승강장 위 에스컬레이터의 하부 피트, 승강장 위 엘리베이터 승강로"""
        from escalators.escalator_share import unique
        return unique([h for lay in self.escalator_layouts() for h in [lay.platform_hole] + lay.gap_holes if h]
                      + [lay.platform_hole for lay in self.elevator_layouts() if lay.platform_hole])

    # ---------- 선형 접점: 엔진/내보내기는 이 메서드로만 선형에 접근한다 ----------
    def _sta(self, s: float) -> float:
        """정거장 로컬 거리 s(0~L) → 절대 측점"""
        return self.station.start_station + s

    def lv(self, s: float) -> float:
        """정거장 로컬 거리 s 에서의 선형 표고"""
        return self.align.elevation_at(self._sta(s))

    def theta_at(self, s: float) -> float:
        """정거장 로컬 거리 s 에서의 선형 진행 방향각 (rad)"""
        return self.align.azimuth_at(self._sta(s))

    def grade_permil(self, s: float = 0.0) -> float:
        """정거장 로컬 거리 s 에서의 종단 구배 (‰)"""
        return self.align.grade_at(self._sta(s)) * 1000.0

    def curvature_at(self, s: float) -> float:
        """정거장 로컬 거리 s 에서의 평면 곡률 (1/m, 좌회전 +)"""
        return self.align.curvature_at(self._sta(s))

    def sample_s(self, s0: float, s1: float, step: float = 5.0) -> list[float]:
        """정거장 로컬 구간 [s0, s1] 의 折線 근사용 측점. 직선은 [s0, s1] 뿐이라 부재가 단일 각기둥이 된다"""
        if self.align.is_straight:
            return [s0, s1]
        base = self.station.start_station
        return [a - base for a in self.align.sample_stations(base + s0, base + s1, step)]

    def to_world(self, s: float, t: float) -> tuple[float, float]:
        """정거장 로컬 (s, t) → WCS 평면 좌표. t 는 선형 중심에서 진행방향 왼쪽(+)으로의 직교 거리"""
        sta = self._sta(s)
        x, y = self.align.point_at(sta)
        th = self.align.azimuth_at(sta)
        return x - t * math.sin(th), y + t * math.cos(th)

    def origin(self) -> tuple[float, float]:
        """정거장 시점(s=0)의 WCS 평면 좌표"""
        return self.to_world(0.0, 0.0)

    def to_station(self, x: float, y: float, margin: float = 300.0, extend: bool = False) -> tuple[float, float]:
        """WCS 평면 좌표 → 정거장 로컬 (s, t) (to_world 의 역변환: 점에서 선형에 내린 수선의 발).
        탐색 범위는 정거장 구간 ± margin (선형 범위 안). 수선의 발이 없으면 ValueError
        (extend = True 면 탐색 범위 끝 너머는 끝 접선으로 연장 — 선형 시점에 붙은 단부 벽 등)"""
        a, base = self.align, self.station.start_station
        lo = max(a.start_station, base - margin)
        hi = min(a.end_station, base + self.station.length + margin)

        def f(sta):                                     # 선형 접선 방향 성분: 수선의 발에서 0
            px, py = a.point_at(sta)
            th = a.azimuth_at(sta)
            return (x - px) * math.cos(th) + (y - py) * math.sin(th)

        key = (id(a), lo, hi)
        memo = self.__dict__.get("_to_station_memo")
        if memo is None or memo[0] != key or memo[1] is not a:      # 1m 표본 (점, 방위각) — 선형·범위가 같으면 다시 씀 (부르는 횟수가 많음)
            n = max(2, int((hi - lo) / 1.0) + 1)
            stas = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
            rows = [(*a.point_at(s), a.azimuth_at(s)) for s in stas]
            memo = (key, a, stas, rows)
            self.__dict__["_to_station_memo"] = memo
        stas, rows = memo[2], memo[3]
        fs = [(x - px) * math.cos(th) + (y - py) * math.sin(th) for px, py, th in rows]
        best = None
        for sta, fv, (px, py, _) in zip(stas, fs, rows):  # 표본점(양 끝 포함)이 바로 수선의 발인 경우
            if abs(fv) < 1e-9:
                d = math.hypot(x - px, y - py)
                if best is None or d < best[1]:
                    best = (sta, d)
        for i in range(len(stas) - 1):
            s0, s1, f0, f1 = stas[i], stas[i + 1], fs[i], fs[i + 1]
            if f0 == 0.0 or f0 * f1 < 0:
                for _ in range(80):                      # 이분법
                    sm = 0.5 * (s0 + s1)
                    fm = f(sm)
                    if f0 * fm <= 0:
                        s1 = sm
                    else:
                        s0, f0 = sm, fm
                sta = 0.5 * (s0 + s1)
                px, py = a.point_at(sta)
                d = math.hypot(x - px, y - py)
                if best is None or d < best[1]:
                    best = (sta, d)
        if best is None and extend:
            for k, sgn in ((0, -1), (-1, 1)):
                if fs[k] * sgn > 0:
                    px, py, th = rows[k]
                    return stas[k] + fs[k] - base, -(x - px) * math.sin(th) + (y - py) * math.cos(th)
        if best is None:
            raise ValueError(f"좌표 ({x:.3f}, {y:.3f}) 에서 선형에 내린 수선의 발이 정거장 주변(±{margin:g}m)에 없습니다")
        sta = best[0]
        px, py = a.point_at(sta)
        th = a.azimuth_at(sta)
        return sta - base, -(x - px) * math.sin(th) + (y - py) * math.cos(th)
