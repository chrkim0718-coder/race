#!/usr/bin/env python3
"""
2단계 변환 스크립트:
AWS Mapzen Terrarium 고해상도 DEM 타일(Zoom 13, ~15m/px)을 받아
한라산 영역(126.481~126.650, 33.318~33.423)을 513x513 정밀 hallasan.u16으로 생성합니다.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import urllib.request
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
TILE_DIR = ROOT / "raw/dem/terrarium_z13"
OUT_U16 = ROOT / "data/hallasan.u16"
MOUNTAINS_JSON = ROOT / "data/mountains.json"

WEST, SOUTH, EAST, NORTH = 126.481, 33.318, 126.650, 33.423
ZOOM = 13
GRID = 513


def lonlat_to_tile_xy(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2**z
    x = (lon + 180.0) / 360.0 * n
    lat_rad = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return x, y


def tile_bounds():
    x0, y0 = lonlat_to_tile_xy(WEST, NORTH, ZOOM)
    x1, y1 = lonlat_to_tile_xy(EAST, SOUTH, ZOOM)
    return int(math.floor(x0)), int(math.floor(y0)), int(math.floor(x1)), int(math.floor(y1))


def download_tiles():
    TILE_DIR.mkdir(parents=True, exist_ok=True)
    tx0, ty0, tx1, ty1 = tile_bounds()
    total = (tx1 - tx0 + 1) * (ty1 - ty0 + 1)
    done = 0
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            out = TILE_DIR / f"{ZOOM}_{tx}_{ty}.png"
            if not out.exists() or out.stat().st_size == 0:
                url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{ZOOM}/{tx}/{ty}.png"
                req = urllib.request.Request(url, headers={"User-Agent": "HallasanHikeProject/1.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    out.write_bytes(resp.read())
            done += 1
    print(f"Terrarium Z{ZOOM} 타일 {done}/{total}개 다운로드 완료 ({TILE_DIR})")


def build_u16():
    tx0, ty0, tx1, ty1 = tile_bounds()
    cols = tx1 - tx0 + 1
    rows = ty1 - ty0 + 1
    mosaic = Image.new("RGB", (cols * 256, rows * 256))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            p = TILE_DIR / f"{ZOOM}_{tx}_{ty}.png"
            tile = Image.open(p).convert("RGB")
            mosaic.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))

    px_data = mosaic.load()
    mw, mh = mosaic.size

    def sample_elev(px: float, py: float) -> float:
        px = max(0.0, min(mw - 1.0001, px))
        py = max(0.0, min(mh - 1.0001, py))
        x0 = int(px)
        y0 = int(py)
        fx = px - x0
        fy = py - y0

        def h_at(ix: int, iy: int) -> float:
            r, g, b = px_data[ix, iy]
            return (r * 256.0 + g + b / 256.0) - 32768.0

        h00 = h_at(x0, y0)
        h10 = h_at(x0 + 1, y0)
        h01 = h_at(x0, y0 + 1)
        h11 = h_at(x0 + 1, y0 + 1)
        return (h00 * (1 - fx) + h10 * fx) * (1 - fy) + (h01 * (1 - fx) + h11 * fx) * fy

    buf = bytearray(GRID * GRID * 2)
    min_h, max_h = 1e9, -1e9
    idx = 0
    for r in range(GRID):
        lat = NORTH - (r / (GRID - 1)) * (NORTH - SOUTH)
        for c in range(GRID):
            lon = WEST + (c / (GRID - 1)) * (EAST - WEST)
            ftx, fty = lonlat_to_tile_xy(lon, lat, ZOOM)
            elev = sample_elev((ftx - tx0) * 256.0, (fty - ty0) * 256.0)
            h_int = max(0, min(65535, int(round(elev))))
            if h_int < min_h:
                min_h = h_int
            if h_int > max_h:
                max_h = h_int
            struct.pack_into("<H", buf, idx, h_int)
            idx += 2

    OUT_U16.write_bytes(buf)
    print(f"생성 완료: {OUT_U16} ({GRID}x{GRID}, {len(buf)/1024:.1f} KB, 고도 범위 {min_h}m ~ {max_h}m)")

    mountains = json.loads(MOUNTAINS_JSON.read_text(encoding="utf-8"))
    for m in mountains:
        m["grid"] = GRID
    MOUNTAINS_JSON.write_text(json.dumps(mountains, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"mountains.json grid -> {GRID} 갱신 완료")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-only", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    args = ap.parse_args()
    if args.download_only:
        download_tiles()
    elif args.build_only:
        build_u16()
    else:
        download_tiles()
        build_u16()


if __name__ == "__main__":
    main()
