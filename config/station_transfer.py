"""다중 정거장 3단계: 환승통로 — 떨어진 두 정거장을 잇는 통로 (사용자 지정: 새 탭 '환승통로', 끝은 시작과 같은 규칙, 경사 통로만).

정거장 A 의 transfers = [TransferSpec] 마다 (기준 정거장 validate 처음, apply_links 안에서):
- 상대 정거장 B = target (정거장 이름), 층 = target_floor
- 끝 꼭짓점(자동) = 마지막 입력 꼭짓점에서 B 선형에 내린 수선의 발을 그 쪽 B 외벽 바깥면(구조물 확폭 포함)까지 → 마지막 구간은 B 벽에 직각,
  바닥 = 그 자리 B 층 FL (end_z, 마지막 구간 수평 — 마지막 입력 꼭짓점 높이는 비우면 자동)
- A.transfer_passages 에 끝 꼭짓점을 더한 통로(PassageSpec 복사본, transfer = B 이름) → 출구통로와 같은 배치·구조·마감·출력, A 측벽 개구부
- B.induced_wall 에 측벽 개구부 (통로 내공 크기, 끝 접합부 end_joint 를 주면 그 크기 + 벽 보강 기둥·거더 — 종류 PASSAGE — 측벽 조각·IFC 오프닝·실 벽 마감 구멍이 출구통로 오프닝 길로)
- B 아래층 외벽이 더 두꺼우면 마지막 구간 바닥 슬래브를 턱 폭만큼 앞에서 끝냄 (end_ledge), B 위층 외벽이 더 바깥이면 오류
남은 것(4단계): B 쪽 접합부 마감(개구부 안 바닥·벽·천장 연장), 통로 안 계단·ESC
"""
import dataclasses
import math

from passages.passage_spec import WORLD, PathVertex


def transfer_names(specs: list) -> list:
    """환승통로 이름 (비우면 TR + 순번)"""
    return [(sp.name or "").strip() or f"TR{k}" for k, sp in enumerate(specs, start=1)]


def _point(A, v):
    """입력 꼭짓점의 세계 평면 좌표 (선형 상대 t 가 비어 있으면 None — 첫 꼭짓점만)"""
    if v.mode == WORLD:
        return v.x, v.y
    if v.y is None:
        return None
    return A.to_world(v.x, v.y)


def _face(B, n: int, side: int, s: float) -> float:
    from config.widening import outer_at, widened
    st = B.station
    return outer_at(B, n, side, s) if widened(B) else st.width / 2.0 + st.wall_t_at(n)


