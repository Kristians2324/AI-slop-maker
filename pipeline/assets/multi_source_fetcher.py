"""
Multi-Source Public-Domain & Commercial-Safe Archival Asset Engine (`pipeline/assets/multi_source_fetcher.py`).

Searches and downloads real, legally attributable imagery across 5 distinct keyless ($0) public archives:
  1. `wikimedia` — Wikimedia Commons (Public Domain & CC historical photos/diagrams)
  2. `nasa`      — NASA Image & Video Library (US Gov Public Domain space, engineering & aviation)
  3. `openverse` — Openverse CC0/CC-BY Aggregator (Wellcome Collection medical archive, Smithsonian, Flickr Commons, Europeana)
  4. `loc`       — US Library of Congress Digital Collections (historic photos, patents, newspapers, maps)
  5. `met`       — Metropolitan Museum of Art Open Access (CC0 ancient/historical artifacts & instruments)
"""

from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from PIL import Image

HEADERS = {
    "User-Agent": "EduShortsArchivalPipeline/2.0 (Educational History & Science Documentary Studio; local tool)"
}

ARCHIVE_LABELS = {
    "wikimedia": "Wikimedia Commons",
    "nasa": "NASA Public Domain Archive",
    "openverse": "Openverse (Wellcome / Museums / CC)",
    "loc": "US Library of Congress",
    "met": "Met Museum Open Access (CC0)",
}

SPACE_KEYWORDS = {
    "nasa", "mars", "apollo", "orbit", "orbiter", "rocket", "spacecraft", "hubble",
    "webb", "satellite", "moon", "lunar", "jpl", "astronaut", "shuttle", "rover", "iss",
}


def _strip_html(raw: str) -> str:
    clean = re.sub(r"<[^>]+>", "", str(raw or ""))
    return html.unescape(clean).strip()


# ---------------------------------------------------------------------------
# 1. WIKIMEDIA COMMONS SEARCH
# ---------------------------------------------------------------------------

def search_wikimedia(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    params = {
        "action": "query",
        "generator": "search",
        "gsrnamespace": 6,
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrlimit": max(limit * 2, 8),
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|mime",
        "iiurlwidth": 1280,
        "format": "json",
    }
    resp = requests.get("https://commons.wikimedia.org/w/api.php", params=params, headers=HEADERS, timeout=12)
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})
    results: List[Dict[str, Any]] = []

    for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
        infos = page.get("imageinfo", [])
        if not infos:
            continue
        ii = infos[0]
        mime = ii.get("mime", "")
        if not mime.startswith("image/") or "svg" in mime or "gif" in mime:
            continue
        if int(ii.get("width", 0)) < 500 or int(ii.get("height", 0)) < 350:
            continue
        img_url = ii.get("thumburl") or ii.get("url")
        if not img_url:
            continue
        ext = ii.get("extmetadata", {})
        results.append(
            {
                "archive": "wikimedia",
                "archive_label": ARCHIVE_LABELS["wikimedia"],
                "title": page.get("title", "").replace("File:", ""),
                "thumb_url": img_url,
                "download_url": img_url,
                "license": _strip_html(ext.get("LicenseShortName", {}).get("value", "Public Domain / CC"))[:60],
                "artist": (_strip_html(ext.get("Artist", {}).get("value", "Wikimedia Commons")) or "Wikimedia Commons")[:80],
                "source_url": ii.get("descriptionurl", img_url),
            }
        )
        if len(results) >= limit:
            break
    return results


# ---------------------------------------------------------------------------
# 2. NASA IMAGE & VIDEO LIBRARY (KEYLESS US GOV PUBLIC DOMAIN)
# ---------------------------------------------------------------------------

