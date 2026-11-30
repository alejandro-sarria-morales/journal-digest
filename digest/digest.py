"""Weekly journal digest: one email per subscriber with new articles from the journals and authors they follow.

Usage:
  python digest/digest.py                      # production: Supabase + Resend, settings from env vars
  python digest/digest.py --scheduled          # same, but only acts on Monday from 6 AM New York time
  python digest/digest.py --dry-run            # build emails, write HTML previews to out/, send and record nothing
  python digest/digest.py --local local.json --dry-run   # no Supabase needed
"""
from __future__ import annotations

import argparse
import html
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).parent))
from openalex import OpenAlex, Work  # noqa: E402
from store import LocalStore, Subscriber, SupabaseStore  # noqa: E402

NY = ZoneInfo("America/New_York")
SKIP_TYPES = {"paratext"}           # editorial boards, covers, issue front matter


@dataclass
class Digest:
    subscriber: Subscriber
    by_journal: dict[str, list[Work]] = field(default_factory=dict)   # journal name -> works
    by_author: dict[str, list[Work]] = field(default_factory=dict)    # followed author -> works elsewhere
    followed_author_names: dict[str, str] = field(default_factory=dict)
    seen: list[str] = field(default_factory=list)                     # every work id to mark as handled
    newly_initialized: list = field(default_factory=list)             # follow ids leaving first-run mode

    @property
    def count(self) -> int:
        ids = {w.id for ws in self.by_journal.values() for w in ws}
        ids |= {w.id for ws in self.by_author.values() for w in ws}
        return len(ids)


def build_digest(sub: Subscriber, works: dict[str, Work], already_sent: set[str], today: date,
                 first_run_days: int = 7) -> Digest:
    """Pick the works this subscriber has not seen.

    A follow added since the last run is in first-run mode: works that match only first-run follows
    are included when dated within `first_run_days` (future issue dates included), the rest are marked
    seen silently so a new follow does not dump months of back issues into one email.
    """
    d = Digest(sub)
    src = {f.openalex_id: f for f in sub.follows if f.kind == "source"}
    aut = {f.openalex_id: f for f in sub.follows if f.kind == "author"}
    d.followed_author_names = {k: f.display_name for k, f in aut.items()}
    cutoff = (today - timedelta(days=first_run_days)).isoformat()

    for w in sorted(works.values(), key=lambda w: (w.date, w.id), reverse=True):
        via_src = src.get(w.source_id)
        via_aut = [aut[a] for a in w.author_ids if a in aut]
        if not via_src and not via_aut:
            continue
        if w.id in already_sent:
            continue
        d.seen.append(w.id)
        if w.type in SKIP_TYPES:
            continue
        matched = ([via_src] if via_src else []) + via_aut
        if not any(f.initialized for f in matched) and w.date < cutoff:
            continue
        if via_src:
            d.by_journal.setdefault(via_src.display_name, []).append(w)
        else:
            for f in via_aut:
                d.by_author.setdefault(f.display_name, []).append(w)

    d.newly_initialized = [f.id for f in sub.follows if not f.initialized]
    return d


# ---------- rendering ----------

def _week_label(today: date) -> str:
    monday = today - timedelta(days=today.weekday())
    return monday.strftime("%B %-d, %Y")


def subject(d: Digest, today: date) -> str:
    n = d.count
    return f"Journal digest, week of {_week_label(today)}: {n} new article{'s' if n != 1 else ''}"


def _type_tag(w: Work) -> str:
    return "" if w.type in ("article", "") else f" · {w.type}"


def render_text(d: Digest, today: date, site_url: str) -> str:
    lines = [f"Journal digest, week of {_week_label(today)}", f"{d.count} new articles.", ""]
    for heading, groups in (("JOURNALS", d.by_journal), ("AUTHORS YOU FOLLOW", d.by_author)):
        if not groups:
            continue
        lines += [heading, ""]
        for name in sorted(groups, key=str.lower):
            lines.append(f"{name} ({len(groups[name])})")
            for w in groups[name]:
                where = f" · {w.source_name}" if groups is d.by_author and w.source_name else ""
                lines.append(f"  - {w.title}")
                lines.append(f"    {w.author_line()} · {w.date}{where}{_type_tag(w)}")
                if w.doi:
                    lines.append(f"    {w.doi}")
            lines.append("")
    if not d.count:
        lines.append("No new articles in your journals or from your authors this week.")
    lines += ["", f"Manage your list: {site_url}",
              f"Unsubscribe: {site_url.rstrip('/')}/unsubscribe.html?token={d.subscriber.unsubscribe_token}"]
    return "\n".join(lines)


