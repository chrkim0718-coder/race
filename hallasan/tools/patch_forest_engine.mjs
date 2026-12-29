#!/usr/bin/env node
/**
 * race/hallasan/index.html 내부의 terrain.js, forest.js 모듈에
 * 산림청 2025년 임상도(1:5,000) 식생 마스크(vegetation_mask.png) 연동을 적용합니다.
 * (멱등성 보장: 이미 패치된 경우 중복 적용하지 않습니다.)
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

const origLine = lines[lineIdx];
const loader = new Function(origLine + "; return { paths, sources, rewrites };");
const { paths, sources, rewrites } = loader();

const tIdx = paths.indexOf("terrain.js");
const fIdx = paths.indexOf("forest.js");
if (tIdx < 0 || fIdx < 0) throw new Error("terrain.js 또는 forest.js 를 찾을 수 없습니다.");

let terrainSrc = sources[tIdx];
let forestSrc = sources[fIdx];

// 1) terrain.js: load vegetation_mask.png in loadTerrain()
if (!terrainSrc.includes("vegSample")) {
  const targetReturn = "  return {spec,n,height,pos,width,depth,path,stations,point,length,divisions};";
  if (!terrainSrc.includes(targetReturn)) {
    throw new Error("terrain.js return 구문을 찾을 수 없습니다.");
  }
  const vegLoaderSnippet = `  // 산림청 2025년 임상도(1:5,000) 식생 마스크 로드 (R=수종, G=밀도, B=임분고*10)
  let vegSample = null;
  try {
    const vegSrc = globalThis.hikeFiles?.['vegetation_mask.png'] ?? new URL('./data/vegetation_mask.png', import.meta.url).href;
    const img = await new Promise((resolve, reject) => {
      const im = new Image();
      im.crossOrigin = 'anonymous';
      im.onload = () => resolve(im);
      im.onerror = reject;
      im.src = vegSrc;
    });
    const vc = document.createElement('canvas');
    vc.width = img.naturalWidth || 512;
    vc.height = img.naturalHeight || 512;
    const vctx = vc.getContext('2d', { willReadFrequently: true });
    vctx.drawImage(img, 0, 0, vc.width, vc.height);
    const vdata = vctx.getImageData(0, 0, vc.width, vc.height).data;
    const vw = vc.width, vh = vc.height;
    vegSample = (x, z) => {
      const px = Math.max(0, Math.min(vw - 1, Math.round((x / width + 0.5) * (vw - 1))));
      const py = Math.max(0, Math.min(vh - 1, Math.round((z / depth + 0.5) * (vh - 1))));
      const k = (py * vw + px) * 4;
      return { type: vdata[k], density: vdata[k + 1] / 255, heightM: vdata[k + 2] / 10 };
    };
  } catch { /* 마스크 없으면 고도 기반 폴백 */ }
  return {spec,n,height,pos,width,depth,path,stations,point,length,divisions,vegSample};`;
  terrainSrc = terrainSrc.replace(targetReturn, vegLoaderSnippet);

  // Destructure vegSample in mountainScene
  const sceneHead = "  const {n,width,depth,height,path,divisions,spec} = t;";
  if (!terrainSrc.includes(sceneHead)) throw new Error("mountainScene 헤더를 찾을 수 없습니다.");
  terrainSrc = terrainSrc.replace(
    sceneHead,
    "  const {n,width,depth,height,path,divisions,spec,vegSample} = t;"
  );

  // Use vegSample in primary trailside tree placement
  const treePush1 = `    if(y < colors.treeline - size*2.4 && slope<.66 && Math.abs(offset) > halfW + 1.9 &&
        Math.sin(x*.019)*Math.cos(z*.011)+rnd() > densityGate) {
      trees.push({x,y,z,size,yaw});
    }`;
  if (!terrainSrc.includes(treePush1)) throw new Error("terrain.js treePush1 패턴을 찾을 수 없습니다.");
  terrainSrc = terrainSrc.replace(
    treePush1,
    `    const veg = vegSample ? vegSample(x, z) : null;
    const vegAllow = !veg || (veg.type > 0 ? rnd() < Math.min(1, veg.density * 1.18 + 0.12) : rnd() < 0.06);
    const adjSize = (veg && veg.type > 0 && veg.heightM >= 2.5)
      ? clamp(veg.heightM * (0.74 + rnd() * 0.48), 4.8, 22.0) * (1 - subalpine * .25)
      : size;
    if(vegAllow && y < colors.treeline - adjSize*1.9 && slope<.66 && Math.abs(offset) > halfW + 1.9 &&
        Math.sin(x*.019)*Math.cos(z*.011)+rnd() > densityGate) {
      trees.push({x,y,z,size:adjSize,yaw,vegType:veg ? veg.type : -1});
    }`
  );

  // Use vegSample in surrounding distant slopes
  const treePush2 = `    if(y < colors.treeline - 20){
      trees.push({ x, y, z, size: 8.5 + rnd() * 11.5, yaw: rnd() * Math.PI * 2 });
    }`;
  if (terrainSrc.includes(treePush2)) {
    terrainSrc = terrainSrc.replace(
      treePush2,
      `    const veg = vegSample ? vegSample(x, z) : null;
    if(y < colors.treeline - 20 && (!veg || veg.type > 0 || rnd() < 0.08)){
      const s2 = (veg && veg.type > 0 && veg.heightM >= 3) ? clamp(veg.heightM * (0.8 + rnd() * 0.45), 6, 22) : (8.5 + rnd() * 11.5);
      trees.push({ x, y, z, size: s2, yaw: rnd() * Math.PI * 2, vegType: veg ? veg.type : -1 });
    }`
    );
  }

  const treePush3 = `    if(y < colors.treeline - 35){
      trees.push({ x, y, z, size: (9.5 + rnd() * 10.5) * (1 - subalpine * .45), yaw: rnd() * Math.PI * 2 });
    }`;
  if (terrainSrc.includes(treePush3)) {
    terrainSrc = terrainSrc.replace(
      treePush3,
      `    const veg = vegSample ? vegSample(x, z) : null;
    if(y < colors.treeline - 35 && (!veg || veg.type > 0 || rnd() < 0.08)){
      const s3 = (veg && veg.type > 0 && veg.heightM >= 3) ? clamp(veg.heightM * (0.82 + rnd() * 0.45), 6, 22) : (9.5 + rnd() * 10.5) * (1 - subalpine * .45);
      trees.push({ x, y, z, size: s3, yaw: rnd() * Math.PI * 2, vegType: veg ? veg.type : -1 });
    }`
    );
  }

  console.log("terrain.js 패치 완료 (산림청 임상도 vegSample 연동)");
} else {
  console.log("terrain.js 이미 패치됨");
}

// 2) forest.js: use tree.vegType from 산림청 임상도 when present
if (!forestSrc.includes("tree.vegType")) {
  const targetFilter = `      let targetIdx;
      if (tree.y < 970) {`;
  if (!forestSrc.includes(targetFilter)) {
    throw new Error("forest.js 수종 분기 구문을 찾을 수 없습니다.");
  }
  const vegBranch = `      let targetIdx;
      if (tree.vegType > 0) {
        // 산림청 2025년 임상도(1:5,000) 실측 수종 반영
        if (tree.vegType <= 75) {
          // 삼나무·소나무·곰솔·편백 침엽수림
          targetIdx = (s > 0.16) ? 0 : 1;
        } else if (tree.vegType <= 125) {
          // 구상나무 아한대 침엽수
          targetIdx = (index % 2);
        } else if (tree.vegType <= 180) {
          // 침활혼효림
          targetIdx = (s < 0.50) ? (index % 2) : (2 + (index % 2));
        } else {
          // 활엽수림 (참나무·서어나무·상록활엽수)
          targetIdx = (s < 0.90) ? (2 + (index % 2)) : 1;
        }
      } else if (tree.y < 970) {`;
  forestSrc = forestSrc.replace(targetFilter, vegBranch);
  console.log("forest.js 패치 완료 (실측 수종 분류 연동)");
} else {
  console.log("forest.js 이미 패치됨");
}

sources[tIdx] = terrainSrc;
sources[fIdx] = forestSrc;

const newBundleLine = `const paths = ${JSON.stringify(paths)}, sources = ${JSON.stringify(sources)}, rewrites = ${JSON.stringify(rewrites)};`;
lines[lineIdx] = newBundleLine;
fs.writeFileSync(htmlPath, lines.join("\n"), "utf8");
console.log("race/hallasan/index.html 저장 완료");
