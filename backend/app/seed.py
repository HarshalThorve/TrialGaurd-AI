"""Demonstration data. Every trial is labelled SAMPLE and every patient is synthetic."""
from datetime import date, timedelta

from sqlalchemy.orm import Session

from . import audit, models
from .schemas import Criterion, PatientData
from .services import core


def ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def crit(kind, field, op, value, source, unit=None, status="VERIFIED", **extra):
    return Criterion(kind=kind, field=field, operator=op, value=value, unit=unit, source_text=source,
                     status=status, **extra).model_dump()


def trial_defs():
    t2d = [
        crit("inclusion", "age", "BETWEEN", [18, 65], "Age 18 to 65 years", "years"),
        crit("inclusion", "diagnosis", "EQUALS", "Type 2 Diabetes", "Diagnosis of Type 2 Diabetes"),
        crit("inclusion", "hba1c", "BETWEEN", [7, 10], "HbA1c between 7% and 10%", "%"),
        crit("exclusion", "chemotherapy", "NOT_WITHIN", 6, "Chemotherapy within the previous 6 months", "months"),
        crit("exclusion", "medication", "IN", ["insulin"], "Current insulin therapy"),
        crit("exclusion", "condition", "EQUALS", "pregnancy", "Pregnancy"),
    ]
    ckd = [
        crit("inclusion", "age", "GREATER_OR_EQUAL", 40, "Age 40 years or older", "years"),
        crit("inclusion", "diagnosis", "EQUALS", "Chronic Kidney Disease", "Diagnosis of Chronic Kidney Disease"),
        crit("inclusion", "egfr", "BETWEEN", [30, 60], "eGFR between 30 and 60 mL/min/1.73m2", "mL/min/1.73m2"),
        crit("exclusion", "treatment", "IN", ["dialysis"], "Prior dialysis"),
        crit("exclusion", "other", "UNSUPPORTED", None,
             "Any condition that, in the investigator's opinion, makes participation unsafe"),
    ]
    htn = [
        crit("inclusion", "age", "BETWEEN", [30, 75], "Age 30 to 75 years", "years", status="DRAFT"),
        crit("inclusion", "diagnosis", "EQUALS", "Hypertension", "Diagnosis of Hypertension", status="DRAFT"),
        crit("inclusion", "systolic_bp", "GREATER_OR_EQUAL", 140, "Systolic blood pressure of at least 140 mmHg",
             "mmHg", status="DRAFT"),
        crit("exclusion", "condition", "EQUALS", "pregnancy", "Pregnancy", status="DRAFT"),
    ]
    specs = [
        ("SAMPLE-T2D-001", "SAMPLE: Oral add-on therapy in adults with Type 2 Diabetes", "PHASE2",
         "RECRUITING", "Type 2 Diabetes", t2d),
        ("SAMPLE-CKD-002", "SAMPLE: Kidney-protection study in Chronic Kidney Disease", "PHASE3",
         "RECRUITING", "Chronic Kidney Disease", ckd),
        ("SAMPLE-HTN-003", "SAMPLE: Once-daily combination for Hypertension", "PHASE3",
         "NOT_YET_RECRUITING", "Hypertension", htn),
    ]
    for tid, title, phase, status, condition, criteria in specs:
        text = "\n".join(
            [f"{k.title()} Criteria:\n" + "\n".join(f"* {c['source_text']}" for c in criteria if c["kind"] == k)
             for k in ("inclusion", "exclusion")])
        yield dict(id=tid, title=title, phase=phase, status=status, conditions=[condition], eligibility_text=text,
                   description=f"Fictional demonstration study about {condition}. Not a real clinical trial.",
                   sponsor="TrialGuard Demo Sponsor (fictional)", locations=["Demo Site, Mumbai, India"],
                   source_url="", is_sample=True), criteria


