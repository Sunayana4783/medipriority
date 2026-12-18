import { FormEvent, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { api } from '../api';
import type { IntakeResponse } from '../types';

// Browser SpeechRecognition (no API key — built into Chrome/Edge)
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SpeechRecognitionAPI: (new () => any) | undefined =
  (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

interface VitalsState {
  bp_systolic: string; bp_diastolic: string;
  pulse_bpm: string; temp_c: string; spo2_pct: string;
}

export default function IntakeForm({ onSubmitted }: { onSubmitted: (r: IntakeResponse) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [listening, setListening] = useState(false);
  const recognizerRef = useRef<any>(null);

  function startVoice() {
    if (!SpeechRecognitionAPI) {
      alert('Voice input is not supported in this browser. Use Chrome or Edge.');
      return;
    }
    if (listening) {
      recognizerRef.current?.stop();
      setListening(false);
      return;
    }
    const rec = new SpeechRecognitionAPI();
    rec.lang = 'en-IN';          // Indian English — recognises Hinglish and English
    rec.interimResults = true;
    rec.continuous = false;
    recognizerRef.current = rec;
    rec.onstart = () => setListening(true);
    rec.onend   = () => setListening(false);
    rec.onerror = () => setListening(false);
    rec.onresult = (e: any) => {
      let transcript = '';
      for (let i = 0; i < e.results.length; i++) {
        transcript += e.results[i][0].transcript;
      }
      setDemo((d: typeof demo) => ({ ...d, chief_complaint: transcript }));
    };
    rec.start();
  }

  const [demo, setDemo] = useState({
    age_years: '', age_months: '', sex: '', pregnant: '',
    arrival_mode: 'walk-in', chief_complaint: '',
    known_conditions: '', current_medications: '',
  });
  const [vitals, setVitals] = useState<VitalsState>({
    bp_systolic: '', bp_diastolic: '', pulse_bpm: '', temp_c: '', spo2_pct: '',
  });

  const setD = (k: keyof typeof demo) => (e: { target: { value: string } }) =>
    setDemo(d => ({ ...d, [k]: e.target.value }));
  const setV = (k: keyof VitalsState) => (e: { target: { value: string } }) =>
    setVitals(v => ({ ...v, [k]: e.target.value }));

  const numOrNull = (s: string) => s.trim() === '' ? null : Number(s);
  const hasVitals = Object.values(vitals).some(v => v.trim() !== '');

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      const res = await api.intake({
        age_years:   demo.age_years   === '' ? null : Number(demo.age_years),
        age_months:  demo.age_months  === '' ? null : Number(demo.age_months),
        sex:         demo.sex         || null,
        pregnant:    demo.pregnant    || null,
        arrival_mode: demo.arrival_mode,
        chief_complaint:    demo.chief_complaint,
        known_conditions:   demo.known_conditions,
        current_medications: demo.current_medications,
        vitals: hasVitals ? {
          bp_systolic:  numOrNull(vitals.bp_systolic),
          bp_diastolic: numOrNull(vitals.bp_diastolic),
          pulse_bpm:    numOrNull(vitals.pulse_bpm),
          temp_c:       numOrNull(vitals.temp_c),
          spo2_pct:     numOrNull(vitals.spo2_pct),
        } : null,
      });
      onSubmitted(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>

      {error && (
        <div className="alert alert-critical">
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={submit}>
        <motion.div
          className="grid-main-side"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.1, duration: 0.4 }}
        >

          {/* Left column */}
          <div>
            <div className="card" style={{ marginBottom: 16 }}>
              <div className="form-section-title">Patient Demographics</div>
              <div className="form-grid">
                <div className="form-field">
                  <label className="form-label">Age (years)</label>
                  <input className="form-input" type="number" min={0} max={120}
                    value={demo.age_years} onChange={setD('age_years')} placeholder="e.g. 45" />
                </div>
                <div className="form-field">
                  <label className="form-label">
                    Age (months)
                    <span style={{ fontWeight: 400, color: 'var(--text-muted)', marginLeft: 4 }}>
                      infants only
                    </span>
                  </label>
                  <input className="form-input" type="number" min={0} max={23}
                    value={demo.age_months} onChange={setD('age_months')} placeholder="Blank if 2 years or older" />
                </div>
                <div className="form-field">
                  <label className="form-label">Sex</label>
                  <select className="form-select" value={demo.sex} onChange={setD('sex')}>
                    <option value="">— select —</option>
                    <option value="F">Female</option>
                    <option value="M">Male</option>
                    <option value="Other">Other</option>
                  </select>
                </div>
                <div className="form-field">
                  <label className="form-label">Pregnant</label>
                  <select className="form-select" value={demo.pregnant} onChange={setD('pregnant')}>
                    <option value="">Unknown / N/A</option>
                    <option value="N">No</option>
                    <option value="Y">Yes</option>
                    <option value="unknown">Unknown</option>
                  </select>
                </div>
                <div className="form-field" style={{ gridColumn: 'span 2' }}>
                  <label className="form-label">Arrival mode</label>
                  <select className="form-select" value={demo.arrival_mode} onChange={setD('arrival_mode')}>
                    <option value="walk-in">Walk-in</option>
                    <option value="brought by family">Brought by family</option>
                    <option value="ambulance-referred">Ambulance / referred</option>
                  </select>
                </div>
              </div>
            </div>

            <div className="card" style={{ marginBottom: 16 }}>
              <div className="form-section-title">Chief Complaint</div>
              <div className="form-field" style={{ marginBottom: 12 }}>
                <label className="form-label">
                  Chief complaint <span className="required">*</span>
                </label>
                {/* Textarea + mic button */}
                <div style={{ position: 'relative' }}>
                  <textarea className="form-textarea" rows={3}
                    value={demo.chief_complaint} onChange={setD('chief_complaint')}
                    placeholder="Enter in any language — or tap the mic to speak"
                    style={{ paddingRight: 50 }} />
                  {/* Mic button — top-right corner of the textarea */}
                  <button
                    type="button"
                    onClick={startVoice}
                    title={listening ? 'Stop recording' : 'Speak complaint (Hindi / English)'}
                    style={{
                      position: 'absolute', right: 10, top: 10,
                      width: 32, height: 32, borderRadius: '50%',
                      border: 'none', cursor: 'pointer',
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      background: listening ? 'var(--l1)' : 'var(--teal)',
                      color: 'white', fontSize: 15,
                      boxShadow: listening ? '0 0 0 4px rgba(180,35,24,0.25)' : 'none',
                      transition: 'background 0.2s, box-shadow 0.2s',
                    }}
                  >
                    {listening ? '■' : '🎤'}
                  </button>
                </div>
                <span className="form-hint" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  {listening
                    ? <span style={{ color: 'var(--l1)', fontWeight: 600 }}>Listening… speak now</span>
                    : 'Any script accepted. Tap the mic to speak instead of typing.'}
                </span>
              </div>
              <div className="form-grid">
                <div className="form-field">
                  <label className="form-label">Known conditions</label>
                  <input className="form-input" value={demo.known_conditions}
                    onChange={setD('known_conditions')} placeholder="e.g. diabetes, hypertension" />
                </div>
                <div className="form-field">
                  <label className="form-label">Current medications</label>
                  <input className="form-input" value={demo.current_medications}
                    onChange={setD('current_medications')} placeholder="e.g. metformin 500mg" />
                </div>
              </div>
            </div>
          </div>

          {/* Right column — vitals */}
          <div>
            <div className="card" style={{ marginBottom: 16 }}>
              <div className="form-section-title">Vital Signs</div>
              <p className="form-hint" style={{ marginBottom: 14 }}>
                Leave blank if not measured. Implausible values are accepted and
                flagged — never silently corrected.
              </p>

              <div style={{ display: 'flex', gap: 10, marginBottom: 12 }}>
                <div className="form-field" style={{ flex: 1 }}>
                  <label className="form-label">Systolic BP</label>
                  <div className="vital-input-wrap">
                    <input className="form-input" type="number"
                      value={vitals.bp_systolic} onChange={setV('bp_systolic')}
                      placeholder="—" style={{ paddingRight: 44 }} />
                    <span className="vital-unit">mmHg</span>
                  </div>
                </div>
                <div className="form-field" style={{ flex: 1 }}>
                  <label className="form-label">Diastolic BP</label>
                  <div className="vital-input-wrap">
                    <input className="form-input" type="number"
                      value={vitals.bp_diastolic} onChange={setV('bp_diastolic')}
                      placeholder="—" style={{ paddingRight: 44 }} />
                    <span className="vital-unit">mmHg</span>
                  </div>
                </div>
              </div>

              <div className="form-field" style={{ marginBottom: 12 }}>
                <label className="form-label">Pulse rate</label>
                <div className="vital-input-wrap">
                  <input className="form-input" type="number"
                    value={vitals.pulse_bpm} onChange={setV('pulse_bpm')}
                    placeholder="—" style={{ paddingRight: 40 }} />
                  <span className="vital-unit">bpm</span>
                </div>
              </div>

              <div className="form-field" style={{ marginBottom: 12 }}>
                <label className="form-label">Temperature</label>
                <div className="vital-input-wrap">
                  <input className="form-input" value={vitals.temp_c}
                    onChange={setV('temp_c')}
                    placeholder="as recorded" style={{ paddingRight: 44 }} />
                  <span className="vital-unit">°C/F</span>
                </div>
              </div>

              <div className="form-field" style={{ marginBottom: 16 }}>
                <label className="form-label">SpO2</label>
                <div className="vital-input-wrap">
                  <input className="form-input" type="number"
                    value={vitals.spo2_pct} onChange={setV('spo2_pct')}
                    placeholder="—" style={{ paddingRight: 30 }} />
                  <span className="vital-unit">%</span>
                </div>
              </div>

              {hasVitals && (
                <div style={{ padding: '10px 12px', background: 'var(--pale-teal)', borderRadius: 'var(--radius)', fontSize: '0.8rem', color: 'var(--teal-dark)' }}>
                  Entered:&nbsp;
                  {vitals.bp_systolic && vitals.bp_diastolic ? `BP ${vitals.bp_systolic}/${vitals.bp_diastolic}  ` : ''}
                  {vitals.pulse_bpm   ? `HR ${vitals.pulse_bpm}  `   : ''}
                  {vitals.temp_c      ? `Temp ${vitals.temp_c}  `     : ''}
                  {vitals.spo2_pct    ? `SpO2 ${vitals.spo2_pct}%`    : ''}
                </div>
              )}
            </div>

            <motion.button
              type="submit"
              className="btn btn-teal btn-lg"
              style={{ width: '100%' }}
              disabled={busy}
              whileHover={{ scale: busy ? 1 : 1.02 }}
              whileTap={{ scale: busy ? 1 : 0.98 }}
            >
              {busy ? <span className="btn-loading" /> : null}
              {busy ? 'Assessing...' : 'Register and Triage'}
            </motion.button>
            <p className="form-hint" style={{ textAlign: 'center', marginTop: 8 }}>
              Safety rules run first. ML model is bypassed when vital signs are critical.
            </p>
          </div>

        </motion.div>
      </form>
    </div>
  );
}
