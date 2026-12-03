import { cpSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

const root = fileURLToPath(new URL('..', import.meta.url));
const source = resolve(root, 'node_modules/pdfjs-dist');
const destination = resolve(root, 'public/pdfjs');
mkdirSync(destination, { recursive: true });
for (const folder of ['cmaps', 'standard_fonts', 'wasm', 'iccs', 'web/images']) {
  cpSync(resolve(source, folder), resolve(destination, folder), { recursive: true });
}
cpSync(resolve(source, 'LICENSE'), resolve(destination, 'LICENSE'));
console.log('PDF.js fonts, character maps and image decoders prepared locally.');
