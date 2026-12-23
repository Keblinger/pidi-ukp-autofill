"""Check both diagnosis fields against the local portal dictionary or the live API."""

from __future__ import annotations

import difflib
import re
from collections import defaultdict
from pathlib import Path

from core.icd_catalog import fetch_page, portal_session
from core.schema import to_uk_medical_spelling

FIELDS = {"diagnosis_utama": "utama", "diagnosis_banding": "banding"}
REVIEW = "Tinjau ICD-10"


def _index(items):
    names = defaultdict(list)
    for item in items:
        names[item["name"].strip().casefold()].append(item)
    return names


def validate_catalog(payload: dict, items: list[dict]) -> None:
    """Recompute only ICD errors. The runner already skips rows with validation errors."""
    names = _index(items)
    for entry in payload["entries"]:
        validation = entry["validation"]
        errors = [e for e in validation["errors"] if not e.startswith(REVIEW)]
        for field, label in FIELDS.items():
            for term in entry["form_data"][field]:
                matches = names.get(term.strip().casefold(), [])
                if len(matches) != 1:
                    reason = "nama memiliki beberapa kode" if matches else "tidak ada di daftar portal"
                    errors.append(f"{REVIEW} {label} — {term} ({reason})")
        validation["errors"] = errors
        validation["status"] = "ERROR" if errors else "WARNING" if validation["warnings"] else "VALID"
    for key, status in (("valid", "VALID"), ("with_errors", "ERROR"), ("with_warnings", "WARNING")):
        payload["summary"][key] = sum(e["validation"]["status"] == status for e in payload["entries"])


def _match(term, names, search=None):
    uk_term = to_uk_medical_spelling(term)
    candidates = {}
    for query in dict.fromkeys([term, uk_term]):
        key = query.casefold()
        if search:
            hits = search(query)
            candidates.update((h["code"], h) for h in hits)
            matches = _index(hits).get(key, [])
        else:
            matches = names.get(key, [])
        if len(matches) == 1:
            item = matches[0]
            return dict(original=term, matched=item["name"], code=item["code"],
                        status="EXACT" if query == term else "AUTO_MATCHED", suggestions=[])
        if matches:
            # The UI only exposes names. Never select the first of several codes.
            return dict(original=term, matched=None, code=None, status="AMBIGUOUS", suggestions=[])

    words = [w for w in re.findall(r"[a-z]{4,}", uk_term.casefold())
             if w not in {"unspecified", "specified", "other", "with", "without", "acute", "chronic"}]
    if search:
        for word in sorted(set(words), key=len, reverse=True)[:2]:
            candidates.update((h["code"], h) for h in search(word))
        names = _index(candidates.values())

    # Text similarity is only for ranking choices. It never authorizes a replacement.
    choices = [key for key, hits in names.items() if len(hits) == 1 and any(w in key for w in words)]
    ranked = difflib.get_close_matches(uk_term.casefold(), choices, n=5, cutoff=0.55)
    return dict(original=term, matched=None, code=None, status="NOT_FOUND",
                suggestions=[names[key][0] for key in ranked])


def resolve_icds(entries: list[dict], profile_dir: Path, catalog: list[dict] | None = None) -> dict:
    terms = {}
    for entry in entries:
        for field, label in FIELDS.items():
            for term in entry["form_data"][field]:
                original, locations = terms.setdefault(term.strip().casefold(), (term.strip(), []))
                locations.append(dict(row_id=entry["row_id"], field=field, label=label))

    if catalog is not None:
        names = _index(catalog)
        results = [_match(term, names) for term, _ in terms.values()]
    else:
        with portal_session(profile_dir) as (page, auth):
            def search(query):
                return [{"code": x["code"], "name": x["name"]}
                        for x in fetch_page(page, auth, query)["result"]]
            results = [_match(term, None, search) for term, _ in terms.values()]

    replacements = {}
    for result, (_, locations) in zip(results, terms.values()):
        result["locations"] = locations
        if result["status"] == "AUTO_MATCHED":
            replacements[result["original"].casefold()] = result["matched"]

    updated = 0
    for entry in entries:
        for field in FIELDS:
            values = entry["form_data"][field]
            for i, value in enumerate(values):
                replacement = replacements.get(value.strip().casefold())
                if replacement:
                    values[i] = replacement
                    updated += 1

    exact = sum(r["status"] == "EXACT" for r in results)
    return {
        "source": "catalog" if catalog is not None else "portal",
        "summary": dict(total_unique=len(results), exact=exact, auto_matched=len(replacements),
                        not_found=len(results) - exact - len(replacements), entries_updated=updated),
        "results": results,
    }
