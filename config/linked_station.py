"""다중 정거장 (환승 — 기존 노선 정거장): 기준 정거장 설정에 다른 정거장들을 붙임.

정거장마다 자기 선형·층·벽·슬래브를 가진 완전한 StationProjectConfig (배치 형태는 두 선형이 정함 — 고정된 형태 없음).
종류: full = 상세 (본체와 같은 엔진: 승강장·기둥·실·마감 …) | box = 외곽만 (선형 + 간단 치수 → 벽·슬래브만).
검사: 이름(비지 않음·중복 없음), 정거장마다 제원 검사(오류 앞에 '정거장 이름:'), 정거장끼리 입체 겹침
(본체끼리 + 한 정거장의 통로·출입구·환기구·외부 EV·부속 박스가 다른 정거장 본체와) — 맞닿음은 허용.
"""
from dataclasses import dataclass

KINDS = ("full", "box")
KIND_LABELS = {"full": "상세", "box": "외곽만"}


@dataclass
class LinkedStation:
    name: str
    kind: str = "full"
    cfg: object = None                   # StationProjectConfig


def station_label(cfg) -> str:
    return cfg.name or "신규 정거장"


def check_linked(cfg):
    """붙은 정거장 검사 (기준 정거장 validate 끝에서)"""
    if not cfg.linked:
        return
    names = [station_label(cfg)]
    for ls in cfg.linked:
        if not isinstance(ls, LinkedStation) or ls.cfg is None:
            raise ValueError("붙은 정거장 형식이 올바르지 않습니다")
        if not str(ls.name).strip():
            raise ValueError("정거장 이름이 비어 있습니다")
        if ls.name in names:
            raise ValueError(f"정거장 이름이 중복됩니다: {ls.name}")
        if ls.kind not in KINDS:
            raise ValueError(f"정거장 {ls.name}: 종류는 {' | '.join(KIND_LABELS.values())} 중 하나여야 합니다 ({ls.kind!r})")
        names.append(ls.name)
    # 수직구 먼저 (위 정거장 검증이 아래 수직구 배치를 씀), 그 과정에서 이미 검증한 정거장은 건너뜀
    for ls in sorted(cfg.linked, key=lambda x: x.cfg.above is None):
        if ls.cfg._ready:
            continue
        try:
            ls.cfg.validate()
        except ValueError as e:
            raise ValueError(f"정거장 {ls.name}: {e}") from None
    check_station_overlaps(cfg)


def _tol(cfg) -> float:
    """본체 외곽 상자(측점 표본 사이 현)의 곡선 근사 오차 — 오목한 쪽 현이 휨(κ·Δs²/8)만큼 밖으로 나옴"""
    if cfg.align.is_straight:
        return 0.0
    st = cfg.station
    w = st.max_wall_t
    ss = cfg.sample_s(-w, st.length + w)
    ds = max((b - a for a, b in zip(ss, ss[1:])), default=0.0)
    k = max(abs(cfg.curvature_at(s)) for s in ss)
    return k * ds * ds / 8.0 + 1e-4


def _grade_tol(cfg) -> float:
    """종단구배 최대 (비율) — 수평 부재가 구배 진 본체 면에 닿을 때 길이당 높이차"""
    st = cfg.station
    return max(abs(cfg.grade_permil(s)) for s in cfg.sample_s(0.0, st.length)) / 1000.0


def _attached(cfg) -> list:
    """정거장에 붙은 본체 밖 구조물 [(이름표, 볼록 조각)]"""
    from annexes.annex_layout import box_faces
    from elevators.ext_ev_overlap import Convex, entrance_solids, ev_solids, passage_solids
    out = [(f"{'환승통로' if p.transfer else '출구통로'} {p.name}", passage_solids(p)) for p in cfg.passage_layouts()]
    out += [(f"출입구 {e.name}", entrance_solids(e)) for e in cfg.entrance_layouts()]
    out += [(f"환기구 {v.name}", [Convex("덕트", q.faces()) for q in v.pieces()]) for v in cfg.vent_layouts()]
    from roofexits.roofexit_layout import roof_exit_solids
    out += [(f"지붕 위 출입구 {x.name}", roof_exit_solids(x)) for x in cfg.roof_exit_layouts()]
    from rooftowers.tower_layout import tower_solids
    out += [(x.label, tower_solids(x)) for x in cfg.roof_tower_layouts()]
    out += [(f"외부 엘리베이터 {x.name}", ev_solids(x)) for x in cfg.ext_ev_layouts()]
    out += [(f"부속 박스 {a.name}", [Convex("박스", box_faces(a))]) for a in cfg.annex_layouts()]
    out += [(f"경사갱 {x.name}", entrance_solids(x)) for x in getattr(cfg, "incline_layouts", [])]
    return out


