import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { Chunk, Report, Step } from './api';

const blank = (): Step => ({ chunk_id: '', quote: '', value_text: '', applies: '' });

export default function CorrectionForm({ id, terms, onCreated }: {
  id: string; terms: Report['terms']; onCreated: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [chunks, setChunks] = useState<Chunk[]>();
  const [steps, setSteps] = useState([blank()]);
  const [key, setKey] = useState('');
  const [reason, setReason] = useState('');
  const [scheduled, setScheduled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open || chunks) return;
    const controller = new AbortController();
    api.chunks(id, controller.signal).then(setChunks).catch(err => {
      if (!controller.signal.aborted) setError(String(err.message ?? err));
    });
    return () => controller.abort();
  }, [id, open, chunks]);

  function update(index: number, field: keyof Step, value: string) {
    setSteps(items => items.map((step, i) => index === i ? { ...step, [field]: value } : step));
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const clean = steps.map(step => ({
      chunk_id: step.chunk_id, quote: step.quote.trim(), value_text: step.value_text.trim(), applies: step.applies.trim(),
    }));
    try {
      for (const step of clean) {
        const source = chunks?.find(chunk => chunk.chunk_id === step.chunk_id);
        if (!source?.text.includes(step.quote) || !step.quote.includes(step.value_text) ||
            (scheduled && (!step.applies || !step.quote.includes(step.applies)))) {
          throw new Error('Use exact wording from the selected source for each quote, value, and period.');
        }
      }
      const { chunk_id, quote, value_text } = clean[0];
      const result = await api.correct(id, {
        key, chunk_id, quote, value_text, schedule: scheduled ? clean : [], reviewer: 'reviewer',
        justification: reason.trim(),
      });
      onCreated(result.id);
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  return <details className="panel" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Create a cited correction</summary>
    <form onSubmit={submit} className="editor">
      <label>Term <select value={key} onChange={event => setKey(event.target.value)} required>
        <option value="">Select a term</option>{terms.map(term => <option key={term.term_id} value={term.term_id.split('.')[1]}>
          {term.term_id.split('.')[1].replaceAll('_', ' ')}{term.value_text ? ' · ' + term.value_text : ''}
        </option>)}
      </select></label>
      <label className="check"><input type="checkbox" checked={scheduled} onChange={event => {
        setScheduled(event.target.checked);
        if (!event.target.checked) setSteps(items => items.slice(0, 1));
      }} /> Replace a complete schedule</label>
      {!chunks && <p>Loading source passages…</p>}
      {steps.map((step, index) => <fieldset key={index}><legend>{scheduled ? 'Schedule step ' + (index + 1) : 'Source evidence'}</legend>
        <label>Source passage <select value={step.chunk_id} required onChange={event => update(index, 'chunk_id', event.target.value)}>
          <option value="">Select a passage</option>
          {chunks?.map(chunk => <option key={chunk.chunk_id} value={chunk.chunk_id}>Page {chunk.page} · {chunk.chunk_id}</option>)}
        </select></label>
        {step.chunk_id && <blockquote className="source">{chunks?.find(chunk => chunk.chunk_id === step.chunk_id)?.text}</blockquote>}
        <label>Exact quote <textarea required minLength={15} maxLength={300} value={step.quote} onChange={event => update(index, 'quote', event.target.value)} /></label>
        <label>Replacement value or clause <input required maxLength={300} value={step.value_text} onChange={event => update(index, 'value_text', event.target.value)} /></label>
        {scheduled && <label>Exact period wording <input required value={step.applies} onChange={event => update(index, 'applies', event.target.value)} /></label>}
        {index > 0 && <button type="button" onClick={() => setSteps(items => items.filter((_, i) => i !== index))}>Remove step</button>}
      </fieldset>)}
      {scheduled && <button type="button" disabled={steps.length >= 40} onClick={() => setSteps(items => [...items, blank()])}>Add schedule step</button>}
      <label>Reason <textarea value={reason} maxLength={1000} onChange={event => setReason(event.target.value)} required /></label>
      {error && <p role="alert" className="error">{error}</p>}
      <button className="primary" disabled={busy || !chunks}>{busy ? 'Submitting…' : 'Create revised review'}</button>
    </form>
  </details>;
}
