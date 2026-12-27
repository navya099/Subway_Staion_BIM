import dataclasses
import math
from typing import Optional


DEFAULT_WALL_T = 1.0           # 외벽 두께 기본값 (m)


def _positive(value, label):
    if not value > 0:          # NaN 도 걸러냄
        raise ValueError(f"{label}은(는) 0보다 커야 합니다 ({value})")


@dataclasses.dataclass
class TunnelParams:
    """대단면 터널 정거장 단면 (1-아치, NATM 3심 아치 — tunnels/section_geom). 아치 중심 = 선형 중심, 내공 바닥선 = FL

    R1 / top_angle: 위 원호 반경 (m) / 중심각 (도), R2 / r2_angle: 옆 원호 반경 / 중심각, ts: 라이닝 두께 (m)
    (바닥 = 본체 바닥 슬래브 두께 floor_t — 라이닝 바닥도 같은 높이)"""
    R1: float = 14.0
    top_angle: float = 90.0
    R2: float = 10.0
    r2_angle: float = 69.0
    ts: float = 0.8


@dataclasses.dataclass
class ShaftParams:
    """원형 수직구 정거장 (shafts/shaft_layout.py) — 내공 = 정사각 W × W (L = W), 원 내경 = W, 원 중심 = 내공 가운데.

    lining_t: 원형 라이닝 두께 (m), switch_el: 원형 → 박스 전환 절대 표고 (그 아래 = 원형 라이닝, 위 = 사각 박스 벽 —
    벽 두께 = 층별 외벽 두께), None = 꼭대기까지 원형
    inner_d: 원 내경 (m). None = 내공 폭 W (이때 L = W 이어야 함). 주면 상부 박스 내공 L × W 를 원보다 크게(직사각형) 할 수 있음
    center_s / center_t: 원 중심의 정거장 로컬 위치 (m). None = 내공 가운데 (L/2, 0)"""
    lining_t: float = 0.9
    switch_el: Optional[float] = None
    inner_d: Optional[float] = None
    center_s: Optional[float] = None
    center_t: Optional[float] = None


