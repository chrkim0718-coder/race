#!/usr/bin/env python3
"""
한라산 3D 등산 게임 — 등산로 데이터 변환 파이프라인 (1단계)

지원 입력 포맷 (외부 패키지 불필요, Python 표준 라이브러리만 사용):
  - 산림청 / 브이월드 / 국토정보플랫폼 Shapefile (.shp + .dbf + .prj)
    * EPSG:4326 (WGS84), EPSG:5179 (UTM-K), EPSG:5186 (Korea 2000 Central Belt 2010),
      EPSG:5185/5187/5188, EPSG:5174 (Bessel 중부) 자동 좌표계 변환 지원
  - 산림청 국가숲길 / 등산앱 GPX (.gpx)
  - QGIS / OpenStreetMap GeoJSON (.geojson / .json)

사용법:
  python3 race/hallasan/tools/convert_trails.py --inspect race/hallasan/raw/trails/파일.shp
  python3 race/hallasan/tools/convert_trails.py --input race/hallasan/raw/trails/파일.gpx --course hallasan --simplify 18
  python3 race/hallasan/tools/convert_trails.py --input race/hallasan/raw/trails/영실.gpx --course hallasan-yeongsil --name "영실 코스" --route "영실에서 윗세오름·남벽분기점까지" --km 5.8
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

# 현재 한라산 지형 영역 (mountains.json 기준)
DEFAULT_BOUNDS = [126.481, 33.318, 126.65, 33.423]  # [west, south, east, north]

# 주요 탐방로 거점 (자동 라벨 매칭용: [lon, lat, label, max_dist_m])
KNOWN_STATIONS = {
    "hallasan": [
        (126.61907, 33.38485, "성판악", 250),
        (126.60068, 33.38292, "삼나무 숲길", 250),
        (126.58111, 33.38014, "속밭", 250),
        (126.56864, 33.37330, "사라오름 입구", 250),
        (126.55492, 33.36920, "진달래밭", 250),
        (126.54616, 33.36462, "구상나무 군락", 250),
        (126.53572, 33.36100, "백록담 동능", 250),
    ],
    "hallasan-gwaneumsa": [
        (126.5494, 33.4215, "관음사", 250),
        (126.5468, 33.4080, "구린굴", 250),
        (126.5446, 33.3975, "탐라계곡", 250),
        (126.5405, 33.3855, "개미등", 250),
        (126.5345, 33.3765, "삼각봉 대피소", 250),
        (126.5335, 33.3720, "용진각 현수교", 250),
        (126.5362, 33.3616, "백록담 동능", 250),
    ],
    "hallasan-eorimok": [
        (126.4946, 33.3929, "어리목", 250),
        (126.5030, 33.3820, "어리목 계곡", 300),
        (126.5082, 33.3735, "사제비동산", 300),
        (126.5125, 33.3675, "만세동산", 300),
        (126.5177, 33.3622, "윗세오름 대피소", 250),
        (126.5291, 33.3526, "남벽분기점", 250),
    ],
    "hallasan-yeongsil": [
        (126.4966, 33.3478, "영실휴게소", 250),
        (126.5040, 33.3532, "영실기암", 300),
        (126.5085, 33.3578, "병풍바위", 300),
        (126.5128, 33.3602, "선작지왓", 300),
        (126.5177, 33.3622, "윗세오름 대피소", 250),
        (126.5291, 33.3526, "남벽분기점", 250),
    ],
}

# 한국 표준 투영 좌표계 파라미터 (Transverse Mercator -> WGS84)
KOREA_CRS = {
    "5179": dict(a=6378137.0, f=1 / 298.257222101, lat0=38.0, lon0=127.5, k0=0.9996, x0=1000000.0, y0=2000000.0),
    "5186": dict(a=6378137.0, f=1 / 298.257222101, lat0=38.0, lon0=127.0, k0=1.0, x0=200000.0, y0=600000.0),
    "5185": dict(a=6378137.0, f=1 / 298.257222101, lat0=38.0, lon0=125.0, k0=1.0, x0=200000.0, y0=600000.0),
    "5187": dict(a=6378137.0, f=1 / 298.257222101, lat0=38.0, lon0=129.0, k0=1.0, x0=200000.0, y0=600000.0),
    "5181": dict(a=6378137.0, f=1 / 298.257222101, lat0=38.0, lon0=127.0, k0=1.0, x0=200000.0, y0=500000.0),
    # 5174는 Bessel 타원체 (간이 근사 변환; 정밀 변환 필요 시 QGIS로 EPSG:4326 저장 권장)
    "5174": dict(a=6377397.155, f=1 / 299.1528128, lat0=38.0, lon0=127.0028902777778, k0=1.0, x0=200000.0, y0=500000.0),
}


def tm_to_wgs84(x: float, y: float, crs_code: str) -> tuple[float, float]:
    """Transverse Mercator (x=Easting, y=Northing) -> (lon, lat) in degrees."""
    p = KOREA_CRS[crs_code]
    a = p["a"]
    f = p["f"]
    e2 = 2 * f - f * f
    ep2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))

    lat0 = math.radians(p["lat0"])
    lon0 = math.radians(p["lon0"])
    k0 = p["k0"]

    def meridional_arc(phi: float) -> float:
        return a * (
            (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi
            - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * phi)
            + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi)
            - (35 * e2**3 / 3072) * math.sin(6 * phi)
        )

    M0 = meridional_arc(lat0)
    M = M0 + (y - p["y0"]) / k0
    mu = M / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))

    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )

    sin1 = math.sin(phi1)
    cos1 = math.cos(phi1)
    tan1 = math.tan(phi1)
    C1 = ep2 * cos1**2
    T1 = tan1**2
    N1 = a / math.sqrt(1 - e2 * sin1**2)
    R1 = a * (1 - e2) / (1 - e2 * sin1**2) ** 1.5
    D = (x - p["x0"]) / (N1 * k0)

    lat = phi1 - (N1 * tan1 / R1) * (
        D**2 / 2
        - (5 + 3 * T1 + 10 * C1 - 4 * C1**2 - 9 * ep2) * D**4 / 24
        + (61 + 90 * T1 + 298 * C1 + 45 * T1**2 - 252 * ep2 - 3 * C1**2) * D**6 / 720
    )
    lon = lon0 + (
        D
        - (1 + 2 * T1 + C1) * D**3 / 6
        + (5 - 2 * C1 + 28 * T1 - 3 * C1**2 + 8 * ep2 + 24 * T1**2) * D**5 / 120
    ) / cos1
    return (math.degrees(lon), math.degrees(lat))


def detect_crs_from_prj(shp_path: Path, sample_xy: tuple[float, float]) -> str:
    """PRJ 파일 또는 좌표 범위를 보고 한국 좌표계 자동 추정."""
    prj_path = shp_path.with_suffix(".prj")
    if prj_path.exists():
        txt = prj_path.read_text(encoding="utf-8", errors="ignore").upper()
        if "WGS_1984" in txt and "PROJECTION" not in txt:
            return "4326"
        if "127.5" in txt and "2000000" in txt:
            return "5179"
        if "600000" in txt and "127" in txt:
            return "5186"
        if "600000" in txt and "125" in txt:
            return "5185"
        if "600000" in txt and "129" in txt:
            return "5187"
        if "BESSEL" in txt and "500000" in txt:
            return "5174"
        if "500000" in txt and "127" in txt:
            return "5181"

    x, y = sample_xy
    if 120.0 <= x <= 135.0 and 30.0 <= y <= 40.0:
        return "4326"
    if 700000 <= x <= 1400000 and 1400000 <= y <= 2300000:
        return "5179"
    if 50000 <= x <= 400000 and 0 <= y <= 700000:
        # 제주도 기준: 5186이면 y가 약 80,000~110,000 (600,000 기준), 5181이면 음수~10,000
        return "5186" if y > 20000 else "5181"
    return "4326"


def read_dbf(dbf_path: Path) -> list[dict]:
    """DBF 속성 테이블 읽기 (UTF-8 / CP949 자동 디코딩)."""
    if not dbf_path.exists():
        return []
    data = dbf_path.read_bytes()
    num_records, header_len, record_len = struct.unpack("<IHH", data[4:12])
    fields = []
    pos = 32
    while pos < header_len - 1 and data[pos] != 0x0D:
        name = data[pos : pos + 11].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        ftype = chr(data[pos + 11])
        flen = data[pos + 16]
        fields.append((name, ftype, flen))
        pos += 32

    records = []
    offset = header_len
    for _ in range(num_records):
        if offset + record_len > len(data):
            break
        rec_bytes = data[offset : offset + record_len]
        offset += record_len
        if rec_bytes[0:1] == b"*":  # deleted
            continue
        p = 1
        row = {}
        for name, ftype, flen in fields:
            raw = rec_bytes[p : p + flen].strip()
            p += flen
            try:
                val = raw.decode("utf-8")
            except UnicodeDecodeError:
                val = raw.decode("cp949", errors="ignore")
            row[name] = val.strip()
        records.append(row)
    return records


def read_shp_polylines(shp_path: Path, crs_override: str | None = None) -> list[dict]:
    """Shapefile(.shp)에서 PolyLine/PolyLineZ/PolyLineM 레코드 추출."""
    data = shp_path.read_bytes()
    if len(data) < 100 or struct.unpack(">I", data[0:4])[0] != 9994:
        raise ValueError(f"유효한 Shapefile이 아닙니다: {shp_path}")
    attrs = read_dbf(shp_path.with_suffix(".dbf"))
    features = []
    pos = 100
    rec_idx = 0
    detected_crs = crs_override

    while pos + 8 <= len(data):
        rec_num, content_words = struct.unpack(">II", data[pos : pos + 8])
        pos += 8
        rec_end = pos + content_words * 2
        if rec_end > len(data):
            break
        shape_type = struct.unpack("<I", data[pos : pos + 4])[0]
        props = attrs[rec_idx] if rec_idx < len(attrs) else {}
        rec_idx += 1

        if shape_type in (3, 13, 23):  # PolyLine, PolyLineZ, PolyLineM
            num_parts, num_points = struct.unpack("<II", data[pos + 36 : pos + 44])
            parts = list(struct.unpack(f"<{num_parts}I", data[pos + 44 : pos + 44 + 4 * num_parts]))
            pts_offset = pos + 44 + 4 * num_parts
            raw_pts = []
            for i in range(num_points):
                x, y = struct.unpack("<dd", data[pts_offset + i * 16 : pts_offset + (i + 1) * 16])
                raw_pts.append((x, y))

            if raw_pts and not detected_crs:
                detected_crs = detect_crs_from_prj(shp_path, raw_pts[0])

            for pi in range(num_parts):
                start = parts[pi]
                end = parts[pi + 1] if pi + 1 < num_parts else num_points
                seg = raw_pts[start:end]
                if detected_crs and detected_crs != "4326":
                    seg = [tm_to_wgs84(x, y, detected_crs) for x, y in seg]
                if len(seg) >= 2:
                    features.append({"coords": seg, "props": props, "crs": detected_crs or "4326"})
        pos = rec_end
    return features


def read_gpx(gpx_path: Path) -> list[dict]:
    """GPX 파일에서 트랙/루트 추출."""
    tree = ET.parse(gpx_path)
    root = tree.getroot()
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"
    features = []

    for trk in root.findall(f".//{ns}trk"):
        name_el = trk.find(f"{ns}name")
        name = name_el.text.strip() if name_el is not None and name_el.text else gpx_path.stem
        for seg in trk.findall(f"{ns}trkseg"):
            coords = []
            for pt in seg.findall(f"{ns}trkpt"):
                lat = float(pt.attrib["lat"])
                lon = float(pt.attrib["lon"])
                coords.append((lon, lat))
            if len(coords) >= 2:
                features.append({"coords": coords, "props": {"name": name}, "crs": "4326"})

    for rte in root.findall(f".//{ns}rte"):
        name_el = rte.find(f"{ns}name")
        name = name_el.text.strip() if name_el is not None and name_el.text else gpx_path.stem
        coords = [(float(pt.attrib["lon"]), float(pt.attrib["lat"])) for pt in rte.findall(f"{ns}rtept")]
        if len(coords) >= 2:
            features.append({"coords": coords, "props": {"name": name}, "crs": "4326"})
    return features


def read_geojson(gj_path: Path) -> list[dict]:
    """GeoJSON FeatureCollection / Feature에서 LineString / MultiLineString 추출."""
    obj = json.loads(gj_path.read_text(encoding="utf-8"))
    feats = obj.get("features", [obj]) if obj.get("type") == "FeatureCollection" else [obj]
    out = []
    for f in feats:
        geom = f.get("geometry") or {}
        props = f.get("properties") or {}
        gtype = geom.get("type")
        if gtype == "LineString":
            coords = [(c[0], c[1]) for c in geom.get("coordinates", [])]
            if len(coords) >= 2:
                out.append({"coords": coords, "props": props, "crs": "4326"})
        elif gtype == "MultiLineString":
            for line in geom.get("coordinates", []):
                coords = [(c[0], c[1]) for c in line]
                if len(coords) >= 2:
                    out.append({"coords": coords, "props": props, "crs": "4326"})
    return out


def haversine_m(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    lon1, lat1 = p1
    lon2, lat2 = p2
    R = 6371000.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def point_line_dist_m(pt, a, b) -> float:
    # 근거리 평면 근사
    cos_lat = math.cos(math.radians((a[1] + b[1]) * 0.5))
    ax, ay = a[0] * 111320 * cos_lat, a[1] * 111320
    bx, by = b[0] * 111320 * cos_lat, b[1] * 111320
    px, py = pt[0] * 111320 * cos_lat, pt[1] * 111320
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def simplify_rdp(coords: list[tuple[float, float]], eps_m: float) -> list[tuple[float, float]]:
    """Douglas-Peucker 단순화 (미터 단위 오차 허용)."""
    if len(coords) <= 2 or eps_m <= 0:
        return coords
    max_d = -1.0
    idx = 0
    for i in range(1, len(coords) - 1):
        d = point_line_dist_m(coords[i], coords[0], coords[-1])
        if d > max_d:
            max_d = d
            idx = i
    if max_d > eps_m:
        left = simplify_rdp(coords[: idx + 1], eps_m)
        right = simplify_rdp(coords[idx:], eps_m)
        return left[:-1] + right
    return [coords[0], coords[-1]]


def chain_segments(segments: list[list[tuple[float, float]]], max_gap_m: float = 120.0) -> list[tuple[float, float]]:
    """여러 분절 라인을 끝점 거리 기준으로 하나의 연속 탐방로로 연결."""
    if not segments:
        return []
    remaining = [list(s) for s in segments if len(s) >= 2]
    chain = remaining.pop(0)
    changed = True
    while remaining and changed:
        changed = False
        best_i = -1
        best_d = max_gap_m
        best_mode = None  # ('append', 'append_rev', 'prepend', 'prepend_rev')
        for i, seg in enumerate(remaining):
            cands = [
                (haversine_m(chain[-1], seg[0]), "append"),
                (haversine_m(chain[-1], seg[-1]), "append_rev"),
                (haversine_m(chain[0], seg[-1]), "prepend"),
                (haversine_m(chain[0], seg[0]), "prepend_rev"),
            ]
            d, mode = min(cands, key=lambda x: x[0])
            if d < best_d:
                best_d, best_i, best_mode = d, i, mode
        if best_i >= 0:
            seg = remaining.pop(best_i)
            if best_mode == "append":
                chain.extend(seg[1:])
            elif best_mode == "append_rev":
                chain.extend(reversed(seg[:-1]))
            elif best_mode == "prepend":
                chain = seg[:-1] + chain
            elif best_mode == "prepend_rev":
                chain = list(reversed(seg[1:])) + chain
            changed = True
    return chain


def attach_station_labels(coords: list[tuple[float, float]], course_id: str) -> list[list]:
    """웨이포인트 배열에 주요 거점 이름 자동 부여."""
    stations = KNOWN_STATIONS.get(course_id, [])
    labels: dict[int, str] = {}
    for slon, slat, label, max_d in stations:
        best_i, best_d = -1, max(max_d, 650)
        for i, pt in enumerate(coords):
            d = haversine_m(pt, (slon, slat))
            if d < best_d:
                best_d, best_i = d, i
        if best_i >= 0 and best_i not in labels:
            labels[best_i] = label

    out = []
    for i, (lon, lat) in enumerate(coords):
        pt = [round(lon, 5), round(lat, 5)]
        if i in labels:
            pt.append(labels[i])
        out.append(pt)
    return out


def load_features(path: Path, crs_override: str | None = None) -> list[dict]:
    ext = path.suffix.lower()
    if ext == ".shp":
        return read_shp_polylines(path, crs_override)
    if ext == ".gpx":
        return read_gpx(path)
    if ext in (".geojson", ".json"):
        return read_geojson(path)
    raise ValueError(f"지원하지 않는 파일 형식입니다: {ext} (.shp / .gpx / .geojson 지원)")


def in_bounds(coords: list[tuple[float, float]], bounds: list[float]) -> bool:
    w, s, e, n = bounds
    return any(w <= lon <= e and s <= lat <= n for lon, lat in coords)


def main():
    parser = argparse.ArgumentParser(description="산림청/브이월드 등산로 데이터를 한라산 mountains.json으로 변환")
    parser.add_argument("--input", "-i", help="입력 파일 경로 (.shp / .gpx / .geojson)")
    parser.add_argument("--inspect", help="파일 내용(좌표계, 속성, 피처 수)만 미리보기")
    parser.add_argument("--crs", help="좌표계 강제 지정 (예: 4326, 5179, 5186, 5174)")
    parser.add_argument("--filter", help="속성 텍스트 필터 (예: 성판악, 관음사, 어리목, 영실)")
    parser.add_argument("--course", help="갱신 또는 추가할 코스 ID (예: hallasan, hallasan-gwaneumsa, hallasan-eorimok, hallasan-yeongsil)")
    parser.add_argument("--name", help="새 코스 탭 이름 (예: '어리목 코스')")
    parser.add_argument("--route", help="새 코스 설명 (예: '어리목에서 윗세오름·남벽분기점까지')")
    parser.add_argument("--km", type=float, help="공식 거리 (km)")
    parser.add_argument("--reverse", action="store_true", help="경로 방향 뒤집기 (들머리 -> 정상 순서로 맞출 때)")
    parser.add_argument("--simplify", type=float, default=15.0, help="경로 단순화 오차 (미터, 기본 15m)")
    parser.add_argument("--data-file", default="race/hallasan/data/mountains.json", help="대상 mountains.json 경로")
    args = parser.parse_args()

    target = Path(args.inspect or args.input or "")
    if not target.exists():
        parser.error("입력 파일(--input 또는 --inspect)을 지정해 주세요.")

    feats = load_features(target, args.crs)
    in_b = [f for f in feats if in_bounds(f["coords"], DEFAULT_BOUNDS)]

    if args.inspect:
        print(f"파일: {target}")
        print(f"전체 피처 수: {len(feats)} / 한라산 영역 내 피처 수: {len(in_b)}")
        if feats:
            print(f"감지된 좌표계: EPSG:{feats[0]['crs']}")
            print(f"샘플 좌표(변환 후): {feats[0]['coords'][0]}")
        for idx, f in enumerate(in_b[:25]):
            dist_km = sum(haversine_m(f["coords"][j], f["coords"][j + 1]) for j in range(len(f["coords"]) - 1)) / 1000
            print(f"  [{idx}] pts={len(f['coords'])}, len={dist_km:.2f}km, props={f['props']}")
        if len(in_b) > 25:
            print(f"  ... 외 {len(in_b) - 25}개")
        return

    if not args.course:
        parser.error("--course 옵션이 필요합니다 (예: --course hallasan)")

    matched = in_b
    if args.filter:
        kw = args.filter.lower()
        matched = [f for f in in_b if any(kw in str(v).lower() for v in f["props"].values())]
    if not matched:
        raise SystemExit(f"조건에 맞는 한라산 영역 내 경로가 없습니다 (filter={args.filter}). --inspect로 속성명을 확인하세요.")

    chained = chain_segments([f["coords"] for f in matched])
    if args.reverse:
        chained.reverse()
    simplified = simplify_rdp(chained, args.simplify)
    waypoints = attach_station_labels(simplified, args.course)
    total_km = sum(haversine_m(simplified[j], simplified[j + 1]) for j in range(len(simplified) - 1)) / 1000

    data_path = Path(args.data_file)
    mountains = json.loads(data_path.read_text(encoding="utf-8"))
    existing = next((m for m in mountains if m["id"] == args.course), None)

    if existing:
        existing["waypoints"] = waypoints
        if args.km:
            existing["officialKm"] = args.km
        print(f"[갱신] {args.course}: 원본 {len(chained)}점 -> {len(waypoints)}개 웨이포인트 (추정 거리 {total_km:.2f}km)")
    else:
        template = json.loads(json.dumps(mountains[0]))
        template["id"] = args.course
        template["tabLabel"] = args.name or args.course
        template["route"] = args.route or f"{template['tabLabel']} 탐방로"
        template["officialKm"] = args.km or round(total_km, 1)
        template["waypoints"] = waypoints
        # 시작점 기준 카메라 뷰 자동 설정
        s_lon, s_lat = simplified[0]
        e_lon, e_lat = simplified[-1]
        template["view"] = {
            "eye": [round((s_lon + e_lon) * 0.5 + 0.03, 4), round((s_lat + e_lat) * 0.5 - 0.03, 4), 2200],
            "target": [round((s_lon + e_lon) * 0.5, 4), round((s_lat + e_lat) * 0.5, 4), 1550],
        }
        mountains.append(template)
        print(f"[추가] {args.course} ({template['tabLabel']}): {len(waypoints)}개 웨이포인트 (거리 {template['officialKm']}km)")

    data_path.write_text(json.dumps(mountains, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"저장 완료: {data_path}")
    print("다음 명령으로 index.html에 반영하세요:")
    print("  node race/hallasan/tools/pack_hallasan.mjs")


if __name__ == "__main__":
    main()
