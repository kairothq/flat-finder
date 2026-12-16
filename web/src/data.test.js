import { expect, it } from 'vitest';
import { loadCityFile, partUrls } from './data.js';

it('uses the single file when a city has no parts', () => {
  expect(partUrls('gurgaon', 'main', undefined)).toEqual(['gurgaon.json']);
  expect(partUrls('gurgaon', 'shapes', { main: 3 })).toEqual(['gurgaon-shapes.geojson']);
});

it('joins split parts back in order', async () => {
  const files = {
    'blr.part1.json': { city: { id: 'blr' }, societies: [{ id: 1 }], events: [] },
    'blr.part2.json': { societies: [{ id: 2 }], events: [{ sid: 2 }] },
    'blr-details.part1.json': { 1: { a: 1 } },
    'blr-details.part2.json': { 2: { a: 2 } },
  };
  const get = async (p) => structuredClone(files[p]);
  const parts = { main: 2, details: 2 };
  const city = await loadCityFile(get, 'blr', 'main', parts);
  expect(city.city.id).toBe('blr');
  expect(city.societies.map((s) => s.id)).toEqual([1, 2]);
  expect(city.events).toEqual([{ sid: 2 }]);
  expect(await loadCityFile(get, 'blr', 'details', parts)).toEqual({ 1: { a: 1 }, 2: { a: 2 } });
});
