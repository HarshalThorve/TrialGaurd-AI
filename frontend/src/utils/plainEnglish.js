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

function formatFieldLabel(field) {
  const raw = String(field || "").trim();
  if (!raw || raw.toLowerCase() === "other") return "Manual check";
  return raw.replace(/_/g, " ");
}

export function formatCriterionDisplay(ev) {
  const rawReq = String(ev?.requirement || "").trim();
  const rawNote = String(ev?.note || "").trim();
  const isOther = String(ev?.field || "").trim().toLowerCase() === "other";
  const isOtherLeak =
    isOther ||
    /\bother\b/i.test(rawReq) ||
    /manual assessment required/i.test(rawReq) ||
    /unsupported field\s*['"]other['"]/i.test(rawNote);

  const fieldLabel = formatFieldLabel(ev?.field);
  const cleanedNote = cleanReasonNote(rawNote);
  const snippet = cleanSourceQuote(ev?.source_text);

  const requirement = isOtherLeak
    ? snippet || "Manual clinical check"
    : rawReq || "Criterion check";

  const note =
    isOtherLeak && (!cleanedNote || cleanedNote === rawNote)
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
      /Unsupported criterion/i.test(explanation)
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
