// A big city's data is split into parts so no file passes the host's 25 MB limit (see pipeline/build_city.py).
// These join the parts back. A city small enough for one file has no "parts" and loads as before.

// '/data/x.json', 3 -> ['/data/x.json', '/data/x-1.json', '/data/x-2.json']
export function partPaths(path, parts) {
  const dot = path.lastIndexOf('.');
  return Array.from({ length: Math.max(1, parts || 1) }, (_, k) => (k ? `${path.slice(0, dot)}-${k}${path.slice(dot)}` : path));
}

// Load a file and append the lists under `keys` from its other parts, in order.
export async function loadSplit(getJson, path, keys) {
  const first = await getJson(path);
  if (!(first.parts > 1)) return first;
  const rest = await Promise.all(partPaths(path, first.parts).slice(1).map(getJson));
  for (const r of rest) for (const k of keys) first[k] = first[k].concat(r[k] || []);
  delete first.parts;
  return first;
}

// Per-society details are bucketed by the number in the society id when the city is split.
export function detailsPath(cityId, sid, parts) {
  return parts > 1 ? `/data/${cityId}-details-${Number(String(sid).slice(1)) % parts}.json` : `/data/${cityId}-details.json`;
}