def patient_defs() -> list[tuple[str, dict]]:
    def lab(value, unit: str, days: int) -> dict:
        return {"value": value, "unit": unit, "date": ago(days)}

    def baseline_labs(
        *,
        bmi: float | None,
        egfr: float | None,
        sbp: int | None,
        dbp: int | None,
        fg: int,
        cr: float,
        alt: int,
        ast: int,
        ldl: int,
        days: int,
    ) -> dict:
        out: dict[str, dict] = {
            "fasting_glucose": lab(fg, "mg/dL", days),
            "creatinine": lab(cr, "mg/dL", days),
            "alt": lab(alt, "U/L", days),
            "ast": lab(ast, "U/L", days),
            "ldl": lab(ldl, "mg/dL", days),
        }
        if bmi is not None:
            out["bmi"] = lab(bmi, "kg/m2", days)
        if egfr is not None:
            out["egfr"] = lab(egfr, "mL/min/1.73m2", days)
        if sbp is not None:
            out["systolic_bp"] = lab(sbp, "mmHg", days)
        if dbp is not None:
            out["diastolic_bp"] = lab(dbp, "mmHg", days)
        return out

    def p(scenario, age, gender, dx="Type 2 Diabetes", hba1c=8.1, meds=None, treatments=None,
          conditions=None, history=None, labs=None, unit="%", **flags):
        all_labs = dict(labs or {})
        if hba1c is not None:
            all_labs["hba1c"] = {"value": hba1c, "unit": unit, "date": ago(30)}
        data = dict(scenario=scenario, age=age, gender=gender, diagnosis=dx, labs=all_labs,
                    medications=meds if meds is not None else [med("Metformin", "biguanide")],
                    treatments=treatments or [], conditions=conditions or [], medical_history=history or [],
                    conditions_complete=True, medications_complete=True, treatments_complete=True)
        data.update(flags)
        return PatientData(**data).model_dump(mode="json")

    def med(name, cls="", status="current", start=400, end=None):
        return {"name": name, "drug_class": cls, "status": status, "start_date": ago(start),
                "end_date": ago(end) if end is not None else None}

    def tx(name, days):
        return {"name": name, "date": ago(days) if days is not None else None}

    def kidney(v):
        return {"egfr": {"value": v, "unit": "mL/min/1.73m2", "date": ago(20)}}

    def bp(v):
        return {"systolic_bp": {"value": v, "unit": "mmHg", "date": ago(10)}}

    rows = [
        p("Satisfies all verified criteria", 45, "Female",
          labs=baseline_labs(bmi=28.4, egfr=91, sbp=126, dbp=80, fg=152, cr=0.84, alt=24, ast=21, ldl=98, days=18)),
        p("Fails age criterion", 72, "Male",
          labs=baseline_labs(bmi=27.2, egfr=76, sbp=134, dbp=82, fg=158, cr=1.06, alt=26, ast=23, ldl=108, days=24)),
        p("Missing HbA1c", 35, "Male", hba1c=None,
          labs=baseline_labs(bmi=None, egfr=98, sbp=122, dbp=78, fg=142, cr=0.88, alt=22, ast=19, ldl=102, days=28)),
        p("Taking an excluded medication", 51, "Female", meds=[med("Insulin glargine", "insulin")],
          labs=baseline_labs(bmi=33.1, egfr=84, sbp=132, dbp=84, fg=174, cr=0.92, alt=29, ast=25, ldl=116, days=16)),
        p("Chemotherapy with missing date", 58, "Male", treatments=[tx("chemotherapy", None)],
          labs=baseline_labs(bmi=26.5, egfr=80, sbp=128, dbp=80, fg=149, cr=0.98, alt=34, ast=31, ldl=96, days=32)),
        p("Unrecognised HbA1c unit", 49, "Female", hba1c=64, unit="units",
          labs=baseline_labs(bmi=29.7, egfr=88, sbp=124, dbp=79, fg=156, cr=0.82, alt=21, ast=20, ldl=104, days=21)),
        p("Recent chemotherapy", 54, "Female", treatments=[tx("chemotherapy", 60)],
          labs=baseline_labs(bmi=25.9, egfr=82, sbp=123, dbp=77, fg=146, cr=0.86, alt=38, ast=35, ldl=94, days=19)),
        p("Chemotherapy long ago", 60, "Male", treatments=[tx("chemotherapy", 900)],
          labs=baseline_labs(bmi=30.2, egfr=79, sbp=130, dbp=82, fg=162, cr=1.01, alt=25, ast=22, ldl=110, days=25)),
        p("HbA1c reported in mmol/mol", 47, "Male", hba1c=64, unit="mmol/mol",
          labs=baseline_labs(bmi=31.5, egfr=93, sbp=129, dbp=81, fg=160, cr=0.94, alt=28, ast=24, ldl=112, days=17)),
        p("HbA1c above range", 39, "Female", hba1c=11.4,
          labs=baseline_labs(bmi=35.8, egfr=95, sbp=135, dbp=84, fg=218, cr=0.79, alt=36, ast=29, ldl=138, days=15)),
        p("Pregnancy recorded", 29, "Female", conditions=["Pregnancy"],
          labs=baseline_labs(bmi=24.1, egfr=97, sbp=118, dbp=74, fg=134, cr=0.72, alt=18, ast=17, ldl=92, days=22)),
        p("Medication history incomplete", 43, "Male", meds=[], medications_complete=False,
          labs=baseline_labs(bmi=28.9, egfr=90, sbp=127, dbp=81, fg=154, cr=0.95, alt=27, ast=23, ldl=106, days=34)),
        p("Different diagnosis", 33, "Female", dx="Type 1 Diabetes", meds=[],
          labs=baseline_labs(bmi=22.5, egfr=96, sbp=120, dbp=76, fg=144, cr=0.78, alt=19, ast=18, ldl=86, days=26)),
        p("Non-specific diagnosis", 50, "Male", dx="Diabetes",
          labs=baseline_labs(bmi=30.8, egfr=85, sbp=131, dbp=83, fg=166, cr=0.97, alt=30, ast=26, ldl=118, days=36)),
        p("Age not recorded", None, "Female",
          labs=baseline_labs(bmi=None, egfr=87, sbp=126, dbp=79, fg=150, cr=0.85, alt=23, ast=21, ldl=99, days=40)),
        p("Past insulin use only", 56, "Male", meds=[med("Insulin", "insulin", "past", 900, 700), med("Metformin", "biguanide")],
          labs=baseline_labs(bmi=32.4, egfr=81, sbp=133, dbp=84, fg=168, cr=1.02, alt=26, ast=24, ldl=114, days=29)),
        p("Kidney study candidate", 63, "Female", dx="Chronic Kidney Disease", hba1c=None, meds=[],
          labs={**baseline_labs(bmi=27.1, egfr=None, sbp=134, dbp=83, fg=98, cr=1.65, alt=20, ast=19, ldl=105, days=31), **kidney(44)}),
        p("Kidney study: on dialysis history", 68, "Male", dx="Chronic Kidney Disease", hba1c=None, meds=[],
          labs={**baseline_labs(bmi=25.4, egfr=None, sbp=136, dbp=84, fg=102, cr=1.92, alt=22, ast=20, ldl=101, days=38), **kidney(38)},
          treatments=[tx("dialysis", 200)]),
        p("Hypertension candidate", 52, "Male", dx="Hypertension", hba1c=None, meds=[],
          labs={**baseline_labs(bmi=29.3, egfr=86, sbp=None, dbp=94, fg=96, cr=0.96, alt=27, ast=23, ldl=126, days=27), **bp(152)}),
        p("Hypertension, missing blood pressure", 46, "Female", dx="Hypertension", hba1c=None, meds=[],
          labs=baseline_labs(bmi=26.8, egfr=92, sbp=None, dbp=None, fg=94, cr=0.81, alt=16, ast=17, ldl=109, days=45)),
        p("Satisfies all verified criteria", 64, "Female", hba1c=7.0,
          labs=baseline_labs(bmi=27.8, egfr=78, sbp=128, dbp=80, fg=132, cr=0.89, alt=21, ast=20, ldl=88, days=23)),
        p("Just outside age range", 66, "Male", history=["Appendectomy"],
          labs=baseline_labs(bmi=24.6, egfr=75, sbp=130, dbp=82, fg=148, cr=1.04, alt=24, ast=22, ldl=95, days=42)),
    ]
    return [(f"P{i + 1:03d}", d) for i, d in enumerate(rows)]


