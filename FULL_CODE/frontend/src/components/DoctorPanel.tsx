import { useCallback, useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, Cell,
} from 'recharts';
import { api } from '../api';
import type { CallNextResponse, Doctor } from '../types';

type DoctorStatus = Doctor['status'];

const STATUS_META: Record<DoctorStatus, { label: string; cls: string }> = {
  available:          { label: 'Available',          cls: 'status-available'   },
  in_consultation:    { label: 'In Consultation',    cls: 'status-busy'        },
  emergency_response: { label: 'Emergency Response', cls: 'status-emergency'   },
  unavailable:        { label: 'Unavailable',        cls: 'status-unavailable' },
};

function initials(name: string) {
  return name.split(' ').filter(Boolean).map(w => w[0]).join('').toUpperCase().slice(0, 2);
}

export default function DoctorPanel() {
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [last,    setLast]    = useState<CallNextResponse | null>(null);
  const [error,   setError]   = useState('');
  const [message, setMessage] = useState<{ text: string; type: 'success' | 'error' | 'info' } | null>(null);
  const [busy,    setBusy]    = useState<string | null>(null);
  const [newName, setNewName] = useState('');
  const [newSpec, setNewSpec] = useState('');
  const [showAdd, setShowAdd] = useState(false);

  const refresh = useCallback(async () => {
    try { setDoctors(await api.doctors()); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }, []);

  useEffect(() => {
    void refresh();
    const t = setInterval(() => void refresh(), 10_000);
    return () => clearInterval(t);
  }, [refresh]);

  async function setStatus(doc: Doctor, status: DoctorStatus) {
    setBusy(doc.doctor_id);
    try {
      await api.setDoctorStatus(doc.doctor_id, status, doc.current_visit_id);
      await refresh();
      setMessage({ type: 'success', text: `${doc.full_name} set to ${STATUS_META[status].label}.` });
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(null); }
  }

  async function callNext(doc: Doctor) {
    setBusy(doc.doctor_id); setMessage(null);
    try {
      const res = await api.callNext(doc.doctor_id);
      setLast(res);
      setMessage({ type: res.assigned_visit_id ? 'success' : 'info', text: res.message });
      await refresh();
    } catch (e) { setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) }); }
    finally { setBusy(null); }
  }

  async function complete(doc: Doctor) {
    if (!doc.current_visit_id) return;
    setBusy(doc.doctor_id);
    try {
      const res = await api.complete(doc.current_visit_id);
      setMessage({
        type: 'success',
        text: `Consultation ${res.visit_id} completed. ${res.recommended_next_visit_id ? `Recommended next: ${res.recommended_next_visit_id}` : 'Queue empty.'}`,
      });
      await refresh();
    } catch (e) { setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) }); }
    finally { setBusy(null); }
  }

  async function addDoctor() {
    if (!newName.trim()) return;
    try {
      await api.createDoctor({ full_name: newName.trim(), specialty: newSpec.trim() || null });
      await refresh();
      setNewName(''); setNewSpec(''); setShowAdd(false);
      setMessage({ type: 'success', text: `${newName} added to roster.` });
    } catch (e) { setMessage({ type: 'error', text: e instanceof Error ? e.message : String(e) }); }
  }

  const statusCounts = doctors.reduce<Record<string, number>>((acc, d) => {
    acc[d.status] = (acc[d.status] ?? 0) + 1;
    return acc;
  }, {});

  const chartData = (Object.entries(STATUS_META) as [DoctorStatus, typeof STATUS_META[DoctorStatus]][])
    .map(([key, meta]) => ({
      name: meta.label,
      count: statusCounts[key] ?? 0,
      fill: key === 'available' ? '#39845A' : key === 'in_consultation' ? '#D99A16' :
            key === 'emergency_response' ? '#B42318' : '#5a7080',
    }));

  const availableCount = statusCounts['available'] ?? 0;
  const busyCount = (statusCounts['in_consultation'] ?? 0) + (statusCounts['emergency_response'] ?? 0);

  return (
    <div>
      <div className="flex-between" style={{ marginBottom: 20 }}>
        <div>
          <h1 className="page-title">Doctor Availability</h1>
          <p className="page-subtitle">Manage real-time doctor status and assign patients from the priority queue.</p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button className="btn btn-outline" onClick={() => setShowAdd(s => !s)}>
            {showAdd ? 'Cancel' : 'Add Doctor'}
          </button>
          <button className="btn btn-outline" onClick={refresh}>Refresh</button>
        </div>
      </div>

      {error && <div className="alert alert-critical"><span>{error}</span></div>}
      {message && (
        <div className={`alert alert-${message.type === 'success' ? 'success' : message.type === 'error' ? 'critical' : 'info'}`}>
          <span>{message.text}</span>
        </div>
      )}

      {showAdd && (
        <div className="card" style={{ marginBottom: 20 }}>
          <div className="card-title" style={{ marginBottom: 14 }}>Add Doctor to Roster</div>
          <div className="form-grid">
            <div className="form-field">
              <label className="form-label">Full name <span className="required">*</span></label>
              <input className="form-input" value={newName}
                onChange={e => setNewName(e.target.value)} placeholder="e.g. Dr. A. Rao" />
            </div>
            <div className="form-field">
              <label className="form-label">Specialty</label>
              <input className="form-input" value={newSpec}
                onChange={e => setNewSpec(e.target.value)} placeholder="e.g. General Medicine" />
            </div>
          </div>
          <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
            <button className="btn btn-teal" onClick={addDoctor} disabled={!newName.trim()}>Save</button>
            <button className="btn btn-outline" onClick={() => setShowAdd(false)}>Cancel</button>
          </div>
        </div>
      )}

      <div className="grid-2" style={{ marginBottom: 20 }}>
        <div className="stat-grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <div className="stat-card info">
            <div className="stat-label">Available</div>
            <div className="stat-value" style={{ color: 'var(--l5)' }}>{availableCount}</div>
            <div className="stat-change">Ready for patients</div>
          </div>
          <div className="stat-card warning">
            <div className="stat-label">In Consultation</div>
            <div className="stat-value" style={{ color: 'var(--l3)' }}>{busyCount}</div>
            <div className="stat-change">Currently occupied</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Total Doctors</div>
            <div className="stat-value">{doctors.length}</div>
            <div className="stat-change">On roster</div>
          </div>
          <div className={`stat-card${availableCount === 0 && doctors.length > 0 ? ' urgent' : ''}`}>
            <div className="stat-label">Capacity</div>
            <div className={`stat-value${availableCount === 0 ? ' urgent' : ''}`} style={{ fontSize: '1.2rem' }}>
              {availableCount === 0 ? 'None free' : 'Available'}
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-title" style={{ marginBottom: 14 }}>Availability by status</div>
          <ResponsiveContainer width="100%" height={160}>
            <BarChart data={chartData} layout="vertical" margin={{ top: 0, right: 20, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e8eff4" horizontal={false} />
              <XAxis type="number" tick={{ fontSize: 11, fill: '#5a7080' }} axisLine={false} tickLine={false} allowDecimals={false} />
              <YAxis type="category" dataKey="name" width={120} tick={{ fontSize: 11, fill: '#5a7080' }} axisLine={false} tickLine={false} />
              <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #d0dde6', fontSize: 13 }}
                formatter={(v: number) => [v + ' doctor(s)', 'Count']} />
              <Bar dataKey="count" radius={[0, 5, 5, 0]}>
                {chartData.map((e, i) => <Cell key={i} fill={e.fill} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {doctors.length === 0 ? (
        <div className="empty-state card">
          <div className="empty-title">No doctors on roster</div>
          <div className="empty-desc">Add a doctor using the button above.</div>
        </div>
      ) : (
        doctors.map(doc => {
          const meta = STATUS_META[doc.status];
          const isLoading = busy === doc.doctor_id;
          return (
            <motion.div
              key={doc.doctor_id}
              className="doctor-card"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.25 }}
              whileHover={{ y: -2 }}
            >
              <div className="doctor-avatar" style={{
                background: doc.status === 'available' ? 'var(--teal)' :
                            doc.status === 'in_consultation' ? 'var(--navy)' :
                            doc.status === 'emergency_response' ? 'var(--l1)' : '#8fa0ad',
              }}>
                {initials(doc.full_name)}
              </div>

              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="doctor-name">{doc.full_name}</div>
                <div className="doctor-spec">{doc.specialty ?? 'General OPD'}</div>
                {doc.current_visit_id && (
                  <div style={{ fontSize: '0.78rem', color: 'var(--teal)', marginTop: 2, fontFamily: 'var(--font-mono)' }}>
                    Consulting: {doc.current_visit_id}
                  </div>
                )}
              </div>

              <span className={`status-pill ${meta.cls}`}>{meta.label}</span>

              <div className="doctor-actions">
                {doc.status !== 'available' && (
                  <button className="btn btn-teal btn-sm"
                    onClick={() => setStatus(doc, 'available')} disabled={isLoading}>
                    {isLoading ? <span className="btn-loading" /> : null} Mark Available
                  </button>
                )}
                {doc.status !== 'unavailable' && (
                  <button className="btn btn-outline btn-sm"
                    onClick={() => setStatus(doc, 'unavailable')} disabled={isLoading}>
                    Unavailable
                  </button>
                )}
                {doc.status !== 'emergency_response' && (
                  <button className="btn btn-sm"
                    style={{ background: 'var(--l1-bg)', color: 'var(--l1)', border: '1px solid var(--l1-border)' }}
                    onClick={() => setStatus(doc, 'emergency_response')} disabled={isLoading}>
                    Emergency Response
                  </button>
                )}

                <div style={{ width: 1, height: 28, background: 'var(--border-light)', margin: '0 4px' }} />

                {doc.status === 'available' && (
                  <button className="btn btn-primary btn-sm"
                    onClick={() => callNext(doc)} disabled={isLoading}>
                    {isLoading ? <span className="btn-loading" /> : null} Call Next
                  </button>
                )}
                {doc.status === 'in_consultation' && doc.current_visit_id && (
                  <button className="btn btn-primary btn-sm"
                    onClick={() => complete(doc)} disabled={isLoading}>
                    {isLoading ? <span className="btn-loading" /> : null} Complete
                  </button>
                )}
              </div>
            </motion.div>
          );
        })
      )}

      {last && (
        <div className="card" style={{ marginTop: 20 }}>
          <div className="card-title" style={{ marginBottom: 14 }}>Last Call-Next Result</div>
          <div className="info-grid">
            <span className="info-label">Assigned patient</span>
            <span className="info-value" style={{ fontFamily: 'var(--font-mono)', color: 'var(--teal)' }}>
              {last.assigned_visit_id ?? '— queue was empty'}
            </span>
            <span className="info-label">Priority level</span>
            <span className="info-value">
              {last.priority_level
                ? <span className={`level-badge lvl-${last.priority_level}`}><span className="level-dot" /> Level {last.priority_level}</span>
                : '—'}
            </span>
            <span className="info-label">Doctor status</span>
            <span className="info-value">
              <span className={`status-pill ${STATUS_META[last.doctor_status as DoctorStatus]?.cls ?? 'status-unavailable'}`}>
                {STATUS_META[last.doctor_status as DoctorStatus]?.label ?? last.doctor_status}
              </span>
            </span>
            <span className="info-label">Next recommendation</span>
            <span className="info-value">
              {last.next_recommendation
                ? <><span style={{ fontFamily: 'var(--font-mono)', color: 'var(--navy)' }}>{last.next_recommendation.visit_id}</span> — Level {last.next_recommendation.priority_level} (waited {last.next_recommendation.wait_minutes.toFixed(0)} min)</>
                : '— no one else waiting'}
            </span>
            {last.capacity.capacity_alert && (
              <>
                <span className="info-label">Capacity alert</span>
                <span className="info-value" style={{ color: 'var(--l1)', fontWeight: 700 }}>
                  {last.capacity.capacity_message}
                </span>
              </>
            )}
          </div>
        </div>
      )}

      <div style={{ marginTop: 20, padding: '12px 16px', background: 'var(--pale-teal)', borderRadius: 'var(--radius)', fontSize: '0.8rem', color: 'var(--teal-dark)' }}>
        Call-Next refuses to interrupt ongoing consultations. Capacity alerts fire when urgent waiting patients exceed available doctors.
        Doctor status changes are logged with timestamps. Waiting time alone never changes patient priority.
      </div>
    </div>
  );
}
