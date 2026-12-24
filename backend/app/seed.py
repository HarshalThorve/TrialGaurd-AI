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
        p("Hypertension candidate (moderate BP)", 46, "Female", dx="Hypertension", hba1c=None, meds=[],
          labs=baseline_labs(bmi=26.8, egfr=92, sbp=142, dbp=88, fg=94, cr=0.81, alt=16, ast=17, ldl=109, days=45)),
        p("Satisfies all verified criteria", 64, "Female", hba1c=7.0,
          labs=baseline_labs(bmi=27.8, egfr=78, sbp=128, dbp=80, fg=132, cr=0.89, alt=21, ast=20, ldl=88, days=23)),
        p("Just outside age range", 66, "Male", history=["Appendectomy"],
          labs=baseline_labs(bmi=24.6, egfr=75, sbp=130, dbp=82, fg=148, cr=1.04, alt=24, ast=22, ldl=95, days=42)),
        # --- Heart Failure (HFrEF & HFpEF): P023–P027 ---
        p("Heart Failure (HFrEF) candidate", 62, "Male", dx="HFrEF", hba1c=None,
          conditions=["Heart Failure", "Hypertension"],
          meds=[med("Sacubitril/valsartan", "arni"), med("Carvedilol", "beta blocker"),
                med("Empagliflozin", "sglt2 inhibitor"), med("Furosemide", "loop diuretic")],
          labs={**baseline_labs(bmi=27.8, egfr=68, sbp=122, dbp=76, fg=102, cr=1.12, alt=28, ast=24, ldl=94, days=20),
                "lvef": lab(32, "%", 20), "nt_probnp": lab(1480, "pg/mL", 18),
                "nyha_class": lab(2, "", 18), "heart_rate": lab(74, "bpm", 14)}),
        p("Heart Failure (HFpEF) candidate", 69, "Female", dx="HFpEF", hba1c=None,
          conditions=["Heart Failure", "Hypertension", "Obesity"],
          meds=[med("Empagliflozin", "sglt2 inhibitor"), med("Furosemide", "loop diuretic"), med("Losartan", "arb")],
          labs={**baseline_labs(bmi=31.2, egfr=62, sbp=132, dbp=80, fg=106, cr=1.02, alt=25, ast=22, ldl=108, days=22),
                "lvef": lab(58, "%", 22), "nt_probnp": lab(920, "pg/mL", 16),
                "nyha_class": lab(2, "", 16), "heart_rate": lab(72, "bpm", 12)}),
        p("Heart Failure missing LVEF/NT-proBNP", 58, "Male", dx="Heart Failure", hba1c=None,
          conditions=["Heart Failure"],
          meds=[med("Carvedilol", "beta blocker"), med("Furosemide", "loop diuretic")],
          labs={**baseline_labs(bmi=28.5, egfr=75, sbp=126, dbp=78, fg=98, cr=1.04, alt=24, ast=21, ldl=102, days=30),
                "nyha_class": lab(2, "", 24), "heart_rate": lab(78, "bpm", 20)}),
        p("Heart Failure NYHA IV severe renal exclusion", 79, "Male", dx="HFrEF", hba1c=None,
          conditions=["Heart Failure", "Chronic Kidney Disease"],
          meds=[med("Furosemide", "loop diuretic"), med("Carvedilol", "beta blocker")],
          labs={**baseline_labs(bmi=24.1, egfr=21, sbp=102, dbp=64, fg=110, cr=2.95, alt=39, ast=34, ldl=92, days=12),
                "lvef": lab(24, "%", 12), "nt_probnp": lab(4200, "pg/mL", 10),
                "nyha_class": lab(4, "", 10), "heart_rate": lab(96, "bpm", 10)}),
        p("Heart Failure pregnancy exclusion", 32, "Female", dx="Heart Failure", hba1c=None,
          conditions=["Heart Failure", "Pregnancy"],
          meds=[med("Carvedilol", "beta blocker")],
          labs={**baseline_labs(bmi=25.4, egfr=98, sbp=114, dbp=72, fg=92, cr=0.74, alt=19, ast=18, ldl=88, days=15),
                "lvef": lab(38, "%", 15), "nt_probnp": lab(650, "pg/mL", 15),
                "nyha_class": lab(2, "", 15), "heart_rate": lab(86, "bpm", 10)}),
        # --- Obesity / MASLD: P028–P032 ---
        p("Obesity / MASLD GLP-1 naive candidate", 48, "Female", dx="Obesity", hba1c=6.1,
          conditions=["MASLD", "Dyslipidemia"],
          meds=[med("Atorvastatin", "statin")],
          labs={**baseline_labs(bmi=34.2, egfr=88, sbp=128, dbp=82, fg=112, cr=0.82, alt=68, ast=52, ldl=132, days=19),
                "triglycerides": lab(215, "mg/dL", 19)}),
        p("MASLD / Obesity candidate with T2D", 53, "Male", dx="MASLD", hba1c=7.4,
          conditions=["Obesity", "Type 2 Diabetes"],
          meds=[med("Metformin", "biguanide"), med("Rosuvastatin", "statin")],
          labs={**baseline_labs(bmi=37.6, egfr=82, sbp=134, dbp=84, fg=142, cr=0.96, alt=84, ast=61, ldl=118, days=14),
                "triglycerides": lab(260, "mg/dL", 14)}),
        p("Obesity / MASLD missing liver labs", 42, "Female", dx="Obesity", hba1c=5.8,
          conditions=["MASLD"], meds=[], medications_complete=False,
          labs={"bmi": lab(31.8, "kg/m2", 26), "triglycerides": lab(190, "mg/dL", 26),
                "egfr": lab(94, "mL/min/1.73m2", 26), "systolic_bp": lab(124, "mmHg", 26)}),
        p("Obesity / MASLD on GLP-1 with high ALT/AST", 57, "Male", dx="Obesity", hba1c=6.8,
          conditions=["MASLD"],
          meds=[med("Semaglutide", "glp-1 agonist"), med("Atorvastatin", "statin")],
          labs={**baseline_labs(bmi=36.0, egfr=79, sbp=136, dbp=86, fg=126, cr=1.01, alt=245, ast=198, ldl=124, days=10),
                "triglycerides": lab(340, "mg/dL", 10)}),
        p("Obesity recent bariatric surgery and pregnancy", 36, "Female", dx="Obesity", hba1c=5.5,
          conditions=["Obesity", "Pregnancy"], meds=[],
          treatments=[tx("bariatric_surgery", 120)],
          labs={**baseline_labs(bmi=32.5, egfr=102, sbp=116, dbp=74, fg=94, cr=0.72, alt=32, ast=27, ldl=102, days=21),
                "triglycerides": lab(165, "mg/dL", 21)}),
        # --- Asthma / COPD: P033–P037 ---
        p("Eosinophilic Asthma candidate", 41, "Female", dx="Asthma", hba1c=None,
          conditions=["Asthma"],
          meds=[med("Budesonide/formoterol", "ics/laba"), med("Albuterol", "saba")],
          labs={**baseline_labs(bmi=26.4, egfr=96, sbp=118, dbp=76, fg=92, cr=0.78, alt=20, ast=19, ldl=96, days=18),
                "fev1_pct": lab(68, "%", 18), "eosinophils": lab(420, "cells/uL", 18),
                "smoking_pack_years": lab(0, "pack-years", 18)}),
        p("COPD moderate candidate", 64, "Male", dx="COPD", hba1c=None,
          conditions=["COPD", "Hypertension"],
          meds=[med("Tiotropium", "lama"), med("Budesonide/formoterol", "ics/laba"), med("Albuterol", "saba")],
          labs={**baseline_labs(bmi=25.1, egfr=74, sbp=132, dbp=82, fg=98, cr=1.02, alt=23, ast=21, ldl=104, days=22),
                "fev1_pct": lab(52, "%", 22), "eosinophils": lab(280, "cells/uL", 22),
                "smoking_pack_years": lab(32, "pack-years", 22)}),
        p("Asthma missing spirometry and eosinophils", 49, "Male", dx="Asthma", hba1c=None,
          conditions=["Asthma"], meds=[med("Albuterol", "saba")],
          labs={**baseline_labs(bmi=27.2, egfr=90, sbp=124, dbp=79, fg=95, cr=0.88, alt=22, ast=20, ldl=100, days=30),
                "smoking_pack_years": lab(4, "pack-years", 30)}),
        p("COPD severe FEV1 on systemic steroid", 71, "Male", dx="COPD", hba1c=None,
          conditions=["COPD", "Chronic Kidney Disease"],
          meds=[med("Tiotropium", "lama"), med("Prednisone", "corticosteroid")],
          labs={**baseline_labs(bmi=22.4, egfr=39, sbp=138, dbp=86, fg=112, cr=1.78, alt=27, ast=25, ldl=98, days=12),
                "fev1_pct": lab(24, "%", 12), "eosinophils": lab(90, "cells/uL", 12),
                "smoking_pack_years": lab(55, "pack-years", 12)}),
        p("Asthma pregnancy exclusion", 28, "Female", dx="Asthma", hba1c=None,
          conditions=["Asthma", "Pregnancy"], meds=[med("Albuterol", "saba")],
          labs={**baseline_labs(bmi=23.6, egfr=106, sbp=112, dbp=70, fg=88, cr=0.69, alt=17, ast=16, ldl=84, days=16),
                "fev1_pct": lab(79, "%", 16), "eosinophils": lab(310, "cells/uL", 16),
                "smoking_pack_years": lab(0, "pack-years", 16)}),
        # --- Atrial Fibrillation / Dyslipidemia: P038–P042 ---
        p("Atrial Fibrillation / Dyslipidemia candidate", 66, "Male", dx="Atrial Fibrillation", hba1c=None,
          conditions=["Dyslipidemia", "Hypertension"],
          meds=[med("Apixaban", "anticoagulant"), med("Atorvastatin", "statin"), med("Metoprolol", "beta blocker")],
          labs={**baseline_labs(bmi=28.2, egfr=72, sbp=136, dbp=84, fg=104, cr=1.08, alt=26, ast=23, ldl=142, days=17),
                "heart_rate": lab(88, "bpm", 17), "triglycerides": lab(178, "mg/dL", 17)}),
        p("Dyslipidemia / AFib candidate on rivaroxaban", 59, "Female", dx="Dyslipidemia", hba1c=None,
          conditions=["Atrial Fibrillation", "Hypertension"],
          meds=[med("Rivaroxaban", "anticoagulant"), med("Rosuvastatin", "statin")],
          labs={**baseline_labs(bmi=27.5, egfr=80, sbp=132, dbp=82, fg=99, cr=0.90, alt=24, ast=21, ldl=168, days=15),
                "heart_rate": lab(76, "bpm", 15), "triglycerides": lab(220, "mg/dL", 15)}),
        p("AFib / Dyslipidemia missing LDL and eGFR", 61, "Male", dx="Atrial Fibrillation", hba1c=None,
          conditions=["Dyslipidemia"], meds=[med("Apixaban", "anticoagulant")], medications_complete=False,
          labs={"systolic_bp": lab(128, "mmHg", 28), "diastolic_bp": lab(78, "mmHg", 28),
                "heart_rate": lab(92, "bpm", 28), "bmi": lab(28.0, "kg/m2", 28)}),
        p("AFib / Dyslipidemia severe CKD and uncontrolled BP", 77, "Female", dx="Atrial Fibrillation", hba1c=None,
          conditions=["Dyslipidemia", "Chronic Kidney Disease"],
          meds=[med("Warfarin", "anticoagulant"), med("Simvastatin", "statin")],
          labs={**baseline_labs(bmi=29.8, egfr=22, sbp=164, dbp=98, fg=112, cr=2.45, alt=30, ast=26, ldl=192, days=11),
                "heart_rate": lab(114, "bpm", 11), "triglycerides": lab(280, "mg/dL", 11)}),
        p("Dyslipidemia / AFib elevated ALT and triglycerides", 54, "Male", dx="Dyslipidemia", hba1c=None,
          conditions=["Atrial Fibrillation"],
          meds=[med("Rivaroxaban", "anticoagulant"), med("Atorvastatin", "statin")],
          labs={**baseline_labs(bmi=30.4, egfr=84, sbp=122, dbp=76, fg=101, cr=0.94, alt=188, ast=142, ldl=74, days=13),
                "heart_rate": lab(64, "bpm", 13), "triglycerides": lab(490, "mg/dL", 13)}),
    ]
    return [(f"P{i + 1:03d}", d) for i, d in enumerate(rows)]


