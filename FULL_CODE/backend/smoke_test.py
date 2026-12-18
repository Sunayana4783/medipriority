"""
smoke_test.py — end-to-end backend scenario (also the demo walkthrough).

Run from teamID_H1/FULL_CODE:
    py -3 -m backend.smoke_test

Uses a throwaway SQLite database (backend_smoke.db) so the real database
and organizer files are untouched. Exercises:
  health, doctors CRUD/status, intake (normal / emergency / ABSTAIN),
  queue ordering + lanes + capacity alert, call-next (incl. refusal to
  interrupt), completion, nurse priority update, review override with the
  safety guard, prediction history.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

DB_PATH = _FC / "backend_smoke.db"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH.as_posix()}"

from fastapi.testclient import TestClient          # noqa: E402

from backend.main import app                        # noqa: E402


def check(label: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] {label}" + (f"  -> {detail}" if detail and not ok else ""))
    if not ok:
        raise AssertionError(label)


def main() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()

    with TestClient(app) as client:
        print("Backend smoke test / demo scenario")
        print("-" * 60)

        # 1. health
        r = client.get("/api/health")
        check("GET /api/health", r.status_code == 200)
        print(f"    status={r.json()['status']}")

        # 2. doctors list (seeded) + create + set available
        r = client.get("/api/doctors")
        check("GET /api/doctors", r.status_code == 200 and len(r.json()) >= 2)
        doc_id = r.json()[0]["doctor_id"]
        r = client.patch(f"/api/doctors/{doc_id}/status",
                         json={"status": "in_consultation",
                               "current_visit_id": "OPD-OTHER"})
        check("doctor -> in_consultation", r.status_code == 200)
        r = client.get("/api/queue")
        r = client.patch(f"/api/doctors/{doc_id}/status",
                         json={"status": "unavailable"})
        check("doctor -> unavailable", r.status_code == 200)

        # 3. intake: routine patient
        r = client.post("/api/intake", json={
            "age_years": 30, "sex": "F", "pregnant": "N",
            "arrival_mode": "walk-in",
            "chief_complaint": "kamar dard since 2 weeks",
            "vitals": {"bp_systolic": 118, "bp_diastolic": 76,
                       "pulse_bpm": 82, "temp_c": 36.8, "spo2_pct": 99},
        })
        check("intake routine", r.status_code == 200, r.text)
        routine = r.json()
        check("routine level predicted", routine["recommendation"]["triage_level"] in (3, 4, 5))
        check("routine lane main", routine["queue"]["sub_queue"] == "main")
        print(f"    visit={routine['visit_id']} "
              f"level={routine['recommendation']['triage_level']} "
              f"missing={routine['missing_fields']}")

        # 4. intake: emergency patient (critical recorded SpO2)
        r = client.post("/api/intake", json={
            "age_years": 67, "sex": "M",
            "chief_complaint": "seene mein dard, pasli chal rahi hai",
            "vitals": {"bp_systolic": 100, "bp_diastolic": 64,
                       "pulse_bpm": 118, "temp_c": 36.9, "spo2_pct": 83},
        })
        check("intake emergency", r.status_code == 200, r.text)
        emerg = r.json()
        check("emergency forced by safety engine",
              emerg["recommendation"]["decided_by"] == "safety_engine"
              and emerg["recommendation"]["triage_level"] == 1)
        check("emergency dept Emergency/Casualty",
              emerg["recommendation"]["department"] == "Emergency/Casualty")
        print(f"    visit={emerg['visit_id']} level=1 reason="
              f"{emerg['recommendation']['safety_reason'][:60]}")

        # 5. intake: implausible vitals flagged, not silently fixed
        r = client.post("/api/intake", json={
            "age_years": 45, "sex": "M",
            "chief_complaint": "pet dard hafte se",
            "vitals": {"bp_systolic": 110, "bp_diastolic": 70,
                       "pulse_bpm": 1544, "temp_c": 391, "spo2_pct": 999},
        })
        check("intake implausible vitals accepted + flagged", r.status_code == 200, r.text)
        noisy = r.json()
        check("vital plausibility warnings present",
              len(noisy["recommendation"]["data_warnings"]) >= 2,
              str(noisy["recommendation"]["data_warnings"]))
        print(f"    warnings={noisy['recommendation']['data_warnings']}")

        # 6. intake: ABSTAIN patient (uninformative complaint, no vitals)
        r = client.post("/api/intake", json={
            "age_years": 40, "sex": "M", "chief_complaint": "-",
        })
        check("intake abstain", r.status_code == 200, r.text)
        abst = r.json()
        check("abstain flagged", abst["recommendation"]["is_abstain"] is True)
        check("abstain lane needs_nurse_assessment",
              abst["queue"]["sub_queue"] == "needs_nurse_assessment")
        print(f"    visit={abst['visit_id']} ABSTAIN -> nurse lane")

        # 7. validation: bad sex rejected
        r = client.post("/api/intake", json={"age_years": 20, "sex": "X"})
        check("invalid sex rejected (422)", r.status_code == 422)

        # 8. queue view: lanes ordered, capacity reported
        r = client.get("/api/queue")
        check("GET /api/queue", r.status_code == 200)
        q = r.json()
        lvls = [e["priority_level"] for e in q["main_queue"]]
        check("main queue sorted by priority",
              lvls == sorted(lvls), str(lvls))
        check("abstain lane separate",
              any(e["visit_id"] == abst["visit_id"]
                  for e in q["needs_nurse_assessment"]))
        print(f"    main levels={lvls} "
              f"nurse_lane={len(q['needs_nurse_assessment'])} "
              f"capacity_alert={q['capacity']['capacity_alert']}")

        # 9. call-next refused while doctor busy (rule 10)
        client.patch(f"/api/doctors/{doc_id}/status",
                    json={"status": "in_consultation", "current_visit_id": "OPD-BUSY"})
        r = client.post("/api/queue/call-next", json={"doctor_id": doc_id})
        check("call-next refuses to interrupt consultation",
              r.status_code == 409, r.text)

        # 10. doctor available -> call-next assigns highest priority (rule 9)
        client.patch(f"/api/doctors/{doc_id}/status", json={"status": "available"})
        r = client.post("/api/queue/call-next", json={"doctor_id": doc_id})
        check("call-next assigns emergency first",
              r.status_code == 200
              and r.json()["assigned_visit_id"] == emerg["visit_id"], r.text)
        print(f"    assigned={r.json()['assigned_visit_id']} "
              f"next_rec={r.json()['next_recommendation']}")

        # 11. complete consultation -> doctor available again
        r = client.post(f"/api/queue/{emerg['visit_id']}/complete")
        check("complete consultation", r.status_code == 200)

        # 12. nurse priority update (rule 7) — raise routine patient
        r = client.post(f"/api/queue/{routine['visit_id']}/priority",
                        json={"new_level": 2, "reviewed_by": "nurse1",
                              "notes": "patient collapsed in waiting area"})
        check("nurse priority update", r.status_code == 200
              and r.json()["new_priority"] == 2)

        # 13. safety guard: cannot lower a safety-forced emergency
        r = client.post("/api/reviews", json={
            "visit_id": emerg["visit_id"], "action": "override",
            "reviewed_by": "nurse1", "overridden_level": 4,
        })
        check("override below safety-forced level refused (409)",
              r.status_code == 409, r.text)

        # 14. legitimate override accepted
        r = client.post("/api/reviews", json={
            "visit_id": noisy["visit_id"], "action": "override",
            "reviewed_by": "nurse1", "overridden_level": 3,
            "review_notes": "triaged as urgent after examining patient",
        })
        check("legitimate override accepted", r.status_code == 200, r.text)

        # 15. reassess with fresh vitals + re-predict
        r = client.post("/api/reviews", json={
            "visit_id": abst["visit_id"], "action": "reassess",
            "reviewed_by": "nurse1",
            "new_vitals": {"bp_systolic": 150, "bp_diastolic": 95,
                           "pulse_bpm": 100, "temp_c": 37.2, "spo2_pct": 97},
        })
        check("reassess with new vitals", r.status_code == 200, r.text)
        r = client.post(f"/api/predict/{abst['visit_id']}")
        check("re-predict after reassessment",
              r.status_code == 200 and not r.json()["is_abstain"], r.text)
        print(f"    re-predicted level={r.json()['triage_level']} "
              f"dept={r.json()['department']}")

        # 16. history endpoints
        r = client.get(f"/api/predictions/{abst['visit_id']}")
        check("prediction history", r.status_code == 200 and len(r.json()) >= 2)
        r = client.get(f"/api/visits/{emerg['visit_id']}")
        check("patient card", r.status_code == 200
              and r.json()["latest_prediction"]["decided_by"] == "safety_engine")
        r = client.get("/api/reviews")
        check("review history", r.status_code == 200 and len(r.json()) >= 3)

    if DB_PATH.exists():
        DB_PATH.unlink()
    print()
    print("All backend smoke tests PASSED.")


if __name__ == "__main__":
    main()
