import React, { useEffect, useState, useCallback } from 'react';
import { FolderSearch, Play, ScanLine, AlertTriangle, CheckCircle2, FileX } from 'lucide-react';
import { apiFetch } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  caseId: number;
  caseData: any;
  lang: Lang;
  onChanged: () => void;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

const RECORD_TYPES = ['CDR', 'IPDR', 'CAF', 'BANK', 'OTHER'];

export const EvidenceView: React.FC<Props> = ({ caseId, caseData, lang, onChanged, onToast }) => {
  const t = UI_TEXT[lang];
  const [files, setFiles] = useState<any[]>([]);
  const [rejected, setRejected] = useState<any[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [folderInput, setFolderInput] = useState(caseData.evidence_folder || '');
  const [busy, setBusy] = useState(false);

  const loadFiles = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/cases/${caseId}/files`);
      setFiles(res.files || []);
      setRejected(res.rejected_rows || []);
      setSelected(
        (res.files || [])
          .filter((f: any) => f.status === 'READY' || f.status === 'PARSED' || f.status === 'PARTIAL')
          .map((f: any) => f.id)
      );
    } catch (e: any) {
      onToast(e.message, 'err');
    }
  }, [caseId, onToast]);

  useEffect(() => {
    setFolderInput(caseData.evidence_folder || '');
    loadFiles();
  }, [caseId, caseData.evidence_folder, loadFiles]);

  const handleAssignFolder = async () => {
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${caseId}/assign-folder`, {
        method: 'POST',
        body: JSON.stringify({ evidence_folder: folderInput }),
      });
      onToast('Evidence folder assigned manually (read-only).', 'info');
      onChanged();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleScan = async () => {
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/scan`, { method: 'POST' });
      onToast(`Scanned ${res.total} file(s). Awaiting your confirmation before parsing (FR-3.3).`, 'info');
      await loadFiles();
      onChanged();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleOverrideType = async (fileId: number, recordType: string) => {
    try {
      await apiFetch(`/api/cases/${caseId}/files/${fileId}/record-type`, {
        method: 'PATCH',
        body: JSON.stringify({ record_type: recordType }),
      });
      setFiles((prev) => prev.map((f) => (f.id === fileId ? { ...f, assigned_record_type: recordType } : f)));
      onToast(`Updated record type to ${recordType}.`, 'info');
    } catch (e: any) {
      onToast(e.message, 'err');
    }
  };

  const handleParse = async () => {
    if (selected.length === 0) {
      onToast('Select at least one file to parse.', 'warn');
      return;
    }
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/parse`, {
        method: 'POST',
        body: JSON.stringify({ file_ids: selected }),
      });
      onToast(
        `Import ${res.status}: ${res.findings_count} finding(s) recalculated (${res.disputed_count} disputed).`,
        res.status === 'COMPLETED' ? 'info' : 'warn'
      );
      await loadFiles();
      onChanged();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleOcr = async (fileId: number) => {
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/files/${fileId}/ocr`, { method: 'POST' });
      onToast(res.message || `OCR processed ${res.pages_processed} page(s).`, res.status === 'COMPLETED' ? 'info' : 'warn');
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const toggleSelect = (id: number) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const statusBadge = (st: string) => {
    if (st === 'PARSED') return 'bg-emerald-50 text-emerald-800 border-emerald-200';
    if (st === 'PARTIAL' || st === 'NEEDS_OCR') return 'bg-amber-50 text-amber-900 border-amber-300';
    if (st === 'ERROR' || st === 'UNSUPPORTED') return 'bg-red-50 text-red-800 border-red-200';
    if (st === 'PARSING') return 'bg-blue-50 text-blue-800 border-blue-200';
    return 'bg-slate-100 text-slate-700 border-slate-200';
  };

  return (
    <div className="p-6 space-y-5 max-w-6xl">
      {/* Assigned Evidence Folder (FR-2.2, FR-4.2, FR-12.6) */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2.5">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Assigned Local Evidence Folder (Read-Only · Generated outputs excluded from scans)
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={folderInput}
            onChange={(e) => setFolderInput(e.target.value)}
            placeholder="e.g. C:\path\to\case_evidence"
            className="flex-1 min-w-[260px] px-3 py-1.5 rounded-md border border-slate-300 font-mono text-xs"
          />
          <button
            onClick={handleAssignFolder}
            disabled={busy}
            className="px-3 py-1.5 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-800"
          >
            Save Folder
          </button>
          <button
            onClick={handleScan}
            disabled={busy}
            className="px-3 py-1.5 rounded-md bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <FolderSearch className="w-3.5 h-3.5" />
            {t.scanFolder}
          </button>
          <button
            onClick={handleParse}
            disabled={busy || selected.length === 0}
            className="px-3 py-1.5 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {t.parseSelected} ({selected.length})
          </button>
        </div>
      </div>

      {/* Inventory Table (FR-3.2 .. FR-3.5, FR-4.1) */}
      <div className="rounded-lg border border-slate-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between bg-slate-50">
          <h2 className="text-sm font-semibold text-slate-900">File Inventory ({files.length})</h2>
          <span className="text-xs text-slate-500">SHA-256 computed on raw bytes before processing (FR-4.1)</span>
        </div>

        {files.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No files inventoried yet. Click <strong>{t.scanFolder}</strong> to inspect the assigned folder without modifying or auto-parsing any file.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-white border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="px-3 py-2 w-8"></th>
                  <th className="px-3 py-2 font-semibold">File Name</th>
                  <th className="px-3 py-2 font-semibold">Format</th>
                  <th className="px-3 py-2 font-semibold">Record Type</th>
                  <th className="px-3 py-2 font-semibold">Size</th>
                  <th className="px-3 py-2 font-semibold">SHA-256 (prefix)</th>
                  <th className="px-3 py-2 font-semibold">Status & Summary</th>
                  <th className="px-3 py-2 font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {files.map((f) => {
                  const canSelect = f.status !== 'UNSUPPORTED' && f.status !== 'ERROR';
                  return (
                    <tr key={f.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          disabled={!canSelect}
                          checked={selected.includes(f.id)}
                          onChange={() => toggleSelect(f.id)}
                          aria-label={`Select ${f.file_name}`}
                          className="rounded border-slate-300"
                        />
                      </td>
                      <td className="px-3 py-2 font-medium text-slate-900">{f.file_name}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{f.file_format}</td>
                      <td className="px-3 py-2">
                        <select
                          value={f.assigned_record_type}
                          onChange={(e) => handleOverrideType(f.id, e.target.value)}
                          className="px-1.5 py-0.5 rounded border border-slate-300 bg-white text-[11px] font-semibold"
                        >
                          {RECORD_TYPES.map((rt) => (
                            <option key={rt} value={rt}>
                              {rt}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="px-3 py-2 tabular-nums text-slate-600">{(f.file_size_bytes / 1024).toFixed(1)} KB</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-500" title={f.sha256_hash}>
                        {f.sha256_hash ? f.sha256_hash.slice(0, 12) + '…' : '—'}
                      </td>
                      <td className="px-3 py-2">
                        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10.5px] font-semibold ${statusBadge(f.status)}`}>
                          {f.status === 'PARSED' ? <CheckCircle2 className="w-3 h-3" /> : f.status === 'UNSUPPORTED' || f.status === 'ERROR' ? <FileX className="w-3 h-3" /> : <AlertTriangle className="w-3 h-3" />}
                          {f.status}
                        </span>
                        <div className="text-[11px] text-slate-500 mt-0.5">{f.status_reason}</div>
                      </td>
                      <td className="px-3 py-2">
                        {f.status === 'NEEDS_OCR' && (
                          <button
                            onClick={() => handleOcr(f.id)}
                            disabled={busy}
                            className="px-2 py-1 rounded border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-[11px] font-semibold inline-flex items-center gap-1"
                          >
                            <ScanLine className="w-3 h-3" />
                            Run OCR
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Rejected Rows Table (FR-5.6 — never silently discarded!) */}
      <div className="rounded-lg border border-slate-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">
            {t.rejectedRows} ({rejected.length})
          </h2>
          <span className="text-xs text-slate-500">Surfaced transparently with physical row & reason (FR-5.6)</span>
        </div>
        {rejected.length === 0 ? (
          <div className="p-4 text-xs text-slate-500">No rejected rows in this case.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-white border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-semibold">Source File</th>
                  <th className="px-3 py-2 font-semibold">Physical Ref</th>
                  <th className="px-3 py-2 font-semibold">Reason</th>
                  <th className="px-3 py-2 font-semibold">Raw Snippet</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rejected.map((r) => (
                  <tr key={r.id} className="bg-amber-50/20">
                    <td className="px-3 py-2 font-medium text-slate-900">{r.file_name}</td>
                    <td className="px-3 py-2 font-mono text-slate-700">{r.physical_ref}</td>
                    <td className="px-3 py-2 text-red-800 font-medium">{r.reason}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-slate-600 max-w-sm truncate">{r.raw_snippet}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
