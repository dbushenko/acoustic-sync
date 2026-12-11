"""Diagnose stage-2 pair loss on E-2: where do the 50pp go?

Replicates OracleTranscriber timing exactly (30s segments, full transcript per
segment, shift+offset), then runs stage2_document under different parameter
regimes and reports which expected base<->variant source pairs are found.
"""
import json, sys, collections
sys.path.insert(0, "/home/dim/Work/acoustic/acoustic-sync/src")
from pathlib import Path
from acoustic_sync.textmatch.artifact import SourceTranscript, stage2_parameters, stage2_document
from acoustic_sync.textmatch.pairs import DEFAULT_NGRAM_SIZE

GT = Path("/home/dim/Work/acoustic/acoustic-sync/results/t11/e2/ground_truth.json")
gt = json.loads(GT.read_text())

# --- replicate OracleTranscriber timing ---
offsets = {}
for rec in gt["expected_offsets"]:
    offsets[rec["b_id"]] = float(rec["offset_seconds"])
    offsets.setdefault(rec["a_id"], 0.0)
for s in gt["sources"]:
    offsets.setdefault(s["id"], 0.0)
shift = max(0.0, -min(offsets.values()))

def segments_for(source):
    duration = source["duration_seconds"]
    text = source.get("transcript", "")
    count = max(1, int(-(-duration // 30.0)))  # ceil
    piece = duration / count
    base = shift + offsets.get(source["id"], 0.0)
    return tuple({"start_s": base + i * piece, "end_s": base + (i + 1) * piece, "text": text}
                 for i in range(count))

sources = tuple(SourceTranscript(s["id"], "ru", segments_for(s)) for s in gt["sources"])

group_of = {s["id"]: s["group"] for s in gt["sources"]}
expected = {(rec["a_id"], rec["b_id"]) for rec in gt["expected_offsets"]}
expected_froz = {frozenset(e) for e in expected}

print(f"sources={len(sources)} expected source-pairs={len(expected_froz)}")
print(f"groups: {len(set(group_of.values()))}; sizes: "
      f"{collections.Counter(collections.Counter(group_of.values()).values())}")

def run(tag, min_sim, cap, limit):
    params = stage2_parameters(min_sim, cap, 10.0, 2.0, DEFAULT_NGRAM_SIZE, limit, [])
    doc = stage2_document(sources, params)
    pairs = doc["pairs"]
    found = {frozenset((p["a_id"], p["b_id"])) for p in pairs}
    hits = sum(1 for e in expected_froz if e in found)
    sims = [p.get("similarity") for p in pairs]
    grp_found = collections.Counter()
    grp_total = collections.Counter()
    for e in expected_froz:
        g = group_of.get(next(iter(e)), "?")
        grp_total[g] += 1
        if e in found:
            grp_found[g] += 1
    lost = sorted(g for g in grp_total if grp_found[g] < grp_total[g])
    print(f"{tag}: pairs={len(pairs)} src-pairs={len(found)} "
          f"expected-hit={hits}/{len(expected_froz)} "
          f"min_sim={min_sim} cap={cap} limit={limit}")
    print(f"   sim range: {min(sims) if sims else '-'}..{max(sims) if sims else '-'}; "
          f"groups with losses: {[(g, grp_found[g], grp_total[g]) for g in lost]}")
    return doc

run("A default pipeline (0.8, 5, 20)", 0.8, 5, 20)
run("B user's new default (0.9, 5, 20)", 0.9, 5, 20)
run("C unlimited cap (0.8, 10000, 20)", 0.8, 10000, 20)
run("D unlimited limit (0.8, 5, 10**7)", 0.8, 5, 10**7)
run("E both unlimited (0.8, 10000, 10**7)", 0.8, 10000, 10**7)
run("F both unlimited + 0.9 (0.9, 10000, 10**7)", 0.9, 10000, 10**7)

# --- index-level evidence: posting list truncation ---
from acoustic_sync.textmatch.index import NgramIndex
from acoustic_sync.textmatch.normalize import normalize
idx = NgramIndex()
entry_count = 0
for src in sources:
    text = normalize(src.segments[0]["text"], src.language).text
    idx.add(src.media_id, (src.media_id, 0), text)
    entry_count += 1
print(f"\nindex: entries={entry_count}, ignored_gram_count={idx.ignored_gram_count}")
sizes = sorted((len(v), k) for k, v in idx._postings.items())
print(f"distinct grams indexed: {len(sizes)}; top posting sizes: {[s for s, _ in sizes[-8:]][::-1]}")
print(f"grams at cap (>=100): {sum(1 for s, _ in sizes if s >= 100)}")
cap_grams = [k for s, k in sizes if s >= 100]
if cap_grams:
    g = cap_grams[0]
    srcs = {idx._source_of[key] for key in idx._postings[g]}
    print(f"example capped gram {g!r}: {len(idx._postings[g])} postings covering {len(srcs)} sources")
