from config.layout_cache import cached_layout
import math

from helper.box_piece import footprints_overlap
from passages.passage_arch import check_arch, is_arch
from passages.passage_layout import cut_branch_opening, layout_passage
from passages.passage_spec import MODES, STATION, JointSpec, PassageSpec, PathVertex, resolve_passage_names

_EPS = 1e-6


def check_joint(spec, joint, what: str, clear: float, wall_h: float, dz: float = 0.0):
    """접합부 (JointSpec) 검사. clear = 그 층 내공 높이, wall_h = 그 층 측벽 높이 (FL 위), dz = 개구부 하단의 FL 위 높이"""
    if not isinstance(joint, JointSpec):
        raise ValueError(f"{what}: 형식이 올바르지 않습니다 ({joint!r})")
    for label, v in (("개구부 폭", joint.open_w), ("개구부 높이", joint.open_h)):
        if v is not None and not v > 0:
            raise ValueError(f"{what}: {label}은(는) 0보다 커야 합니다 ({v})")
    for label, v in (("통로 보강 틀 길이", joint.frame_d), ("벽 보강 기둥 폭", joint.col_w), ("벽 보강 거더 높이", joint.girder_h),
                     ("벽 보강 아래 거더 높이", joint.girder_b)):
        if not (math.isfinite(v) and v >= 0):
            raise ValueError(f"{what}: {label}은(는) 0 이상이어야 합니다 ({v})")
    w, h = spec.joint_open(joint)
    if w > spec.half_in + _EPS:
        raise ValueError(f"{what}: 개구부 폭({2 * w:g}m)이 통로 내공 폭({spec.inner_width:g}m)보다 큽니다")
    if h > spec.clear_height + _EPS:
        raise ValueError(f"{what}: 개구부 높이({h:g}m)가 통로 내공 높이(바닥 채움 위 {spec.clear_height:g}m)보다 큽니다")
    if dz + h > clear + _EPS:
        low = f" + 하단 높이 {dz:g}m" if dz else ""
        raise ValueError(f"{what}: 내공 높이({h:g}m{low})가 그 층 내공 높이({clear:g}m)보다 큽니다 — 측벽 오프닝이 위 슬래브에 닿음 "
                         "(접합부 개구부 높이를 따로 입력할 수 있습니다)")
    if joint.girder_h > 0 and dz + h + joint.girder_h > wall_h + _EPS:
        raise ValueError(f"{what}: 개구부({h:g}m) + 벽 보강 거더({joint.girder_h:g}m)가 측벽 높이({wall_h:g}m)보다 높습니다")
    if joint.girder_b > dz + _EPS:
        raise ValueError(f"{what}: 벽 보강 아래 거더({joint.girder_b:g}m)가 개구부 하단의 FL 위 높이({dz:g}m)보다 큽니다")


def wall_height(station, k: int) -> float:
    """층 k 측벽 높이 (FL ~ 위층 FL, 최상층은 천장 슬래브 하면)"""
    return (station.floor_level(k + 1) if k < station.floors else station.height - station.roof_t) - station.floor_level(k)


