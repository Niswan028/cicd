import React, { useEffect, useState, useCallback } from 'react';
import { FileText, Download, Plus, AlertCircle, ShieldCheck } from 'lucide-react';
import { apiFetch, downloadProtectedFile } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  caseId: number;
  lang: Lang;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

export const DocumentsView: React.FC<Props> = ({ caseId, lang, onToast }) => {
  const t = UI_TEXT[lang];
  const [templates, setTemplates] = useState<any[]>([]);
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedTplId, setSelectedTplId] = useState<number | null>(null);
  const [extraFields, setExtraFields] = useState<Record<string, string>>({});
  const [missingFields, setMissingFields] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  // New template creator
  const [showNewTpl, setShowNewTpl] = useState(false);
  const [newTplName, setNewTplName] = useState('');
  const [newTplType, setNewTplType] = useState<'REPORT' | 'LETTER' | 'EMAIL'>('LETTER');
  const [newTplBody, setNewTplBody] = useState('');

  const loadAll = useCallback(async () => {
    try {
      const [tpls, ds] = await Promise.all([
        apiFetch<any[]>('/api/templates'),
        apiFetch<any[]>(`/api/cases/${caseId}/documents`),
      ]);
      setTemplates(tpls);
      setDocs(ds);
      if (tpls.length > 0 && selectedTplId === null) {
        setSelectedTplId(tpls[0].id);
      }
    } catch (e: any) {
      onToast(e.message, 'err');
    }
  }, [caseId, selectedTplId, onToast]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const activeTpl = templates.find((x) => x.id === selectedTplId);

  useEffect(() => {
    if (!activeTpl) return;
    apiFetch(`/api/cases/${caseId}/documents/check-fields`, {
      method: 'POST',
      body: JSON.stringify({ template_id: activeTpl.id, extra_fields: extraFields }),
    })
      .then((res) => setMissingFields(res.missing_fields || []))
      .catch(() => {});
  }, [activeTpl?.id, caseId, extraFields]);

  const handleGenerate = async () => {
    if (!activeTpl) return;
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/documents/generate`, {
        method: 'POST',
        body: JSON.stringify({ template_id: activeTpl.id, extra_fields: extraFields }),
      });
      onToast(`Generated ${res.generated.length} file(s) (versioned & SHA-256 hashed).`, 'info');
      await loadAll();
    } catch (e: any) {
      if (e.detail?.missing_fields) {
        setMissingFields(e.detail.missing_fields);
        onToast(`Fill missing mandatory fields first: ${e.detail.missing_fields.join(', ')}`, 'warn');
      } else {
        onToast(e.message, 'err');
      }
    } finally {
      setBusy(false);
    }
  };

  const handleSaveTemplate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await apiFetch('/api/templates', {
        method: 'POST',
        body: JSON.stringify({
          name: newTplName,
          doc_type: newTplType,
          body_text: newTplBody,
          required_fields: [],
        }),
      });
      setShowNewTpl(false);
      setNewTplName('');
      setNewTplBody('');
      await loadAll();
      setSelectedTplId(res.id);
      onToast(`Template "${res.name}" saved for reuse (FR-12.2).`, 'info');
    } catch (err: any) {
      onToast(err.message, 'err');
    }
  };

  return (
    <div className="p-6 space-y-6 max-w-6xl">
      {/* Generator Panel */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{t.generateDoc}</h2>
            <p className="text-xs text-slate-500">{t.emailDraftNote}</p>
          </div>
          <button
            onClick={() => setShowNewTpl((v) => !v)}
            className="px-3 py-1.5 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold inline-flex items-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" />
            Save New Template
          </button>
        </div>

        {showNewTpl && (
          <form onSubmit={handleSaveTemplate} className="rounded border border-blue-200 bg-blue-50/40 p-4 space-y-2.5 text-xs">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
              <input
                required
                value={newTplName}
                onChange={(e) => setNewTplName(e.target.value)}
                placeholder="Template name"
                className="md:col-span-2 px-2.5 py-1.5 rounded border border-slate-300 bg-white"
              />
              <select
                value={newTplType}
                onChange={(e) => setNewTplType(e.target.value as any)}
                className="px-2.5 py-1.5 rounded border border-slate-300 bg-white"
              >
                <option value="REPORT">REPORT (PDF+DOCX)</option>
                <option value="LETTER">LETTER (PDF+DOCX)</option>
                <option value="EMAIL">EMAIL DRAFT (TXT)</option>
              </select>
            </div>
            <textarea
              required
              rows={4}
              value={newTplBody}
              onChange={(e) => setNewTplBody(e.target.value)}
              placeholder="Use {{crime_number}}, {{station}}, {{findings_summary}}, or any custom {{field_name}}…"
              className="w-full px-2.5 py-1.5 rounded border border-slate-300 bg-white font-mono"
            />
            <button type="submit" className="px-3 py-1.5 rounded bg-blue-700 text-white font-semibold">
              Save Template for Reuse
            </button>
          </form>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="space-y-1.5">
            <div className="text-xs font-semibold text-slate-600">{t.templates}</div>
            {templates.map((tpl) => (
              <button
                key={tpl.id}
                onClick={() => setSelectedTplId(tpl.id)}
                className={`w-full text-left px-3 py-2.5 rounded-md border text-xs ${
                  selectedTplId === tpl.id
                    ? 'border-blue-700 bg-blue-50 text-blue-900'
                    : 'border-slate-200 bg-white hover:bg-slate-50 text-slate-700'
                }`}
              >
                <div className="font-semibold flex items-center justify-between gap-2">
                  <span className="truncate">{tpl.name}</span>
                  <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] shrink-0">
                    {tpl.doc_type}
                  </span>
                </div>
                <div className="text-[11px] text-slate-500 mt-0.5 line-clamp-2">{tpl.description}</div>
              </button>
            ))}
          </div>

          <div className="lg:col-span-2 space-y-3">
            {activeTpl && (
              <>
                <div className="p-3 rounded border border-slate-200 bg-slate-50 text-xs flex items-start gap-2">
                  <ShieldCheck className="w-4 h-4 text-blue-700 shrink-0 mt-0.5" />
                  <div>
                    <strong>FR-4.3 Metadata Rule ({activeTpl.doc_type}): </strong>
                    {activeTpl.doc_type === 'REPORT'
                      ? 'Includes case number, source file names & SHA-256 hashes, generating user, timestamp, and exact processed-extract disclaimer.'
                      : 'Includes case number, generating user, and timestamp ONLY. Source file names, hashes, and report disclaimer are omitted.'}
                  </div>
                </div>

                {missingFields.length > 0 && (
                  <div className="p-3 rounded border border-amber-300 bg-amber-50/70 space-y-2 text-xs">
                    <div className="font-semibold text-amber-900 flex items-center gap-1.5">
                      <AlertCircle className="w-4 h-4" />
                      Missing mandatory fields — fill before generation (FR-12.3):
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      {missingFields.map((fld) => (
                        <label key={fld} className="block space-y-0.5">
                          <span className="font-medium text-slate-700">{fld}</span>
                          <input
                            type="text"
                            value={extraFields[fld] || ''}
                            onChange={(e) => setExtraFields((prev) => ({ ...prev, [fld]: e.target.value }))}
                            placeholder={`Enter ${fld}`}
                            className="w-full px-2.5 py-1.5 rounded border border-amber-300 bg-white text-xs"
                          />
                        </label>
                      ))}
                    </div>
                  </div>
                )}

                <div className="flex items-center gap-2 pt-1">
                  <button
                    onClick={handleGenerate}
                    disabled={busy}
                    className="px-4 py-2 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
                  >
                    <FileText className="w-4 h-4" />
                    Generate {activeTpl.doc_type === 'EMAIL' ? 'Plain-Text Draft' : 'PDF + DOCX (New Version)'}
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Generated Outputs History (FR-4.4, FR-12.6) */}
      <div className="rounded-lg border border-slate-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">
            {t.outputHistory} ({docs.length})
          </h2>
          <span className="text-xs text-slate-500">Versioned & never overwrites earlier exports (FR-4.4)</span>
        </div>
        {docs.length === 0 ? (
          <div className="p-6 text-xs text-slate-500 text-center">No documents generated for this case yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-white border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-semibold">Document</th>
                  <th className="px-3 py-2 font-semibold">Type / Format</th>
                  <th className="px-3 py-2 font-semibold">Ver</th>
                  <th className="px-3 py-2 font-semibold">Author</th>
                  <th className="px-3 py-2 font-semibold">Output SHA-256</th>
                  <th className="px-3 py-2 font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docs.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-medium text-slate-900">{d.file_name}</td>
                    <td className="px-3 py-2 text-slate-600">{d.doc_type} · {d.format}</td>
                    <td className="px-3 py-2 font-semibold text-blue-700">v{d.version_num}</td>
                    <td className="px-3 py-2 text-slate-600">{d.author_username}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-slate-500" title={d.sha256_hash}>
                      {d.sha256_hash.slice(0, 14)}…
                    </td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => downloadProtectedFile(`/api/cases/${caseId}/documents/${d.id}/download`, d.file_name)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 font-medium text-slate-800"
                      >
                        <Download className="w-3 h-3" />
                        Download
                      </button>
                    </td>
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
