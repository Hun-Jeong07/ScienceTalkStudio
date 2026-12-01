import type { TermStatistics } from "../types/term-statistics";

const key = (term: { term: string; pos: string }) =>
  JSON.stringify([term.term, term.pos]);
export function similarUtterances(
  documents: TermStatistics["similarity"]["documents"],
  seedId: string,
) {
  const seed = documents.find((d) => d.id === seedId);
  if (!seed?.terms.length) return [];
  const weights = new Map(seed.terms.map((t) => [key(t), t.score]));
  const seedNorm = Math.sqrt(seed.terms.reduce((n, t) => n + t.score ** 2, 0));
  return documents
    .filter((d) => d.id !== seedId && d.terms.length)
    .map((d) => {
      const dot = d.terms.reduce(
        (n, t) => n + (weights.get(key(t)) || 0) * t.score,
        0,
      );
      const norm = Math.sqrt(d.terms.reduce((n, t) => n + t.score ** 2, 0));
      return {
        id: d.id,
        score: Math.min(1, Math.max(0, dot / (seedNorm * norm))),
      };
    })
    .filter((d) => d.score > 1e-12)
    .sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
}
export { key as researchTermKey };
