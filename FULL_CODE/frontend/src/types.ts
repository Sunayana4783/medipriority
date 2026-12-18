// Shared API types — mirror the FastAPI response models exactly.

export interface Recommendation {
  visit_id: string;
  prediction_id: string;
  triage_level: number | null; // null when ABSTAIN
  is_abstain: boolean;
  department: string;
  red_flags: string[];
  confidence: number;
  decided_by: 'safety_engine' | 'ml_model' | 'abstain_rule';
  safety_reason: string;
  amber_advisory: string;
  data_warnings: string[];
}

export interface QueueInfo {
  priority_level: number;
  sub_queue: string;
  state: string;
  position_in_lane: number;
  patients_ahead: string[];
  enqueued_at: string | null;
  reassessment_alert: boolean;
}

export interface IntakeResponse {
  visit_id: string;
  missing_fields: string[];
  recommendation: Recommendation;
  queue: QueueInfo;
}

export interface VitalsRecord {
  vitals_id: string;
  measured_at: string;
  bp_systolic: number | null;
  bp_diastolic: number | null;
  pulse_bpm: number | null;
  temp_c: number | null;
  spo2_pct: number | null;
  is_reassessment: boolean;
}

export interface VisitDetail {
  visit_id: string;
  arrival_ts: string;
  status: string;
  chief_complaint: string | null;
  age_years: number | null;
  sex: string | null;
  pregnant: string | null;
  arrival_mode: string | null;
  known_conditions: string | null;
  current_medications: string | null;
  vitals_history: VitalsRecord[];
  latest_prediction: Recommendation | null;
  queue: QueueInfo | null;
  reviews: ReviewRecord[];
}

export interface ReviewRecord {
  review_id: string;
  visit_id: string;
  action: string;
  overridden_level: number | null;
  overridden_department: string | null;
  overridden_red_flags: string | null;
  review_notes: string | null;
  reviewed_by: string;
  reviewed_at: string;
}

export interface QueueEntry {
  visit_id: string;
  priority_level: number;
  sub_queue: string;
  state: string;
  wait_minutes: number;
  reassessment_alert: boolean;
  chief_complaint: string | null;
  visit_status: string | null;
}

export interface QueueResponse {
  main_queue: QueueEntry[];
  needs_nurse_assessment: QueueEntry[];
  reassessment_alerts: {
    visit_id: string;
    priority_level: number;
    wait_minutes: number;
    target_minutes: number;
    sub_queue: string;
    message: string;
  }[];
  statistics: {
    main_queue_length: number;
    nurse_assessment_queue_length: number;
    waiting_by_level: Record<string, number>;
    max_wait_minutes: number;
    mean_wait_minutes: number;
  };
  capacity: {
    urgent_patients_waiting: number;
    doctors_available: number;
    doctors_busy: number;
    capacity_alert: boolean;
    capacity_message: string;
  };
}

export interface Doctor {
  doctor_id: string;
  full_name: string;
  specialty: string | null;
  status: 'available' | 'in_consultation' | 'emergency_response' | 'unavailable';
  current_visit_id: string | null;
}

export interface CallNextResponse {
  assigned_visit_id: string | null;
  priority_level: number | null;
  doctor_id: string;
  doctor_status: string;
  message: string;
  next_recommendation: { visit_id: string; priority_level: number; wait_minutes: number } | null;
  capacity: QueueResponse['capacity'];
}

export interface PredictionRecord {
  prediction_id: string;
  triage_level: number;
  department: string;
  red_flags: string[];
  confidence: number | null;
  decided_by: string;
  safety_reason: string | null;
  data_warnings: string[];
  is_abstain: boolean;
  is_emergency: boolean;
  created_at: string;
}
