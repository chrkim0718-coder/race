#!/usr/bin/env python3
"""
3단계 변환 스크립트:
산림청 2025년 대축척 임상도(1:5,000, EPSG:5179) Shapefile에서
한라산 영역(126.481~126.650, 33.318~33.423)만 추출하여
Three.js용 512x512 RGB 식생 마스크(vegetation_mask.png)를 생성합니다.

픽셀 인코딩:
  - R (임상/수종):
      0   = 비산림 / 초지 / 암석 / 화구벽 (나무 미배치)
      50  = 일반 침엽수림 (삼나무·편백·소나무 등)
      100 = 구상나무 군락 (아한대 침엽수)
      150 = 혼효림 (침엽수+활엽수)
      210 = 활엽수림 (참나무·서어나무 등)
  - G (수관밀도):
      0   = 무립목지
      95  = A (소, 성김)
      175 = B (중, 보통)
      255 = C (밀, 울창)
  - B (임분고 / 나무 키):
      clamp(height_m * 10, 20, 255)  (예: 12m -> 120)
"""
from __future__ import annotations

import struct
import sys
from collections import Counter
from pathlib import Path
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import convert_trails as ct

ROOT = Path(__file__).resolve().parent.parent
SHP_PATH = ROOT / "raw/forest/fgis_forest_2025/jeju_forest_2025.shp"
OUT_PNG = ROOT / "data/vegetation_mask.png"

WEST, SOUTH, EAST, NORTH = 126.481, 33.318, 126.650, 33.423
IMG_W, IMG_H = 512, 512

# 빠른 바운딩박스 필터링용 EPSG:5179 근사 범위 (제주 한라산 일대 여유 마진 포함)
XMIN_5179, XMAX_5179 = 900000.0, 926000.0
YMIN_5179, YMAX_5179 = 1478000.0, 1496000.0


def parse_dbf_fields(dbf_data: bytes):
    num_rec, hdr_len, rec_len = struct.unpack("<IHH", dbf_data[4:12])
    fields = {}
    p = 32
    col_off = 1
    while p < hdr_len - 1 and dbf_data[p] != 0x0D:
        name = dbf_data[p : p + 11].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        flen = dbf_data[p + 16]
        if name:
            fields[name] = (col_off, flen)
        col_off += flen
        p += 32
    return num_rec, hdr_len, rec_len, fields


def get_field(dbf_data: bytes, hdr_len: int, rec_len: int, fields: dict, idx: int, name: str) -> str:
    if name not in fields:
        return ""
    col_off, flen = fields[name]
    off = hdr_len + idx * rec_len + col_off
    raw = dbf_data[off : off + flen].strip()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp949", errors="ignore")


def encode_pixel(frtp_cd: str, frtp_nm: str, koftr_nm: str, dnst_cd: str, height_str: str) -> tuple[int, int, int]:
    # 비산림 / 무립목지 / 제지 / 암석 / 초지
    if frtp_cd not in ("1", "2", "3", "4") and not any(k in frtp_nm for k in ("침엽", "활엽", "혼효")):
        return (0, 0, 0)

    if "구상나무" in koftr_nm:
        r = 100
    elif frtp_cd == "1" or "침엽" in frtp_nm:
        r = 50
    elif frtp_cd == "3" or "혼효" in frtp_nm:
        r = 150
    elif frtp_cd == "2" or "활엽" in frtp_nm:
        r = 210
    else:
        r = 150

    g_map = {"A": 95, "B": 175, "C": 255}
    g = g_map.get(dnst_cd.upper(), 165)

    try:
        h_m = int(height_str)
    except ValueError:
        h_m = 10
    b = max(25, min(255, h_m * 10))
    return (r, g, b)


def lonlat_to_px(lon: float, lat: float) -> tuple[float, float]:
    px = (lon - WEST) / (EAST - WEST) * (IMG_W - 1)
    py = (NORTH - lat) / (NORTH - SOUTH) * (IMG_H - 1)
    return (px, py)