def check_passage_spec(station, spec, name: str, floor=None):
    """입력 제원 자체의 검사 (층·경로 형식·치수·헌치, 내공 높이, 위·아래층 외벽과의 간섭).
    floor: 분기 통로면 부모 통로의 층 (spec.floor 대신)"""
    if not isinstance(spec, PassageSpec):
        raise ValueError(f"출구통로 {name}: 제원 형식이 올바르지 않습니다 ({spec!r})")
    floors = station.floors
    k = spec.floor if floor is None else floor
    branch = floor is not None
    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= floors:
        raise ValueError(f"출구통로 {name}: 층 번호 {k!r} 이(가) 범위(1 ~ {floors})를 벗어납니다")
    if not isinstance(spec.path, (list, tuple)) or len(spec.path) < 2:
        raise ValueError(f"출구통로 {name}: 경로 꼭짓점은 2개 이상이어야 합니다")
    for i, v in enumerate(spec.path, start=1):
        if not isinstance(v, PathVertex) or v.mode not in MODES:
            raise ValueError(f"출구통로 {name}: 꼭짓점 {i} 의 형식이 올바르지 않습니다 ({v!r})")
        auto_t = v.y is None and i == 1 and v.mode == STATION         # 첫 꼭짓점 t 비움 = 외벽 바깥면(분기면 부모)에 붙임
        if (not math.isfinite(v.x) or (not auto_t and (v.y is None or not math.isfinite(v.y)))
                or (v.z is not None and not math.isfinite(v.z))):
            raise ValueError(f"출구통로 {name}: 꼭짓점 {i} 의 좌표가 숫자가 아닙니다"
                             + (" (t 를 비울 수 있는 것은 선형 상대 좌표의 첫 꼭짓점뿐)" if v.y is None else ""))
    for label, val in (("내공 폭", spec.inner_width), ("내공 높이", spec.inner_height), ("벽 두께", spec.wall_t),
                       ("바닥 슬래브 두께", spec.floor_t), ("천장 슬래브 두께", spec.roof_t)):
        if not val > 0:
            raise ValueError(f"출구통로 {name}: {label}은(는) 0보다 커야 합니다 ({val})")
    for label, val in (("상부 헌치 폭", spec.top_haunch_w), ("상부 헌치 높이", spec.top_haunch_h),
                       ("하부 헌치 폭", spec.bottom_haunch_w), ("하부 헌치 높이", spec.bottom_haunch_h),
                       ("바닥 채움 두께", spec.fill_t), ("버림 콘크리트 두께", spec.lean_t), ("버림 콘크리트 내민 폭", spec.lean_ext)):
        if not val >= 0:
            raise ValueError(f"출구통로 {name}: {label}은(는) 0 이상이어야 합니다 ({val})")
    for label, w, h in (("상부", spec.top_haunch_w, spec.top_haunch_h), ("하부", spec.bottom_haunch_w, spec.bottom_haunch_h)):
        if (w > 0) != (h > 0):
            raise ValueError(f"출구통로 {name}: {label} 헌치는 폭과 높이를 모두 0 이거나 모두 0보다 크게 입력하세요")
        if w >= spec.half_in - _EPS:
            raise ValueError(f"출구통로 {name}: {label} 헌치 폭({w:g}m)이 내공 폭의 절반 이상입니다")
    if spec.top_haunch_h + spec.bottom_haunch_h + spec.fill_t >= spec.inner_height - _EPS:
        raise ValueError(f"출구통로 {name}: 상·하부 헌치 높이의 합이 내공 높이 이상입니다" + (" (바닥 채움 포함)" if spec.fill_t > 0 else ""))
    if spec.fill_t > 0 and spec.bottom_haunch_h > 0:
        raise ValueError(f"출구통로 {name}: 바닥 채움과 하부 헌치는 함께 쓸 수 없습니다")
    if (spec.fill_t > 0 or spec.lean_t > 0) and spec.stairs:
        raise ValueError(f"출구통로 {name}: 계단 구간이 있는 통로에는 아직 바닥 채움·버림 콘크리트를 쓸 수 없습니다")
    check_arch(spec, f"출구통로 {name}")
    if not (math.isfinite(spec.start_dz) and spec.start_dz >= 0):
        raise ValueError(f"출구통로 {name}: 시작 높이는 0 이상이어야 합니다 ({spec.start_dz})")
    if spec.start_dz > 0 and (branch or getattr(station, "section", "box") == "shaft"):
        raise ValueError(f"출구통로 {name}: 분기 통로와 수직구에서 시작하는 통로에는 시작 높이를 쓸 수 없습니다")
    if spec.entry_stair is not None:
        from stairs.entry_stair import check_entry_spec
        check_entry_spec(spec, name, branch)
    clear = station.clear_height(k)
    if branch:                         # 분기 통로는 본체 측벽에 붙지 않음 (층 내공·외벽 간섭은 부모가 검사)
        if spec.clear_height > clear + _EPS:
            raise ValueError(f"출구통로 {name}: 내공 높이({spec.inner_height:g}m)가 {station.level_name(k)} 내공 높이({clear:g}m)보다 큽니다")
        if spec.start_joint != JointSpec():
            raise ValueError(f"출구통로 {name}: 분기 통로에는 시작 접합부(개구부 크기·보강)를 쓸 수 없습니다")
        return
    kind = "환승통로" if getattr(spec, "transfer", "") else "출구통로"
    check_joint(spec, spec.start_joint, f"{kind} {name} 시작 접합부({station.level_name(k)})", clear, wall_height(station, k),
                spec.start_dz)
    if getattr(station, "section", "box") == "shaft":        # 원형 수직구: 시작 = 라이닝 (passage_layout.shaft_start 가 검사)
        if spec.start_joint != JointSpec():
            raise ValueError(f"{kind} {name}: 수직구에서 시작하는 통로에는 시작 접합부(개구부 크기·보강)를 쓸 수 없습니다")
        return
    wt = station.wall_t_at(k)          # 아래층 외벽이 더 두꺼우면 그 턱 위의 바닥 슬래브를 뺀다 (passage_layout.lower_ledge)
    top = station.floor_level(k) + spec.start_dz + spec.clear_height + spec.roof_t
    if k < floors and top > station.floor_level(k + 1) + _EPS and station.wall_t_at(k + 1) > wt + _EPS:
        raise ValueError(f"출구통로 {name}: 위층({station.level_name(k + 1)}) 외벽이 더 두꺼워 통로 천장 슬래브와 겹칩니다")


