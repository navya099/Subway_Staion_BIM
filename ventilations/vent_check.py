from config.layout_cache import cached_layout
import math

from helper.box_piece import footprints_overlap
from passages.passage_spec import MODES, STATION, PathVertex
from ventilations.vent_layout import layout_vent
from ventilations.vent_spec import ALIGNS, END, SIDE, START, EndTower, VentSpec, resolve_vent_names

_EPS = 1e-6


def check_vent_spec(station, spec, name: str):
    """입력 제원 자체의 검사 (층·경로 형식·치수·헌치·그릴, 내공 높이, 위·아래층 외벽과의 간섭)"""
    if not isinstance(spec, VentSpec):
        raise ValueError(f"환기구 {name}: 제원 형식이 올바르지 않습니다 ({spec!r})")
    floors = station.floors
    k = spec.floor
    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= floors:
        raise ValueError(f"환기구 {name}: 층 번호 {k!r} 이(가) 범위(1 ~ {floors})를 벗어납니다")
    if spec.wall not in (SIDE, START, END):
        raise ValueError(f"환기구 {name}: 붙는 벽은 side, start, end 중 하나여야 합니다 ({spec.wall!r})")
    for label, val in (("버림 두께", spec.lean_t), ("버림 내민 폭", spec.lean_ext)):
        if not (math.isfinite(val) and val >= 0):
            raise ValueError(f"환기구 {name}: {label}은(는) 0 이상이어야 합니다 ({val})")
    if spec.tower is not None:
        check_end_tower(spec, name)
    if not isinstance(spec.path, (list, tuple)) or len(spec.path) < 2:
        raise ValueError(f"환기구 {name}: 경로 꼭짓점은 2개 이상이어야 합니다")
    for i, v in enumerate(spec.path, start=1):
        if not isinstance(v, PathVertex) or v.mode not in MODES:
            raise ValueError(f"환기구 {name}: 꼭짓점 {i} 의 형식이 올바르지 않습니다 ({v!r})")
        auto_t = v.y is None and i == 1 and v.mode == STATION         # 첫 꼭짓점 t 비움 = 외벽 바깥면에 붙임
        if (not math.isfinite(v.x) or (not auto_t and (v.y is None or not math.isfinite(v.y)))
                or (v.z is not None and not math.isfinite(v.z))):
            raise ValueError(f"환기구 {name}: 꼭짓점 {i} 의 좌표가 숫자가 아닙니다"
                             + (" (t 를 비울 수 있는 것은 선형 상대 좌표의 첫 꼭짓점뿐)" if v.y is None else ""))
    if not isinstance(spec.cells, int) or isinstance(spec.cells, bool) or not 1 <= spec.cells <= 20:
        raise ValueError(f"환기구 {name}: 련 수는 1 ~ 20 의 정수여야 합니다 ({spec.cells!r})")
    for label, val in (("칸 내공 폭", spec.cell_width), ("칸 내공 높이", spec.cell_height), ("바깥 벽 두께", spec.wall_t),
                       ("바닥 슬래브 두께", spec.floor_t), ("천장 슬래브 두께", spec.roof_t), ("수직구 깊이", spec.depth),
                       ("그릴 두께", spec.grill_t), ("그릴 테두리 폭", spec.grill_frame), ("그릴 살 폭", spec.grill_bar),
                       ("그릴 살 간격", spec.grill_gap)):
        if not val > 0:
            raise ValueError(f"환기구 {name}: {label}은(는) 0보다 커야 합니다 ({val})")
    if spec.cells > 1 and not spec.mid_wall_t > 0:
        raise ValueError(f"환기구 {name}: 중벽 두께는 0보다 커야 합니다 ({spec.mid_wall_t})")
    for label, val in (("헌치 폭", spec.haunch_w), ("헌치 높이", spec.haunch_h)):
        if not val >= 0:
            raise ValueError(f"환기구 {name}: {label}은(는) 0 이상이어야 합니다 ({val})")
    if (spec.haunch_w > 0) != (spec.haunch_h > 0):
        raise ValueError(f"환기구 {name}: 헌치는 폭과 높이를 모두 0 이거나 모두 0보다 크게 입력하세요")
    if spec.haunch_w >= spec.cell_width / 2.0 - _EPS:
        raise ValueError(f"환기구 {name}: 헌치 폭({spec.haunch_w:g}m)이 칸 폭의 절반 이상입니다")
    if spec.haunch_h >= spec.cell_height - _EPS:
        raise ValueError(f"환기구 {name}: 헌치 높이({spec.haunch_h:g}m)가 칸 높이 이상입니다")
    if 2 * spec.grill_frame >= min(spec.cell_width, spec.cell_height, spec.depth) - _EPS:
        raise ValueError(f"환기구 {name}: 그릴 테두리 폭({spec.grill_frame:g}m)이 칸 크기에 비해 너무 큽니다")
    if spec.grill_t >= spec.depth / 2.0:
        raise ValueError(f"환기구 {name}: 그릴 두께({spec.grill_t:g}m)가 너무 큽니다")
    clear = station.clear_height(k)
    if spec.cell_height > clear + _EPS:
        raise ValueError(f"환기구 {name}: 칸 내공 높이({spec.cell_height:g}m)가 {station.level_name(k)} 내공 높이"
                         f"({clear:g}m)보다 큽니다 (측벽 오프닝이 위 슬래브에 닿음)")
    if not (math.isfinite(spec.protrusion) and spec.protrusion >= 0):
        raise ValueError(f"환기구 {name}: 지상 돌출 높이는 0 이상이어야 합니다 ({spec.protrusion})")
    wt = station.wall_t_at(k)          # 아래층 외벽이 더 두꺼우면 그 턱 위의 바닥 슬래브를 뺀다 (passage_layout.lower_ledge)
    top = station.floor_level(k) + spec.cell_height + spec.roof_t
    if k < floors and top > station.floor_level(k + 1) + _EPS and station.wall_t_at(k + 1) > wt + _EPS:
        raise ValueError(f"환기구 {name}: 위층({station.level_name(k + 1)}) 외벽이 더 두꺼워 덕트 천장 슬래브와 겹칩니다")


