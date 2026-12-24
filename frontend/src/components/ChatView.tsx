import React, { useEffect, useState, useRef } from 'react';
import { Send, Link2, Terminal, Scale, ShieldAlert, ChevronDown, ChevronRight } from 'lucide-react';
import { apiFetch, Citation, ToolStep } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  caseId: number;
  lang: Lang;
  initialPrompt?: string;
  onClearInitialPrompt?: () => void;
  onSelectCitation: (c: Citation) => void;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

const SAMPLE_PROMPTS = [
  { label: 'Payment after call?', text: 'Was the payment recorded after the call?' },
  { label: 'தமிழ் (பணம்/அழைப்பு)', text: 'அழைப்புக்குப் பிறகு பணம் அனுப்பப்பட்டதா?' },
  { label: 'Tanglish', text: 'Indha case-la payment call-ku apporam nadandhucha? What changed?' },
  { label: 'What next?', text: 'What next steps should I take based on gaps in the case data?' },
  { label: 'Legal provisions (asked)', text: 'Which legal sections might apply to these case facts?' },
  { label: 'Cross-case links', text: 'Are there any common links with my other cases?' },
  { label: 'Abstain test', text: 'What was the suspect flight ticket number?' },
];

function renderRichText(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g);
  return parts.map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**')) {
      return <strong key={i} className="font-semibold text-slate-900">{p.slice(2, -2)}</strong>;
    }
    if (p.startsWith('`') && p.endsWith('`')) {
      return <code key={i} className="px-1 py-0.5 rounded bg-slate-100 font-mono text-[12px] text-slate-800">{p.slice(1, -1)}</code>;
    }
    if (p.startsWith('*') && p.endsWith('*') && p.length > 2) {
      return <em key={i} className="italic text-slate-600">{p.slice(1, -1)}</em>;
    }
    return <React.Fragment key={i}>{p}</React.Fragment>;
  });
}

