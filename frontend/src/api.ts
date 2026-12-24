export type Role = 'IO' | 'ADMIN';

export interface User {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  inactivity_lock_minutes: number;
  is_locked?: boolean;
}

export interface Citation {
  case_id: number;
  crime_number: string;
  file_id?: number;
  source_file: string;
  source_ref: string;
  record_type: string;
  record_id?: number | null;
  evidence_version_id?: number | null;
  version_num?: number | null;
  sha256_hash?: string | null;
  timestamp_type?: string | null;
  timestamp_type_explicit?: boolean | null;
  timestamp_ist?: string | null;
  timestamp_short?: string | null;
  timestamp_iso?: string | null;
  timestamp_raw?: string | null;
  timezone_note?: string | null;
  timezone_known?: boolean | null;
  bank_name?: string | null;
  amount_inr?: number | null;
  direction?: 'DEBIT' | 'CREDIT' | 'UNKNOWN' | string | null;
  debit_inr?: number | null;
  credit_inr?: number | null;
  transaction_ref?: string | null;
  excerpt: string;
}

export interface ToolStep {
  tool: string;
  selection_mode?: string;
  validation_status?: string;
  prompted_by_result?: string;
  reason: string;
  records_used: number;
  evidence_version_ids?: number[];
  result_preview: string;
}

export interface FindingSequence {
  label: string;
  source_label?: string;
  relation_to_call?: string;
  diff_from_call_min?: number;
  call_time_short?: string;
  payment_time_short?: string;
  order?: string;
  detail: string;
  amount_inr?: number | null;
  direction?: 'DEBIT' | 'CREDIT' | 'UNKNOWN' | string | null;
  debit_inr?: number | null;
  credit_inr?: number | null;
  transaction_ref?: string | null;
  timestamp_type?: string | null;
  timestamp_type_explicit?: boolean | null;
  timezone_note?: string | null;
  timezone_known?: boolean | null;
  timestamp_ist?: string | null;
  source_citation?: Citation | null;
  call_citation?: Citation | null;
}

export interface FindingStatusMeta {
  status_label?: string;
  headline?: string;
  assuming_ist?: boolean;
  omitted_tz_sources?: string[];
  implicit_type_sources?: string[];
  same_minute?: boolean;
  reverses_order?: boolean;
  export_gap_minutes?: number;
  export_gap_words?: string;
  verify_question?: string;
  verify_source_citation?: Citation | null;
  approval_unresolved?: boolean;
  match_status?: 'EXACT_MATCH' | 'AMBIGUOUS' | 'UNMATCHED';
  match_ambiguity?: boolean;
  ambiguous_refs?: string[];
  ambiguity_warning?: string;
  tone?: 'AMBER' | 'TEAL' | 'INFO';
}

export interface Finding {
  id: number;
  finding_key: string;
  category: string;
  title: string;
  summary: string;
  status: 'INDICATOR' | 'DISPUTED' | 'VERIFIED' | 'RESOLVED' | 'MISSING';
  relationship_type?: 'AGREES' | 'CONFLICT' | 'TIME_DIFF' | 'UNCONFIRMED' | 'DIFFERENT_EVENTS' | 'INDICATOR';
  status_meta?: FindingStatusMeta & {
    match_status?: 'EXACT_MATCH' | 'AMBIGUOUS' | 'UNMATCHED';
    match_ambiguity?: boolean;
    ambiguous_refs?: string[];
    ambiguity_warning?: string;
  };
  is_primary?: boolean;
  match_status?: 'EXACT_MATCH' | 'AMBIGUOUS' | 'UNMATCHED';
  severity: 'INFO' | 'AMBER' | 'HIGH';
  citations: Citation[];
  sequences: FindingSequence[];
  needed_info: string[];
  current_version: number;
  updated_at: string;
}

const TOKEN_KEY = 'caselens_token';

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export async function apiFetch<T = any>(path: string, opts: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(opts.headers as Record<string, string>),
  };
  if (!(opts.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  const res = await fetch(path, { ...opts, headers });
  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = await res.text();
    }
    const msg =
      typeof detail === 'string'
        ? detail
        : typeof detail?.detail === 'string'
        ? detail.detail
        : detail?.detail?.message || `HTTP ${res.status}`;
    throw new ApiError(res.status, msg, detail?.detail ?? detail);
  }
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

export async function downloadProtectedFile(path: string, filename: string): Promise<void> {
  const token = getToken();
  const res = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new ApiError(res.status, `Download failed (HTTP ${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
