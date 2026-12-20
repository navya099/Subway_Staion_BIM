"""다중 정거장 입력 (화면 비의존): 정거장마다 화면 입력 상태(ProjectState)를 따로 두고, 편집하지 않는 정거장은
저장된 상태에서 설정(StationProjectConfig)을 만듦.

- state_entries(상태) = TkAdapter.collect_entries 가 읽는 entries 사전 (입력칸 = 텍스트 변수, 탭 초안 = 복사본)
- LinkedStationDraft = 붙은 정거장 1개 (이름, 종류 full | box, 상태)
- build_config(정거장 목록, 기준 번호, 편집 중 번호, 화면 entries) = 기준 정거장 설정 + 나머지 = 붙은 정거장
"""
import copy
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Optional

KINDS = ("full", "box")
KIND_LABELS = {"full": "상세", "box": "외곽만"}
LABEL_KIND = {v: k for k, v in KIND_LABELS.items()}
MAIN_NAME = "신규 정거장"


class _Var:
    """tk 변수 흉내 (get 만)"""

    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v


@dataclass
class LinkedStationDraft:
    name: str = ""
    kind: str = "full"
    state: Optional[object] = None           # ProjectState (None = 새 정거장 기본 입력)


@dataclass
class StationSlot:
    """화면의 정거장 목록 한 줄 (0 = 신규 정거장)"""
    name: str = MAIN_NAME
    kind: str = "full"
    state: Optional[object] = None
    extra: dict = field(default_factory=dict)


_ALIGN_MEMO: dict = {}


def _alignment(st):
    if st.alignment is None:
        return None
    key = st.alignment.digest()
    if key not in _ALIGN_MEMO:
        _ALIGN_MEMO.clear()                  # 마지막 몇 개만 (선형 파일은 클 수 있음)
        _ALIGN_MEMO[key] = st.alignment.load()
    return _ALIGN_MEMO[key]


def state_entries(st, shell: bool = False) -> dict:
    """상태 → entries 사전. shell = 외곽만 정거장 (입력칸·선형만, 탭 초안 없음 → 승강장·기둥·실·마감 등은 엔진이 만들지 않음)"""
    from gui.column_draft import ColumnDrafts
    from gui.finish_draft import FinishDrafts
    from gui.project_file import LIST_DRAFTS
    e = {k: _Var(v) for k, v in st.fields.items()}
    e["platform_type"] = _Var(st.platform_type if st.platform_type is not None else 1)
    e["sync_all"] = _Var(st.sync_all)
    a = _alignment(st)
    e["alignment_source"] = SimpleNamespace(alignment=a)
    if shell:
        fd = FinishDrafts()
        fd.enabled = False
        e["finish_drafts"] = fd
        return e
    cd = ColumnDrafts()
    cd.floors = copy.deepcopy(st.column_floors)
    e["column_drafts"] = cd
    for name, (cls, _) in LIST_DRAFTS.items():
        d = cls()
        d.items = copy.deepcopy(getattr(st, name))
        e[name] = d
    e["room_drafts"].settings = copy.deepcopy(st.room_settings)
    e["girder_drafts"].settings = copy.deepcopy(st.girder_settings)
    td = e["tactile_drafts"]
    td.settings = copy.deepcopy(st.tactile_settings)
    e["prop_models"].limit = st.prop_model_limit
    fd = FinishDrafts()
    fd.enabled = bool(st.finish_enabled)
    fd.items = copy.deepcopy(st.finish_drafts)
    fd.stair = copy.deepcopy(st.stair_finish_draft)
    e["finish_drafts"] = fd
    for k in ("train_draft", "psd_draft", "sign_draft", "railing_draft", "enclosure_draft", "smoke_draft", "print_draft"):
        e[k] = copy.deepcopy(getattr(st, k))
    return e


def config_of(entries, name: str, validate: bool = True):
    from gui.tk_adapter import TkAdapter
    return TkAdapter.collect_entries(entries, validate=validate, name=name)


def build_config(slots: list, root: int, cur: int, live_entries):
    """정거장 목록 → 기준(root) 정거장 설정 (나머지 정거장 = 붙은 정거장). cur 번 정거장은 화면 입력(live_entries), 나머지는 저장된 상태"""
    from config.linked_station import LinkedStation
    from gui.tk_adapter import TkAdapter

    def entries_of(i):
        if i == cur:
            return live_entries
        return state_entries(slots[i].state, shell=slots[i].kind == "box")
    linked = []
    for i, sl in enumerate(slots):
        if i == root:
            continue
        try:
            c = config_of(entries_of(i), sl.name, validate=False)
        except ValueError as e:
            raise ValueError(f"정거장 {sl.name}: {e}") from None
        c._rank = i                                  # 시공 순서 (관통 절단: 목록 순서, 신규 = 마지막 — config.station_cut)
        linked.append(LinkedStation(sl.name, sl.kind, c))
    cfg = TkAdapter.collect_entries(entries_of(root), name=slots[root].name, linked=linked, validate=False)
    cfg._rank = root if root else len(slots)
    cfg.validate()
    return cfg
