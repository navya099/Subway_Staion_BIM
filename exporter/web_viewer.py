"""3D 웹 뷰어 (three.js, HTML 한 파일).

기하는 3D DXF 와 같은 3DFACE(StationCADEngine.build_3d_faces — DXF 문서 없이 면만), 다른 면에 붙어 완전히 가려진 면만 뺌
(exporter.mesh_reduce). 미리보기·3D DXF·DAE 와 같은 단일 원천.
three.js(assets/web/three.min.js, MIT)와 모델 자료를 HTML 한 파일에 넣어 인터넷 없이 브라우저로 연다.

자료 (모두 정수 원점 기준 상대 좌표):
- 묶음(레이어 × 보기 재질)마다 꼭짓점 위치(float32 ×3), 정거장 로컬 s·FL 기준 높이 h(float32 ×2, 잘라 보기),
  삼각형 꼭짓점 번호(uint32 ×3), 삼각형 → 부재 번호(uint32) — 한 바이트 열로 이어 gzip + base64
  (브라우저 DecompressionStream 으로 풂)
- 부재 표: 이름·레이어·층·재질·종류 (클릭 정보)
- 텍스처: DAE 와 같은 재질·텍스처 좌표(dae_exporter.texture_axes / frame_uv) — 텍스처 이미지(assets/image/tile)가 있는 재질은
  꼭짓점 uv(float32 ×2), 이미지는 긴 변 IMAGE_MAX px 로 줄여 data URL(JPEG, 투명 PNG 는 PNG). 사인은 그린 이미지를 면에 한 장
- 엘리베이터: 움직이는 부재는 태그(exporter.ev_anim)별 묶음, evs = 정지층·문짝 이동·호출 버튼, 층 표시기 이미지
- 에스컬레이터: 스텝은 태그(exporter.esc_anim)별 묶음, escs = 스텝 코 선 표본·스텝 깊이·운행 방향
- 표시 묶음(미리보기와 같은 LAYER_GROUPS), 층(이름, 천장 하면 h, FL h), 선형 중심 표본(1m: s, x, y, FL 표고 — 걷기 높이)
"""
import base64
import dataclasses
import gzip
import io
import json
from pathlib import Path

import numpy as np

from exporter import door_anim, esc_anim, ev_anim
from exporter.dae_exporter import element_materials, frame_uv, stair_face_frames, texture_axes, tread_uv
from exporter.mesh_reduce import hidden_faces
from exporter.render_material import TEXTURE_DIR, RenderMaterial, find_image, finish_material, layer_material
from preview.preview_render import LAYER_GROUPS, station_of
from rooms.room_layout import ceiling_rel

THREE_JS = Path(__file__).resolve().parent.parent / "assets" / "web" / "three.min.js"
WALK_JS = Path(__file__).with_name("web_walk.js")          # 걷기 충돌 (화면 비의존)
TEMPLATE = Path(__file__).resolve().parent / "web_viewer_template.html"
SKIP_LAYERS = {"FIN_FRAME"}
IMAGE_MAX = 1024                     # 텍스처 이미지 긴 변 (px) — HTML 크기를 줄임


def image_data_url(img, max_px: int = IMAGE_MAX) -> str:
    """이미지 (경로 또는 PIL Image) → data URL. 긴 변 max_px 로 줄이고, 투명도가 있으면 PNG, 아니면 JPEG"""
    from PIL import Image
    im = Image.open(img) if not hasattr(img, "save") else img
    im.load()
    alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA" if alpha else "RGB")
    if max(im.size) > max_px:
        im.thumbnail((max_px, max_px), Image.LANCZOS)
    bio = io.BytesIO()
    if alpha:
        im.save(bio, "PNG", optimize=True)
        mime = "image/png"
    else:
        im.save(bio, "JPEG", quality=85)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(bio.getvalue()).decode("ascii")          # 천장틀: 면이 매우 많고 천장판에 가림 (frames=True 로 포함)


@dataclasses.dataclass
class WebResult:
    path: str
    origin: tuple
    triangles: int = 0
    elements: int = 0
    size: int = 0                     # HTML 바이트 수


