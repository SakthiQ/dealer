export interface Job { id: string; created: string; status: string }
export interface Citation { page: number; chunk_id: string; quote: string }
export interface Chunk { chunk_id: string; page: number; text: string }
export interface Finding { rule_id: string; verdict: string; rationale: string; evidence: Citation[] }
export interface Report {
  parent_run_id?: string;
  summary?: Record<string, number>;
  policy: { rules: { id: string; title: string }[] };
  rule_results: Finding[];
  terms: { term_id: string; value_text: string | null }[];
  executive_summary?: { recommendation: string; narrative: string; cap_reason: string | null };
  risk_register?: { risk_id: string; title: string; score: number; priority: string; description: string; evidence: Citation[] }[];
  review_queue?: { tier: number; target_ref: string; reason: string }[];
}
export interface Review { status: string; report: Report | null; error: string | null; note: string | null }
export interface Step { chunk_id: string; quote: string; value_text: string; applies: string }
interface Correction extends Omit<Step, 'applies'> {
  schedule: Step[];
  reviewer: string;
  key: string;
  justification: string;
}

function validationMessage(detail: unknown): string | undefined {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item: { loc?: string[]; msg?: string }) =>
    [item.loc?.slice(1).join('.'), item.msg].filter(Boolean).join(' ')).join(' · ');
  return undefined;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api/reviews' + path, { ...options, credentials: 'same-origin' });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const fallback: Record<number, string> = {
      401: 'Sign in as reviewer at the backend URL and try again.',
      409: 'This review changed. Refresh and try again.',
      413: 'Choose a PDF smaller than 10 MB.',
      422: 'Check the submitted document or form values.',
    };
    throw new Error(validationMessage(body?.detail) || fallback[response.status] || 'Request failed (' + response.status + ').');
  }
  return response.json() as Promise<T>;
}

function post<T>(path: string, value: unknown) {
  return request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) });
}

export const api = {
  history: (signal?: AbortSignal) => request<Job[]>('', { signal }),
  review: (id: string, signal?: AbortSignal) => request<Review>('/' + id, { signal }),
  chunks: (id: string, signal?: AbortSignal) => request<Chunk[]>('/' + id + '/chunks', { signal }),
  upload: (pdf: File) => request<{ id: string }>('', {
    method: 'POST', body: pdf, headers: { 'Content-Type': 'application/pdf' },
  }),
  resume: (id: string) => post<{ id: string }>('/' + id + '/resume', {}),
  note: (id: string, note: string) => post<{ saved: boolean }>('/' + id + '/note', note),
  correct: (id: string, value: Correction) => post<{ id: string }>('/' + id + '/correct', value),
};
