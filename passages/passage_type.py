from enum import Enum


class PassagePartKind(Enum):
    """출구통로 구성 부재"""
    FLOOR = "FLOOR"      # 바닥 슬래브 (하부 헌치 포함)
    ROOF = "ROOF"        # 천장 슬래브 (상부 헌치 포함)
    WALL = "WALL"        # 측벽
    FILL = "FILL"        # 바닥 채움 (몰탈: 구조 바닥 ~ 정거장 FL)
    LEAN = "LEAN"        # 버림 콘크리트
    COLUMN = "COLUMN"    # 통로 끝 보강 틀 기둥
    GIRDER = "GIRDER"    # 통로 끝 보강 틀 거더 (위·아래)
