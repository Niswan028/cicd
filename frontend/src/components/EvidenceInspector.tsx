import React, { useEffect, useState } from 'react';
import { X, AlertCircle, ShieldCheck, ChevronDown, Eye, EyeOff } from 'lucide-react';
import { apiFetch, Citation } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  caseId: number;
  citation: Citation | null;
  onClose: () => void;
  onProcessPending?: (fileId: number, fileName: string) => void;
  lang: Lang;
}

function maskInlineIds(val: string): string {
  return val
    .replace(/\b(UPI)(\d{4,})(\d{4})\b/gi, '$1****$3')
    .replace(/\b(UTR)(\d{4,})(\d{4})\b/gi, '$1****$3')
    .replace(/\b(\d{2})\d{4,}(\d{4})\b/g, '$1****$2');
}

function maskValue(key: string, val: string): string {
  const k = key.toLowerCase();
  if (!val || val.length < 6) return val;
  if (k.includes('phone') || k.includes('calling') || k.includes('called') || k.includes('mobile')) {
    return `${val.slice(0, 2)}****${val.slice(-4)}`;
  }
  if (k.includes('account_number')) {
    return `****${val.slice(-4)}`;
  }
  if (k.includes('upi_reference')) {
    return `${val.slice(0, 3)}****${val.slice(-4)}`;
  }
  if (k.includes('imei') || k.includes('imsi')) {
    return `****${val.slice(-4)}`;
  }
  if (k.includes('narration') || k.includes('description') || k.includes('raw')) {
    return maskInlineIds(val);
  }
  return val;
}

