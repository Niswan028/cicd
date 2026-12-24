import React, { useEffect, useState, useCallback } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  GitCompare,
  Link2,
  RotateCcw,
  FileText,
  Upload,
  Info,
  ShieldCheck,
} from 'lucide-react';
import { apiFetch, Citation, Finding } from '../api';

interface Props {
  detail: any;
  demoMode: boolean;
  onSelectCitation: (c: Citation) => void;
  onRefresh: () => void;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

export const ChallengeDemoView: React.FC<Props> = ({
  detail,
  demoMode,
  onSelectCitation,
  onRefresh,
  onToast,
}) => {
  const caseId = detail.case.id;
  const isSynthetic = !!detail.case.is_synthetic;
  const findings: Finding[] = detail.summary?.findings || [];
  const primary =
    findings.find((f) => f.finding_key === 'CALL_BANK_UPI987654321001') ||
    findings.find((f) => f.category === 'CORRELATION') ||
    null;
  const whatChanged: any[] = detail.what_changed || [];
  const primaryDiff = whatChanged.find((w) => w.finding_key === primary?.finding_key) || whatChanged[0] || null;

  const [tsInput, setTsInput] = useState('2026-12-10 10:01:00');
  const [tsType, setTsType] = useState<'TRANSACTION_TIME' | 'INITIATION_TIME' | 'SETTLEMENT_TIME'>('TRANSACTION_TIME');
  const [reportPreview, setReportPreview] = useState<string>('');
  const [nextReportVer, setNextReportVer] = useState<number>(1);
  const [evVersions, setEvVersions] = useState<any[]>([]);
  const [lastImportEvent, setLastImportEvent] = useState<{ note: string; changed: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAux = useCallback(async () => {
    try {
      const [prev, vers] = await Promise.all([
        apiFetch(`/api/cases/${caseId}/documents/preview-updated-report`),
        apiFetch<any[]>(`/api/cases/${caseId}/evidence-versions`),
      ]);
      setReportPreview(prev.preview_text || '');
      setNextReportVer(prev.next_version || 1);
      setEvVersions(vers || []);
    } catch {
      // silent
    }
  }, [caseId]);

  useEffect(() => {
    loadAux();
  }, [loadAux, detail.summary?.disputed_findings_count, primary?.current_version]);

  const runVariant = async (preset?: 'CONFLICT' | 'AGREE' | 'DIFFERENT_EVENTS') => {
    setBusy(true);
    try {
      if (preset === 'CONFLICT') {
        setTsInput('2026-12-10 10:01:00');
        setTsType('TRANSACTION_TIME');
      } else if (preset === 'AGREE') {
        setTsInput('2026-12-10 10:04:00');
        setTsType('TRANSACTION_TIME');
      } else if (preset === 'DIFFERENT_EVENTS') {
        setTsInput('2026-12-10 10:01:00');
        setTsType('INITIATION_TIME');
      }
      const res = await apiFetch(`/api/cases/${caseId}/demo/import-bank-variant`, {
        method: 'POST',
        body: JSON.stringify({
          new_datetime: tsInput,
          timestamp_type: tsType,
          preset: preset || null,
        }),
      });
      setLastImportEvent({ note: res.import_note, changed: !!res.finding_changed });
      onToast(
        res.import_note,
        res.finding_changed ? (res.parse_result.disputed_count > 0 ? 'warn' : 'info') : 'info'
      );
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleReset = async () => {
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${caseId}/demo/reset`, { method: 'POST' });
      setLastImportEvent(null);
      onToast('Synthetic demo case reset to baseline (Call 10:02 AM + Bank Export #1 10:04 AM).', 'info');
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveReport = async () => {
    setBusy(true);
    try {
      const tpls = await apiFetch<any[]>('/api/templates');
      const repTpl = tpls.find((t) => t.doc_type === 'REPORT');
      if (!repTpl) throw new Error('Report template not found.');
      const res = await apiFetch(`/api/cases/${caseId}/documents/generate`, {
        method: 'POST',
        body: JSON.stringify({
          template_id: repTpl.id,
          extra_fields: {
            investigating_officer_rank: 'Inspector',
            recipient_authority: 'SP Cyber Crime Wing',
          },
        }),
      });
      onToast(`Saved updated report v${res.generated[0].version_num} (PDF+DOCX; earlier versions preserved).`, 'info');
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const rel = primary?.relationship_type || 'INDICATOR';
  const relBadge =
    rel === 'CONFLICT'
      ? { cls: 'bg-amber-100 border-amber-400 text-amber-900', icon: AlertTriangle, label: 'DISPUTED · CONFLICT' }
      : rel === 'DIFFERENT_EVENTS'
      ? { cls: 'bg-blue-50 border-blue-300 text-blue-900', icon: Info, label: 'DIFFERENT EVENTS (NOT A CONFLICT)' }
      : { cls: 'bg-emerald-50 border-emerald-300 text-emerald-900', icon: CheckCircle2, label: 'AGREES · INDICATOR' };
  const RelIcon = relBadge.icon;

  return (
    <div className="p-4 space-y-3 h-full overflow-y-auto" aria-label="Challenge the Finding single-screen demo">
      {/* Compact Header Row */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-white border border-slate-200 rounded-lg px-3.5 py-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <h1 className="text-sm font-bold text-slate-900">Challenge the Finding</h1>
          <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10.5px] font-semibold ${relBadge.cls}`}>
            <RelIcon className="w-3 h-3" />
            {relBadge.label}
          </span>
          <span className="text-[11px] text-slate-500 hidden md:inline">
            {evVersions.length} immutable evidence snapshot(s) archived
          </span>
        </div>
        <div className="flex items-center gap-2">
          {demoMode && isSynthetic && (
            <button
              onClick={handleReset}
              disabled={busy}
              aria-label="Reset synthetic demo case to baseline"
              className="px-2.5 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-[11px] font-semibold text-slate-700 inline-flex items-center gap-1 disabled:opacity-50"
            >
              <RotateCcw className="w-3 h-3" />
              Reset Demo
            </button>
          )}
          <button
            onClick={handleSaveReport}
            disabled={busy}
            aria-label="Save updated draft report version"
            className="px-2.5 py-1 rounded bg-blue-700 hover:bg-blue-800 text-white text-[11px] font-semibold inline-flex items-center gap-1 disabled:opacity-50"
          >
            <FileText className="w-3 h-3" />
            Save Report v{nextReportVer}
          </button>
        </div>
      </div>

      {/* Top Row: Step 1 (Original Finding) & Step 2 (Import 2nd Bank CSV via real intake path) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <section className="bg-white border border-slate-200 rounded-lg p-3 space-y-1.5" aria-label="Original finding and baseline">
          <div className="flex items-center justify-between">
            <span className="text-[10.5px] font-bold uppercase tracking-wide text-slate-500">1. Current Finding (v{primary?.current_version || 1})</span>
            <span className="text-[10.5px] font-mono text-slate-500">UPI987654321001 · ₹48,000.00</span>
          </div>
          <div className="text-xs font-semibold text-slate-900">{primary?.title || 'Parse baseline evidence first'}</div>
          <p className="text-[11px] text-slate-600 leading-snug line-clamp-3">{primary?.summary}</p>
          {primary?.citations && (
            <div className="flex flex-wrap gap-1 pt-0.5">
              {primary.citations.map((c, idx) => (
                <button
                  key={idx}
                  onClick={() => onSelectCitation(c)}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[10.5px] font-medium text-blue-800"
                >
                  <Link2 className="w-2.5 h-2.5" />
                  {c.source_file} {c.version_num ? `v${c.version_num}` : ''} · {c.source_ref}
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="bg-blue-50/50 border border-blue-200 rounded-lg p-3 space-y-2" aria-label="Import second synthetic bank CSV">
          <div className="flex items-center justify-between">
            <span className="text-[10.5px] font-bold uppercase tracking-wide text-blue-800">2. Import 2nd Bank CSV (Real Intake Path)</span>
            <span className="text-[10px] text-slate-500">SHA-256 archived per revision</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              onClick={() => runVariant('CONFLICT')}
              disabled={busy || !demoMode || !isSynthetic}
              className="px-2 py-1 rounded border border-amber-400 bg-amber-50 hover:bg-amber-100 text-[11px] font-semibold text-amber-900 disabled:opacity-50"
            >
              Conflict (10:01 · TXN)
            </button>
            <button
              onClick={() => runVariant('AGREE')}
              disabled={busy || !demoMode || !isSynthetic}
              className="px-2 py-1 rounded border border-emerald-400 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-semibold text-emerald-900 disabled:opacity-50"
            >
              Agree (10:04 · TXN)
            </button>
            <button
              onClick={() => runVariant('DIFFERENT_EVENTS')}
              disabled={busy || !demoMode || !isSynthetic}
              className="px-2 py-1 rounded border border-blue-400 bg-white hover:bg-blue-100 text-[11px] font-semibold text-blue-900 disabled:opacity-50"
            >
              Init vs Settle (10:01)
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <input
              type="text"
              aria-label="Custom transaction timestamp"
              value={tsInput}
              onChange={(e) => setTsInput(e.target.value)}
              className="px-2 py-1 rounded border border-slate-300 bg-white font-mono text-[11px] w-40"
            />
            <select
              aria-label="Timestamp type"
              value={tsType}
              onChange={(e) => setTsType(e.target.value as any)}
              className="px-1.5 py-1 rounded border border-slate-300 bg-white text-[10.5px] font-semibold"
            >
              <option value="TRANSACTION_TIME">TRANSACTION_TIME</option>
              <option value="INITIATION_TIME">INITIATION_TIME</option>
              <option value="SETTLEMENT_TIME">SETTLEMENT_TIME</option>
            </select>
            <button
              onClick={() => runVariant(undefined)}
              disabled={busy || !demoMode || !isSynthetic}
              className="px-2.5 py-1 rounded bg-slate-900 hover:bg-slate-800 text-white text-[11px] font-semibold inline-flex items-center gap-1 disabled:opacity-50"
            >
              <Upload className="w-3 h-3" />
              Import Version
            </button>
          </div>
        </section>
      </div>

      {/* Middle Row: Side-by-Side Candidate Sequences */}
      <section className="space-y-1.5" aria-label="Candidate sequences side by side">
        <div className="text-[10.5px] font-bold uppercase tracking-wide text-slate-500">
          3. Side-by-Side Candidate Sequences (Amount · Ref · Timestamp Type · Clickable Sources)
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {(primary?.sequences || []).map((seq, i) => (
            <div
              key={i}
              className={`rounded-lg border p-3 text-xs space-y-1.5 ${
                rel === 'CONFLICT'
                  ? 'border-amber-300 bg-amber-50/40'
                  : rel === 'DIFFERENT_EVENTS'
                  ? 'border-blue-200 bg-blue-50/30'
                  : 'border-emerald-200 bg-emerald-50/30'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-slate-900">{seq.label}</span>
                <span className="px-1.5 py-0.5 rounded bg-white border border-slate-200 font-mono text-[10px] font-semibold text-slate-700">
                  {seq.timestamp_type || 'TRANSACTION_TIME'}
                </span>
              </div>
              <div className="font-semibold text-slate-800 tabular-nums">{seq.order || seq.detail}</div>
              <div className="grid grid-cols-2 gap-1 text-[11px] text-slate-600">
                <span>Amount: <strong className="text-slate-900">{seq.amount_inr != null ? `₹${Number(seq.amount_inr).toLocaleString('en-IN', { minimumFractionDigits: 2 })}` : '—'}</strong></span>
                <span className="truncate">Ref: <strong className="font-mono text-slate-900">{seq.transaction_ref || '—'}</strong></span>
              </div>
              <div className="flex flex-wrap gap-1.5 pt-1">
                {seq.call_citation && (
                  <button
                    onClick={() => onSelectCitation(seq.call_citation!)}
                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-slate-300 bg-white hover:bg-slate-100 text-[10.5px] font-medium text-slate-800"
                  >
                    <Link2 className="w-2.5 h-2.5 text-blue-700" />
                    Call: {seq.call_citation.source_file} · {seq.call_citation.source_ref}
                  </button>
                )}
                {seq.source_citation && (
                  <button
                    onClick={() => onSelectCitation(seq.source_citation!)}
                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-blue-300 bg-blue-50 hover:bg-blue-100 text-[10.5px] font-medium text-blue-900"
                  >
                    <Link2 className="w-2.5 h-2.5" />
                    Bank: {seq.source_citation.source_file} v{seq.source_citation.version_num || 1} · {seq.source_citation.source_ref}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Bottom Row: What Changed + Resolution Record | Updated Report Preview */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <section className="bg-white border border-slate-200 rounded-lg p-3 space-y-2 text-[11px]" aria-label="What changed and resolution records">
          <div className="flex items-center justify-between">
            <span className="font-bold uppercase tracking-wide text-slate-700 inline-flex items-center gap-1">
              <GitCompare className="w-3.5 h-3.5 text-amber-700" />
              4. What Changed? & Resolution Record
            </span>
            {primaryDiff && (
              <span className="text-amber-800 font-semibold">
                {primaryDiff.previous?.status || '—'} → {primaryDiff.latest?.status} (v{primaryDiff.current_version})
              </span>
            )}
          </div>
          {lastImportEvent && !lastImportEvent.changed && (
            <div className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-[11px] font-medium text-slate-700">
              {lastImportEvent.note}
            </div>
          )}
          {primaryDiff ? (
            <div className="rounded border border-amber-200 bg-amber-50/40 p-2 space-y-1">
              <div className="text-slate-700">
                <strong>Earlier (v{primaryDiff.previous?.version_num}):</strong> {primaryDiff.previous?.title}
              </div>
              <div className="text-slate-900">
                <strong>Latest (v{primaryDiff.latest?.version_num}):</strong> {primaryDiff.latest?.title}
              </div>
              <div className="text-blue-800 font-medium">
                New row: {primaryDiff.latest?.new_source_ref || 'N/A'}
              </div>
            </div>
          ) : (
            <div className="text-slate-500">Import a second bank CSV above to trigger a live finding revision diff.</div>
          )}
          <div>
            <div className="font-semibold text-slate-800 mb-1 inline-flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5 text-blue-700" />
              Record needed to resolve:
            </div>
            <ul className="list-disc pl-4 space-y-0.5 text-slate-600">
              {(primary?.needed_info?.length
                ? primary.needed_info
                : ['No conflict active — all imported exports agree or reflect distinct lifecycle events.']
              ).map((item, i) => (
                <li key={i}>{item}</li>
              ))}
            </ul>
          </div>
        </section>

        <section className="bg-white border border-slate-200 rounded-lg p-3 space-y-1.5" aria-label="Updated draft report preview">
          <div className="flex items-center justify-between">
            <span className="text-[10.5px] font-bold uppercase tracking-wide text-slate-700">
              5. Updated Report Draft Preview (Next: v{nextReportVer})
            </span>
            <span className="text-[10px] text-slate-500">FR-4.3 hashes + disclaimer included</span>
          </div>
          <pre className="h-[140px] overflow-y-auto rounded bg-slate-900 text-slate-100 p-2.5 text-[10px] font-mono leading-relaxed whitespace-pre-wrap">
            {reportPreview || 'Preview loading…'}
          </pre>
        </section>
      </div>
    </div>
  );
};