def render_html(d: Digest, today: date, site_url: str) -> str:
    e = html.escape
    followed = set(d.followed_author_names.values())

    def authors(w: Work) -> str:
        names = w.authors[:3]
        parts = [f"<b>{e(n)}</b>" if n in followed else e(n) for n in names]
        return ", ".join(parts) + (" et al." if len(w.authors) > 3 else "")

    def item(w: Work, show_source: bool) -> str:
        title = e(w.title)
        link = f'<a href="{e(w.doi)}" style="color:#0f5e63;text-decoration:none">{title}</a>' if w.doi else title
        meta = authors(w) + f" · {e(w.date)}"
        if show_source and w.source_name:
            meta += f" · <i>{e(w.source_name)}</i>"
        meta += e(_type_tag(w))
        return (f'<li style="margin:0 0 12px"><div style="font-size:16px;line-height:1.35">{link}</div>'
                f'<div style="font-size:13px;color:#5d6670;margin-top:2px">{meta}</div></li>')

    def section(title: str, groups: dict[str, list[Work]], show_source: bool) -> str:
        if not groups:
            return ""
        out = [f'<h2 style="font:600 13px Arial,sans-serif;color:#5d6670;margin:28px 0 4px">{e(title)}</h2>']
        for name in sorted(groups, key=str.lower):
            out.append(f'<h3 style="font:600 19px Georgia,serif;margin:16px 0 8px;padding-bottom:4px;'
                       f'border-bottom:1px solid #dfe3e6">{e(name)} '
                       f'<span style="color:#5d6670;font-weight:400">({len(groups[name])})</span></h3>')
            out.append('<ul style="list-style:none;padding:0;margin:0">'
                       + "".join(item(w, show_source) for w in groups[name]) + "</ul>")
        return "".join(out)

    body = (section("Journals", d.by_journal, False) + section("Authors you follow", d.by_author, True)) \
        or '<p style="color:#5d6670">No new articles in your journals or from your authors this week.</p>'
    unsub = f"{site_url.rstrip('/')}/unsubscribe.html?token={e(d.subscriber.unsubscribe_token)}"
    return f"""<!DOCTYPE html><html><body style="margin:0;background:#ffffff">
<div style="max-width:640px;margin:0 auto;padding:24px 20px;font-family:Arial,sans-serif;color:#15181c">
<div style="background:#0f5e63;color:#f2f7f7;padding:20px;border-radius:8px">
<div style="font:600 24px Georgia,serif">Journal digest</div>
<div style="font-size:14px;margin-top:4px">Week of {e(_week_label(today))} · {d.count} new article{'s' if d.count != 1 else ''}</div>
</div>
{body}
<p style="font-size:12px;color:#5d6670;margin-top:32px;border-top:1px solid #dfe3e6;padding-top:12px">
Data from OpenAlex. <a href="{e(site_url)}" style="color:#0f5e63">Manage your journals and authors</a> ·
<a href="{unsub}" style="color:#0f5e63">Unsubscribe</a></p>
</div></body></html>"""


# ---------- sending ----------

def send_resend(api_key: str, sender: str, to: str, subj: str, html_body: str, text_body: str,
                unsub_url: str) -> None:
    r = requests.post("https://api.resend.com/emails", timeout=60,
                      headers={"Authorization": f"Bearer {api_key}"},
                      json={"from": sender, "to": [to], "subject": subj, "html": html_body, "text": text_body,
                            "headers": {"List-Unsubscribe": f"<{unsub_url}>"}})
    if r.status_code >= 300:
        raise RuntimeError(f"Resend error {r.status_code}: {r.text[:300]}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true", help="write previews to out/, send and record nothing")
    p.add_argument("--scheduled", action="store_true", help="only run on Monday from 6 AM New York time")
    p.add_argument("--local", help="path to a local JSON store instead of Supabase")
    p.add_argument("--only", help="process just this subscriber email")
    p.add_argument("--lookback-days", type=int, default=90)
    p.add_argument("--first-run-days", type=int, default=7)
    p.add_argument("--send-empty", action="store_true", help="also email people with nothing new")
    a = p.parse_args(argv)

    now_ny = datetime.now(NY)
    today = now_ny.date()
    if a.scheduled and not (now_ny.weekday() == 0 and now_ny.hour >= 6):
        print(f"Not Monday morning in New York ({now_ny:%a %H:%M}); nothing to do.")
        return 0

    env = os.environ.get
    store = LocalStore(a.local) if a.local else SupabaseStore(env("SUPABASE_URL"), env("SUPABASE_SERVICE_ROLE_KEY"))
    site_url = env("SITE_URL", "https://example.github.io/journal-digest/")
    subs = [s for s in store.subscribers() if not a.only or s.email.lower() == a.only.lower()]
    # Skip anyone already sent today (the workflow fires twice to cover daylight saving time).
    subs = [s for s in subs if a.dry_run or not s.last_sent_at or s.last_sent_at.astimezone(NY).date() != today]
    if not subs:
        print("No subscribers to process.")
        return 0

    sources = {f.openalex_id for s in subs for f in s.follows if f.kind == "source"}
    authors = {f.openalex_id for s in subs for f in s.follows if f.kind == "author"}
    since = today - timedelta(days=a.lookback_days)
    oa = OpenAlex(mailto=env("OPENALEX_EMAIL", ""), api_key=env("OPENALEX_API_KEY", ""))
    works = oa.recent_works(sources, authors, since)
    print(f"{len(subs)} subscribers, {len(sources)} journals, {len(authors)} authors, {len(works)} recent works.")

    out = Path("out")
    failures = 0
    for s in subs:
        sent = store.sent_ids(s.user_id, datetime.now(timezone.utc) - timedelta(days=a.lookback_days + 60))
        d = build_digest(s, works, sent, today, a.first_run_days)
        subj, text_body, html_body = subject(d, today), render_text(d, today, site_url), render_html(d, today, site_url)
        unsub = f"{site_url.rstrip('/')}/unsubscribe.html?token={s.unsubscribe_token}"
        if a.dry_run:
            out.mkdir(exist_ok=True)
            safe = "".join(c if c.isalnum() else "_" for c in s.email)
            (out / f"{safe}.html").write_text(html_body)
            print(f"[dry run] {s.email}: {d.count} new -> out/{safe}.html")
            continue
        try:
            if d.count or a.send_empty:
                send_resend(env("RESEND_API_KEY"), env("FROM_EMAIL"), s.email, subj, html_body, text_body, unsub)
            store.record(s.user_id, d.seen, d.newly_initialized, datetime.now(timezone.utc))
            print(f"{s.email}: {d.count} new{' (sent)' if d.count or a.send_empty else ' (nothing to send)'}")
        except Exception as exc:  # keep going for everyone else
            failures += 1
            print(f"FAILED {s.email}: {exc}", file=sys.stderr)
    if not a.dry_run:
        store.prune()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