def _element_index(engine) -> dict:
    """3DFACE 핸들 → (이름, 층, 재질, 종류) — 서브 엔진의 BIM 객체(source_element 를 가진 것)를 모두 훑음"""
    out, seen = {}, set()

    def visit(obj, depth):
        if depth > 6 or id(obj) in seen or obj is None or isinstance(obj, (str, int, float, bool, bytes)):
            return
        seen.add(id(obj))
        src = getattr(obj, "source_element", None)
        if isinstance(src, list) and src and hasattr(src[0], "dxf"):
            info = (str(getattr(obj, "name", "") or ""), str(getattr(obj, "level", "") or ""),
                    str(getattr(obj, "material", "") or ""), str(getattr(obj, "type_name", "") or ""))
            for ent in src:
                out.setdefault(ent.dxf.handle, info)
        if isinstance(obj, (list, tuple)):
            for x in obj:
                visit(x, depth + 1)
        elif isinstance(obj, dict):
            for x in obj.values():
                visit(x, depth + 1)
        elif dataclasses.is_dataclass(obj) or hasattr(obj, "__dict__"):
            for k, v in vars(obj).items():
                if k in ("cfg", "config", "sp", "source_element", "shape") or k.startswith("_"):
                    continue
                if isinstance(v, (list, tuple, dict)) or dataclasses.is_dataclass(v):
                    visit(v, depth + 1)
    from engine.linked_engine import all_engines
    lk = getattr(engine, "linked", None)
    for st in (lk.stations if lk is not None else []):                  # 붙은 정거장 먼저: 이름 앞에 정거장 이름 (같은 이름 부재와 구분)
        mine, out = out, {}
        for sub in all_engines(st.engine, boxes=True):
            for e in sub.sub_engines:
                visit(e, 0)
        for h, (name, *rest) in out.items():
            mine.setdefault(h, (f"{st.name}/{name}", *rest))
        out = mine
    for e in engine.sub_engines:
        visit(e, 0)
    for sub in all_engines(engine, boxes=True)[1:]:                      # 부속 박스 (작은 정거장 엔진)
        for e in sub.sub_engines:
            visit(e, 0)
    return out


def _group_of(layer: str) -> str:
    for name, layers, _ in LAYER_GROUPS:
        if layer in layers:
            return name
    return "기타"


# 웹 뷰어에서는 처음부터 켜는 묶음 (미리보기 3D 는 꺼 둠): 걸어다니며 보는 화면이라 천장·조명이 있어야 함
WEB_ON = ("천장판", "조명·디퓨저")
BOX_FACES = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))


def _station_rows(cfg, late):
    """배치 행의 (s, FL 기준 높이) 를 세계 좌표에서 구해 채움 (통로·출입구 기구)"""
    st = cfg.station
    lo = max(cfg.align.start_station - st.start_station, -300.0)
    hi = min(cfg.align.end_station - st.start_station, st.length + 300.0)
    sv = station_of(cfg, np.array([q[2:4] for q in late]), lo, hi)
    for (rows, i, _, _, z), s in zip(late, sv):
        s = float(s)
        r = list(rows[i])
        r[7], r[8] = s, z - (cfg.lv(min(max(s, lo), hi)) - st.offset)
        rows[i] = tuple(r)


