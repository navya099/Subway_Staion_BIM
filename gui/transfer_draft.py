"""환승통로 입력의 화면 비의존 모델 (출구통로 초안 + 상대 정거장·층 → TransferSpec, config.station_transfer)

경로 입력은 출구통로와 같고, 끝 꼭짓점(상대 정거장 측벽 바깥면)은 자동이라 넣지 않는다 — 마지막 입력 꼭짓점에서 상대 측벽에 직각.
마지막 입력 꼭짓점의 높이는 비우면 상대 층 FL (마지막 구간 수평).
"""
import dataclasses
from dataclasses import dataclass

from gui.passage_draft import PassageDraft, PassageDrafts, VertexDraft, preview as passage_preview
from passages.passage_spec import TransferSpec


@dataclass
class TransferDraft(PassageDraft):
    target: str = ""                      # 상대 정거장 이름
    target_floor: str = "1"               # 상대 층 번호 (1 = 최하층)
    EMPTY_LAST_Z = True

    def to_spec(self, where: str, start_station: float) -> TransferSpec:
        base = super().to_spec(where, start_station)
        try:
            k = int(str(self.target_floor).strip())
        except ValueError:
            raise ValueError(f"{where}: 상대 층은 정수여야 합니다 ('{self.target_floor}')") from None
        if k < 1:
            raise ValueError(f"{where}: 상대 층은 1 이상이어야 합니다 ({k})")
        fields = {f.name: getattr(base, f.name) for f in dataclasses.fields(base)}
        return TransferSpec(**fields, target=str(self.target).strip(), target_floor=k)


def default_draft(floor: int, sta: float, t_face: float, target: str = "") -> TransferDraft:
    """새 환승통로 초안: 측벽(왼쪽)에서 직각으로 15m 나간 점까지 (끝 꼭짓점은 상대 측벽에 자동)"""
    return TransferDraft(floor=floor, target=target, vertices=[VertexDraft(f"{sta:g}", f"{t_face:g}", ""),
                                                               VertexDraft(f"{sta:g}", f"{t_face + 15.0:g}", "")])


class TransferDrafts(PassageDrafts):
    """환승통로 입력 초안 목록"""

    @staticmethod
    def where(i: int, it) -> str:
        return f"환승통로 {i + 1}" + (f"({it.name.strip()})" if it.name.strip() else "")


def preview(it: TransferDraft, start_station: float) -> str:
    text = passage_preview(it, start_station)
    tgt = str(it.target).strip()
    return text + (f"\n   끝 = 정거장 {tgt} {it.target_floor}층 측벽 (마지막 꼭짓점에서 직각, 자동)" if tgt else "\n   상대 정거장을 고르세요")
