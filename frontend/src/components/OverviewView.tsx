import React, { useState } from 'react';
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  GitCompare,
  Link2,
  RefreshCw,
  FileWarning,
  Pencil,
} from 'lucide-react';
import { apiFetch, Citation, Finding } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  detail: any;
  lang: Lang;
  onSelectCitation: (c: Citation) => void;
  onRefresh: () => void;
  onOpenChatWithPrompt: (prompt: string) => void;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

export const OverviewView: React.FC<Props> = ({
  detail,
  lang,
  onSelectCitation,
  onRefresh,
  onOpenChatWithPrompt,
  onToast,
}) => {
  const t = UI_TEXT[lang];
  const [busy, setBusy] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [fixtureTs, setFixtureTs] = useState('2026-12-10 10:01:00');
  const [showFixtureEdit, setShowFixtureEdit] = useState(false);

  const summary = detail.summary;
  const findings: Finding[] = summary.findings || [];
  const whatChanged: any[] = detail.what_changed || [];
  const crossLinks: any[] = detail.cross_case_links || [];
  const rc = summary.record_counts || {};
  const isSigDemo = detail.case?.crime_number === 'SYN-2026-001';

  const handleImportBank2 = async () => {
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${detail.case.id}/demo/import-second-bank-export`, { method: 'POST' });
      onToast(
        `Imported ${res.imported_file} (SHA-256 recorded). Disputed findings: ${res.parse_result.disputed_count}`,
        res.parse_result.disputed_count > 0 ? 'warn' : 'info'
      );
      setShowDiff(true);
      onRefresh();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleEditFixture = async () => {
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${detail.case.id}/demo/edit-bank2-timestamp`, {
        method: 'POST',
        body: JSON.stringify({ new_datetime: fixtureTs }),
      });
      onToast(`Updated bank_export_2_icici.csv to "${fixtureTs}" and recalculated.`, 'info');
      setShowFixtureEdit(false);
      setShowDiff(true);
      onRefresh();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleRecompute = async () => {
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${detail.case.id}/recompute`, {
        method: 'POST',
        body: JSON.stringify({ window_minutes: 15 }),
      });
      onToast('Findings recalculated deterministically from PostgreSQL.', 'info');
      onRefresh();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="p-6 space-y-6 max-w-6xl">
      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        {[
          { label: 'Parsed Files', val: `${summary.evidence_files_parsed}/${summary.evidence_files_total}`, tone: 'slate' },
          { label: 'CDR / IPDR / CAF', val: `${rc.cdr_records || 0} / ${rc.ipdr_records || 0} / ${rc.caf_records || 0}`, tone: 'slate' },
          { label: 'Bank Transactions', val: String(rc.bank_transactions || 0), tone: 'slate' },
          { label: t.disputed, val: String(summary.disputed_findings_count || 0), tone: summary.disputed_findings_count > 0 ? 'amber' : 'slate' },
          { label: t.rejectedRows, val: String(summary.rejected_rows || 0), tone: summary.rejected_rows > 0 ? 'amber' : 'slate' },
        ].map((kpi) => (
          <div
            key={kpi.label}
            className={`rounded-lg border px-4 py-3 bg-white ${
              kpi.tone === 'amber' ? 'border-amber-300 bg-amber-50/40' : 'border-slate-200'
            }`}
          >
            <div className="text-[11px] font-medium text-slate-500">{kpi.label}</div>
            <div className={`text-xl font-semibold tabular-nums mt-0.5 ${kpi.tone === 'amber' ? 'text-amber-800' : 'text-slate-900'}`}>
              {kpi.val}
            </div>
          </div>
        ))}
      </div>

      {/* Signature Demo Action Bar */}
      {isSigDemo && detail.demo_staging_available && (
        <div className="rounded-lg border border-blue-200 bg-blue-50/60 p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wide text-blue-800">
                Signature Demo · Challenge the Finding
              </div>
              <p className="text-sm text-slate-700 mt-0.5">
                Compare CDR call (10:02 AM) vs Bank Export #1 (10:04 AM), then import Bank Export #2 (10:01 AM) to watch CaseLens re-evaluate and flag a Disputed conflict.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => onOpenChatWithPrompt('Was the payment recorded after the call?')}
                className="px-3 py-1.5 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-800"
              >
                Ask in Chat
              </button>
              <button
                onClick={handleImportBank2}
                disabled={busy}
                className="px-3 py-1.5 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-xs font-semibold disabled:opacity-60"
              >
                {t.importBank2}
              </button>
              <button
                onClick={() => setShowFixtureEdit((v) => !v)}
                className="px-3 py-1.5 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 inline-flex items-center gap-1"
              >
                <Pencil className="w-3.5 h-3.5" />
                {t.editFixture}
              </button>
              {whatChanged.length > 0 && (
                <button
                  onClick={() => setShowDiff((v) => !v)}
                  className="px-3 py-1.5 rounded-md border border-amber-400 bg-amber-50 hover:bg-amber-100 text-xs font-semibold text-amber-900 inline-flex items-center gap-1"
                >
                  <GitCompare className="w-3.5 h-3.5" />
                  {t.whatChanged} ({whatChanged.length})
                </button>
              )}
            </div>
          </div>

          {showFixtureEdit && (
            <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-blue-200/80">
              <label className="text-xs font-medium text-slate-700">
                bank_export_2_icici.csv Txn DateTime:
              </label>
              <input
                type="text"
                value={fixtureTs}
                onChange={(e) => setFixtureTs(e.target.value)}
                className="px-2.5 py-1 rounded border border-slate-300 bg-white font-mono text-xs w-52"
              />
              <button
                onClick={handleEditFixture}
                disabled={busy}
                className="px-3 py-1 rounded bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
              >
                Save & Recalculate
              </button>
              <span className="text-[11px] text-slate-500">Try 10:04:00 (agree) vs 10:01:00 (disputed).</span>
            </div>
          )}
        </div>
      )}

      {/* "What changed?" Diff Panel */}
      {showDiff && whatChanged.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50/50 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-amber-900 flex items-center gap-1.5">
              <GitCompare className="w-4 h-4" />
              {t.whatChanged} — Finding Version History
            </h3>
            <button onClick={() => setShowDiff(false)} className="text-xs text-amber-800 hover:underline">
              {t.close}
            </button>
          </div>
          {whatChanged.map((ch) => (
            <div key={ch.finding_id} className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              <div className="rounded border border-slate-200 bg-white p-3">
                <div className="text-[10px] font-semibold uppercase text-slate-500 mb-1">
                  Earlier Version (v{ch.previous?.version_num}) · {ch.previous?.status}
                </div>
                <div className="font-semibold text-slate-800">{ch.previous?.title}</div>
                <p className="text-slate-600 mt-1">{ch.previous?.summary}</p>
              </div>
              <div className="rounded border border-amber-300 bg-white p-3">
                <div className="text-[10px] font-semibold uppercase text-amber-800 mb-1">
                  Latest Version (v{ch.latest?.version_num}) · {ch.latest?.status}
                </div>
                <div className="font-semibold text-slate-900">{ch.latest?.title}</div>
                <p className="text-slate-700 mt-1">{ch.latest?.summary}</p>
                {ch.latest?.new_source_ref && (
                  <div className="mt-2 text-[11px] text-blue-700 font-medium">
                    New source row: {ch.latest.new_source_ref}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Findings List */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">
            Analytical Findings ({findings.length})
            <span className="ml-2 text-xs font-normal text-slate-500">
              Indicators for Investigating Officer review — not conclusions of guilt (FR-8.6)
            </span>
          </h2>
          <button
            onClick={handleRecompute}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} />
            {t.recompute}
          </button>
        </div>

        {findings.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
            {t.noData} Go to <strong>Evidence</strong>, scan the assigned folder, confirm files, and parse them.
          </div>
        ) : (
          <div className="space-y-3">
            {findings.map((f) => {
              const isDisputed = f.status === 'DISPUTED';
              const isMissing = f.status === 'MISSING';
              return (
                <article
                  key={f.id}
                  className={`rounded-lg border bg-white p-4 space-y-2.5 ${
                    isDisputed
                      ? 'border-amber-400 ring-1 ring-amber-200'
                      : isMissing
                      ? 'border-amber-300'
                      : 'border-slate-200'
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold ${
                        isDisputed
                          ? 'bg-amber-100 text-amber-900 border border-amber-300'
                          : isMissing
                          ? 'bg-amber-50 text-amber-800 border border-amber-200'
                          : 'bg-slate-100 text-slate-700 border border-slate-200'
                      }`}
                    >
                      {isDisputed ? <AlertTriangle className="w-3 h-3" /> : isMissing ? <FileWarning className="w-3 h-3" /> : <CheckCircle2 className="w-3 h-3 text-blue-700" />}
                      {f.status}
                    </span>
                    <span className="text-[11px] text-slate-500 font-medium">{f.category} · v{f.current_version}</span>
                    <h3 className="text-sm font-semibold text-slate-900 flex-1 min-w-[200px]">{f.title}</h3>
                  </div>

                  <p className="text-sm text-slate-700 leading-relaxed">{f.summary}</p>

                  {f.sequences.length > 0 && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1">
                      {f.sequences.map((seq, i) => (
                        <div key={i} className="rounded border border-amber-200 bg-amber-50/50 px-3 py-2 text-xs">
                          <div className="font-semibold text-amber-900 flex items-center gap-1">
                            <ArrowRightLeft className="w-3 h-3" />
                            {seq.label}
                          </div>
                          <div className="text-slate-700 mt-0.5">{seq.detail}</div>
                        </div>
                      ))}
                    </div>
                  )}

                  {f.needed_info.length > 0 && (
                    <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
                      <div className="font-semibold text-slate-800 mb-1">Needed to resolve / verify:</div>
                      <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                        {f.needed_info.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {f.citations.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {f.citations.map((c, idx) => (
                        <button
                          key={idx}
                          onClick={() => onSelectCitation(c)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-800"
                        >
                          <Link2 className="w-3 h-3" />
                          {c.source_file} · {c.source_ref}
                        </button>
                      ))}
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Cross-Case Linked Entities (FR-2.4) */}
      <section className="space-y-2.5">
        <h2 className="text-sm font-semibold text-slate-900">
          {t.crossCaseLinks} ({crossLinks.length})
          <span className="ml-2 text-xs font-normal text-slate-500">
            Explicitly matched common entities across your cases (chat memory stays strictly separate)
          </span>
        </h2>
        {crossLinks.length === 0 ? (
          <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500">
            No common phone numbers, IMEIs, bank accounts, names, or IPs matched across cases yet.
          </div>
        ) : (
          <div className="rounded-lg border border-slate-200 bg-white overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-semibold">Type</th>
                  <th className="px-3 py-2 font-semibold">Matched Value</th>
                  <th className="px-3 py-2 font-semibold">Source in Case A</th>
                  <th className="px-3 py-2 font-semibold">Source in Case B</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {crossLinks.map((lnk) => (
                  <tr key={lnk.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-semibold text-slate-700">{lnk.entity_type}</td>
                    <td className="px-3 py-2 font-mono text-slate-900">{lnk.entity_value}</td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => onSelectCitation(lnk.case_a_citation)}
                        className="text-blue-700 hover:underline font-medium"
                      >
                        {lnk.case_a_citation.crime_number} · {lnk.case_a_citation.source_file} ({lnk.case_a_citation.source_ref})
                      </button>
                    </td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => onSelectCitation(lnk.case_b_citation)}
                        className="text-blue-700 hover:underline font-medium"
                      >
                        {lnk.case_b_citation.crime_number} · {lnk.case_b_citation.source_file} ({lnk.case_b_citation.source_ref})
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
};
