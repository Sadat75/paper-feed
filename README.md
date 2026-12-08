<p align="center">
  <img src="social-preview.png" alt="radar human sensing paper feed" width="900">
</p>

<p align="center">
  <a href="https://sadat75.github.io/paper-feed/">Live feed</a> ·
  <a href="#set-it-up-about-15-minutes">Set it up</a> ·
  <a href="#change-what-it-tracks">Change what it tracks</a>
</p>

# paper feed: radar human sensing

A daily-updated, self-hosted feed of new papers on **radar-based 3D human pose estimation and 3D body shape
reconstruction**, using mmWave / FMCW, UWB, through-wall and other radars. It also covers radar human sensing more
broadly: activity, gesture, gait, fall detection, tracking and in-cabin occupant sensing. It runs entirely on
GitHub for free. A GitHub Actions job collects papers every morning, and GitHub Pages serves the page.

Live: https://sadat75.github.io/paper-feed/

Built on [s-masif/paper-feed](https://github.com/s-masif/paper-feed) by S M Asiful Huda, a federated learning
feed, adapted here to radar human sensing.

## Features

**Tabs, by where a paper appears**

| Tab | What it shows | Kept for |
|---|---|---|
| Preprints | arXiv preprints on the topic | 12 months (a published preprint moves to its venue's tab) |
| IEEE journals | IEEE Transactions, Journals and Letters (T-RS, TAES, TMC, TGRS, Sensors J., IoT-J...), early access included; IEEE Access left out | 3 years |
| Conferences | CVPR, ICCV, ECCV, WACV, 3DV, ACM MM, NeurIPS, ICML, ICLR, AAAI, IJCAI, MobiCom, MobiSys, SenSys, IMWUT/UbiComp, IPSN, INFOCOM, NSDI, PerCom, CHI, UIST, IEEE RadarConf, EuRAD, IEEE RADAR, ICASSP, ICRA, IROS | the last 3 years (this one included) |
| Key venues | the papers above from **CVPR, NeurIPS, ICML, IEEE Radar Conference and IEEE Transactions on Radar Systems**, together | 3 years |
| ★ Saved | papers you starred | until you remove them |

**On the page**

- **Pose & body shape only** switch (3D pose, skeletons, keypoints, SMPL / body meshes, body shape). It works on
  every tab and is remembered between visits.
- **Venue chips** (CVPR, RadarConf, IEEE T-RS...) with paper counts on the Conferences and Key venues tabs.
- **New since your last visit**: papers added since you last looked are marked, with a switch to show only those.
- **☆ Save** keeps a paper in your browser, even after it leaves the feed.
- **Cite** copies a BibTeX entry. **Abs** opens the full abstract. There are links to arXiv, OpenReview, the
  publisher and the PDF where available.
- Preprints show the authors' notes such as "Accepted at CVPR 2027". A preprint moves to its venue's tab once the
  published version is found, and the same paper from several sources appears once.
- An **RSS feed for every tab** (`feed/<tab>.xml`), so you can follow a tab in a feed reader or an email digest.
- A search box (`/` or Ctrl+K), and light/dark mode shared with sadat75.github.io: the 🌙 button sets both.

## What counts as on topic

A paper is kept when its title or abstract mentions **a radar** (radar, mmWave, millimeter-wave, FMCW, UWB /
ultra-wideband, impulse radio, micro-Doppler, range-Doppler, through-wall, sub-THz, RF/radio signals) **and human
sensing**. Human sensing means human pose, mesh, body or shape, SMPL, skeletons, gestures, gait, fall detection,
activity or action recognition, person or people tracking, occupant or in-cabin sensing, or a pose / mesh /
keypoint word next to a word for people. It is dropped when:

- it is about WiFi / CSI / RFID sensing with no radar in it;
- its title is about something else that mentions people: beam tracking or blockage in mmWave networks, channel
  estimation, weather radar, radar odometry or SLAM.

All of this is in `is_topic()` at the top of `fetch.py`.

## Where the papers come from

| Source | Used for | Account needed | Cost |
|---|---|---|---|
| [arXiv API](https://info.arxiv.org/help/api/) | Preprints | none | free |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) | IEEE journal papers the day they are registered; conference papers (CVPR, RadarConf, ICASSP...) | none (an email address is optional) | free |
| [OpenAlex](https://openalex.org) | IEEE journals, IMWUT, and abstracts for conference papers | free API key | a few cents a day at most, well inside the free $1/day |
| [OpenReview](https://openreview.net) | NeurIPS, ICML, ICLR, with abstracts | free account | free |
| [dblp](https://dblp.org) (SPARQL service) | conference papers: titles, authors, DOIs | none | free |
| [IEEE Xplore API](https://developer.ieee.org) | switched off by default (`IEEE_XPLORE_ENABLED`), as in the original | free key | free |

Every source is optional except arXiv. If a key is missing or a service is down, the run says so in its log, the
page shows a short "Not updating: ..." note, and the run carries on with the other sources. dblp's service often
can't be reached from GitHub. Crossref covers the same conferences, so that note about dblp is usually harmless.

## Set it up (about 15 minutes)

1. **Create the repository.** On GitHub, create a new **public** repository named `paper-feed` (GitHub Pages on
   private repositories needs a paid plan). Upload every file from this folder, keeping the hidden
   `.github/workflows/update.yml`. In the web uploader, drag in the whole folder contents, or push with git:
   ```bash
   cd paper-feed
   git init -b main && git add . && git commit -m "Radar human sensing paper feed"
   git remote add origin https://github.com/sadat75/paper-feed.git
   git push -u origin main
   ```
   If you choose another name, change `SITE_URL` near the top of `fetch.py` to match.
2. **Let the workflow save its results.** Settings → Actions → General → Workflow permissions → choose
   **Read and write permissions** and save.
3. **Add your keys** under Settings → Secrets and variables → Actions → New repository secret. All of them are
   optional, but the OpenAlex key unlocks the IEEE journals tab, IMWUT and most conference abstracts:

   | Secret name | What to put in it |
   |---|---|
   | `OPENALEX_API_KEY` | a free key from https://openalex.org/settings/api (**recommended**) |
   | `OPENREVIEW_USERNAME` | the email of a (free) openreview.net account, for NeurIPS / ICML / ICLR with abstracts |
   | `OPENREVIEW_PASSWORD` | that account's password (a separate account just for this is fine) |
   | `CROSSREF_MAILTO` | your email address: Crossref then serves the feed from its faster "polite" pool |
   | `IEEE_API_KEY` | not needed while `IEEE_XPLORE_ENABLED = False` |

4. **Run it once.** Actions tab → **Update paper feed** → **Run workflow**. The first run looks back 3 years, so
   it takes longer than later runs (up to about 15–20 minutes). It creates `papers.json` and the `feed/` folder.
5. **Turn on the page.** Settings → Pages → Source: **Deploy from a branch**, branch `main`, folder `/ (root)`.
   The feed appears at `https://sadat75.github.io/paper-feed/` within a couple of minutes.
6. **Optional:** add a "Paper feed" link to the nav of your site (`index.html` of sadat75.github.io):
   `<a href="/paper-feed/">Paper feed</a>`.

After that it **updates itself every day** at 06:17 UTC, with a backup run at 18:17 UTC that only does anything if
the morning run failed. You can also run it by hand from the Actions tab at any time. For weekly updates instead,
change the first `cron` line in `.github/workflows/update.yml` to `"17 6 * * 1"` (Mondays).

Note: GitHub pauses scheduled workflows in a repository with no activity for 60 days. The feed's own daily commits
count as activity, so this only happens if the runs stop for another reason. If it does, re-enable the workflow
from the Actions tab.

## Change what it tracks

Everything about *what* is tracked is at the top of `fetch.py`, and everything about *how it looks* is in
`index.html`.

### Topic (`fetch.py`)

| Setting | What it does |
|---|---|
| `RADAR_RE` | what counts as a radar |
| `HUMAN_RE` | what counts as human sensing (phrases that are enough on their own) |
| `POSE_WORD_RE` + `PEOPLE_RE` | a pose / mesh / keypoint word, accepted when a word for people is also there |
| `WIFI_RE`, `STRONG_RADAR_RE` | WiFi / CSI papers are dropped unless they also mention a real radar |
| `NOT_TOPIC_RE` | titles to exclude even though they match |
| `POSE_RE` | what the "Pose & body shape only" switch shows |
| `RADAR_TERMS`, `HUMAN_TERMS`, `POSE_TERMS`, `ARXIV_QUERIES` | the arXiv searches, and how many of the newest results each reads per run |
| `OPENALEX_SEARCH_WORDS`, `CROSSREF_QUERY`, `DBLP_TITLE_REGEX` | the words that find candidates at OpenAlex, Crossref and dblp; `is_topic` then decides |
| `KEEP_DAYS`, `CONF_YEARS` | how long each tab keeps papers (1 year for preprints, 3 years for journals and conferences) |

For example, to also keep WiFi sensing papers, delete the two lines that use `WIFI_RE` in `is_topic`. To track
only pose and body shape, shrink `HUMAN_RE` to its pose, mesh and SMPL phrases.

### Venues (`fetch.py`)

- `KEY_VENUES`: the Key venues tab, as (label, pattern). Add `("IMWUT", r"^IMWUT$")` or
  `("IEEE TAES", r"aerospace and electronic systems")` to include them.
- `DBLP_VENUES` and `CROSSREF_CONFS`: the conferences, as found on dblp (`conf/cvpr` is
  https://dblp.org/db/conf/cvpr/) and as Crossref names their proceedings. The log shows how many papers each
  venue gave.
- `OPENREVIEW_CONFS`: conferences read from OpenReview, with abstracts.
- `CONF_JOURNALS`: journals that publish conference papers (IMWUT for UbiComp), read from OpenAlex.
- `IEEE_TX_RE`: which IEEE journals count. IEEE Access is left out; the comment above it says how to include it.

### The page (`index.html`)

- The top bar (`<nav>`), the title and description, and the footer.
- `TAB_INFO` in the script: the text shown under each tab. Keep it in line with your settings in `fetch.py`.
- Colours: `--theme` and the rest of the palette at the top of the `<style>` block, copied from sadat75.github.io.

After changing `fetch.py`, run the workflow by hand to see the result straight away. To start completely fresh,
delete `papers.json` and the `feed/` folder before running.

## How it works

- `fetch.py` runs in GitHub Actions (`.github/workflows/update.yml`), merges papers from all sources, and writes:
  - `papers.json`: its full memory between runs (all papers plus what it has already checked). The page never
    downloads it.
  - `feed/meta.json`: the update time and per-tab counts.
  - `feed/<tab>.json` (papers with a short preview), `feed/<tab>-abs.json` (full abstracts, loaded in the
    background) and `feed/<tab>.xml` (RSS).
  - the first papers of the opening tab, inside the `<script id="boot">` element of `index.html`. Every run
    changes that line, so pull the latest version before editing `index.html` yourself.
- **Candidates without an abstract**: dblp and some Crossref records have no abstract. A paper with a radar title is
  kept aside for up to 60 days (`PENDING_DAYS`) while OpenAlex is asked for its abstract once a week. Then
  `is_topic` decides on the title and the abstract together.
- **Duplicates**: papers are merged when they share a DOI or have the same title (ignoring case and punctuation).
  The published version decides the tab and the date.

## Troubleshooting

Open the latest run under the Actions tab and read the `Run python fetch.py` step.

| Log line | Meaning |
|---|---|
| `dblp SPARQL failed (...)` | dblp's service was unreachable; Crossref still finds the conference papers, and dblp is tried again next run |
| `OpenReview <conf> <year>: 0 accepted` | that conference hasn't published its accepted papers yet; it is checked again every run |
| `OPENALEX_API_KEY not set` | add the secret; without it the IEEE journals tab only has what Crossref finds |
| `Journal not found in OpenAlex, skipped: ...` | a name in `CONF_JOURNALS` doesn't match OpenAlex's spelling |
| a tab says its file isn't there | the workflow hasn't run since setup, or Pages hasn't redeployed yet |

If the page looks out of date after a run, wait a minute for Pages and reload with Ctrl+Shift+R.
