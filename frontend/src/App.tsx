import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { Citation, Job, Report, Review } from './api';
import CorrectionForm from './CorrectionForm';

const label = (value: string) => value.replaceAll('_', ' ');
const message = (error: unknown) => error instanceof Error ? error.message : String(error);
const pending = (status?: string) => status === 'queued' || status === 'running';

function Evidence({ citations }: { citations: Citation[] }) {
  return citations.map((item, index) => <figure key={item.chunk_id + index}>
    <figcaption>Page {item.page} · {item.chunk_id}</figcaption><blockquote>{item.quote}</blockquote>
  </figure>);
}

function Findings({ report }: { report: Report }) {
  const [filter, setFilter] = useState('all');
  const rules = new Map(report.policy.rules.map(rule => [rule.id, rule.title]));
  const counts = report.summary ?? {};
  const findings = report.rule_results.filter(rule => filter === 'all' || rule.verdict === filter);
  return <>
    <div className="stats">{['pass', 'fail', 'needs_human_review'].map(key =>
      <button className={'stat ' + key} key={key} aria-pressed={filter === key} onClick={() => setFilter(filter === key ? 'all' : key)}>
        <strong>{counts[key] ?? report.rule_results.filter(rule => rule.verdict === key).length}</strong>
        <span>{label(key)}</span>
      </button>)}</div>
    {report.executive_summary && <section className="panel summary">
      <h2>{label(report.executive_summary.recommendation)}</h2>
      <p>{report.executive_summary.narrative}</p>
      {report.executive_summary.cap_reason && <small>{report.executive_summary.cap_reason}</small>}
    </section>}
    {!!report.review_queue?.length && <details className="panel"><summary>Review queue ({report.review_queue.length})</summary>
      <ul>{report.review_queue.map((item, index) => <li key={index}><b>{item.target_ref}</b> · Tier {item.tier} · {item.reason}</li>)}</ul>
    </details>}
    {!!report.risk_register?.length && <details className="panel"><summary>Risk register ({report.risk_register.length})</summary>
      {report.risk_register.map(risk => <article key={risk.risk_id}><h3>{risk.title}</h3>
        <p>{risk.priority} · {risk.score}/25 · {risk.description}</p><Evidence citations={risk.evidence} /></article>)}
    </details>}
    <div className="heading"><h2>Policy findings</h2>
      <label>Filter <select value={filter} onChange={event => setFilter(event.target.value)}>
        {['all', 'pass', 'fail', 'needs_human_review'].map(item => <option key={item} value={item}>{label(item)}</option>)}
      </select></label>
    </div>
    {findings.map(rule => <details key={rule.rule_id} className="panel finding">
      <summary><span><small>{rule.rule_id}</small> {rules.get(rule.rule_id) ?? rule.rule_id}</span>
        <span className={'badge ' + rule.verdict}>{label(rule.verdict)}</span></summary>
      <p>{rule.rationale}</p><Evidence citations={rule.evidence} />
    </details>)}
    {!findings.length && <p>No findings match this filter.</p>}
  </>;
}

export default function App({initial}: {initial?: string}) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | undefined>(initial);
  const [entry, setEntry] = useState<{ id: string; value: Review }>();
  const [pdf, setPdf] = useState<File>();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const current = entry?.id === selected ? entry?.value : undefined;

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const [history, review] = await Promise.all([api.history(controller.signal), selected ? api.review(selected, controller.signal) : undefined]);
        if (controller.signal.aborted) return;
        setJobs(history);
        if (selected && review) setEntry({ id: selected, value: review });
        if (pending(review?.status) || history.some(job => pending(job.status))) timer = setTimeout(load, 2500);
      } catch (err) {
        if (!controller.signal.aborted) setError(message(err));
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [selected, refresh]);

  function select(id: string) { setSelected(id); setNote(''); setError(''); }
  async function act(name: string, callback: () => Promise<void>) {
    setBusy(name); setError('');
    try { await callback(); setRefresh(value => value + 1); }
    catch (err) { setError(message(err)); }
    finally { setBusy(''); }
  }
  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pdf) return;
    if (pdf.size > 10 * 1024 * 1024) { setError('Choose a PDF smaller than 10 MB.'); return; }
    void act('upload', async () => select((await api.upload(pdf)).id));
  }
  function download() {
    if (!current) return;
    const anchor = document.createElement('a');
    const url = URL.createObjectURL(new Blob([JSON.stringify(current, null, 2)], { type: 'application/json' }));
    anchor.href = url; anchor.download = 'dealer-' + selected + '.json'; anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <div className="workspace">
    <aside>
      <div className="brand"><span className="mark">D</span><div><b>Dealer</b><small>Credit review</small></div></div>
      <form className="upload" onSubmit={upload}>
        <label htmlFor="pdf">Agreement PDF</label>
        <input id="pdf" type="file" accept=".pdf,application/pdf" onChange={event => setPdf(event.target.files?.[0])} required />
        <button className="primary" disabled={!!busy}>{busy === 'upload' ? 'Uploading…' : 'Start review'}</button>
      </form>
      <div className="heading"><h2>Review history</h2><button className="quiet" onClick={() => { setError(''); setRefresh(x => x + 1); }}>Refresh</button></div>
      <nav aria-label="Review history">{jobs.map(job => <button key={job.id} disabled={!!busy}
        aria-current={selected === job.id ? 'true' : undefined} onClick={() => select(job.id)}>
        <span>{job.id.slice(0, 8)}<small>{new Date(job.created).toLocaleString()}</small></span>
        <span className={'badge ' + job.status}>{label(job.status)}</span>
      </button>)}</nav>
      {!jobs.length && <small>Uploaded agreements appear here.</small>}
    </aside>
    <main>
      <header><div><p className="eyebrow">Review workspace</p><h1>{selected ? 'Review ' + selected.slice(0, 8) : 'Agreement reviews'}</h1></div>
        {current?.report && <button onClick={download}>Download report</button>}</header>
      {error && <p className="error" role="alert">{error}</p>}
      {!current?.report && <section className="panel empty" aria-live="polite">
        <h2>{current ? label(current.status) : selected ? 'Loading review…' : 'Ready for a review'}</h2>
        <p>{current?.error || (current ? 'Status updates while the worker processes this agreement.' : 'Upload an agreement or select a previous review.')}</p>
      </section>}
      {current?.report && selected && <>
        <p className={'badge ' + current.status} role="status">{label(current.status)}</p>
        {current.report.parent_run_id && <button className="quiet" onClick={() => select(current.report!.parent_run_id!)}>
          Open previous review {current.report.parent_run_id.slice(0, 8)}</button>}
        {current.status === 'paused' && <div className="panel pause"><p>Review the findings before acknowledging this run.</p>
          <button className="primary" disabled={!!busy} onClick={() => void act('resume', async () => { await api.resume(selected); })}>Acknowledge and resume</button></div>}
        <Findings key={selected} report={current.report} />
        {['paused', 'complete', 'partial'].includes(current.status) && <CorrectionForm key={selected} id={selected} terms={current.report.terms}
          onCreated={id => { select(id); setRefresh(x => x + 1); }} />}
        <section className="panel"><h2>Reviewer note</h2>
          {current.note ? <p className="preserve">{current.note}</p> : <form onSubmit={event => {
            event.preventDefault();
            void act('note', async () => { await api.note(selected, note); setNote(''); });
          }}>
            <textarea aria-label="Reviewer note" maxLength={2000} value={note} onChange={event => setNote(event.target.value)} required />
            <button disabled={!!busy || !note.trim()}>Save note</button>
          </form>}
        </section>
      </>}
    </main>
  </div>;
}
