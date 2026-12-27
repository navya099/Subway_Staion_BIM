"""지붕 위 출입구 입력의 화면 비의존 모델 (11.출입구 탭 '지붕 위 출입구'): 문자열 초안 → RoofExitSpec"""
from dataclasses import dataclass, field

from gui.column_draft import _num
from roofexits.roofexit_spec import ESCALATOR, STAIR, RoofExitSpec, RoofLeg, SupportWall

_SPEC, _LEG = RoofExitSpec(), RoofLeg()          # 초기값은 모델 기본값이 단일 출처

LEG_ES = "에스컬레이터"
LEG_ST = "계단"
LEG_LABELS = {LEG_ES: ESCALATOR, LEG_ST: STAIR}

# (속성, 라벨, 규칙) — 구조물 공통 숫자 입력칸
NUM_FIELDS = [("mid_h", "중층 높이(천장 상면 위)", "pos"), ("mid_t", "중층 슬래브 두께", "pos"), ("wall_t", "외곽 벽 두께", "pos"),
              ("parapet", "외곽 벽 높이(지표 위)", "pos"), ("top_h", "출구 높이(지표 위)", "pos"), ("landing_t", "도착 슬래브 두께", "pos"),
              ("fc_length", "앞마당 길이", "pos"), ("ground_el", "지표 EL(비우면 공통)", None)]
STAIR_FIELDS = [("riser_max", "단높이 상한"), ("tread", "단너비"), ("flight_rise_max", "런 높이 상한"), ("landing_len", "계단참 길이")]


@dataclass
class RoofPointDraft:
    """외곽 꼭짓점 (벽 안쪽 면)"""
    sta: str = "0"
    t: str = "0"


@dataclass
class SupportDraft:
    """중층 슬래브 받침벽 (중심선 시작 → 끝)"""
    sta0: str = "0"
    t0: str = "0"
    sta1: str = "0"
    t1: str = "0"
    thick: str = "0.2"


@dataclass
class RoofLegDraft:
    """중층 → 지상 구간 1개. 위치: 에스컬레이터 = 하부 WP 가운데, 계단 = 첫 챌판 가운데. 각도 = 오르는 방향 (0 = 종점 쪽, 90 = 왼쪽)"""
    kind: str = LEG_ES
    name: str = ""
    count: str = "1"
    width: str = ""
    sta: str = "0"
    t: str = "0"
    angle: str = "0"
    forecourt: bool = True
    riser_max: str = f"{_LEG.riser_max:g}"
    tread: str = f"{_LEG.tread:g}"
    flight_rise_max: str = f"{_LEG.flight_rise_max:g}"
    landing_len: str = f"{_LEG.landing_len:g}"


@dataclass
class RoofExitDraft:
    """지붕 위 출입구 1개 (입력창 문자열 그대로 보관)"""
    name: str = ""
    points: list = field(default_factory=list)           # RoofPointDraft
    supports: list = field(default_factory=list)         # SupportDraft
    legs: list = field(default_factory=list)             # RoofLegDraft
    mid_h: str = f"{_SPEC.mid_h:g}"
    mid_t: str = f"{_SPEC.mid_t:g}"
    wall_t: str = f"{_SPEC.wall_t:g}"
    parapet: str = f"{_SPEC.parapet:g}"
    top_h: str = f"{_SPEC.top_h:g}"
    landing_t: str = f"{_SPEC.landing_t:g}"
    fc_length: str = f"{_SPEC.fc_length:g}"
    ground_el: str = ""

    def to_spec(self, where: str, start: float) -> RoofExitSpec:
        v = {}
        for attr, label, rule in NUM_FIELDS:
            text = str(getattr(self, attr)).strip()
            v[attr] = None if attr == "ground_el" and not text else _num(text, where, label, positive=rule == "pos")
        outline = [(_num(p.sta, where, f"외곽 꼭짓점 {k} STA") - start, _num(p.t, where, f"외곽 꼭짓점 {k} t"))
                   for k, p in enumerate(self.points, start=1)]
        sup = [SupportWall(_num(w.sta0, where, f"받침벽 {k} 시작 STA") - start, _num(w.t0, where, f"받침벽 {k} 시작 t"),
                           _num(w.sta1, where, f"받침벽 {k} 끝 STA") - start, _num(w.t1, where, f"받침벽 {k} 끝 t"),
                           _num(w.thick, where, f"받침벽 {k} 두께", positive=True)) for k, w in enumerate(self.supports, start=1)]
        return RoofExitSpec(name=self.name.strip(), outline=outline, supports=sup,
                            legs=[self._leg(g, f"{where} 지상 구간 {k}", start) for k, g in enumerate(self.legs, start=1)], **v)

    @staticmethod
    def _leg(g: RoofLegDraft, where: str, start: float) -> RoofLeg:
        if g.kind not in LEG_LABELS:
            raise ValueError(f"{where}: 종류가 올바르지 않습니다 ('{g.kind}')")
        kind = LEG_LABELS[g.kind]
        count = 1
        if kind == ESCALATOR:
            try:
                count = int(str(g.count).strip())
            except ValueError:
                raise ValueError(f"{where}: 대수는 정수여야 합니다 ('{g.count}')") from None
        stair = {a: _num(getattr(g, a), where, label, positive=True) for a, label in STAIR_FIELDS} if kind == STAIR else {}
        return RoofLeg(kind=kind, name=g.name.strip(), s=_num(g.sta, where, "STA") - start, t=_num(g.t, where, "t"),
                       angle=_num(g.angle, where, "각도"), count=count, forecourt=bool(g.forecourt),
                       width=None if not str(g.width).strip() else _num(g.width, where, "폭", positive=True), **stair)


def new_draft(start: float) -> RoofExitDraft:
    """[+ 추가] 초기값: 대합실 가운데 사각형 외곽"""
    a, b = f"{start + 10.0:g}", f"{start + 40.0:g}"
    return RoofExitDraft(points=[RoofPointDraft(a, "-5"), RoofPointDraft(b, "-5"), RoofPointDraft(b, "5"), RoofPointDraft(a, "5")])


class RoofExitDrafts:
    def __init__(self):
        self.items: list[RoofExitDraft] = []

    def to_specs(self, start_station: float) -> list:
        return [it.to_spec(f"지붕 위 출입구 {i}" + (f"({it.name.strip()})" if it.name.strip() else ""), start_station)
                for i, it in enumerate(self.items, start=1)]


def preview(it: RoofExitDraft) -> str:
    """입력 중 안내 (겹침·범위는 미리보기 갱신 때 검사)"""
    from roofexits.roofexit_layout import signed_area
    from roofexits.roofexit_spec import check_roof_exit_spec, leg_names
    try:
        sp = it.to_spec("", 0.0)
        name = sp.name or "RE"
        check_roof_exit_spec(sp, name)
        leg_names(name, sp)
    except ValueError as e:
        return f"→ {str(e).lstrip(': ')}"
    return f"→ 외곽 안쪽 {abs(signed_area(sp.outline)):.1f} m² · 받침벽 {len(sp.supports)} · 지상 구간 {len(sp.legs)}"
