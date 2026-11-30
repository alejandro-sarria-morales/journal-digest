"""Where subscribers, follows and send history live: Supabase in production, a JSON file locally."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


@dataclass
class Follow:
    id: int | str
    kind: str              # "source" or "author"
    openalex_id: str
    display_name: str
    initialized: bool


@dataclass
class Subscriber:
    user_id: str
    email: str
    unsubscribe_token: str
    last_sent_at: datetime | None
    follows: list[Follow] = field(default_factory=list)


def _parse_ts(v):
    if not v:
        return None
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


class SupabaseStore:
    """Talks to Supabase's REST API with the service-role key (bypasses row-level security)."""

    def __init__(self, url: str, service_key: str, session: requests.Session | None = None):
        self.base = url.rstrip("/") + "/rest/v1"
        self.http = session or requests.Session()
        self.http.headers.update({"apikey": service_key, "Authorization": f"Bearer {service_key}",
                                  "Content-Type": "application/json"})

    def _get_all(self, path: str, params: dict) -> list[dict]:
        rows, start, page = [], 0, 1000
        while True:
            r = self.http.get(f"{self.base}/{path}", params=params,
                              headers={"Range": f"{start}-{start + page - 1}"}, timeout=60)
            r.raise_for_status()
            batch = r.json()
            rows.extend(batch)
            if len(batch) < page:
                return rows
            start += page

    def subscribers(self) -> list[Subscriber]:
        profiles = self._get_all("profiles", {"active": "eq.true",
                                              "select": "user_id,digest_email,unsubscribe_token,last_sent_at"})
        follows = self._get_all("follows", {"select": "id,user_id,kind,openalex_id,display_name,initialized_at"})
        by_user: dict[str, list[Follow]] = {}
        for f in follows:
            by_user.setdefault(f["user_id"], []).append(
                Follow(f["id"], f["kind"], f["openalex_id"], f["display_name"], f["initialized_at"] is not None))
        return [Subscriber(p["user_id"], p["digest_email"] or "", str(p["unsubscribe_token"]),
                           _parse_ts(p["last_sent_at"]), by_user.get(p["user_id"], []))
                for p in profiles if p.get("digest_email")]

    def sent_ids(self, user_id: str, since: datetime) -> set[str]:
        rows = self._get_all("sent", {"user_id": f"eq.{user_id}", "sent_at": f"gte.{since.isoformat()}",
                                      "select": "work_id"})
        return {r["work_id"] for r in rows}

    def record(self, user_id: str, work_ids: list[str], follow_ids: list, sent_at: datetime | None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for i in range(0, len(work_ids), 500):
            r = self.http.post(f"{self.base}/sent", params={"on_conflict": "user_id,work_id"},
                               headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                               data=json.dumps([{"user_id": user_id, "work_id": w, "sent_at": now}
                                                for w in work_ids[i:i + 500]]), timeout=60)
            r.raise_for_status()
        if follow_ids:
            ids = ",".join(str(i) for i in follow_ids)
            r = self.http.patch(f"{self.base}/follows", params={"id": f"in.({ids})"},
                                data=json.dumps({"initialized_at": now}), timeout=60)
            r.raise_for_status()
        if sent_at:
            r = self.http.patch(f"{self.base}/profiles", params={"user_id": f"eq.{user_id}"},
                                data=json.dumps({"last_sent_at": sent_at.isoformat()}), timeout=60)
            r.raise_for_status()

    def prune(self, older_than_days: int = 400) -> None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()
        self.http.delete(f"{self.base}/sent", params={"sent_at": f"lt.{cutoff}"}, timeout=60).raise_for_status()


class LocalStore:
    """JSON-file store for trying the job without Supabase. See local_example.json."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text())
        self.data.setdefault("sent", {})

    def subscribers(self) -> list[Subscriber]:
        subs = []
        for u in self.data["users"]:
            if not u.get("active", True):
                continue
            follows = [Follow(f"{u['email']}:{f['openalex_id']}", f["kind"], f["openalex_id"],
                              f["display_name"], bool(f.get("initialized")))
                       for f in u.get("follows", [])]
            subs.append(Subscriber(u["email"], u["email"], u.get("unsubscribe_token", "local"),
                                   _parse_ts(u.get("last_sent_at")), follows))
        return subs

    def sent_ids(self, user_id: str, since: datetime) -> set[str]:
        return set(self.data["sent"].get(user_id, []))

    def record(self, user_id: str, work_ids: list[str], follow_ids: list, sent_at: datetime | None) -> None:
        bucket = self.data["sent"].setdefault(user_id, [])
        bucket.extend(w for w in work_ids if w not in bucket)
        for u in self.data["users"]:
            if u["email"] != user_id:
                continue
            for f in u.get("follows", []):
                if f"{u['email']}:{f['openalex_id']}" in follow_ids:
                    f["initialized"] = True
            if sent_at:
                u["last_sent_at"] = sent_at.isoformat()
        self.path.write_text(json.dumps(self.data, indent=2))

    def prune(self, older_than_days: int = 400) -> None:
        pass
