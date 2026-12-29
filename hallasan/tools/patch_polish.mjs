#!/usr/bin/env node
/**
 * 2차 체감 품질 업그레이드 패치:
 * 1) app.js: 어리목·영실 완주 시 '남벽분기점' 문구 및 어리목↔영실 종주 하산 연결
 * 2) terrain.js: 513x513 원경 지형 색상에 2025년 산림청 임상도(침엽/활엽/혼효/초지) 반영
 * 3) terrain.js: 드론·능선 원경 시야를 위해 550m~2,400m 원거리 사면 숲 3,600그루 추가 (임상도 기반)
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const htmlPath = path.resolve(__dirname, "..", "index.html");

const html = fs.readFileSync(htmlPath, "utf8");
const lines = html.split("\n");
const lineIdx = lines.findIndex((l) => l.startsWith('const paths = ["vendor/three.core.js"'));
if (lineIdx < 0) throw new Error("JS 번들 라인을 찾을 수 없습니다.");

const { paths, sources, rewrites } = new Function(lines[lineIdx] + "; return { paths, sources, rewrites };")();

const tIdx = paths.indexOf("terrain.js");
const aIdx = paths.indexOf("app.js");
let terrainSrc = sources[tIdx];
let appSrc = sources[aIdx];

// 1) app.js: 어리목/영실 완주 팝업 문구 & 종주 하산 연결
if (!appSrc.includes("hallasan-eorimok")) {
  const finishBlock = `      if (display.descendOther) {
        const isGw = current?.id === 'hallasan-gwaneumsa';
        display.descendOther.textContent = isGw ? '성판악으로 하산 (종주)' : '관음사로 하산 (종주)';
      }`;
  if (!appSrc.includes(finishBlock)) throw new Error("app.js finishBlock 패턴을 찾을 수 없습니다.");
  appSrc = appSrc.replace(
    finishBlock,
    `      const isWest = current?.id === 'hallasan-eorimok' || current?.id === 'hallasan-yeongsil';
      const finH2 = display.finish?.querySelector('h2');
      const finDesc = display.finish?.querySelectorAll('p')[1];
      if (finH2) finH2.textContent = isWest ? '남벽분기점에 도착했습니다' : '백록담 정상에 도착했습니다';
      if (finDesc) finDesc.textContent = isWest
        ? '창을 닫고 남벽분기점과 윗세오름·선작지왓 고원 주변을 자유롭게 돌아다니며 구경할 수 있습니다.'
        : '창을 닫고 백록담 분화구와 능선 주변을 자유롭게 돌아다니며 구경할 수 있습니다.';
      if (display.descendOther) {
        const labels = {
          'hallasan': '관음사로 하산 (종주)',
          'hallasan-gwaneumsa': '성판악으로 하산 (종주)',
          'hallasan-eorimok': '영실로 하산 (종주)',
          'hallasan-yeongsil': '어리목으로 하산 (종주)'
        };
        display.descendOther.textContent = labels[current?.id] || '관음사로 하산 (종주)';
      }`
  );

  const descendTarget = `  const targetId = current?.id === 'hallasan-gwaneumsa' ? 'hallasan' : 'hallasan-gwaneumsa';`;
  if (!appSrc.includes(descendTarget)) throw new Error("app.js descendTarget 패턴을 찾을 수 없습니다.");
  appSrc = appSrc.replace(
    descendTarget,
    `  const pairMap = { 'hallasan': 'hallasan-gwaneumsa', 'hallasan-gwaneumsa': 'hallasan', 'hallasan-eorimok': 'hallasan-yeongsil', 'hallasan-yeongsil': 'hallasan-eorimok' };
  const targetId = pairMap[current?.id] || 'hallasan-gwaneumsa';`
  );
  console.log("app.js 패치 완료 (어리목↔영실 종주 하산 & 남벽분기점 완주 문구)");
} else {
  console.log("app.js 이미 패치됨");
}

// 2) terrain.js: groundBiomeColor에 2025 임상도 실측 수종/초지 색상 반영
if (!terrainSrc.includes("coniferGround")) {
  const biomeTarget = `  function groundBiomeColor(x, z, h, target) {
    const slope = Math.hypot(height(x+18,z)-height(x-18,z),height(x,z+18)-height(x,z-18))/36;
    const ripple=(Math.sin(x*.004+Math.cos(z*.007)*1.7)*Math.cos(z*.006)+Math.sin(x*.026-z*.017)*.42)*.085;
    const strata=Math.sin(h*.14+x*.012-z*.011)*.07;
    target.copy(low).lerp(high,clamp((h-colors.treeline*.72)/(colors.treeline*.38)+ripple,0,1));
    target.lerp(rock,clamp((slope-.18)*1.8 + ripple + strata,0,.88));
    if(slope > 0.34 || h > 1720){
      target.lerp(cliffDark, clamp((slope-.30)*1.6 + smoothstep(1720,1920,h)*.44, 0, .65));
    }
    target.lerp(earthTint,.16).multiplyScalar(1.26+ripple+strata+.10*Math.sin(x*.0008+z*.0024));
    return target;
  }`;
  if (!terrainSrc.includes(biomeTarget)) throw new Error("terrain.js groundBiomeColor 패턴을 찾을 수 없습니다.");
  terrainSrc = terrainSrc.replace(
    biomeTarget,
    `  const coniferGround = new T.Color('#27432c'), broadleafGround = new T.Color('#426636'), meadowGround = new T.Color('#8c8b5e');
  function groundBiomeColor(x, z, h, target) {
    const slope = Math.hypot(height(x+18,z)-height(x-18,z),height(x,z+18)-height(x,z-18))/36;
    const ripple=(Math.sin(x*.004+Math.cos(z*.007)*1.7)*Math.cos(z*.006)+Math.sin(x*.026-z*.017)*.42)*.085;
    const strata=Math.sin(h*.14+x*.012-z*.011)*.07;
    target.copy(low).lerp(high,clamp((h-colors.treeline*.72)/(colors.treeline*.38)+ripple,0,1));
    if (vegSample) {
      const vg = vegSample(x, z);
      if (vg.type === 0) {
        target.lerp(meadowGround, clamp(0.45 + smoothstep(1250, 1750, h) * 0.32, 0, 0.78));
      } else if (vg.type <= 125) {
        target.lerp(coniferGround, 0.52 * clamp(vg.density + 0.25, 0.3, 1));
      } else if (vg.type >= 180) {
        target.lerp(broadleafGround, 0.42 * clamp(vg.density + 0.2, 0.3, 1));
      }
    }
    target.lerp(rock,clamp((slope-.18)*1.8 + ripple + strata,0,.88));
    if(slope > 0.34 || h > 1720){
      target.lerp(cliffDark, clamp((slope-.30)*1.6 + smoothstep(1720,1920,h)*.44, 0, .65));
    }
    target.lerp(earthTint,.16).multiplyScalar(1.26+ripple+strata+.10*Math.sin(x*.0008+z*.0024));
    return target;
  }`
  );
  console.log("terrain.js 패치 완료 (513x513 원경 지형에 2025 임상도 색상 반영)");
} else {
  console.log("terrain.js groundBiomeColor 이미 패치됨");
}

// 3) terrain.js: 원경(550m~2,400m) 사면 숲 3,600그루 추가 (임상도 기반)
if (!terrainSrc.includes("farSlopeForest")) {
  const sasaAnchor = "  // Dense Jeju Sasa (제주 조릿대) green carpet + fallen mossy logs flanking both sides of the forest trail (<1520m)";
  if (!terrainSrc.includes(sasaAnchor)) throw new Error("terrain.js sasaAnchor를 찾을 수 없습니다.");
  const farSlopeForest = `  // farSlopeForest: 드론·능선 원경 시야용 광역 사면 숲 (550m~2,400m, 산림청 2025 임상도 기반)
  for (let i = 0; i < 3600; i++) {
    const j = Math.min(divisions - 1, Math.floor(rnd() * divisions));
    const a = path[j], b = path[j + 1], angle = Math.atan2(b.z - a.z, b.x - a.x) + Math.PI / 2;
    const offset = (540 + rnd() ** 0.85 * 1900) * (rnd() < 0.5 ? -1 : 1);
    const x = a.x + Math.cos(angle) * offset, z = a.z + Math.sin(angle) * offset;
    if (Math.abs(x) > width * 0.48 || Math.abs(z) > depth * 0.48) continue;
    const y = height(x, z);
    if (y >= colors.treeline - 25) continue;
    const veg = vegSample ? vegSample(x, z) : null;
    if (veg && veg.type === 0) continue; // 실제 임상도상 초지·화구벽·비산림은 비워둠
    const hScale = (veg && veg.heightM >= 3) ? clamp(veg.heightM * (0.9 + rnd() * 0.45), 8, 23) : (11 + rnd() * 10);
    trees.push({ x, y, z, size: hScale, yaw: rnd() * Math.PI * 2, vegType: veg ? veg.type : -1 });
  }

  ` + sasaAnchor;
  terrainSrc = terrainSrc.replace(sasaAnchor, farSlopeForest);
  console.log("terrain.js 패치 완료 (원경 광역 사면 숲 3,600그루 추가)");
} else {
  console.log("terrain.js farSlopeForest 이미 패치됨");
}

sources[tIdx] = terrainSrc;
sources[aIdx] = appSrc;
lines[lineIdx] = `const paths = ${JSON.stringify(paths)}, sources = ${JSON.stringify(sources)}, rewrites = ${JSON.stringify(rewrites)};`;
fs.writeFileSync(htmlPath, lines.join("\n"), "utf8");
console.log("race/hallasan/index.html 저장 완료");