def main():
    if not SHP_PATH.exists():
        raise SystemExit(f"임상도 파일이 없습니다: {SHP_PATH}")

    shp_data = SHP_PATH.read_bytes()
    dbf_data = SHP_PATH.with_suffix(".dbf").read_bytes()
    num_rec, hdr_len, rec_len, fields = parse_dbf_fields(dbf_data)

    img = Image.new("RGB", (IMG_W, IMG_H), (0, 0, 0))
    draw = ImageDraw.Draw(img)

    pos = 100
    idx = 0
    matched = 0
    species_counter = Counter()
    frtp_counter = Counter()

    while pos + 8 <= len(shp_data):
        _, cw = struct.unpack(">II", shp_data[pos : pos + 8])
        pos += 8
        rec_end = pos + cw * 2
        if rec_end > len(shp_data):
            break
        st = struct.unpack("<I", shp_data[pos : pos + 4])[0]
        if st in (5, 15, 25):  # Polygon, PolygonZ, PolygonM
            xmin, ymin, xmax, ymax = struct.unpack("<4d", shp_data[pos + 4 : pos + 36])
            if xmax >= XMIN_5179 and xmin <= XMAX_5179 and ymax >= YMIN_5179 and ymin <= YMAX_5179:
                num_parts, num_points = struct.unpack("<II", shp_data[pos + 36 : pos + 44])
                parts = list(struct.unpack(f"<{num_parts}I", shp_data[pos + 44 : pos + 44 + 4 * num_parts]))
                pts_off = pos + 44 + 4 * num_parts

                frtp_cd = get_field(dbf_data, hdr_len, rec_len, fields, idx, "FRTP_CD")
                frtp_nm = get_field(dbf_data, hdr_len, rec_len, fields, idx, "FRTP_NM")
                koftr_nm = get_field(dbf_data, hdr_len, rec_len, fields, idx, "KOFTR_NM")
                dnst_cd = get_field(dbf_data, hdr_len, rec_len, fields, idx, "DNST_CD")
                height_s = get_field(dbf_data, hdr_len, rec_len, fields, idx, "HEIGHT")
                rgb = encode_pixel(frtp_cd, frtp_nm, koftr_nm, dnst_cd, height_s)

                in_halla = False
                rings = []
                for pi in range(num_parts):
                    s = parts[pi]
                    e = parts[pi + 1] if pi + 1 < num_parts else num_points
                    ring_px = []
                    for k in range(s, e):
                        x, y = struct.unpack("<dd", shp_data[pts_off + k * 16 : pts_off + (k + 1) * 16])
                        lon, lat = ct.tm_to_wgs84(x, y, "5179")
                        if WEST <= lon <= EAST and SOUTH <= lat <= NORTH:
                            in_halla = True
                        ring_px.append(lonlat_to_px(lon, lat))
                    if len(ring_px) >= 3:
                        rings.append(ring_px)

                if in_halla and rings:
                    matched += 1
                    frtp_counter[frtp_nm or "비산림/기타"] += 1
                    species_counter[koftr_nm or frtp_nm or "기타"] += 1
                    # 외곽 링 채우기 (구멍이 있는 폴리곤은 첫 링이 외곽, 이후 내곽 링)
                    draw.polygon(rings[0], fill=rgb)
                    for hole in rings[1:]:
                        # 구멍 영역은 일단 비산림 처리 (이후 안쪽 폴리곤이 다시 덮어씀)
                        draw.polygon(hole, fill=(0, 0, 0))
        idx += 1
        pos = rec_end

    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT_PNG, optimize=True)
    print(f"총 폴리곤 {idx}개 중 한라산 영역 {matched}개 래스터화 완료 -> {OUT_PNG} ({OUT_PNG.stat().st_size / 1024:.1f} KB)")
    print("임상 분포:", frtp_counter.most_common(10))
    print("주요 수종 TOP 10:", species_counter.most_common(10))


if __name__ == "__main__":
    main()
