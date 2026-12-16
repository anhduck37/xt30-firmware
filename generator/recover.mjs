// Invoke FujiMod's published runtime with a locally supplied official update.
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { initialize, sdCardTools } from './package/dist/index.js';

const [model, source, destination] = process.argv.slice(2);
if (!['xt30-201', 'xt3-511'].includes(model)) throw Error('Unexpected recovery model');
await initialize({ module_or_path: await readFile(new URL('./package/pkg/fujimod_bg.wasm', import.meta.url)) });

const card = sdCardTools.build(model, await readFile(source));
try {
  await mkdir(destination);
  for (const file of card.takeFiles()) {
    try {
      if (['ffboot.bin', 'ffinit.bin'].includes(file.name)) {
        await writeFile(join(destination, file.name), file.bytes);
      }
    } finally {
      file.free();
    }
  }
} finally {
  card.free();
}
