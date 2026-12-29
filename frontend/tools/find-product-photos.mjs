import { appendFile, readFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { imageFor } from '../src/services/product-images.js';

async function searchImages(query, stockCode) {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const response = await fetch(`https://serpapi.com/search.json?${query}`, {
      signal: AbortSignal.timeout(30_000),
    }).catch(() => null);
    if (response?.ok) {
      const result = await response.json().catch(() => null);
      if (result?.error) throw new Error(`Image search provider reported an error at ${stockCode}.`);
      if (result) return result;
    }

    const reason = response?.ok ? 'incomplete API response' : response?.status ?? 'network error';
    const retryable = !response || response.ok || response.status >= 500;
    if (!retryable || attempt === 3) {
      throw new Error(`Image search stopped at ${stockCode} (${reason}). Saved products will be skipped on restart.`);
    }
    if (response?.body && !response.bodyUsed) await response.body.cancel().catch(() => {});
    console.log(`Retrying ${stockCode} (${reason}), attempt ${attempt + 1}/3.`);
    await delay(attempt * 2000);
  }
}

const catalog = new URL('../src/demo/dataset-products.json', import.meta.url);
const output = new URL('../product-photo-candidates.jsonl', import.meta.url);
const { rows } = JSON.parse(await readFile(catalog, 'utf8'));
const completed = new Set(await readFile(output, 'utf8')
  .then(data => data.split('\n').filter(Boolean).map(line => JSON.parse(line).stock_code))
  .catch(error => {
    if (error.code === 'ENOENT') return [];
    throw error;
  }));

const pending = rows.filter(([stock_code, description]) =>
  !completed.has(stock_code) && !imageFor({ stock_code, description }) && description?.trim());
const limit = Number(process.argv[2] ?? pending.length);
const missingDescriptions = rows.filter(([, description]) => !description?.trim()).length;
if (missingDescriptions) console.log(`${missingDescriptions} products have no description in the source catalog.`);
if (!Number.isSafeInteger(limit) || limit < 0) throw new Error('Expected a nonnegative search limit.');

const key = process.env.SERPAPI_API_KEY;
if (limit && pending.length && !key) {
  console.error(`${pending.length} products are ready to search. Set SERPAPI_API_KEY in this terminal.`);
  process.exitCode = 1;
} else {
  const batch = pending.slice(0, limit);
  if (batch.length) console.log(`Searching ${batch.length} products in Google Images…`);
  for (const [index, [stock_code, description]] of batch.entries()) {
    const query = new URLSearchParams({
      engine: 'google_images',
      q: description,
      api_key: key,
      hl: 'en',
      gl: 'uk',
    });
    const result = await searchImages(query, stock_code);
    const candidates = (result.images_results ?? [])
      .filter(item => item.original?.startsWith('https://') && item.link?.startsWith('https://'))
      .slice(0, 5)
      .map(item => ({ title: item.title, photo: item.original, source: item.link }));
    await appendFile(output, JSON.stringify({ stock_code, description, candidates }) + '\n');
    completed.add(stock_code);
    console.log(`${index + 1}/${batch.length} · ${stock_code} · ${candidates.length} candidates`);
  }
  console.log(`Candidates saved for ${completed.size} products. ${pending.length - Math.min(limit, pending.length)} searchable products remain.`);
}