def fixture_instances(fixtures, cfg, origin, elems, put, tex_key) -> tuple:
    """천장 기구를 형상 하나 + 배치 목록으로 (조명·디퓨저가 수천 개라 삼각형을 되풀이해 보내지 않음) → (instances 자료, 삼각형 수).
    같은 크기·방향·몸체 높이끼리 한 형상 (부재 좌표 ds, dt, dz — 평면 중심·천장판 하면 기준), 배치 = [x, y, z, cos, sin, 구배, s 축척(곡선), s, h, 부재 번호]"""
    from fixtures.fixture_engine import BODY_MATERIAL, LAYERS
    from fixtures.fixture_layout import FACE
    groups = {}
    late = []                                                         # 통로·출입구 기구: 측점·FL 높이를 세계 좌표에서 (배치 행, 행 번호)
    for fx, e in [(q, x) for q in fixtures if q is not None for x in q.elements]:
        key = (e.kind, round(e.rect[1] - e.rect[0], 6), round(e.rect[3] - e.rect[2], 6), round(e.depth, 6), e.along)
        groups.setdefault(key, []).append((fx, e))
    out, tri = [], 0
    for (kind, ls, lt, depth, along), els in groups.items():
        rows = []
        for fx, e in els:
            x, y, z, c, s, k, sc = fx.instance(e)
            elems.append({"name": e.name, "layer": LAYERS[kind], "group": _group_of(LAYERS[kind]), "level": e.level,
                          "material": e.material, "type": e.type_name})
            rows.append((x - origin[0], y - origin[1], z - origin[2], c, s, k, sc, (e.rect[0] + e.rect[1]) / 2.0, e.z, len(elems) - 1))
            if e.host:
                late.append((rows, len(rows) - 1, x, y, z))
        if late:
            _station_rows(cfg, late)
            late = []
        items = put(np.array(rows, dtype=np.float32))
        for part, mname, z0, z1 in (("body", BODY_MATERIAL, 0.0, depth), ("face", els[0][1].material, -FACE[kind], 0.0)):
            m = finish_material(mname)
            v = [(a * ls / 2, b * lt / 2, z) for z in (z0, z1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            pos, uv, idx = [], [], []
            for q in BOX_FACES:
                n = len(pos)
                pos += [v[i] for i in q]
                for i in q:                                           # 면 아래쪽 = 이미지 한 장 (u 짧은 방향, v 긴 방향 — FixtureEngine.frame)
                    us, ut = v[i][0] / ls + 0.5, v[i][1] / lt + 0.5
                    uv.append((ut, us) if along == "s" else (us, ut))
                idx += [n, n + 1, n + 2, n, n + 2, n + 3]
            key = tex_key(m) if part == "face" else None
            item = {"layer": LAYERS[kind], "group": _group_of(LAYERS[kind]), "material": m.name, "color": [round(c, 4) for c in m.color],
                    "alpha": 1.0, "tex": key, "light": part == "face" and kind == "LIGHT", "count": len(rows), "items": items,
                    "nv": len(pos), "nt": len(idx) // 3, "pos": put(np.array(pos, dtype=np.float32)),
                    "idx": put(np.array(idx, dtype=np.uint32))}
            if key:
                item["uv"] = put(np.array(uv, dtype=np.float32))
            out.append(item)
            tri += len(rows) * (len(idx) // 3)
    return out, tri


def _model_items(e, items, count, put, images, data_url) -> list:
    """외부 모델 비품 하나의 재질마다 형상 자료. 걷기 충돌(solid) = 면이 적으면 실제 면, 많으면 보이지 않는 외곽 상자(hidden)"""
    from props.prop_engine import LAYER
    base = {"layer": LAYER, "group": _group_of(LAYER), "light": False, "count": count, "items": items}
    out = []
    for j, p in enumerate(e.mesh):
        item = {**base, "material": p.name, "color": [round(float(c), 4) for c in p.color], "alpha": round(float(p.alpha), 3), "tex": None,
                "solid": e.detail, "nv": len(p.pos), "nt": len(p.idx), "pos": put(p.pos.astype(np.float32)), "idx": put(p.idx.astype(np.uint32))}
        if p.image is not None:
            item["tex"], item["cut"] = f"모델 {e.model}|{j}", bool(p.cut)
            images[item["tex"]] = data_url(p.image)
            item["uv"] = put(p.uv.astype(np.float32))
        out.append(item)
    if not e.detail:
        (b,) = e.parts
        v = [(*q, z) for z in (b.z0, b.z1) for q in b.poly]
        idx = [i for a, c, d, f in BOX_FACES for i in (a, c, d, a, d, f)]
        out.append({**base, "material": "외곽 상자", "color": [1.0, 1.0, 1.0], "alpha": 1.0, "tex": None, "solid": True, "hidden": True, "nv": 8,
                    "nt": 12, "pos": put(np.array(v, dtype=np.float32)), "idx": put(np.array(idx, dtype=np.uint32))})
    return out


def prop_instances(props, origin, elems, put, images, data_url) -> tuple:
    """비품을 형상 하나 + 배치 목록으로: 같은 종류·치수·문구끼리 묶어 재질(그림)마다 한 형상. 배치는 천장 기구와 같은 형식
    (구배 0 — 비품은 연직·수평). 그림 있는 면은 따로 (uv 한 장)"""
    from props.prop_engine import LAYER
    groups = {}
    for e in props.elements if props is not None else []:
        key = (e.model, e.parts[0].poly, e.parts[0].z0) if e.mesh else (e.kind, json.dumps(e.values, sort_keys=True, ensure_ascii=False))
        groups.setdefault(key, []).append(e)                          # 외부 모델은 종류와 관계없이 같은 기준점이면 한 형상
    out, tri = [], 0
    for g, els in enumerate(groups.values()):
        rows = []
        for e in els:
            x, y, z, th = props.transform(e)
            elems.append({"name": e.name, "layer": LAYER, "group": _group_of(LAYER), "level": e.level, "material": e.material, "type": e.type_name})
            rows.append((x - origin[0], y - origin[1], z - origin[2], np.cos(th), np.sin(th), 0.0, 1.0, e.s, e.z, len(elems) - 1))
        items = put(np.array(rows, dtype=np.float32))
        if els[0].mesh:
            for j, item in enumerate(_model_items(els[0], items, len(rows), put, images, data_url)):
                out.append(item)
                tri += 0 if item.get("hidden") else len(rows) * item["nt"]
            continue
        imgs = props.images(els[0])
        shapes = {}                                                   # (재질, 그림 키) → (꼭짓점, uv, 번호)
        for part in els[0].parts:
            n = len(part.poly)
            lo, hi = [(*p, part.z0) for p in part.poly], [(*p, part.z1) for p in part.poly]
            faces = [(lo[i], lo[(i + 1) % n], hi[(i + 1) % n], hi[i]) for i in range(n)] + [tuple(reversed(lo)), tuple(hi)]
            for i, face in enumerate(faces):
                img = part.image if part.image and i == props.image_index(part) else ""
                pos, uv, idx = shapes.setdefault((part.material, img), ([], [], []))
                k = len(pos)
                pos += face
                uv += [(0, 0), (1, 0), (1, 1), (0, 1)] if img else [(0, 0)] * len(face)       # 옆면 (아래 왼 → 아래 오른 → 위) = 바깥에서 볼 때
                for j in range(1, len(face) - 1):
                    idx += [k, k + j, k + j + 1]
        for (mname, img), (pos, uv, idx) in shapes.items():
            m = finish_material(mname)
            key = None
            if img:
                key = f"사인 PROP|{g}|{img}"
                images[key] = data_url(imgs[img])
            item = {"layer": LAYER, "group": _group_of(LAYER), "material": m.name, "color": [1.0, 1.0, 1.0] if img else [round(c, 4) for c in m.color],
                    "alpha": m.alpha, "tex": key, "light": False, "solid": True, "count": len(rows), "items": items, "nv": len(pos),
                    "nt": len(idx) // 3, "pos": put(np.array(pos, dtype=np.float32)), "idx": put(np.array(idx, dtype=np.uint32))}
            if key:
                item["uv"] = put(np.array(uv, dtype=np.float32))
            out.append(item)
            tri += len(rows) * (len(idx) // 3)
    return out, tri


def build_web_data(engine, frames: bool = False, texture_dir=TEXTURE_DIR) -> tuple:
    """(자료 dict, 압축 바이트) — HTML 에 넣을 모델 자료"""
    cfg = engine.cfg
    st = cfg.station
    all_faces = engine.build_3d_faces()
    mat_of = element_materials(engine)
    sign_img = {}                                        # 사인 재질 이름 → PIL 이미지 (면에 한 장)
    from engine.linked_engine import all_engines
    engines = all_engines(engine)                                    # 붙은 상세 정거장의 사인도
    for signs in [getattr(eng, "signs", None) for eng in engines]:
        for e in (signs.elements if signs is not None else []):
            m = RenderMaterial(f"사인 {e.name}", (1.0, 1.0, 1.0), frame=signs.uv_frame(e))
            sign_img[m.name] = signs.image(e)
            for ent in e.face_entities:
                mat_of[ent.dxf.handle] = m
    for name, img, frame, faces in [s for eng in engines for k in ("entrances", "ext_evs", "elevators") if getattr(eng, k, None) is not None
                                    for s in getattr(eng, k).sign_images()]:    # 출입구 캐노피 출구 사인 · 외부 EV 역명 띠
        m = RenderMaterial(name, (1.0, 1.0, 1.0), frame=frame)
        sign_img[m.name] = img
        for ent in faces:
            mat_of[ent.dxf.handle] = m
    elem_of = _element_index(engine)
    tread_frames = stair_face_frames(engine)
    skip = set() if frames else SKIP_LAYERS

    evs, tag_of = ev_anim.build(engine, (0.0, 0.0, 0.0))                 # 움직이는 부재 태그 (원점은 아래에서 뺌)
    escs, esc_tags = esc_anim.build(engine)
    tag_of.update(esc_tags)
    doors, door_tags = door_anim.build(engine)
    tag_of.update(door_tags)
    chunks = {}                                          # (레이어, 재질 이름, 애니메이션 태그) → [꼭짓점 목록, 부재 번호]
    mats = {}
    elems, elem_id = [], {}
    rows = []                                            # (레이어, 재질, 태그, 꼭짓점, 부재 번호, 핸들)
    fixtures = getattr(engine, "fixtures", None)
    props = getattr(engine, "props", None)
    corridor = getattr(engine, "corridor_fixtures", None)
    from engine.linked_engine import all_engines
    annex_fx = [f for sub in all_engines(engine)[1:] for f in (sub.fixtures, getattr(sub, "corridor_fixtures", None)) if f is not None]   # 부속 박스·붙은 정거장 기구
    inst_h = {ent.dxf.handle for q in (fixtures, corridor, props, *annex_fx) for x in (q.elements if q is not None else []) for ent in x.source_element}   # 배치로 보내는 기구·비품
    for d in all_faces:
        if d.layer in skip or d.handle in inst_h:
            continue
        v = [d.vtx0, d.vtx1, d.vtx2, d.vtx3]
        if v[3] == v[2]:
            v = v[:3]
        m = mat_of.get(d.handle) or layer_material(d.layer)
        mats[m.name] = m
        info = elem_of.get(d.handle, ("", "", "", ""))
        key_e = (info[0] or f"({d.layer})", d.layer)
        if key_e not in elem_id:
            elem_id[key_e] = len(elems)
            elems.append({"name": key_e[0], "layer": d.layer, "group": _group_of(d.layer), "level": info[1],
                          "material": info[2] or m.name, "type": info[3]})
        rows.append((d.layer, m, tag_of.get(d.handle, ""), v, elem_id[key_e], d.handle))
    origin = np.floor(np.array(rows[0][3][0] if rows else (0.0, 0.0, 0.0), dtype=float))
    # 다른 면에 붙어 완전히 가려진 면 빼기 (움직이는 부재·투명·그린 이미지 면은 그대로, 같은 표시 묶음끼리만)
    gno = {}
    keys = [-1 if tag or m.alpha < 1 or m.name in sign_img else gno.setdefault(_group_of(layer), len(gno))
            for layer, m, tag, *_ in rows]
    ox, oy, oz = (float(c) for c in origin)
    hidden = hidden_faces([[(p[0] - ox, p[1] - oy, p[2] - oz) for p in r[3]] for r in rows], keys)
    n_hidden = sum(len(r[3]) - 2 for r, hid in zip(rows, hidden) if hid)
    for (layer, m, tag, v, eid, handle), hid in zip(rows, hidden):
        if not hid:
            chunks.setdefault((layer, m.name, tag), []).append((v, eid, handle))
    for ev in evs:
        ev["z"] = round(ev["z"] - float(origin[2]), 5)
        for stop in ev["stops"]:
            stop["z"] = round(stop["z"] - float(origin[2]), 5)
    door_anim.shift(doors, origin)
    for es in escs:
        es["path"] = [[round(float(c - c0), 4) for c, c0 in zip(p, origin)] for p in es["path"]]
    a, base = cfg.align, st.start_station
    lo = max(a.start_station, base - 300.0) - base
    hi = min(a.end_station, base + st.length + 300.0) - base
    sq = np.arange(lo, hi + 1e-9, 1.0)
    flq = np.array([cfg.lv(x) for x in sq]) - st.offset
    if len(sq) > 1:                                      # 선형 끝 밖(단부 벽·슬래브)은 끝 구배로 연장 (np.interp 는 끝값 고정)
        g0, g1 = flq[1] - flq[0], flq[-1] - flq[-2]
        sq = np.concatenate([[sq[0] - 100.0], sq, [sq[-1] + 100.0]])
        flq = np.concatenate([[flq[0] - 100.0 * g0], flq, [flq[-1] + 100.0 * g1]])

    blob, meta, tri_total = bytearray(), [], 0
    images, missing = {}, set()                          # 텍스처 키 → data URL
    url_of = {}                                          # 같은 그림(PIL 객체)은 한 번만 압축 (엘리베이터 버튼·표시기)

    def data_url(img):
        if id(img) not in url_of:
            url_of[id(img)] = image_data_url(img)
        return url_of[id(img)]

    def tex_key(m):
        """재질의 텍스처 이미지 키 (없으면 None) — 처음 볼 때 이미지를 줄여 넣음"""
        if m.name in sign_img:
            key = m.name
            if key not in images:
                images[key] = data_url(sign_img[m.name])
            return key
        if not m.texture:
            return None
        if m.texture not in images:
            path = find_image(m.texture, texture_dir)
            if path is None:
                missing.add(m.texture)
                return None
            images[m.texture] = image_data_url(path)
        return m.texture

    def put(arr):
        off = len(blob)
        blob.extend(np.ascontiguousarray(arr).tobytes())
        return off

    # 측점은 모든 꼭짓점을 한꺼번에 (묶음마다 선형 표본을 다시 만들지 않게), 같은 평면 위치는 한 번만
    all_pts = {k: np.array([p for f, *_ in fs for p in f], dtype=float) for k, fs in chunks.items()}
    cat = np.concatenate(list(all_pts.values())) if all_pts else np.zeros((0, 3))
    q, inv = np.unique(np.round((cat[:, :2] - origin[:2]) * 1e4).astype(np.int64), axis=0, return_inverse=True)
    s_all = station_of(cfg, q / 1e4 + origin[:2], lo, hi)[inv.reshape(-1)] if len(q) else np.zeros(0)
    at = 0
    for (layer, mname, tag), faces in chunks.items():
        pts = all_pts[(layer, mname, tag)]
        s = s_all[at:at + len(pts)]
        at += len(pts)
        h = pts[:, 2] - np.interp(s, sq, flq)
        idx, tri_e, k = [], [], 0
        for f, eid, _ in faces:
            idx += [k, k + 1, k + 2]
            tri_e.append(eid)
            if len(f) == 4:
                idx += [k, k + 2, k + 3]
                tri_e.append(eid)
            k += len(f)
        rel64 = pts - origin
        rel = rel64.astype(np.float32)
        sh = np.stack([s, h], axis=1).astype(np.float32)
        m = mats[mname]
        item = {"layer": layer, "group": _group_of(layer), "material": mname,
                "color": [round(c, 4) for c in m.color], "alpha": m.alpha,
                "nv": len(pts), "nt": len(tri_e),
                "pos": put(rel), "sh": put(sh), "idx": put(np.array(idx, dtype=np.uint32)),
                "elem": put(np.array(tri_e, dtype=np.uint32)), "tex": None}
        if tag:
            item["anim"] = tag
        key = tex_key(m)
        if key is not None:
            if m.frame:                                  # 사인: 이미지 한 장을 면에 맞춤
                uv = frame_uv(m.frame, rel64[None, :, :], origin)[0]
            else:                                        # 타일: 면마다 평면 투영 (DAE 와 같은 방향·크기)
                starts = np.cumsum([0] + [len(f) for f, *_ in faces[:-1]])
                nv = np.array([len(f) for f, *_ in faces])   # 면마다 넓은 쪽 삼각형으로 방향을 정함 (한쪽이 넓이 0 인 사다리꼴 끝 등)
                t1 = np.stack([pts[starts], pts[starts + 1], pts[starts + 2]], axis=1)
                t2 = np.stack([pts[starts], pts[starts + 2], pts[starts + nv - 1]], axis=1)
                area = lambda t: np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
                tris = np.where((area(t2) > area(t1))[:, None, None], t2, t1)
                hu, hv = texture_axes(cfg, tris)
                per = np.repeat(np.arange(len(faces)), [len(f) for f, *_ in faces])
                uv = np.stack([np.einsum("nj,nj->n", rel64, hu[per]) / m.size_u,
                               np.einsum("nj,nj->n", rel64, hv[per]) / m.size_v], axis=1)
                if tread_frames:                         # 계단석: 디딤판 윗면은 이미지 한 장씩 (DAE 와 같음)
                    for a, (f, _, hd), t1 in zip(starts, faces, tris):
                        fr = tread_frames.get(hd)
                        if fr is None:
                            continue
                        nz = np.cross(t1[1] - t1[0], t1[2] - t1[0])
                        if fr[0] == "skirt" or abs(nz[2]) >= 0.7 * max(np.linalg.norm(nz), 1e-12):
                            uv[a:a + len(f)] = tread_uv(fr, pts[a:a + len(f)])
            item["tex"] = key
            item["uv"] = put(uv.astype(np.float32))
        meta.append(item)
        tri_total += len(tri_e)

    inst, inst_tri = fixture_instances((fixtures, corridor, *annex_fx), cfg, origin, elems, put, tex_key)
    p_inst, p_tri = prop_instances(props, origin, elems, put, images, data_url)
    inst += p_inst
    inst_tri += p_tri
    if any(x["light"] for x in inst):                                 # 조명 끔 이미지 (뷰어에서 바꿈)
        off = find_image("light_off", texture_dir)
        if off is not None:
            images["light_off"] = image_data_url(off)
    for key, img in ev_anim.indicator_images(evs).items():
        images[key] = data_url(img)
    # 선형 중심 표본 (걷기·STA 표시): s, 상대 x, y, FL 표고(상대)
    cs = np.arange(max(lo, -50.0), min(hi, st.length + 50.0) + 1e-9, 1.0)
    cl = [[round(float(x), 3), *[round(float(c), 4) for c in (np.array(cfg.to_world(x, 0.0)) - origin[:2])],
           round(float(cfg.lv(x) - st.offset - origin[2]), 4)] for x in cs]
    floors = [{"name": st.level_name(n), "fl": st.floor_level(n), "top": ceiling_rel(st, n)} for n in range(1, st.floors + 1)]
    data = {"origin": [float(c) for c in origin], "chunks": meta, "elements": elems,
            "groups": [{"name": n, "on": on or n in WEB_ON} for n, _, on in LAYER_GROUPS] + [{"name": "기타", "on": True}],
            "instances": inst, "instanced_triangles": inst_tri,
            "floors": floors, "length": st.length,
            "doors": doors, "half_width": st.width / 2.0, "platform_top": cfg.platform.top_level if cfg.platform.exists else None, "start_station": base, "centerline": cl,
            "title": "정거장 3D 뷰어", "triangles": tri_total, "hidden": n_hidden, "images": images, "evs": evs, "escs": escs, "missing_textures": sorted(missing)}
    return data, gzip.compress(bytes(blob), compresslevel=6)


def export_web_viewer(engine, path, frames: bool = False) -> WebResult:
    """three.js 3D 뷰어 HTML (한 파일, 인터넷 없이 열림) 저장"""
    data, packed = build_web_data(engine, frames)
    html = TEMPLATE.read_text(encoding="utf-8")
    three = THREE_JS.read_text(encoding="utf-8")
    html = html.replace("/*__THREE__*/", lambda_safe(three)).replace("/*__WALK__*/", lambda_safe(WALK_JS.read_text(encoding="utf-8"))) \
        .replace("/*__DATA__*/", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")) \
        .replace("/*__BLOB__*/", base64.b64encode(packed).decode("ascii"))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return WebResult(str(path.resolve()), tuple(data["origin"]), data["triangles"], len(data["elements"]),
                     path.stat().st_size)


def lambda_safe(js: str) -> str:
    """<script> 안에 넣을 수 있게 (</script 끊김 방지)"""
    return js.replace("</script", "<\\/script")
