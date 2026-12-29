#!/usr/bin/env python3
"""
1단계 적용 스크립트:
OSM 실측 한라산 정규 탐방로(성판악·관음사 정밀화 + 어리목·영실 코스 추가)를
race/hallasan/data/mountains.json 에 반영합니다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import convert_trails as ct

ROOT = Path(__file__).resolve().parent.parent
OSM_PATH = ROOT / "raw/trails/osm_hallasan_trails.json"
DATA_PATH = ROOT / "data/mountains.json"


def build_courses():
    d = json.loads(OSM_PATH.read_text(encoding="utf-8"))
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in d["elements"] if e["type"] == "node"}
    ways = {e["id"]: e for e in d["elements"] if e["type"] == "way"}
    rels = {e["id"]: e for e in d["elements"] if e["type"] == "relation"}

    def way_coords(wid: int):
        w = ways.get(wid)
        if not w:
            return []
        return [nodes[nid] for nid in w.get("nodes", []) if nid in nodes]

    def rel_chain(rid: int, reverse: bool = False):
        segs = [way_coords(m["ref"]) for m in rels[rid]["members"] if m["type"] == "way"]
        segs = [s for s in segs if len(s) >= 2]
        chain = ct.chain_segments(segs, max_gap_m=200)
        if reverse:
            chain.reverse()
        return chain

    def kw_chain(kw: str):
        segs = [way_coords(w["id"]) for w in ways.values() if kw in (w.get("tags", {}).get("name", ""))]
        segs = [s for s in segs if len(s) >= 2]
        return ct.chain_segments(segs, max_gap_m=200)

    # 1) 성판악 코스 (들머리 126.6191 -> 백록담 126.5357)
    sp_chain = rel_chain(16555366, reverse=False)
    sp_wps = ct.attach_station_labels(ct.simplify_rdp(sp_chain, 12.0), "hallasan")

    # 2) 관음사 코스 (들머리 126.5502 -> 백록담 126.5357)
    gw_chain = rel_chain(16555367, reverse=True)
    gw_wps = ct.attach_station_labels(ct.simplify_rdp(gw_chain, 12.0), "hallasan-gwaneumsa")

    # 공통 윗세오름 -> 남벽분기점 구간
    wn_chain = kw_chain("윗세-남벽")
    if wn_chain[0][0] > wn_chain[-1][0]:  # 윗세(126.5178) -> 남벽(126.5340) 순서 보장
        wn_chain.reverse()

    # 3) 어리목 코스 (어리목 126.4954 -> 윗세오름 126.5178 -> 남벽분기점 126.5340)
    er_base = kw_chain("어리목")
    if er_base[0][1] < er_base[-1][1]:  # 북쪽 어리목(33.3915) -> 남쪽 윗세(33.3621)
        er_base.reverse()
    er_chain = er_base + wn_chain[1:]
    er_wps = ct.attach_station_labels(ct.simplify_rdp(er_chain, 12.0), "hallasan-eorimok")

    # 4) 영실 코스 (영실 126.4965 -> 윗세오름 126.5178 -> 남벽분기점 126.5340)
    ys_base = kw_chain("영실")
    if ys_base[0][0] > ys_base[-1][0]:  # 서쪽 영실(126.4965) -> 동쪽 윗세(126.5178)
        ys_base.reverse()
    ys_chain = ys_base + wn_chain[1:]
    ys_wps = ct.attach_station_labels(ct.simplify_rdp(ys_chain, 12.0), "hallasan-yeongsil")

    mountains = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in mountains}

    # 기존 성판악·관음사 웨이포인트 정밀화
    by_id["hallasan"]["waypoints"] = sp_wps
    by_id["hallasan-gwaneumsa"]["waypoints"] = gw_wps

    # 어리목 코스 추가/갱신
    eorimok = json.loads(json.dumps(by_id["hallasan"]))
    eorimok.update({
        "id": "hallasan-eorimok",
        "tabLabel": "어리목 코스",
        "route": "어리목에서 윗세오름·남벽분기점까지",
        "officialKm": 6.8,
        "palette": {
            "low": "#4b6d43",
            "high": "#a8a36d",
            "rock": "#857f70",
            "forest": "#3f5b38",
            "sky": "#a7c9d4",
            "soil": "#a48366",
            "treeline": 1660,
        },
        "view": {
            "eye": [126.472, 33.398, 2120],
            "target": [126.518, 33.363, 1580],
        },
        "waypoints": er_wps,
        "source": "https://visithalla.jeju.go.kr/contents/contents.do?id=63",
    })

    # 영실 코스 추가/갱신
    yeongsil = json.loads(json.dumps(by_id["hallasan"]))
    yeongsil.update({
        "id": "hallasan-yeongsil",
        "tabLabel": "영실 코스",
        "route": "영실에서 병풍바위·윗세오름·남벽분기점까지",
        "officialKm": 5.8,
        "palette": {
            "low": "#4e7145",
            "high": "#aba56f",
            "rock": "#8a8374",
            "forest": "#415d39",
            "sky": "#a7c9d4",
            "soil": "#a48366",
            "treeline": 1650,
        },
        "view": {
            "eye": [126.472, 33.332, 2150],
            "target": [126.518, 33.361, 1600],
        },
        "waypoints": ys_wps,
        "source": "https://visithalla.jeju.go.kr/contents/contents.do?id=64",
    })

    result = [by_id["hallasan"], by_id["hallasan-gwaneumsa"], eorimok, yeongsil]
    DATA_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for m in result:
        stations = [w[2] for w in m["waypoints"] if len(w) >= 3]
        print(f"  - {m['tabLabel']} ({m['id']}): {len(m['waypoints'])}개 웨이포인트, {m['officialKm']}km | 거점: {', '.join(stations)}")


if __name__ == "__main__":
    build_courses()
