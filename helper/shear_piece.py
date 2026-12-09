"""연직 단면 볼록 다각형을 기운 선을 따라 민 조각 (경사갱 아치 라이닝).

좌표 (u, v, z): u = 진행 방향, v = 왼쪽 +, z = 절대 표고. 단면 poly = [(v, dz)] (반시계 볼록), 기준선 z(u) = z0 → z1 직선,
점 = (u, v, z(u) + dz). 단면이 연직 평면이라 이웃 조각(기준선 꺾임)과 경계 단면이 같아 틈·겹침 없이 이어짐 (연직 전단).
세계 좌표 = 출입구 좌표계 (ox, oy, ux, uy) — TaperPiece 와 같이 dataclasses.replace(ox=0, oy=0, ux=1, uy=0) 로 로컬 면.
체적 = 단면 넓이 × (u1 − u0) (전단은 체적을 바꾸지 않음).
꺾인 경사갱(경로 방식): k0 / k1 = 연귀 끝 (끝 u = u0 + k0·v / u1 + k1·v — 꺾임부는 수평 구간이라 높이는 그대로),
poly1 = 끝 단면 (비우면 poly — 바닥·벽 띠처럼 단면 높이가 u 따라 바뀌는 조각, 꼭짓점 수·순서는 poly 와 같고 옆면이 평면이어야 함).
조각마다 자기 좌표계(ox, oy, ux, uy)를 가지므로 다른 좌표계로 옮길 때는 세계 면(faces)을 변환할 것.
"""
from dataclasses import dataclass

from helper.box_piece import cut_faces_by_plane


def poly_area(poly) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, list(poly[1:]) + [poly[0]]))


def faces_volume(faces) -> float:
    """닫힌 면 집합 체적 (발산 정리, 첫 꼭짓점 기준)"""
    ox, oy, oz = faces[0][0]
    vol = 0.0
    for f in faces:
        p = [(x - ox, y - oy, z - oz) for x, y, z in f]
        for j in range(1, len(p) - 1):
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = p[0], p[j], p[j + 1]
            vol += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return vol / 6.0


@dataclass
class ShearPiece:
    ox: float
    oy: float
    ux: float
    uy: float
    u0: float
    u1: float
    z0: float
    z1: float
    poly: tuple
    k0: float = 0.0
    k1: float = 0.0
    poly1: tuple = None

    def _w(self, u: float, v: float) -> tuple[float, float]:
        return self.ox + u * self.ux - v * self.uy, self.oy + u * self.uy + v * self.ux

    def rings(self) -> list:
        out = []
        for u, k, z, poly in ((self.u0, self.k0, self.z0, self.poly), (self.u1, self.k1, self.z1, self.poly1 or self.poly)):
            out.append([(*self._w(u + k * v, v), z + dz) for v, dz in poly])
        return out

    def faces(self) -> list[tuple]:
        """닫힌 면 집합 (바깥 법선: 옆면 사각형 + 양 끝 부채꼴 삼각형)"""
        r0, r1 = self.rings()
        n = len(self.poly)
        out = [(r0[i], r0[(i + 1) % n], r1[(i + 1) % n], r1[i]) for i in range(n)]
        out += [(r1[0], r1[j], r1[j + 1]) for j in range(1, n - 1)]          # u1 끝 = +u 쪽: 반시계 그대로
        out += [(r0[0], r0[j + 1], r0[j]) for j in range(1, n - 1)]          # u0 끝: 뒤집음
        return out

    @property
    def area(self) -> float:
        return poly_area(self.poly)

    @property
    def volume(self) -> float:
        if self.poly1 is None:
            n = len(self.poly)
            vc = sum((x0 + x1) * (x0 * y1 - x1 * y0) for (x0, y0), (x1, y1) in zip(self.poly, list(self.poly[1:]) + [self.poly[0]])) / 6.0
            return self.area * (self.u1 - self.u0) + (self.k1 - self.k0) * vc if n else 0.0
        return faces_volume(self.faces())

    def cut_by_plane(self, px: float, py: float, nx: float, ny: float):
        return cut_faces_by_plane(self.faces(), px, py, nx, ny)
