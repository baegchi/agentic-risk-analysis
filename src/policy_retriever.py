"""BM25 policy retriever with version handling (latest version wins)."""
from __future__ import annotations

import re
from pathlib import Path

from rank_bm25 import BM25Okapi

DEFAULT_POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"

_VERSION_RE = re.compile(r"_v(\d+)\.md$", re.IGNORECASE)
_FRONTMATTER_VERSION_RE = re.compile(r"version\s*:\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
_THRESHOLD_RES = {
    "max_sector_concentration_pct": re.compile(
        r"max\s+sector\s+concentration[^\d]*(\d+(?:\.\d+)?)\s*%", re.IGNORECASE),
    "delinquency_spike_limit_pct": re.compile(
        r"delinquency\s+spike[^\d]*(\d+(?:\.\d+)?)\s*%(?:\s*\(?(?:pp|percentage points?)\.?\)?)?",
        re.IGNORECASE),
    "exposure_to_limit_cap_pct": re.compile(
        r"exposure[- ]to[- ]limit[^\d]*(\d+(?:\.\d+)?)\s*%", re.IGNORECASE),
}


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _family_and_version(path: Path, text: str) -> tuple[str, int, str]:
    m = _VERSION_RE.search(path.name)
    file_ver = int(m.group(1)) if m else 1
    fm = _FRONTMATTER_VERSION_RE.search(text[:800])
    fam = _VERSION_RE.sub("", path.name)
    # Frontmatter like "1.0"/"2.0" -> major version int
    fm_ver = int(float(fm.group(1))) if fm else file_ver
    version = max(file_ver, fm_ver)
    return fam, version, (fm.group(1) if fm else str(file_ver))


def load_policies(policy_dir: str | Path | None = None) -> list[dict]:
    d = Path(policy_dir) if policy_dir else DEFAULT_POLICY_DIR
    docs = []
    for p in sorted(d.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        fam, ver, ver_str = _family_and_version(p, text)
        docs.append({
            "file": p.name, "path": str(p), "family": fam,
            "version": ver, "version_str": ver_str, "text": text,
            "tokens": _tokenize(text),
        })
    return docs


def latest_per_family(docs: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for doc in docs:
        fam = doc["family"]
        if fam not in latest or doc["version"] > latest[fam]["version"]:
            latest[fam] = doc
    return latest


def extract_thresholds(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, rx in _THRESHOLD_RES.items():
        m = rx.search(text)
        if m:
            out[key] = float(m.group(1))
    return out


def retrieve_policies(
    question: str, policy_dir: str | Path | None = None, top_k: int = 3
) -> dict:
    """BM25 retrieval that always prioritizes the latest version of each policy family.

    Steps: BM25-rank all docs -> keep best doc per family -> re-rank so that for
    any family the latest version outranks outdated ones -> cite latest credit
    risk policy thresholds as authoritative.
    """
    docs = load_policies(policy_dir)
    if not docs:
        return {"context": "", "version_cited": "none", "thresholds": {}, "ranked": []}
    bm25 = BM25Okapi([d["tokens"] for d in docs])
    scores = bm25.get_scores(_tokenize(question + " risk concentration delinquency exposure limit threshold"))
    ranked = sorted(zip(docs, scores), key=lambda t: float(t[1]), reverse=True)
    # Version handling: within each family keep highest-versioned doc; boost latest
    # so an outdated v1 can never outrank the current v2 in the final citation.
    latest = latest_per_family(docs)
    best_per_family: dict[str, tuple] = {}
    for doc, s in ranked:
        fam = doc["family"]
        current = latest[fam]
        # Score used for ordering: latest-version doc keeps its BM25 score plus a
        # version bonus; outdated docs are penalised.
        adj = float(s) + (2.0 if doc["file"] == current["file"] else -5.0)
        if fam not in best_per_family or adj > best_per_family[fam][1]:
            best_per_family[fam] = (current, adj, float(s))
    ordered = sorted(best_per_family.values(), key=lambda t: t[1], reverse=True)[:top_k]
    chunks = [f"### {doc['file']} (version {doc['version_str']})\n{doc['text']}" for doc, _, _ in ordered]
    # Authoritative thresholds: latest credit-risk policy wins.
    credit_latest = latest.get("credit_risk_policy", None)
    if credit_latest is None:
        # fallback: any family containing 'credit'
        for fam, doc in latest.items():
            if "credit" in fam:
                credit_latest = doc
                break
    thresholds: dict[str, float] = {}
    version_cited = "none"
    if credit_latest is not None:
        thresholds = extract_thresholds(credit_latest["text"])
        version_cited = f"{credit_latest['file']} (v{credit_latest['version_str']})"
    return {
        "context": "\n\n".join(chunks),
        "version_cited": version_cited,
        "thresholds": thresholds,
        "ranked": [{"file": d["file"], "score": round(float(s), 4)} for d, s in ranked],
    }
