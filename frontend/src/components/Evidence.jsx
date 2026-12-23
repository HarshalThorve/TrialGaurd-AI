import { Badge, DISCLAIMER, Notice, Table } from "./ui";
import { formatCriterionDisplay, summarizeReasonsPlain } from "../utils/plainEnglish";

export default function Evidence({ result: r }) {
  const count = (v) => r.evaluations.filter((e) => e.result === v).length;
  const plainReasons = summarizeReasonsPlain(r.reasons, r.evaluations);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{r.classification}</Badge>
        <span className="font-mono text-xs text-[#6D6962]">
          {r.patient_id} · {r.trial_id} · criteria v{r.criteria_version}
        </span>
      </div>
      <div className="flex flex-wrap gap-2">
        <Badge tone="PASS">{count("PASS")} passed</Badge>
        <Badge tone="FAIL">{count("FAIL")} failed</Badge>
        <Badge tone="UNKNOWN">{count("UNKNOWN")} unknown</Badge>
        <Badge>
          {r.evaluations.filter((e) => !e.verified).length} unverified
        </Badge>
      </div>
      <Notice>
        {r.stale &&
          "The patient or criteria changed after this run. Run matching again."}
      </Notice>
      <div className="rounded-lg border border-[#DBD8D0] bg-[#F0EEE9] p-3 text-[#1F1E1C]">
        <b>Why this classification</b>
        <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-[#1F1E1C]">
          {plainReasons.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      </div>
      <Table head={["Criterion", "Patient data", "Requirement", "Result"]}>
        {r.evaluations.map((e) => {
          const disp = formatCriterionDisplay(e);
          return (
            <tr key={e.criterion_id}>
              <td className="td">
                <b className="font-medium capitalize text-[#1F1E1C]">{disp.fieldLabel}</b>
                <div className="text-xs text-[#8A867E]">
                  {e.kind}
                  {e.group
                    ? ` · ${e.group_logic} group ${e.group} → ${e.group_result}`
                    : ""}
                </div>
              </td>
              <td className="td text-[#1F1E1C]">{e.patient_data}</td>
              <td className="td">
                <div className="font-medium text-[#1F1E1C]">{disp.requirement}</div>
                {disp.sourceQuote && disp.sourceQuote !== disp.requirement && (
                  <div className="mt-1 text-xs italic text-[#6D6962]">
                    Source: {disp.sourceQuote}
                  </div>
                )}
                {disp.explanation && (
                  <div className="mt-1 text-xs text-[#6D6962]">{disp.explanation}</div>
                )}
              </td>
              <td className="td">
                <Badge>{e.result}</Badge>
              </td>
            </tr>
          );
        })}
      </Table>
      <p className="text-xs text-[#8A867E]">{DISCLAIMER}</p>
    </div>
  );
}
