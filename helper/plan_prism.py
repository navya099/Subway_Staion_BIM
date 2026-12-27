"""평면 볼록 다각형(세계 좌표)에 꼭짓점마다 하면·상면 표고를 준 각기둥 조각 (정거장 종단을 따르는 바닥 + 수평 윗면 등).

상·하면은 첫 꼭짓점 부채꼴 삼각형으로 나누므로 (꼭짓점 높이가 한 평면이 아니어도) 면이 모두 평면이고 체적 = 삼각기둥 합으로 정확함.
"""
from dataclasses import dataclass

from helper.box_piece import cut_faces_by_plane


@dataclass
class PlanPrism:
    bottom: list                     # [(x, y, z)] 위에서 볼 때 반시계
    top: list                        # 같은 순서

    def faces(self) -> list:
        b, t = self.bottom, self.top
        n = len(b)
        out = [(b[0], b[i + 1], b[i]) for i in range(1, n - 1)] + [(t[0], t[i], t[i + 1]) for i in range(1, n - 1)]
        for i in range(n):                                 # 옆면 (높이 0 인 모서리는 겹친 점을 지움)
            q = []
            for p in (b[i], b[(i + 1) % n], t[(i + 1) % n], t[i]):
                if not any(abs(p[2] - r[2]) < 1e-9 and p[:2] == r[:2] for r in q):
                    q.append(p)
            if len(q) >= 3:
                out.append(tuple(q))
        return out

    def rings(self) -> list:
        return [list(self.bottom), list(self.top)]

    @property
    def volume(self) -> float:
        b, t = self.bottom, self.top
        h = [q[2] - p[2] for p, q in zip(b, t)]
        x0, y0 = b[0][:2]
        v = 0.0
        for i in range(1, len(b) - 1):
            a = ((b[i][0] - x0) * (b[i + 1][1] - y0) - (b[i][1] - y0) * (b[i + 1][0] - x0)) / 2.0
            v += a * (h[0] + h[i] + h[i + 1]) / 3.0
        return v

    @property
    def z_range(self) -> tuple:
        zs = [p[2] for p in self.bottom + self.top]
        return min(zs), max(zs)

    def cut_by_plane(self, px, py, nx, ny):
        return cut_faces_by_plane(self.faces(), px, py, nx, ny)


def make_prism(plan, zb, zt):
    """plan = [(x, y)], zb·zt = 꼭짓점마다 표고. 겹친 꼭짓점을 지우고 반시계로 맞춤 (넓이가 없으면 None)"""
    pts = []
    for (x, y), a, b in zip(plan, zb, zt):
        if not pts or abs(x - pts[-1][0]) + abs(y - pts[-1][1]) > 1e-7:
            pts.append((x, y, a, b))
    while len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) + abs(pts[0][1] - pts[-1][1]) <= 1e-7:
        pts.pop()
    if len(pts) < 3:
        return None
    x0, y0 = pts[0][:2]
    area = sum((p[0] - x0) * (q[1] - y0) - (p[1] - y0) * (q[0] - x0) for p, q in zip(pts, pts[1:] + pts[:1])) / 2.0
    if abs(area) < 1e-9:
        return None
    if area < 0:
        pts.reverse()
    return PlanPrism([(x, y, a) for x, y, a, _ in pts], [(x, y, b) for x, y, _, b in pts])
