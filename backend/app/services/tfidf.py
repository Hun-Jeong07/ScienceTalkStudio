"""Sparse TF-IDF over already filtered Kiwi counts; no new tokenization or I/O."""
from collections import Counter
from math import fsum, log, sqrt


def group_documents(utterances, unit):
    documents = []
    if unit == "utterance":
        documents = [{"id": segment["id"], "label": f"검토 발화 {index + 1} · {segment['speaker']}",
                      "segment_ids": [segment["id"]], "counts": counts}
                     for index, (segment, counts) in enumerate(utterances)]
    else:
        groups = {}
        for segment, counts in utterances:
            group = groups.setdefault(segment["speaker"], {"counts": Counter(), "segment_ids": []})
            group["counts"].update(counts)
            group["segment_ids"].append(segment["id"])
        documents = [{"id": f"speaker:{index}", "label": name, **group}
                     for index, (name, group) in enumerate(sorted(groups.items()))]

    return documents


def analyze(utterances, unit):
    documents = group_documents(utterances, unit)
    n = len(documents)
    df, totals = Counter(), Counter()
    for document in documents:
        df.update(document["counts"].keys())
        totals.update(document["counts"])
    idf = {term: log((1 + n) / (1 + frequency)) + 1 for term, frequency in df.items()}
    sums = Counter()

    def rows(scores, counts):
        return [{"term": term[0], "pos": term[1], "count": counts[term],
                 "document_frequency": df[term], "idf": round(idf[term], 8), "score": round(score, 8)}
                for term, score in sorted(scores.items(), key=lambda item: (-item[1], *item[0]))]

    output = []
    for document in documents:
        counts = document["counts"]
        weighted = {term: count * idf[term] for term, count in counts.items()}
        norm = sqrt(fsum(value * value for value in weighted.values()))
        scores = {term: value / norm for term, value in weighted.items()} if norm else {}
        sums.update(scores)
        output.append({"id": document["id"], "label": document["label"],
                       "segment_ids": document["segment_ids"], "included_tokens": counts.total(),
                       "terms": rows(scores, counts)})
    means = {term: score / n for term, score in sums.items()} if n else {}
    return {"document_unit": unit, "document_count": n,
            "nonempty_document_count": sum(bool(d["counts"]) for d in documents),
            "vocabulary_size": len(df), "terms": rows(means, totals), "documents": output,
            "method": {"implementation": "sciencetalk_sparse_tfidf_v1", "tf": "raw_count",
                       "idf": "ln((1+N)/(1+df))+1", "norm": "l2",
                       "global_score": "mean_over_all_documents", "zero_term_documents": "included_in_N",
                       "round_decimals": 8}}
