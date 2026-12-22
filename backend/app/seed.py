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
        p("Satisfies all verified criteria", 45, "Female"),
        p("Fails age criterion", 72, "Male"),
        p("Missing HbA1c", 35, "Male", hba1c=None),
        p("Taking an excluded medication", 51, "Female", meds=[med("Insulin glargine", "insulin")]),
        p("Chemotherapy with missing date", 58, "Male", treatments=[tx("chemotherapy", None)]),
        p("Unrecognised HbA1c unit", 49, "Female", hba1c=64, unit="units"),
        p("Recent chemotherapy", 54, "Female", treatments=[tx("chemotherapy", 60)]),
        p("Chemotherapy long ago", 60, "Male", treatments=[tx("chemotherapy", 900)]),
        p("HbA1c reported in mmol/mol", 47, "Male", hba1c=64, unit="mmol/mol"),
        p("HbA1c above range", 39, "Female", hba1c=11.4),
        p("Pregnancy recorded", 29, "Female", conditions=["Pregnancy"]),
        p("Medication history incomplete", 43, "Male", meds=[], medications_complete=False),
        p("Different diagnosis", 33, "Female", dx="Type 1 Diabetes", meds=[]),
        p("Non-specific diagnosis", 50, "Male", dx="Diabetes"),
        p("Age not recorded", None, "Female"),
        p("Past insulin use only", 56, "Male", meds=[med("Insulin", "insulin", "past", 900, 700), med("Metformin", "biguanide")]),
        p("Kidney study candidate", 63, "Female", dx="Chronic Kidney Disease", hba1c=None, meds=[], labs=kidney(44)),
        p("Kidney study: on dialysis history", 68, "Male", dx="Chronic Kidney Disease", hba1c=None, meds=[],
          labs=kidney(38), treatments=[tx("dialysis", 200)]),
        p("Hypertension candidate", 52, "Male", dx="Hypertension", hba1c=None, meds=[], labs=bp(152)),
        p("Hypertension, missing blood pressure", 46, "Female", dx="Hypertension", hba1c=None, meds=[]),
        p("Satisfies all verified criteria", 64, "Female", hba1c=7.0),
        p("Just outside age range", 66, "Male", history=["Appendectomy"]),
    ]
    return [(f"P{i + 1:03d}", d) for i, d in enumerate(rows)]


def import_patients(db: Session) -> int:
    added = 0
    for pid, data in patient_defs():
        if not db.get(models.PatientProfile, pid):
            db.add(models.PatientProfile(id=pid, data=data))
            added += 1
    db.flush()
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
