"""U자 꺾임 계단(특별피난계단) 입력의 화면 비의존 모델 (계단 탭) — 문자열 초안 → UStairSpec"""
from dataclasses import dataclass

from gui.column_draft import _num
from gui.stair_draft import DIRECTIONS, UP_PLUS, _DIR
from stairs.ustair_layout import turn_risers
from stairs.ustair_spec import SurfaceExit, UStairSpec

_SPEC, _EXIT = UStairSpec(), SurfaceExit()
TURN_LEFT = "왼쪽"
TURN_RIGHT = "오른쪽"
TURNS = [TURN_LEFT, TURN_RIGHT]
_TURN = {TURN_LEFT: 1, TURN_RIGHT: -1}
NUM_FIELDS = [("width", "런 폭"), ("gap", "두 줄 사이"), ("riser_max", "단높이 상한"), ("tread", "단너비"),
              ("landing_len", "계단참 길이"), ("waist_t", "계단 슬래브 두께"), ("headroom", "머리 높이")]
ENC_FIELDS = [("front_len", "층 계단참 길이"), ("vestibule_len", "부속실 길이"), ("door_w", "방화문 폭"), ("door_h", "방화문 높이"),
              ("rail_h", "핸드레일 높이")]

# 지상 출구 (SurfaceExit 속성, 초안에서는 앞에 x_)
EXIT_FIELDS = [("arrive_dz", "도착 바닥 지표 위"), ("wall_dz", "둘레 벽 윗면 지표 위"), ("wall_t", "둘레 벽 두께"),
               ("top_wall_t", "지표 부근 벽 두께"), ("thin_depth", "얇은 벽 시작 깊이"), ("taper_h", "두께 변화 높이"),
               ("slab_t", "도착 슬래브 두께"), ("exit_w", "앞 벽 출구 폭")]


@dataclass
class UStairDraft:
    """U자 계단 1개 (입력창 문자열). lower/upper_floor = 시작 층 ~ 끝 층 (1 = 최하층), sta_start = 첫 챌판 절대 STA (= 위층 도착 선),
    t_center = 계단실 가운데 t, turn = 둘째 런 줄이 첫 런의 왼쪽 / 오른쪽"""
    name: str = ""
    lower_floor: int = 1
    upper_floor: int = 2
    direction: str = UP_PLUS
    turn: str = TURN_LEFT
    sta_start: str = "0"
    t_center: str = "0"
    width: str = f"{_SPEC.width:g}"
    gap: str = f"{_SPEC.gap:g}"
    riser_max: str = f"{_SPEC.riser_max:g}"
    tread: str = f"{_SPEC.tread:g}"
    landing_len: str = f"{_SPEC.landing_len:g}"
    waist_t: str = f"{_SPEC.waist_t:g}"
    headroom: str = f"{_SPEC.headroom:g}"
    flight_rise_max: str = ""                 # 런 높이 상한 (비우면 층마다 두 런 — 주면 여러 바퀴)
    enclose: bool = True                      # 계단실 벽·부속실 (자동 실 — GUI 기본 켬, 옛 프로젝트도)
    front_len: str = ""                       # 층 계단참 길이 (비우면 런 폭)
    vestibule_len: str = f"{_SPEC.vestibule_len:g}"
    door_w: str = f"{_SPEC.door_w:g}"
    door_h: str = f"{_SPEC.door_h:g}"
    rail: bool = True                         # 가운데 난간 + 벽 핸드레일
    rail_h: str = f"{_SPEC.rail_h:g}"
    wall_rail: bool = True
    surface: bool = False                     # 지상 출구 (지붕 위 둘레 벽 — 켜면 끝 층 = 지상)
    x_arrive_dz: str = f"{_EXIT.arrive_dz:g}"
    x_wall_dz: str = f"{_EXIT.wall_dz:g}"
    x_wall_t: str = f"{_EXIT.wall_t:g}"
    x_top_wall_t: str = f"{_EXIT.top_wall_t:g}"        # 비우면 둘레 벽 두께 그대로
    x_thin_depth: str = f"{_EXIT.thin_depth:g}"
    x_taper_h: str = f"{_EXIT.taper_h:g}"
    x_slab_t: str = f"{_EXIT.slab_t:g}"
    x_exit_w: str = f"{_EXIT.exit_w:g}"

    def to_exit(self, where: str):
        if not self.surface:
            return None
        v = {a: None if a == "top_wall_t" and not str(getattr(self, "x_" + a)).strip() else
             _num(getattr(self, "x_" + a), where, lb, positive=a in ("wall_t", "top_wall_t", "slab_t"), nonneg=a in ("thin_depth", "taper_h", "exit_w"))
             for a, lb in EXIT_FIELDS}
        return SurfaceExit(**v)

    def to_spec(self, where: str, start_station: float) -> UStairSpec:
        if self.direction not in _DIR:
            raise ValueError(f"{where}: 오르는 방향이 올바르지 않습니다 ('{self.direction}')")
        if self.turn not in _TURN:
            raise ValueError(f"{where}: 둘째 런 쪽이 올바르지 않습니다 ('{self.turn}')")
        vals = {a: _num(getattr(self, a), where, lb, positive=a != "gap", nonneg=a == "gap") for a, lb in NUM_FIELDS}
        front = str(self.front_len).strip()
        rise = str(self.flight_rise_max).strip()
        extra = dict(flight_rise_max=_num(rise, where, "런 높이 상한", positive=True) if rise else None, enclose=bool(self.enclose), front_len=_num(front, where, "층 계단참 길이", positive=True) if front else None,
                     vestibule_len=_num(self.vestibule_len, where, "부속실 길이", nonneg=True),
                     door_w=_num(self.door_w, where, "방화문 폭", positive=True),
                     door_h=_num(self.door_h, where, "방화문 높이", positive=True),
                     rail=bool(self.rail), rail_h=_num(self.rail_h, where, "핸드레일 높이", positive=True),
                     wall_rail=bool(self.wall_rail), surface=self.to_exit(where))
        return UStairSpec(lower_floor=int(self.lower_floor), upper_floor=int(self.upper_floor),
                          s_start=_num(self.sta_start, where, "첫 챌판 STA") - start_station, direction=_DIR[self.direction],
                          t_center=_num(self.t_center, where, "계단실 가운데 t"), turn=_TURN[self.turn],
                          name=self.name.strip(), **vals, **extra)


