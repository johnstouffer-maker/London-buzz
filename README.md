# London buzz

**Event-based since 2026-12-13.** The app ranks *events* (something happening in a borough,
with locals reacting) rather than articles: local social voices lead, news confirms,
each borough is scored against its own normal for that hour and day of the week, physical
sensors corroborate, and the page shows a London map with pins (size = buzz, colour =
confidence). Alerts fire once, when an event or borough first crosses its threshold.

Step 3 of the news app concept: an hourly proof of concept for London, in English.
Every hour it pulls London news and public posts, groups them into stories, ranks them
by **buzz**, and ranks sources on each **factuality pillar** separately. It writes a static
page and sends a push alert (ntfy) when London or a story spikes. No globe yet.

Standard-library Python only. No paid services, no AI calls.

## What runs each hour

| Step | How |
|---|---|
| Collect | GDELT raw 15-minute GKG files (English articles whose places include London, with titles and images; the DOC API is only a fallback because it rate-limits GitHub), 25 RSS feeds (London outlets, borough papers, and national ones filtered to London), 4 public Telegram channels via their free web preview (posts mentioning London; each channel is scored as its own source), Bluesky search, Mastodon `#london` on 4 instances |
| Group | Items sharing names and keywords within 48 h become one story. Syndicated copies (same headline words) count once |
| Buzz | Weighted z-score of outlets (0.35), distinct social voices (0.30), spread across platforms and local/national (0.20) and velocity (0.15), last 3 h vs a 7-day baseline. Until ~200 story-hours exist it uses fixed priors |
| Alerts | London's overall volume z ≥ 3 vs its weekly hourly average (GDELT), or a story buzz ≥ 4 with at least 3 independent outlets. Max 3 per run, once per story |
| Pillar 1, internal consistency | Headline numbers (dead, injured, arrested, evacuated, homes...) vs the summary's numbers for the same thing. "Toll rose to" style updates are not conflicts |
| Pillar 2, alignment with known facts | (a) Each outlet's final number vs the median of ≥2 other independent outlets. (b) Google Fact Check (ClaimReview) matches; repeating a claim rated false counts double |
| Pillar 3, longitudinal | Of corroborated stories carried mostly by the *other* side's outlets, what share did this outlet also report, compared with its own side's stories? Centre outlets: balance between both. Scores after 5 stories per side; uses 30 days |

Scores are 0 to 100 lower confidence bounds, so a source with little data starts low and says "thin data".
Outlet leans in `buzz/config.py` are rough starting labels from public-perception surveys; edit them freely.
They decide which stories count as "the other side's" for pillar 3 and nothing else.

## Hardening against gaming

| Idea | What runs | Limits |
|---|---|---|
| 1. Independent witnesses, not volume | Items are clustered by owner group (`owner` in `config.py`), near-identical wording (shared 3-word sequences) and author. Each cluster counts once, for buzz, alerts, the "confirmed by N" label and pillar 2 | Owner groups are hand-labelled; unknown GDELT domains each count as their own owner |
| 2. Trust is slow to earn | Configured outlets start at 0.5, unknown domains at 0.15, and both rise with days seen over 60 days. Social accounts start from platform account age (under 30 days: near zero) | Outlet domain age isn't checked (needs WHOIS) |
| 3. Physical reality | TfL line status, Environment Agency flood alerts, Met Office warnings, USGS quakes, all keyless. Transport, flood, weather and quake stories get matched / no match | No free physical feed for crime or protests |
| 3b. Photo provenance | Image URLs are stored (never the images). Each run downloads up to 15 photos from the top stories and checks: C2PA content credentials (valid / invalid / signer), a perceptual fingerprint that flags a photo first seen in another story over a day earlier, and EXIF camera date and GPS. Warnings lower a story's confidence | Most photos carry no credentials or EXIF (platforms strip them); reuse detection only knows photos this app has seen |
| 3c. Satellite fires | NASA FIRMS VIIRS hotspots over Greater London in the last 24 h for fire stories (`NASA_FIRMS_KEY` secret) | Building fires are often too small or brief for satellites, so "no match" is weak evidence |
| 4. Claims locked, scored after settling | Every number goes into a hash-chained ledger (`claims/`) with its time. Pillar 2 scores claims only after a story has been quiet 48 h, against the trust-weighted settled value | Settled value is still what independent outlets ended up saying, not ground truth |
| 5. Secret, rotating rules | `RULES_SEED` secret drives daily +-15% threshold jitter, the pillar 3 sample and which outlets get random full-article audits. Pillar 3 jumps and volume surges get a "watch" flag | The code is public, so only the seed is secret |
| 6. AI only compares text | No AI at all yet: comparison is rule-based shingles | A cheap model could later spot paraphrased copies; it would stay comparison-only |
| 7. Show uncertainty | Each story says "unconfirmed / partly confirmed / confirmed by N independent outlets", notes collapsed copies and coordination, and pillar scores show a range | |