def resolve_transfers(stations: list, label):
    """정거장마다 transfer_passages 를 채우고 상대 정거장 induced_wall 에 개구부를 더함"""
    from passages.passage_arch import check_arch
    from passages.passage_check import check_joint, wall_height
    from passages.passage_layout import lower_ledge, upper_wider
    from shafts.shaft_layout import is_shaft
    by_name = {label(c): c for c in stations}
    for A in stations:
        A.transfer_passages = []
        A._transfers_ok = True
        A._transfer_ends = {}                               # 상대 쪽 측벽 개구부 이름 → (이 정거장 설정, 환승통로 이름) — 실 벽 마감 구멍 크기
    for A in stations:
        specs = list(getattr(A, "transfers", []))
        for name, sp in zip(transfer_names(specs), specs):
            what = f"정거장 {label(A)} 의 환승통로 {name}"
            tgt = (sp.target or "").strip()
            B = by_name.get(tgt)
            if B is None:
                raise ValueError(f"{what}: 상대 정거장 '{tgt}' 이(가) 없습니다" if tgt else f"{what}: 상대 정거장을 고르세요")
            if B is A:
                raise ValueError(f"{what}: 상대 정거장이 자기 자신입니다")
            if is_shaft(B):
                raise ValueError(f"{what}: 상대 정거장 {tgt} 은(는) 원형 수직구입니다 — 수직구 정거장 쪽에 환승통로를 넣으세요")
            bst = B.station
            k = sp.target_floor
            if not isinstance(k, int) or not 1 <= k <= bst.floors:
                raise ValueError(f"{what}: 상대 층 {k} 이(가) 정거장 {tgt} 층수(1 ~ {bst.floors}) 밖입니다")
            if len(sp.path) < 2:
                raise ValueError(f"{what}: 꼭짓점이 2개 이상이어야 합니다 (끝 꼭짓점은 상대 측벽에 자동)")
            dz = sp.end_dz
            if not (isinstance(dz, (int, float)) and math.isfinite(dz) and dz >= 0):
                raise ValueError(f"{what}: 끝 바닥 높이(상대 층 FL 위)는 0 이상이어야 합니다 ({dz})")
            p = _point(A, sp.path[-1])
            if p is None:
                raise ValueError(f"{what}: 마지막 꼭짓점 t 를 입력하세요")
            try:
                sb, tb = B.to_station(*p)
            except ValueError:
                raise ValueError(f"{what}: 마지막 꼭짓점에서 정거장 {tgt} 선형에 내린 수선의 발이 없습니다") from None
            if abs(tb) < 1e-9:
                raise ValueError(f"{what}: 마지막 꼭짓점이 정거장 {tgt} 선형 중심 위입니다")
            side = 1 if tb > 0 else -1
            face = _face(B, k, side, sb)
            if abs(tb) <= face + 1e-3:
                raise ValueError(f"{what}: 마지막 꼭짓점이 정거장 {tgt} 외벽 바깥면(|t| = {face:.3f}) 안쪽입니다 (|t| = {abs(tb):.3f})")
            check_arch(sp, what)
            check_joint(sp, sp.end_joint, f"{what} 끝 접합부(정거장 {tgt} {bst.level_name(k)})", bst.clear_height(k), wall_height(bst, k), dz)
            a, h = sp.joint_open(sp.end_joint)
            c = a + sp.end_joint.col_w                      # 벽 보강 기둥 바깥까지
            if sb - c < -1e-6 or sb + c > bst.length + 1e-6:
                raise ValueError(f"{what}: 정거장 {tgt} 측벽 개구부 s {sb - c:.3f} ~ {sb + c:.3f} 이(가) 내공 길이(0 ~ {bst.length:g}m) 밖입니다")
            if upper_wider(B, k, side, sb) and bst.floor_level(k) + dz + sp.clear_height + sp.roof_t > bst.floor_level(k + 1) + 1e-6:
                raise ValueError(f"{what}: 정거장 {tgt} 위층 외벽이 더 바깥이라 통로 천장 슬래브와 겹칩니다")
            ex, ey = B.to_world(sb, side * face)
            ez = B.lv(sb) - bst.offset + bst.floor_level(k) + dz
            seg = math.hypot(ex - p[0], ey - p[1])
            ledge = lower_ledge(bst, k, B, side, sb) if dz < sp.under - 1e-9 else 0.0      # 통로 바닥이 아래층 벽 턱(= FL)보다 높으면 턱에 안 닿음
            if seg <= ledge + 1e-3:
                raise ValueError(f"{what}: 마지막 구간({seg:.3f}m)이 정거장 {tgt} 아래층 외벽 턱({ledge:g}m)에 비해 너무 짧습니다")
            path = list(sp.path) + [PathVertex(WORLD, ex, ey, ez)]
            tp = dataclasses.replace(sp, name=name, path=path, transfer=tgt, end_z=ez, end_ledge=ledge, parent="", close_end=False)
            tp._target = B                                  # 상대 정거장 설정 (끝 접합부 마감 — passage_finish.transfer_tail)
            A.transfer_passages.append(tp)
            if is_shaft(A):
                from passages.passage_layout import shaft_start
                A.shaft_cuts.append(shaft_start(A, tp, name, what)[1])
            fl = bst.floor_level(k) + dz
            op = f"{label(A)}_{name}"
            B.induced_wall.append((op, k, side, sb - a, sb + a, fl, fl + h, "PASSAGE"))
            B._transfer_ends[op] = (A, name)
