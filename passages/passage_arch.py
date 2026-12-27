"""통로 단면 윤곽 (박스 | 아치) — 구조 조각·겹침 외곽·마감 천장 검사·수직구 라이닝 개구부가 같은 윤곽을 쓴다.

높이 dz = 꼭짓점 높이(바닥 채움 윗면) 기준, v = 진행방향 왼쪽 +. 윤곽은 v 가 큰 쪽(왼쪽 벽)에서 작은 쪽으로 가는 꺾은선.
아치(실무 환승통로 표준단면): 연직 벽 + 위 원호(반경 R1 = arch_r, 중심각 arch_angle, 중심 = 통로 중심선) + 양옆 원호(반경 R2,
중심 높이 = 벽 윗면 = 아치 시작선 S.L — 벽에 접하고 위 원호와 접함) → R2 = (a − R1·sin(θ/2)) / (1 − sin(θ/2)),
아치 높이 = R1 − (R1 − R2)·cos(θ/2), 시작선 = 꼭대기 − 아치 높이. R1 을 비우면 반원. 라이닝 두께 = 벽 두께 (둘레 일정).
원호는 ARC_STEP 표본의 내접 꺾은선이라 안·바깥 윤곽이 꼭짓점마다 짝이 됨 (라이닝 고리 = 볼록 사각형).
"""
import math

ARC_STEP = 6.0           # 원호 표본 (도)
ARCH, BOX = "arch", "box"


def is_arch(spec) -> bool:
    return getattr(spec, "section", BOX) == ARCH


def arch_radii(spec) -> tuple:
    """(R1, 반각 θ/2 (rad), R2, 아치 높이)"""
    a = spec.half_in
    if spec.arch_r is None:
        return a, math.radians(spec.arch_angle) / 2.0, a, a
    R1, h = spec.arch_r, math.radians(spec.arch_angle) / 2.0
    R2 = (a - R1 * math.sin(h)) / (1.0 - math.sin(h))
    return R1, h, R2, R1 - (R1 - R2) * math.cos(h)


def spring(spec) -> float:
    """아치 시작선(벽 윗면) 높이. 박스는 천장 하면"""
    return spec.clear_height - arch_radii(spec)[3] if is_arch(spec) else spec.clear_height


def check_arch(spec, what: str):
    """단면 종류·아치 치수 검사 (ValueError)"""
    if getattr(spec, "section", BOX) not in (BOX, ARCH):
        raise ValueError(f"{what}: 단면 종류가 올바르지 않습니다 ({spec.section!r})")
    if not is_arch(spec):
        return
    if spec.arch_r is not None and not (math.isfinite(spec.arch_r) and spec.arch_r > 0):
        raise ValueError(f"{what}: 아치 위 원호 반경은 0보다 커야 합니다 ({spec.arch_r})")
    if not (math.isfinite(spec.arch_angle) and 0 < spec.arch_angle < 180):
        raise ValueError(f"{what}: 아치 위 원호 각은 0 ~ 180° 사이여야 합니다 ({spec.arch_angle})")
    R1, h, R2, rise = arch_radii(spec)
    if R1 < spec.half_in - 1e-9:
        raise ValueError(f"{what}: 아치 위 원호 반경({R1:g}m)이 내공 폭의 절반({spec.half_in:g}m)보다 작습니다")
    if R2 <= 1e-6:
        raise ValueError(f"{what}: 아치 위 원호(반경 {R1:g}m, {spec.arch_angle:g}°)가 내공 폭({spec.inner_width:g}m)보다 넓습니다 "
                         "— 반경이나 각을 줄이세요")
    if spring(spec) <= 1e-6:
        raise ValueError(f"{what}: 아치 높이({rise:.3f}m)가 바닥 위 내공 높이({spec.clear_height:g}m) 이상입니다 — 내공 높이를 늘리세요")
    if abs(spec.roof_t - spec.wall_t) > 1e-9:
        raise ValueError(f"{what}: 아치 단면은 라이닝 두께가 일정합니다 — 천장 두께({spec.roof_t:g}m)를 벽 두께({spec.wall_t:g}m)와 같게 하세요")
    if spec.top_haunch_w > 0 or spec.top_haunch_h > 0 or spec.bottom_haunch_w > 0 or spec.bottom_haunch_h > 0:
        raise ValueError(f"{what}: 아치 단면에는 헌치를 쓸 수 없습니다")
    if spec.stairs:
        raise ValueError(f"{what}: 아치 단면 통로에는 아직 계단 구간을 쓸 수 없습니다")