def search_nasa(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    resp = requests.get(
        "https://images-api.nasa.gov/search",
        params={"q": query, "media_type": "image"},
        headers=HEADERS,
        timeout=12,
    )
    resp.raise_for_status()
    items = resp.json().get("collection", {}).get("items", [])
    results: List[Dict[str, Any]] = []

    for item in items:
        data_list = item.get("data", [])
        links = item.get("links", [])
        if not data_list or not links:
            continue
        meta = data_list[0]
        img_href = next((lk.get("href") for lk in links if lk.get("render") == "image" and lk.get("href")), None)
        if not img_href:
            continue
        nasa_id = meta.get("nasa_id", "")
        center = meta.get("center", "NASA")
        creator = meta.get("secondary_creator") or meta.get("photographer") or f"NASA / {center}"
        results.append(
            {
                "archive": "nasa",
                "archive_label": ARCHIVE_LABELS["nasa"],
                "title": (meta.get("title") or nasa_id or "NASA Archival Photograph")[:100],
                "thumb_url": img_href,
                "download_url": img_href,
                "license": "Public Domain (NASA)",
                "artist": str(creator)[:80],
                "source_url": f"https://images.nasa.gov/details/{nasa_id}" if nasa_id else img_href,
            }
        )
        if len(results) >= limit:
            break
    return results


# ---------------------------------------------------------------------------
# 3. OPENVERSE (WELLCOME MEDICAL ARCHIVE, SMITHSONIAN, FLICKR COMMONS, CC0/BY)
# ---------------------------------------------------------------------------

def search_openverse(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    resp = requests.get(
        "https://api.openverse.org/v1/images/",
        params={
            "q": query,
            "license_type": "commercial",
            "page_size": max(limit * 2, 10),
        },
        headers=HEADERS,
        timeout=12,
    )
    resp.raise_for_status()
    rows = resp.json().get("results", [])
    results: List[Dict[str, Any]] = []

    for r in rows:
        w = int(r.get("width") or 0)
        h = int(r.get("height") or 0)
        if (w and w < 480) or (h and h < 340):
            continue
        dl_url = r.get("url")
        thumb = r.get("thumbnail") or dl_url
        if not dl_url:
            continue
        lic = str(r.get("license", "cc0")).upper()
        lic_ver = r.get("license_version") or ""
        provider = (r.get("source") or "openverse").replace("_", " ").title()
        results.append(
            {
                "archive": "openverse",
                "archive_label": f"Openverse ({provider})",
                "title": (r.get("title") or f"{provider} Archival Image")[:100],
                "thumb_url": thumb,
                "download_url": dl_url,
                "license": f"CC {lic} {lic_ver}".strip() if lic not in ("PDM", "CC0") else lic,
                "artist": str(r.get("creator") or provider)[:80],
                "source_url": r.get("foreign_landing_url") or dl_url,
            }
        )
        if len(results) >= limit:
            break
    return results


# ---------------------------------------------------------------------------
# 4. US LIBRARY OF CONGRESS DIGITAL COLLECTIONS (KEYLESS PUBLIC DOMAIN)
# ---------------------------------------------------------------------------

def search_library_of_congress(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    resp = requests.get(
        "https://www.loc.gov/photos/",
        params={"q": query, "fo": "json", "c": max(limit * 3, 12)},
        headers=HEADERS,
        timeout=12,
    )
    resp.raise_for_status()
    rows = resp.json().get("results", [])
    results: List[Dict[str, Any]] = []

    for r in rows:
        imgs = r.get("image_url") or []
        if not imgs:
            continue
        # Pick largest available JPEG/PNG preview URL from LoC list
        valid_imgs = [u for u in imgs if isinstance(u, str) and not u.endswith(".svg") and not u.endswith(".gif")]
        if not valid_imgs:
            continue
        best_url = valid_imgs[-1]
        if best_url.startswith("//"):
            best_url = "https:" + best_url
        contributors = r.get("contributor") or []
        artist = contributors[0] if contributors else "Library of Congress Prints & Photographs"
        results.append(
            {
                "archive": "loc",
                "archive_label": ARCHIVE_LABELS["loc"],
                "title": (r.get("title") or "Library of Congress Record")[:100],
                "thumb_url": best_url,
                "download_url": best_url,
                "license": "Public Domain / LoC Open Archive",
                "artist": str(artist)[:80],
                "source_url": r.get("id") or best_url,
            }
        )
        if len(results) >= limit:
            break
    return results


# ---------------------------------------------------------------------------
# 5. METROPOLITAN MUSEUM OF ART OPEN ACCESS (KEYLESS CC0 1.0)
# ---------------------------------------------------------------------------

def search_met_museum(query: str, limit: int = 4) -> List[Dict[str, Any]]:
    resp = requests.get(
        "https://collectionapi.metmuseum.org/public/collection/v1/search",
        params={"isPublicDomain": "true", "hasImages": "true", "q": query},
        headers=HEADERS,
        timeout=10,
    )
    resp.raise_for_status()
    obj_ids = (resp.json().get("objectIDs") or [])[: limit + 3]
    results: List[Dict[str, Any]] = []

    for oid in obj_ids:
        try:
            oresp = requests.get(
                f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}",
                headers=HEADERS,
                timeout=8,
            )
            if oresp.status_code != 200:
                continue
            obj = oresp.json()
            img_small = obj.get("primaryImageSmall") or obj.get("primaryImage")
            if not img_small:
                continue
            results.append(
                {
                    "archive": "met",
                    "archive_label": ARCHIVE_LABELS["met"],
                    "title": (obj.get("title") or f"Met Object {oid}")[:100],
                    "thumb_url": img_small,
                    "download_url": img_small,
                    "license": "CC0 1.0 Public Domain (Met Open Access)",
                    "artist": (obj.get("artistDisplayName") or obj.get("culture") or "The Metropolitan Museum of Art")[:80],
                    "source_url": obj.get("objectURL") or img_small,
                }
            )
            if len(results) >= limit:
                break
        except Exception:
            continue
    return results


# ---------------------------------------------------------------------------
# PARALLEL MULTI-ARCHIVE SEARCH & DOWNLOAD ORCHESTRATOR
# ---------------------------------------------------------------------------

SEARCH_DISPATCH = {
    "wikimedia": search_wikimedia,
    "nasa": search_nasa,
    "openverse": search_openverse,
    "loc": search_library_of_congress,
    "met": search_met_museum,
}


def search_archives(
    query: str,
    source: str = "all",
    limit_per_source: int = 4,
) -> List[Dict[str, Any]]:
    """
    Search one specific archive or fan out in parallel across all 5 public-domain/CC archives!
    """
    q = query.strip()
    if not q:
        return []

    if source in SEARCH_DISPATCH:
        try:
            return SEARCH_DISPATCH[source](q, limit_per_source)
        except Exception:
            return []

    # Order sources intelligently based on topic keywords
    words = {w.lower() for w in re.findall(r"[a-zA-Z]+", q)}
    if words & SPACE_KEYWORDS:
        ordered = ["nasa", "wikimedia", "openverse", "loc", "met"]
    else:
        ordered = ["wikimedia", "openverse", "loc", "nasa", "met"]

    by_source: Dict[str, List[Dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = {pool.submit(SEARCH_DISPATCH[src], q, limit_per_source): src for src in ordered}
        for fut in as_completed(futs):
            src = futs[fut]
            try:
                by_source[src] = fut.result()
            except Exception:
                by_source[src] = []

    # Interleave top hits so the user sees diverse archives immediately
    combined: List[Dict[str, Any]] = []
    max_len = max((len(v) for v in by_source.values()), default=0)
    for idx in range(max_len):
        for src in ordered:
            items = by_source.get(src, [])
            if idx < len(items):
                combined.append(items[idx])
    return combined


def download_candidate_to_png(candidate: Dict[str, Any], dest_path: Path) -> Dict[str, Any]:
    """Download any candidate dictionary's `download_url`, normalize to clean RGB PNG, and return credit record."""
    url = candidate["download_url"]
    dl = requests.get(url, headers=HEADERS, timeout=22)
    dl.raise_for_status()
    pil_img = Image.open(BytesIO(dl.content))
    if pil_img.width < 320 or pil_img.height < 240:
        raise ValueError(f"Image too small ({pil_img.width}x{pil_img.height})")

    if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
        rgba = pil_img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (245, 245, 242, 255))
        pil_img = Image.alpha_composite(bg, rgba).convert("RGB")
    else:
        pil_img = pil_img.convert("RGB")

    # Cap huge 6000px museum scans down to crisp 1920px max edge for fast 60 FPS rendering
    if max(pil_img.width, pil_img.height) > 1920:
        pil_img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(dest_path, "PNG")

    return {
        "archive": candidate.get("archive", "wikimedia"),
        "archive_label": candidate.get("archive_label", "Public Archive"),
        "file_title": candidate.get("title", dest_path.stem),
        "license": candidate.get("license", "Public Domain / CC"),
        "artist": candidate.get("artist", "Archival Collection"),
        "source_url": candidate.get("source_url", url),
        "local_path": str(dest_path),
    }


def fetch_best_archival_image(
    query: str,
    dest_path: Path,
    preferred_source: str = "auto",
) -> Optional[Dict[str, Any]]:
    """
    Automatically search across multiple public archives (NASA, Wikimedia, Openverse/Wellcome, Library of Congress, Met)
    and save the best verified photograph with full attribution metadata.
    """
    src_param = "all" if preferred_source in ("auto", "all", "") else preferred_source
    candidates = search_archives(query, source=src_param, limit_per_source=4)

    # Broader fallback if full phrase had zero hits
    if not candidates and len(query.split()) > 3:
        short_q = " ".join(query.split()[:3])
        candidates = search_archives(short_q, source="all", limit_per_source=4)

    for cand in candidates:
        try:
            meta = download_candidate_to_png(cand, dest_path)
            meta["query"] = query
            return meta
        except Exception:
            continue
    return None
