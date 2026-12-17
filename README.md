# Job Tracker

Daily tracker for NHS and private-sector laboratory, pharmacy and science roles near Leeds (LS14).

- **Dashboard:** https://monsterrooster.github.io/job-tracker/ (add it to your phone's home screen)
- **Daily check:** `.github/workflows/daily.yml` runs `collect.py` at 08:00 UTC. It reads the NHS Jobs feed and Labcorp careers, merges `private_leads.json`, scores each role, and writes `docs/jobs.json`.
- **Alerts:** new Strong or Good roles that are permanent (or contract not stated) open a GitHub issue, which GitHub emails to the repository owner.
- **Run it now:** Actions tab → Daily job check → Run workflow.
- **Add private roles:** edit `private_leads.json` (same format as existing entries).

Distances are straight-line miles. Fit ratings are a quick guide from job titles; always read the person specification.
