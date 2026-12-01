export interface CatalogSource {
  title: string;
  url: string;
  version: string;
  usagePermission: string;
  rightsConfirmed: boolean;
}
export interface ScienceTerm {
  term: string;
  normalizedTerm: string;
  subjectArea: string;
  schoolLevel: string;
  grade: string;
  curriculumCode: string;
  relatedTerms: string[];
  source: string;
  version: string;
}
export interface CatalogMeta {
  revision: number;
  version_id: string | null;
  term_count: number;
  source: CatalogSource | null;
  operation?: string;
  created_at?: string;
  restored_from?: string | null;
  content_sha256?: string;
}
export interface ScienceCatalog extends CatalogMeta {
  terms: ScienceTerm[];
}
export interface CatalogFile {
  file_name: string;
  file_text: string;
  source: CatalogSource;
}
export interface CatalogPreviewResult {
  terms: ScienceTerm[];
  source: CatalogSource;
  preview_sha256: string;
  preview_token: string;
  expected_revision: number;
  term_count: number;
  added: number;
  removed: number;
  changed: number;
}
export interface CatalogImport extends CatalogFile {
  request_id: string;
  expected_revision: number;
  preview_sha256: string;
  preview_token: string;
}
export interface CatalogReceipt {
  revision: number;
  version_id: string;
  term_count: number;
  operation: string;
}
export interface CatalogMatchInput {
  query: string;
  offset: number;
  limit: number;
}
export interface ScienceMatches {
  project_id: string;
  job_id: string;
  run_id: string;
  catalog: CatalogMeta;
  query: string;
  matched_terms: {
    term: string;
    saved_occurrences: number;
    original_occurrences: number;
    matched_segments: number;
  }[];
  items: {
    segment_id: string;
    entry: ScienceTerm;
    saved_occurrences: number;
    original_occurrences: number;
    spans: { start: number; end: number }[];
    spans_limited: boolean;
    status: string;
    manually_added: boolean;
  }[];
  total: number;
  offset: number;
  limit: number;
  next_offset: number | null;
  source_sha256: string;
  result_sha256: string;
  structure_revision: number;
  segment_revisions: Record<string, number>;
  scope: string;
  method: string;
  complete_counts: boolean;
}
