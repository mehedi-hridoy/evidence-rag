import json, pathlib, sys
root = pathlib.Path("/home/hridoy/Downloads/evidence-rag/corpus/fastapi")
p = pathlib.Path(sys.argv[1])
bad = multi = once = n = 0
ids = set()
qs = set()
for line in p.read_text().splitlines():
    r = json.loads(line)
    n += 1
    assert r["id"] not in ids and r["question"] not in qs
    ids.add(r["id"])
    qs.add(r["question"])
    assert r["type"] in ("direct", "multi_passage", "condition") and r["answerable"] is True and r["paraphrased"] is False
    assert r["drafted_by"] == "agent" and r["edited"] is False
    if r["type"] == "multi_passage":
        assert len(r["evidence"]) >= 2
    for e in r["evidence"]:
        k = (root / e["doc"]).read_text().count(e["text"])
        if k == 0:
            bad += 1
        elif k > 1:
            multi += 1
        else:
            once += 1
print(f"records={n} quotes_unique={once} quotes_ambiguous={multi} quotes_missing={bad}")
