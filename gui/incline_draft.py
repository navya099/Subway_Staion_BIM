"""경사갱 탭 입력의 화면 비의존 모델 (문자열 초안 → InclineSpec).

경사갱 1개 = 이름(비우면 IS{k}) · 상대 터널 정거장·층 · 상대 라이닝 쪽 · 상대 STA(경사갱 축 = 그 측점의 선형 직각 방향) · 이 정거장 층 ·
내공 폭 · 벽 높이 · 아치 반경(비우면 반원) · 라이닝·바닥 두께 · 에스컬레이터 대수·경사각 · 하부·상부 여유 · 실내 마감 종류('(통로)' = 마감표 '통로').
위 끝(이 정거장 측벽 또는 단부벽)은 축이 처음 닿는 벽으로 자동 (inclines.incline_layout).
입력 방식 method: 측점 직각(상대 STA·쪽) | 경로(꺾임점 표 vertices = 이 정거장 STA·t, 양 끝 자동 직각 + 에스컬레이터 구간 esc_seg).
"""
from dataclasses import dataclass, field

from gui.column_draft import _num
from inclines.incline_spec import InclineSpec
from passages.passage_spec import STATION, PathVertex

SIDE_LABELS = {"왼쪽 (+t)": 1, "오른쪽 (−t)": -1}
METHOD_STA, METHOD_PATH = "측점 직각", "경로"
METHODS = (METHOD_STA, METHOD_PATH)


@dataclass
class InclineDraft:
    name: str = ""
    target: str = ""
    target_floor: str = "1"
    side: str = "왼쪽 (+t)"
    sta: str = ""
    floor: int = 1
    inner_width: str = "5"
    wall_h: str = "3"
    arch_r: str = ""
    lining_t: str = "0.6"
    floor_t: str = "0.6"
    esc_count: str = "2"
    esc_angle: str = "30"
    lower_margin: str = "1"
    top_margin: str = "1"
    method: str = METHOD_STA
    vertices: list = field(default_factory=list)      # 경로 방식 꺾임점 [VertexDraft(x = STA, y = t)] (z 안 씀)
    esc_seg: str = "1"                                # 에스컬레이터 구간 (1 = 터널 쪽 첫 구간)
    finish: str = "(통로)"                            # 실내 마감 종류 ('(통로)' = 마감표 '통로')

    @property
    def is_path(self) -> bool:
        return self.method == METHOD_PATH

    def path_specs(self, where: str, base: float) -> list:
        if not self.vertices:
            raise ValueError(f"{where}: 경로 꼭짓점을 1개 이상 넣으세요 (첫 꼭짓점에서 터널 선형에 직각, 마지막에서 개착 정거장 벽에 직각)")
        return [PathVertex(STATION, _num(v.x, where, f"꼭짓점 {k} STA") - base, _num(v.y, where, f"꼭짓점 {k} t"))
                for k, v in enumerate(self.vertices, start=1)]

    def to_spec(self, where: str, base: float = 0.0) -> InclineSpec:
        """base = 이 정거장 시점 STA (경로 꼭짓점 STA → s)"""
        if self.method not in METHODS:
            raise ValueError(f"{where}: 입력 방식이 올바르지 않습니다 ('{self.method}')")
        if self.side not in SIDE_LABELS:
            raise ValueError(f"{where}: 상대 라이닝 쪽이 올바르지 않습니다 ('{self.side}')")
        if not str(self.target).strip():
            raise ValueError(f"{where}: 상대 정거장을 고르세요")

        def whole(text, label, zero=False):
            v = _num(text, where, label, positive=not zero, nonneg=zero)
            if v != int(v):
                raise ValueError(f"{where}: {label}은(는) 정수여야 합니다 ({text})")
            return int(v)
        arch = str(self.arch_r).strip()
        return InclineSpec(name=str(self.name).strip(), target=str(self.target).strip(),
                           target_floor=whole(self.target_floor, "상대 층"), side=SIDE_LABELS[self.side],
                           sta=None if self.is_path else _num(self.sta, where, "터널 STA"), floor=int(self.floor),
                           inner_width=_num(self.inner_width, where, "내공 폭", positive=True),
                           wall_h=_num(self.wall_h, where, "벽 높이", positive=True),
                           arch_r=None if not arch else _num(arch, where, "아치 반경", positive=True),
                           lining_t=_num(self.lining_t, where, "라이닝 두께", positive=True),
                           floor_t=_num(self.floor_t, where, "바닥 두께", positive=True),
                           escalator_count=whole(self.esc_count, "에스컬레이터 대수", zero=True),
                           esc_angle_deg=_num(self.esc_angle, where, "경사각", positive=True),
                           lower_margin=_num(self.lower_margin, where, "하부 여유", nonneg=True),
                           top_margin=_num(self.top_margin, where, "상부 여유", nonneg=True),
                           path=self.path_specs(where, base) if self.is_path else [],
                           esc_segment=whole(self.esc_seg, "에스컬레이터 구간") - 1 if self.is_path else 0,
                           finish="" if str(self.finish).strip() in ("", "(통로)") else str(self.finish).strip())


class InclineDrafts:
    def __init__(self):
        self.items: list[InclineDraft] = []

    def ensure_floors(self, n: int):
        for it in self.items:
            it.floor = min(max(1, it.floor), n)

    def to_specs(self, base: float = 0.0) -> list:
        return [it.to_spec(f"경사갱 {i + 1}", base) for i, it in enumerate(self.items)]


def preview(it: InclineDraft) -> str:
    try:
        w = float(it.inner_width)
        r = w / 2 if not str(it.arch_r).strip() else float(it.arch_r)
        rise = r - (r * r - w * w / 4) ** 0.5
        if it.is_path:
            n = len(it.vertices)
            return (f"상대 {it.target or '(없음)'} {it.target_floor}층 — 꺾임점 {n}개 경로 (구간 {n + 1}개, 양 끝 직각 자동), "
                    f"내공 {w:g} × 벽 {float(it.wall_h):g} + 아치 {rise:.2f}m, 에스컬레이터 {it.esc_count}대 (구간 {it.esc_seg})")
        return (f"상대 {it.target or '(없음)'} {it.target_floor}층 {it.side} 라이닝 STA {float(it.sta):.2f} → 개착 벽(자동), "
                f"내공 {w:g} × 벽 {float(it.wall_h):g} + 아치 {rise:.2f}m, 에스컬레이터 {it.esc_count}대")
    except ValueError:
        return "입력 확인 필요"