def import_patients(db: Session, *, stats: dict[str, int] | None = None) -> int:
    """Insert missing sample profiles and safely backfill newly added baseline labs on existing seeded rows."""
    added = 0
    updated = 0
    for pid, data in patient_defs():
        existing = db.get(models.PatientProfile, pid)
        if not existing:
            db.add(models.PatientProfile(id=pid, data=data))
            added += 1
            continue
        if existing.is_deleted:
            continue
        # Only merge baseline lab keys that do not already exist; never overwrite user edits or remove fields.
        cur_data = dict(existing.data or {})
        cur_labs = dict(cur_data.get("labs") or {})
        seed_labs = data.get("labs") or {}
        missing_keys = [k for k in seed_labs if k not in cur_labs]
        if missing_keys:
            for k in missing_keys:
                cur_labs[k] = seed_labs[k]
            cur_data["labs"] = cur_labs
            existing.data = cur_data
            existing.updated_at = models.now()
            updated += 1
    db.flush()
    if stats is not None:
        stats["added"] = added
        stats["updated"] = updated
    return added


def seed(db: Session):
    if db.query(models.User).first():
        return
    db.add_all([models.User(id="R001", name="Demo Researcher", role="Clinical Research Coordinator"),
                models.User(id="R002", name="Demo Investigator", role="Principal Investigator")])
    for fields, criteria in trial_defs():
        trial = models.ClinicalTrial(**fields)
        db.add(trial)
        db.flush()
        core.save_criteria(db, trial, [{**c, "id": f"C{i + 1}"} for i, c in enumerate(criteria)], "sample")
    import_patients(db)
    audit.log(db, "Loaded sample trials and synthetic patients", "System")
    core.run_matching(db, "SAMPLE-T2D-001")
