import { describe, expect, it } from 'vitest';
import { detailsPath, loadSplit, partPaths } from './citydata.js';

describe('city data parts', () => {
  it('names the parts after the first file', () => {
    expect(partPaths('/data/hyderabad.json', 3)).toEqual(['/data/hyderabad.json', '/data/hyderabad-1.json', '/data/hyderabad-2.json']);
    expect(partPaths('/data/hyderabad-shapes.geojson', 2)).toEqual(['/data/hyderabad-shapes.geojson', '/data/hyderabad-shapes-1.geojson']);
    expect(partPaths('/data/gurgaon.json', undefined)).toEqual(['/data/gurgaon.json']);
  });

  it('joins the lists from every part in order', async () => {
    const files = {
      '/data/x.json': { city: { id: 'x' }, parts: 3, societies: [1, 2], events: ['a'] },
      '/data/x-1.json': { societies: [3], events: [] },
      '/data/x-2.json': { societies: [], events: ['b'] },
    };
    const d = await loadSplit(async (p) => structuredClone(files[p]), '/data/x.json', ['societies', 'events']);
    expect(d).toEqual({ city: { id: 'x' }, societies: [1, 2, 3], events: ['a', 'b'] });
  });

  it('loads a one-file city with a single request', async () => {
    const asked = [];
    const d = await loadSplit(async (p) => (asked.push(p), { societies: [1] }), '/data/g.json', ['societies']);
    expect(d.societies).toEqual([1]);
    expect(asked).toEqual(['/data/g.json']);
  });

  it('finds the details bucket from the society id', () => {
    expect(detailsPath('gurgaon', 's5023849', undefined)).toBe('/data/gurgaon-details.json');
    expect(detailsPath('hyderabad', 's5023849', 4)).toBe('/data/hyderabad-details-1.json');
  });
});
