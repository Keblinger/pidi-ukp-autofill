"""Smart live ICD-10 resolver with US->UK spelling normalization, fuzzy match, and caching."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

from core.schema import HOME_URL, ICD_SEARCH_URL, to_uk_medical_spelling


def _load_cache(cache_path: Path | None) -> dict[str, Any]:
    if cache_path and cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_cache(cache_path: Path | None, cache: dict[str, Any]) -> None:
    if not cache_path:
        return
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _search_api(page, auth: dict[str, str], query: str, limit: int = 40) -> list[dict[str, str]]:
    resp = page.request.get(
        ICD_SEARCH_URL,
        params={"page": 1, "limit": limit, "icd_name": query},
        headers=auth,
    )
    if resp.status != 200:
        return []
    items = resp.json().get("data", {}).get("result", [])
    return [{"code": str(x.get("code", "")), "name": str(x.get("name", ""))} for x in items if x.get("name")]


def _match_single_term(term: str, page, auth: dict[str, str], cache: dict[str, Any]) -> dict[str, Any]:
    key = term.strip().lower()
    if key in cache and cache[key].get("status") in ("EXACT", "AUTO_MATCHED"):
        return cache[key]

    # 1. Exact query
    hits = _search_api(page, auth, term)
    exact = [h for h in hits if h["name"].strip().lower() == key]
    if exact:
        res = {"original": term, "matched": exact[0]["name"], "code": exact[0]["code"], "status": "EXACT", "score": 1.0, "suggestions": []}
        cache[key] = res
        return res

    # 2. US -> UK spelling conversion
    uk_term = to_uk_medical_spelling(term)
    if uk_term.lower() != key:
        hits_uk = _search_api(page, auth, uk_term)
        exact_uk = [h for h in hits_uk if h["name"].strip().lower() == uk_term.lower()]
        if exact_uk:
            res = {"original": term, "matched": exact_uk[0]["name"], "code": exact_uk[0]["code"], "status": "AUTO_MATCHED", "score": 0.99, "suggestions": []}
            cache[key] = res
            return res
        hits = hits + hits_uk

    # 3. Broaden query by removing ', unspecified' or searching longest keywords
    candidate_queries: list[str] = []
    short = re.sub(r",?\s*unspecified\b", "", uk_term, flags=re.IGNORECASE).strip(" ,")
    if short and short.lower() != key:
        candidate_queries.append(short)
    words = [w for w in re.findall(r"[A-Za-z]{4,}", uk_term) if w.lower() not in ("unspecified", "other", "with", "without", "acute", "chronic")]
    if words:
        candidate_queries.append(" ".join(words[:2]))
        candidate_queries.append(max(words, key=len))

    seen_names: dict[str, dict[str, str]] = {h["name"].lower(): h for h in hits}
    for cq in candidate_queries:
        for h in _search_api(page, auth, cq, limit=50):
            seen_names.setdefault(h["name"].lower(), h)

    ranked = sorted(
        (
            (difflib.SequenceMatcher(None, uk_term.lower(), h["name"].lower()).ratio(), h)
            for h in seen_names.values()
        ),
        key=lambda x: x[0],
        reverse=True,
    )

    if ranked and ranked[0][0] >= 0.78:
        best_score, best = ranked[0]
        res = {
            "original": term,
            "matched": best["name"],
            "code": best["code"],
            "status": "AUTO_MATCHED",
            "score": round(best_score, 3),
            "suggestions": [],
        }
        cache[key] = res
        return res

    # Fallback: return top 5 suggestions for user quick-pick in Web UI
    suggestions = [{"code": h["code"], "name": h["name"], "score": round(s, 3)} for s, h in ranked[:5]]
    res = {
        "original": term,
        "matched": None,
        "code": None,
        "status": "NOT_FOUND",
        "score": round(ranked[0][0], 3) if ranked else 0.0,
        "suggestions": suggestions,
    }
    return res


def resolve_icds_live(
    entries: list[dict[str, Any]],
    profile_dir: Path,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Verify & auto-heal every unique ICD-10 diagnosis in entries against the live Kemenkes API."""
    from playwright.sync_api import sync_playwright

    unique_terms: list[str] = []
    seen: set[str] = set()
    for e in entries:
        f = e.get("form_data", {})
        for t in list(f.get("diagnosis_utama", [])) + list(f.get("diagnosis_banding", [])):
            k = t.strip().lower()
            if t.strip() and k not in seen:
                seen.add(k)
                unique_terms.append(t.strip())

    cache = _load_cache(cache_path)
    results: list[dict[str, Any]] = []
    replacements: dict[str, str] = {}

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(user_data_dir=str(profile_dir), headless=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        auth: dict[str, str] = {}
        page.on(
            "request",
            lambda r: auth.setdefault("Authorization", r.headers["authorization"])
            if "api-internsip-logbook" in r.url and "authorization" in r.headers
            else None,
        )
        try:
            page.goto(HOME_URL, wait_until="networkidle", timeout=30000)
        except Exception as exc:
            ctx.close()
            return {"logged_in": False, "error": f"Gagal terhubung ke portal Kemenkes: {exc}", "results": []}

        if "Authorization" not in auth:
            ctx.close()
            return {
                "logged_in": False,
                "error": "Belum login ke portal Kemenkes. Klik 'Buka Browser & Login' pada Langkah 3 terlebih dahulu.",
                "results": [],
            }

        for term in unique_terms:
            res = _match_single_term(term, page, auth, cache)
            results.append(res)
            if res["status"] == "AUTO_MATCHED" and res["matched"]:
                replacements[term.lower()] = res["matched"]

        ctx.close()

    _save_cache(cache_path, cache)

    # Apply auto-matched replacements cleanly onto entries
    updated_count = 0
    if replacements:
        for e in entries:
            f = e.get("form_data", {})
            for field in ("diagnosis_utama", "diagnosis_banding"):
                new_list = []
                for t in f.get(field, []):
                    rep = replacements.get(t.strip().lower())
                    if rep and rep != t:
                        new_list.append(rep)
                        updated_count += 1
                    else:
                        new_list.append(t)
                f[field] = new_list

    exact_cnt = sum(1 for r in results if r["status"] == "EXACT")
    auto_cnt = sum(1 for r in results if r["status"] == "AUTO_MATCHED")
    miss_cnt = sum(1 for r in results if r["status"] == "NOT_FOUND")

    return {
        "logged_in": True,
        "summary": {
            "total_unique": len(results),
            "exact": exact_cnt,
            "auto_matched": auto_cnt,
            "not_found": miss_cnt,
            "entries_updated": updated_count,
        },
        "results": results,
    }
