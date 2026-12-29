import { build } from 'esbuild';
import { spawnSync } from 'node:child_process';
import { mkdir } from 'node:fs/promises';
await mkdir('.test-build', { recursive: true });
await build({ entryPoints: ['tests/app.test.jsx'], outfile: '.test-build/tests.mjs',
  bundle: true, platform: 'node', format: 'esm', packages: 'external',
  define: { 'import.meta.env': '{}' }, jsx: 'automatic' });
const result = spawnSync(process.execPath, [
  '--import', './tests/dom-setup.mjs', '--test', ...process.argv.slice(2), '.test-build/tests.mjs',
], { stdio: 'inherit' });
process.exitCode = result.status ?? 1;
