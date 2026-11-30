// Public settings for the website. Both values are safe to publish: the anon key only allows what
// the row-level security rules in supabase/schema.sql permit (each person edits their own list).
// Find them in Supabase: Project Settings > API.
window.DIGEST_CONFIG = {
  supabaseUrl: "https://YOUR-PROJECT.supabase.co",
  supabaseAnonKey: "YOUR-ANON-KEY",
  // Sent to OpenAlex with searches so they use the faster "polite pool". Optional.
  openalexMailto: "",
  // Shown on the page; match the schedule in .github/workflows/digest.yml.
  scheduleText: "Mondays around 6:40 AM Eastern"
};
