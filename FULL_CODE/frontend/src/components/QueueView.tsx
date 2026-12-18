import { useCallback, useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, Cell, PieChart, Pie, Legend,
} from 'recharts';
import { api } from '../api';
import type { QueueEntry, QueueResponse } from '../types';

const LEVEL_COLORS: Record<string, string> = {
  '1': '#B42318', '2': '#E65B32', '3': '#D99A16', '4': '#2878B5', '5': '#39845A',
};

const LEVEL_NAMES: Record<string, string> = {
  '1': 'L1 Resuscitation', '2': 'L2 Emergent', '3': 'L3 Urgent',
  '4': 'L4 Less Urgent',   '5': 'L5 Non-Urgent',
};

function AnimatedNumber({ value }: { value: number }) {
  const [display, setDisplay] = useState(0);
  useEffect(() => {
    const start = display;
    const diff = value - start;
    if (diff === 0) return;
    const steps = 20;
    let step = 0;
    const timer = setInterval(() => {
      step++;
      setDisplay(Math.round(start + (diff * step) / steps));
      if (step >= steps) clearInterval(timer);
    }, 20);
    return () => clearInterval(timer);
  }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  return <span>{display}</span>;
}

function QueueItemRow({ entry, rank, nurseLane, onRaise }: {
  entry: QueueEntry; rank: number; nurseLane?: boolean;
  onRaise: (visitId: string, level: number) => void;
}) {
  const lvl = String(entry.priority_level);
  const overdue = entry.reassessment_alert;

  return (
    <motion.li
      className={`queue-item${overdue ? ' has-alert' : ''}`}
      initial={{ opacity: 0, x: -20 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: 20 }}
      transition={{ duration: 0.25 }}
      layout
    >
      <div className="queue-rank">{rank}</div>
      <span className={`level-badge lvl-${lvl}`} title={LEVEL_NAMES[lvl]}>
        <span className="level-dot" /> L{lvl}
      </span>
      <div className="queue-info">
        <div className="queue-id">{entry.visit_id}</div>
        <div className="queue-complaint">{entry.chief_complaint ?? '—'}</div>
      </div>
      <div className={`queue-wait${overdue ? ' overdue' : ''}`}>
        {overdue && 'Overdue — '}
        {entry.wait_minutes.toFixed(0)} min
      </div>
      <div className="queue-actions">
        {nurseLane ? (
          <button className="btn btn-teal btn-sm"
            onClick={() => onRaise(entry.visit_id, 4)}>
            Assess — Move to main queue
          </button>
        ) : (
          <button className="btn btn-outline btn-sm"
            onClick={() => onRaise(entry.visit_id, Math.max(1, entry.priority_level - 1))}>
            Raise priority
          </button>
        )}
      </div>
    </motion.li>
  );
}

export default function QueueView({ onUrgentCountChange }: {
  onUrgentCountChange?: (n: number) => void;
}) {
  const [q, setQ]         = useState<QueueResponse | null>(null);
  const [error, setError] = useState('');
  const [lastRefresh, setLastRefresh] = useState<Date | null>(null);
  const [activeTab, setActiveTab]     = useState<'main' | 'nurse' | 'alerts'>('main');
  const [busy, setBusy]   = useState(false);

  const refresh = useCallback(async () => {
    try {
      const data = await api.queue();
      setQ(data);
      setError('');
      setLastRefresh(new Date());
      onUrgentCountChange?.(data.capacity.urgent_patients_waiting);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [onUrgentCountChange]);

  useEffect(() => {
    void refresh();
    const t = setInterval(() => void refresh(), 10_000);
    return () => clearInterval(t);
  }, [refresh]);

  async function handleRaise(visitId: string, level: number) {
    setBusy(true);
    try {
      await api.updatePriority(visitId, { new_level: level, reviewed_by: 'nurse', notes: 'Updated from queue view' });
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  }

  const barData = q
    ? Object.entries(q.statistics.waiting_by_level)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([lvl, count]) => ({ level: `L${lvl}`, count, fill: LEVEL_COLORS[lvl] ?? '#888', label: LEVEL_NAMES[lvl] }))
    : [];

  const pieData = q
    ? Object.entries(q.statistics.waiting_by_level)
        .filter(([, v]) => v > 0)
        .map(([lvl, value]) => ({ name: LEVEL_NAMES[lvl] ?? `Level ${lvl}`, value, fill: LEVEL_COLORS[lvl] ?? '#888' }))
    : [];

  return (
    <div>
      {/* Refresh + last-updated */}
      <div className="flex-between" style={{ marginBottom: 20 }}>
        <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', fontFamily: 'var(--font-ui)' }}>
          Urgency first · FIFO within level · Auto-refreshes every 10 s
          {lastRefresh && (
            <span style={{ color: 'var(--teal)', marginLeft: 10 }}>
              Last updated: {lastRefresh.toLocaleTimeString()}
            </span>
          )}
        </div>
        <button className="btn btn-outline btn-sm" onClick={refresh} disabled={busy}>Refresh</button>
      </div>

      {error && <div className="alert alert-critical"><span>{error}</span></div>}

      {q?.capacity.capacity_alert && (
        <div className="alert alert-critical" style={{ marginBottom: 20 }}>
          <strong>Capacity Alert</strong>
          <div>{q.capacity.capacity_message}</div>
        </div>
      )}

      {q && (
        <motion.div
          className="stat-grid"
          style={{ marginBottom: 20 }}
          initial="hidden"
          animate="visible"
          variants={{ visible: { transition: { staggerChildren: 0.07 } } }}
        >
          {[
            { label: 'Urgent (L1/L2)', value: q.capacity.urgent_patients_waiting, change: 'Waiting in main queue', cls: 'urgent' },
            { label: 'Main Queue',     value: q.statistics.main_queue_length,          change: 'Total waiting',     cls: 'info' },
            { label: 'Nurse Assessment',value: q.statistics.nurse_assessment_queue_length, change: 'ABSTAIN lane', cls: 'warning' },
            { label: 'Mean Wait',       value: q.statistics.mean_wait_minutes,          change: 'minutes average',  cls: '' },
            { label: 'Max Wait',        value: Math.round(q.statistics.max_wait_minutes), change: 'minutes longest', cls: '' },
            { label: 'Doctors Available',value: q.capacity.doctors_available,           change: `of ${q.capacity.doctors_available + q.capacity.doctors_busy} total`, cls: '' },
          ].map(s => (
            <motion.div
              key={s.label}
              className={`stat-card card-hover ${s.cls}`}
              variants={{ hidden: { opacity: 0, y: 16 }, visible: { opacity: 1, y: 0 } }}
            >
              <div className="stat-label">{s.label}</div>
              <div className={`stat-value${s.cls === 'urgent' ? ' urgent' : ''}`}>
                <AnimatedNumber value={s.value} />
              </div>
              <div className="stat-change">{s.change}</div>
            </motion.div>
          ))}
        </motion.div>
      )}

      {q && (
        <div className="grid-2" style={{ marginBottom: 20 }}>
          <div className="card">
            <div className="card-title" style={{ marginBottom: 16 }}>Waiting patients by triage level</div>
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={barData} margin={{ top: 4, right: 10, bottom: 0, left: -20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e8eff4" vertical={false} />
                <XAxis dataKey="level" tick={{ fontSize: 12, fill: '#5a7080' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 12, fill: '#5a7080' }} axisLine={false} tickLine={false} allowDecimals={false} />
                <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #d0dde6', fontSize: 13 }}
                  formatter={(v: number, _: string, props: { payload?: { label?: string } }) => [v, props.payload?.label ?? '']} />
                <Bar dataKey="count" radius={[5, 5, 0, 0]}>
                  {barData.map((e, i) => <Cell key={i} fill={e.fill} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="card">
            <div className="card-title" style={{ marginBottom: 16 }}>Queue composition</div>
            {pieData.length > 0 ? (
              <ResponsiveContainer width="100%" height={200}>
                <PieChart>
                  <Pie data={pieData} cx="50%" cy="50%" innerRadius={50} outerRadius={80} paddingAngle={3} dataKey="value">
                    {pieData.map((e, i) => <Cell key={i} fill={e.fill} />)}
                  </Pie>
                  <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #d0dde6', fontSize: 13 }}
                    formatter={(v: number, name: string) => [v + ' patients', name]} />
                  <Legend iconType="circle" iconSize={8}
                    formatter={(v: string) => <span style={{ fontSize: 11, color: '#5a7080' }}>{v}</span>} />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <div className="empty-state"><div className="empty-title">Queue is empty</div></div>
            )}
          </div>
        </div>
      )}

      {q && (
        <div className="card">
          <div className="tabs-secondary">
            <button className={`tab-sec${activeTab === 'main'   ? ' active' : ''}`} onClick={() => setActiveTab('main')}>
              Main Queue ({q.main_queue.length})
            </button>
            <button className={`tab-sec${activeTab === 'nurse'  ? ' active' : ''}`} onClick={() => setActiveTab('nurse')}>
              Nurse Assessment ({q.needs_nurse_assessment.length})
            </button>
            <button className={`tab-sec${activeTab === 'alerts' ? ' active' : ''}`} onClick={() => setActiveTab('alerts')}>
              {q.reassessment_alerts.length > 0 && <span style={{ color: 'var(--l1)', marginRight: 4 }}>!</span>}
              Alerts ({q.reassessment_alerts.length})
            </button>
          </div>

          {activeTab === 'main' && (
            <>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 12 }}>
                Sorted by clinical urgency (Level 1 first), then arrival time. Waiting time alone never changes priority.
              </p>
              {q.main_queue.length === 0 ? (
                <div className="empty-state"><div className="empty-title">Main queue is empty</div></div>
              ) : (
                <AnimatePresence>
                  <ul className="queue-list">
                    {q.main_queue.map((e, i) => (
                      <QueueItemRow key={e.visit_id} entry={e} rank={i + 1} onRaise={handleRaise} />
                    ))}
                  </ul>
                </AnimatePresence>
              )}
            </>
          )}

          {activeTab === 'nurse' && (
            <>
              <div className="alert alert-info" style={{ marginBottom: 12 }}>
                ABSTAIN cases await nurse assessment and are never treated as Level 5. Only a nurse action moves them to the main queue.
              </div>
              {q.needs_nurse_assessment.length === 0 ? (
                <div className="empty-state"><div className="empty-title">No cases awaiting nurse assessment</div></div>
              ) : (
                <ul className="queue-list">
                  {q.needs_nurse_assessment.map((e, i) => (
                    <QueueItemRow key={e.visit_id} entry={e} rank={i + 1} nurseLane onRaise={handleRaise} />
                  ))}
                </ul>
              )}
            </>
          )}

          {activeTab === 'alerts' && (
            <>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 12 }}>
                Patients waiting beyond the target time-to-doctor for their level. Alerts flag; they never automatically change priority.
              </p>
              {q.reassessment_alerts.length === 0 ? (
                <div className="empty-state">
                  <div className="empty-title">No overdue waits</div>
                  <div className="empty-desc">All patients within their target time.</div>
                </div>
              ) : (
                <ul className="queue-list">
                  {q.reassessment_alerts.map(a => (
                    <li key={a.visit_id} className="queue-item has-alert">
                      <span className={`level-badge lvl-${a.priority_level}`}>
                        <span className="level-dot" /> L{a.priority_level}
                      </span>
                      <div className="queue-info">
                        <div className="queue-id">{a.visit_id}</div>
                        <div className="queue-complaint">{a.message}</div>
                      </div>
                      <div className="queue-wait overdue">
                        {a.wait_minutes.toFixed(0)} min / {a.target_minutes} target
                      </div>
                      <button className="btn btn-danger btn-sm"
                        onClick={() => handleRaise(a.visit_id, a.priority_level)}>
                        Reassess
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