export const ChatView: React.FC<Props> = ({
  caseId,
  lang,
  initialPrompt,
  onClearInitialPrompt,
  onSelectCitation,
  onToast,
}) => {
  const t = UI_TEXT[lang];
  const [messages, setMessages] = useState<any[]>([]);
  const [input, setInput] = useState('');
  const [useLlm, setUseLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [openTrace, setOpenTrace] = useState<Record<number, boolean>>({});
  const endRef = useRef<HTMLDivElement>(null);

  const loadHistory = async () => {
    try {
      const res = await apiFetch(`/api/cases/${caseId}/chat`);
      setMessages(res.messages || []);
    } catch (e: any) {
      onToast(e.message, 'err');
    }
  };

  useEffect(() => {
    loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  useEffect(() => {
    if (initialPrompt) {
      setInput(initialPrompt);
      onClearInitialPrompt?.();
    }
  }, [initialPrompt, onClearInitialPrompt]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length]);

  const sendMessage = async (textToSend?: string) => {
    const msg = (textToSend ?? input).trim();
    if (!msg || busy) return;
    setBusy(true);
    setInput('');
    try {
      await apiFetch(`/api/cases/${caseId}/chat`, {
        method: 'POST',
        body: JSON.stringify({ message: msg, use_llm: useLlm }),
      });
      await loadHistory();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col h-full bg-[#F6F7F9]">
      {/* Quick Prompts Bar */}
      <div className="px-5 py-2.5 bg-white border-b border-slate-200 flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold text-slate-500 mr-1">Prompts:</span>
        {SAMPLE_PROMPTS.map((p) => (
          <button
            key={p.label}
            onClick={() => sendMessage(p.text)}
            disabled={busy}
            className="px-2.5 py-1 rounded-full border border-slate-200 bg-slate-50 hover:bg-blue-50 hover:border-blue-200 hover:text-blue-800 text-[11px] font-medium text-slate-700 disabled:opacity-50"
          >
            {p.label}
          </button>
        ))}
        <label className="ml-auto inline-flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer">
          <input
            type="checkbox"
            checked={useLlm}
            onChange={(e) => setUseLlm(e.target.checked)}
            className="rounded border-slate-300"
          />
          Local Ollama prose
        </label>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
        {messages.length === 0 && (
          <div className="max-w-xl mx-auto mt-12 rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center space-y-2">
            <div className="text-sm font-semibold text-slate-900">Case-Isolated Investigation Chat</div>
            <p className="text-xs text-slate-500">
              Ask questions in English, Tamil (தமிழ்), or mixed language. Every factual claim cites a verified source row or abstains if missing. Chat memory never crosses between cases (FR-11.3).
            </p>
          </div>
        )}

        {messages.map((m) => {
          const isUser = m.role === 'user';
          const citations: Citation[] = m.citations || [];
          const traces: ToolStep[] = m.tool_trace || [];
          const traceExpanded = !!openTrace[m.id];

          return (
            <div key={m.id} className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
              <div
                className={`max-w-[85%] rounded-lg border px-4 py-3 text-sm leading-relaxed space-y-2 ${
                  isUser
                    ? 'bg-blue-700 text-white border-blue-700'
                    : m.abstained
                    ? 'bg-amber-50/70 text-slate-900 border-amber-300'
                    : 'bg-white text-slate-900 border-slate-200'
                }`}
              >
                {!isUser && (m.is_legal_advisory || m.abstained) && (
                  <div className="flex flex-wrap gap-1.5 pb-1">
                    {m.is_legal_advisory && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-100 border border-amber-300 text-[10.5px] font-semibold text-amber-900">
                        <Scale className="w-3 h-3" />
                        ADVISORY — Legal Cell Review Required (FR-10.2)
                      </span>
                    )}
                    {m.abstained && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-100 border border-amber-300 text-[10.5px] font-semibold text-amber-900">
                        <ShieldAlert className="w-3 h-3" />
                        Abstained — Not in Case Records (FR-7.4)
                      </span>
                    )}
                  </div>
                )}

                <div className="whitespace-pre-wrap break-words">
                  {isUser ? m.content : renderRichText(m.content)}
                </div>

                {/* Clickable Citations */}
                {!isUser && citations.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-100">
                    {citations.map((c, idx) => (
                      <button
                        key={idx}
                        onClick={() => onSelectCitation(c)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-800"
                      >
                        <Link2 className="w-3 h-3" />
                        {c.source_file} · {c.source_ref}
                      </button>
                    ))}
                  </div>
                )}

                {/* Concise Agent Activity Panel */}
                {!isUser && traces.length > 0 && (
                  <div className="pt-1.5 border-t border-slate-100">
                    <button
                      onClick={() => setOpenTrace((prev) => ({ ...prev, [m.id]: !traceExpanded }))}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 hover:text-slate-800"
                    >
                      {traceExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                      <Terminal className="w-3 h-3" />
                      {t.agentActivity}: {traces.length} check(s)
                    </button>
                    {traceExpanded && (
                      <div className="mt-2 space-y-1.5 bg-slate-50 rounded border border-slate-200 p-2.5 text-[11px]">
                        {traces.map((tr, i) => (
                          <div key={i} className="space-y-0.5 pb-1.5 border-b border-slate-200/70 last:border-b-0 last:pb-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono font-semibold text-blue-800">{tr.tool}()</span>
                              {tr.selection_mode && (
                                <span className={`px-1.5 py-0.2 rounded text-[10px] font-semibold border ${
                                  tr.selection_mode === 'ollama-tool-select'
                                    ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                                    : tr.selection_mode === 'app-policy-supplement'
                                    ? 'bg-blue-50 text-blue-800 border-blue-200'
                                    : 'bg-amber-50 text-amber-900 border-amber-200'
                                }`}>
                                  {tr.selection_mode}
                                </span>
                              )}
                              {tr.validation_status && (
                                <span className="text-[10px] font-mono text-slate-600">{tr.validation_status}</span>
                              )}
                              <span className="text-slate-500">· {tr.records_used} rec(s)</span>
                            </div>
                            {tr.prompted_by_result && (
                              <div className="text-[10.5px] text-slate-500"><strong>Prompted by:</strong> {tr.prompted_by_result}</div>
                            )}
                            <div className="text-slate-700">{tr.reason}</div>
                            <div className="text-slate-500">{tr.result_preview}</div>
                            {tr.evidence_version_ids && tr.evidence_version_ids.length > 0 && (
                              <div className="text-[10px] font-mono text-slate-500">
                                Evidence version IDs: [{tr.evidence_version_ids.join(', ')}]
                              </div>
                            )}
                          </div>
                        ))}
                        {m.model_version && (
                          <div className="pt-1 border-t border-slate-200 text-[10.5px] text-slate-500 font-mono">
                            Model logged: {m.model_version}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        {busy && <div className="text-xs text-slate-500 px-2">Checking local PostgreSQL records & running read-only tools…</div>}
        <div ref={endRef} />
      </div>

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage();
        }}
        className="p-3 bg-white border-t border-slate-200 flex items-center gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={t.askPlaceholder}
          className="flex-1 px-3 py-2 rounded-md border border-slate-300 text-sm focus:border-blue-600"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          className="px-4 py-2 rounded-md bg-blue-700 hover:bg-blue-800 text-white text-sm font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          <Send className="w-4 h-4" />
          {t.send}
        </button>
      </form>
    </div>
  );
};
