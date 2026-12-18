import { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { api } from '../api';
import type { IntakeResponse, PredictionRecord, Recommendation, VisitDetail } from '../types';

type ReviewAction = 'accept' | 'override' | 'escalate' | 'reassess' | 'note';

function levelClass(level: number | null, abstain: boolean) {
  if (abstain) return 'level-abstain';
  return `level-${level ?? 5}`;
}

const LEVEL_NAMES: Record<number, string> = {
  1: 'Resuscitation',
  2: 'Emergent',
  3: 'Urgent',
  4: 'Less Urgent',
  5: 'Non-Urgent',
};

function LevelBadge({ level, abstain }: { level: number | null; abstain: boolean }) {
  const cl = `level-badge lvl-${abstain ? 'abstain' : (level ?? 5)}`;
  return (
    <span className={cl}>
      <span className="level-dot" />
      {abstain ? 'ABSTAIN' : `Level ${level} — ${LEVEL_NAMES[level ?? 5] ?? ''}`}
    </span>
  );
}

function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const color = pct >= 70 ? 'var(--teal)' : pct >= 45 ? 'var(--l3)' : 'var(--l1)';
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem', marginBottom: 4 }}>
        <span style={{ color: 'var(--text-muted)' }}>Model confidence</span>
        <span style={{ fontWeight: 700, color }}>{pct}%</span>
      </div>
      <div className="confidence-bar">
        <div className="confidence-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
    </div>
  );
}

