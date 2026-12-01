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

export function tfidfCSV(result: TermStatistics) {
  const analysis = result.tfidf;
  const rows = [
    [
      "범위",
      "문서 ID",
      "문서",
      "문서 단위",
      "전체 문서 수 N",
      "빈 문서 수",
      "용어",
      "품사",
      "횟수",
      "출현 문서 수 df",
      "IDF",
      "TF-IDF 점수",
      "TF",
      "IDF 수식",
      "정규화",
      "전체 점수 기준",
    ]
      .map(cell)
      .join(","),
  ];
  for (const group of [
    { scope: "전체 평균", id: "", label: "전체 평균", terms: analysis.terms },
    ...analysis.documents.map((d) => ({ ...d, scope: "문서" })),
  ])
    for (const term of group.terms.length ? group.terms : [null])
      rows.push(
        [
          group.scope,
          group.id,
          group.label,
          analysis.document_unit,
          analysis.document_count,
          analysis.document_count - analysis.nonempty_document_count,
          term?.term ?? "",
          term?.pos ?? "",
          term?.count ?? 0,
          term?.document_frequency ?? "",
          term?.idf ?? "",
          term?.score ?? "",
          analysis.method.tf,
          analysis.method.idf,
          analysis.method.norm,
          analysis.method.global_score,
        ]
          .map(cell)
          .join(","),
      );
  return `\uFEFF${rows.join("\r\n")}\r\n`;
}
