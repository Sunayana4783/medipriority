// Thin fetch wrapper over the FastAPI backend.
// In development: Vite proxies /api -> localhost:8000
// In production: points directly to Render backend
declare const __API_BASE__: string;

const PROD_BACKEND = 'https://medipriority-backend1-76zo.onrender.com';

const BASE = (() => {
  // Check if we're in development (localhost)
  if (typeof window !== 'undefined' && window.location.hostname === 'localhost') {
    return '/api';
  }
  // Production: use injected env var, or fallback to hardcoded URL
  try {
    if (typeof __API_BASE__ !== 'undefined' && __API_BASE__) {
      return `${__API_BASE__}/api`;
    }
  } catch {
    // __API_BASE__ not defined
  }
  return `${PROD_BACKEND}/api`;
})();

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const detail = body?.detail;
    const msg =
      typeof detail === 'string'
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg ?? '').join('; ')
          : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return body as T;
}

export const api = {
  health: () => request<{ status: string }>('/health'),

  // Intake / patient info
  intake: (payload: unknown) =>
    request<import('./types').IntakeResponse>('/intake', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getVisit: (visitId: string) =>
    request<import('./types').VisitDetail>(`/visits/${visitId}`),
  listVisits: () =>
    request<{ visit_id: string; chief_complaint: string | null; status: string; arrival_ts: string }[]>('/visits?limit=50'),

  // Predictions
  predict: (visitId: string) =>
    request<import('./types').Recommendation>(`/predict/${visitId}`, { method: 'POST' }),
  predictionHistory: (visitId: string) =>
    request<import('./types').PredictionRecord[]>(`/predictions/${visitId}`),

  // Nurse review
  review: (payload: {
    visit_id: string;
    action: string;
    reviewed_by: string;
    review_notes?: string;
    overridden_level?: number;
    overridden_department?: string;
    overridden_red_flags?: string;
    new_vitals?: {
      bp_systolic?: number | null;
      bp_diastolic?: number | null;
      pulse_bpm?: number | null;
      temp_c?: number | null;
      spo2_pct?: number | null;
    };
  }) =>
    request<import('./types').ReviewRecord>('/reviews', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Queue
  queue: () => request<import('./types').QueueResponse>('/queue'),
  callNext: (doctorId: string) =>
    request<import('./types').CallNextResponse>('/queue/call-next', {
      method: 'POST',
      body: JSON.stringify({ doctor_id: doctorId }),
    }),
  complete: (visitId: string) =>
    request<{ visit_id: string; state: string; doctor_now: string; recommended_next_visit_id: string | null }>(
      `/queue/${visitId}/complete`,
      { method: 'POST' },
    ),
  updatePriority: (visitId: string, payload: { new_level: number; reviewed_by: string; notes?: string }) =>
    request<{ visit_id: string; previous_priority: number; new_priority: number }>(
      `/queue/${visitId}/priority`,
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  // Doctors
  doctors: () => request<import('./types').Doctor[]>('/doctors'),
  createDoctor: (payload: { full_name: string; specialty?: string | null }) =>
    request<{ doctor_id: string; status: string }>('/doctors', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  setDoctorStatus: (doctorId: string, status: string, currentVisitId?: string | null) =>
    request<{ doctor_id: string; status: string; recommended_next_patient: unknown }>(
      `/doctors/${doctorId}/status`,
      { method: 'PATCH', body: JSON.stringify({ status, current_visit_id: currentVisitId ?? null }) },
    ),
};
