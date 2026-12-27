from columns.column_params import ColumnParameters
from config.alignment_config import AlignmentConfig
from config.master_config import StationProjectConfig
from config.station_config import StationParameters
from gui.column_draft import ColumnDrafts, level_name
from gui.elevator_draft import ElevatorDrafts
from gui.ext_ev_draft import ExtEvDrafts
from gui.finish_draft import FinishDrafts
from gui.entrance_draft import EntranceDrafts
from gui.roof_tower_draft import RoofTowerDrafts
from gui.roofexit_draft import RoofExitDrafts
from gui.escalator_draft import EscalatorDrafts
from gui.opening_draft import OpeningDrafts
from gui.passage_draft import PassageDrafts
from gui.print_draft import PrintDraft
from gui.room_draft import RoomDrafts
from gui.tactile_draft import TactileDrafts
from gui.annex_draft import AnnexDrafts
from gui.link_draft import LinkDrafts
from gui.incline_draft import InclineDrafts
from gui.transfer_draft import TransferDrafts
from gui.prop_draft import ModelDrafts, PropDrafts
from gui.psd_draft import PsdDraft
from gui.sign_draft import SignDraft
from gui.train_draft import TrainDraft
from gui.widen_draft import WidenDrafts
from gui.stair_draft import StairDrafts
from gui.railing_draft import RailingDraft
from gui.enclosure_draft import EnclosureDraft
from gui.smoke_draft import SmokeDraft
from gui.girder_draft import GirderDrafts
from gui.ustair_draft import UStairDrafts
from gui.vent_draft import VentDrafts
from platforms.platform_params import PlatformParameters
from platforms.platform_type import PlatformType

# 입력창 키 → 오류 메시지에 쓸 이름
LABELS = {
    "bp_x": "BP X", "bp_y": "BP Y", "bp_z": "BP Z", "ep_x": "EP X", "ep_y": "EP Y", "ep_z": "EP Z",
    "bp_station": "선형 시작 측점", "start_station": "정거장 시작 측점", "length": "정거장 내공 길이",
    "width": "정거장 내공 폭", "offset": "기준선~바닥 상단 오프셋", "ground_el": "지표 EL", "floors": "층수",
    "floor_t": "본체 바닥 슬래브 두께", "mid_t": "중간층 바닥 슬래브 두께", "roof_t": "본체 천장 슬래브 두께",
    "track_spacing": "선로 간격", "plat_offset": "선로중심~승강장 끝단 거리", "plat_thick": "승강장 슬래브 두께",
    "plat_height": "승강장 높이", "support_t": "승강장 지지벽체 두께",
}


def _text(entries, key) -> str:
    return str(entries[key].get()).strip()


def _float(entries, key, label=None) -> float:
    label = label or LABELS.get(key, key)
    if key not in entries:
        raise ValueError(f"{label}: 입력칸이 없습니다")
    text = _text(entries, key)
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{label}: 숫자가 아닙니다 ('{text}')") from None


def _int(entries, key) -> int:
    text = _text(entries, key)
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"{LABELS.get(key, key)}: 정수가 아닙니다 ('{text}')") from None


_NO_TACTILE = TactileDrafts()
_NO_TACTILE.settings.enabled = False      # 점자블록 탭이 없으면(탭 단독 테스트 등) 만들지 않음


