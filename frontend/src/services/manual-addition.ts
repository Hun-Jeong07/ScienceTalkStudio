export interface ManualAddition {
  request_id: string;
  structure_revision: number;
  segment_revisions: Record<string, number>;
  text: string;
  speaker: string;
  start_ms: number;
  end_ms: number;
}
export const manualAdditionKey = (scope: string) =>
  `sciencetalk-v1-add-${scope}`;
