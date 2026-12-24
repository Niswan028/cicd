import React, { useEffect, useState, useRef, useCallback } from 'react';
import { Search, Filter, ChevronRight, RefreshCw, AlertTriangle, Clock } from 'lucide-react';
import { apiFetch } from '../api';

export interface QueueFilters {
  q: string;
  status: string;
  unit: string;
  dateFrom: string;
  dateTo: string;
  pendingOnly: boolean;
}

interface Props {
  filters: QueueFilters;
  onFiltersChange: (f: QueueFilters) => void;
  savedScrollTop: number;
  onSaveScrollTop: (y: number) => void;
  onOpenCase: (caseId: number) => void;
  activeCaseId: number | null;
}

interface QueueRow {
  id: number;
  crime_number: string;
  display_ref?: string;
  ncrp_ack_masked?: string;
  title: string;
  reported_amount_inr?: number;
  status: string;
  station: string;
  incident_date: string;
  last_activity_at: string;
  has_pending_verification: boolean;
  is_practice?: boolean;
  is_synthetic?: boolean;
}

function fmtRelativeTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export const CaseQueueView: React.FC<Props> = ({
  filters,
  onFiltersChange,
  savedScrollTop,
  onSaveScrollTop,
  onOpenCase,
  activeCaseId,
}) => {
  const [items, setItems] = useState<QueueRow[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const restoredRef = useRef(false);

  const buildParams = useCallback(
    (cursor?: string) => {
      const p = new URLSearchParams();
      if (filters.q.trim()) p.set('q', filters.q.trim());
      if (filters.status) p.set('status', filters.status);
      if (filters.unit.trim()) p.set('unit', filters.unit.trim());
      if (filters.dateFrom) p.set('date_from', filters.dateFrom);
      if (filters.dateTo) p.set('date_to', filters.dateTo);
      if (filters.pendingOnly) p.set('pending_only', 'true');
      p.set('limit', '25');
      if (cursor) p.set('cursor', cursor);
      return p.toString();
    },
    [filters]
  );

  const loadFirstPage = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await apiFetch<{ items: QueueRow[]; next_cursor: string | null; has_more: boolean }>(
        `/api/cases/queue?${buildParams()}`
      );
      setItems(res.items || []);
      setNextCursor(res.next_cursor);
      setHasMore(!!res.has_more);
    } catch (e: any) {
      setErr(e.message || 'Could not load case queue.');
    } finally {
      setLoading(false);
    }
  }, [buildParams]);

  const loadMore = async () => {
    if (!hasMore || !nextCursor || loadingMore) return;
    setLoadingMore(true);
    setErr(null);
    try {
      const res = await apiFetch<{ items: QueueRow[]; next_cursor: string | null; has_more: boolean }>(
        `/api/cases/queue?${buildParams(nextCursor)}`
      );
      setItems((prev) => [...prev, ...(res.items || [])]);
      setNextCursor(res.next_cursor);
      setHasMore(!!res.has_more);
    } catch (e: any) {
      setErr(e.message || 'Could not load next page.');
    } finally {
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    const t = setTimeout(() => {
      loadFirstPage();
    }, 150);
    return () => clearTimeout(t);
  }, [loadFirstPage]);

  // Restore scroll position once after returning from a case
  useEffect(() => {
    if (!loading && !restoredRef.current && scrollRef.current && savedScrollTop > 0) {
      scrollRef.current.scrollTop = savedScrollTop;
      restoredRef.current = true;
    }
  }, [loading, savedScrollTop]);

  const handleOpen = (id: number) => {
    if (scrollRef.current) onSaveScrollTop(scrollRef.current.scrollTop);
    onOpenCase(id);
  };

  return (
    <div
      ref={scrollRef}
      onScroll={(e) => onSaveScrollTop((e.target as HTMLDivElement).scrollTop)}
      className="h-full overflow-y-auto bg-[#F8F6F2] text-slate-900"
    >
      <div className="p-4 max-w-[1260px] mx-auto space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-base font-bold text-slate-900">Case Queue</h1>
            <p className="text-xs text-slate-600">
              Server-side filtered queue with cursor pagination · Sorted by latest activity
            </p>
          </div>
          <button
            onClick={loadFirstPage}
            disabled={loading}
            className="px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-xs font-semibold text-slate-700 inline-flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        {/* Search & Filters */}
        <section className="rounded-xl border border-[#E2DDD4] bg-white p-3 shadow-sm space-y-2.5 text-xs">
          <div className="grid grid-cols-1 md:grid-cols-[1.5fr_1fr_1fr_auto] gap-2">
            <label className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={filters.q}
                onChange={(e) => onFiltersChange({ ...filters, q: e.target.value })}
                placeholder="Exact or prefix lookup: Case No. or NCRP Ack…"
                className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-[#D8D2C8] bg-[#F8F6F2] text-xs"
              />
            </label>
            <select
              value={filters.status}
              onChange={(e) => onFiltersChange({ ...filters, status: e.target.value })}
              aria-label="Filter by case status"
              className="px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-[#F8F6F2] text-xs"
            >
              <option value="">All statuses</option>
              <option value="ACTIVE">Active</option>
              <option value="UNDER_REVIEW">Under review</option>
              <option value="CLOSED">Closed</option>
            </select>
            <input
              type="text"
              value={filters.unit}
              onChange={(e) => onFiltersChange({ ...filters, unit: e.target.value })}
              placeholder="Assigned unit (exact)"
              aria-label="Filter by assigned unit"
              className="px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-[#F8F6F2] text-xs"
            />
            <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-[#F8F6F2] font-medium text-slate-700 cursor-pointer whitespace-nowrap">
              <input
                type="checkbox"
                checked={filters.pendingOnly}
                onChange={(e) => onFiltersChange({ ...filters, pendingOnly: e.target.checked })}
              />
              Pending verification
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1 font-medium">
              <Filter className="w-3 h-3" /> Incident date:
            </span>
            <input
              type="date"
              value={filters.dateFrom}
              onChange={(e) => onFiltersChange({ ...filters, dateFrom: e.target.value })}
              aria-label="Incident date from"
              className="px-2 py-1 rounded border border-[#D8D2C8] bg-[#F8F6F2]"
            />
            <span>to</span>
            <input
              type="date"
              value={filters.dateTo}
              onChange={(e) => onFiltersChange({ ...filters, dateTo: e.target.value })}
              aria-label="Incident date to"
              className="px-2 py-1 rounded border border-[#D8D2C8] bg-[#F8F6F2]"
            />
            {(filters.q || filters.status || filters.unit || filters.dateFrom || filters.dateTo || filters.pendingOnly) && (
              <button
                onClick={() =>
                  onFiltersChange({ q: '', status: '', unit: '', dateFrom: '', dateTo: '', pendingOnly: false })
                }
                className="ml-auto text-[#1F5E5F] font-semibold hover:underline"
              >
                Clear filters
              </button>
            )}
          </div>
        </section>

        {err && (
          <div className="p-3 rounded-lg border border-red-200 bg-red-50 text-xs text-red-800">{err}</div>
        )}

        {/* Queue Rows Table */}
        <section className="rounded-xl border border-[#E2DDD4] bg-white shadow-sm overflow-hidden">
          <div className="hidden md:grid grid-cols-[1.2fr_1.4fr_0.7fr_0.9fr_1.1fr_0.9fr_28px] gap-2 px-4 py-2 bg-[#F1EDE6] border-b border-[#E2DDD4] text-[10.5px] font-bold uppercase tracking-wider text-slate-600">
            <div>Reference</div>
            <div>Case Title</div>
            <div className="text-right">Amount</div>
            <div>Status</div>
            <div>Assigned Unit</div>
            <div className="text-right">Last Activity</div>
            <div />
          </div>

          {loading ? (
            <div className="p-8 text-center text-xs text-slate-500">Loading cases…</div>
          ) : items.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              No cases match your current search or filters.
            </div>
          ) : (
            <div className="divide-y divide-[#EFECE6]">
              {items.map((row) => {
                const refShown = row.display_ref || row.crime_number;
                const active = row.id === activeCaseId;
                return (
                  <button
                    key={row.id}
                    onClick={() => handleOpen(row.id)}
                    className={`w-full text-left grid grid-cols-1 md:grid-cols-[1.2fr_1.4fr_0.7fr_0.9fr_1.1fr_0.9fr_28px] gap-2 items-center px-4 py-2.5 text-xs transition hover:bg-[#F8F6F2] focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[#2A7B7C] ${
                      active ? 'bg-[#E6F2F2]/50' : 'bg-white'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-mono font-bold text-slate-900 truncate">{refShown}</div>
                      <div className="font-mono text-[10px] text-slate-500 truncate">
                        {row.ncrp_ack_masked || 'Not recorded'}
                      </div>
                    </div>
                    <div className="min-w-0 font-medium text-slate-800 truncate flex items-center gap-1.5">
                      <span className="truncate">{row.title}</span>
                      {row.is_practice && (
                        <span className="shrink-0 px-1.5 py-0.5 rounded bg-[#E6F2F2] text-[#1F5E5F] text-[9.5px] font-bold">
                          Practice
                        </span>
                      )}
                    </div>
                    <div className="md:text-right font-bold text-slate-900 tabular-nums">
                      ₹{Number(row.reported_amount_inr || 0).toLocaleString('en-IN')}
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-700 text-[10px] font-semibold">
                        {row.status}
                      </span>
                      {row.has_pending_verification && (
                        <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-amber-50 border border-amber-300 text-amber-900 text-[9.5px] font-semibold">
                          <AlertTriangle className="w-2.5 h-2.5" /> Pending
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-600 truncate">{row.station}</div>
                    <div className="md:text-right text-[10.5px] text-slate-500 inline-flex md:justify-end items-center gap-1 tabular-nums">
                      <Clock className="w-3 h-3 shrink-0" />
                      {fmtRelativeTime(row.last_activity_at)}
                    </div>
                    <ChevronRight className="w-4 h-4 text-slate-400 hidden md:block" />
                  </button>
                );
              })}
            </div>
          )}

          {hasMore && (
            <div className="p-3 border-t border-[#EFECE6] bg-[#F8F6F2] flex justify-center">
              <button
                onClick={loadMore}
                disabled={loadingMore}
                className="px-4 py-1.5 rounded-lg bg-white border border-[#D8D2C8] hover:bg-[#F1EDE6] text-xs font-semibold text-slate-800 disabled:opacity-50"
              >
                {loadingMore ? 'Loading next page…' : 'Load more cases'}
              </button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