class UStairDrafts:
    def __init__(self):
        self.items: list[UStairDraft] = []

    def ensure_floors(self, floor_count: int) -> bool:
        changed = False
        for it in self.items:
            hi = max(2, floor_count)
            lo = min(it.lower_floor, hi - 1)
            up = min(max(it.upper_floor, lo + 1), hi)
            if (lo, up) != (it.lower_floor, it.upper_floor):
                it.lower_floor, it.upper_floor = lo, up
                changed = True
        return changed

    def to_specs(self, start_station: float) -> list:
        return [it.to_spec(f"U자 계단 {i + 1}" + (f"({it.name.strip()})" if it.name.strip() else ""), start_station)
                for i, it in enumerate(self.items)]


def preview(it: UStairDraft, heights: list, start_station: float) -> str:
    """층마다 단수·계단실 길이 (FL 기준 추정)"""
    try:
        sp = it.to_spec("", start_station)
        last = len(heights) if sp.surface is not None else sp.upper_floor          # 지상 출구: 맨 위층은 지표까지 (단수는 모델에서)
        hs = [heights[n - 1] for n in range(sp.lower_floor, last)]
    except (ValueError, IndexError, TypeError):
        return "→ 입력값을 확인하세요"
    if not hs and sp.surface is None or any(h is None or h <= 0 for h in hs):
        return "→ 층 높이를 확인하세요"
    parts = []
    for h in sorted(set(hs)):
        try:
            m, n, na, nbs = turn_risers(sp, h, sp.name)
        except ValueError as e:
            return f"→ {e}"
        parts.append(f"층 높이 {h:g}: {n}단 ({na}+{nbs[0]}{f' × {m}바퀴' if m > 1 else ''}), 계단실 길이 {na * sp.tread + sp.landing_len:.2f}m")
    sta = sp.s_start + start_station
    enc = ""
    if sp.enclose:
        enc = f"\n   계단실 벽 + 층 계단참 {sp.front:g}m" + (f" + 부속실 {sp.vestibule_len:g}m" if sp.vestibule_len > 0 else "") + \
            f", 방화문 {sp.door_w:g}×{sp.door_h:g}"
    if sp.rail:
        enc += f"\n   가운데 난간{' + 벽 핸드레일' if sp.enclose and sp.wall_rail else ''} (핸드레일 높이 {sp.rail_h:g}m)"
    if sp.surface is not None:
        parts.append(f"맨 위층은 지표 {sp.surface.arrive_dz:+g}m 까지")
        enc += f"\n   지상 출구: 천장 슬래브 위 둘레 벽 (윗면 = 지표 {sp.surface.wall_dz:+g}m)"
    return ("→ " + " / ".join(parts) + f"\n   계단실 폭 {sp.well_width:g} (t {sp.t_lo:g} ~ {sp.t_hi:g}), 첫 챌판 STA {sta:g} "
            f"→ {DIRECTIONS[0 if sp.direction > 0 else 1]}" + enc)