def _vertical_overlap(p, q) -> bool:
    (a0, a1), (b0, b1) = p.z_range, q.z_range
    return min(a1, b1) - max(a0, b0) > 1e-6


def _pieces_overlap(p, q) -> bool:
    return _vertical_overlap(p, q) and footprints_overlap(p.footprint(), q.footprint())


def _branch_order(names: list, specs: list) -> list:
    """부모가 먼저 오도록 통로 순번 정렬 (부모 없음·자기 자신·순환 참조는 오류)"""
    idx = {n: i for i, n in enumerate(names)}
    order, state = [], {}

    def visit(i, trail):
        if state.get(i) == 2:
            return
        if state.get(i) == 1:
            raise ValueError("출구통로 분기가 순환합니다 (" + " → ".join(names[j] for j in trail + [i]) + ")")
        state[i] = 1
        parent = (getattr(specs[i], "parent", "") or "").strip()
        if parent:
            if parent == names[i]:
                raise ValueError(f"출구통로 {names[i]}: 자기 자신에서 분기할 수 없습니다")
            if parent not in idx:
                raise ValueError(f"출구통로 {names[i]}: 분기할 통로 '{parent}' 이(가) 없습니다")
            visit(idx[parent], trail + [i])
        state[i] = 2
        order.append(i)
    for i in range(len(names)):
        visit(i, [])
    return order


