// City data files above the host's per-file size limit are written as numbered parts
// (<city>.part1.json, <city>.part2.json, ...). cities.json lists the part counts; these join them back.

const FILES = {
  main: ['', '.json', (a, b) => { a.societies.push(...b.societies); a.events.push(...(b.events || [])); return a; }],
  details: ['-details', '.json', (a, b) => Object.assign(a, b)],
  shapes: ['-shapes', '.geojson', (a, b) => { a.features.push(...b.features); return a; }],
};

export function partUrls(id, kind, parts) {
  const [suffix, ext] = FILES[kind];
  const n = parts?.[kind] || 1;
  if (n === 1) return [`${id}${suffix}${ext}`];
  return Array.from({ length: n }, (_, i) => `${id}${suffix}.part${i + 1}${ext}`);
}

// getJson(path) fetches one file under /data/ and returns its parsed JSON.
export async function loadCityFile(getJson, id, kind, parts) {
  const docs = await Promise.all(partUrls(id, kind, parts).map(getJson));
  return docs.reduce(FILES[kind][2]);
}
