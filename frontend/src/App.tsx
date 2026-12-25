import React, { useEffect, useState, useCallback } from 'react';
import {
  Shield,
  LayoutDashboard,
  FolderOpen,
  MessageSquare,
  FileText,
  Lock,
  LogOut,
  Plus,
  Languages,
  AlertTriangle,
  Database,
  X,
  GitCompare,
} from 'lucide-react';
import { apiFetch, Citation, getToken, setToken, User } from './api';
import { Lang, UI_TEXT } from './i18n';
import { ReviewSequenceView } from './components/ReviewSequenceView';
import { CaseQueueView, QueueFilters } from './components/CaseQueueView';
import { ChallengeDemoView } from './components/ChallengeDemoView';
import { OverviewView } from './components/OverviewView';
import { EvidenceView } from './components/EvidenceView';
import { ChatView } from './components/ChatView';
import { DocumentsView } from './components/DocumentsView';
import { EvidenceInspector } from './components/EvidenceInspector';
import { AdminView } from './components/AdminView';

type Tab = 'queue' | 'review' | 'records' | 'chat' | 'notes' | 'challenge' | 'overview';

export function App() {
  const [lang, setLang] = useState<Lang>('en');
  const t = UI_TEXT[lang];

  const [user, setUser] = useState<User | null>(null);
  const [isLocked, setIsLocked] = useState(false);
  const [health, setHealth] = useState<any>(null);

  // Login form
  const [username, setUsername] = useState('io_officer');
  const [password, setPassword] = useState('CaseLens@IO2026');
  const [authErr, setAuthErr] = useState<string | null>(null);
  const [unlockPassword, setUnlockPassword] = useState('');

  // Cases & workspace
  const [cases, setCases] = useState<any[]>([]);
  const [activeCaseId, setActiveCaseId] = useState<number | null>(null);
  const [caseDetail, setCaseDetail] = useState<any>(null);
  const [tab, setTab] = useState<Tab>('review');
  const [queueFilters, setQueueFilters] = useState<QueueFilters>({
    q: '', status: '', unit: '', dateFrom: '', dateTo: '', pendingOnly: false,
  });
  const [queueScrollTop, setQueueScrollTop] = useState(0);
  const [inspectorCitation, setInspectorCitation] = useState<Citation | null>(null);
  const isHosted = health?.runtime_mode === 'hosted';
  const [pendingChatPrompt, setPendingChatPrompt] = useState<string | undefined>(undefined);
  const [toast, setToast] = useState<{ msg: string; tone: 'info' | 'warn' | 'err' } | null>(null);

  // New case modal
  const [showNewCase, setShowNewCase] = useState(false);
  const [newCase, setNewCase] = useState({
    crime_number: '',
    title: '',
    incident_date: '2026-12-20',
    station: 'Cyber Crime PS',
    district: 'Chennai',
    description: '',
    evidence_folder: '',
  });

  const showToast = useCallback((msg: string, tone: 'info' | 'warn' | 'err' = 'info') => {
    setToast({ msg, tone });
    setTimeout(() => setToast((cur) => (cur?.msg === msg ? null : cur)), 4500);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && inspectorCitation) {
        setInspectorCitation(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [inspectorCitation]);

  useEffect(() => {
    apiFetch('/api/health').then(setHealth).catch(() => {});
    if (getToken()) {
      apiFetch<User>('/api/auth/me')
        .then((u) => {
          setUser(u);
          setIsLocked(!!u.is_locked);
        })
        .catch(() => setToken(null));
    }
  }, []);

  const loadCases = useCallback(async () => {
    if (!user || user.role !== 'IO') return;
    try {
      const list = await apiFetch<any[]>('/api/cases');
      setCases(list);
      if (list.length > 0 && (activeCaseId === null || !list.some((c) => c.id === activeCaseId))) {
        const preferred = list.find((c) => (c.display_ref || c.crime_number).startsWith('SYN-2026-001')) || list[0];
        setActiveCaseId(preferred.id);
      }
    } catch (e: any) {
      if (e.status === 423) setIsLocked(true);
    }
  }, [user, activeCaseId]);

  const loadCaseDetail = useCallback(async () => {
    if (!user || user.role !== 'IO' || !activeCaseId || isLocked) return;
    try {
      const d = await apiFetch(`/api/cases/${activeCaseId}`);
      setCaseDetail(d);
    } catch (e: any) {
      if (e.status === 423) setIsLocked(true);
      else showToast(e.message, 'err');
    }
  }, [user, activeCaseId, isLocked, showToast]);

  useEffect(() => {
    loadCases();
  }, [loadCases]);

  useEffect(() => {
    loadCaseDetail();
  }, [loadCaseDetail]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthErr(null);
    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      });
      setToken(res.access_token);
      setUser(res.user);
      setIsLocked(false);
      setActiveCaseId(null);
    } catch (err: any) {
      setAuthErr(err.message);
    }
  };

  const handleLogout = async () => {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    setToken(null);
    setUser(null);
    setCaseDetail(null);
    setIsLocked(false);
  };

  const handleLock = async () => {
    try {
      await apiFetch('/api/auth/lock', { method: 'POST' });
      setIsLocked(true);
    } catch (err: any) {
      showToast(err.message, 'err');
    }
  };

  const handleUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch('/api/auth/unlock', {
        method: 'POST',
        body: JSON.stringify({ password: unlockPassword }),
      });
      setUnlockPassword('');
      setIsLocked(false);
      showToast('Unlocked.', 'info');
    } catch (err: any) {
      showToast(err.message, 'err');
    }
  };

  const handleCreateCase = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const created = await apiFetch('/api/cases', {
        method: 'POST',
        body: JSON.stringify({
          ...newCase,
          evidence_folder: newCase.evidence_folder.trim() || null,
        }),
      });
      setShowNewCase(false);
      setNewCase({
        crime_number: '',
        title: '',
        incident_date: '2026-12-20',
        station: 'Cyber Crime PS',
        district: 'Chennai',
        description: '',
        evidence_folder: '',
      });
      await loadCases();
      setActiveCaseId(created.id);
      showToast(`Created case ${created.crime_number}.`, 'info');
    } catch (err: any) {
      showToast(err.message, 'err');
    }
  };

  const handleStartHostedSession = async () => {
    setAuthErr(null);
    try {
      const res = await apiFetch('/api/hosted/session', { method: 'POST' });
      setToken(res.access_token);
      setUser(res.user);
      setIsLocked(false);
      setActiveCaseId(null);
      setTab('review');
    } catch (err: any) {
      setAuthErr(err.message);
    }
  };

  // Sign-In Screen (strictly hides default creds, admin role & local paths in hosted mode!)
  if (!user) {
    return (
      <div className="min-h-screen bg-[#F6F7F9] flex flex-col items-center justify-center p-6">
        <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white shadow-sm p-7 space-y-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-lg bg-blue-700 text-white flex items-center justify-center">
                <Shield className="w-5 h-5" />
              </div>
              <div>
                <h1 className="text-lg font-bold text-slate-900 leading-tight">{t.appName}</h1>
                <p className="text-[11px] text-slate-500">{isHosted ? (lang === 'ta' ? 'இணையக் குற்ற விசாரணைப் பணியிடம்' : 'Cybercrime case review workspace') : t.subtitle}</p>
              </div>
            </div>
            <button
              onClick={() => setLang(lang === 'en' ? 'ta' : 'en')}
              className="px-2.5 py-1 rounded border border-slate-200 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 inline-flex items-center gap-1"
            >
              <Languages className="w-3.5 h-3.5" />
              {lang === 'en' ? 'தமிழ்' : 'EN'}
            </button>
          </div>

          {isHosted ? (
            <div className="space-y-4">
              <div className="rounded-lg bg-[#F1F6F5] px-4 py-4 text-slate-900">
                <h2 className="text-base font-semibold">{lang === 'ta' ? 'வழக்குப் பதிவுகளை ஆய்வு செய்யுங்கள்' : 'Review a case file'}</h2>
                <p className="mt-1 text-sm leading-relaxed text-slate-600">
                  {lang === 'ta'
                    ? 'புகாரைப் படித்து, ஆதாரப் பதிவுகளை ஒப்பிட்டு, ஒப்படைப்புக் குறிப்பைத் தயாரியுங்கள்.'
                    : 'Read the complaint, compare the source records, and prepare a cited handover note.'}
                </p>
              </div>
              {authErr && (
                <div className="p-2.5 rounded border border-red-200 bg-red-50 text-xs text-red-800">{authErr}</div>
              )}
              <button
                type="button"
                onClick={handleStartHostedSession}
                className="w-full py-2.5 rounded-md bg-[#2A7B7C] hover:bg-[#1F5E5F] text-white text-sm font-semibold"
              >
                {lang === 'ta' ? 'பணியிடத்தைத் திறக்கவும்' : 'Open case workspace'}
              </button>
              <p className="text-xs leading-relaxed text-slate-600">
                {lang === 'ta'
                  ? 'மாதிரி வழக்குகள் மட்டும். உண்மையான வழக்குப் பதிவுகளைப் பதிவேற்ற வேண்டாம்.'
                  : 'Sample cases only. Please do not upload real case records.'}
              </p>
            </div>
          ) : (
            <>
              <div className="flex gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => { setUsername('io_officer'); setPassword('CaseLens@IO2026'); }}
                  className={`flex-1 py-2 rounded-md border font-semibold ${username === 'io_officer' ? 'border-blue-700 bg-blue-50 text-blue-800' : 'border-slate-200 bg-slate-50 text-slate-700'}`}
                >
                  Investigating Officer
                </button>
                <button
                  type="button"
                  onClick={() => { setUsername('admin_user'); setPassword('CaseLens@Admin2026'); }}
                  className={`flex-1 py-2 rounded-md border font-semibold ${username === 'admin_user' ? 'border-blue-700 bg-blue-50 text-blue-800' : 'border-slate-200 bg-slate-50 text-slate-700'}`}
                >
                  Administrator
                </button>
              </div>

              <form onSubmit={handleLogin} className="space-y-3">
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-slate-700">{t.username}</span>
                  <input
                    type="text"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="w-full px-3 py-2 rounded-md border border-slate-300 text-sm"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-slate-700">{t.password}</span>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full px-3 py-2 rounded-md border border-slate-300 text-sm"
                  />
                </label>
                {authErr && (
                  <div className="p-2.5 rounded border border-red-200 bg-red-50 text-xs text-red-800">{authErr}</div>
                )}
                <button
                  type="submit"
                  className="w-full py-2.5 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-sm font-semibold"
                >
                  {t.signIn}
                </button>
              </form>
            </>
          )}

          <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1">
              <Database className="w-3.5 h-3.5 text-emerald-700" />
              {isHosted ? (lang === 'ta' ? 'தற்காலிகப் பணியிடம்' : 'Temporary workspace') : t.offlineLocal}
            </span>
            {!isHosted && <span className="font-mono">{health?.active_model || 'local-model'}</span>}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col overflow-hidden bg-[#F6F7F9]">
      {/* Active-Case Top Header */}
      <header className="h-14 shrink-0 bg-white border-b border-slate-200 px-4 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-2 shrink-0">
            <div className="w-7 h-7 rounded-md bg-blue-700 text-white flex items-center justify-center">
              <Shield className="w-4 h-4" />
            </div>
            <span className="font-bold text-slate-900 text-sm">{t.appName}</span>
          </div>
          {user.role === 'IO' && caseDetail?.case && (
            <>
              <span className="text-slate-300">|</span>
              <div className="min-w-0 flex items-center gap-2">
                <span className="font-mono text-xs font-semibold text-blue-800 bg-blue-50 border border-blue-200 px-2 py-0.5 rounded shrink-0">
                  {caseDetail.case.display_ref || caseDetail.case.crime_number}
                </span>
                <span className="text-xs font-medium text-slate-700 truncate max-w-[260px]">
                  {caseDetail.case.title}
                </span>
                {caseDetail.case.is_synthetic && (
                  <span className="hidden lg:inline-block px-1.5 py-0.5 rounded bg-slate-100 border border-slate-300 text-[10px] font-semibold text-slate-600 shrink-0">
                    {isHosted ? (lang === 'ta' ? 'மாதிரி வழக்கு' : 'Sample case') : t.syntheticBadge}
                  </span>
                )}
              </div>
            </>
          )}
          {user.role === 'ADMIN' && (
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-300 text-[11px] font-semibold text-slate-700">
              ADMINISTRATOR
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <span className="hidden xl:inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-100 text-[11px] text-slate-600 font-medium">
            <Database className="w-3 h-3 text-emerald-700" />
            {isHosted
              ? `Hosted · ${health?.groq_configured ? `Groq ${health?.active_model}` : 'Deterministic Fallback'}`
              : `127.0.0.1 · ${health?.ollama_ready ? `Ollama ${health?.active_model}` : 'Deterministic SQL'}`}
          </span>
          <button
            onClick={() => setLang(lang === 'en' ? 'ta' : 'en')}
            className="px-2.5 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 inline-flex items-center gap-1"
          >
            <Languages className="w-3.5 h-3.5" />
            {lang === 'en' ? 'தமிழ்' : 'EN'}
          </button>
          <button
            onClick={handleLock}
            title={t.lockApp}
            className="p-1.5 rounded border border-slate-300 bg-white hover:bg-slate-50 text-slate-700"
          >
            <Lock className="w-4 h-4" />
          </button>
          <button
            onClick={handleLogout}
            className="px-2.5 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 inline-flex items-center gap-1"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{t.signOut}</span>
          </button>
        </div>
      </header>

      {/* Main Body */}
      {user.role === 'ADMIN' ? (
        <AdminView lang={lang} onToast={showToast} />
      ) : (
        <div className="flex-1 flex overflow-hidden">
          {/* Left Navigation Rail + Case List */}
          <aside className="w-56 shrink-0 bg-white border-r border-slate-200 flex flex-col overflow-hidden">
            <div className="p-3 space-y-1 border-b border-slate-200">
              {([
                { id: 'queue', label: 'Case Queue', icon: Database },
                { id: 'review', label: 'Review the Sequence', icon: GitCompare },
                { id: 'records', label: 'Records Received', icon: FolderOpen },
                { id: 'chat', label: 'Ask Assistant', icon: MessageSquare },
                { id: 'notes', label: 'Case Review Note', icon: FileText },
                { id: 'overview', label: 'Case Summary', icon: LayoutDashboard },
              ] as const).map((item) => {
                const Icon = item.icon;
                const active = tab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => setTab(item.id)}
                    className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-xs font-semibold transition ${
                      active
                        ? 'bg-blue-50 text-blue-800 border border-blue-200'
                        : 'text-slate-700 hover:bg-slate-50 border border-transparent'
                    }`}
                  >
                    <Icon className="w-4 h-4 shrink-0" />
                    <span className="truncate">{item.label}</span>
                    {item.id === 'overview' && (caseDetail?.summary?.disputed_findings_count || 0) > 0 && (
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600 ml-auto shrink-0" />
                    )}
                  </button>
                );
              })}
            </div>

            {/* Case List */}
            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {cases.some((c) => (c.display_ref || c.crime_number).startsWith('SYN-2026-003')) && (
                <button
                  onClick={() => {
                    const prac = cases.find((c) => (c.display_ref || c.crime_number).startsWith('SYN-2026-003'));
                    if (prac) {
                      setActiveCaseId(prac.id);
                      setTab('review');
                      setInspectorCitation(null);
                    }
                  }}
                  className="w-full py-2 px-2.5 rounded-lg bg-[#2A7B7C] hover:bg-[#1F5E5F] text-white text-xs font-semibold flex items-center justify-center gap-1.5 shadow-sm"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Try a new case
                </button>
              )}
              <div className="flex items-center justify-between px-1 pt-1">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{t.cases}</span>
                {!isHosted && (
                  <button
                    onClick={() => setShowNewCase(true)}
                    className="text-blue-700 hover:text-blue-900 inline-flex items-center gap-0.5 text-[11px] font-semibold"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    {t.newCase}
                  </button>
                )}
              </div>
              {cases.map((c) => {
                const active = c.id === activeCaseId;
                return (
                  <button
                    key={c.id}
                    onClick={() => { setActiveCaseId(c.id); setInspectorCitation(null); }}
                    className={`w-full text-left p-2.5 rounded-md border text-xs space-y-1 ${
                      active ? 'border-blue-700 bg-blue-50/70' : 'border-slate-200 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono font-semibold text-slate-900 text-[11px]">{c.display_ref || c.crime_number}</span>
                      {c.disputed_count > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[9.5px] font-semibold">
                          {c.disputed_count} disp.
                        </span>
                      )}
                    </div>
                    <div className="text-slate-600 text-[11px] truncate">{c.title}</div>
                    <div className="text-[10px] text-slate-400">
                      {c.parsed_count}/{c.file_count} files · {c.cross_links_count} linked
                    </div>
                  </button>
                );
              })}
            </div>
          </aside>

          {/* Main Workspace */}
          <main className="flex-1 overflow-y-auto flex flex-col">
            {tab === 'queue' ? (
              <CaseQueueView
                filters={queueFilters}
                onFiltersChange={setQueueFilters}
                savedScrollTop={queueScrollTop}
                onSaveScrollTop={setQueueScrollTop}
                activeCaseId={activeCaseId}
                onOpenCase={(id) => {
                  setActiveCaseId(id);
                  setInspectorCitation(null);
                  setTab('review');
                }}
              />
            ) : !caseDetail ? (
              <div className="p-8 text-sm text-slate-500">{t.loading}</div>
            ) : tab === 'review' ? (
              <ReviewSequenceView
                detail={caseDetail}
                lang={lang}
                demoMode={health?.demo_mode !== false}
                onSelectCitation={setInspectorCitation}
                onOpenAssistant={() => setTab('chat')}
                onRefresh={() => { loadCaseDetail(); loadCases(); }}
                onToast={showToast}
              />
            ) : tab === 'records' ? (
              <EvidenceView
                caseId={caseDetail.case.id}
                caseData={caseDetail.case}
                lang={lang}
                onChanged={() => { loadCaseDetail(); loadCases(); }}
                onToast={showToast}
              />
            ) : tab === 'chat' ? (
              <ChatView
                caseId={caseDetail.case.id}
                lang={lang}
                initialPrompt={pendingChatPrompt}
                onClearInitialPrompt={() => setPendingChatPrompt(undefined)}
                onSelectCitation={setInspectorCitation}
                onToast={showToast}
              />
            ) : tab === 'notes' ? (
              <DocumentsView
                caseId={caseDetail.case.id}
                lang={lang}
                onToast={showToast}
              />
            ) : tab === 'challenge' ? (
              <ChallengeDemoView
                detail={caseDetail}
                demoMode={health?.demo_mode !== false}
                onSelectCitation={setInspectorCitation}
                onRefresh={() => { loadCaseDetail(); loadCases(); }}
                onToast={showToast}
              />
            ) : (
              <OverviewView
                detail={caseDetail}
                lang={lang}
                onSelectCitation={setInspectorCitation}
                onRefresh={() => { loadCaseDetail(); loadCases(); }}
                onOpenChatWithPrompt={(p) => { setPendingChatPrompt(p); setTab('chat'); }}
                onToast={showToast}
              />
            )}
          </main>

          {/* Collapsible Right Evidence Inspector */}
          {activeCaseId && (
            <EvidenceInspector
              caseId={activeCaseId}
              citation={inspectorCitation}
              onClose={() => setInspectorCitation(null)}
              onProcessPending={async (fileId, fileName) => {
                try {
                  const res = await apiFetch(`/api/cases/${activeCaseId}/parse`, {
                    method: 'POST',
                    body: JSON.stringify({ file_ids: [fileId] }),
                  });
                  const verId = res.files_processed?.[0]?.evidence_version_id || null;
                  showToast(`Processed and archived ${fileName}.`, 'info');
                  await loadCaseDetail();
                  await loadCases();
                  setInspectorCitation({
                    case_id: activeCaseId,
                    crime_number: caseDetail?.case?.crime_number || '',
                    source_file: fileName,
                    source_ref: 'Row 2',
                    record_type: 'BANK',
                    evidence_version_id: verId,
                    excerpt: 'Processed and archived receipt.',
                  });
                } catch (err: any) {
                  showToast(err.message, 'err');
                }
              }}
              lang={lang}
            />
          )}
        </div>
      )}

      {/* Inactivity Lock Screen Overlay (FR-1.4) */}
      {isLocked && (
        <div className="fixed inset-0 z-50 bg-slate-900/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form onSubmit={handleUnlock} className="w-full max-w-sm bg-white rounded-xl border border-slate-200 p-6 space-y-4 shadow-xl">
            <div className="flex items-center gap-2 text-slate-900">
              <Lock className="w-5 h-5 text-blue-700" />
              <h2 className="text-base font-bold">{t.lockedTitle}</h2>
            </div>
            <p className="text-xs text-slate-600">{t.lockedDesc}</p>
            <input
              type="password"
              required
              autoFocus
              value={unlockPassword}
              onChange={(e) => setUnlockPassword(e.target.value)}
              placeholder={t.password}
              className="w-full px-3 py-2 rounded-md border border-slate-300 text-sm"
            />
            <button type="submit" className="w-full py-2 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-sm font-semibold">
              {t.unlock}
            </button>
          </form>
        </div>
      )}

      {/* New Case Modal (FR-2.1, FR-2.2) */}
      {showNewCase && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form onSubmit={handleCreateCase} className="w-full max-w-lg bg-white rounded-xl border border-slate-200 p-6 space-y-3 shadow-xl text-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-900">{t.newCase}</h2>
              <button type="button" onClick={() => setShowNewCase(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input required placeholder="Crime Number" value={newCase.crime_number} onChange={(e) => setNewCase({ ...newCase, crime_number: e.target.value })} className="px-2.5 py-2 rounded border border-slate-300" />
              <input required type="date" value={newCase.incident_date} onChange={(e) => setNewCase({ ...newCase, incident_date: e.target.value })} className="px-2.5 py-2 rounded border border-slate-300" />
            </div>
            <input required placeholder="Case Title" value={newCase.title} onChange={(e) => setNewCase({ ...newCase, title: e.target.value })} className="w-full px-2.5 py-2 rounded border border-slate-300" />
            <div className="grid grid-cols-2 gap-2">
              <input required placeholder="Police Station" value={newCase.station} onChange={(e) => setNewCase({ ...newCase, station: e.target.value })} className="px-2.5 py-2 rounded border border-slate-300" />
              <input required placeholder="District" value={newCase.district} onChange={(e) => setNewCase({ ...newCase, district: e.target.value })} className="px-2.5 py-2 rounded border border-slate-300" />
            </div>
            <textarea required rows={2} placeholder="Case description" value={newCase.description} onChange={(e) => setNewCase({ ...newCase, description: e.target.value })} className="w-full px-2.5 py-2 rounded border border-slate-300" />
            {!isHosted && (
              <input placeholder="Local evidence folder path (optional, assign manually)" value={newCase.evidence_folder} onChange={(e) => setNewCase({ ...newCase, evidence_folder: e.target.value })} className="w-full px-2.5 py-2 rounded border border-slate-300 font-mono" />
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewCase(false)} className="px-3 py-2 rounded border border-slate-300">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded bg-blue-700 text-white font-semibold">Create Case</button>
            </div>
          </form>
        </div>
      )}

      {/* Toast */}
      {toast && (
        <div
          className={`fixed bottom-4 left-1/2 -translate-x-1/2 z-50 px-4 py-2.5 rounded-lg border shadow-md text-xs font-medium max-w-lg ${
            toast.tone === 'err'
              ? 'bg-red-50 border-red-300 text-red-900'
              : toast.tone === 'warn'
              ? 'bg-amber-50 border-amber-300 text-amber-900'
              : 'bg-slate-900 border-slate-900 text-white'
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}

export default App;