## Known limits (honest list)

- Feeds give a headline and a summary, not the full article, so pillar 1 and 2a only see a few numbers per article. Most sources will show "thin data" for days.
- Pillar 3 measures *coverage* of the other side's corroborated stories, a proxy for "reports inconvenient facts". It can't tell yet whether the facts in those stories are framed fairly.
- Grouping is keyword-based and will sometimes merge or split stories.
- Social posts mentioning "London" are noisy; the local-voice score (first-hand phrases, borough names, London in bio) ranks them but doesn't filter them out.
- Telegram channels are a deliberate mix, including partisan ones; the pillars, not the list, are meant to sink propaganda. Edit `TELEGRAM_CHANNELS` in `config.py`.
- The data branch is a single force-pushed commit: no history of past states.

## Setup (about 15 minutes)

1. Create a **public** GitHub repo (Actions minutes and Pages are free for public repos) and push this folder to `main`.
2. Settings → Pages → Source: **GitHub Actions**.
3. Settings → Secrets and variables → Actions → New repository secret:
   - `NTFY_TOPIC`: a hard-to-guess name such as `london-buzz-` plus random letters. Install the ntfy app on your phone and subscribe to that topic. No account needed.
   - `BSKY_HANDLE` and `BSKY_APP_PASSWORD` (recommended): Bluesky search needs a login. Bluesky → Settings → Privacy and security → App passwords.
   - `RULES_SEED`: any long random text. Keeps the daily threshold jitter and audit picks secret.
   - `FACTCHECK_API_KEY` (optional, for pillar 2b): a free Google Cloud API key with the Fact Check Tools API enabled.
4. Actions → hourly → **Run workflow** once. The page appears at `https://<you>.github.io/<repo>/`.

## Run it on your own computer

```
python3 -m unittest discover -s tests -t .      # offline tests
python3 -m buzz.run --data data --no-alerts      # one live run; open data/docs/index.html
```
Set `NTFY_TOPIC`, `BSKY_HANDLE`, `BSKY_APP_PASSWORD`, `FACTCHECK_API_KEY` as environment variables to use them locally.

## Files

- `buzz/config.py`: feeds, outlet leans, weights, thresholds
- `buzz/sources.py`: fetchers (each failure is shown on the page, never fatal)
- `buzz/text.py`: keywords, numeric claims, local-voice score
- `buzz/pipeline.py`: grouping, buzz, pillars
- `buzz/site.py`: the page
- `buzz/run.py`: one hourly run
- `buzz/witness.py`: independent-witness clustering and trust; `buzz/rules.py`: secret rotating rules; `buzz/physical.py`: physical feeds
- data branch: `claims/` (hash-chained claim ledger), `state.json`, `items/` (raw daily items; social kept 30 days), `snapshots/` (buzz baseline), `story_log/` (closed stories, used by pillars), `docs/` (the page and `latest.json`)