export const EvidenceInspector: React.FC<Props> = ({ caseId, citation, onClose, onProcessPending, lang }) => {
  const t = UI_TEXT[lang];
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [revealIds, setRevealIds] = useState(false);

  useEffect(() => {
    if (!citation) {
      setData(null);
      return;
    }
    const targetCaseId = citation.case_id || caseId;
    const verParam = citation.evidence_version_id ? `&evidence_version_id=${citation.evidence_version_id}` : '';
    setLoading(true);
    setErr(null);
    setRevealIds(false);
    apiFetch(
      `/api/cases/${targetCaseId}/source?source_file=${encodeURIComponent(citation.source_file)}&source_ref=${encodeURIComponent(citation.source_ref)}${verParam}`
    )
      .then((res) => setData(res))
      .catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
  }, [caseId, citation]);

  // Collapse Evidence Inspector completely until a citation is opened!
  if (!citation) {
    return null;
  }

  return (
    <>
      {/* Backdrop for narrow-screen drawer */}
      <div
        className="xl:hidden fixed inset-0 z-40 bg-[#0E1520]/50"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside
        role="dialog"
        aria-label="Evidence Inspector"
        className="fixed right-0 top-0 bottom-0 z-50 xl:static xl:z-auto w-[min(360px,92vw)] xl:w-[350px] shrink-0 border-l border-[#E2DDD4] bg-[#F8F6F2] flex flex-col h-full overflow-hidden shadow-2xl xl:shadow-none"
      >
        <div className="h-12 px-4 border-b border-[#E2DDD4] bg-[#F1EDE6] flex items-center justify-between shrink-0">
          <div className="min-w-0">
            <div className="text-[10px] font-bold uppercase tracking-wider text-[#2A7B7C]">
              Evidence Inspector · {data?.timestamp_meta?.archived_version || (citation.version_num ? `v${citation.version_num}` : 'v1')}
            </div>
            <div className="text-xs font-semibold text-slate-900 truncate">
              {citation.source_file} · {citation.source_ref}
            </div>
          </div>
          <button
            onClick={onClose}
            aria-label={t.close}
            className="p-1.5 rounded-md hover:bg-[#E2DDD4] text-slate-700"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3.5 space-y-3 text-xs">
          {loading && <div className="text-slate-500">{t.loading}</div>}
          {err && (
            <div className="p-3 rounded-lg border border-red-200 bg-red-50 text-red-800 flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{err}</span>
            </div>
          )}

          {data && (
            <>
              {/* Pending unparsed file banner with explicit Process this receipt action */}
              {data.file && data.file.status === 'READY' && (
                <div className="p-3 rounded-lg border border-amber-400 bg-amber-50 space-y-2">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-amber-900">
                    Pending File · Awaiting Review
                  </div>
                  <div className="text-[11px] text-amber-950 space-y-0.5">
                    <div>Source: <strong className="font-mono">{data.file.file_name}</strong></div>
                    <div>Type: <strong>{data.file.assigned_record_type}</strong> · Status: <strong>Awaiting review</strong></div>
                  </div>
                  {onProcessPending && (
                    <button
                      onClick={() => onProcessPending(data.file.id, data.file.file_name)}
                      className="w-full py-1.5 px-3 rounded-md bg-[#0E1520] hover:bg-slate-800 text-white text-xs font-semibold"
                    >
                      Process this receipt
                    </button>
                  )}
                </div>
              )}

              {/* Key Timestamp & Source Card */}
              {data.timestamp_meta && (
                <div className="p-3 rounded-lg border border-[#2A7B7C]/30 bg-white space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-[#2A7B7C]">
                      Timestamp Details
                    </span>
                    <span className="px-1.5 py-0.5 rounded bg-[#E6F2F2] text-[#1F5E5F] text-[10px] font-semibold">
                      {data.timestamp_meta.archived_version} archived
                    </span>
                  </div>
                  <div className="grid grid-cols-[108px_1fr] gap-y-1 gap-x-2 text-[11px]">
                    <span className="text-slate-500">Source name</span>
                    <span className="font-medium text-slate-900 truncate">{data.timestamp_meta.source_name || citation.source_file}</span>
                    <span className="text-slate-500">Original time</span>
                    <span className="font-mono font-semibold text-slate-900">{data.timestamp_meta.original_timestamp}</span>
                    <span className="text-slate-500">Timezone</span>
                    <span className={data.timestamp_meta.timezone_known === false ? 'font-semibold text-amber-800' : 'font-medium text-slate-800'}>
                      {data.timestamp_meta.timezone}
                    </span>
                    <span className="text-slate-500">Normalized (IST)</span>
                    <span className="font-semibold text-slate-900 tabular-nums">{data.timestamp_meta.interpreted_time_ist}</span>
                    <span className="text-slate-500">Timestamp type</span>
                    <span className={data.timestamp_meta.timestamp_type_explicit === false ? 'font-semibold text-amber-800' : 'font-semibold text-[#1F5E5F]'}>
                      {data.timestamp_meta.timestamp_type}
                      {data.timestamp_meta.timestamp_type_explicit === false ? ' (not explicit in file)' : ''}
                    </span>
                  </div>
                </div>
              )}

              {/* Parsed Record Fields (Masked by default!) */}
              {data.record && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <h4 className="font-semibold text-slate-800">Parsed Row ({citation.source_ref})</h4>
                    <button
                      onClick={() => setRevealIds((v) => !v)}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-[10.5px] font-medium text-slate-700"
                    >
                      {revealIds ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                      {revealIds ? 'Mask IDs' : 'Reveal IDs'}
                    </button>
                  </div>
                  <div className="border border-[#E2DDD4] rounded-lg overflow-hidden divide-y divide-[#EFECE6] bg-white">
                    {Object.entries(data.record)
                      .filter(([k, v]) => !['raw_json', 'file_id', 'case_id', 'id', 'evidence_version_id'].includes(k) && v !== null && v !== '')
                      .map(([k, v]) => {
                        const rawStr = String(v);
                        const shown = revealIds ? rawStr : maskValue(k, rawStr);
                        return (
                          <div key={k} className="grid grid-cols-[112px_1fr] gap-2 px-2.5 py-1.5">
                            <span className="text-slate-500 font-medium truncate">{k.replace(/_/g, ' ')}</span>
                            <span className="text-slate-900 font-mono text-[10.5px] break-all">{shown}</span>
                          </div>
                        );
                      })}
                  </div>
                </div>
              )}

              {/* Highlighted Raw Source Row Context */}
              {data.raw_context && data.raw_context.length > 0 && (
                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <h4 className="font-semibold text-slate-800">Original Archived Row (Read-Only)</h4>
                    <span className="text-[10px] text-slate-500">{revealIds ? 'Raw identifiers shown' : 'IDs masked'}</span>
                  </div>
                  <div className="border border-slate-700 rounded-lg overflow-x-auto bg-[#0E1520] text-slate-100 font-mono text-[10px] leading-relaxed">
                    {data.raw_context.map((ln: any) => (
                      <div
                        key={ln.line}
                        className={`px-2.5 py-1 whitespace-pre ${
                          ln.highlight ? 'bg-[#2A7B7C]/70 text-white font-semibold border-l-2 border-[#64C4C5]' : 'text-slate-400'
                        }`}
                      >
                        <span className="inline-block w-6 text-slate-500 select-none">{ln.line}</span>
                        {revealIds ? ln.text : maskInlineIds(String(ln.text))}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Expandable Integrity Section (SHA-256 & import metadata tucked neatly away) */}
              {data.file && (
                <details className="rounded-lg border border-[#E2DDD4] bg-white px-3 py-2">
                  <summary className="cursor-pointer font-semibold text-slate-700 flex items-center justify-between list-none">
                    <span className="inline-flex items-center gap-1.5">
                      <ShieldCheck className="w-3.5 h-3.5 text-[#2A7B7C]" />
                      File Integrity & Import Metadata
                    </span>
                    <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
                  </summary>
                  <div className="mt-2 pt-2 border-t border-[#EFECE6] space-y-1 text-[10.5px] text-slate-600">
                    <div className="font-mono break-all">SHA-256: {data.file.sha256_hash}</div>
                    <div>Size: {Number(data.file.file_size_bytes).toLocaleString()} bytes</div>
                    <div>Status: {data.file.status} · Vault archived: {data.file.vault_archived ? 'Yes (immutable)' : 'Live folder'}</div>
                  </div>
                </details>
              )}
            </>
          )}
        </div>
      </aside>
    </>
  );
};
