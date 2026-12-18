import { AnimatePresence, motion } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import DoctorPanel from './components/DoctorPanel';
import IntakeForm from './components/IntakeForm';
import NurseDashboard from './components/NurseDashboard';
import QueueView from './components/QueueView';
import type { IntakeResponse } from './types';

type Tab = 'intake' | 'dashboard' | 'queue' | 'doctors';

const TABS: { id: Tab; label: string; desc: string }[] = [
  { id: 'intake',    label: 'Patient Intake',   desc: 'Register & assess' },
  { id: 'dashboard', label: 'Nurse Dashboard',  desc: 'Review & decide' },
  { id: 'queue',     label: 'Queue',            desc: 'Live priority queue' },
  { id: 'doctors',   label: 'Doctors',          desc: 'Availability & call-next' },
];

const pageVariants = {
  initial:  { opacity: 0, y: 18 },
  animate:  { opacity: 1, y: 0 },
  exit:     { opacity: 0, y: -10 },
};

function LiveClock() {
  const [time, setTime] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setTime(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <motion.span
      className="header-time"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ delay: 0.5 }}
    >
      {time.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })}&nbsp;
      {time.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })}
    </motion.span>
  );
}

function UrgentBadge({ count }: { count: number }) {
  return (
    <AnimatePresence>
      {count > 0 && (
        <motion.span
          className="header-badge alert-pulse"
          initial={{ scale: 0, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          exit={{ scale: 0, opacity: 0 }}
          transition={{ type: 'spring', stiffness: 500, damping: 25 }}
        >
          {count} Urgent
        </motion.span>
      )}
    </AnimatePresence>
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

      {/* ── Animated header ──────────────────────────────────── */}
      <motion.header
        className="app-header"
        initial={{ y: -64 }}
        animate={{ y: 0 }}
        transition={{ type: 'spring', stiffness: 300, damping: 30 }}
      >
        {/* Logo */}
        <motion.div
          className="app-logo"
          initial={{ opacity: 0, x: -20 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ delay: 0.1 }}
        >
          <div className="app-logo-mark">M</div>
          <div>
            <span className="app-logo-text">MediPriority</span>
            <span className="app-logo-sub">OPD Triage · Chandrapuri District Hospital</span>
          </div>
        </motion.div>

        {/* Nav tabs */}
        <nav className="nav-tabs">
          {TABS.map((t, i) => (
            <motion.button
              key={t.id}
              className={`nav-tab${tab === t.id ? ' active' : ''}`}
              onClick={() => navigate(t.id)}
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.1 + i * 0.06 }}
              whileHover={{ scale: 1.03 }}
              whileTap={{ scale: 0.97 }}
            >
              {t.label}
              {tab === t.id && (
                <motion.div
                  layoutId="active-tab-indicator"
                  style={{
                    position: 'absolute', bottom: -2, left: 0, right: 0,
                    height: 2, background: 'white', borderRadius: 2,
                  }}
                  transition={{ type: 'spring', stiffness: 500, damping: 35 }}
                />
              )}
            </motion.button>
          ))}
        </nav>

        <div className="header-right">
          <UrgentBadge count={urgentCount} />
          <LiveClock />
        </div>
      </motion.header>

      {/* ── Main content with page transitions ───────────────── */}
      <div ref={mainRef} style={{ overflowY: 'auto', flex: 1 }}>
        <div className="app-main">

          {/* Disclaimer */}
          <motion.div
            className="disclaimer-banner"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            transition={{ delay: 0.4, duration: 0.3 }}
          >
            Clinical decision-support prototype trained on synthetic data only.
            Nurses retain full clinical responsibility for every triage decision.
            Hard-coded safety rules cannot be overridden by this system.
          </motion.div>

          {/* Page content */}
          <AnimatePresence mode="wait">
            <motion.div
              key={tab}
              variants={pageVariants}
              initial="initial"
              animate="animate"
              exit="exit"
            >
              {tab === 'intake'    && <IntakeForm onSubmitted={res => { setLastIntake(res); navigate('dashboard'); }} />}
              {tab === 'dashboard' && <NurseDashboard initial={lastIntake} />}
              {tab === 'queue'     && <QueueView onUrgentCountChange={setUrgentCount} />}
              {tab === 'doctors'   && <DoctorPanel />}
            </motion.div>
          </AnimatePresence>

        </div>
      </div>
    </div>
  );
}
