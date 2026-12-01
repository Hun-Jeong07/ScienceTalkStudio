"""Verbatim boundary evidence only; no linguistic correction or automatic removal."""
import hashlib
import json

VERSION = 2
MAX_CANDIDATES = 1000
MAX_TEXT = 5000
MAX_COMPARISONS = 10000
CHARACTER_BUDGET = 2_000_000


def suffix_prefix(left, right):
    # Linear prefix-function scan; an object separator cannot occur in text.
    sequence = [*right, object(), *left[-len(right):]]
    pi = [0] * len(sequence)
    for i in range(1, len(sequence)):
        j = pi[i-1]
        while j and sequence[i] != sequence[j]: j = pi[j-1]
        if sequence[i] == sequence[j]: j += 1
        pi[i] = j
    return pi[-1] if sequence else 0


def detect(chunks, with_meta=False):
    candidates = []; comparisons = 0; characters = 0; limited = set()
    def finish():
        report = {'items': candidates, 'comparisons': comparisons, 'characters_scanned': characters,
                  'comparison_limit': MAX_COMPARISONS, 'character_budget': CHARACTER_BUDGET,
                  'limited': bool(limited), 'limited_reasons': sorted(limited)}
        return report if with_meta else candidates
    for previous, current in zip(chunks, chunks[1:]):
        lower, upper = current['piece']['start_ms'], previous['piece']['end_ms']
        if lower >= upper: continue
        def boundary(chunk):
            return [s for s in chunk['segments'] if type(s.get('start_ms')) is int and type(s.get('end_ms')) is int
                    and s['start_ms'] < upper and s['end_ms'] > lower]
        left_parts, right_parts = boundary(previous), boundary(current)
        if len(left_parts)>20 or len(right_parts)>20: limited.add('boundary_segments')
        for left in left_parts[-20:]:
            for right in right_parts[:20]:
                a, b = left['text'], right['text']
                if max(len(a), len(b)) > MAX_TEXT:
                    limited.add('segment_characters'); continue
                if not a.strip() or not b.strip(): continue
                if comparisons>=MAX_COMPARISONS or characters+len(a)+len(b)>CHARACTER_BUDGET:
                    limited.add('scan_budget'); return finish()
                comparisons += 1; characters += len(a)+len(b)
                # Keep whitespace, punctuation, units, negation and numbers verbatim.
                width = suffix_prefix(a, b)
                exact = a == b
                if not width or (not exact and (sum(not c.isspace() for c in b[:width]) < 2 or not any(c.isalnum() for c in b[:width]))): continue
                item = {'algorithm_version': VERSION, 'left_segment_id': left['id'], 'right_segment_id': right['id'],
                        'left_span': [len(a)-width, len(a)], 'right_span': [0, width], 'matched_text': b[:width],
                        'start_ms': lower, 'end_ms': upper,
                        'reason': 'exact_text_at_overlap' if exact else 'verbatim_suffix_prefix', 'automatically_removed': False}
                item['candidate_id'] = hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
                candidates.append(item)
                if len(candidates) >= MAX_CANDIDATES:
                    limited.add('candidates'); return finish()
    return finish()


def from_envelope(envelope, with_meta=False):
    raw = envelope.get('raw') or {}
    chunks = raw.get('chunks') if isinstance(raw, dict) else None
    if not isinstance(chunks, list) or len(chunks) > 300:
        result=detect([], with_meta)
        if with_meta: result.update(limited=True, limited_reasons=['source_has_no_supported_chunks'])
        return result
    groups = {}
    for segment in envelope['transcript']['segments']:
        chunk = segment['id'].split(':', 1)[0]
        groups.setdefault(chunk, []).append(segment)
    return detect([{'piece': chunk['piece'], 'segments': groups.get(f"c{chunk['piece']['index']}", [])}
                   for chunk in chunks], with_meta)
