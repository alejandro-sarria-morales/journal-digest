import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "digest"))

import digest  # noqa: E402
from openalex import OpenAlex, parse_work  # noqa: E402
from store import Follow, LocalStore, Subscriber  # noqa: E402

TODAY = date(2026, 11, 30)


def raw(wid, title, d, src="S98355519", src_name="Poetics", authors=(("A1", "Ana Ruiz"),), typ="article"):
    return {"id": f"https://openalex.org/{wid}", "doi": f"https://doi.org/10.1/{wid}", "title": title,
            "publication_date": d, "type": typ,
            "primary_location": {"source": {"id": f"https://openalex.org/{src}", "display_name": src_name}},
            "authorships": [{"author": {"id": f"https://openalex.org/{a}", "display_name": n}} for a, n in authors]}


def works(*raws):
    return {w.id: w for w in (parse_work(r) for r in raws)}


def sub(*follows):
    return Subscriber("u1", "u1@example.org", "tok", None, list(follows))


POETICS = Follow(1, "source", "S98355519", "Poetics", True)
POETICS_NEW = Follow(1, "source", "S98355519", "Poetics", False)
ANA = Follow(2, "author", "A1", "Ana Ruiz", True)


def test_parse_work_short_ids_and_authors():
    w = parse_work(raw("W1", "T", "2026-11-25", authors=(("A1", "Ana"), ("A2", "Bo"), ("A3", "Cy"), ("A4", "Di"))))
    assert w.id == "W1" and w.source_id == "S98355519" and w.author_ids == {"A1", "A2", "A3", "A4"}
    assert w.author_line() == "Ana, Bo, Cy et al."


def test_new_items_only_and_paratext_marked_seen_but_hidden():
    ws = works(raw("W1", "Old sent", "2026-11-20"), raw("W2", "New", "2026-10-01"),
               raw("W3", "Editorial Board", "2026-11-28", typ="paratext"))
    d = digest.build_digest(sub(POETICS), ws, {"W1"}, TODAY)
    assert [w.id for w in d.by_journal["Poetics"]] == ["W2"]   # late-indexed old issue date still comes through
    assert set(d.seen) == {"W2", "W3"}
    assert d.newly_initialized == []


def test_first_run_only_recent_but_marks_backlog_seen():
    ws = works(raw("W1", "Recent", "2026-11-26"), raw("W2", "Future issue", "2027-01-01"),
               raw("W3", "Back issue", "2026-10-01"))
    d = digest.build_digest(sub(POETICS_NEW), ws, set(), TODAY)
    assert {w.id for w in d.by_journal["Poetics"]} == {"W1", "W2"}
    assert set(d.seen) == {"W1", "W2", "W3"}
    assert d.newly_initialized == [1]


def test_author_works_elsewhere_go_to_author_section_and_journal_wins_overlap():
    ws = works(raw("W1", "In Poetics by Ana", "2026-11-26"),
               raw("W2", "Ana in ASR", "2026-11-26", src="S157620343", src_name="American Sociological Review"),
               raw("W3", "Unrelated", "2026-11-26", src="S1", src_name="Other", authors=(("A9", "Zed"),)))
    d = digest.build_digest(sub(POETICS, ANA), ws, set(), TODAY)
    assert [w.id for w in d.by_journal["Poetics"]] == ["W1"]
    assert [w.id for w in d.by_author["Ana Ruiz"]] == ["W2"]
    assert d.count == 2 and "W3" not in d.seen


def test_render_escapes_and_links():
    ws = works(raw("W1", "<script>x</script> & culture", "2026-11-26"))
    d = digest.build_digest(sub(POETICS, ANA), ws, set(), TODAY)
    h = digest.render_html(d, TODAY, "https://site.example/")
    assert "<script>x" not in h and "&lt;script&gt;" in h
    assert "https://doi.org/10.1/W1" in h and "unsubscribe.html?token=tok" in h
    assert "<b>Ana Ruiz</b>" in h   # followed author highlighted
    assert digest.subject(d, TODAY) == "Journal digest, week of November 30, 2026: 1 new article"


class FakeResp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def get(self, url, params=None, timeout=None):
        self.calls.append(dict(params))
        return self.pages.pop(0)


def test_openalex_batches_or_filters_paginates_and_retries():
    pages = [FakeResp({}, 429),
             FakeResp({"results": [raw("W1", "a", "2026-11-26")], "meta": {"next_cursor": "c2"}}),
             FakeResp({"results": [raw("W2", "b", "2026-11-25")], "meta": {"next_cursor": None}}),
             FakeResp({"results": [], "meta": {"next_cursor": None}})]
    s = FakeSession(pages)
    oa = OpenAlex(mailto="me@x.org", session=s, sleep=lambda _: None)
    got = oa.recent_works({"S2", "S1"}, {"A1"}, date(2026, 9, 1))
    assert set(got) == {"W1", "W2"}
    assert s.calls[1]["filter"] == "primary_location.source.id:S1|S2,from_publication_date:2026-09-01"
    assert s.calls[2]["cursor"] == "c2"
    assert s.calls[3]["filter"].startswith("authorships.author.id:A1,")
    assert all(c["mailto"] == "me@x.org" for c in s.calls)


def test_local_store_round_trip(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"users": [{"email": "a@x.org", "follows": [
        {"kind": "source", "openalex_id": "S98355519", "display_name": "Poetics"}]}]}))
    st = LocalStore(p)
    s = st.subscribers()[0]
    assert not s.follows[0].initialized
    st.record(s.user_id, ["W1"], [s.follows[0].id], datetime(2026, 11, 30, tzinfo=timezone.utc))
    st2 = LocalStore(p)
    assert st2.sent_ids("a@x.org", datetime.now(timezone.utc)) == {"W1"}
    assert st2.subscribers()[0].follows[0].initialized
