"""부속 박스 개구부 둘레 마감 (사용자 지정: 벽 패널 연장 + 경계 부근 금속 띠).

본체 측벽 옆 박스: 개구부는 본체 벽 + 박스 벽 두께를 지나는 터널 — 박스 좌표 t 로
  본체 벽 안쪽 면 t_in = −W/2 − 박스 벽 − 본체 벽, 두 벽 경계(신축이음) t_b = −W/2 − 박스 벽, 박스 벽 안쪽 면 −W/2.
- 양옆·위(인방 밑): 그 쪽 실의 벽 마감재(두께 = 그 실 wall_t)를 구조 면에 붙여, 본체 쪽은 본체 실 벽 마감 표면부터 경계 띠까지,
  박스 쪽은 경계 띠부터 박스 실 벽 마감 표면까지 (실 벽 마감 개구부 가장자리의 이격 공간도 덮음)
- 바닥: 본체 벽 안쪽 면 ~ 박스 벽 안쪽 면, 그 쪽 실 마감 높이(채움 + 마감재)
- 경계 띠(METAL_BAND 폭): 두 벽 경계를 가운데로 양옆·위·바닥을 스테인리스 띠로 (패널 표면과 같은 면, 바닥은 박스 쪽 마감면)
조각 = 박스 설정의 RoomPiece (박스 좌표, 직선).
출구통로 끝 박스는 통로 마감을 박스 실 벽 마감 표면까지 늘림 (passage_finish) — 여기서는 만들지 않음.
"""
from dataclasses import dataclass, field

from bim_data.common_bim_data import CommonBIMData

METAL_BAND = 0.2                 # 경계 띠 폭
METAL_T = 0.03                   # 벽 마감이 면처리(두께 0)일 때 띠 두께
METAL = "스테인리스"
_EPS = 1e-6


@dataclass
class AnnexFinishData(CommonBIMData):
    """개구부 둘레 마감 부재 1개 (코드: WALL | FLOOR | FILL | BAND), pieces = RoomPiece (박스 좌표)"""
    code: str = "WALL"
    annex: str = ""
    pieces: list = field(default_factory=list)
    cfg: object = None                       # 조각의 좌표 설정 (본체 벽 속 = 본체 설정 — 본체 바닥 종단을 따름, 박스 벽 속 = 박스 설정)

    @property
    def volume(self) -> float:
        return sum(p.shape.volume for p in self.pieces)


def reveal_parts(cfg, a) -> list:
    """[(코드, 재질, [(s0, s1, t0, t1, z0, z1)], 쪽 'main' | 'box')] — 박스 좌표 (마감을 끄거나 통로 끝 박스면 []).
    'main' 은 본체 벽 두께 속 (본체 바닥 종단을 따르도록 reveal_elements 가 본체 좌표로 옮김)"""
    from config.widening import inner_at, outer_at
    from finishes.finish_clear import room_finish_at
    pl, sp, sub = a.place, a.spec, a.sub
    if pl.hole is None or not getattr(cfg.finish_settings, "enabled", False):
        return []
    hw, wb = sp.width / 2.0, sp.wall_t
    n, sd, s = pl.floor, pl.side, sp.s
    ws = outer_at(cfg, n, sd, s) - inner_at(cfg, n, sd, s)
    t_in, t_b, t_box = -hw - wb - ws, -hw - wb, -hw
    u0, u1, h = pl.open
    c = (u0 + u1) / 2.0
    f_st = room_finish_at(cfg, n, s, sd * (inner_at(cfg, n, sd, s) - 0.01))
    f_bx = room_finish_at(sub, 1, c, t_box + 0.01)
    face = lambda f: f.face if f is not None and f.wall_t > 0 else 0.0
    pt = lambda f: f.wall_t if f is not None and f.wall_t > 0 else 0.0
    b0, b1 = t_b - METAL_BAND / 2.0, t_b + METAL_BAND / 2.0
    out = []
    # 양옆·위 패널: (실 마감, t 구간)
    sides = [(f_st, t_in - face(f_st), b0, "main"), (f_bx, b1, t_box + face(f_bx), "box")]
    for f, ta, tb, where in sides:
        p = pt(f)
        ffl = f.ffl if f is not None else 0.0
        if p <= 0 or tb - ta <= _EPS:
            continue
        rects = [(u0, u0 + p, ta, tb, ffl, h - p), (u1 - p, u1, ta, tb, ffl, h - p), (u0, u1, ta, tb, h - p, h)]
        out.append(("WALL", f.wall_material, rects, where))
    # 바닥 (구조 바닥 ~ 마감면): 본체 쪽 / 박스 쪽
    for f, ta, tb, where in ((f_st, t_in, b0, "main"), (f_bx, b1, t_box, "box")):
        if f is None or f.ffl <= _EPS:
            continue
        mat0 = max(f.ffl - f.floor_t, 0.0)
        out.append(("FLOOR", f.floor_material, [(u0, u1, ta, tb, mat0, f.ffl)], where))
        if f.floor_fill == "mortar" and mat0 > _EPS:
            out.append(("FILL", "몰탈", [(u0, u1, ta, tb, 0.0, mat0)], where))
    # 경계 띠: 패널 표면과 같은 면 (두께 = 양쪽 패널 중 두꺼운 쪽, 없으면 METAL_T), 바닥은 박스 쪽 마감면까지
    bt = max(pt(f_st), pt(f_bx)) or METAL_T
    fz = f_bx.ffl if f_bx is not None else 0.0
    for ta, tb, where in ((b0, t_b, "main"), (t_b, b1, "box")):                # 경계 띠는 두 벽 속으로 반씩
        band = [(u0, u0 + bt, ta, tb, fz, h - bt), (u1 - bt, u1, ta, tb, fz, h - bt), (u0, u1, ta, tb, h - bt, h)]
        if fz > _EPS:
            band.append((u0, u1, ta, tb, 0.0, fz))
        out.append(("BAND", METAL, band, where))
    return out


