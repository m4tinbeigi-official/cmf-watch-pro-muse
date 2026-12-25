// Install loader.pkg (+ optional app) into a copy of the stock NOR using
// the upstream WP1 installer/validator, imported read-only from the
// cmf-watch-utils clone.  Usage:
//   node install-nor.mjs <nor-in> <nor-out> <loader.pkg> [app.wp2app]
import fs from 'node:fs';
import {
  validateWp1App, validateWp1Loader, wp1AppVolume, installWp1Apps,
} from '../cmf-watch-utils/emulator/web/wp1-app-storage.mjs';

const [norIn, norOut, loaderPath, appPath] = process.argv.slice(2);
if (!norIn || !norOut || !loaderPath) {
  console.error('usage: install-nor.mjs <nor-in> <nor-out> <loader.pkg> [app.wp2app]');
  process.exit(2);
}
const nor = new Uint8Array(fs.readFileSync(norIn));
const loader = new Uint8Array(fs.readFileSync(loaderPath));
validateWp1Loader(loader);
console.log(`validateWp1Loader(${loaderPath}): OK ${loader.length} bytes`);
const apps = [];
if (appPath) {
  const app = new Uint8Array(fs.readFileSync(appPath));
  validateWp1App(app);
  console.log(`validateWp1App(${appPath}): OK ${app.length} bytes`);
  apps.push(app);
}
const vol = wp1AppVolume(nor);
const out = installWp1Apps(nor, apps, loader);
fs.writeFileSync(norOut, out);
console.log(`installWp1Apps -> ${norOut} (volume start ${vol.start}, size ${vol.size})`);
// list root entries of the app volume
const volume = out.subarray(vol.start, vol.start + vol.size);
const dv = new DataView(volume.buffer, volume.byteOffset, volume.byteLength);
const sector = dv.getUint16(11, true), reserved = dv.getUint16(14, true);
const fats = volume[16], entries = dv.getUint16(17, true);
const fatSectors = dv.getUint16(22, true);
const rootStart = (reserved + fats * fatSectors) * sector;
for (let i = 0; i < entries; i++) {
  const off = rootStart + i * 32;
  if (!volume[off]) break;
  if (volume[off] === 0xe5) continue;
  console.log(' ', new TextDecoder().decode(volume.subarray(off, off + 11)),
              'size', dv.getUint32(off + 28, true),
              'cluster', dv.getUint16(off + 26, true));
}
let diffOutside = 0;
for (let i = 0; i < nor.length; i++)
  if ((i < vol.start || i >= vol.start + vol.size) && nor[i] !== out[i])
    diffOutside++;
console.log('bytes changed outside app volume:', diffOutside);
