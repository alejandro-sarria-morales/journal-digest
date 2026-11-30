# Journal Digest

A Monday-morning email with the new articles from the journals and authors you follow, built on [OpenAlex](https://openalex.org). Anyone you share the site with can sign in, pick their own journals and authors, and set where their digest goes.

- **Website** (`docs/`): static page on GitHub Pages. Email-link sign-in, journal and author search, pause, unsubscribe.
- **Database** (`supabase/`): Supabase Postgres. Each person can read and edit only their own rows.
- **Weekly job** (`digest/`): Python on GitHub Actions, Mondays 6:40 AM New York time. Queries OpenAlex once for everyone's journals and authors, then emails each person what they have not seen yet, via Resend.

Everything runs on free tiers at this scale.

## How "new" is decided

Each week the job pulls everything OpenAlex has from the followed journals and authors with a publication date in the last 90 days, including future issue dates. It sends what each person has not been sent before, and records it. So an article indexed late, or stamped with next month's issue date, arrives once, in the week it shows up. A newly added journal or author starts with the past week's articles instead of a backlog. Editorial-board and cover pages are skipped.

## Setup (about 45 minutes, once)

### 1. GitHub
1. Push this folder to a new GitHub repository.
2. **Settings → Pages**: deploy from branch `main`, folder `/docs`. Note the URL, e.g. `https://<you>.github.io/journal-digest/`.

### 2. Resend (sends the digests)
1. Sign up at resend.com and create an API key.
2. **Add a domain you control** and add the DNS records it shows. Without a verified domain, Resend only delivers to your own address, which is fine for testing but not for sharing. A cheap domain (about $10 a year) is enough; you cannot use a `duke.edu` address as the sender.
3. Your sender will be something like `Journal Digest <digest@yourdomain.org>`.

### 3. Supabase (accounts and lists)
1. Create a project at supabase.com.
2. **SQL Editor**: paste and run `supabase/schema.sql`.
3. **Authentication → URL Configuration**: set *Site URL* to your Pages URL and add it under *Redirect URLs*.
4. **Authentication → Emails → SMTP Settings**: turn on custom SMTP with Resend (host `smtp.resend.com`, port 465, user `resend`, password = your Resend API key, sender = your Resend address). Supabase's built-in mailer allows only a few sign-in emails per hour.
5. **Project Settings → API**: copy the *Project URL*, the *anon* key and the *service_role* key.

### 4. Connect the pieces
1. Edit `docs/config.js`: Project URL and **anon** key (both safe to publish). Commit and push.
2. GitHub **Settings → Secrets and variables → Actions**:
   - Secrets: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (keep this one private), `RESEND_API_KEY`, `FROM_EMAIL` (e.g. `Journal Digest <digest@yourdomain.org>`), `OPENALEX_EMAIL` (your email, for OpenAlex's faster pool), optionally `OPENALEX_API_KEY`.
   - Variable: `SITE_URL` = your Pages URL.

### 5. Try it
1. Open the site, sign in, and add a journal or two. To copy over the original 11 journals, edit the email in `supabase/seed_my_journals.sql` and run it in the SQL Editor.
2. **Actions → Weekly digest → Run workflow** with *Dry run* checked. Download `digest-previews` from the run page to see each email. Nothing is sent or recorded.
3. Run it again with *Dry run* unchecked to send for real. From then on it runs every Monday by itself.

## Running locally

```bash
pip install -r digest/requirements.txt
cp digest/local_example.json local.json        # edit the email and follows
python digest/digest.py --local local.json --dry-run    # previews in out/
pytest -q
```

## Changing things
- **Schedule**: the cron lines in `.github/workflows/digest.yml` and the hour check in `digest.py` (`--scheduled`).
- **Window for a new follow**: `--first-run-days` (default 7). **Lookback**: `--lookback-days` (default 90).
- **Empty weeks**: by default nobody is emailed when nothing is new; add `--send-empty` to the workflow to change that.
- **Email look**: `render_html` in `digest/digest.py`.
