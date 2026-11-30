"""Thin OpenAlex client: fetch recent works for many journals and authors in few requests."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

import requests

API = "https://api.openalex.org/works"
SELECT = "id,doi,title,publication_date,type,authorships,primary_location"
CHUNK = 50  # ids per OR-filter; OpenAlex allows up to 100


@dataclass
class Work:
    id: str                      # short id, e.g. W7222382350
    title: str
    doi: str                     # https://doi.org/... or ""
    date: str                    # YYYY-MM-DD
    type: str
    source_id: str               # short id of the primary source, e.g. S98355519, or ""
    source_name: str
    authors: list[str] = field(default_factory=list)
    author_ids: set[str] = field(default_factory=set)

    def author_line(self, n: int = 3) -> str:
        if not self.authors:
            return ""
        head = ", ".join(self.authors[:n])
        return head + (" et al." if len(self.authors) > n else "")


def short_id(url_or_id: str | None) -> str:
    if not url_or_id:
        return ""
    return url_or_id.rstrip("/").rsplit("/", 1)[-1]


def parse_work(raw: dict) -> Work:
    loc = raw.get("primary_location") or {}
    src = loc.get("source") or {}
    names, ids = [], set()
    for a in raw.get("authorships") or []:
        au = a.get("author") or {}
        if au.get("display_name"):
            names.append(au["display_name"])
        if au.get("id"):
            ids.add(short_id(au["id"]))
    doi = raw.get("doi") or ""
    return Work(
        id=short_id(raw.get("id")),
        title=(raw.get("title") or raw.get("display_name") or "Untitled").strip(),
        doi=doi if doi.startswith("https://") else "",
        date=raw.get("publication_date") or "",
        type=raw.get("type") or "",
        source_id=short_id(src.get("id")),
        source_name=src.get("display_name") or "",
        authors=names,
        author_ids=ids,
    )


class OpenAlex:
    def __init__(self, mailto: str = "", api_key: str = "", session: requests.Session | None = None,
                 sleep=time.sleep):
        self.mailto, self.api_key = mailto, api_key
        self.http = session or requests.Session()
        self.sleep = sleep

    def _get(self, params: dict) -> dict:
        if self.mailto:
            params["mailto"] = self.mailto
        if self.api_key:
            params["api_key"] = self.api_key
        for attempt in range(5):
            r = self.http.get(API, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                self.sleep(2 ** attempt)
                continue
            r.raise_for_status()
        r.raise_for_status()
        return {}

    def _fetch_filter(self, filt: str) -> list[dict]:
        out, cursor = [], "*"
        while cursor:
            data = self._get({"filter": filt, "select": SELECT, "per_page": 200,
                              "cursor": cursor, "sort": "publication_date:desc"})
            out.extend(data.get("results") or [])
            cursor = (data.get("meta") or {}).get("next_cursor")
            if not data.get("results"):
                break
        return out

    def recent_works(self, source_ids: set[str], author_ids: set[str], since: date) -> dict[str, Work]:
        """All works since `since` published in any of the sources or by any of the authors."""
        works: dict[str, Work] = {}
        for field_name, ids in (("primary_location.source.id", sorted(source_ids)),
                                ("authorships.author.id", sorted(author_ids))):
            for i in range(0, len(ids), CHUNK):
                chunk = "|".join(ids[i:i + CHUNK])
                filt = f"{field_name}:{chunk},from_publication_date:{since.isoformat()}"
                for raw in self._fetch_filter(filt):
                    w = parse_work(raw)
                    if w.id:
                        works[w.id] = w
        return works