@dataclasses.dataclass
class StationParameters:
    """정거장 제원 데이터 클래스 (GUI 초기값도 이 기본값을 그대로 사용)

    높이 기준: 본체 바닥 슬래브 상면 = 0. 층 높이는 '그 층 바닥 슬래브 상면 ~ 바로 위 슬래브 상면' (최상층은 천장 슬래브 상면까지)이고,
    층 높이의 합이 정거장 총 높이(바닥 슬래브 상면 ~ 천장 슬래브 상면)다. 각 층의 내공 높이 = 층 높이 − 위쪽 슬래브 두께.
    길이 L · 폭 W 는 벽체 **안쪽 면 사이(내공)** 치수이고 모든 층에서 고정이다 (s ∈ [0, L], t ∈ [−W/2, W/2] 이 내공 영역).
    외벽 두께는 층마다 다를 수 있으며, 벽은 내공 영역 바깥쪽으로 붙는다: 층 n 의 외곽 = 내공 + 양쪽 wall_t[n] 이라
    바깥면이 층마다 계단식으로 달라진다 (안쪽 면은 변하지 않음). 마감벽도 같은 두께로 s < 0 과 s > L 쪽에 붙는다.
    각 층의 외벽은 그 층의 층 높이 구간을 차지하며(최상층은 천장 슬래브 하면까지), 중간층 바닥 슬래브는 내공 영역 전체를 덮는다.
    본체 바닥 슬래브는 최하층 외곽, 본체 천장 슬래브는 최상층 외곽과 같은 범위다.

    Attributes:
        start_station: 정거장 시작 측점
        length: 내공 길이 (m): 시·종점 마감벽 안쪽 면 사이
        width: 내공 폭 (m): 좌·우 외벽 안쪽 면 사이
        offset: FL과 바닥 슬래브 OFFSET
        floor_heights: 층별 높이 (m), 최하층부터. 층수 = 개수
        wall_ts: 층별 외벽 두께 (m), 최하층부터 (측벽과 시·종점 마감벽에 같이 적용). 비워 두면 모든 층 DEFAULT_WALL_T
        floor_t: 본체 바닥 슬래브 두께 (m) (최하층 아래)
        mid_t: 중간층 바닥 슬래브 두께 (m) (층 사이의 슬래브, 층수 2 이상일 때)
        roof_t: 본체 천장 슬래브 두께 (m) (최상층 위)
        sta_tick: 평면도 측점 표기 간격 (m)
        ground_el: 지표면 절대 표고 (m, 정거장 공통 — 평탄 지표). None = 지표 없음. 수직구로 끝나는 환기구 상단
            (= 지표 + 지상 돌출 높이)과 출입구(따로 주지 않으면)의 기준
        trims: 층별 (시점 줄임, 종점 줄임) m, 최하층부터. 비우면 모두 0. 층 n 의 내공 s 범위 = [시점 줄임, L − 종점 줄임]
            (그 층 단부 벽은 그 자리에, 길이 L 은 모든 층을 담는 범위). 위층이 없는 아래층 부분은 천장 두께 슬래브(하면 = 중간 슬래브 하면),
            아래층이 없는 위층 부분은 바닥 두께 슬래브(상면 = 그 층 FL) — config/floor_trim.py
        widths: 층별 내공 폭 (m), 최하층부터, None = W. 터널 단면만 — W 보다 넓은 층은 양쪽 같은 양의 전 길이 내공 확폭으로 바뀜
            (config.widening.widenings_of → 실·마감·승강장이 넓어진 내공을 씀, 중간 슬래브 가운데 = 아래층 내공 폭)
        mid_ts: 중간 슬래브별 두께 (m), 아래부터 (i 번째 = i층/i+1층 사이), None = mid_t. 비우면 모두 mid_t
    """
    start_station: float = 0.0
    length: float = 200.0          # L (m) 내공 길이
    width: float = 18.0            # W (m) 내공 폭
    offset: float = 0.0            # 선형~바닥 상단 오프셋 (m)
    floor_heights: list = dataclasses.field(default_factory=lambda: [6.0, 6.0])   # 층별 높이 (m), 최하층부터
    wall_ts: list = dataclasses.field(default_factory=list)   # 층별 외벽 두께 (m), 최하층부터
    floor_t: float = 1.2           # 본체 바닥 슬래브 두께 (m)
    mid_t: float = 1.0             # 중간층 바닥 슬래브 두께 (m)
    roof_t: float = 1.0            # 본체 천장 슬래브 두께 (m)
    sta_tick: float = 20.0         # 평면도 측점 표기 간격 (m)
    ground_el: Optional[float] = None   # 지표면 절대 표고 (m), None = 지표 없음
    level_names: Optional[list] = None  # 층 이름 (최하층부터, None = B?F 자동) — 부속 박스가 본체 층 이름을 씀
    trims: list = dataclasses.field(default_factory=list)    # 층별 (시점 줄임, 종점 줄임) m, 최하층부터 — 비우면 모두 0
    section: str = "box"           # 본체 단면: box = 개착 박스 | tunnel = 1-아치 터널 (tunnels/tunnel_layout.py) | shaft = 원형 수직구
    tunnel: Optional[TunnelParams] = None   # 터널 단면 제원 (section = tunnel 일 때, None 이면 기본값)
    shaft: Optional[ShaftParams] = None     # 수직구 제원 (section = shaft 일 때, None 이면 기본값 — shafts/shaft_layout.py)
    widths: list = dataclasses.field(default_factory=list)   # 층별 내공 폭 (m, 최하층부터, None = W) — 터널 단면만 (config/widening.widenings_of)

    mid_ts: list = dataclasses.field(default_factory=list)   # 중간 슬래브별 두께 (m, 아래부터, None = mid_t)

    upper = None                   # 수직구 위에 얹힌 정거장 바닥층 (config.station_above.UpperFloor, apply_links 가 정함 — 입력 아님)

    def __post_init__(self):
        if not self.wall_ts:                    # 층별 외벽 두께를 주지 않으면 모든 층 기본 두께
            self.wall_ts = [DEFAULT_WALL_T] * len(self.floor_heights)
        if self.section == "tunnel" and self.tunnel is None:
            self.tunnel = TunnelParams()
        if self.section == "shaft" and self.shaft is None:
            self.shaft = ShaftParams()

    # ---------- 층 구성 (모든 엔진/내보내기가 이 메서드로만 높이를 계산한다) ----------
    @property
    def floors(self) -> int:
        return len(self.floor_heights)

    @property
    def height(self) -> float:
        """정거장 총 높이 H = 층 높이의 합 (본체 바닥 슬래브 상면 ~ 천장 슬래브 상면)"""
        return float(sum(self.floor_heights))

    def level_name(self, floor_n: int) -> str:
        """floor_n: 1 = 최하층"""
        if self.upper is not None and floor_n == self.floors + 1:
            return self.upper.name
        if self.level_names and 1 <= floor_n <= len(self.level_names):
            return self.level_names[floor_n - 1]
        return f"B{self.floors - floor_n + 1}F" if self.floors > 1 else f"{floor_n}F"

    def floor_level(self, floor_n: int) -> float:
        """층 floor_n 의 바닥 슬래브 상면 높이 (본체 바닥 슬래브 상면 = 0). floor_n = floors + 1 이면 천장 슬래브 상면 (= 총 높이)"""
        return float(sum(self.floor_heights[:floor_n - 1]))

    # ---------- 수직구 위 정거장까지 오르는 설비 (층수 + 1 = 위 정거장 최하층) ----------
    @property
    def top_stop(self) -> int:
        """설비가 도착할 수 있는 맨 위 층 번호 (위에 맞닿은 정거장이 있는 수직구는 층수 + 1)"""
        return self.floors + (1 if self.upper is not None else 0)

    def arrive_level(self, floor_n: int) -> float:
        """층 floor_n 의 구조 바닥 — 층수 + 1 은 위 정거장 바닥 슬래브 상면 (없으면 천장 슬래브 상면)"""
        up = self.upper.slab_t if self.upper is not None and floor_n == self.floors + 1 else 0.0
        return self.floor_level(floor_n) + up

    def pierce_t(self, floor_n: int) -> float:
        """층 floor_n 에서 오르는 설비가 지나는 슬래브 두께 (최상층은 위 정거장 바닥 슬래브, 없으면 천장 슬래브)"""
        if floor_n == self.floors and self.upper is not None:
            return self.upper.slab_t + (self.roof_t if self.upper.roof else 0.0)
        return self.slab_above_t(floor_n)

    def roof_climb(self, floor_n: int) -> bool:
        """층 floor_n 에서 오르면 지붕 위 출입구 중층에 닿는가 (천장 슬래브 상면 ≠ 도착 바닥)"""
        return self.upper is not None and self.upper.roof and floor_n == self.floors

    def slab_top(self, floor_n: int) -> float:
        """층 floor_n 에서 오르는 설비가 뚫는 슬래브의 상면 (지붕 위 출입구 = 천장 슬래브 상면, 그 밖 = 도착 바닥)"""
        return self.floor_level(floor_n + 1) if self.roof_climb(floor_n) else self.arrive_level(floor_n + 1)

    def soffit_level(self, floor_n: int) -> float:
        """층 floor_n 위 슬래브 하면 (층수 + 1 = 위 정거장 최하층 위 슬래브)"""
        if floor_n == self.floors + 1 and self.upper is not None:
            return self.arrive_level(floor_n) + self.upper.clear_h
        return self.arrive_level(floor_n + 1) - self.pierce_t(floor_n)

    def wall_t_at(self, floor_n: int) -> float:
        """층 floor_n 의 외벽 두께 (floor_n: 1 = 최하층)"""
        return self.wall_ts[floor_n - 1]

    @property
    def max_wall_t(self) -> float:
        return max(self.wall_ts)

    def width_at(self, floor_n: int) -> float:
        """층 floor_n 의 내공 폭 (층별 내공 폭을 주지 않으면 W)"""
        if self.widths and 1 <= floor_n <= len(self.widths) and self.widths[floor_n - 1] is not None:
            return float(self.widths[floor_n - 1])
        return self.width

    def outer_width(self, floor_n: int) -> float:
        """층 floor_n 의 외곽 폭 = 내공 폭 + 양쪽 외벽 두께"""
        return self.width + 2.0 * self.wall_t_at(floor_n)

    def outer_length(self, floor_n: int) -> float:
        """층 floor_n 의 외곽 길이 = 그 층 내공 길이 + 양쪽 마감벽 두께"""
        a, b = self.s_clear(floor_n)
        return b - a + 2.0 * self.wall_t_at(floor_n)

    # ---------- 층별 길이 (시점·종점 줄임) ----------
    def trim_at(self, floor_n: int) -> tuple:
        """층 floor_n 의 (시점 줄임, 종점 줄임) — 주지 않은 층은 (0, 0)"""
        if self.trims and 1 <= floor_n <= len(self.trims) and self.trims[floor_n - 1]:
            a, b = self.trims[floor_n - 1]
            return float(a or 0.0), float(b or 0.0)
        return 0.0, 0.0

    @property
    def trimmed(self) -> bool:
        """층마다 길이가 다른가 (줄인 층이 하나라도 있나)"""
        return any(a > 0 or b > 0 for a, b in (self.trim_at(n) for n in range(1, self.floors + 1)))

    def s_clear(self, floor_n: int) -> tuple:
        """층 floor_n 의 내공 s 범위 (단부 벽 안쪽 면)"""
        a, b = self.trim_at(floor_n)
        return a, self.length - b

    def s_outer(self, floor_n: int) -> tuple:
        """층 floor_n 의 외곽 s 범위 (단부 벽 바깥면)"""
        a, b = self.s_clear(floor_n)
        w = self.wall_t_at(floor_n)
        return a - w, b + w

    def mid_t_at(self, slab_no: int) -> float:
        """중간 슬래브 slab_no (= 아래층 번호, 1 ~ 층수 − 1) 의 두께"""
        if self.mid_ts and 1 <= slab_no <= len(self.mid_ts) and self.mid_ts[slab_no - 1] is not None:
            return float(self.mid_ts[slab_no - 1])
        return self.mid_t

    def slab_above_t(self, floor_n: int) -> float:
        """층 floor_n 바로 위 슬래브 두께 (최상층은 천장 슬래브)"""
        return self.mid_t_at(floor_n) if floor_n < self.floors else self.roof_t

    def clear_height(self, floor_n: int) -> float:
        """층 floor_n 의 내공 높이 = 층 높이 − 위쪽 슬래브 두께"""
        return self.floor_heights[floor_n - 1] - self.slab_above_t(floor_n)

    def validate(self):
        """제원이 물리적으로 말이 되는지 검사 (잘못되면 어떤 값인지 밝혀 ValueError)"""
        for label, v in (("정거장 내공 길이", self.length), ("정거장 내공 폭", self.width),
                         ("본체 바닥 슬래브 두께", self.floor_t),
                         ("중간층 바닥 슬래브 두께", self.mid_t), ("측점 표기 간격", self.sta_tick)):
            _positive(v, label)
        if self.section == "shaft":                    # 수직구: 천장 슬래브 0 = 없음 (위에 개착 정거장 바닥 슬래브)
            if not (math.isfinite(self.roof_t) and self.roof_t >= 0):
                raise ValueError(f"본체 천장 슬래브 두께는 0 이상이어야 합니다 ({self.roof_t})")
        else:
            _positive(self.roof_t, "본체 천장 슬래브 두께")
        if self.section not in ("box", "tunnel", "shaft"):
            raise ValueError(f"본체 단면 종류를 알 수 없습니다 ({self.section!r} — box | tunnel | shaft)")
        if not isinstance(self.floor_heights, (list, tuple)) or len(self.floor_heights) < 1:
            raise ValueError("층별 높이가 비어 있습니다. 층수는 1 이상이어야 합니다")
        for n, h in enumerate(self.floor_heights, start=1):
            _positive(h, f"{self.level_name(n)} 층 높이")
        if not (math.isfinite(self.start_station) and math.isfinite(self.offset)):
            raise ValueError("시작 측점/오프셋이 유한한 숫자가 아닙니다")
        if self.ground_el is not None and not math.isfinite(self.ground_el):
            raise ValueError(f"지표 EL 이 유한한 숫자가 아닙니다 ({self.ground_el})")
        if len(self.wall_ts) != len(self.floor_heights):
            raise ValueError(f"층별 외벽 두께 개수({len(self.wall_ts)})가 층수({self.floors})와 다릅니다")
        for n, wt in enumerate(self.wall_ts, start=1):
            _positive(wt, f"{self.level_name(n)} 외벽 두께")
        if self.mid_ts:
            if len(self.mid_ts) > self.floors - 1:
                raise ValueError(f"중간 슬래브별 두께 개수({len(self.mid_ts)})가 중간 슬래브 수({self.floors - 1})보다 많습니다")
            for i in range(1, self.floors):
                _positive(self.mid_t_at(i), f"{self.level_name(i)} 위 슬래브 두께")
        if self.trims:
            if len(self.trims) != self.floors:
                raise ValueError(f"층별 시점·종점 줄임 개수({len(self.trims)})가 층수({self.floors})와 다릅니다")
            for n in range(1, self.floors + 1):
                a, b = self.trim_at(n)
                if not (math.isfinite(a) and math.isfinite(b)) or a < 0 or b < 0:
                    raise ValueError(f"{self.level_name(n)} 시점·종점 줄임은 0 이상이어야 합니다 ({a:g}, {b:g})")
                if self.length - a - b < 1.0:
                    raise ValueError(f"{self.level_name(n)} 시점·종점 줄임({a:g} + {b:g}m)이 너무 커서 내공 길이가 1m 미만입니다")
            if self.trim_at(1) != (0.0, 0.0):
                raise ValueError(f"{self.level_name(1)}(최하층 = 승강장층) 길이 줄임은 아직 지원하지 않습니다 — "
                                 "내공 길이 L 을 최하층 길이로 하고 위층을 줄이세요")
            for n in range(1, self.floors):
                (a0, a1), (b0, b1) = self.s_outer(n), self.s_outer(n + 1)
                if min(a1, b1) - max(a0, b0) < 1.0:
                    raise ValueError(f"{self.level_name(n)} 와 {self.level_name(n + 1)} 이(가) 길이 방향으로 겹치지 않습니다 "
                                     "(층별 시점·종점 줄임을 확인하세요)")
        if any(w is not None for w in (self.widths or [])):
            if self.section != "tunnel":
                raise ValueError("층별 내공 폭은 터널 단면 정거장만 쓸 수 있습니다 (개착 박스는 구조물 확폭을 쓰세요)")
            if len(self.widths) != self.floors:
                raise ValueError(f"층별 내공 폭 개수({len(self.widths)})가 층수({self.floors})와 다릅니다")
            for n in range(1, self.floors + 1):
                w = self.width_at(n)
                if not math.isfinite(w) or w < self.width - 1e-9:
                    raise ValueError(f"{self.level_name(n)} 내공 폭({w:g}m)은 기준 내공 폭 W({self.width:g}m) 이상이어야 합니다 "
                                     "(W 를 가장 좁은 층 폭으로 하세요)")
        for n in range(1, self.floors + 1):
            if self.clear_height(n) <= 0:
                kind = "천장" if n == self.floors else "중간층 바닥"
                raise ValueError(f"{self.level_name(n)} 층 높이({self.floor_heights[n - 1]:g}m)가 위쪽 {kind} 슬래브 두께"
                                 f"({self.slab_above_t(n):g}m) 이하입니다. 층 높이나 슬래브 두께를 확인하세요")