def _month_offset(months_back: int) -> str:
    """Return YYYY-MM string `months_back` months before today."""
    today = date.today()
    y, m = today.year, today.month - months_back
    while m <= 0:
        m += 12
        y -= 1
    return f"{y:04d}-{m:02d}"


# Deterministic synthetic region/site assignment with two intentional clusters:
# - Coastal South: Hypertension / CKD hotspot
# - West Valley: Asthma / COPD respiratory hotspot
_REGION_BY_INDEX: dict[int, str] = {
    1: "North Metro", 2: "North Metro", 3: "North Metro", 4: "North Metro",
    5: "Midwest Hub", 6: "Midwest Hub", 7: "Midwest Hub", 8: "North Metro",
    9: "North Metro", 10: "Midwest Hub", 11: "Midwest Hub", 12: "North Metro",
    13: "West Valley", 14: "Midwest Hub", 15: "West Valley", 16: "North Metro",
    17: "Coastal South", 18: "Coastal South", 19: "Coastal South", 20: "Coastal South",
    21: "Midwest Hub", 22: "North Metro",
    # Heart Failure (P023–P027)
    23: "Coastal South", 24: "Coastal South", 25: "Midwest Hub", 26: "Coastal South", 27: "Midwest Hub",
    # Obesity / MASLD (P028–P032)
    28: "North Metro", 29: "North Metro", 30: "Midwest Hub", 31: "North Metro", 32: "West Valley",
    # Asthma / COPD (P033–P037) — deliberate respiratory cluster in West Valley
    33: "West Valley", 34: "West Valley", 35: "West Valley", 36: "West Valley", 37: "Midwest Hub",
    # Atrial Fibrillation / Dyslipidemia (P038–P042)
    38: "Coastal South", 39: "Coastal South", 40: "Midwest Hub", 41: "Coastal South", 42: "Midwest Hub",
}