def _trimmed(cfg, floor: bool, roof: bool) -> list:
    """층별 외곽 상자 (station_solids 와 같음) — floor: 최하층 바닥 슬래브 빼기, roof: 최상층 천장 슬래브 빼기 (공유 슬래브 짝끼리 검사)"""
    from elevators.ext_ev_overlap import Convex
    st = cfg.station
    out = []
    for n in range(1, st.floors + 1):
        w = st.wall_t_at(n)
        z0 = (0.0 if floor else -st.floor_t) if n == 1 else st.floor_level(n)
        z1 = st.floor_level(n + 1) - (st.roof_t if roof and n == st.floors else 0.0)
        lim = st.width / 2.0 + w
        ss = cfg.sample_s(*st.s_outer(n))                 # 층별 길이: 그 층 외곽 s 범위
        for a, b in zip(ss, ss[1:]):
            ring = []
            for s in (a, b):
                fl = cfg.lv(s) - st.offset
                for t in (-lim, lim):
                    x, y = cfg.to_world(s, t)
                    ring += [(x, y, fl + z0), (x, y, fl + z1)]
            p = ring
            faces = [(p[0], p[2], p[6], p[4]), (p[1], p[3], p[7], p[5]), (p[0], p[1], p[3], p[2]), (p[4], p[5], p[7], p[6]),
                     (p[0], p[1], p[5], p[4]), (p[2], p[3], p[7], p[6])]
            out.append(Convex(st.level_name(n), faces))
    return out


def check_station_overlaps(cfg):
    """정거장끼리 입체 겹침 (외벽 면끼리 맞닿은 것은 허용, 공유 슬래브 짝은 위 바닥·아래 천장 슬래브끼리 겹침 허용)"""
    from elevators.ext_ev_overlap import TOL, _hit, station_solids
    sts = [(station_label(cfg), cfg)] + [(ls.name, ls.cfg) for ls in cfg.linked]
    bodies = [(n, c, station_solids(c), _tol(c)) for n, c in sts]
    shared = getattr(cfg, "_shared", set())
    cut = getattr(cfg, "_cut", set())                       # 관통 절단 짝 (뒤 정거장이 잘려 겹치지 않음 — config.station_cut)
    for i, (na, ca, ba, ta) in enumerate(bodies):
        for nb, cb, bb, tb in bodies[i + 1:]:
            x, y = ba, bb
            if (id(ca), id(cb)) in cut or (id(cb), id(ca)) in cut:
                continue
            if (id(ca), id(cb)) in shared:                   # ca 가 위 (바닥 슬래브가 cb 천장 안으로)
                x, y = _trimmed(ca, True, False), _trimmed(cb, False, True)
            elif (id(cb), id(ca)) in shared:
                x, y = _trimmed(ca, False, True), _trimmed(cb, True, False)
            hit = _hit(x, y, TOL + ta + tb)
            if hit:
                raise ValueError(f"정거장 {na} ({hit[0]}) 와(과) 정거장 {nb} ({hit[1]}) 의 본체가 겹칩니다 — 맞붙는 정거장은 외벽 면이 맞닿게 놓으세요")
    grade = {id(c): _grade_tol(c) for _, c in sts}
    targets = {(id(ca), p.name): p for _, ca in sts for p in ca.passage_layouts() if p.transfer}
    inclines = {(id(ca), x.name): x.target for _, ca in sts for x in getattr(ca, "incline_layouts", [])}
    for na, ca, ba, ta in bodies:
        for what, solids in _attached(ca):
            for nb, cb, bb, tb in bodies:
                if cb is ca:
                    continue
                if what.startswith("경사갱") and inclines.get((id(ca), what.split(" ", 1)[-1])) == nb:   # 경사갱 아래 끝 = 터널 라이닝 개구부
                    continue
                tol = TOL + tb
                lay = targets.get((id(ca), what.split(" ", 1)[-1])) if what.startswith("환승통로") else None
                if lay is not None and lay.transfer == nb:          # 환승통로 끝: 수평 통로가 상대 종단구배 벽(턱)에 닿는 높이차만큼 허용
                    tol += grade[id(cb)] * lay.spec.half_out
                hit = _hit(solids, bb, tol)
                if hit:
                    raise ValueError(f"정거장 {na} 의 {what} ({hit[0]}) 이(가) 정거장 {nb} 본체 ({hit[1]}) 와(과) 겹칩니다")
