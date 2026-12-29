#!/usr/bin/env node
/**
 * race/hallasan/data/ 폴더의 mountains.json, hallasan.u16 (및 향후 vegetation_mask.png)을
 * race/hallasan/index.html 의 globalThis.hikeFiles 에 안전하게 반영하거나(--pack),
 * 반대로 index.html 에서 data/ 폴더로 추출(--extract)합니다.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..");
const htmlPath = path.join(root, "index.html");
const dataDir = path.join(root, "data");
const mode = process.argv.includes("--extract") ? "extract" : "pack";

const html = fs.readFileSync(htmlPath, "utf8");
const marker = "globalThis.hikeFiles = ";
const startIdx = html.indexOf(marker);
if (startIdx < 0) throw new Error("globalThis.hikeFiles 를 찾을 수 없습니다.");
const lineEnd = html.indexOf("\n", startIdx);
const jsonStr = html.slice(startIdx + marker.length, lineEnd).replace(/;\s*$/, "");
const hikeFiles = JSON.parse(jsonStr);

function dataUrlToBuffer(url) {
  const comma = url.indexOf(",");
  return Buffer.from(url.slice(comma + 1), "base64");
}

function bufferToDataUrl(buf, mime) {
  return `data:${mime};base64,${buf.toString("base64")}`;
}

if (mode === "extract") {
  fs.mkdirSync(dataDir, { recursive: true });
  for (const [name, url] of Object.entries(hikeFiles)) {
    if (name.endsWith(".json") || name.endsWith(".u16")) {
      const outPath = path.join(dataDir, name);
      fs.writeFileSync(outPath, dataUrlToBuffer(url));
      console.log(`추출 완료: ${path.relative(process.cwd(), outPath)} (${fs.statSync(outPath).size} bytes)`);
    }
  }
  process.exit(0);
}

// pack mode
const mimes = {
  ".json": "application/json",
  ".u16": "application/octet-stream",
  ".png": "image/png",
};

let updated = 0;
for (const file of fs.readdirSync(dataDir)) {
  const ext = path.extname(file).toLowerCase();
  if (!mimes[ext]) continue;
  const full = path.join(dataDir, file);
  const buf = fs.readFileSync(full);
  hikeFiles[file] = bufferToDataUrl(buf, mimes[ext]);
  updated++;
  console.log(`반영: ${file} (${(buf.length / 1024).toFixed(1)} KB)`);
}

if (updated === 0) {
  console.log("data/ 폴더에 반영할 파일이 없습니다.");
  process.exit(0);
}

const newLine = `${marker}${JSON.stringify(hikeFiles)};`;
const newHtml = html.slice(0, startIdx) + newLine + html.slice(lineEnd);
fs.writeFileSync(htmlPath, newHtml, "utf8");
console.log(`업데이트 완료: ${path.relative(process.cwd(), htmlPath)} (${(newHtml.length / 1024 / 1024).toFixed(2)} MB)`);