# Deterministic 6-month trend distribution (0 = current month, 5 = 5 months ago)
# Concentrated in recent months (0–2) for Hypertension, Heart Failure, and Asthma/COPD to show rising trends.
_MONTH_OFFSET_BY_INDEX: dict[int, int] = {
    1: 5, 2: 5, 3: 4, 4: 4, 5: 4, 6: 3, 7: 3, 8: 2, 9: 2, 10: 1,
    11: 5, 12: 4, 13: 3, 14: 2, 15: 1, 16: 0,
    17: 4, 18: 2, 19: 1, 20: 0, 21: 0, 22: 3,
    # Heart Failure (rising)
    23: 2, 24: 1, 25: 1, 26: 0, 27: 0,
    # Obesity / MASLD (steady/modest rise)
    28: 4, 29: 2, 30: 1, 31: 0, 32: 3,
    # Asthma / COPD (rising)
    33: 1, 34: 1, 35: 0, 36: 0, 37: 2,
    # Atrial Fibrillation / Dyslipidemia (mixed/recent)
    38: 3, 39: 1, 40: 2, 41: 0, 42: 4,
}


def _enrich_metadata(idx_1based: int, data: dict) -> dict:
    out = dict(data)
    if not out.get("region"):
        out["region"] = _REGION_BY_INDEX.get(idx_1based, "Midwest Hub")
    if not out.get("recorded_month"):
        out["recorded_month"] = _month_offset(_MONTH_OFFSET_BY_INDEX.get(idx_1based, idx_1based % 6))
    return out


