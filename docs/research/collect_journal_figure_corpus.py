"""Collect a reproducible cross-discipline open-access corpus via Europe PMC REST API.

Records exact query strings, returned work identifiers (DOI/PMID/PMCID),
journal/year distributions, and title/abstract visual-modality signals.
Never substitutes fabricated rows when the public API is unavailable.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

QUERIES = {
    "materials": "(electrocatalysis OR \"solid-state battery\" OR perovskite)",
    "chemistry": "(photoredox OR \"catalytic cycle\" OR \"reaction mechanism\")",
    "biology": "(\"cell signaling\" OR \"lipid nanoparticle\" OR endocytosis)",
    "medicine": "(\"tumor microenvironment\" OR CRISPR OR nanomedicine)",
    "physics": "(exciton OR \"quantum material\" OR topological)",
    "nanoscience": "(nanofluidic OR \"porous membrane\" OR \"2D material\")",
    "engineering": "(\"wearable sensor\" OR \"chemical vapor deposition\" OR MEMS)",
    "ai4science": "(\"self-driving laboratory\" OR \"machine learning\" AND materials)",
    "environment": "(\"carbon capture\" OR \"nitrogen cycle\" OR \"membrane separation\")",
    "energy": "(\"CO2 reduction\" OR \"solar cell\" OR \"zinc-ion battery\")",
}

VISUAL_SIGNALS = {
    "mechanism_or_pathway": re.compile(r"\b(mechanism|pathway|cycle|kinetics|dynamics)\b", re.I),
    "interface_or_multiscale": re.compile(r"\b(interface|interfacial|heterojunction|multiscale|core[- ]shell|sei)\b", re.I),
    "structure_or_crystal": re.compile(r"\b(crystal|lattice|atomic|nanosheet|nanopore|porous|mof|cof)\b", re.I),
    "device_or_architecture": re.compile(r"\b(device|sensor|electrode|membrane|architecture|pipeline|closed[- ]loop)\b", re.I),
    "bio_or_delivery": re.compile(r"\b(delivery|cell|membrane|receptor|mrna|crispr|enzyme|tumor)\b", re.I),
}


def fetch_europepmc(query: str, *, per_bucket: int, timeout: float) -> dict:
    full_query = f"OPEN_ACCESS:y AND PUB_YEAR:[2021 TO 2025] AND {query}"
    collected: list[dict] = []
    cursor = "*"
    hit_count = None
    urls: list[str] = []
    while len(collected) < per_bucket:
        page_size = min(100, per_bucket - len(collected))
        params = {
            "query": full_query,
            "format": "json",
            "pageSize": str(page_size),
            "resultType": "lite",
            "cursorMark": cursor,
        }
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode(params)
        urls.append(url)
        data = None
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "sci-fig-phase36/1.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.load(resp)
                break
            except Exception as exc:
                last_exc = exc
                time.sleep(1.5 * (attempt + 1))
        if data is None:
            raise last_exc or RuntimeError("Europe PMC request failed")
        if hit_count is None:
            hit_count = int(data.get("hitCount", 0))
        batch = (data.get("resultList") or {}).get("result") or []
        if not batch:
            break
        collected.extend(batch)
        next_cursor = data.get("nextCursorMark")
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        time.sleep(0.6)
    return {"query": full_query, "urls": urls, "hit_count": hit_count or 0, "results": collected[:per_bucket]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("docs/research/journal_visual_corpus.json"))
    parser.add_argument("--per-page", type=int, default=250, help="Works to fetch per discipline bucket (10 buckets total)")
    parser.add_argument("--timeout", type=float, default=25.0)
    args = parser.parse_args()
    started = datetime.now(timezone.utc).isoformat()
    buckets: dict[str, dict] = {}
    errors: list[dict[str, str]] = []
    journal_counts: Counter[str] = Counter()
    year_counts: Counter[str] = Counter()
    signal_counts: Counter[str] = Counter()

    for bucket, query in QUERIES.items():
        try:
            payload = fetch_europepmc(query, per_bucket=args.per_page, timeout=args.timeout)
            results = payload["results"]
            b_signals: Counter[str] = Counter()
            works = []
            for row in results:
                title = str(row.get("title") or "")
                journal = str(row.get("journalTitle") or "Unknown")
                year = str(row.get("pubYear") or "")
                journal_counts[journal] += 1
                if year:
                    year_counts[year] += 1
                for sig_name, pat in VISUAL_SIGNALS.items():
                    if pat.search(title):
                        b_signals[sig_name] += 1
                        signal_counts[sig_name] += 1
                works.append(
                    {
                        "id": row.get("id"),
                        "doi": row.get("doi"),
                        "pmcid": row.get("pmcid"),
                        "year": int(year) if year.isdigit() else year,
                        "journal": journal,
                        "title": title,
                    }
                )
            buckets[bucket] = {
                "query": payload["query"],
                "urls": payload["urls"],
                "returned": len(works),
                "api_hit_count": payload["hit_count"],
                "title_signal_counts": dict(b_signals),
                "sample_works": works[:10],
            }
        except Exception as exc:
            errors.append({"bucket": bucket, "query": query, "error": f"{type(exc).__name__}: {exc}"})

    returned_rows = sum(v["returned"] for v in buckets.values())
    doc = {
        "schema": "phase36-europepmc-figure-corpus-v2",
        "retrieved_at_utc": started,
        "api": "Europe PMC REST search API (lite metadata)",
        "filter": "OPEN_ACCESS:y AND PUB_YEAR:[2021 TO 2025]",
        "figure_feature_filter": "title/metadata corpus statistics only; figure-panel geometry rules come from the visual inspection cohort and official publisher guides",
        "bucket_count": len(QUERIES),
        "successful_buckets": len(buckets),
        "requested_rows": len(QUERIES) * args.per_page,
        "returned_rows": returned_rows,
        "year_distribution": dict(sorted(year_counts.items())),
        "top_journals": journal_counts.most_common(20),
        "title_signal_counts": dict(signal_counts),
        "errors": errors,
        "buckets": buckets,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "successful_buckets": doc["successful_buckets"],
                "requested_rows": doc["requested_rows"],
                "returned_rows": doc["returned_rows"],
                "top_5_journals": doc["top_journals"][:5],
                "title_signal_counts": doc["title_signal_counts"],
                "errors": errors,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
