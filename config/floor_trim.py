"""층마다 길이가 다른 정거장 (층별 시점·종점 줄임 — StationParameters.trims, 사용자 지정: 아무 층이나 자유).

층 n 내공 s 범위 = st.s_clear(n), 외곽 = st.s_outer(n) (단부 벽은 그 층 끝에). 층 i 와 위층 i+1 사이:
- 중간 슬래브 = 아래층 내공 ∩ 위층 외곽 s 범위 (위층 단부 벽은 중간 슬래브 위에 섬)
- 위층이 없는 아래층 부분(exposed) = 천장 두께(roof_t) 슬래브, 하면 = 중간 슬래브 하면 그대로 (사용자 지정 — 아래층 층고 유지,
  윗면은 위층 FL 과 다를 수 있음), 아래층 외곽 전폭. 그 자리 아래층 벽은 슬래브 하면까지
- 아래층이 없는 위층 부분(overhang) = 바닥 두께(floor_t) 슬래브, 상면 = 위층 FL, 위층 외곽 전폭
실·마감·기둥·검사: 줄인 자리는 내공에서 빠짐 (floor_holes — 관통 절단과 같은 길, has_pockets 참 → 사다리꼴 실 경로)
"""

BIG = 1.0e3


def trimmed(cfg) -> bool:
    return bool(cfg.station.trimmed)


def floor_trimmed(cfg, n: int) -> bool:
    return cfg.station.trim_at(n) != (0.0, 0.0)


def _spans(cfg, lo: int, hi: int) -> list:
    """층 lo 외곽 중 층 hi 가 덮지 않는 s 구간 — 줄임(내공 끝)이 다른 쪽만 (같은 줄임이면 벽 두께가 달라도 없음, 줄이지 않은 정거장과 같음)"""
    st = cfg.station
    (o0, o1), (p0, p1) = st.s_outer(lo), st.s_outer(hi)
    (c0, c1), (d0, d1) = st.s_clear(lo), st.s_clear(hi)
    out = []
    if d0 > c0 + 1e-9 and p0 > o0 + 1e-9:                 # 시점 쪽: hi 가 더 짧음
        out.append((o0, min(p0, o1)))
    if d1 < c1 - 1e-9 and p1 < o1 - 1e-9:                 # 종점 쪽
        out.append((max(p1, o0), o1))
    return [(x, y) for x, y in out if y - x > 1e-9]


def exposed(cfg, n: int) -> list:
    """층 n 외곽 중 위층이 없는 s 구간 (위층을 줄인 쪽) — 최상층은 빈 목록"""
    if n >= cfg.station.floors:
        return []
    return _spans(cfg, n, n + 1)


def overhang(cfg, n: int) -> list:
    """층 n 외곽 중 아래층이 없는 s 구간 (아래층을 줄인 쪽) — 최하층은 빈 목록"""
    if n <= 1:
        return []
    return _spans(cfg, n, n - 1)


def trim_holes(cfg, n: int) -> list:
    """층 n 에서 내공(0 ~ L)으로부터 빼는 자리 (줄인 시점·종점 쪽) — 사다리꼴"""
    from helper import trap_region as TR
    st = cfg.station
    a, b = st.s_clear(n)
    out = []
    if a > 1e-9:
        out.append(TR.rect(-BIG, a, -BIG, BIG))
    if b < st.length - 1e-9:
        out.append(TR.rect(b, st.length + BIG, -BIG, BIG))
    return out


def clip_s(traps: list, s0: float, s1: float) -> list:
    """사다리꼴 조각을 s 구간으로 자름"""
    from helper import trap_region as TR
    if not traps or s1 - s0 <= 1e-9:
        return []
    return TR.intersect(list(traps), [TR.rect(s0, s1, -BIG, BIG)])
