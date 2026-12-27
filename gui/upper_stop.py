"""수직구 설비가 오를 수 있는 '위 정거장' 층 (층수 + 1) — 계단·에스컬레이터·엘리베이터 탭의 층 목록 공통.

1.선형 탭 본체 단면이 '원형 수직구' 면 층 목록 끝에 '위 정거장' 을 더함 (위에 맞닿은 정거장이 있는지는 모델 검사가 알림).
"""
from gui.column_draft import level_name

ABOVE = "위 정거장"


def stop_count(entries, floor_count: int) -> int:
    """고를 수 있는 맨 위 층 번호"""
    try:
        shaft = entries["section"].get() == "원형 수직구"
    except (KeyError, AttributeError):
        shaft = False
    return floor_count + (1 if shaft else 0)


def stop_name(floor_count: int, n: int) -> str:
    return ABOVE if n > floor_count else level_name(floor_count, n)


def stop_list(floor_count: int, stops: int) -> list:
    """층 이름 (아래층부터, 수직구면 끝에 '위 정거장')"""
    if stops < 2:
        stops = floor_count = 2                             # 1층 정거장: 층을 늘리기 전에도 두 층은 보이게
    return [stop_name(floor_count, n) for n in range(1, stops + 1)]


def climb_choices(floor_count: int, stops: int) -> list:
    """시작 층 선택 이름: 'B3F → B2F', … , 'B1F → 위 정거장'"""
    names = stop_list(floor_count, stops)
    return [f"{a} → {b}" for a, b in zip(names, names[1:])]
