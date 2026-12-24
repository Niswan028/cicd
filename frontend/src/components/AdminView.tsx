import React, { useEffect, useState, useCallback } from 'react';
import { Users, ScrollText, Cpu, ShieldOff, Download } from 'lucide-react';
import { apiFetch, downloadProtectedFile } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  lang: Lang;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

export const AdminView: React.FC<Props> = ({ lang, onToast }) => {
  const t = UI_TEXT[lang];
  const [tab, setTab] = useState<'users' | 'audit' | 'models' | 'anonymize'>('audit');
  const [users, setUsers] = useState<any[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [modelsData, setModelsData] = useState<any>({ models: [], ollama_ready: false, ollama_local_tags: [] });
  const [cases, setCases] = useState<any[]>([]);
  const [anonPreview, setAnonPreview] = useState<any>(null);

  // New user form
  const [newUser, setNewUser] = useState({ username: '', full_name: '', role: 'IO', password: '' });

  const loadTab = useCallback(async () => {
    try {
      if (tab === 'users') setUsers(await apiFetch('/api/admin/users'));
      if (tab === 'audit') setAudit(await apiFetch('/api/admin/audit-log?limit=200'));
      if (tab === 'models') setModelsData(await apiFetch('/api/admin/models'));
      if (tab === 'anonymize') setCases(await apiFetch('/api/admin/cases-summary'));
    } catch (e: any) {
      onToast(e.message, 'err');
    }
  }, [tab, onToast]);

  useEffect(() => {
    loadTab();
  }, [loadTab]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch('/api/admin/users', { method: 'POST', body: JSON.stringify(newUser) });
      setNewUser({ username: '', full_name: '', role: 'IO', password: '' });
      await loadTab();
      onToast('User account created (password hashed with bcrypt).', 'info');
    } catch (err: any) {
      onToast(err.message, 'err');
    }
  };

  const handleAnonymize = async (caseId: number) => {
    try {
      const res = await apiFetch(`/api/admin/cases/${caseId}/anonymize-export`);
      setAnonPreview(res);
      onToast(`Anonymized export generated (${res.redacted_entities_count} entities redacted).`, 'info');
    } catch (err: any) {
      onToast(err.message, 'err');
    }
  };

  const navItems = [
    { id: 'audit', label: t.adminAudit, icon: ScrollText },
    { id: 'users', label: t.adminUsers, icon: Users },
    { id: 'models', label: t.adminModels, icon: Cpu },
    { id: 'anonymize', label: t.adminAnonymize, icon: ShieldOff },
  ] as const;

  return (
    <div className="flex flex-1 overflow-hidden">
      <nav className="w-56 shrink-0 bg-white border-r border-slate-200 p-3 space-y-1">
        <div className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Administrator Console
        </div>
        {navItems.map((n) => {
          const Icon = n.icon;
          return (
            <button
              key={n.id}
              onClick={() => setTab(n.id)}
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-md text-xs font-semibold ${
                tab === n.id ? 'bg-blue-50 text-blue-800 border border-blue-200' : 'text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Icon className="w-4 h-4" />
              {n.label}
            </button>
          );
        })}
        <div className="mt-4 p-2.5 rounded border border-slate-200 bg-slate-50 text-[11px] text-slate-600">
          Backend RBAC enforced (FR-1.3): Administrators cannot chat, parse evidence, or generate documents.
        </div>
      </nav>

      <main className="flex-1 overflow-y-auto p-6 space-y-4">
        {tab === 'audit' && (
          <>
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-slate-900">Append-Only Audit Log (FR-13.1, FR-13.2)</h2>
                <p className="text-xs text-slate-500">Enforced by PostgreSQL trigger — no role can edit or delete entries.</p>
              </div>
              <button
                onClick={() => downloadProtectedFile('/api/admin/audit-log/export?fmt=csv', 'caselens_audit_log.csv')}
                className="px-3 py-1.5 rounded-md bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                {t.exportCsv}
              </button>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                  <tr>
                    <th className="px-3 py-2 font-semibold">ID</th>
                    <th className="px-3 py-2 font-semibold">Time</th>
                    <th className="px-3 py-2 font-semibold">User</th>
                    <th className="px-3 py-2 font-semibold">Action</th>
                    <th className="px-3 py-2 font-semibold">Case / File</th>
                    <th className="px-3 py-2 font-semibold">Host</th>
                    <th className="px-3 py-2 font-semibold">Model</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {audit.map((row) => (
                    <tr key={row.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2 font-mono text-slate-500">{row.id}</td>
                      <td className="px-3 py-2 tabular-nums text-slate-600 whitespace-nowrap">
                        {new Date(row.event_time).toLocaleString()}
                      </td>
                      <td className="px-3 py-2 font-medium text-slate-900">
                        {row.username || '—'} <span className="text-slate-400">({row.user_role || '—'})</span>
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-blue-800 font-semibold">{row.action}</td>
                      <td className="px-3 py-2 text-slate-700">{row.crime_number || ''} {row.source_file_ref || ''}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-500">{row.computer_name}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-500">{row.model_version || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'users' && (
          <div className="space-y-4 max-w-4xl">
            <h2 className="text-base font-semibold text-slate-900">{t.adminUsers}</h2>
            <form onSubmit={handleCreateUser} className="rounded-lg border border-slate-200 bg-white p-4 grid grid-cols-1 md:grid-cols-5 gap-2 text-xs">
              <input required placeholder="Username" value={newUser.username} onChange={(e) => setNewUser({ ...newUser, username: e.target.value })} className="px-2.5 py-1.5 rounded border border-slate-300" />
              <input required placeholder="Full Name" value={newUser.full_name} onChange={(e) => setNewUser({ ...newUser, full_name: e.target.value })} className="px-2.5 py-1.5 rounded border border-slate-300" />
              <select value={newUser.role} onChange={(e) => setNewUser({ ...newUser, role: e.target.value })} className="px-2.5 py-1.5 rounded border border-slate-300">
                <option value="IO">IO</option>
                <option value="ADMIN">ADMIN</option>
              </select>
              <input required type="password" minLength={6} placeholder="Password (min 6)" value={newUser.password} onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} className="px-2.5 py-1.5 rounded border border-slate-300" />
              <button type="submit" className="px-3 py-1.5 rounded bg-blue-700 text-white font-semibold">Create User</button>
            </form>
            <div className="rounded-lg border border-slate-200 bg-white overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                  <tr>
                    <th className="px-3 py-2">Username</th>
                    <th className="px-3 py-2">Full Name</th>
                    <th className="px-3 py-2">Role</th>
                    <th className="px-3 py-2">Lock (min)</th>
                    <th className="px-3 py-2">Last Login</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="px-3 py-2 font-mono font-semibold">{u.username}</td>
                      <td className="px-3 py-2">{u.full_name}</td>
                      <td className="px-3 py-2 font-semibold text-blue-800">{u.role}</td>
                      <td className="px-3 py-2 tabular-nums">{u.inactivity_lock_minutes}</td>
                      <td className="px-3 py-2 text-slate-500">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : 'Never'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === 'models' && (
          <div className="space-y-4 max-w-4xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">{t.adminModels} (FR-15.2, FR-15.9)</h2>
              <span className={`px-2 py-1 rounded text-xs font-semibold border ${modelsData.ollama_ready ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : 'bg-amber-50 border-amber-300 text-amber-900'}`}>
                Local Ollama: {modelsData.ollama_ready ? 'ONLINE (127.0.0.1)' : 'OFFLINE / Deterministic Fallback'}
              </span>
            </div>
            <div className="space-y-3">
              {modelsData.models.map((m: any) => (
                <div key={m.id} className="rounded-lg border border-slate-200 bg-white p-4 space-y-1.5 text-xs">
                  <div className="flex items-center justify-between">
                    <div className="text-sm font-semibold text-slate-900">{m.model_name} · {m.version}</div>
                    {m.is_active && <span className="px-2 py-0.5 rounded bg-blue-50 border border-blue-200 text-blue-800 font-semibold">ACTIVE</span>}
                  </div>
                  <div className="text-slate-600"><strong>License:</strong> {m.license}</div>
                  <div className="text-slate-600 font-mono text-[11px] break-all"><strong>SHA-256:</strong> {m.sha256_hash}</div>
                  <div className="text-slate-600"><strong>Languages:</strong> {m.supported_languages}</div>
                  <div className="text-slate-600"><strong>Min Hardware:</strong> {m.min_hardware}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === 'anonymize' && (
          <div className="space-y-4 max-w-5xl">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Anonymized Case Export (FR-15.6)</h2>
              <p className="text-xs text-slate-500">Redacts names, phones, IMEIs, IMSIs, UPI IDs, PANs, emails & IPs before sharing any data with the dev team.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {cases.map((c) => (
                <button
                  key={c.id}
                  onClick={() => handleAnonymize(c.id)}
                  className="px-3 py-2 rounded-md border border-slate-300 bg-white hover:bg-blue-50 text-xs font-semibold text-slate-800"
                >
                  Anonymize {c.crime_number} ({c.status})
                </button>
              ))}
            </div>
            {anonPreview && (
              <pre className="rounded-lg border border-slate-200 bg-slate-900 text-slate-100 p-4 text-[11px] overflow-x-auto max-h-96 font-mono">
                {JSON.stringify(anonPreview, null, 2)}
              </pre>
            )}
          </div>
        )}
      </main>
    </div>
  );
};
