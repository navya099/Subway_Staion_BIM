"""본체 최상층 위로 오르는 층 (층수 + 1) — 계단·에스컬레이터·엘리베이터 탭의 층 목록 공통.

- 1.선형 탭 본체 단면이 '원형 수직구' 면 '위 정거장' (위에 맞닿은 정거장이 있는지는 모델 검사가 알림): 모든 설비
- 11.출입구 탭에 지붕 위 출입구가 있으면 '중층': 계단·에스컬레이터만 (엘리베이터·U자 계단은 중층에 서지 않음)
"""
from gui.column_draft import level_name

ABOVE = "위 정거장"
MID = "중층"


def _section(entries) -> str:
    try:
        return str(entries["section"].get())
    except (KeyError, AttributeError):
        return ""


def stop_count(entries, floor_count: int) -> int:
    """고를 수 있는 맨 위 층 번호 (수직구면 '위 정거장' 까지)"""
    return floor_count + (1 if _section(entries) == "원형 수직구" else 0)


def roof_mid(entries) -> bool:
    """지붕 위 출입구의 중층이 있는가 (개착 정거장만)"""
    s = _section(entries)
    return s != "원형 수직구" and not s.startswith("터널") and bool(getattr(entries.get("roof_exit_drafts"), "items", None))


def climb_stops(entries, floor_count: int) -> tuple:
    """계단·에스컬레이터: (고를 수 있는 맨 위 층 번호, 최상층 위 층 이름)"""
    if roof_mid(entries):
        return floor_count + 1, MID
    return stop_count(entries, floor_count), ABOVE


def climb_height(entries, floor_count: int, lower: int, height):
    """안내문용 오르는 높이: 최상층 → 중층이면 층 높이(천장 상면까지) + 중층 높이"""
    if height is None or lower != floor_count or not roof_mid(entries):
        return height
    try:
        return height + float(entries["roof_exit_drafts"].items[0].mid_h)
    except ValueError:
        return None


def stop_name(floor_count: int, n: int, top: str = ABOVE) -> str:
    return top if n > floor_count else level_name(floor_count, n)


def stop_list(floor_count: int, stops: int, top: str = ABOVE) -> list:
    """층 이름 (아래층부터, 수직구면 끝에 '위 정거장')"""
    if stops < 2:
        stops = floor_count = 2                             # 1층 정거장: 층을 늘리기 전에도 두 층은 보이게
    return [stop_name(floor_count, n, top) for n in range(1, stops + 1)]


def climb_choices(floor_count: int, stops: int, top: str = ABOVE) -> list:
    """시작 층 선택 이름: 'B3F → B2F', … , 'B1F → 위 정거장' (또는 '중층')"""
    names = stop_list(floor_count, stops, top)
    return [f"{a} → {b}" for a, b in zip(names, names[1:])]