def import_patients(db: Session, *, stats: dict[str, int] | None = None) -> int:
    """Insert missing sample profiles and safely backfill newly added baseline labs and cohort metadata."""
    added = 0
    updated = 0
    for pid, data in patient_defs():
        idx_num = int(pid[1:]) if pid.startswith("P") and pid[1:].isdigit() else 0
        enriched = _enrich_metadata(idx_num, data)
        existing = db.get(models.PatientProfile, pid)
        if not existing:
            db.add(models.PatientProfile(id=pid, data=enriched))
            added += 1
            continue
        if existing.is_deleted:
            continue
        # Only merge missing baseline lab keys and absent cohort metadata; never overwrite user edits.
        cur_data = dict(existing.data or {})
        changed = False
        cur_labs = dict(cur_data.get("labs") or {})
        seed_labs = enriched.get("labs") or {}
        missing_keys = [k for k in seed_labs if k not in cur_labs]
        if missing_keys:
            for k in missing_keys:
                cur_labs[k] = seed_labs[k]
            cur_data["labs"] = cur_labs
            changed = True
        for meta_key in ("region", "recorded_month"):
            if not cur_data.get(meta_key) and enriched.get(meta_key):
                cur_data[meta_key] = enriched[meta_key]
                changed = True
        if changed:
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
