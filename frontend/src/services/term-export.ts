import type { TermStatistics } from "../types/term-statistics";

// Spreadsheet formula protection applies to exports, never to saved text or counts.
const cell = (value: string | number) => {
  let text = String(value);
  if (typeof value === "string" && /^[\s]*[=+@-]/.test(text)) text = `'${text}`;
  return `"${text.replaceAll('"', '""')}"`;
};
export function termCSV(result: TermStatistics) {
  const header = [
    "범위",
    "화자",
    "용어",
    "품사",
    "횟수",
    "포함 발화 수",
    "1000형태소당",
    "분모 형태소 수",
  ];
  const rows = [header.map(cell).join(",")];
  for (const group of [
    {
      scope: "전체",
      speaker: "",
      included_tokens: result.included_tokens,
      terms: result.terms,
    },
    ...result.speakers.map((s) => ({ ...s, scope: "화자" })),
  ]) {
    for (const term of group.terms)
      rows.push(
        [
          group.scope,
          group.speaker,
          term.term,
          term.pos,
          term.count,
          term.segment_count,
          term.per_1000,
          group.included_tokens,
        ]
          .map(cell)
          .join(","),
      );
  }
  return `\uFEFF${rows.join("\r\n")}\r\n`;
}
