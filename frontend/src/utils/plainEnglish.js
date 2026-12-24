// Display-only plain-English formatting for stored and newly evaluated criteria/reasons.
// Never mutates stored backend data or DB keys.

const UNVERIFIED_RE = /criterion has not been verified|awaiting coordinator verification/i;

function cleanSourceQuote(raw) {
  return String(raw || "")
    .replace(/\\>=/g, "≥")
    .replace(/\\<=/g, "≤")
    .replace(/\\>/g, ">")
    .replace(/\\</g, "<")
    .replace(/\\\[/g, "[")
    .replace(/\\\]/g, "]")
    .replace(/^\s*[*•\-]\s*/, "")
    .trim();
}

function cleanReasonNote(note) {
  const raw = String(note || "").trim();
  if (!raw) return "";
  if (UNVERIFIED_RE.test(raw)) return "Awaiting coordinator verification.";
  if (/unsupported field\s*['"]other['"]/i.test(raw) || /unsupported criterion/i.test(raw)) {
    return "Manual coordinator check needed against medical records.";
  }
  const opMatch = raw.match(/operator\s+([A-Z_]+)\s+is not supported for\s+['"]?([a-z_ ]+)['"]?\.?/i);
  if (opMatch) {
    const [, op, field] = opMatch;
    const opUpper = op.toUpperCase();
    const fieldLower = field.trim().toLowerCase();
    if (fieldLower === "diagnosis" && ["GREATER_THAN", "GREATER_OR_EQUAL", "LESS_THAN", "LESS_OR_EQUAL", "BETWEEN"].includes(opUpper)) {
      return "Diagnosis duration not recorded — confirm duration in source records.";
    }
    if (opUpper === "WITHIN" || opUpper === "NOT_WITHIN") {
      return "Manual coordinator check needed — confirm event timing in source records.";
    }
    return "Manual coordinator check needed against medical records.";
  }
  if (/time windows are not supported/i.test(raw)) {
    return "Manual coordinator check needed — confirm measurement timing in source records.";
  }
  return raw;
}

const FIELD_LABELS = {
  bmi: "BMI",
  lvef: "LVEF",
  egfr: "eGFR",
  hba1c: "HbA1c",
  systolic_bp: "Systolic BP",
  diastolic_bp: "Diastolic BP",
  nt_probnp: "NT-proBNP",
  nyha_class: "NYHA class",
  ldl: "LDL",
  alt: "ALT",
  ast: "AST",
  triglycerides: "Triglycerides",
  fasting_glucose: "Fasting glucose",
  creatinine: "Creatinine",
  hemoglobin: "Hemoglobin",
  heart_rate: "Heart rate",
  fev1_pct: "FEV1 (% predicted)",
  eosinophils: "Eosinophils",
  smoking_pack_years: "Smoking pack-years",
};

function formatFieldLabel(field) {
  const raw = String(field || "").trim();
  const key = raw.toLowerCase().replace(/\s+/g, "_");
  if (!raw || key === "other") return "Manual check";
  if (FIELD_LABELS[key]) return FIELD_LABELS[key];
  const spaced = raw.replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function prettifyRequirementCasing(req, field) {
  const rawField = String(field || "").trim();
  const key = rawField.toLowerCase().replace(/\s+/g, "_");
  const label = FIELD_LABELS[key];
  if (!label || !req) return req;
  const escaped = rawField.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return req.replace(new RegExp(`\\b${escaped}\\b`, "i"), label);
}

export function formatCriterionDisplay(ev) {
  const rawReq = String(ev?.requirement || "").trim();
  const rawNote = String(ev?.note || "").trim();
  const isOther = String(ev?.field || "").trim().toLowerCase() === "other";
  const isOtherPlaceholderReq =
    /^\s*(?:exclude if\s+)?other\s+(?:is|is not|one of|none of|[<>≥≤])/i.test(rawReq) ||
    /manual assessment required/i.test(rawReq);
  const isOtherLeak =
    isOther ||
    isOtherPlaceholderReq ||
    /unsupported field\s*['"]other['"]/i.test(rawNote);

  const fieldLabel = formatFieldLabel(ev?.field);
  const cleanedNote = cleanReasonNote(rawNote);
  const snippet = cleanSourceQuote(ev?.source_text);

  const requirement = isOtherLeak
    ? snippet || "Manual clinical check"
    : prettifyRequirementCasing(rawReq, ev?.field) || "Criterion check";

  const isResolved = ev?.result === "PASS" || ev?.result === "FAIL";
  const note = isResolved
    ? (/manual coordinator check/i.test(cleanedNote) ? "" : cleanedNote)
    : isOtherLeak && (!cleanedNote || cleanedNote === rawNote)
      ? "Manual coordinator check needed against medical records."
      : cleanedNote;

  let explanation = String(ev?.explanation || "").trim();
  if (explanation) {
    const verbPrefix =
      ev?.result === "PASS"
        ? "Satisfied"
        : ev?.result === "FAIL"
          ? ev?.kind === "exclusion"
            ? "Exclusion applies"
            : "Not satisfied"
          : "Needs review";
    const pd = ev?.patient_data || "Not recorded";
    if (
      isOtherLeak ||
      UNVERIFIED_RE.test(explanation) ||
      /is not supported for/i.test(explanation) ||
      /Unsupported field/i.test(explanation) ||
      /Unsupported criterion/i.test(explanation) ||
      (isResolved && /manual coordinator check/i.test(explanation))
    ) {
      explanation = `${verbPrefix}: ${requirement} (patient: ${pd}).${note ? ` ${note}` : ""}`;
    }
  }

  return { fieldLabel, requirement, note, explanation, sourceQuote: snippet };
}

export function summarizeReasonsPlain(reasons, evaluations) {
  const list = Array.isArray(reasons) ? reasons : [];
  let unverifiedCount = 0;
  const cleaned = [];
  const seen = new Set();

  // Optional lookup to prefer readable source quotes for `other:` reasons
  const otherQueue = (evaluations || [])
    .filter(
      (e) =>
        e &&
        e.result === "UNKNOWN" &&
        !UNVERIFIED_RE.test(e.note || "") &&
        String(e.field || "").toLowerCase() === "other",
    )
    .map((e) => cleanSourceQuote(e.source_text))
    .filter(Boolean);
  let otherIdx = 0;

  for (const raw of list) {
    const text = String(raw || "").trim();
    if (!text) continue;
    if (UNVERIFIED_RE.test(text)) {
      unverifiedCount += 1;
      continue;
    }

    let out = text;
    const prefixMatch = text.match(/^([a-z_ ]+):\s*(.+)$/i);
    if (prefixMatch) {
      const [, rawField, rawBody] = prefixMatch;
      const cleanBody = cleanReasonNote(rawBody);
      if (rawField.trim().toLowerCase() === "other") {
        const quote = otherQueue[otherIdx];
        if (quote) otherIdx += 1;
        out = quote
          ? `${quote} — Manual coordinator check needed against medical records.`
          : cleanBody || "Manual coordinator check needed against medical records.";
      } else {
        out = `${formatFieldLabel(rawField)}: ${cleanBody}`;
      }
    } else {
      out = cleanReasonNote(text);
    }

    const key = out.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      cleaned.push(out);
    }
  }

  if (unverifiedCount > 0) {
    cleaned.push(
      `${unverifiedCount} unverified draft rule${unverifiedCount === 1 ? "" : "s"} awaiting coordinator review.`,
    );
  }
  return cleaned;
}

export function primaryReasonPlain(reasons, evaluations) {
  const list = summarizeReasonsPlain(reasons, evaluations);
  if (!list.length) return "—";
  return list[0];
}
