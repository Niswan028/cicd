import React, { useEffect, useState, useRef, useCallback, useMemo } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Phone,
  Landmark,
  Plus,
  Upload,
  RotateCcw,
  Download,
  Info,
  Clock,
  CheckSquare,
  MessageSquare,
  ExternalLink,
  ClipboardCheck,
  Inbox,
} from 'lucide-react';
import { apiFetch, Citation, downloadProtectedFile, Finding, FindingSequence, FindingStatusMeta } from '../api';
import { Lang } from '../i18n';

interface Props {
  detail: any;
  lang: Lang;
  demoMode: boolean;
  onSelectCitation: (c: Citation) => void;
  onOpenAssistant: () => void;
  onRefresh: () => void;
  onToast: (msg: string, tone?: 'info' | 'warn' | 'err') => void;
}

interface TimedEvent {
  citation: Citation;
  ms: number | null;
  shortTime: string;
  label: string;
  tsTypeLabel: string;
  tsTypeExplicit: boolean | null;
  tzLabel: string;
  tzKnown: boolean | null;
  isNewSource: boolean;
}

const MONTH_MAP: Record<string, number> = {
  jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5,
  jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11,
};

function parseCitationMs(cit: Citation | null | undefined): number | null {
  if (!cit) return null;
  if (cit.timestamp_iso) {
    const parsed = Date.parse(cit.timestamp_iso);
    if (!Number.isNaN(parsed)) return parsed;
  }
  const haystack = `${cit.timestamp_ist || ''} ${cit.timestamp_raw || ''} ${cit.excerpt || ''}`;
  const mSec = haystack.match(/(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})\s*(IST|UTC)?/i);
  if (mSec) {
    const day = Number(mSec[1]);
    const mon = MONTH_MAP[mSec[2].toLowerCase()];
    const year = Number(mSec[3]);
    const hr = Number(mSec[4]);
    const min = Number(mSec[5]);
    const sec = Number(mSec[6]);
    const tz = (mSec[7] || 'IST').toUpperCase();
    if (mon !== undefined) {
      const offset = tz === 'UTC' ? 'Z' : '+05:30';
      const iso = `${year}-${String(mon + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}T${String(hr).padStart(2, '0')}:${String(min).padStart(2, '0')}:${String(sec).padStart(2, '0')}${offset}`;
      const d = Date.parse(iso);
      if (!Number.isNaN(d)) return d;
    }
  }
  const m = haystack.match(/(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+(\d{1,2}):(\d{2})\s*(AM|PM)\s*(IST|UTC)?/i);
  if (m) {
    const day = Number(m[1]);
    const mon = MONTH_MAP[m[2].toLowerCase()];
    const year = Number(m[3]);
    let hr = Number(m[4]);
    const min = Number(m[5]);
    const ap = m[6].toUpperCase();
    const tz = (m[7] || 'IST').toUpperCase();
    if (mon !== undefined) {
      if (ap === 'PM' && hr < 12) hr += 12;
      if (ap === 'AM' && hr === 12) hr = 0;
      const offset = tz === 'UTC' ? 'Z' : '+05:30';
      const iso = `${year}-${String(mon + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}T${String(hr).padStart(2, '0')}:${String(min).padStart(2, '0')}:00${offset}`;
      const d = Date.parse(iso);
      if (!Number.isNaN(d)) return d;
    }
  }
  const isoM = haystack.match(/(\d{4}-\d{2}-\d{2})[T\s](\d{2}:\d{2})(?::(\d{2}))?/);
  if (isoM) {
    const d = Date.parse(`${isoM[1]}T${isoM[2]}:${isoM[3] || '00'}+05:30`);
    if (!Number.isNaN(d)) return d;
  }
  return null;
}

function formatShortTimeIst(ms: number | null, fallback?: string | null, use24hSec = false): string {
  if (fallback && fallback.trim()) return fallback.trim();
  if (ms === null) return 'Unknown time';
  if (use24hSec) {
    const parts = new Intl.DateTimeFormat('en-GB', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
      timeZone: 'Asia/Kolkata',
    }).format(new Date(ms));
    return `${parts} IST`;
  }
  return new Intl.DateTimeFormat('en-IN', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
    timeZone: 'Asia/Kolkata',
  })
    .format(new Date(ms))
    .toUpperCase();
}