def check_end_tower(spec, name: str):
    """끝 탑 제원 (칸·벽·자리·넓힘)"""
    tw, w = spec.tower, f"환기구 {name} 끝 탑"
    if not isinstance(tw, EndTower):
        raise ValueError(f"{w}: 제원 형식이 올바르지 않습니다 ({tw!r})")
    if spec.cells != 1:
        raise ValueError(f"{w}: 1련 덕트에만 세울 수 있습니다 (련 수 {spec.cells}) — 칸은 탑에서 나누세요")
    ok = lambda v: isinstance(v, (int, float)) and math.isfinite(v)
    for label, cells in (("진행방향 칸", tw.cells_u), ("폭 방향 칸", tw.cells_v)):
        if not cells or any(not ok(c) or c <= 0 for c in cells):
            raise ValueError(f"{w}: {label} 크기는 0보다 큰 값의 목록이어야 합니다 ({cells!r})")
    for label, v in (("둘레 벽 두께", tw.wall_t), ("지표 부근 벽 두께", tw.top_wall_t), ("넓힌 길이", tw.wide_len)):
        if v is not None and not (ok(v) and v > 0):
            raise ValueError(f"{w}: {label}은(는) 0보다 커야 합니다 ({v})")
    if tw.wall_t is None:
        raise ValueError(f"{w}: 둘레 벽 두께를 입력하세요")
    for label, v in (("칸 사이 벽", tw.part_t), ("얇은 벽 시작 깊이", tw.thin_depth), ("두께 변화 높이", tw.taper_h), ("덕트 넓힘", tw.wide)):
        if not ok(v) or v < 0:
            raise ValueError(f"{w}: {label}은(는) 0 이상이어야 합니다 ({v})")
    if (len(tw.cells_u) > 1 or len(tw.cells_v) > 1) and tw.part_t <= 0:
        raise ValueError(f"{w}: 칸이 여러 개면 칸 사이 벽 두께가 0보다 커야 합니다")
    if tw.top_wall_t is not None and tw.top_wall_t > tw.wall_t + _EPS:
        raise ValueError(f"{w}: 지표 부근 벽({tw.top_wall_t:g}m)이 둘레 벽({tw.wall_t:g}m)보다 두껍습니다")
    if tw.align not in ALIGNS:
        raise ValueError(f"{w}: 자리는 {', '.join(ALIGNS)} 중 하나여야 합니다 ({tw.align!r})")
    if tw.wide > 0 and tw.align == "center":
        raise ValueError(f"{w}: 덕트를 넓히려면 탑 자리를 왼쪽이나 오른쪽으로 하세요 (그 쪽으로 넓힘)")
    if tw.grill and 2 * spec.grill_frame >= min(*tw.cells_u, *tw.cells_v) - _EPS:
        raise ValueError(f"{w}: 그릴 테두리 폭({spec.grill_frame:g}m)이 칸 크기에 비해 너무 큽니다")