def _arc(spec, off: float) -> list:
    R1, h, R2, rise = arch_radii(spec)
    a, zs = spec.half_in, spring(spec)
    e = math.pi / 2.0 - h                                       # 옆 원호 각 (수평에서)
    n2 = max(1, math.ceil(math.degrees(e) / ARC_STEP - 1e-9))
    n1 = 2 * max(1, math.ceil(math.degrees(h) / ARC_STEP - 1e-9))   # 짝수: 꼭대기가 꼭짓점
    right = [(a - R2 + (R2 + off) * math.cos(e * k / n2), zs + (R2 + off) * math.sin(e * k / n2)) for k in range(n2)]
    zc = zs - (R1 - R2) * math.cos(h)
    top = [((R1 + off) * math.cos(e + 2.0 * h * k / n1), zc + (R1 + off) * math.sin(e + 2.0 * h * k / n1)) for k in range(n1 + 1)]
    top[n1 // 2] = (0.0, zc + R1 + off)
    return right + top + [(-v, z) for v, z in reversed(right)]


def inner_line(spec) -> list:
    """내공 천장 윤곽 [(v, dz)] (왼쪽 벽 윗면 → 오른쪽 벽 윗면, 헌치 포함)"""
    a, H = spec.half_in, spec.clear_height
    if is_arch(spec):
        return _arc(spec, 0.0)
    hw, hh = spec.top_haunch_w, spec.top_haunch_h
    if hw > 0 and hh > 0:
        return [(a, H - hh), (a - hw, H), (-a + hw, H), (-a, H - hh)]
    return [(a, H), (-a, H)]


def outer_line(spec) -> list:
    """구조 바깥 천장 윤곽 [(v, dz)]"""
    if is_arch(spec):
        return _arc(spec, spec.wall_t)
    b, H = spec.half_out, spec.clear_height + spec.roof_t
    return [(b, H), (-b, H)]


def outer_section(spec, bottom: float) -> list:
    """구조 외곽 볼록 다각형 (바닥 높이 bottom 부터)"""
    return [(-spec.half_out, bottom), (spec.half_out, bottom)] + outer_line(spec)


def ceil_at(spec, v: float) -> float:
    """내공 천장 하면 높이 (|v| > 내공 반폭이면 벽 윗면 높이)"""
    line, v = inner_line(spec), abs(v)
    if v >= line[0][0]:
        return line[0][1]
    for (v0, z0), (v1, z1) in zip(line, line[1:]):
        if v1 <= v <= v0:
            return z0 + (z1 - z0) * (v0 - v) / (v0 - v1) if v0 > v1 else max(z0, z1)
    return line[0][1]


def ring_quads(spec) -> list:
    """아치 라이닝 고리 조각 (볼록 사각형 [(v, dz)])"""
    p, q = _arc(spec, 0.0), _arc(spec, spec.wall_t)
    return [[p[i], q[i], q[i + 1], p[i + 1]] for i in range(len(p) - 1)]


def view_groups(e) -> list:
    """종단 투영·너머 윤곽용 조각 묶음 [면 목록] — 아치 라이닝 고리는 구간마다 한 묶음 (6° 조각 이음선이 겹선으로 보이지 않게)"""
    ring = {}
    out = []
    for p in e.pieces:
        if p.local.get("ring"):
            ring.setdefault(p.local.get("seg"), []).extend(p.faces())
        else:
            out.append(p.faces())
    return out + list(ring.values())


def cap_above(spec, z: float, lim: float) -> list:
    """내공 천장 아래 · 높이 z 위 부분 (|v| ≤ lim) 을 연직 띠(사다리꼴·삼각형)로 [[(v, dz)]] — 접합부 막이 벽·끝 벽의 아치 부분"""
    line = inner_line(spec)
    vs = sorted({v for v, _ in line if abs(v) < lim} | {lim, -lim})
    pts = [(v, ceil_at(spec, v)) for v in vs]
    out = []
    for (v0, h0), (v1, h1) in zip(pts, pts[1:]):
        if h0 < z < h1:                                         # 높이 z 를 지나는 곳에서 자름
            v0, h0 = v0 + (v1 - v0) * (z - h0) / (h1 - h0), z
        elif h1 < z < h0:
            v1, h1 = v0 + (v1 - v0) * (z - h0) / (h1 - h0), z
        if max(h0, h1) - z < 1e-9 or min(h0, h1) < z - 1e-9 or v1 - v0 < 1e-9:
            continue
        poly = [(v0, z), (v1, z)] + ([(v1, h1)] if h1 - z > 1e-9 else []) + ([(v0, h0)] if h0 - z > 1e-9 else [])
        out.append(poly)
    return out


def opening_slices(spec, half: float, grow: float = 1.0) -> list:
    """내공(바닥 채움 윗면 ~ 천장) 개구부를 v 조각으로 [(v0, v1, 높이)] — |v| ≤ half, 높이 = 조각 안 천장 하면 최댓값.
    grow: 조각 경계를 이만큼 바깥으로 벌림 (원형 라이닝은 안쪽 면에서 같은 각 폭이 좁아지므로 바깥 반지름 / 안 반지름)"""
    line = inner_line(spec)
    core = sorted({v for v, _ in line if abs(v) < half - 1e-6} | {half, -half, 0.0})
    out = []
    for a, b in zip(core, core[1:]):
        h = max(ceil_at(spec, a), ceil_at(spec, b))
        if out and abs(out[-1][2] - h) < 1e-9:
            out[-1] = (out[-1][0], b * grow, h)
        else:
            out.append((a * grow, b * grow, h))
    return out
