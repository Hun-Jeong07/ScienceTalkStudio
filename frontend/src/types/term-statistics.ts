export interface TermOptions {
  profile: "nouns" | "content";
  tfidf_unit?: "utterance" | "speaker";
  topic_count?: 0 | 2 | 3 | 4 | 5 | 6;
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
export interface TfidfTerm {
  term: string;
  pos: string;
  count: number;
  document_frequency: number;
  idf: number;
  score: number;
}
export interface TfidfAnalysis {
  document_unit: "utterance" | "speaker";
  document_count: number;
  nonempty_document_count: number;
  vocabulary_size: number;
  terms: TfidfTerm[];
  documents: {
    id: string;
    label: string;
    segment_ids: string[];
    included_tokens: number;
    terms: TfidfTerm[];
  }[];
  method: {
    implementation: string;
    tf: string;
    idf: string;
    norm: string;
    global_score: string;
    zero_term_documents: string;
    round_decimals: number;
  };
}
export interface TermStatistics {
  evidence: {
    segment_id: string;
    unlocated?: { term: string; pos: string; count: number }[];
    spans: { term: string; pos: string; start: number; end: number }[];
  }[];
  similarity: { basis: string; documents: TfidfAnalysis["documents"] };
  cooccurrence: {
    unit: string;
    document_count: number;
    eligible_vocabulary: number;
    selected_vocabulary: number;
    vocabulary_limited: boolean;
    vocabulary_limit: number;
    selection: string;
    pairs: {
      left: { term: string; pos: string };
      right: { term: string; pos: string };
      count: number;
      left_df: number;
      right_df: number;
      jaccard: number;
    }[];
  };
  topic_model: {
    status: "disabled" | "insufficient" | "limited" | "ready";
    reason: string;
    requested_topics: number;
    document_count?: number;
    vocabulary_size?: number;
    library_version?: string;
    iterations?: number;
    excluded_empty_document_ids: string[];
    method: {
      name: string;
      input: string;
      random_state: number;
      learning_method: string;
      max_iter: number;
      max_doc_update_iter: number;
      n_jobs: number;
      native_threads: number;
      top_words: number;
    };
    topics: {
      id: number;
      share: number;
      terms_limited: boolean;
      terms: { term: string; pos: string; weight: number }[];
    }[];
    documents: {
      id: string;
      label: string;
      segment_ids: string[];
      weights: number[];
    }[];
  };
  tfidf: TfidfAnalysis;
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
