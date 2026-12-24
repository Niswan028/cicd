import React, { useEffect, useState } from 'react';
import { Phone, Landmark, Globe, AlertTriangle, Link2 } from 'lucide-react';
import { apiFetch, Citation } from '../api';
import { Lang, UI_TEXT } from '../i18n';

interface Props {
  caseId: number;
  lang: Lang;
  onSelectCitation: (c: Citation) => void;
}

export const TimelineView: React.FC<Props> = ({ caseId, lang, onSelectCitation }) => {
  const t = UI_TEXT[lang];
  const [events, setEvents] = useState<any[]>([]);
  const [filter, setFilter] = useState<'ALL' | 'CDR' | 'BANK' | 'IPDR' | 'DISPUTED'>('ALL');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    apiFetch<any[]>(`/api/cases/${caseId}/timeline`)
      .then((res) => setEvents(res || []))
      .finally(() => setLoading(false));
  }, [caseId]);

  const filtered = events.filter((e) => {
    if (filter === 'ALL') return true;
    if (filter === 'DISPUTED') return e.disputed;
    return e.event_type === filter;
  });

  const iconFor = (type: string) => {
    if (type === 'CDR') return <Phone className="w-4 h-4 text-blue-700" />;
    if (type === 'BANK') return <Landmark className="w-4 h-4 text-slate-700" />;
    return <Globe className="w-4 h-4 text-slate-600" />;
  };

  return (
    <div className="p-6 space-y-5 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{t.timeline}</h2>
          <p className="text-xs text-slate-500">Unified chronological view across CDR, Bank, and IPDR (IST). Click any citation to open the source row.</p>
        </div>
        <div className="flex items-center gap-1.5">
          {(['ALL', 'CDR', 'BANK', 'IPDR', 'DISPUTED'] as const).map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-2.5 py-1 rounded-md text-xs font-semibold border ${
                filter === f
                  ? f === 'DISPUTED'
                    ? 'bg-amber-100 border-amber-400 text-amber-900'
                    : 'bg-blue-700 border-blue-700 text-white'
                  : 'bg-white border-slate-300 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {f}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="text-sm text-slate-500">{t.loading}</div>
      ) : filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          {t.noData}
        </div>
      ) : (
        <div className="relative pl-6 border-l-2 border-slate-200 space-y-4">
          {filtered.map((ev, idx) => (
            <div key={idx} className="relative">
              <div
                className={`absolute -left-[33px] top-3 w-4 h-4 rounded-full border-2 ${
                  ev.disputed ? 'bg-amber-400 border-amber-600' : 'bg-white border-blue-700'
                }`}
              />
              <div
                className={`rounded-lg border bg-white p-4 ${
                  ev.disputed ? 'border-amber-400 bg-amber-50/40' : 'border-slate-200'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {iconFor(ev.event_type)}
                    <span className="text-xs font-semibold tabular-nums text-slate-700">{ev.display_time}</span>
                    {ev.disputed && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-100 border border-amber-300 text-[10.5px] font-semibold text-amber-900">
                        <AlertTriangle className="w-3 h-3" />
                        {t.disputed}
                      </span>
                    )}
                  </div>
                  <button
                    onClick={() => onSelectCitation(ev.citation)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-800"
                  >
                    <Link2 className="w-3 h-3" />
                    {ev.citation.source_file} · {ev.citation.source_ref}
                  </button>
                </div>
                <div className="text-sm font-semibold text-slate-900 mt-1.5">{ev.title}</div>
                <div className="text-xs text-slate-600 mt-0.5">{ev.detail}</div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