def reveal_elements(cfg, a) -> list:
    """AnnexFinishData 목록 (조각 = 박스 설정의 선형 각기둥)"""
    from config.widening import outer_at
    from finishes.finish_engine import room_piece
    pl, sp, st = a.place, a.spec, cfg.station
    u0, u1, _ = pl.open
    c, t_b = (u0 + u1) / 2.0, -sp.width / 2.0 - sp.wall_t
    out = []

    def to_main(r):
        """박스 좌표 사각형 → 본체 좌표 (s = 개구부 중심 측점 ± (u − c), t = 쪽 × (바깥면 + (t − 경계)), z = 층 바닥 기준)"""
        if pl.hole is None:
            return r
        sd, s = pl.side, sp.s
        o = outer_at(cfg, pl.floor, sd, s)
        ss = sorted((s + sd * (r[0] - c), s + sd * (r[1] - c)))
        tt = sorted((sd * (o + r[2] - t_b), sd * (o + r[3] - t_b)))
        base = st.floor_level(pl.floor)
        return (*ss, *tt, base + r[4], base + r[5])
    for k, (code, mat, rects, where) in enumerate(reveal_parts(cfg, a), start=1):
        name = f"{a.name}_OPEN_FIN_{code}{k}"
        cf = cfg if where == "main" else a.sub
        pieces = [room_piece(cf, f"{name}_{j}", *(to_main(r) if where == "main" else r)) for j, r in enumerate(rects, start=1)
                  if r[1] - r[0] > _EPS and r[5] - r[4] > _EPS]
        out.append(AnnexFinishData(name=name, family_name="부속 박스 개구부 마감", type_name={"BAND": "경계 금속 띠"}.get(code, code),
                                   level=a.sub.station.level_name(1), material=mat, code=code, annex=a.name, pieces=pieces, cfg=cf))
    return out


def passage_tail(cfg, pl_name: str):
    """출구통로 끝에 박스가 붙으면 (박스 벽 두께, 박스 실 벽 마감 표면 거리, 그 마감재 두께, 걸레받이(없으면 마감재) 뒷면 거리), 아니면 None"""
    from finishes.finish_clear import room_finish_at
    from passages.passage_finish import _back_of
    for a in cfg.annex_layouts():
        if a.place.hole is None and a.place.host_name == pl_name:
            u0, u1, _ = a.place.open
            f = room_finish_at(a.sub, 1, (u0 + u1) / 2.0, -a.spec.width / 2.0 + 0.01)
            face = f.face if f is not None and f.wall_t > 0 else 0.0
            return a.spec.wall_t, face, (f.wall_t if f is not None else 0.0), _back_of(f)
    return None
