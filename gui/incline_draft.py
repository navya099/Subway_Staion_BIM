"""경사갱 탭 입력의 화면 비의존 모델 (문자열 초안 → InclineSpec).

경사갱 1개 = 이름(비우면 IS{k}) · 상대 터널 정거장·층 · 상대 라이닝 쪽 · 상대 STA(경사갱 축 = 그 측점의 선형 직각 방향) · 이 정거장 층 ·
내공 폭 · 벽 높이 · 아치 반경(비우면 반원) · 라이닝·바닥 두께 · 에스컬레이터 대수·경사각 · 하부·상부 여유.
위 끝(이 정거장 측벽 또는 단부벽)은 축이 처음 닿는 벽으로 자동 (inclines.incline_layout).
"""
from dataclasses import dataclass

from gui.column_draft import _num
from inclines.incline_spec import InclineSpec

SIDE_LABELS = {"왼쪽 (+t)": 1, "오른쪽 (−t)": -1}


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

    def to_spec(self, where: str) -> InclineSpec:
        if self.side not in SIDE_LABELS:
            raise ValueError(f"{where}: 상대 라이닝 쪽이 올바르지 않습니다 ('{self.side}')")
        if not str(self.target).strip():
            raise ValueError(f"{where}: 상대(터널) 정거장을 고르세요")

        def whole(text, label):
            v = _num(text, where, label, positive=True)
            if v != int(v):
                raise ValueError(f"{where}: {label}은(는) 정수여야 합니다 ({text})")
            return int(v)
        arch = str(self.arch_r).strip()
        return InclineSpec(name=str(self.name).strip(), target=str(self.target).strip(),
                           target_floor=whole(self.target_floor, "상대 층"), side=SIDE_LABELS[self.side],
                           sta=_num(self.sta, where, "상대 STA"), floor=int(self.floor),
                           inner_width=_num(self.inner_width, where, "내공 폭", positive=True),
                           wall_h=_num(self.wall_h, where, "벽 높이", positive=True),
                           arch_r=None if not arch else _num(arch, where, "아치 반경", positive=True),
                           lining_t=_num(self.lining_t, where, "라이닝 두께", positive=True),
                           floor_t=_num(self.floor_t, where, "바닥 두께", positive=True),
                           escalator_count=whole(self.esc_count, "에스컬레이터 대수"),
                           esc_angle_deg=_num(self.esc_angle, where, "경사각", positive=True),
                           lower_margin=_num(self.lower_margin, where, "하부 여유", nonneg=True),
                           top_margin=_num(self.top_margin, where, "상부 여유", nonneg=True))


class InclineDrafts:
    def __init__(self):
        self.items: list[InclineDraft] = []

    def ensure_floors(self, n: int):
        for it in self.items:
            it.floor = min(max(1, it.floor), n)

    def to_specs(self) -> list:
        return [it.to_spec(f"경사갱 {i + 1}") for i, it in enumerate(self.items)]


def preview(it: InclineDraft) -> str:
    try:
        w = float(it.inner_width)
        r = w / 2 if not str(it.arch_r).strip() else float(it.arch_r)
        rise = r - (r * r - w * w / 4) ** 0.5
        return (f"상대 {it.target or '(없음)'} {it.target_floor}층 {it.side} 라이닝 STA {float(it.sta):.2f} → 이 정거장 벽(자동), "
                f"내공 {w:g} × 벽 {float(it.wall_h):g} + 아치 {rise:.2f}m, 에스컬레이터 {it.esc_count}대")
    except ValueError:
        return "입력 확인 필요"
