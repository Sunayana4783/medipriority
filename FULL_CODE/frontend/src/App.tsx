import { AnimatePresence, motion } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import DoctorPanel from './components/DoctorPanel';
import IntakeForm from './components/IntakeForm';
import NurseDashboard from './components/NurseDashboard';
import QueueView from './components/QueueView';
import WatermarkBg from './components/WatermarkBg';
import type { IntakeResponse } from './types';

type Tab = 'intake' | 'dashboard' | 'queue' | 'doctors';

const NAV: { id: Tab; label: string; desc: string }[] = [
  { id: 'intake',    label: 'Patient Intake',   desc: 'Register new patient'   },
  { id: 'dashboard', label: 'Nurse Dashboard',  desc: 'Review predictions'     },
  { id: 'queue',     label: 'Priority Queue',   desc: 'Live queue management'  },
  { id: 'doctors',   label: 'Doctors',          desc: 'Availability & call-next' },
];

function LogoMark() {
  return (
    <svg width="40" height="40" viewBox="0 0 40 40" fill="none"
      xmlns="http://www.w3.org/2000/svg" style={{ display: 'block', flexShrink: 0 }}>
      <rect width="40" height="40" rx="10" fill="#087E8B"/>
      <path d="M9 29 L9 16 Q9 11 14 11 Q19 11 19 16 L19 18"
        stroke="white" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" fill="none"/>
      <path d="M19 29 L19 18 Q19 13 24 13 Q29 13 29 18 L29 29"
        stroke="white" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" fill="none"/>
    </svg>
  );
}

function NavIcon({ id }: { id: Tab }) {
  const icons: Record<Tab, string> = {
    intake: '＋', dashboard: '◉', queue: '≡', doctors: '⊕',
  };
  return <span style={{ fontSize: 13 }}>{icons[id]}</span>;
}

function LiveClock() {
  const [t, setT] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setT(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <div className="sidebar-time" style={{ fontFamily: 'var(--font-ui)' }}>
      {t.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })}
      <br />
      {t.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}
    </div>
  );
}

export default function App() {
  const [tab, setTab]           = useState<Tab>('intake');
  const [lastIntake, setLastIntake] = useState<IntakeResponse | null>(null);
  const [urgentCount, setUrgentCount] = useState(0);
  const mainRef = useRef<HTMLDivElement>(null);

  function navigate(t: Tab) {
    setTab(t);
    mainRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
  }

  return (
    <div className="app-shell">

      {/* Sidebar */}
      <motion.aside className="sidebar"
        initial={{ x: -240 }} animate={{ x: 0 }}
        transition={{ type: 'spring', stiffness: 260, damping: 30, mass: 0.8 }}>

        <div className="sidebar-logo" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <motion.div initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1 }}
            transition={{ delay: 0.2, duration: 0.4 }}>
            <LogoMark />
          </motion.div>
          <motion.div initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }}
            transition={{ delay: 0.3, duration: 0.35 }}>
            <div className="sidebar-logo-name">MediPriority</div>
            <div className="sidebar-logo-sub">OPD Triage Assistant</div>
          </motion.div>
        </div>

        <nav className="sidebar-nav">
          <div className="sidebar-section-label">Navigation</div>
          {NAV.map((item, i) => (
            <motion.button key={item.id}
              className={`nav-item${tab === item.id ? ' active' : ''}`}
              onClick={() => navigate(item.id)}
              initial={{ opacity: 0, x: -16 }} animate={{ opacity: 1, x: 0 }}
              transition={{ delay: 0.1 + i * 0.06, duration: 0.3 }}>
              <span className="nav-item-icon"><NavIcon id={item.id} /></span>
              <div>
                <div style={{ fontFamily: 'var(--font-ui)', fontSize: '0.875rem', fontWeight: tab === item.id ? 600 : 500 }}>
                  {item.label}
                </div>
                <div style={{ fontSize: '0.68rem', opacity: 0.6, marginTop: 1, fontFamily: 'var(--font-ui)' }}>
                  {item.desc}
                </div>
              </div>
              {item.id === 'queue' && urgentCount > 0 && (
                <motion.span className="nav-badge"
                  initial={{ scale: 0 }} animate={{ scale: 1 }}
                  transition={{ type: 'spring', stiffness: 500, damping: 20 }}
                  style={{ fontFamily: 'var(--font-ui)' }}>
                  {urgentCount}
                </motion.span>
              )}
            </motion.button>
          ))}
        </nav>

        <div className="sidebar-footer"><LiveClock /></div>
      </motion.aside>

      {/* Main area */}
      <div className="main-area">
        <WatermarkBg key={tab} />

        {/* Top bar */}
        <motion.div className="top-bar"
          initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.35, duration: 0.3 }}>
          <AnimatePresence mode="wait">
            <motion.div key={tab}
              initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.18 }}>
              <div className="top-bar-title" style={{ fontFamily: 'var(--font-ui)' }}>
                {NAV.find(n => n.id === tab)?.label}
              </div>
              <div className="top-bar-sub" style={{ fontFamily: 'var(--font-ui)' }}>
                {NAV.find(n => n.id === tab)?.desc}
              </div>
            </motion.div>
          </AnimatePresence>
          <div className="top-bar-right">
            <AnimatePresence>
              {urgentCount > 0 && (
                <motion.div className="urgent-pill"
                  initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}
                  exit={{ scale: 0.8, opacity: 0 }} transition={{ duration: 0.2 }}
                  style={{ fontFamily: 'var(--font-ui)' }}>
                  <span className="urgent-dot" />{urgentCount} Urgent
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </motion.div>

        {/* Page content — pages must NOT have their own headings */}
        <div ref={mainRef} className="page-content">
          <AnimatePresence mode="wait">
            <motion.div key={tab}
              initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.25, ease: [0.4, 0, 0.2, 1] }}>
              {tab === 'intake'    && <IntakeForm    onSubmitted={r => { setLastIntake(r); navigate('dashboard'); }} />}
              {tab === 'dashboard' && <NurseDashboard initial={lastIntake} />}
              {tab === 'queue'     && <QueueView      onUrgentCountChange={setUrgentCount} />}
              {tab === 'doctors'   && <DoctorPanel />}
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
