import React, { useEffect, useState } from 'react';
import { api, jsonReq } from '../api';
import type { JobStatus } from '../types';

type Dimension = { value: number; source: 'measured' | 'estimated' };
export type ProceduralParameters = {
  template: string; width_mm: Dimension; height_mm: Dimension; depth_mm: Dimension;
  band_mm: Dimension; stone_diameter_mm: Dimension; stone_count: number; metal_color: string; stone_color: string;
};
const initial = { width_mm: { value: 25, source: 'estimated' }, height_mm: { value: 35, source: 'estimated' }, depth_mm: { value: 1, source: 'estimated' }, band_mm: { value: 2, source: 'estimated' }, stone_diameter_mm: { value: 2, source: 'estimated' } } as Record<string, Dimension>;

export function ProceduralModelForm({ productId, disabled, onBuilt, saved }: { productId: string; disabled: boolean; saved?: ProceduralParameters; onBuilt: (job: JobStatus) => void }) {
  const [template, setTemplate] = useState('oval_pendant');
  const [dimensions, setDimensions] = useState(initial);
  const [stones, setStones] = useState(0);
  const [metal, setMetal] = useState('#C9A34E');
  const [stone, setStone] = useState('#E8EEF5');
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  function loadParameters(value: ProceduralParameters) {
    setTemplate(value.template);
    setDimensions({ width_mm: value.width_mm, height_mm: value.height_mm, depth_mm: value.depth_mm, band_mm: value.band_mm, stone_diameter_mm: value.stone_diameter_mm });
    setStones(value.stone_count); setMetal(value.metal_color); setStone(value.stone_color); setReviewed(false);
  }
  useEffect(() => { if (saved) loadParameters(saved); }, [saved]);
  async function suggest() {
    setBusy(true); setError(''); setReviewed(false);
    try {
      const draft = await api<{ supported: boolean; specification?: ProceduralParameters; reason?: string; warning?: string }>(`/products/${productId}/model/procedural/propose`, { method: 'POST' });
      if (draft.supported && draft.specification) loadParameters(draft.specification);
      setError(draft.supported ? draft.warning || 'Review all suggested values.' : draft.reason || 'No supported template found.');
    } catch (e) { setError(e instanceof Error ? e.message : 'Suggestion failed'); }
    finally { setBusy(false); }
  }
  const names: Record<string, string> = { width_mm: 'Outer width', height_mm: 'Outer height', depth_mm: 'Base thickness', band_mm: 'Hoop band at narrowest axis', stone_diameter_mm: 'Stone diameter' };
  async function build() {
    setBusy(true); setError('');
    try {
      const result = await api<JobStatus>(`/products/${productId}/model/procedural`, jsonReq({ template, ...dimensions, stone_count: template === 'hoop' ? 0 : stones, metal_color: metal, stone_color: stone, layout_reviewed: reviewed }));
      onBuilt(result);
    } catch (e) { setError(e instanceof Error ? e.message : 'Generation failed'); }
    finally { setBusy(false); }
  }
  return <details className="card">
    <summary>Build an assisted template model</summary>
    <p>Use your reference photos to choose dimensions and colors. Defaults are examples, not measurements from your photos. These templates do not reproduce irregular petals, filigree, clasps or hidden details.</p>
    <button className="secondary" disabled={busy || disabled} onClick={suggest}>Suggest template from photos</button>
    <fieldset disabled={busy || disabled} style={{ border: 0, padding: 0 }} onChange={() => setReviewed(false)}>
      <label>Shape<select value={template} onChange={e => setTemplate(e.target.value)}>
        <option value="oval_pendant">Oval pendant — solid elliptical plate</option><option value="hoop">Hoop — elliptical opening</option>
      </select></label>
      {Object.keys(dimensions).filter(key => key !== 'band_mm' || template === 'hoop').filter(key => key !== 'stone_diameter_mm' || (template !== 'hoop' && stones > 0)).map(key => <div className="controls" key={key}>
        <label>{names[key]} (mm)<input type="number" min="0.01" max="300" step="0.1" value={dimensions[key].value} onChange={e => setDimensions({ ...dimensions, [key]: { ...dimensions[key], value: Number(e.target.value) } })} /></label>
        <label>Source<select value={dimensions[key].source} onChange={e => setDimensions({ ...dimensions, [key]: { ...dimensions[key], source: e.target.value as Dimension['source'] } })}>
          <option value="estimated">Estimated</option><option value="measured">Measured by me</option>
        </select></label>
      </div>)}
      {template !== 'hoop' && <label>Stone count — evenly spaced oval arrangement<input type="number" min="0" max="80" step="1" value={stones} onChange={e => setStones(Number(e.target.value))} /></label>}
      <label>Metal appearance<input type="color" value={metal} onChange={e => setMetal(e.target.value)} /></label>
      {template !== 'hoop' && stones > 0 && <label>Stone appearance<input type="color" value={stone} onChange={e => setStone(e.target.value)} /></label>}
    </fieldset>
    <label><input type="checkbox" checked={reviewed} disabled={busy || disabled} onChange={e => setReviewed(e.target.checked)} /> I checked the dimensions, colors and regular layout against my photos. I understand this is an approximation.</label>
    <button className="secondary" disabled={disabled || busy || !reviewed} onClick={build}>{busy ? 'Submitting…' : 'Generate template preview'}</button>
    {error && <p role="alert">{error}</p>}
  </details>;
}