def _check_box_floor(cfg, spec, name):
    """수직구 정거장: 박스 층(전환 표고 위)의 벽에만 붙음"""
    from shafts.shaft_layout import circular_floor, is_shaft
    if is_shaft(cfg) and circular_floor(cfg, spec.floor):
        raise ValueError(f"환기구 {name}: {cfg.station.level_name(spec.floor)} 은(는) 원형 구간이라 붙일 수 없습니다 (상부 박스 층의 벽에만)")


def pieces_overlap(p, q) -> bool:
    (a0, a1), (b0, b1) = p.z_range, q.z_range
    return min(a1, b1) - max(a0, b0) > 1e-6 and footprints_overlap(p.footprint(), q.footprint())


@cached_layout("vents")
def layout_vents(cfg) -> list:
    """환기구마다 VentLayout (이름 확정 + 입력 검사 + 배치 계산 + 측벽 오프닝 범위 + 경로 자기 겹침)"""
    st = cfg.station
    names = resolve_vent_names(cfg.vents)
    out = []
    for name, spec in zip(names, cfg.vents):
        check_vent_spec(st, spec, name)
        _check_box_floor(cfg, spec, name)
        lay = layout_vent(cfg, spec, name)
        for _, _, _, t0, t1, *_ in lay.end_openings:
            if t0 < -st.width / 2.0 - _EPS or t1 > st.width / 2.0 + _EPS:
                raise ValueError(f"환기구 {name}: 단부벽 오프닝 t {t0:.3f} ~ {t1:.3f} 이(가) 내공 폭(±{st.width / 2.0:g}m)을 벗어납니다")
        _check_own_range(st, lay, name)
        pieces = lay.concrete_pieces()
        _check_self(pieces, name)
        out.append(lay)
    return out


def _check_own_range(st, lay, name):
    """측벽 칸별 오프닝이 그 층 내공 길이 안"""
    if lay.wall_openings:
        lo = min(o[3] for o in lay.wall_openings)
        hi = max(o[4] for o in lay.wall_openings)
        fl = lay.wall_openings[0][1]
        c0, c1 = st.s_clear(fl) if isinstance(fl, int) and 1 <= fl <= st.floors else (0.0, st.length)   # 층별 길이
        if lo < c0 - _EPS or hi > c1 + _EPS:
            raise ValueError(f"환기구 {name}: 측벽 오프닝 s {lo:.3f} ~ {hi:.3f} 이(가) 내공 길이({c0:g} ~ {c1:g}m)를 벗어납니다")


def _check_self(pieces, name):
    """이웃하지 않은 구간끼리 겹치면 경로가 스스로 교차"""
    for i, p in enumerate(pieces):
        for q in pieces[i + 1:]:
            if abs(p.local["seg"] - q.local["seg"]) > 1 and pieces_overlap(p, q):
                raise ValueError(f"환기구 {name}: 경로가 스스로 겹칩니다 (구간 {p.local['seg'] + 1} 와 {q.local['seg'] + 1})")


def check_vent_layouts(cfg, vents: list, passages: list):
    """환기구끼리, 환기구와 출구통로가 겹치지 않을 것"""
    for i, a in enumerate(vents):
        for b in vents[i + 1:]:
            if any(pieces_overlap(p, q) for p in a.concrete_pieces() for q in b.concrete_pieces()):
                raise ValueError(f"환기구 {a.name} 와 {b.name} 이(가) 서로 겹칩니다")
        for b in passages:
            if any(pieces_overlap(p, q) for p in a.concrete_pieces() for q in b.pieces()):
                raise ValueError(f"환기구 {a.name} 와 출구통로 {b.name} 이(가) 서로 겹칩니다")
