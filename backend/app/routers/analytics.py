"""Deterministic synthetic cohort population & public health trend analytics (no LLM calls)."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..engine.matching import hba1c_mmol_mol_to_pct, norm_unit

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

_SYNTHETIC_LABEL = "Synthetic Cohort Analytics — fictional profiles only (no real PHI)"
_NON_DISEASE_TERMS = frozenset({"pregnancy", "pregnant", "appendectomy"})

_CANONICAL_DISPLAY: dict[str, str] = {
    "type 2 diabetes": "Type 2 Diabetes",
    "type 2 diabetes mellitus": "Type 2 Diabetes",
    "t2d": "Type 2 Diabetes",
    "t2dm": "Type 2 Diabetes",
    "type 1 diabetes": "Type 1 Diabetes",
    "t1d": "Type 1 Diabetes",
    "diabetes": "Diabetes (unspecified)",
    "hypertension": "Hypertension",
    "htn": "Hypertension",
    "chronic kidney disease": "Chronic Kidney Disease",
    "ckd": "Chronic Kidney Disease",
    "heart failure": "Heart Failure",
    "hfref": "Heart Failure",
    "hfpef": "Heart Failure",
    "chf": "Heart Failure",
    "obesity": "Obesity",
    "masld": "MASLD",
    "nafld": "MASLD",
    "mash": "MASLD",
    "nash": "MASLD",
    "asthma": "Asthma",
    "copd": "COPD",
    "chronic obstructive pulmonary disease": "COPD",
    "atrial fibrillation": "Atrial Fibrillation",
    "afib": "Atrial Fibrillation",
    "dyslipidemia": "Dyslipidemia",
    "hyperlipidemia": "Dyslipidemia",
}

_MONTH_NAMES = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_OUTLIER_RULES = (
    ("hba1c", "HbA1c", "≥ 9.0%", "%", "high", lambda v: v >= 9.0),
    ("systolic_bp", "Systolic BP", "≥ 150 mmHg", "mmHg", "high", lambda v: v >= 150.0),
    ("diastolic_bp", "Diastolic BP", "≥ 95 mmHg", "mmHg", "warning", lambda v: v >= 95.0),
    ("egfr", "eGFR", "< 45 mL/min/1.73m²", "mL/min/1.73m²", "high", lambda v: v < 45.0),
    ("bmi", "BMI", "≥ 35 kg/m²", "kg/m²", "warning", lambda v: v >= 35.0),
    ("lvef", "LVEF", "< 40%", "%", "high", lambda v: v < 40.0),
)


def _canonical_condition(raw: str | None) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    low = text.lower()
    if low in _NON_DISEASE_TERMS:
        return None
    return _CANONICAL_DISPLAY.get(low, text)


def _patient_conditions(data: dict) -> set[str]:
    found: set[str] = set()
    dx = _canonical_condition(data.get("diagnosis"))
    if dx:
        found.add(dx)
    for item in data.get("conditions") or []:
        c = _canonical_condition(item)
        if c:
            found.add(c)
    return found


def _last_n_months(n: int = 6, today: date | None = None) -> list[str]:
    ref = today or date.today()
    months: list[str] = []
    for back in range(n - 1, -1, -1):
        y, m = ref.year, ref.month - back
        while m <= 0:
            m += 12
            y -= 1
        months.append(f"{y:04d}-{m:02d}")
    return months


def _month_label(ym: str) -> str:
    parts = ym.split("-")
    if len(parts) == 2 and parts[1].isdigit():
        m = int(parts[1])
        if 1 <= m <= 12:
            return _MONTH_NAMES[m]
    return ym


def _extract_canonical_lab(field: str, labs: dict) -> float | None:
    entry = labs.get(field)
    if not isinstance(entry, dict):
        return None
    raw_val = entry.get("value")
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)) or not math.isfinite(raw_val):
        return None
    val = float(raw_val)
    unit = norm_unit(entry.get("unit"))
    if field == "hba1c":
        if unit in ("%", ""):
            return val
        if unit == "mmol/mol":
            return hba1c_mmol_mol_to_pct(val)
        return None  # Ignore unrecognised unit (e.g. P006 "units")
    return val


def compute_population_analytics(rows: list[models.PatientProfile], today: date | None = None) -> dict:
    """Pure single-pass deterministic aggregation over active synthetic PatientProfile rows."""
    months = _last_n_months(6, today=today)
    month_index = {m: i for i, m in enumerate(months)}

    total_patients = len(rows)
    multi_morbidity_count = 0
    cond_counts: Counter[str] = Counter()
    region_totals: Counter[str] = Counter()
    region_cond_counts: dict[str, Counter[str]] = defaultdict(Counter)
    monthly_cond_counts: dict[str, list[int]] = defaultdict(lambda: [0] * len(months))
    lab_values: dict[str, list[float]] = {rule[0]: [] for rule in _OUTLIER_RULES}
    lab_outliers: dict[str, list[str]] = {rule[0]: [] for rule in _OUTLIER_RULES}

    for row in rows:
        data = row.data if isinstance(row.data, dict) else {}
        conds = _patient_conditions(data)
        if len(conds) >= 2:
            multi_morbidity_count += 1
        region = str(data.get("region") or "Unassigned").strip() or "Unassigned"
        region_totals[region] += 1
        rec_month = str(data.get("recorded_month") or "").strip()
        m_idx = month_index.get(rec_month)

        for cond in conds:
            cond_counts[cond] += 1
            region_cond_counts[region][cond] += 1
            if m_idx is not None:
                monthly_cond_counts[cond][m_idx] += 1

        labs = data.get("labs") if isinstance(data.get("labs"), dict) else {}
        for key, _label, _thr, _unit, _sev, pred in _OUTLIER_RULES:
            val = _extract_canonical_lab(key, labs)
            if val is not None:
                lab_values[key].append(val)
                if pred(val):
                    lab_outliers[key].append(row.id)

    sorted_conds = sorted(cond_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    condition_prevalence = [
        {
            "condition": cond,
            "count": count,
            "percentage": round((count * 100.0) / total_patients, 1) if total_patients else 0.0,
        }
        for cond, count in sorted_conds
    ]

    top_conditions = [item["condition"] for item in condition_prevalence[:6]]
    series = []
    for cond in top_conditions:
        counts = monthly_cond_counts[cond]
        earlier_half = sum(counts[:3])
        recent_half = sum(counts[3:])
        delta = recent_half - earlier_half
        series.append({
            "condition": cond,
            "counts": counts,
            "total": sum(counts),
            "earlier_half": earlier_half,
            "recent_half": recent_half,
            "delta": delta,
            "rising": delta > 0 and recent_half >= 2,
        })
    rising_conditions = sorted(
        [s for s in series if s["rising"]],
        key=lambda s: (-s["delta"], -s["recent_half"], s["condition"]),
    )

    regions_sorted = sorted(region_totals.items(), key=lambda kv: (-kv[1], kv[0]))
    matrix = []
    anomaly_count = 0
    for region, r_total in regions_sorted:
        cells = []
        for cond in top_conditions:
            c_count = region_cond_counts[region][cond]
            rate = (c_count / r_total) if r_total else 0.0
            cohort_rate = (cond_counts[cond] / total_patients) if total_patients else 0.0
            ratio = (rate / cohort_rate) if cohort_rate > 0 else 0.0
            anomaly_flag = bool(c_count >= 3 and cohort_rate > 0 and ratio >= 1.5)
            if anomaly_flag:
                anomaly_count += 1
            cells.append({
                "condition": cond,
                "count": c_count,
                "rate": round(rate * 100.0, 1),
                "cohort_rate": round(cohort_rate * 100.0, 1),
                "ratio": round(ratio, 2),
                "anomaly_flag": anomaly_flag,
            })
        matrix.append({
            "region": region,
            "patient_count": r_total,
            "cells": cells,
        })

    biomarker_outliers = []
    for key, label, threshold_label, unit, severity, _pred in _OUTLIER_RULES:
        vals = lab_values[key]
        avg = round(sum(vals) / len(vals), 1) if vals else None
        pids = sorted(lab_outliers[key])
        biomarker_outliers.append({
            "key": key,
            "label": label,
            "threshold_label": threshold_label,
            "unit": unit,
            "severity": severity,
            "tested_count": len(vals),
            "cohort_average": avg,
            "outlier_count": len(pids),
            "patient_ids": pids,
        })

    return {
        "synthetic_label": _SYNTHETIC_LABEL,
        "total_patients": total_patients,
        "multi_morbidity_count": multi_morbidity_count,
        "multi_morbidity_pct": round((multi_morbidity_count * 100.0) / total_patients, 1) if total_patients else 0.0,
        "condition_prevalence": condition_prevalence,
        "monthly_trends": {
            "months": months,
            "month_labels": [_month_label(m) for m in months],
            "series": series,
            "rising_conditions": rising_conditions,
        },
        "regional_patterns": {
            "regions": [{"region": r, "patient_count": n} for r, n in regions_sorted],
            "conditions": top_conditions,
            "matrix": matrix,
            "anomaly_count": anomaly_count,
        },
        "biomarker_outliers": biomarker_outliers,
    }


@router.get("/population")
def population_analytics(db: Session = Depends(get_db)):
    rows = db.query(models.PatientProfile).filter_by(is_deleted=False).order_by(models.PatientProfile.id).all()
    return compute_population_analytics(rows)