function formatTsType(raw?: string | null): string {
  if (!raw || !raw.trim()) return 'Unspecified';
  const up = raw.toUpperCase();
  if (up === 'INITIATION_TIME') return 'Initiation';
  if (up === 'LEDGER_POSTING') return 'Bank posting';
  if (up === 'SETTLEMENT_TIME') return 'Settlement';
  if (up === 'CALL_START') return 'Call start';
  if (up === 'TRANSACTION_TIME') return 'Transaction time';
  return raw
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatDeltaShort(diffSec: number): string {
  const absSec = Math.abs(diffSec);
  if (absSec % 60 === 0) {
    return `${Math.round(absSec / 60)} min`;
  }
  if (absSec < 60) {
    return `${Math.round(absSec)}s`;
  }
  const m = Math.floor(absSec / 60);
  const s = Math.round(absSec % 60);
  return `${m}m ${s}s`;
}

function exportShortLabel(cit: Citation, idx: number, seqs: FindingSequence[]): string {
  const matched = seqs.find(
    (s) =>
      s.source_citation?.source_file === cit.source_file &&
      s.source_citation?.source_ref === cit.source_ref
  );
  if (matched?.source_label) return matched.source_label;
  const low = cit.source_file.toLowerCase();
  if (low.includes('payment_app_receipt')) return 'Payment-app receipt';
  if (low.includes('bank_statement')) return 'Bank statement';
  if (low.includes('bank_export_1')) return 'Bank Export A';
  if (low.includes('bank_export_2') || low.includes('bank_response_')) return 'Bank Export B';
  return `Bank Export ${String.fromCharCode(65 + idx)}`;
}

function laneOrderSummary(callEv: TimedEvent | null, bankEv: TimedEvent, isSameMin = false): string {
  if (!callEv || callEv.ms === null || bankEv.ms === null) {
    return `${bankEv.shortTime} · ${bankEv.tsTypeLabel}`;
  }
  const diffSec = Math.round((bankEv.ms - callEv.ms) / 1000);
  if (diffSec === 0 || isSameMin) {
    return `Same recorded minute (${callEv.shortTime})`;
  }
  if (diffSec > 0) {
    return `${callEv.shortTime} call → ${bankEv.shortTime} (+${formatDeltaShort(diffSec)})`;
  }
  return `${bankEv.shortTime} → ${callEv.shortTime} call (-${formatDeltaShort(diffSec)})`;
}

export const ReviewSequenceView: React.FC<Props> = ({
  detail,
  demoMode,
  onSelectCitation,
  onOpenAssistant,
  onRefresh,
  onToast,
}) => {
  const c = detail.case;
  const caseId = c.id;
  const isSynthetic = !!c.is_synthetic;
  const isPractice = !!c.is_practice || (c.display_ref || c.crime_number).startsWith('SYN-2026-003');
  const findings: Finding[] = detail.summary?.findings || [];
  const primary: any =
    findings.find((f) => f.is_primary) ||
    findings.find((f) => f.category === 'CORRELATION') ||
    findings[0] ||
    null;

  // Tamil complainant account FIRST, toggleable English translation
  const [accountLang, setAccountLang] = useState<'ta' | 'en'>('ta');
  const [files, setFiles] = useState<any[]>([]);
  const [activity, setActivity] = useState<any[]>([]);
  const [findingVersions, setFindingVersions] = useState<any[]>([]);
  const [selectedVersionNum, setSelectedVersionNum] = useState<number | 'latest'>('latest');
  const [showAddBank, setShowAddBank] = useState(false);
  const [lastImportNote, setLastImportNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showCheckReview, setShowCheckReview] = useState(false);

  // Officer note, review status, and optional funds status
  const [officerNote, setOfficerNote] = useState('');
  const [reviewStatus, setReviewStatus] = useState<'NEEDS_VERIFICATION' | 'REVIEWED'>('NEEDS_VERIFICATION');
  const [fundsStatus, setFundsStatus] = useState('');
  const [fundsSource, setFundsSource] = useState('');

  // Queued draft verification items (unresolved!)
  const [verifyItems, setVerifyItems] = useState<any[]>(c.verification_items || []);
  const [latestNoteDoc, setLatestNoteDoc] = useState<any>(null);
  const uploadRef = useRef<HTMLInputElement>(null);

  const loadAux = useCallback(async () => {
    try {
      const [fl, docs, act] = await Promise.all([
        apiFetch(`/api/cases/${caseId}/files`),
        apiFetch<any[]>(`/api/cases/${caseId}/documents`),
        apiFetch<any[]>(`/api/cases/${caseId}/activity`),
      ]);
      setFiles(fl.files || []);
      setActivity(act || []);
      const notes = (docs || []).filter((d) => d.title === 'Case Review Note' && d.format === 'PDF');
      setLatestNoteDoc(notes[0] || null);
      if (primary?.id && (!primary.case_id || primary.case_id === caseId)) {
        const vers = await apiFetch<any[]>(`/api/cases/${caseId}/findings/${primary.id}/versions`);
        setFindingVersions(vers || []);
      } else {
        setFindingVersions([]);
      }
    } catch {
      // silent
    }
  }, [caseId, primary?.id]);

  useEffect(() => {
    setSelectedVersionNum('latest');
    setLastImportNote(null);
    setShowCheckReview(false);
  }, [caseId]);

  useEffect(() => {
    loadAux();
  }, [loadAux, detail.summary?.evidence_files_parsed, primary?.current_version]);

  useEffect(() => {
    setOfficerNote(primary?.officer_note || '');
    setReviewStatus(primary?.review_status === 'REVIEWED' ? 'REVIEWED' : 'NEEDS_VERIFICATION');
    setFundsStatus(c.funds_status || '');
    setFundsSource(c.funds_status_source || '');
    setVerifyItems(c.verification_items || []);
  }, [primary?.id, primary?.officer_note, primary?.review_status, c.funds_status, c.funds_status_source, c.verification_items]);

  // Active finding view: either latest or any reopened archived revision
  const matchedVersionRow =
    selectedVersionNum === 'latest'
      ? findingVersions.find((v) => v.version_num === primary?.current_version) || findingVersions[0] || null
      : findingVersions.find((v) => v.version_num === selectedVersionNum) || null;
  const displayedVersion = selectedVersionNum === 'latest' ? primary : matchedVersionRow || primary;

  const statusMeta: FindingStatusMeta =
    (displayedVersion?.status_meta && Object.keys(displayedVersion.status_meta).length > 0
      ? displayedVersion.status_meta
      : matchedVersionRow?.status_meta) || {};

  const rel = displayedVersion?.relationship_type || primary?.relationship_type || 'AGREES';
  const isDiffEvents = rel === 'DIFFERENT_EVENTS';
  const isUnconfirmed = rel === 'UNCONFIRMED' || !!statusMeta.same_minute;
  const isDisputed = displayedVersion?.status === 'DISPUTED' || rel === 'CONFLICT' || rel === 'TIME_DIFF' || isUnconfirmed;
  const isViewingOld = selectedVersionNum !== 'latest' && primary && selectedVersionNum !== primary.current_version;

  const citations: Citation[] = displayedVersion?.citations || [];
  const sequences: FindingSequence[] = displayedVersion?.sequences || [];
  const newSourceRef: string = displayedVersion?.new_source_ref || matchedVersionRow?.new_source_ref || '';

  const callCit = citations.find((x) => x.record_type === 'CDR') || null;
  const bankCits = useMemo(() => citations.filter((x) => x.record_type === 'BANK'), [citations]);
  const hasSecondsPrecision = useMemo(
    () => citations.some((x) => (x.timestamp_short || '').includes('IST') && /:\d{2}:\d{2}/.test(x.timestamp_short || '')),
    [citations]
  );

  const callEvent: TimedEvent | null = useMemo(() => {
    if (!callCit) return null;
    const ms = parseCitationMs(callCit);
    return {
      citation: callCit,
      ms,
      shortTime: formatShortTimeIst(ms, callCit.timestamp_short, hasSecondsPrecision),
      label: 'CDR',
      tsTypeLabel: formatTsType(callCit.timestamp_type || 'CALL_START'),
      tsTypeExplicit: callCit.timestamp_type_explicit ?? null,
      tzLabel: callCit.timezone_note || 'Unknown timezone',
      tzKnown: callCit.timezone_known ?? null,
      isNewSource: false,
    };
  }, [callCit, hasSecondsPrecision]);

  const bankEvents: TimedEvent[] = useMemo(() => {
    const mapped = bankCits.map((bc, idx) => {
      const ms = parseCitationMs(bc);
      const isNew =
        bankCits.length > 1 &&
        !!newSourceRef &&
        newSourceRef.includes(bc.source_file) &&
        (!bc.source_ref || newSourceRef.includes(bc.source_ref));
      return {
        citation: bc,
        ms,
        shortTime: formatShortTimeIst(ms, bc.timestamp_short, hasSecondsPrecision),
        label: exportShortLabel(bc, idx, sequences),
        tsTypeLabel: formatTsType(bc.timestamp_type),
        tsTypeExplicit: bc.timestamp_type_explicit ?? null,
        tzLabel: bc.timezone_note || 'Unknown timezone',
        tzKnown: bc.timezone_known ?? null,
        isNewSource: isNew,
      };
    });
    return mapped.sort((a, b) => (a.ms ?? 0) - (b.ms ?? 0));
  }, [bankCits, newSourceRef, sequences, hasSecondsPrecision]);

  // Never substitute case reported amount onto a bank row whose own citation amount differs!
  const matchedAmtVal = bankCits.find((x) => x.amount_inr != null)?.amount_inr ?? c.reported_amount_inr ?? null;
  const amtStr = matchedAmtVal != null ? `₹${Number(matchedAmtVal).toLocaleString('en-IN')}` : '';
  const fmtCitAmt = (cit: Citation) =>
    cit.amount_inr != null ? `₹${Number(cit.amount_inr).toLocaleString('en-IN')}` : 'Amount n/a';
  const fmtCitDir = (cit: Citation) =>
    cit.direction === 'DEBIT' ? 'Debit' : cit.direction === 'CREDIT' ? 'Credit' : '';

  // Dynamic timeline axis & ticks strictly from cited records
  const axis = useMemo(() => {
    const allMs: number[] = [];
    if (callEvent?.ms != null) allMs.push(callEvent.ms);
    for (const ev of bankEvents) {
      if (ev.ms != null) allMs.push(ev.ms);
    }
    if (allMs.length === 0) {
      return { ticks: [] as { key: number; label: string; pct: number }[], pct: (_ms: number | null) => 50 };
    }
    let minMin = Math.floor(Math.min(...allMs) / 60000);
    let maxMin = Math.ceil(Math.max(...allMs) / 60000);
    if (minMin === maxMin) {
      minMin -= 1;
      maxMin += 1;
    }
    const spanMin = Math.max(1, maxMin - minMin);
    const toPct = (epochMin: number) => 12 + ((epochMin - minMin) / spanMin) * 76;

    const tickMins: number[] = [];
    if (spanMin <= 3) {
      for (let m = minMin; m <= maxMin; m++) tickMins.push(m);
    } else if (spanMin <= 6) {
      tickMins.push(minMin, Math.round((minMin + maxMin) / 2), maxMin);
    } else {
      for (let i = 0; i <= 2; i++) tickMins.push(Math.round(minMin + (spanMin * i) / 2));
    }
    const ticks = Array.from(new Set(tickMins)).map((m) => ({
      key: m,
      label: hasSecondsPrecision
        ? new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' }).format(new Date(m * 60000))
        : formatShortTimeIst(m * 60000),
      pct: toPct(m),
    }));
    return {
      ticks,
      pct: (ms: number | null) => (ms == null ? 50 : toPct(ms / 60000)),
    };
  }, [callEvent, bankEvents, hasSecondsPrecision]);

  // Authoritative plain-language status wording shared by header, timeline & draft note
  const plainStatusLabel =
    statusMeta.status_label ||
    (isDiffEvents
      ? 'Different transaction stages'
      : isUnconfirmed
      ? 'Order unconfirmed'
      : rel === 'TIME_DIFF'
      ? 'Payment time differs'
      : isDisputed
      ? 'Order disputed'
      : 'Pending verification');

  const plainHeadline = statusMeta.headline || displayedVersion?.title || 'No sequence finding available yet.';
  const omittedTzSources: string[] = statusMeta.omitted_tz_sources || [];
  const assumingIst = !!statusMeta.assuming_ist || omittedTzSources.length > 0;
  const implicitTypeSources: string[] = statusMeta.implicit_type_sources || [];
  const approvalUnresolved = !!statusMeta.approval_unresolved;

  const awaitingFiles = useMemo(
    () => files.filter((f) => f.status === 'READY'),
    [files]
  );

  // Dynamic "Verify next" question & backing source citation from actual evidence gap
  const verifyQuestion = useMemo(() => {
    if (isPractice && awaitingFiles.length > 0) {
      return `Review the awaiting record (${awaitingFiles[0].file_name}) under Records received to check what transaction stage it records.`;
    }
    if (statusMeta.verify_question) return statusMeta.verify_question;
    if (implicitTypeSources.length > 0 || omittedTzSources.length > 0) {
      return 'Confirm whether both bank exports record the same transaction stage and which timezone each export uses.';
    }
    return 'Confirm transaction stage and timezone across cited records before finalizing.';
  }, [isPractice, awaitingFiles, statusMeta.verify_question, implicitTypeSources, omittedTzSources]);

  const verifyCitation: Citation | null = useMemo(() => {
    if (isPractice && awaitingFiles.length > 0) {
      return {
        case_id: caseId,
        crime_number: c.crime_number,
        source_file: awaitingFiles[0].file_name,
        source_ref: 'Row 2',
        record_type: awaitingFiles[0].assigned_record_type || 'BANK',
        excerpt: 'Pending record awaiting import.',
      };
    }
    return statusMeta.verify_source_citation || bankEvents[bankEvents.length - 1]?.citation || callEvent?.citation || null;
  }, [isPractice, awaitingFiles, caseId, c.crime_number, statusMeta.verify_source_citation, bankEvents, callEvent]);

  const alreadyQueued = verifyItems.some((vi) => vi.question === verifyQuestion);

  const complaintFile = files.find((f) => f.file_name.toLowerCase().includes('complaint'));
  const hasBankB =
    bankEvents.length >= 2 ||
    files.some((f) => f.file_name.includes('bank_export_2') || f.file_name.includes('bank_response_'));

  const openComplaint = () => {
    onSelectCitation({
      case_id: caseId,
      crime_number: c.crime_number,
      source_file: complaintFile?.file_name || 'complaint_statement_syn.txt',
      source_ref: 'Lines 1-end',
      record_type: 'OTHER',
      excerpt: c.complaint_excerpt_en || c.description,
    });
  };

  const handleImportAwaitingFile = async (f: any) => {
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${caseId}/parse`, {
        method: 'POST',
        body: JSON.stringify({ file_ids: [f.id] }),
      });
      setSelectedVersionNum('latest');
      onToast(`Imported ${f.file_name} and updated timeline.`, 'info');
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleAddToDraftNote = async () => {
    if (!verifyQuestion) return;
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/draft-verification-items`, {
        method: 'POST',
        body: JSON.stringify({
          question: verifyQuestion,
          source_file: verifyCitation?.source_file || '',
          source_ref: verifyCitation?.source_ref || '',
          evidence_version_id: verifyCitation?.evidence_version_id || null,
          record_type: verifyCitation?.record_type || 'BANK',
          excerpt: verifyCitation?.excerpt || '',
        }),
      });
      setVerifyItems(res.verification_items || []);
      onToast(res.added ? 'Added unresolved question to draft note.' : 'Question is already queued in draft note.', 'info');
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleImportPreset = async (preset: 'CONFLICT' | 'AGREE' | 'DIFFERENT_EVENTS') => {
    setBusy(true);
    setShowAddBank(false);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/demo/import-bank-variant`, {
        method: 'POST',
        body: JSON.stringify({ preset }),
      });
      setSelectedVersionNum('latest');
      setLastImportNote(res.finding_changed ? res.import_note : 'No change to finding. Record imported and archived separately.');
      onToast(res.finding_changed ? res.import_note : 'No change to finding.', res.parse_result.disputed_count > 0 ? 'warn' : 'info');
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy(true);
    setShowAddBank(false);
    try {
      const fd = new FormData();
      fd.append('file', f);
      const res = await apiFetch(`/api/cases/${caseId}/upload-bank-response`, { method: 'POST', body: fd });
      setSelectedVersionNum('latest');
      setLastImportNote(res.finding_changed ? res.import_note : 'No change to finding. Record imported and archived separately.');
      onToast(res.finding_changed ? res.import_note : 'No change to finding.', res.parse_result.disputed_count > 0 ? 'warn' : 'info');
      onRefresh();
      await loadAux();
    } catch (err: any) {
      onToast(err.message, 'err');
    } finally {
      setBusy(false);
      if (uploadRef.current) uploadRef.current.value = '';
    }
  };

  const handleSaveReview = async () => {
    if (!primary) return;
    setBusy(true);
    try {
      await apiFetch(`/api/cases/${caseId}/findings/${primary.id}/review`, {
        method: 'PATCH',
        body: JSON.stringify({ officer_note: officerNote, review_status: reviewStatus }),
      });
      if (fundsStatus.trim()) {
        await apiFetch(`/api/cases/${caseId}/funds-status`, {
          method: 'PATCH',
          body: JSON.stringify({ funds_status: fundsStatus, funds_status_source: fundsSource || 'Recorded by IO' }),
        });
      }
      onToast('Saved officer review & remarks.', 'info');
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const handleExportNote = async () => {
    setBusy(true);
    try {
      const res = await apiFetch(`/api/cases/${caseId}/documents/case-review-note`, { method: 'POST' });
      const pdf = res.generated.find((d: any) => d.format === 'PDF');
      setLatestNoteDoc(pdf || res.generated[0]);
      onToast(`Draft Case Review Note v${res.generated[0].version_num} saved.`, 'info');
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
      setLastImportNote(null);
      setVerifyItems([]);
      setShowCheckReview(false);
      setSelectedVersionNum('latest');
      onToast(
        isPractice ? 'Practice case reset cleanly (other cases untouched).' : 'Synthetic session reset to baseline.',
        'info'
      );
      onRefresh();
      await loadAux();
    } catch (e: any) {
      onToast(e.message, 'err');
    } finally {
      setBusy(false);
    }
  };

  const csrText = (c.csr_number || '').trim() || 'Not recorded';
  const ackText = (c.ncrp_ack_masked || '').trim() || 'Not recorded';
  const bankA = bankEvents.find((b) => b.citation.source_file.includes('bank_export_1')) || bankEvents[0] || null;
  const unresolvedTone = isDisputed || approvalUnresolved || awaitingFiles.length > 0 || assumingIst;

  return (
    <div className="h-full overflow-y-auto bg-[#F8F6F2] text-slate-900">
      <div className="p-2.5 space-y-2 max-w-[1380px] mx-auto">
        {/* PRACTICE TASK CARD — concise, NO spoiler text revealing the answer! */}
        {isPractice && (
          <section className="rounded-xl border border-[#2A7B7C]/40 bg-[#E6F2F2]/70 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="min-w-0">
              <div className="text-[10px] font-bold uppercase tracking-wider text-[#1F5E5F]">Independent Practice Case</div>
              <p className="text-slate-900 font-medium leading-snug">
                Review the complaint. Check what each payment timestamp represents, then save a draft note that another officer can verify.
              </p>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                onClick={openComplaint}
                className="px-3 py-1.5 rounded-lg bg-[#0E1520] hover:bg-slate-800 text-white text-xs font-semibold"
              >
                Open complaint
              </button>
              {(() => {
                const pendingReceipt = awaitingFiles.find((f) => f.file_name.toLowerCase().includes('receipt'));
                const parsedReceiptEv = bankEvents.find((b) => b.citation.source_file.toLowerCase().includes('receipt'));
                if (pendingReceipt) {
                  return (
                    <button
                      onClick={() =>
                        onSelectCitation({
                          case_id: caseId,
                          crime_number: c.crime_number,
                          source_file: pendingReceipt.file_name,
                          source_ref: 'Row 2',
                          record_type: pendingReceipt.assigned_record_type || 'BANK',
                          excerpt: 'Pending receipt awaiting officer review.',
                        })
                      }
                      className="px-3 py-1.5 rounded-lg border border-amber-500 bg-amber-100 hover:bg-amber-200 text-amber-950 text-xs font-semibold"
                    >
                      Review pending receipt
                    </button>
                  );
                }
                if (parsedReceiptEv) {
                  return (
                    <button
                      onClick={() => onSelectCitation(parsedReceiptEv.citation)}
                      className="px-3 py-1.5 rounded-lg border border-[#2A7B7C] bg-white hover:bg-[#E6F2F2] text-[#1F5E5F] text-xs font-semibold"
                    >
                      Open receipt
                    </button>
                  );
                }
                return null;
              })()}
            </div>
          </section>
        )}

        {/* COMPACT CASE HEADER — finding status & actions ABOVE THE FOLD at 1280×720 */}
        <section className="rounded-xl border border-[#E2DDD4] bg-white px-3.5 py-2 shadow-sm space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0 flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <h1 className="text-[15px] font-bold text-slate-900 tracking-tight">{c.title}</h1>
              {amtStr && <span className="text-[15px] font-bold text-slate-900 tabular-nums">{amtStr}</span>}
              <span
                className={`px-2 py-0.5 rounded-full text-[10.5px] font-bold border ${
                  isDisputed
                    ? 'bg-amber-100 text-amber-950 border-amber-400'
                    : isDiffEvents
                    ? 'bg-[#E6F2F2] text-[#1F5E5F] border-[#2A7B7C]/40'
                    : 'bg-slate-100 text-slate-700 border-slate-300'
                }`}
              >
                {plainStatusLabel}
              </span>
              {assumingIst && (
                <span className="px-1.5 py-0.5 rounded bg-amber-50 border border-amber-300 text-amber-900 text-[10px] font-semibold">
                  Assuming IST
                </span>
              )}
              <span className="text-[10px] font-semibold text-slate-500 bg-[#F8F6F2] border border-[#E2DDD4] px-2 py-0.5 rounded">
                Prototype · Synthetic data · No official portal connection
              </span>
            </div>

            <div className="flex items-center gap-1.5 relative shrink-0">
              {!isPractice && (
                <button
                  onClick={() => setShowAddBank((v) => !v)}
                  disabled={busy}
                  className="px-2.5 py-1.5 rounded-lg bg-[#0E1520] hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Add bank response
                </button>
              )}
              <button
                onClick={handleExportNote}
                disabled={busy}
                className="px-2.5 py-1.5 rounded-lg bg-[#2A7B7C] hover:bg-[#1F5E5F] text-white text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50"
              >
                <FileText className="w-3.5 h-3.5" />
                Draft Note
              </button>
              {demoMode && isSynthetic && (
                <button
                  onClick={handleReset}
                  disabled={busy}
                  aria-label={isPractice ? 'Reset practice case' : 'Reset synthetic session'}
                  title={isPractice ? 'Reset practice case only' : 'Reset synthetic session'}
                  className="p-1.5 rounded-lg border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-slate-600"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                </button>
              )}

              {showAddBank && !isPractice && (
                <div className="absolute right-0 top-10 z-30 w-80 bg-white border border-[#D8D2C8] rounded-xl shadow-xl p-3 space-y-1.5 text-xs">
                  <div className="font-bold text-slate-900 pb-0.5">Import second bank export</div>
                  <button
                    onClick={() => handleImportPreset('CONFLICT')}
                    className="w-full text-left px-3 py-2 rounded-lg border border-amber-400 bg-amber-50 hover:bg-amber-100 text-amber-950"
                  >
                    <div className="font-semibold">Sample conflict fixture (Order disputed)</div>
                    <div className="text-[10.5px] text-amber-800">Same transaction event with conflicting timestamp</div>
                  </button>
                  <button
                    onClick={() => handleImportPreset('DIFFERENT_EVENTS')}
                    className="w-full text-left px-3 py-2 rounded-lg border border-[#2A7B7C]/40 bg-[#E6F2F2]/60 hover:bg-[#E6F2F2] text-slate-900"
                  >
                    <div className="font-semibold">Sample initiation log (Different stages)</div>
                    <div className="text-[10.5px] text-slate-600">Distinct transaction stage (not a conflict)</div>
                  </button>
                  <button
                    onClick={() => handleImportPreset('AGREE')}
                    className="w-full text-left px-3 py-2 rounded-lg border border-[#E2DDD4] bg-[#F8F6F2] hover:bg-[#F1EDE6] text-slate-800"
                  >
                    <div className="font-semibold">Sample matching fixture (Agrees)</div>
                    <div className="text-[10.5px] text-slate-600">Matches Bank Export A timestamp</div>
                  </button>
                  <div className="pt-1 border-t border-[#EFECE6]">
                    <input ref={uploadRef} type="file" accept=".csv,.xlsx,.xls" onChange={handleUpload} className="hidden" id="upload-bank-resp" />
                    <label htmlFor="upload-bank-resp" className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg border border-dashed border-slate-400 hover:bg-[#F8F6F2] cursor-pointer font-semibold text-slate-700">
                      <Upload className="w-3.5 h-3.5" />
                      Upload judge-edited CSV
                    </label>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Official Case Metadata Row */}
          <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-[10.5px] text-slate-600">
            <span>Channel: <strong className="text-slate-900">{c.reporting_channel || 'Not recorded'}</strong></span>
            <span>NCRP Ack: <strong className="font-mono text-slate-900">{ackText}</strong></span>
            <span>Reported: <strong className="text-slate-900 tabular-nums">{c.reported_at_display || 'Not recorded'}</strong></span>
            <span>Unit: <strong className="text-slate-900">{c.station}</strong></span>
            <span>CSR: <strong className={csrText === 'Not recorded' ? 'text-slate-400 italic font-normal' : 'text-slate-900'}>{csrText}</strong></span>
            <span>FIR / Crime No.: <strong className="font-mono text-slate-900">{c.crime_number}</strong></span>
          </div>

          {/* Complainant Tamil-First Account + Record Pills */}
          <div className="grid grid-cols-1 lg:grid-cols-[1.4fr_1fr] gap-2 items-center pt-1 border-t border-[#EFECE6]">
            <div className="flex items-start justify-between gap-2 bg-[#F8F6F2] border border-[#E2DDD4] rounded-lg px-2.5 py-1.5">
              <div className="min-w-0">
                <span className="text-[9.5px] font-bold uppercase tracking-wider text-slate-500">Complainant’s account</span>
                <p className="text-[12px] text-slate-900 font-medium leading-snug">
                  “{accountLang === 'ta'
                    ? (c.complaint_excerpt_ta || c.complaint_excerpt_en || c.description)
                    : (c.complaint_excerpt_en || c.description)}”
                </p>
              </div>
              <button
                onClick={() => setAccountLang(accountLang === 'ta' ? 'en' : 'ta')}
                className="shrink-0 px-2 py-0.5 rounded border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-[10px] font-semibold text-slate-700"
              >
                {accountLang === 'ta' ? 'EN' : 'தமிழ்'}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 text-[10.5px]">
              <button onClick={openComplaint} className="px-2 py-1 rounded border border-[#D8D2C8] bg-white hover:border-[#2A7B7C] font-medium text-slate-800">
                Complaint
              </button>
              {bankA && (
                <button onClick={() => onSelectCitation(bankA.citation)} className="px-2 py-1 rounded border border-[#D8D2C8] bg-white hover:border-[#2A7B7C] font-medium text-slate-800">
                  {bankA.label}
                </button>
              )}
              {callEvent && (
                <button onClick={() => onSelectCitation(callEvent.citation)} className="px-2 py-1 rounded border border-[#D8D2C8] bg-white hover:border-[#2A7B7C] font-medium text-slate-800">
                  Authorized CDR
                </button>
              )}
              {!isPractice && (
                <span
                  className={`px-2 py-1 rounded border font-semibold ${
                    hasBankB
                      ? isDisputed
                        ? 'border-amber-400 bg-amber-50 text-amber-950'
                        : 'border-[#2A7B7C]/50 bg-[#E6F2F2] text-[#1F5E5F]'
                      : 'border-dashed border-slate-300 bg-[#F8F6F2] text-slate-500'
                  }`}
                >
                  Bank Export B: {hasBankB ? 'Received' : 'Awaited'}
                </span>
              )}
            </div>
          </div>
        </section>

        {/* MAIN ROW: DARK TIMELINE + COMPACT VERIFY NEXT PANEL (fits cleanly at 1280×720!) */}
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)] gap-2.5 items-stretch">
          {/* LEFT: Deep Ink Review the Sequence Timeline */}
          <section className="min-w-0 rounded-xl bg-[#0E1520] text-slate-100 border border-slate-800 p-3 space-y-2 shadow-md flex flex-col">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-bold text-white tracking-tight">Review the Sequence</h2>
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] font-bold border ${
                    isDisputed
                      ? 'bg-amber-500/20 border-amber-400/70 text-amber-300'
                      : isDiffEvents
                      ? 'bg-[#2A7B7C]/30 border-[#4EA6A7]/70 text-[#B4E4E4]'
                      : 'bg-slate-800 border-slate-600 text-slate-200'
                  }`}
                >
                  {isDisputed ? <AlertTriangle className="w-3 h-3" /> : isDiffEvents ? <Info className="w-3 h-3" /> : <CheckCircle2 className="w-3 h-3 text-[#4EA6A7]" />}
                  {plainStatusLabel}
                </span>
                {assumingIst && (
                  <span className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-400/50 text-amber-200 text-[9.5px] font-semibold">
                    Assuming IST
                  </span>
                )}
              </div>

              {findingVersions.length > 1 && (
                <div className="flex items-center gap-1 text-[10.5px]">
                  <span className="text-slate-400 mr-0.5">Revision:</span>
                  {findingVersions.map((v) => {
                    const active = (selectedVersionNum === 'latest' && v.version_num === primary?.current_version) || selectedVersionNum === v.version_num;
                    return (
                      <button
                        key={v.id}
                        onClick={() => setSelectedVersionNum(v.version_num === primary?.current_version ? 'latest' : v.version_num)}
                        className={`px-2 py-0.5 rounded font-mono font-semibold border ${
                          active
                            ? 'bg-[#2A7B7C] border-[#4EA6A7] text-white'
                            : 'bg-slate-800 border-slate-700 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        v{v.version_num}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {isViewingOld && (
              <div className="px-2.5 py-1 rounded bg-slate-800 border border-[#4EA6A7]/50 text-[10.5px] text-[#B4E4E4]">
                Viewing archived finding revision v{selectedVersionNum} with its original wording, timeline, and citations.
              </div>
            )}
            {lastImportNote && !isViewingOld && (
              <div className="px-2.5 py-1 rounded bg-slate-800/90 border border-slate-700 text-[10.5px] text-slate-200">
                {lastImportNote}
              </div>
            )}

            {/* Shared Plain-Language Finding Banner */}
            <div className={`px-3 py-2 rounded-lg border text-xs ${isDisputed || statusMeta.match_ambiguity ? 'bg-amber-500/10 border-amber-400/60 text-amber-50' : 'bg-slate-900 border-slate-700 text-slate-100'}`}>
              <div className="font-bold leading-snug">{plainHeadline}</div>
              {statusMeta.match_ambiguity && statusMeta.ambiguity_warning && (
                <div className="text-[10.5px] font-semibold text-amber-300 mt-0.5">
                  Ambiguous match: {statusMeta.ambiguity_warning}
                </div>
              )}
              <div className="text-[10px] text-slate-300 mt-0.5">
                {omittedTzSources.length > 0 && `Assuming IST — timezone omitted in: ${omittedTzSources.join(', ')}. `}
                {implicitTypeSources.length > 0 && `Timestamp type not explicit in: ${implicitTypeSources.join(', ')}. `}
                Temporal proximity alone does not establish who made the call or why the payment occurred.
              </div>
            </div>

            {/* Proportional Incident Timeline Tracks */}
            <div className="rounded-lg border border-slate-800 bg-[#121B28] overflow-hidden">
              <div className="grid grid-cols-[148px_1fr] bg-slate-950/60 border-b border-slate-800 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                <div className="px-2.5 py-1.5 border-r border-slate-800">Track</div>
                <div className="relative h-6 tabular-nums">
                  {axis.ticks.map((tk) => (
                    <span key={tk.key} style={{ left: `${tk.pct}%` }} className="absolute top-1 -translate-x-1/2 whitespace-nowrap">
                      {tk.label}
                    </span>
                  ))}
                </div>
              </div>

              {!isDisputed ? (
                <div className="divide-y divide-slate-800">
                  {callEvent && (
                    <div className="grid grid-cols-[148px_1fr] items-center min-h-[54px]">
                      <div className="px-2.5 py-1.5 border-r border-slate-800 text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                        <Phone className="w-3.5 h-3.5 text-[#4EA6A7] shrink-0" />
                        <div className="min-w-0">
                          <div className="truncate">{callEvent.label}</div>
                          {callEvent.tzKnown === false && <div className="text-[9px] font-normal text-amber-300">TZ omitted</div>}
                        </div>
                      </div>
                      <div className="relative h-[52px]">
                        {axis.ticks.map((tk) => (
                          <div key={tk.key} style={{ left: `${tk.pct}%` }} className="absolute top-0 bottom-0 w-px bg-slate-800/70" />
                        ))}
                        {(() => {
                          const p = axis.pct(callEvent.ms);
                          const xAlign = p >= 78 ? '-translate-x-[88%]' : p <= 22 ? '-translate-x-[12%]' : '-translate-x-1/2';
                          return (
                            <button
                              onClick={() => onSelectCitation(callEvent.citation)}
                              style={{ left: `${p}%` }}
                              className={`absolute top-1/2 -translate-y-1/2 ${xAlign} px-2 py-1 rounded-md bg-[#2A7B7C]/30 hover:bg-[#2A7B7C]/50 border border-[#4EA6A7]/80 text-left whitespace-nowrap shadow`}
                            >
                              <div className="font-bold text-white text-[10.5px] tabular-nums">{callEvent.shortTime} · Call</div>
                              <div className="text-[9px] text-[#B4E4E4]">{callEvent.tsTypeLabel}</div>
                            </button>
                          );
                        })()}
                      </div>
                    </div>
                  )}

                  {isDiffEvents ? (
                    bankEvents.map((ev, idx) => {
                      const p = axis.pct(ev.ms);
                      const xAlign = p >= 75 ? '-translate-x-[92%]' : p <= 25 ? '-translate-x-[8%]' : '-translate-x-1/2';
                      return (
                        <div key={`${ev.citation.source_file}-${ev.citation.source_ref}-${idx}`} className="grid grid-cols-[148px_1fr] items-center min-h-[52px]">
                          <div className="px-2.5 py-1.5 border-r border-slate-800 text-[11px] font-semibold text-slate-200 flex items-center gap-1.5">
                            <Landmark className="w-3.5 h-3.5 text-[#4EA6A7] shrink-0" />
                            <div className="min-w-0">
                              <div className="truncate">{ev.tsTypeLabel}</div>
                              <div className="text-[9px] font-normal text-slate-400 truncate">
                                {callEvent ? laneOrderSummary(callEvent, ev, false) : ev.label}
                              </div>
                            </div>
                          </div>
                          <div className="relative h-[50px]">
                            {axis.ticks.map((tk) => (
                              <div key={tk.key} style={{ left: `${tk.pct}%` }} className="absolute top-0 bottom-0 w-px bg-slate-800/70" />
                            ))}
                            <button
                              onClick={() => onSelectCitation(ev.citation)}
                              style={{ left: `${p}%` }}
                              className={`absolute top-1/2 -translate-y-1/2 ${xAlign} px-2 py-1 rounded-md border bg-[#2A7B7C]/25 hover:bg-[#2A7B7C]/45 border-[#4EA6A7] text-left whitespace-nowrap shadow`}
                            >
                              <div className="font-bold text-white text-[10.5px] tabular-nums">{ev.shortTime}</div>
                              <div className="text-[9px] text-[#B4E4E4]">{ev.tsTypeLabel} · {ev.label}</div>
                            </button>
                          </div>
                        </div>
                      );
                    })
                  ) : bankEvents.length > 0 && (
                    <div className="grid grid-cols-[148px_1fr] items-center min-h-[60px]">
                      <div className="px-2.5 py-1.5 border-r border-slate-800 text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                        <Landmark className="w-3.5 h-3.5 text-slate-300 shrink-0" />
                        <div className="min-w-0">
                          <div className="truncate">{bankEvents[0]?.label || 'Bank'}</div>
                          <div className="text-[9px] font-normal text-slate-400 truncate">
                            {bankEvents.length === 1 && callEvent ? laneOrderSummary(callEvent, bankEvents[0], isUnconfirmed) : `${bankEvents.length} record(s)`}
                          </div>
                        </div>
                      </div>
                      <div className="relative h-[58px]">
                        {axis.ticks.map((tk) => (
                          <div key={tk.key} style={{ left: `${tk.pct}%` }} className="absolute top-0 bottom-0 w-px bg-slate-800/70" />
                        ))}
                        {bankEvents.map((ev, idx) => {
                          const p = axis.pct(ev.ms);
                          const xAlign = p >= 78 ? '-translate-x-[88%]' : p <= 22 ? '-translate-x-[12%]' : '-translate-x-1/2';
                          return (
                            <button
                              key={`${ev.citation.source_file}-${ev.citation.source_ref}-${idx}`}
                              onClick={() => onSelectCitation(ev.citation)}
                              style={{ left: `${p}%` }}
                              className={`absolute top-1/2 -translate-y-1/2 ${xAlign} px-2 py-1 rounded-md border text-left whitespace-nowrap shadow bg-slate-800 hover:bg-slate-700 border-slate-600`}
                            >
                              <div className="font-bold text-white text-[10.5px] tabular-nums">
                                {ev.shortTime} · {fmtCitAmt(ev.citation)}{fmtCitDir(ev.citation) ? ` ${fmtCitDir(ev.citation)}` : ''}
                              </div>
                              <div className="text-[9px] text-slate-300 flex items-center gap-1">
                                <span>{ev.tsTypeLabel}{ev.tsTypeExplicit === false ? ' (implicit)' : ''}</span>
                                {ev.tzKnown === false && <span className="text-amber-300">· TZ?</span>}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="divide-y divide-amber-500/30 split-reveal">
                  {bankEvents.map((ev, idx) => {
                    const isNew = ev.isNewSource;
                    const callLeft = callEvent ? axis.pct(callEvent.ms) : 50;
                    const bankLeft = axis.pct(ev.ms);
                    const sameMinHere = callEvent?.ms != null && ev.ms != null && Math.abs(ev.ms - callEvent.ms) < 1000;
                    const tooClose = callEvent != null && Math.abs(callLeft - bankLeft) < 20;
                    const barStart = callEvent ? Math.min(callLeft, bankLeft) : bankLeft;
                    const barWidth = callEvent ? Math.abs(callLeft - bankLeft) : 0;
                    const callAlign = callLeft >= 78 ? '-translate-x-[88%]' : callLeft <= 22 ? '-translate-x-[12%]' : '-translate-x-1/2';
                    const bankAlign = bankLeft >= 78 ? '-translate-x-[88%]' : bankLeft <= 22 ? '-translate-x-[12%]' : '-translate-x-1/2';

                    return (
                      <div
                        key={`${ev.citation.source_file}-${ev.citation.source_ref}-${idx}`}
                        className={`grid grid-cols-[148px_1fr] items-center min-h-[64px] ${
                          isNew ? 'bg-amber-500/10' : 'bg-slate-900/50'
                        }`}
                      >
                        <div className={`px-2.5 py-1.5 border-r text-[10.5px] ${isNew ? 'border-amber-500/30 text-amber-200' : 'border-slate-800 text-slate-200'}`}>
                          <div className="font-bold truncate flex items-center gap-1">
                            {ev.label}
                            {isNew && <span className="text-[9px] text-amber-300 font-semibold">★</span>}
                          </div>
                          <div className={`text-[9px] font-normal leading-tight mt-0.5 ${isNew ? 'text-amber-300/90' : 'text-slate-400'}`}>
                            {laneOrderSummary(callEvent, ev, sameMinHere)}
                          </div>
                        </div>

                        <div className="relative h-[62px]">
                          {axis.ticks.map((tk) => (
                            <div key={tk.key} style={{ left: `${tk.pct}%` }} className="absolute top-0 bottom-0 w-px bg-slate-800/70" />
                          ))}
                          {callEvent && barWidth > 0 && (
                            <div
                              style={{ left: `${barStart}%`, width: `${barWidth}%` }}
                              className={`absolute top-1/2 -translate-y-1/2 h-0.5 ${isNew ? 'bg-amber-400/70' : 'bg-slate-500/80'}`}
                            />
                          )}
                          {callEvent && (
                            <button
                              onClick={() => onSelectCitation(callEvent.citation)}
                              style={{ left: `${callLeft}%` }}
                              className={`absolute ${callAlign} px-2 py-0.5 rounded bg-[#2A7B7C]/30 hover:bg-[#2A7B7C]/50 border border-[#4EA6A7]/70 text-left text-[9.5px] whitespace-nowrap z-10 ${
                                tooClose ? 'top-1' : 'top-1/2 -translate-y-1/2'
                              }`}
                            >
                              <div className="font-bold text-white tabular-nums">{callEvent.shortTime}</div>
                              <div className="text-[8.5px] text-[#B4E4E4]">Call</div>
                            </button>
                          )}
                          <button
                            onClick={() => onSelectCitation(ev.citation)}
                            style={{ left: `${bankLeft}%` }}
                            className={`absolute ${bankAlign} px-2 py-0.5 rounded border text-left text-[9.5px] whitespace-nowrap z-10 ${
                              tooClose ? 'bottom-1' : 'top-1/2 -translate-y-1/2'
                            } ${
                              isNew
                                ? 'bg-amber-500/25 hover:bg-amber-500/35 border-amber-400 ring-1 ring-amber-400/50'
                                : 'bg-slate-800 hover:bg-slate-700 border-slate-500'
                            }`}
                          >
                            <div className={`font-bold tabular-nums ${isNew ? 'text-amber-100' : 'text-white'}`}>
                              {ev.shortTime}{isNew ? ' ★' : ''}
                            </div>
                            <div className={`text-[8.5px] ${isNew ? 'text-amber-200' : 'text-slate-300'}`}>
                              {isNew ? `${fmtCitAmt(ev.citation)} · New` : `${fmtCitAmt(ev.citation)} ${fmtCitDir(ev.citation)}`}
                              {ev.tzKnown === false ? ' · TZ?' : ''}
                              {ev.tsTypeExplicit === false ? ' · Type?' : ''}
                            </div>
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Compact Case Activity strip */}
            <div className="pt-0.5">
              <div className="text-[9.5px] font-bold uppercase tracking-wider text-slate-400 mb-1 inline-flex items-center gap-1">
                <Clock className="w-3 h-3" />
                Case Activity (receipt & review times — separate from incident timeline)
              </div>
              <div className="flex flex-wrap gap-1">
                {activity.slice(-5).map((a, i) => (
                  <div
                    key={i}
                    className={`px-1.5 py-0.5 rounded border text-[9.5px] ${
                      a.state === 'AWAITED'
                        ? 'border-dashed border-amber-400/60 bg-amber-500/10 text-amber-200'
                        : 'border-slate-700 bg-slate-900/80 text-slate-200'
                    }`}
                  >
                    <span className="font-semibold">{a.title}</span>
                    <span className="text-slate-400 ml-1">· {a.display_time}</span>
                  </div>
                ))}
              </div>
            </div>
          </section>

          {/* RIGHT: COMPACT "VERIFY NEXT" PANEL (replaces large empty chat panel!) */}
          <section className="min-w-0 rounded-xl border border-[#E2DDD4] bg-white p-3 shadow-sm flex flex-col gap-2.5 text-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                <CheckSquare className="w-4 h-4 text-amber-600" />
                Verify next
              </h2>
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded border bg-amber-50 border-amber-300 text-amber-900">
                Unresolved
              </span>
            </div>

            <div className={`rounded-lg border p-2.5 leading-snug text-[12px] font-medium ${unresolvedTone ? 'bg-amber-50/80 border-amber-300 text-amber-950' : 'bg-[#F8F6F2] border-[#E2DDD4] text-slate-800'}`}>
              {verifyQuestion}
              {verifyCitation && (
                <div className="mt-1.5 text-[10.5px] font-mono text-slate-600">
                  Source: {verifyCitation.source_file} ({verifyCitation.source_ref})
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              <button
                onClick={() => verifyCitation && onSelectCitation(verifyCitation)}
                disabled={!verifyCitation}
                className="px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-[11.5px] font-semibold text-slate-800 inline-flex items-center justify-center gap-1 disabled:opacity-40"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                Open source
              </button>
              <button
                onClick={handleAddToDraftNote}
                disabled={busy}
                className="px-2.5 py-1.5 rounded-lg bg-[#2A7B7C] hover:bg-[#1F5E5F] text-white text-[11.5px] font-semibold inline-flex items-center justify-center gap-1 disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" />
                {alreadyQueued ? 'In draft note' : 'Add to draft note'}
              </button>
            </div>

            {verifyItems.length > 0 && (
              <div className="rounded-lg border border-[#E2DDD4] bg-[#F8F6F2] px-2.5 py-1.5 space-y-1 text-[10.5px]">
                <div className="font-bold text-slate-700">Queued for draft note ({verifyItems.length} unresolved)</div>
                {verifyItems.slice(-2).map((vi) => (
                  <div key={vi.id} className="text-slate-600 truncate">
                    • {vi.question}
                  </div>
                ))}
              </div>
            )}

            {/* RECORDS RECEIVED · AWAITING REVIEW (shown when unparsed READY files exist, e.g. practice receipt!) */}
            {awaitingFiles.length > 0 && (
              <div className="rounded-lg border border-amber-300 bg-amber-50/70 p-2.5 space-y-1.5">
                <div className="text-[10.5px] font-bold uppercase tracking-wider text-amber-900 inline-flex items-center gap-1">
                  <Inbox className="w-3.5 h-3.5" />
                  Records received · Awaiting review
                </div>
                {awaitingFiles.map((f) => (
                  <div key={f.id} className="flex items-center justify-between gap-2 bg-white border border-amber-200 rounded px-2 py-1.5">
                    <span className="font-mono text-[10.5px] text-slate-800 truncate">{f.file_name}</span>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={() =>
                          onSelectCitation({
                            case_id: caseId,
                            crime_number: c.crime_number,
                            source_file: f.file_name,
                            source_ref: 'Row 2',
                            record_type: f.assigned_record_type || 'BANK',
                            excerpt: 'Unparsed file awaiting review.',
                          })
                        }
                        className="px-1.5 py-0.5 rounded border border-[#D8D2C8] bg-[#F8F6F2] hover:bg-[#EFECE6] text-[10px] font-semibold text-slate-700"
                      >
                        Inspect
                      </button>
                      <button
                        onClick={() => handleImportAwaitingFile(f)}
                        disabled={busy}
                        className="px-2 py-0.5 rounded bg-[#0E1520] hover:bg-slate-800 text-white text-[10px] font-semibold disabled:opacity-50"
                      >
                        Import
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="mt-auto pt-1.5 border-t border-[#EFECE6] flex items-center justify-between gap-2">
              <span className="text-[10.5px] text-slate-500">Need a Tamil or English follow-up?</span>
              <button
                onClick={onOpenAssistant}
                className="text-[11px] font-semibold text-[#1F5E5F] hover:underline inline-flex items-center gap-1 shrink-0"
              >
                <MessageSquare className="w-3.5 h-3.5" />
                Ask Assistant →
              </button>
            </div>
          </section>
        </div>

        {/* OFFICER REVIEW & HANDOVER NOTE STRIP */}
        <section className="rounded-xl border border-[#E2DDD4] bg-white p-3 shadow-sm grid grid-cols-1 lg:grid-cols-3 gap-3 text-xs items-start">
          <div className="space-y-1.5">
            <div className="font-bold text-slate-900">Officer review status</div>
            <div className="flex gap-1.5">
              <button
                onClick={() => setReviewStatus('NEEDS_VERIFICATION')}
                className={`flex-1 py-1 rounded border text-[11px] font-semibold ${reviewStatus === 'NEEDS_VERIFICATION' ? 'bg-amber-50 border-amber-400 text-amber-950' : 'bg-[#F8F6F2] border-[#D8D2C8] text-slate-600'}`}
              >
                Needs verification
              </button>
              <button
                onClick={() => setReviewStatus('REVIEWED')}
                className={`flex-1 py-1 rounded border text-[11px] font-semibold ${reviewStatus === 'REVIEWED' ? 'bg-[#E6F2F2] border-[#2A7B7C] text-[#1F5E5F]' : 'bg-[#F8F6F2] border-[#D8D2C8] text-slate-600'}`}
              >
                Mark Reviewed
              </button>
            </div>
            <div className="text-[10.5px] text-slate-500">
              Funds status:{' '}
              {c.funds_status ? (
                <strong className="text-slate-800">{c.funds_status} ({c.funds_status_source})</strong>
              ) : (
                <span className="italic">Not recorded</span>
              )}
            </div>
          </div>

          <div className="space-y-1.5">
            <textarea
              rows={2}
              value={officerNote}
              onChange={(e) => setOfficerNote(e.target.value)}
              placeholder="Officer remarks for the handover note…"
              className="w-full px-2.5 py-1.5 rounded-lg border border-[#D8D2C8] bg-[#F8F6F2] text-xs"
            />
            <div className="flex gap-1.5">
              <input
                type="text"
                value={fundsStatus}
                onChange={(e) => setFundsStatus(e.target.value)}
                placeholder="Optional funds status"
                className="flex-1 px-2 py-1 rounded border border-[#D8D2C8] bg-[#F8F6F2] text-[10.5px]"
              />
              <input
                type="text"
                value={fundsSource}
                onChange={(e) => setFundsSource(e.target.value)}
                placeholder="Source ref"
                className="w-28 px-2 py-1 rounded border border-[#D8D2C8] bg-[#F8F6F2] text-[10.5px]"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex gap-1.5">
              <button onClick={handleSaveReview} disabled={busy} className="flex-1 py-1.5 rounded-lg border border-[#D8D2C8] bg-white hover:bg-[#F1EDE6] text-[11px] font-semibold text-slate-800">
                Save Review
              </button>
              <button onClick={handleExportNote} disabled={busy} className="flex-1 py-1.5 rounded-lg bg-[#2A7B7C] hover:bg-[#1F5E5F] text-white text-[11px] font-semibold">
                Save Case Review Note
              </button>
            </div>
            {latestNoteDoc && (
              <div className="flex gap-1.5">
                <button
                  onClick={() => downloadProtectedFile(`/api/cases/${caseId}/documents/${latestNoteDoc.id}/download`, latestNoteDoc.file_name)}
                  className="flex-1 flex items-center justify-center gap-1 py-1 rounded border border-[#2A7B7C]/40 bg-[#E6F2F2] text-[#1F5E5F] text-[10.5px] font-semibold"
                >
                  <Download className="w-3 h-3" />
                  Draft Note v{latestNoteDoc.version_num} (PDF)
                </button>
                {isPractice && (
                  <button
                    onClick={() => setShowCheckReview((v) => !v)}
                    className="px-2.5 py-1 rounded border border-[#D8D2C8] bg-[#F8F6F2] hover:bg-[#EFECE6] text-slate-800 text-[10.5px] font-semibold inline-flex items-center gap-1"
                  >
                    <ClipboardCheck className="w-3.5 h-3.5 text-[#2A7B7C]" />
                    Check your review
                  </button>
                )}
              </div>
            )}
          </div>
        </section>

        {/* OPTIONAL POST-DRAFT "CHECK YOUR REVIEW" PANEL FOR PRACTICE CASE */}
        {isPractice && latestNoteDoc && showCheckReview && (
          <section className="rounded-xl border border-[#2A7B7C]/40 bg-white p-3.5 shadow-sm space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900 flex items-center gap-1.5">
                <ClipboardCheck className="w-4 h-4 text-[#2A7B7C]" />
                Check your review — what a complete handover covers
              </h3>
              <button onClick={() => setShowCheckReview(false)} className="text-[11px] text-slate-500 hover:underline">
                Hide
              </button>
            </div>
            <ul className="space-y-1.5 text-[11.5px] text-slate-700">
              <li className="flex items-center justify-between gap-2">
                <span>1. Keep complainant’s recall (“approved after the call”) separate from recorded timestamps.</span>
                <button onClick={openComplaint} className="text-[#1F5E5F] font-semibold hover:underline shrink-0">complaint_courier_syn.txt</button>
              </li>
              <li className="flex items-center justify-between gap-2">
                <span>2. Note recorded call start: <strong>14:17:00 IST</strong> (explicit timezone).</span>
                {callEvent && <button onClick={() => onSelectCitation(callEvent.citation)} className="text-[#1F5E5F] font-semibold hover:underline shrink-0">cdr_courier_practice.csv</button>}
              </li>
              <li className="flex items-center justify-between gap-2">
                <span>3. Note recorded <strong>initiation at 14:16:42 IST</strong> predates call start (different stage from posting).</span>
                {bankEvents.find((b) => b.citation.source_file.includes('payment_app_receipt')) && (
                  <button
                    onClick={() => {
                      const ev = bankEvents.find((b) => b.citation.source_file.includes('payment_app_receipt'));
                      if (ev) onSelectCitation(ev.citation);
                    }}
                    className="text-[#1F5E5F] font-semibold hover:underline shrink-0"
                  >
                    payment_app_receipt_pending.csv
                  </button>
                )}
              </li>
              <li className="flex items-center justify-between gap-2">
                <span>4. Note recorded <strong>bank posting at 14:19:08 IST</strong> follows call start (same ref UPI774411229903).</span>
                {bankEvents.find((b) => b.citation.source_file.includes('bank_statement')) && (
                  <button
                    onClick={() => {
                      const ev = bankEvents.find((b) => b.citation.source_file.includes('bank_statement'));
                      if (ev) onSelectCitation(ev.citation);
                    }}
                    className="text-[#1F5E5F] font-semibold hover:underline shrink-0"
                  >
                    bank_statement_posting.csv
                  </button>
                )}
              </li>
              <li>
                5. Keep <strong>when the complainant approved the payment</strong> marked <strong>unresolved</strong> — neither initiation nor posting proves approval time.
              </li>
            </ul>
          </section>
        )}
      </div>
    </div>
  );
};