function RecommendationCard({ rec }: { rec: Recommendation }) {
  const lc = levelClass(rec.triage_level, rec.is_abstain);
  const deciderLabel =
    rec.decided_by === 'safety_engine' ? 'Safety engine — hard rule, cannot be overridden below Level 2'
    : rec.decided_by === 'abstain_rule' ? 'Abstain rule — send to nurse assessment'
    : 'ML prediction';

  return (
    <div className={`rec-card ${lc}`}>
      <div className={`rec-header ${lc}`}>
        <div className={`rec-level-circle ${lc}`}>
          {rec.is_abstain ? '?' : rec.triage_level}
        </div>
        <div>
          <div className="rec-title">
            {rec.is_abstain ? 'Cannot Assess — Nurse Required' : `Triage Level ${rec.triage_level}`}
          </div>
          <div className="rec-subtitle">{deciderLabel}</div>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <LevelBadge level={rec.triage_level} abstain={rec.is_abstain} />
        </div>
      </div>

      <div className="rec-body">
        <div className="rec-meta-grid">
          <div className="rec-meta-item">
            <div className="rec-meta-label">Department</div>
            <div className="rec-meta-value" style={{ color: 'var(--navy)' }}>
              {rec.department || '— nurse to determine'}
            </div>
          </div>
          <div className="rec-meta-item">
            <div className="rec-meta-label">Safety reason</div>
            <div className="rec-meta-value">{rec.safety_reason || '—'}</div>
          </div>
          {rec.amber_advisory && (
            <div className="rec-meta-item" style={{ gridColumn: 'span 2' }}>
              <div className="rec-meta-label">Amber advisory (nurse decision required)</div>
              <div className="rec-meta-value" style={{ color: 'var(--l3)' }}>
                {rec.amber_advisory}
              </div>
            </div>
          )}
        </div>

        <ConfidenceBar value={rec.confidence} />

        {rec.red_flags.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--l1)', marginBottom: 6, textTransform: 'uppercase', letterSpacing: '0.4px' }}>
              Red Flags Detected
            </div>
            <div className="flag-chips">
              {rec.red_flags.map(f => (
                <span key={f} className="flag-chip">
                  {f.replace('RF_', '').replace(/_/g, ' ')}
                </span>
              ))}
            </div>
          </div>
        )}

        {rec.data_warnings.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--warning)', marginBottom: 6, textTransform: 'uppercase', letterSpacing: '0.4px' }}>
              Data Quality Warnings
            </div>
            <div className="warning-chips">
              {rec.data_warnings.map((w, i) => (
                <span key={i} className="warning-chip">{w}</span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function NurseDashboard({ initial }: { initial: IntakeResponse | null }) {
  const [visitId, setVisitId] = useState(initial?.visit_id ?? '');
  const [detail,  setDetail]  = useState<VisitDetail | null>(null);
  const [history, setHistory] = useState<PredictionRecord[]>([]);
  const [rec,     setRec]     = useState<Recommendation | null>(initial?.recommendation ?? null);
  const [nurse,   setNurse]   = useState('nurse1');
  const [notes,   setNotes]   = useState('');
  const [overrideLevel, setOverrideLevel] = useState('');
  const [overrideDept,  setOverrideDept]  = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'warning' | 'error'; text: string } | null>(null);
  const [activeAction, setActiveAction] = useState<ReviewAction>('accept');
  const [showHistory, setShowHistory]   = useState(false);

  useEffect(() => {
    if (initial?.visit_id) void load(initial.visit_id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function load(id: string) {
    if (!id.trim()) return;
    setLoading(true); setMessage(null);
    try {
      const [d, h] = await Promise.all([api.getVisit(id), api.predictionHistory(id)]);
      setDetail(d); setHistory(h); setRec(d.latest_prediction); setVisitId(id);
    } catch (e) {
      setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) });
    } finally { setLoading(false); }
  }

  async function doAction(action: ReviewAction) {
    if (!detail) return;
    setLoading(true); setMessage(null);
    try {
      const payload: Record<string, unknown> = {
        visit_id: detail.visit_id, action, reviewed_by: nurse,
        review_notes: notes || undefined,
      };
      if (action === 'override' || action === 'escalate') {
        if (!overrideLevel) {
          setMessage({ type: 'warning', text: 'Select a level first.' });
          setLoading(false); return;
        }
        payload['overridden_level'] = Number(overrideLevel);
        if (overrideDept) payload['overridden_department'] = overrideDept;
      }
      await api.review(payload as Parameters<typeof api.review>[0]);
      setMessage({ type: 'success', text: `Action "${action}" recorded by ${nurse}.` });
      await load(detail.visit_id);
      setNotes(''); setOverrideLevel(''); setOverrideDept('');
    } catch (e) {
      setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) });
    } finally { setLoading(false); }
  }

  async function repredict() {
    if (!detail) return;
    setLoading(true); setMessage(null);
    try {
      const r = await api.predict(detail.visit_id);
      setRec(r);
      await load(detail.visit_id);
      setMessage({ type: 'success', text: 'Prediction refreshed.' });
    } catch (e) {
      setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) });
    } finally { setLoading(false); }
  }

  const DEPARTMENTS = [
    'Emergency/Casualty', 'General Medicine', 'Paediatrics',
    'Obstetrics & Gynaecology', 'General Surgery', 'Orthopaedics',
    'ENT', 'Ophthalmology', 'Dermatology', 'Psychiatry',
    'Dental', 'Cardiology', 'Pulmonology/Chest & TB',
  ];

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Nurse Dashboard</h1>
        <p className="page-subtitle">Load a patient, review the triage recommendation, and record your clinical decision.</p>
      </div>

      {/* Search */}
      <div className="card" style={{ marginBottom: 20 }}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end' }}>
          <div className="form-field" style={{ flex: 1 }}>
            <label className="form-label">Visit ID</label>
            <input className="form-input" value={visitId}
              onChange={e => setVisitId(e.target.value)}
              placeholder="e.g. OPD-02TYVKAX"
              onKeyDown={e => e.key === 'Enter' && load(visitId)} />
          </div>
          <div className="form-field" style={{ width: 180 }}>
            <label className="form-label">Reviewing nurse</label>
            <input className="form-input" value={nurse} onChange={e => setNurse(e.target.value)} />
          </div>
          <button className="btn btn-teal" onClick={() => load(visitId)}
            disabled={loading || !visitId.trim()}>
            {loading ? <span className="btn-loading" /> : null}
            Load
          </button>
        </div>
      </div>

      {message && (
        <motion.div
          className={`alert alert-${message.type === 'success' ? 'success' : message.type === 'warning' ? 'warning' : 'critical'}`}
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
        >
          <span>{message.text}</span>
        </motion.div>
      )}

      {detail && (
        <div className="grid-main-side">

          {/* Left */}
          <div>
            <div className="card" style={{ marginBottom: 16 }}>
              <div className="flex-between" style={{ marginBottom: 14 }}>
                <span className="card-title">
                  Patient —&nbsp;
                  <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--teal)', fontSize: '0.9rem' }}>
                    {detail.visit_id}
                  </span>
                </span>
                <span className={`status-pill status-${
                  detail.status === 'in_consultation' ? 'busy' :
                  detail.status === 'waiting' ? 'available' : 'unavailable'
                }`}>
                  {detail.status.replace(/_/g, ' ')}
                </span>
              </div>
              <div className="info-grid">
                <span className="info-label">Age / Sex</span>
                <span className="info-value">{detail.age_years ?? '—'} years / {detail.sex ?? '—'}</span>
                <span className="info-label">Pregnant</span>
                <span className="info-value">{detail.pregnant || '—'}</span>
                <span className="info-label">Arrival</span>
                <span className="info-value">{detail.arrival_ts.replace('T', ' ').slice(0, 16)} via {detail.arrival_mode ?? '—'}</span>
                <span className="info-label">Complaint</span>
                <span className="info-value" style={{ fontStyle: detail.chief_complaint ? 'normal' : 'italic' }}>
                  {detail.chief_complaint || '(none recorded)'}
                </span>
                <span className="info-label">Conditions</span>
                <span className="info-value">{detail.known_conditions || '—'}</span>
                <span className="info-label">Medications</span>
                <span className="info-value">{detail.current_medications || '—'}</span>
              </div>

              {detail.vitals_history.length > 0 && (() => {
                const v = detail.vitals_history[detail.vitals_history.length - 1];
                return (
                  <div style={{ marginTop: 14, padding: '10px 14px', background: 'var(--pale-teal)', borderRadius: 'var(--radius)', display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: '0.85rem' }}>
                    {v.bp_systolic  != null && <span><strong>BP</strong> {v.bp_systolic}/{v.bp_diastolic}</span>}
                    {v.pulse_bpm   != null && <span><strong>HR</strong> {v.pulse_bpm} bpm</span>}
                    {v.temp_c      != null && <span><strong>Temp</strong> {v.temp_c}°C</span>}
                    {v.spo2_pct    != null && <span><strong>SpO2</strong> {v.spo2_pct}%</span>}
                    {v.is_reassessment && <span style={{ color: 'var(--teal)', fontWeight: 700 }}>Reassessment</span>}
                  </div>
                );
              })()}
            </div>

      {rec && (
        <AnimatePresence mode="wait">
          <motion.div
            key={rec.prediction_id}
            style={{ marginBottom: 16 }}
            initial={{ opacity: 0, scale: 0.97 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.97 }}
            transition={{ duration: 0.3 }}
          >
            <RecommendationCard rec={rec} />
          </motion.div>
        </AnimatePresence>
      )}

            <div className="card" style={{ marginBottom: 16 }}>
              <div className="flex-between">
                <span className="card-title">Prediction History ({history.length})</span>
                <button className="btn btn-outline btn-sm"
                  onClick={() => setShowHistory(h => !h)}>
                  {showHistory ? 'Hide' : 'Show'}
                </button>
              </div>
              {showHistory && (
                <div className="review-history" style={{ marginTop: 12 }}>
                  {history.length === 0
                    ? <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>No predictions recorded yet.</p>
                    : history.map((h, i) => (
                      <div key={h.prediction_id} className="history-item">
                        <span style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>
                          #{i + 1} · {h.created_at.replace('T', ' ').slice(0, 16)}
                        </span>
                        {' — '}
                        {h.is_abstain
                          ? <strong>ABSTAIN</strong>
                          : <strong style={{ color: `var(--l${h.triage_level})` }}>Level {h.triage_level}</strong>}
                        {' · '}{h.department || '—'}
                        {' · '}<span style={{ color: 'var(--text-muted)' }}>by {h.decided_by}</span>
                        {h.red_flags.length > 0 && <span style={{ color: 'var(--l1)', marginLeft: 6 }}>{h.red_flags.join(', ')}</span>}
                      </div>
                    ))
                  }
                </div>
              )}
            </div>
          </div>

          {/* Right — review panel */}
          <div>
            <div className="card" style={{ position: 'sticky', top: 80 }}>
              <div className="flex-between" style={{ marginBottom: 14 }}>
                <span className="card-title">Nurse Review</span>
                <button className="btn btn-outline btn-sm"
                  onClick={repredict} disabled={loading}>
                  Re-run prediction
                </button>
              </div>

              <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: 14 }}>
                The nurse is the final clinical authority. All actions are logged with the reviewer's name.
              </p>

              <div className="tabs-secondary" style={{ marginBottom: 16 }}>
                {(['accept','override','escalate','reassess','note'] as ReviewAction[]).map(a => (
                  <button key={a}
                    className={`tab-sec ${activeAction === a ? 'active' : ''}`}
                    onClick={() => setActiveAction(a)}
                    style={{ textTransform: 'capitalize', fontSize: '0.8rem' }}>
                    {a}
                  </button>
                ))}
              </div>

              {(activeAction === 'override' || activeAction === 'escalate') && (
                <div style={{ marginBottom: 12 }}>
                  <div className="form-field" style={{ marginBottom: 10 }}>
                    <label className="form-label">New triage level <span className="required">*</span></label>
                    <select className="form-select" value={overrideLevel}
                      onChange={e => setOverrideLevel(e.target.value)}>
                      <option value="">— select level —</option>
                      {[1,2,3,4,5].map(l => <option key={l} value={l}>Level {l}</option>)}
                    </select>
                  </div>
                  <div className="form-field">
                    <label className="form-label">Department (optional)</label>
                    <select className="form-select" value={overrideDept}
                      onChange={e => setOverrideDept(e.target.value)}>
                      <option value="">— keep current —</option>
                      {DEPARTMENTS.map(d => <option key={d} value={d}>{d}</option>)}
                    </select>
                  </div>
                  {activeAction === 'override' && (
                    <div className="alert alert-warning" style={{ marginTop: 10 }}>
                      Lowering a safety-engine forced Level 1/2 will be refused by the system.
                    </div>
                  )}
                </div>
              )}

              {detail.queue && (
                <div style={{ padding: '10px 12px', background: 'var(--pale-teal)', borderRadius: 'var(--radius)', marginBottom: 12, fontSize: '0.85rem' }}>
                  <strong>Queue position:</strong>{' '}
                  #{detail.queue.position_in_lane} in{' '}
                  {detail.queue.sub_queue === 'needs_nurse_assessment' ? 'Nurse Assessment lane' : 'Main queue'}{' '}
                  · Priority Level {detail.queue.priority_level}
                  {detail.queue.reassessment_alert && (
                    <span style={{ color: 'var(--l1)', fontWeight: 700, marginLeft: 8 }}>
                      Wait time exceeded
                    </span>
                  )}
                </div>
              )}

              <div className="form-field" style={{ marginBottom: 14 }}>
                <label className="form-label">Review notes</label>
                <textarea className="form-textarea" rows={2} value={notes}
                  onChange={e => setNotes(e.target.value)}
                  placeholder="Optional clinical notes..." />
              </div>

              <button
                className={`btn btn-lg ${
                  activeAction === 'escalate' ? 'btn-danger' :
                  activeAction === 'accept'   ? 'btn-teal'   : 'btn-primary'
                }`}
                style={{ width: '100%' }}
                onClick={() => doAction(activeAction)}
                disabled={loading}>
                {loading ? <span className="btn-loading" /> : null}
                {activeAction === 'accept'   && 'Accept recommendation'}
                {activeAction === 'override' && 'Override decision'}
                {activeAction === 'escalate' && 'Escalate urgency'}
                {activeAction === 'reassess' && 'Request reassessment'}
                {activeAction === 'note'     && 'Save note'}
              </button>

              {detail.reviews.length > 0 && (
                <div style={{ marginTop: 16 }}>
                  <div className="divider" />
                  <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--text-muted)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.4px' }}>
                    Review history ({detail.reviews.length})
                  </div>
                  {detail.reviews.slice(-3).reverse().map(r => (
                    <div key={r.review_id} className="history-item">
                      <span className={`history-action ${r.action}`}>{r.action}</span>
                      {' by '}{r.reviewed_by}{' · '}
                      {r.reviewed_at.replace('T', ' ').slice(0, 16)}
                      {r.overridden_level != null && <span style={{ color: 'var(--l3)' }}> → Level {r.overridden_level}</span>}
                      {r.review_notes && <div style={{ color: 'var(--text-muted)', marginTop: 2 }}>"{r.review_notes}"</div>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {!detail && !loading && (
        <div className="empty-state card">
          <div className="empty-title">No patient loaded</div>
          <div className="empty-desc">Enter a Visit ID above and click Load, or register a new patient from the Intake tab.</div>
        </div>
      )}
    </div>
  );
}