class TkAdapter:
    """TK변수 콜렉터"""

    @staticmethod
    def _collect_section(entries) -> dict:
        """본체 단면: 콤보가 '터널 …' 이면 section = tunnel + 아치 제원 (입력칸이 없으면 개착 박스)"""
        if "section" in entries and _text(entries, "section") == "원형 수직구":
            from config.station_config import ShaftParams
            sw = _text(entries, "shaft_switch_el") if "shaft_switch_el" in entries else ""
            opt = lambda key, label: _float(entries, key, label) if key in entries and _text(entries, key) else None
            cs = opt("shaft_center_s", "수직구 원 중심 STA")
            return {"section": "shaft", "shaft": ShaftParams(
                inner_d=opt("shaft_inner_d", "수직구 원 내경"),
                center_s=None if cs is None else cs - _float(entries, "start_station"),
                center_t=opt("shaft_center_t", "수직구 원 중심 t"),
                lining_t=_float(entries, "shaft_lining_t", "수직구 라이닝 두께"),
                switch_el=_float(entries, "shaft_switch_el", "원형→박스 전환 EL") if sw else None)}
        if "section" not in entries or not _text(entries, "section").startswith("터널"):
            return {}
        from config.station_config import TunnelParams
        return {"section": "tunnel", "tunnel": TunnelParams(
            R1=_float(entries, "tun_R1", "터널 위 원호 반경 R1"), top_angle=_float(entries, "tun_top_angle", "터널 위 원호 각"),
            R2=_float(entries, "tun_R2", "터널 옆 원호 반경 R2"), r2_angle=_float(entries, "tun_r2_angle", "터널 옆 원호 각"),
            ts=_float(entries, "tun_ts", "터널 라이닝 두께"))}

    @staticmethod
    def collect_entries(entries, validate: bool = True, name: str = "", linked=None) -> StationProjectConfig:
        """모든 탭의 데이터를 수집하여 Master Config 객체로 포장하고 제원을 검증.
        name = 정거장 이름, linked = 붙은 정거장 목록 (다중 정거장 — 기준 정거장 검증이 함께 검사), validate = False 면 검증 안 함"""
        floors = _int(entries, "floors")
        if floors < 1:
            raise ValueError(f"층수: 1 이상이어야 합니다 ({floors})")
        # 층별 높이를 입력받아 합산 (총 높이 = 층 높이의 합). 슬래브는 본체 바닥 / 중간층 바닥 / 본체 천장 세 가지를 따로 받음
        floor_heights = [_float(entries, f"floor_height_{n}", f"{level_name(floors, n)} 층 높이") for n in range(1, floors + 1)]
        wall_ts = [_float(entries, f"wall_t_{n}", f"{level_name(floors, n)} 외벽 두께") for n in range(1, floors + 1)]

        def trim(key, label):                     # 층별 시점·종점 줄임: 비우면(또는 입력칸이 없으면) 0
            if key not in entries or not _text(entries, key):
                return 0.0
            return _float(entries, key, label)
        trims = [(trim(f"trim_s_{n}", f"{level_name(floors, n)} 시점 줄임"), trim(f"trim_e_{n}", f"{level_name(floors, n)} 종점 줄임"))
                 for n in range(1, floors + 1)]
        if not any(a or b for a, b in trims):
            trims = []
        widths = [(_float(entries, f"clear_w_{n}", f"{level_name(floors, n)} 내공 폭")
                   if f"clear_w_{n}" in entries and _text(entries, f"clear_w_{n}") else None) for n in range(1, floors + 1)]
        if all(w is None for w in widths):
            widths = []
        mid_ts = [(_float(entries, f"slab_t_{n}", f"{level_name(floors, n)} 위 슬래브 두께")
                   if f"slab_t_{n}" in entries and _text(entries, f"slab_t_{n}") else None) for n in range(1, floors)]
        if all(t is None for t in mid_ts):
            mid_ts = []
        station_p = StationParameters(
            start_station=_float(entries, "start_station"),
            length=_float(entries, "length"),
            width=_float(entries, "width"),
            offset=_float(entries, "offset"),
            ground_el=None if "ground_el" not in entries or not _text(entries, "ground_el") else _float(entries, "ground_el"),
            floor_heights=floor_heights,
            wall_ts=wall_ts,
            trims=trims,
            mid_ts=mid_ts,
            widths=widths,
            floor_t=_float(entries, "floor_t"),
            mid_t=_float(entries, "mid_t"),
            roof_t=_float(entries, "roof_t"),
            **TkAdapter._collect_section(entries),
        )
        platform_p = PlatformParameters(
            track_spacing=_float(entries, "track_spacing"),
            plat_offset=_float(entries, "plat_offset"),
            plat_thick=_float(entries, "plat_thick"),
            plat_height=_float(entries, "plat_height"),
            plat_type=PlatformType(int(entries["platform_type"].get())),
            support_t=_float(entries, "support_t")
        )
        column_p = TkAdapter._collect_columns(entries, station_p.floors)
        al = TkAdapter._collect_alignment(entries)
        openings = (entries.get("opening_drafts") or OpeningDrafts()).to_specs(station_p.floors, station_p.start_station)
        stairs = (entries.get("stair_drafts") or StairDrafts()).to_specs(station_p.floors, station_p.start_station)
        escalators = (entries.get("escalator_drafts") or EscalatorDrafts()).to_specs(station_p.floors, station_p.start_station)
        passages = (entries.get("passage_drafts") or PassageDrafts()).to_specs(station_p.start_station)
        entrances = (entries.get("entrance_drafts") or EntranceDrafts()).to_specs()
        vents = (entries.get("vent_drafts") or VentDrafts()).to_specs(station_p.start_station)
        elevators = (entries.get("elevator_drafts") or ElevatorDrafts()).to_specs(station_p.start_station)
        ext_evs = (entries.get("ext_ev_drafts") or ExtEvDrafts()).to_specs(station_p.start_station)
        room_drafts = entries.get("room_drafts") or RoomDrafts()
        rooms, zone_rooms = room_drafts.split_specs(station_p.start_station)
        room_settings = room_drafts.settings.to_settings()
        annexes = (entries.get("annex_drafts") or AnnexDrafts()).to_specs(station_p.start_station, zone_rooms)
        girder_drafts = entries.get("girder_drafts") or GirderDrafts()
        cfg = StationProjectConfig(station=station_p, platform=platform_p, column=column_p, align=al, openings=openings,
                                   stairs=stairs, escalators=escalators, passages=passages, entrances=entrances, vents=vents,
                                   elevators=elevators, ext_evs=ext_evs, rooms=rooms, room_settings=room_settings,
                                   finish_settings=(entries.get("finish_drafts") or FinishDrafts()).to_settings(),
                                   tactile_settings=(entries.get("tactile_drafts") or _NO_TACTILE).to_settings(station_p.start_station),
                                   train_settings=(entries.get("train_draft") or TrainDraft(enabled=False)).to_settings(station_p.start_station),
                                   psd_settings=(entries.get("psd_draft") or PsdDraft(enabled=False)).to_settings(),
                                   sign_settings=(entries.get("sign_draft") or SignDraft(enabled=False)).to_settings(),
                                   railing_settings=(entries.get("railing_draft") or RailingDraft(enabled=False)).to_settings(),
                                   enclosure_settings=(entries.get("enclosure_draft") or EnclosureDraft(enabled=False)).to_settings(),
                                   smoke_settings=(entries.get("smoke_draft") or SmokeDraft(enabled=False)).to_settings(),
                                   ustairs=(entries.get("ustair_drafts") or UStairDrafts()).to_specs(station_p.start_station),
                                   roof_exits=(entries.get("roof_exit_drafts") or RoofExitDrafts()).to_specs(station_p.start_station),
                                   roof_towers=(entries.get("roof_tower_drafts") or RoofTowerDrafts()).to_specs(station_p.start_station),
                                   girders=girder_drafts.to_specs(station_p.start_station),
                                   girder_settings=girder_drafts.settings.to_settings(),
                                   props=(entries.get("prop_drafts") or PropDrafts()).to_specs(station_p.start_station),
                                   annexes=annexes,
                                   prop_models=(entries.get("prop_models") or ModelDrafts()).to_models(),
                                   prop_model_limit=(entries.get("prop_models") or ModelDrafts()).to_limit(),
                                   widenings=(entries.get("widen_drafts") or WidenDrafts()).to_specs(station_p.start_station,
                                                                                                     station_p.floors),
                                   name=name, linked=list(linked or []),
                                   link_openings=(entries.get("link_drafts") or LinkDrafts()).to_specs(station_p.start_station),
                                   transfers=(entries.get("transfer_drafts") or TransferDrafts()).to_specs(station_p.start_station),
                                   inclines=(entries.get("incline_drafts") or InclineDrafts()).to_specs(station_p.start_station))
        if validate:
            cfg.validate()
        return cfg

    @staticmethod
    def collect_output(entries, cfg: StationProjectConfig):
        """출력 탭 옵션 → OutputOptions (설정 cfg 의 층수·정거장 범위로 검증)"""
        draft = entries.get("print_draft") or PrintDraft()
        opt = draft.to_options(cfg.platform.track_spacing)
        opt.validate(cfg)
        return opt

    @staticmethod
    def _collect_alignment(entries):
        """불러온 선형 파일이 있으면 그것을, 없으면 BP/EP 좌표 입력으로 만든 직선을 사용"""
        source = entries.get("alignment_source")
        if source is not None and source.alignment is not None:
            return source.alignment
        return AlignmentConfig(
            bp_station=_float(entries, "bp_station"),
            bp_x=_float(entries, "bp_x"), bp_y=_float(entries, "bp_y"), bp_z=_float(entries, "bp_z"),
            ep_x=_float(entries, "ep_x"), ep_y=_float(entries, "ep_y"), ep_z=_float(entries, "ep_z")
        )

    @staticmethod
    def _collect_columns(entries, floors: int) -> ColumnParameters:
        """기둥 탭의 층별·열별 초안(ColumnDrafts)에서 수집. 초안이 없으면 전 층 기본 1열"""
        drafts = entries.get("column_drafts") or ColumnDrafts()
        sync = entries["sync_all"].get() if "sync_all" in entries else True
        return drafts.to_params(floors, sync=bool(sync))
