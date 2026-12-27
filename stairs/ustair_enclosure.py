"""U자 계단(특별피난계단) 계단실 벽·부속실 = 층마다 자동 실 (사용자 지정 — 직선 계단 옆 벽체처럼 실 기능을 그대로 씀).

UStairSpec.enclose 이면 시작 층 ~ 끝 층의 층 n 마다:
- 계단실 '{이름}_{층}_계단실' (용도 STAIRWELL_USE): 평면 = 첫 챌판 앞 층 계단참(front) + 그 층을 지나는 계단실 오프닝
  (아래층 배치(n−1)·이 층 배치(n) 중 먼 계단참 끝) × 계단실 폭. 칸막이벽 중심선 = 계단실 변 + 벽 마감 표면 거리 + 반두께
  → 벽 마감 표면이 계단실 오프닝 변에 맞닿음 (벽이 오프닝 위에 서지 않음). 본체 벽 마감 표면에 가까운 변은 본체 벽.
- 부속실 '{이름}_{층}_부속실' (용도 VESTIBULE_USE, vestibule_len > 0): 계단실 앞 벽 앞 vestibule_len (+ 벽 두께) × 같은 폭
- 방화문: 계단실 앞 벽 가운데(부속실 → 계단실), 부속실 앞 벽 가운데(복도 → 부속실), 피난 방향(계단 쪽, 실 안쪽)으로 열림
StationProjectConfig.validate 가 U자 계단 배치 직후 다시 만든다 (RoomSpec.auto = 'UST:이름'). 입력 실과 겹치면 실 검사가 오류.
"""
from rooms.room_spec import DoorSpec, RoomSpec
from stairs.ustair_spec import STAIRWELL_USE, VESTIBULE_USE

_EPS = 1e-6


def ustair_rooms(cfg, ulays: list) -> list:
    from config.widening import inner_min
    from finishes.finish_clear import wall_surface
    st = cfg.station

    def face_of(use, fs):
        if not fs.enabled:
            return 0.0
        ft = fs.for_room(use)
        return ft.pface if ft.wall_t > _EPS else 0.0
    out = []
    groups = {}
    for lay in ulays:
        groups.setdefault(lay.group, []).append(lay)
    for group, lays in groups.items():
        sp = lays[0].spec
        if not sp.enclose:
            continue
        d, s0 = sp.direction, sp.s_start
        by_floor = {x.lower_floor: x for x in lays}
        for n in range(sp.lower_floor, min(sp.upper_floor, st.floors if sp.surface is not None else sp.upper_floor) + 1):   # 지상 출구는 둘레 벽(rooftowers)이 맡음
            own = cfg.above.cfg if n > st.floors else cfg                    # 수직구 위 정거장 바닥층은 그 정거장의 벽 두께·마감표
            tw = own.room_settings.partition_t
            h, face = tw / 2.0, face_of(STAIRWELL_USE, own.finish_settings)
            here = [by_floor[k] for k in (n - 1, n) if k in by_floor]
            far = max(abs(x.s_range[1] - x.s_range[0]) for x in here)       # 첫 챌판 ~ 계단참 끝 (층마다 단수가 다름)
            front_c = s0 - d * (sp.front + face + h)                         # 계단실 앞 벽 중심선
            back_c = s0 + d * (far + face + h)
            S0, S1 = sorted((front_c, back_c))
            lo_face, hi_face = -inner_min(cfg, n, -1, S0, S1), inner_min(cfg, n, +1, S0, S1)
            lo_surf, hi_surf = -wall_surface(cfg, n, -1, S0, S1), wall_surface(cfg, n, +1, S0, S1)
            c0, c1 = sp.t_lo - face - h, sp.t_hi + face + h
            t0 = c0 if c0 - h > lo_surf + _EPS else lo_face                  # 칸막이벽이 설 자리가 없으면 본체 벽
            t1 = c1 if c1 + h < hi_surf - _EPS else hi_face
            lvl = st.level_name(n)
            side = "-s" if d > 0 else "+s"                                   # 앞(첫 챌판 쪽) 변
            tc = sp.t_center
            out.append(RoomSpec(floor=n, use=STAIRWELL_USE, s0=S0, s1=S1, t0=t0, t1=t1, name=f"{group}_{lvl}_계단실",
                                doors=[DoorSpec(side=side, center=tc, width=sp.door_w, height=sp.door_h, kind="방화문",
                                                swing="in", name=f"{group}_{lvl}_D1")],
                                auto=f"UST:{group}"))
            if sp.vestibule_len > _EPS:
                v0, v1 = sorted((front_c, front_c - d * (sp.vestibule_len + tw)))
                out.append(RoomSpec(floor=n, use=VESTIBULE_USE, s0=v0, s1=v1, t0=t0, t1=t1, name=f"{group}_{lvl}_부속실",
                                    doors=[DoorSpec(side=side, center=tc, width=sp.door_w, height=sp.door_h, kind="방화문",
                                                    swing="in", name=f"{group}_{lvl}_D2")],
                                    auto=f"UST:{group}"))
    return out
