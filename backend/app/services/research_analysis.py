"""Local research views over filtered counts. No I/O, persistence or external models."""
from collections import Counter
from importlib.metadata import version
from itertools import combinations

COOCCURRENCE_VOCABULARY = 100
TOPIC_MAX_DOCUMENTS = 200
TOPIC_MAX_VOCABULARY = 1000
TOPIC_MAX_TOKENS = 5000


def cooccurrence(utterances):
    totals, frequency, pairs = Counter(), Counter(), Counter()
    for _, counts in utterances:
        totals.update(counts)
        frequency.update(counts.keys())
    vocabulary = sorted(totals, key=lambda term: (-totals[term], *term))[:COOCCURRENCE_VOCABULARY]
    allowed = set(vocabulary)
    for _, counts in utterances:
        pairs.update(combinations(sorted(counts.keys() & allowed), 2))
    return {"unit": "reviewed_utterance", "document_count": len(utterances),
            "eligible_vocabulary": len(totals), "selected_vocabulary": len(vocabulary),
            "vocabulary_limited": len(totals) > len(vocabulary), "vocabulary_limit": COOCCURRENCE_VOCABULARY,
            "selection": "count_desc_form_pos", "pairs": [
                {"left": {"term": left[0], "pos": left[1]}, "right": {"term": right[0], "pos": right[1]},
                 "count": count, "left_df": frequency[left], "right_df": frequency[right],
                 "jaccard": round(count / (frequency[left] + frequency[right] - count), 8)}
                for (left, right), count in sorted(pairs.items(), key=lambda row: (-row[1], *row[0]))]}


def topic_model(documents, requested):
    base = {"requested_topics": requested, "topics": [], "documents": [], "excluded_empty_document_ids": [],
            "method": {"name": "sklearn_LatentDirichletAllocation", "input": "raw_kiwi_counts", "random_state": 0,
                       "learning_method": "batch", "max_iter": 10, "max_doc_update_iter": 20,
                       "n_jobs": 1, "native_threads": 1, "top_words": 20}}
    if requested == 0:
        return {**base, "status": "disabled", "reason": "토픽 분석을 선택하지 않았습니다."}
    nonempty = [d for d in documents if d["counts"]]
    vocabulary = sorted({t for d in nonempty for t in d["counts"]})
    base.update(document_count=len(nonempty), vocabulary_size=len(vocabulary),
                excluded_empty_document_ids=[d["id"] for d in documents if not d["counts"]])
    if len(nonempty) < requested or len(vocabulary) < requested:
        return {**base, "status": "insufficient", "reason": "용어 있는 문서 수와 고유 용어 수가 선택한 토픽 수 이상이어야 합니다."}
    if (len(nonempty) > TOPIC_MAX_DOCUMENTS or len(vocabulary) > TOPIC_MAX_VOCABULARY
            or sum(d["counts"].total() for d in nonempty) > TOPIC_MAX_TOKENS):
        return {**base, "status": "limited", "reason": "토픽 한도는 용어 있는 200문서·1,000용어·5,000형태소입니다. 부분 학습은 하지 않습니다."}
    import numpy as np
    from scipy.sparse import csr_matrix
    from sklearn.decomposition import LatentDirichletAllocation
    from threadpoolctl import threadpool_limits

    index = {term: i for i, term in enumerate(vocabulary)}
    values, row_ids, col_ids = [], [], []
    for row, document in enumerate(nonempty):
        for term, count in document["counts"].items():
            row_ids.append(row); col_ids.append(index[term]); values.append(count)
    matrix = csr_matrix((values, (row_ids, col_ids)), shape=(len(nonempty), len(vocabulary)), dtype=np.float64)
    with threadpool_limits(limits=1):
        model = LatentDirichletAllocation(n_components=requested, random_state=0, learning_method="batch",
                                         max_iter=10, max_doc_update_iter=20, n_jobs=1, evaluate_every=-1)
        distribution = model.fit_transform(matrix)
    components = model.components_ / model.components_.sum(axis=1)[:, np.newaxis]
    topics = []
    for topic in range(requested):
        order = sorted(range(len(vocabulary)), key=lambda i: (-float(components[topic, i]), *vocabulary[i]))[:20]
        topics.append({"id": topic, "share": round(float(distribution[:, topic].mean()), 8),
                       "terms_limited": len(vocabulary) > 20,
                       "terms": [{"term": vocabulary[i][0], "pos": vocabulary[i][1],
                                  "weight": round(float(components[topic, i]), 8)} for i in order]})
    return {**base, "status": "ready", "reason": "", "library_version": version("scikit-learn"),
            "iterations": model.n_iter_, "topics": topics,
            "documents": [{"id": d["id"], "label": d["label"], "segment_ids": d["segment_ids"],
                           "weights": [round(float(w), 8) for w in weights]}
                          for d, weights in zip(nonempty, distribution)]}
