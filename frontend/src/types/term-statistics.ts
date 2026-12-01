export interface TermOptions {
  profile: "nouns" | "content";
  include_numbers: boolean;
  stopwords: string[];
}
export interface TermFrequency {
  term: string;
  pos: string;
  count: number;
  segment_count: number;
  per_1000: number;
}
export interface TermStatistics {
  project_id: string;
  job_id: string;
  run_id: string;
  source_sha256: string;
  result_sha256: string;
  structure_revision: number;
  segment_revisions: Record<string, number>;
  reviewed_segment_ids: string[];
  scope: "server_saved_reviewed_active";
  complete: boolean;
  options: TermOptions;
  engine: {
    name: string;
    version: string;
    model_version: string;
    model_type: string;
    used: boolean;
    typos: null;
    normalize_coda: boolean;
    integrate_allomorph: boolean;
    lowercase: boolean;
    unit: string;
    rate_denominator: string;
  };
  included_pos: string[];
  included_tokens: number;
  emitted_tokens: number;
  unique_terms: number;
  counts: {
    active: number;
    analyzed: number;
    needs_review: number;
    unresolved: number;
    empty_reviewed: number;
  };
  terms: TermFrequency[];
  speakers: {
    speaker: string;
    segment_count: number;
    included_tokens: number;
    terms: TermFrequency[];
  }[];
}
