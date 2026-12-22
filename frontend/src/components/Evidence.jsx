import { Badge, DISCLAIMER, Notice, Table } from "./ui";

export default function Evidence({ result: r }) {
  const count = (v) => r.evaluations.filter((e) => e.result === v).length;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{r.classification}</Badge>
        <span className="text-slate-500">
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
      <div className="rounded-lg bg-slate-50 p-3">
        <b>Why this classification</b>
        <ul className="list-disc pl-5">
          {r.reasons.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      </div>
      <Table head={["Criterion", "Patient data", "Requirement", "Result"]}>
        {r.evaluations.map((e) => (
          <tr key={e.criterion_id}>
            <td className="td">
              <b className="font-medium">{e.field}</b>
              <div className="text-xs text-slate-400">
                {e.kind}
                {e.group
                  ? ` · ${e.group_logic} group ${e.group} → ${e.group_result}`
                  : ""}
              </div>
            </td>
            <td className="td">{e.patient_data}</td>
            <td className="td">
              {e.requirement}
              <div className="mt-1 text-xs italic text-slate-500">
                Source: {e.source_text}
              </div>
              <div className="mt-1 text-xs text-slate-500">{e.explanation}</div>
            </td>
            <td className="td">
              <Badge>{e.result}</Badge>
            </td>
          </tr>
        ))}
      </Table>
      <p className="text-xs text-slate-500">{DISCLAIMER}</p>
    </div>
  );
}