@cached_layout("passages")
def layout_passages(cfg) -> list:
    """통로마다 PassageLayout (이름 확정 + 입력 검사 + 배치 계산 + 측벽 오프닝 범위 + 경로 자기 겹침).
    분기 통로는 부모 다음에 배치하고 부모 측벽에 개구부를 뚫는다. 결과는 입력 순서"""
    st = cfg.station
    specs = list(cfg.passages) + list(getattr(cfg, "transfer_passages", []))    # 환승통로 = 끝이 상대 정거장에 닿는 통로 (config.station_transfer)
    names = resolve_passage_names(cfg.passages) + [sp.name for sp in specs[len(cfg.passages):]]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"출구통로·환승통로 이름이 중복됩니다: {', '.join(dup)}")
    with_entrance = {(getattr(e, "passage", "") or "").strip() for e in getattr(cfg, "entrances", [])}
    for name, spec in zip(names, specs):
        if getattr(spec, "transfer", "") and name in with_entrance:
            raise ValueError(f"환승통로 {name}: 출입구를 붙일 수 없습니다")
        if getattr(spec, "close_end", False) and name in with_entrance:
            raise ValueError(f"출구통로 {name}: 출입구가 붙은 통로는 끝을 막을 수 없습니다 (끝 폐합을 끄세요)")
    ends = {(a.host_name or "").strip() for a in getattr(cfg, "annexes", []) if getattr(a, "host", "") == "passage"}
    for name, spec in zip(names, specs):
        if is_arch(spec) and (name in with_entrance or name in ends or ("" in ends and len(names) == 1)):
            raise ValueError(f"출구통로 {name}: 아치 단면 통로 끝에는 아직 출입구·부속 박스를 붙일 수 없습니다")
    done: dict = {}
    for i in _branch_order(names, specs):
        name, spec = names[i], specs[i]
        parent_name = (getattr(spec, "parent", "") or "").strip()
        parent = done[parent_name] if parent_name else None
        check_passage_spec(st, spec, name, floor=parent.floor if parent is not None else None)
        lay = layout_passage(cfg, spec, name, parent)
        if parent is not None:
            if spec.clear_height > parent.spec.clear_height + _EPS:
                raise ValueError(f"출구통로 {name}: 내공 높이({spec.clear_height:g}m)가 분기하는 부모 통로 {parent.name} "
                                 f"내공 높이({parent.spec.clear_height:g}m)보다 큽니다")
            if is_arch(spec) or is_arch(parent.spec):
                raise ValueError(f"출구통로 {name}: 아치 단면 통로는 분기할 수 없습니다 (박스 단면끼리만)")
            cut_branch_opening(parent, lay)
        elif lay.wall_opening:
            _, fl, _, s0, s1, _, _ = lay.wall_opening
            s0, s1 = s0 - spec.start_joint.col_w, s1 + spec.start_joint.col_w      # 벽 보강 기둥 포함
            c0, c1 = st.s_clear(fl) if isinstance(fl, int) and 1 <= fl <= st.floors else (0.0, st.length)   # 층별 길이
            if s0 < c0 - _EPS or s1 > c1 + _EPS:
                raise ValueError(f"출구통로 {name}: 측벽 오프닝 s {s0:.3f} ~ {s1:.3f} 이(가) 내공 길이({c0:g} ~ {c1:g}m)를 벗어납니다")
        done[name] = lay
    from elevators.ext_ev import passage_front
    from passages.passage_layout import cut_wall_opening, ext_ev_hosts, host_position
    for xn, xs, pn in ext_ev_hosts(cfg):                      # 출구통로 옆 박스형 외부 엘리베이터: 통로 측벽에 문 개구부
        what = f"외부 엘리베이터 {xn}"
        if pn not in done:
            raise ValueError(f"{what}: 출구통로 '{pn}' 이(가) 없습니다" if pn else f"{what}: 기준이 될 출구통로 이름을 입력하세요")
        if is_arch(done[pn].spec):
            raise ValueError(f"{what}: 아치 단면 통로 옆에는 아직 붙일 수 없습니다")
        seg_i, a, _ = host_position(done[pn], xs.along, what)
        fs, ffl, _ = passage_front(cfg, done[pn].spec, xs, what)          # 지하 정면 개구부 (바닥 마감 포함)
        half, h = fs.low_front()
        cut_wall_opening(done[pn], seg_i, xs.host_side, a - half, a + half, ffl + h, what)
    out = [done[n] for n in names]
    for lay in out:
        name = lay.name
        pieces = lay.pieces()
        for i, p in enumerate(pieces):                     # 이웃하지 않은 구간끼리 겹치면 경로가 스스로 교차
            for q in pieces[i + 1:]:
                if abs(p.local["seg"] - q.local["seg"]) > 1 and _pieces_overlap(p, q):
                    raise ValueError(f"출구통로 {name}: 경로가 스스로 겹칩니다 (구간 {p.local['seg'] + 1} 와 {q.local['seg'] + 1})")
    return out


def check_passage_layouts(cfg, layouts: list):
    """통로끼리 겹치지 않을 것 (평면이 겹치고 높이 범위도 겹치는 조각이 있으면 오류). 분기 통로와 부모는 접합면에서
    맞닿을 뿐이라 같은 검사로 충분 (분기 통로가 부모 위로 되돌아가면 겹침)"""
    for i, a in enumerate(layouts):
        for b in layouts[i + 1:]:
            for p in a.pieces():
                for q in b.pieces():
                    if _pieces_overlap(p, q):
                        raise ValueError(f"출구통로 {a.name} 와 {b.name} 이(가) 서로 겹칩니다")
