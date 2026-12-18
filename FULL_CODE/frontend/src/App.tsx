import { useEffect, useState } from 'react';
import IntakeForm from './components/IntakeForm';
import NurseDashboard from './components/NurseDashboard';
import QueueView from './components/QueueView';
import DoctorPanel from './components/DoctorPanel';
import type { IntakeResponse } from './types';

type Tab = 'intake' | 'dashboard' | 'queue' | 'doctors';

const TABS: { id: Tab; label: string }[] = [
  { id: 'intake',    label: 'Patient Intake'   },
  { id: 'dashboard', label: 'Nurse Dashboard'  },
  { id: 'queue',     label: 'Queue'            },
  { id: 'doctors',   label: 'Doctors'          },
];

function LiveClock() {
  const [time, setTime] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setTime(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <span className="header-time">
      {time.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })}&nbsp;
      {time.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true })}
    </span>
  );
}

export default function App() {
  const [tab, setTab]           = useState<Tab>('intake');
  const [lastIntake, setLastIntake] = useState<IntakeResponse | null>(null);
  const [urgentCount, setUrgentCount] = useState(0);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="app-logo">
          <div className="app-logo-mark">M</div>
          <div>
            <span className="app-logo-text">MediPriority</span>
            <span className="app-logo-sub">OPD Triage · Chandrapuri District Hospital</span>
          </div>
        </div>

        <nav className="nav-tabs">
          {TABS.map(t => (
            <button
              key={t.id}
              className={`nav-tab${tab === t.id ? ' active' : ''}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>

        <div className="header-right">
          {urgentCount > 0 && (
            <span className="header-badge">{urgentCount} Urgent</span>
          )}
          <LiveClock />
        </div>
      </header>

      <main className="app-main">
        <div className="disclaimer-banner">
          Clinical decision-support prototype trained on synthetic data only.
          Nurses retain full clinical responsibility for every triage decision.
          Hard-coded safety rules cannot be overridden by this system.
        </div>

        {tab === 'intake'    && <IntakeForm onSubmitted={res => { setLastIntake(res); setTab('dashboard'); }} />}
        {tab === 'dashboard' && <NurseDashboard initial={lastIntake} />}
        {tab === 'queue'     && <QueueView onUrgentCountChange={setUrgentCount} />}
        {tab === 'doctors'   && <DoctorPanel />}
      </main>
    </div>
  );
}
