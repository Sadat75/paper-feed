"""Fetch new papers on radar-based human sensing (3D human pose estimation, body shape and mesh reconstruction,
activity, gesture and tracking with mmWave / FMCW, UWB and other radars), merge duplicates, and write
papers.json (the fetcher's full state) plus the small files in feed/ that the web page loads.

Tabs on the page, and where their papers come from:
  preprint  arXiv preprints (arXiv API, free)
  ieee      papers in IEEE journals: Transactions, Journals and Letters (OpenAlex and Crossref)
  conf      papers at vision, ML, mobile-sensing, radar and signal-processing conferences (OpenReview for
            NeurIPS/ICML/ICLR, dblp and Crossref for the rest, IMWUT from OpenAlex; abstracts filled in from
            OpenAlex by DOI)
  key       a view of the papers above that appeared in your key venues (KEY_VENUES): CVPR, NeurIPS, ICML,
            IEEE Radar Conference and IEEE Transactions on Radar Systems
Based on https://github.com/s-masif/paper-feed (federated learning feed by S M Asiful Huda).
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from xml.sax.saxutils import escape

SITE_URL = "https://sadat75.github.io/paper-feed/"   # change if you name the repository differently
USER_AGENT = {"User-Agent": f"paper-feed/2.0 (+{SITE_URL})"}

# ---------------------------------------------------------------------------------------------------------
# What to track
# ---------------------------------------------------------------------------------------------------------
# A paper is on topic when its title or abstract mentions a radar (RADAR_RE) AND human sensing (HUMAN_RE, or a
# pose/mesh/shape word next to a word for people), and its title is not about something else (NOT_TOPIC_RE).
RADAR_RE = re.compile(
    r"\bradars?\b|\bmm-?waves?\b|millimet(?:er|re)[- ]?waves?|\bfmcw\b|frequency[- ]modulated continuous[- ]wave"
    r"|\buwb\b|\bir-uwb\b|ultra[- ]?wide[- ]?band|impulse[- ]radio|micro-?doppler|range[- ]doppler|doppler radar"
    r"|through[- ](?:the[- ])?wall|sub-?thz|terahertz (?:radar|sensing|imaging)|\brf (?:signals?|sensing)\b"
    r"|radio (?:frequency )?signals?|\bmimo radar|point clouds? (?:from|of) (?:a |the )?radar", re.I)
# Words that make a radar paper "strongly" radar; a paper on WiFi/CSI without one of these is left out.
STRONG_RADAR_RE = re.compile(r"\bradars?\b|\bmm-?wave|millimet(?:er|re)[- ]?wave|\bfmcw\b|\buwb\b|ultra[- ]?wide[- ]?band"
                             r"|micro-?doppler|impulse[- ]radio|frequency[- ]modulated continuous", re.I)
WIFI_RE = re.compile(r"wi-?fi\b|channel state information|\bcsi\b|\brfid\b", re.I)
HUMAN_RE = re.compile(
    r"\bsmpl|skeleton|human (?:pose|poses|mesh|body|bodies|shape|motion|activit|action|sensing|detection"
    r"|tracking|identification|silhouette|imaging|localization|reconstruction|presence|posture|gait|subjects?)"
    r"|body (?:pose|mesh|shape|reconstruction|motion|joints?|posture|model)|(?:3d|multi-person|whole-body) human"
    r"|pose estimation of (?:humans|people|persons)|hand (?:pose|gestures?|tracking)|gestures?\b|\bgait\b"
    r"|fall detection|activity recognition|action recognition|people counting|person (?:identification"
    r"|re-?identification|detection|tracking|localization)|people (?:detection|tracking|localization)"
    r"|multi-?person|occupan(?:t|ts|cy) (?:detection|monitoring|classification|sensing)|in-cabin|in-vehicle occupant"
    r"|driver monitoring|child presence|posture|sign language|motion capture|\bavatars?\b|human-centric", re.I)
POSE_WORD_RE = re.compile(r"\bposes?\b|keypoints?\b|\bmesh(?:es)?\b|body shape|shape (?:estimation|reconstruction)|\bjoints?\b", re.I)
PEOPLE_RE = re.compile(r"\b(?:humans?|persons?|people|body|bodies|participants|volunteers|users' bodies)\b", re.I)
# Titles about other uses of mmWave/radar that happen to mention people (beams blocked by a person, and so on).
NOT_TOPIC_RE = re.compile(r"beam (?:training|alignment|management|selection|tracking|prediction)|blockage"
                          r"|channel (?:estimation|model)|weather radar|precipitation|ionospher|meteor"
                          r"|odometry|ego-?motion|\bslam\b|place recognition", re.I)

# The sub-topic switch on the page ("Pose & body shape only"): 3D pose, skeletons, meshes, body shape.
POSE_RE = re.compile(r"\bposes?\b|skeleton|keypoints?\b|\bsmpl|\bmesh(?:es)?\b|body shape|shape (?:estimation|reconstruction)"
                     r"|body reconstruction|human reconstruction|\bavatars?\b|joint (?:locations?|positions?|angles?)"
                     r"|motion capture", re.I)


def is_topic(text, title):
    """Radar-based human sensing? `text` is the title and abstract together."""
    if not RADAR_RE.search(text) or NOT_TOPIC_RE.search(title):
        return False
    if WIFI_RE.search(text) and not STRONG_RADAR_RE.search(text):
        return False  # WiFi / RFID sensing without a radar
    return bool(HUMAN_RE.search(text) or (POSE_WORD_RE.search(text) and PEOPLE_RE.search(text)))


def is_pose(text):
    return bool(POSE_RE.search(text))


def arxiv_any(terms):
    return "(" + " OR ".join("abs:" + t for t in terms) + ")"


RADAR_TERMS = ["radar", "mmWave", '"mm-wave"', '"millimeter wave"', '"millimeter-wave"', "FMCW", "UWB",
               '"ultra-wideband"', '"through-wall"', '"RF signals"', '"radio signals"']
HUMAN_TERMS = ["human", "pose", "skeleton", "SMPL", "mesh", "body", "gesture", "gait", "person", "people",
               "activity", "occupant", "keypoint", "posture", "fall"]
POSE_TERMS = ["pose", "skeleton", "SMPL", "mesh", "keypoint", '"body shape"', "avatar"]

# arXiv searches: (query, how many of the newest papers to read per run). Every result is then checked with
# is_topic, so the queries can be generous.
ARXIV_QUERIES = [
    (arxiv_any(RADAR_TERMS) + " AND " + arxiv_any(HUMAN_TERMS), 3000),  # about a year of matching preprints
    (arxiv_any(RADAR_TERMS) + " AND " + arxiv_any(POSE_TERMS), 1000),

]

# How long each tab keeps a paper, in days (by its publication date).
# Preprints are for staying current (a published one moves to its venue's tab); the reviewed venues keep 3 years.
KEEP_DAYS = {"preprint": 365, "preprint-pose": 365, "ieee": 3 * 365,
             "conf-journals": 3 * 365 + 30}  # how far back the CONF_JOURNALS listing (IMWUT) reads
CONF_YEARS = 3   # conference papers stay while their conference is one of the last 3 years (this one included)

# Sent to dblp (as a regular expression on titles) to find candidate conference papers; is_topic then decides,
# on the title and the abstract once OpenAlex has given it.
# (dblp's SPARQL regular expressions: keep to plain alternatives, lower case; "^mm" catches mmMesh, mmBody...)
DBLP_TITLE_REGEX = "radar|mmwave|mm-wave|millimet|fmcw|uwb|ultra-wideband|through-wall|radio signal|rf-|^mm"
# Words searched in titles and abstracts in OpenAlex (one listing each) to find IEEE journal papers.
OPENALEX_SEARCH_WORDS = ["radar", "mmwave", "millimeter-wave", "fmcw"]
# Words sent to Crossref, which ranks results by how many of them a paper matches.
CROSSREF_QUERY = "radar mmwave millimeter-wave fmcw uwb human pose mesh body shape skeleton gesture activity"

# IEEE journals tab: every IEEE journal (Transactions, Journals, Letters) except those in IEEE_SKIP_JOURNALS.
# IEEE Access is left out (very large and mostly off-topic): delete "(?!access\b)" to include it.
IEEE_TX_RE = re.compile(r"^ieee(?:/[a-z]+)? (?!access\b)(?!.*\b(?:magazine|conference|symposium|proceedings)\b)", re.I)

# Key venues tab: papers from these venues, shown together. Each is (label, pattern matched against the
# conference label or the journal name).
KEY_VENUES = [
    ("CVPR", r"^CVPR$"),
    ("NeurIPS", r"^NeurIPS$"),
    ("ICML", r"^ICML$"),
    ("RadarConf", r"^RadarConf$"),
    ("IEEE T-RS", r"^IEEE Transactions on Radar Systems$"),
]

# Journals read from OpenAlex whose papers count as conference papers (IMWUT is UbiComp's journal).
# Names as OpenAlex spells them; compared without punctuation or case. A name not found is skipped with a message.
CONF_JOURNALS = {"Proceedings of the ACM on Interactive Mobile Wearable and Ubiquitous Technologies": "IMWUT"}

# Conferences read from dblp: (short name, dblp key prefix). The key prefix is how dblp files the venue's
# papers (dblp.org/db/<prefix>), so results are checked against it and nothing from another venue gets in.
DBLP_VENUES = [
    # computer vision and graphics
    ("CVPR", "conf/cvpr"), ("ICCV", "conf/iccv"), ("ECCV", "conf/eccv"), ("WACV", "conf/wacv"),
    ("3DV", "conf/3dim"), ("ACM MM", "conf/mm"),
    # machine learning and AI
    ("NeurIPS", "conf/nips"), ("ICML", "conf/icml"), ("ICLR", "conf/iclr"), ("AAAI", "conf/aaai"),
    ("IJCAI", "conf/ijcai"),
    # mobile and ubiquitous sensing, networking, HCI
    ("MobiCom", "conf/mobicom"), ("MobiSys", "conf/mobisys"), ("SenSys", "conf/sensys"), ("IPSN", "conf/ipsn"),
    ("IMWUT", "journals/imwut"), ("INFOCOM", "conf/infocom"), ("NSDI", "conf/nsdi"), ("PerCom", "conf/percom"),
    ("CHI", "conf/chi"), ("UIST", "conf/uist"),
    # radar, signal processing, robotics
    ("RadarConf", "conf/radarconf"), ("EuRAD", "conf/eurad"), ("ICASSP", "conf/icassp"),
    ("ICRA", "conf/icra"), ("IROS", "conf/iros"),
]
# Proceedings parts that aren't main-conference papers.
DBLP_SKIP_VENUE = re.compile(r"workshop|companion|findings|demo|adjunct|poster", re.I)
# dblp's search API sits behind a bot check that scripts can't pass, so dblp is read through its SPARQL service
# instead, which dblp offers as an API (robots.txt asks for 10 s between requests; this makes one a day).
DBLP_SPARQL = "https://sparql.dblp.org/sparql"

# NeurIPS, ICML and ICLR also come from OpenReview (with abstracts), when OpenReview login details are set.
OPENREVIEW_CONFS = ["NeurIPS", "ICML", "ICLR"]

# IEEE Xplore (optional): used only when an IEEE_API_KEY secret is set. It finds IEEE Transactions papers,
# early access included, the day IEEE adds them, with abstracts. If the key is missing, not yet approved or the
# API fails, the run carries on with OpenAlex alone. Each run asks only for papers inserted since the last
# successful run (minus a few days of overlap), so it uses a handful of the 200 free calls a day.
IEEE_XPLORE_ENABLED = False  # the API ignored start_date/end_date and returned nothing inserted in the last
                             # months, so it added no papers; set True to try it again if IEEE fixes that
IEEE_CONTENT_TYPES = ["Journals", "Early Access Articles"]
IEEE_MAX_PAGES = 10  # per content type, 200 records a page

# OpenAlex listings re-read RECENT_DAYS on a normal run and SWEEP_DAYS once a week (FULL_SWEEP_WEEKDAY,
# 6 = Sunday), which catches papers OpenAlex adds late. The first run reads the whole KEEP_DAYS window.
RECENT_DAYS = 45  # OpenAlex can take a few weeks to index new IEEE papers
FULL_SWEEP_WEEKDAY = 6
SWEEP_DAYS = 365   # how far back the weekly sweep reads (papers are rarely indexed more than a year late)
ABSTRACT_RETRY_DAYS = 7  # how often to ask OpenAlex again for an abstract it didn't have
PENDING_DAYS = 60        # how long a radar paper with no abstract yet waits for one before it is dropped

OUT = "papers.json"
FEED_DIR = "feed"
RSS_ITEMS = 60
PREVIEW_CHARS = 220   # the page shows two lines of preview; the full abstract is in feed/<tab>-abs.json
ABS_RECENT = 250      # full abstracts for the newest papers load with the tab; older ones (feed/<tab>-abs-older.json)
                      # only when a reader searches or opens one, which keeps the first load small
BOOT_TAB, BOOT_COUNT = "preprint", 40  # papers written straight into index.html for an instant first screen
PAGE = "index.html"
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
TODAY = date.today()


def clean(text):
    return " ".join((text or "").split())


def norm_title(title):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())


def norm_doi(doi):
    return doi.lower().removeprefix("https://doi.org/").removeprefix("http://doi.org/")


# ---------------------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------------------
openalex_calls = {"search": 0, "list": 0}  # counted so each run can report its cost


RETRY_CODES = {429, 500, 502, 503, 504}  # rate limit and server hiccups: worth trying again
RETRY_WAIT = 5                           # seconds before the first retry, doubling after that


def get(url, headers=None, tries=3):
    """Fetch a URL, retrying a rate limit or a server error a couple of times with a growing wait."""
    if "api.openalex.org" in url:
        query = urllib.parse.urlparse(url).query
        openalex_calls["search" if "search" in query else "list"] += 1
    req = urllib.request.Request(url, headers={**USER_AGENT, **(headers or {})})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_CODES or attempt == tries - 1:
                raise
            wait = RETRY_WAIT * 2 ** attempt
            print(f"  {urllib.parse.urlparse(url).netloc} returned {e.code}; retrying in {wait}s")
        except urllib.error.URLError:
            if attempt == tries - 1:
                raise
            wait = RETRY_WAIT * 2 ** attempt
            print(f"  {urllib.parse.urlparse(url).netloc} did not answer; retrying in {wait}s")
        time.sleep(wait)


health = {}  # source -> how it went this run, written to feed/meta.json so the page can show it


def note(source, ok, detail=""):
    health[source] = {"ok": bool(ok), "detail": detail}


# ---------------------------------------------------------------------------------------------------------
# arXiv
# ---------------------------------------------------------------------------------------------------------
ACCEPTED_RE = re.compile(r"\b(accepted|to appear|published|camera[- ]ready|presented)\b[^.;\n]*", re.I)


ARXIV_PAGE = 500  # results per arXiv request; a query reads pages until it has max_results or runs out


def fetch_arxiv(query, max_results):
    """The newest max_results preprints for a query, a page at a time (arXiv asks for 3 s between requests)."""
    papers = []
    for start in range(0, max_results, ARXIV_PAGE):
        if start:
            time.sleep(3)
        page = fetch_arxiv_page(query, start, min(ARXIV_PAGE, max_results - start))
        papers += page
        if len(page) < min(ARXIV_PAGE, max_results - start):
            break
    return papers


def fetch_arxiv_page(query, start, count):
    params = urllib.parse.urlencode({
        "search_query": query, "sortBy": "submittedDate",
        "sortOrder": "descending", "start": start, "max_results": count,
    })
    root = ET.fromstring(get("http://export.arxiv.org/api/query?" + params))
    papers = []
    for e in root.findall("a:entry", NS):
        abs_url = e.find("a:id", NS).text.strip()
        arxiv_id = abs_url.rsplit("/abs/", 1)[-1].split("v")[0]
        links = {"arXiv": abs_url}
        pdf = next((l.get("href") for l in e.findall("a:link", NS) if l.get("title") == "pdf"), None)
        if pdf:
            links["PDF"] = pdf
        # "Accepted at AAAI 2026" or a journal reference, shown under the title of a preprint.
        journal, comment = (clean(getattr(e.find(f"arxiv:{tag}", NS), "text", "")) for tag in ("journal_ref", "comment"))
        m = ACCEPTED_RE.search(comment)
        note = journal and f"Published in {journal}" or (m and m.group(0)[:120].rstrip(" ,:")) or ""
        papers.append({
            "id": "arxiv:" + arxiv_id,
            "title": clean(e.find("a:title", NS).text),
            "authors": [a.find("a:name", NS).text for a in e.findall("a:author", NS)],
            "abstract": clean(e.find("a:summary", NS).text),
            "published": e.find("a:published", NS).text[:10],
            "date_q": DATE_DAY,
            "venue": None,
            "dois": ["10.48550/arxiv." + arxiv_id.lower()],  # arXiv's own DOI, which OpenAlex uses
            "links": links,
            **({"note": note[0].upper() + note[1:]} if note else {}),
        })
    return papers


# ---------------------------------------------------------------------------------------------------------
# OpenReview (NeurIPS, ICML, ICLR)
# ---------------------------------------------------------------------------------------------------------
OPENREVIEW_HEADERS = USER_AGENT
def openreview_login(username, password):
    """Log in to OpenReview's API (required since late 2026) and return a bearer token, or None."""
    req = urllib.request.Request("https://api2.openreview.net/login", method="POST",
                                 data=json.dumps({"id": username, "password": password}).encode(),
                                 headers={**OPENREVIEW_HEADERS, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())["token"]
    except urllib.error.HTTPError as e:
        print(f"OpenReview login failed (HTTP {e.code}): {e.read()[:200]!r}")
    except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
        print(f"OpenReview login failed ({type(e).__name__}: {e})")
    return None


def fetch_openreview(conference, year, token):
    """(matching papers, number of accepted papers) for one OpenReview conference.
    Returns None if OpenReview could not be read, so the conference is retried next run."""
    venue_id = f"{conference}.cc/{year}/Conference"
    papers, offset, limit, total = [], 0, 1000, 0
    while True:
        params = urllib.parse.urlencode({"content.venueid": venue_id, "limit": limit, "offset": offset})
        body = b""
        try:
            body = get("https://api2.openreview.net/notes?" + params,
                       {**OPENREVIEW_HEADERS, "Authorization": f"Bearer {token}"})
            notes = json.loads(body)["notes"]
        except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
            print(f"OpenReview {venue_id} failed ({type(e).__name__}: {e}); reply started with: {body[:150]!r}")
            return None
        total += len(notes)
        for n in notes:
            c = n.get("content") or {}
            val = lambda k: (c.get(k) or {}).get("value")
            title, abstract = clean(val("title")), clean(val("abstract"))
            if not title or not is_topic(title + " " + abstract, title):
                continue
            ms = n.get("pdate") or n.get("cdate")
            papers.append({
                "id": "openreview:" + n["id"],
                "title": title,
                "authors": val("authors") or [],
                "abstract": abstract,
                "published": datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat() if ms else f"{year}-01-01",
                "date_q": DATE_DAY if ms else DATE_STAMP,
                "venue": val("venue") or f"{conference} {year}",  # e.g. "ICLR 2026 Poster"
                "conf": f"{conference} {year}",
                "dois": [],
                "links": {"OpenReview": f"https://openreview.net/forum?id={n['id']}",
                          "PDF": f"https://openreview.net/pdf?id={n['id']}"},
            })
        if len(notes) < limit:
            return papers, total
        offset += limit
        time.sleep(1)  # be polite to OpenReview's free API




# ---------------------------------------------------------------------------------------------------------
# dblp (all other conferences): titles, authors and DOIs, no abstracts
# ---------------------------------------------------------------------------------------------------------
def fetch_dblp():
    """Federated learning papers (title match) from this year's and last year's editions of DBLP_VENUES,
    in one SPARQL query. Returns None if dblp's SPARQL service couldn't be read."""
    first_year = TODAY.year - (CONF_YEARS - 1)
    label_of = {f"https://dblp.org/streams/{prefix}": label for label, prefix in DBLP_VENUES}
    streams = " ".join(f"<{iri}>" for iri in label_of)
    query = f"""PREFIX dblp: <https://dblp.org/rdf/schema#>
SELECT ?pub ?title ?year ?stream ?venue ?doi ?page (GROUP_CONCAT(DISTINCT ?author; separator="|") AS ?authors)
WHERE {{
  VALUES ?stream {{ {streams} }}
  ?pub dblp:publishedInStream ?stream ;
       dblp:title ?title ;
       dblp:yearOfPublication ?year .
  FILTER(STR(?year) >= "{first_year}")
  FILTER(REGEX(LCASE(STR(?title)), "{DBLP_TITLE_REGEX}"))
  OPTIONAL {{ ?pub dblp:publishedIn ?venue }}
  OPTIONAL {{ ?pub dblp:doi ?doi }}
  OPTIONAL {{ ?pub dblp:primaryDocumentPage ?page }}
  OPTIONAL {{ ?pub dblp:hasSignature ?sig . ?sig dblp:signatureOrdinal ?ord ; dblp:signatureDblpName ?name .
             BIND(CONCAT(STR(?ord), ":", STR(?name)) AS ?author) }}
}}
GROUP BY ?pub ?title ?year ?stream ?venue ?doi ?page"""
    body = b""
    try:
        body = get(DBLP_SPARQL + "?" + urllib.parse.urlencode({"query": query}),
                   {"Accept": "application/sparql-results+json"})
        rows = json.loads(body)["results"]["bindings"]
    except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
        print(f"dblp SPARQL failed ({type(e).__name__}: {e}); reply started with: {body[:150]!r}")
        return None
    papers = {}
    for r in rows:
        val = lambda k: clean((r.get(k) or {}).get("value", ""))
        pub, title, venue = val("pub"), val("title").rstrip("."), val("venue")
        label = label_of.get(val("stream"))
        try:
            year = int(val("year")[:4])
        except ValueError:
            continue
        # Candidates only: whether a paper is on topic is decided at the end, on its title and the abstract
        # OpenAlex adds by DOI (dblp has no abstracts).
        if not label or year < first_year or DBLP_SKIP_VENUE.search(venue) or NOT_TOPIC_RE.search(title):
            continue
        if pub in papers:  # the same record on several rows (several venue names or pages)
            continue
        doi = norm_doi(val("doi")) if val("doi") else None
        signed = []
        for part in val("authors").split("|"):
            ord_, _, name = part.partition(":")
            if name:
                signed.append((int(ord_) if ord_.isdigit() else 999, re.sub(r" \d{4}$", "", name)))  # "Wei Wang 0001"
        page = val("page") if val("page").startswith("http") else None
        papers[pub] = {
            "id": doi or "dblp:" + pub.removeprefix("https://dblp.org/rec/"),
            "title": title,
            "authors": [name for _, name in sorted(signed)],
            "abstract": "",
            "published": f"{year}-01-01",
            "venue": label,
            "conf": f"{label} {year}",
            "dois": [doi] if doi else [],
            "links": {"Publisher": f"https://doi.org/{doi}" if doi else page or pub},
        }
    counts = {}
    for p in papers.values():
        counts[p["venue"]] = counts.get(p["venue"], 0) + 1
    print(f"dblp: {len(papers)} radar papers to check ({first_year}-{TODAY.year}): "
          + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    return list(papers.values())


# ---------------------------------------------------------------------------------------------------------
# IEEE Xplore (optional)
# ---------------------------------------------------------------------------------------------------------
# Crossref: where IEEE registers every paper as it publishes, months before OpenAlex lists it. Free, no key.
# Only IEEE's DOI prefix is asked for; the venue and topic filters below are the same as everywhere else.
CROSSREF_WORKS = "https://api.crossref.org/works"
CROSSREF_PREFIX = "10.1109"
CROSSREF_ROWS = 1000
# CROSSREF_QUERY (set at the top) does the matching: without it, a month of IEEE records is tens of thousands
# of papers to page through to find a handful.
CROSSREF_MAX_PAGES = 20
CROSSREF_QUIET_PAGES = 2       # results come best-match first, so stop after this many pages with no match
CROSSREF_MAILTO = os.environ.get("CROSSREF_MAILTO", "")   # optional secret: an email address puts the feed
                                                           # in Crossref's faster "polite" pool
CROSSREF_FIRST_DAYS = 3 * 365  # how far back to look the very first time
CROSSREF_OVERLAP = 2       # days of overlap on later runs, so nothing falls between two runs
CROSSREF_VERSION = 2       # raise this to make the next run re-read the whole first window (after a change
                           # to how Crossref dates are merged, say); the number is remembered in papers.json
CROSSREF_SELECT = ("DOI,title,container-title,author,issued,published,published-online,created,abstract,URL,type")
# Crossref names proceedings in full ("Proceedings of the AAAI Conference on ..."), so each conference is
# recognised by a pattern. Used when dblp cannot be reached, which is most runs.
CROSSREF_CONFS = [
    (r"computer vision and pattern recognition|\bcvpr\b", "CVPR"),
    (r"international conference on computer vision(?! and)|\biccv\b", "ICCV"),
    (r"european conference on computer vision|\beccv\b", "ECCV"),
    (r"winter conference on applications of computer vision|\bwacv\b", "WACV"),
    (r"international conference on 3d vision|\b3dv\b", "3DV"),
    (r"acm international conference on multimedia|\bacm multimedia\b", "ACM MM"),  # not ICME
    (r"\bneurips\b|neural information processing systems", "NeurIPS"),
    (r"international conference on machine learning(?! and)|\bicml\b", "ICML"),
    (r"international conference on learning representations|\biclr\b", "ICLR"),
    (r"aaai conference on artificial intelligence", "AAAI"),
    (r"international joint conference on artificial intelligence|\bijcai\b", "IJCAI"),
    (r"\bmobicom\b|mobile computing and networking", "MobiCom"),
    (r"\bmobisys\b|mobile systems, applications", "MobiSys"),
    (r"\bsensys\b|embedded networked sensor", "SenSys"),
    (r"\bipsn\b|information processing in sensor networks", "IPSN"),
    (r"\binfocom\b", "INFOCOM"),
    (r"\bnsdi\b|networked systems design and implementation", "NSDI"),
    (r"\bpercom\b|pervasive computing and communications(?! workshops)", "PerCom"),
    (r"conference on human factors in computing systems|\bchi '?\d{2}\b", "CHI"),
    (r"user interface software and technology|\buist\b", "UIST"),
    (r"ieee radar conference|\bradarconf", "RadarConf"),
    (r"european radar conference|\beurad\b", "EuRAD"),
    (r"ieee international radar conference", "IEEE RADAR"),
    (r"acoustics,? speech,? and signal processing|\bicassp\b", "ICASSP"),
    (r"international conference on robotics and automation|\bicra\b", "ICRA"),
    (r"intelligent robots and systems|\biros\b", "IROS"),
]
CROSSREF_CONF_SKIP = re.compile(r"workshop|companion|findings|demo|adjunct|poster|tutorial|doctoral|student", re.I)
VOLUME_DATE = re.compile(r"-01-01$")  # some IEEE journals stamp a whole volume with 1 January
DATE_REPAIRS_PER_RUN = 200


def date_parts(item, key):
    """The year/month/day numbers Crossref gives under `key`. Crossref sometimes fills a missing part with
    null (for example [[2026, null]]), so anything that is not a number is dropped."""
    parts = ((item.get(key) or {}).get("date-parts") or [[]])[0] or []
    return [n for n in parts if isinstance(n, int)]


def as_date(y, m=1, d=1):
    """An ISO date, or None if the numbers do not make a real one."""
    try:
        return date(y, m, d).isoformat()
    except (ValueError, TypeError):
        return None


# How much a paper's date can be trusted, kept as date_q on the paper. When two records of the same paper
# meet, the better-known date wins; between equals, the earlier.
DATE_DAY, DATE_DEPOSIT, DATE_STAMP = 3, 2, 1   # a known day; the day the publisher deposited it; a volume stamp


def date_quality(p):
    return p.get("date_q") or (DATE_DAY if p.get("date_exact") else DATE_STAMP)


def crossref_date(item):
    """(date, quality) for a Crossref record, taking the most specific day available: the online publication
    date, else a full issue date. A part-written issue date ("2026", "March 2026") is a volume stamp rather
    than a day, so the deposit date is used instead, which is about when the paper appeared."""
    for key in ("published-online", "published"):
        parts = date_parts(item, key)
        if len(parts) == 3 and as_date(*parts):
            return as_date(*parts), DATE_DAY
    issued = date_parts(item, "issued")
    # An issue date of exactly 1 January is a volume stamp even when written out in full: papers first posted
    # in November turn up "issued 2026-01-01". Only an issue date on any other day counts as a known day.
    if len(issued) == 3 and as_date(*issued) and issued[1:] != [1, 1]:
        return as_date(*issued), DATE_DAY
    created = (item.get("created") or {}).get("date-time") or ""
    if created[:10]:
        return created[:10], DATE_DEPOSIT
    if issued and as_date(*(issued + [1, 1])[:3]):
        return as_date(*(issued + [1, 1])[:3]), DATE_STAMP
    return TODAY.isoformat(), DATE_STAMP


def crossref_get(params):
    """One Crossref page. Retries once without `select` in case a field name is not accepted."""
    try:
        return json.loads(get(CROSSREF_WORKS + "?" + urllib.parse.urlencode(params)))["message"]
    except urllib.error.HTTPError as e:
        if e.code != 400 or "select" not in params:
            raise
        print("  Crossref rejected the field list; asking for whole records instead")
        return json.loads(get(CROSSREF_WORKS + "?" + urllib.parse.urlencode(
            {k: v for k, v in params.items() if k != "select"})))["message"]


def conf_of(venue, year):
    """"AAAI 2026" for a proceedings name Crossref recognises, else None."""
    if not venue or CROSSREF_CONF_SKIP.search(venue):
        return None
    label = next((name for pat, name in CROSSREF_CONFS if re.search(pat, venue, re.I)), None)
    return f"{label} {year}" if label else None


def fetch_crossref(since, conferences=False):
    """Federated learning papers Crossref indexed on or after `since`: IEEE Transactions papers, or, with
    `conferences`, papers in the proceedings of the conferences in CROSSREF_CONFS.
    Returns None if Crossref could not be read, so the run carries on with the other sources."""
    what = "proceedings-article" if conferences else "journal-article"
    where = "" if conferences else f"prefix:{CROSSREF_PREFIX},"
    papers, cursor, seen, quiet = [], "*", 0, 0
    for _ in range(CROSSREF_MAX_PAGES):
        # from-created-date, not from-index-date: "created" is when the publisher first deposited the paper,
        # which is about when it appeared. "index" only means the record was touched, so it returns years-old
        # papers whose metadata was tidied up, which is what it did before this was changed.
        params = {"filter": f"{where}type:{what},from-created-date:{since}",
                  "query.bibliographic": CROSSREF_QUERY,
                  "rows": CROSSREF_ROWS, "cursor": cursor, "select": CROSSREF_SELECT}
        if CROSSREF_MAILTO:
            params["mailto"] = CROSSREF_MAILTO
        try:
            data = crossref_get(params)
        except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
            print(f"Crossref failed ({type(e).__name__}: {e}); using the other sources")
            return None
        items = data.get("items") or []
        seen += len(items)
        before = len(papers)
        for it in items:
          try:
            title = clean(re.sub(r"<[^>]+>", "", " ".join(it.get("title") or [])))
            venue = clean((it.get("container-title") or [""])[0])
            abstract = clean(re.sub(r"<[^>]+>", "", it.get("abstract") or ""))
            # Kept: on topic, or (with no abstract to judge by) a radar title, which is decided at the end once
            # OpenAlex has given the abstract.
            if not title or not (is_topic(title + " " + abstract, title) or (not abstract and RADAR_RE.search(title))):
                continue
            if conferences and re.match(r"\s*(poster|demo|extended abstract|doctoral)\b", title, re.I):
                continue
            published, quality = crossref_date(it)
            conf_year = (date_parts(it, "issued") or [int(published[:4])])[0]
            conf = conf_of(venue, conf_year) if conferences else None
            wanted = conf is not None if conferences else bool(IEEE_TX_RE.search(venue))
            if not wanted:
                continue
            doi = norm_doi(it["DOI"])
            papers.append({
                "id": doi,
                "title": title,
                "authors": [clean(f"{a.get('given', '')} {a.get('family', '')}") for a in it.get("author") or []],
                "abstract": abstract,
                "published": published,
                "date_q": quality,
                "venue": venue,
                "dois": [doi],
                "links": {"Publisher": it.get("URL") or f"https://doi.org/{doi}"},
                **({"conf": conf, "venue": conf.rsplit(" ", 1)[0]} if conf else {}),
            })
          except (TypeError, ValueError, KeyError, IndexError, AttributeError) as e:
            print(f"  skipped a Crossref record ({type(e).__name__}: {e})")
        quiet = 0 if len(papers) > before else quiet + 1
        cursor = data.get("next-cursor")
        if not cursor or len(items) < CROSSREF_ROWS or quiet >= CROSSREF_QUIET_PAGES:
            break
        time.sleep(1)  # Crossref rate-limits callers that ask faster
    where_text = "conferences" if conferences else "IEEE journals"
    print(f"Crossref: {len(papers)} radar human-sensing candidates in {where_text} "
          f"({seen} records read, indexed since {since})")
    return papers


def repair_volume_dates(papers):
    """Papers stamped 1 January carry a volume date rather than a publication day. Ask Crossref for the real
    online date, a few each run, and mark each one checked so it is never asked about twice."""
    todo = [p for p in papers if VOLUME_DATE.search(p["published"]) and date_quality(p) < DATE_DEPOSIT
            and not p.get("date_checked") and any(d.startswith(CROSSREF_PREFIX + "/") for d in p["dois"])
            ][:DATE_REPAIRS_PER_RUN]
    fixed = 0
    for p in todo:
        doi = next(d for d in p["dois"] if d.startswith(CROSSREF_PREFIX + "/"))
        try:
            item = json.loads(get(f"{CROSSREF_WORKS}/{urllib.parse.quote(doi)}"
                                  + (f"?mailto={CROSSREF_MAILTO}" if CROSSREF_MAILTO else "")))["message"]
        except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
            print(f"Date repair stopped ({type(e).__name__}: {e}); continuing next run")
            break
        new_date, quality = crossref_date(item)
        p["date_checked"] = True  # whatever the answer, it is not asked about again
        if quality > date_quality(p):
            p["date_q"] = quality
            if new_date != p["published"]:
                p["published"] = new_date
                fixed += 1
        time.sleep(0.2)
    if todo:
        print(f"Volume dates: checked {len(todo)}, corrected {fixed}")
    return fixed


def ieee_date(a):
    """The date IEEE first put the paper online, as YYYY-MM-DD (early access date when there is one)."""
    for key in ("online_date", "insert_date", "publication_date"):
        value = clean(str(a.get(key) or ""))
        if re.fullmatch(r"\d{8}", value):
            return f"{value[:4]}-{value[4:6]}-{value[6:]}"
        for fmt in ("%d %b. %Y", "%d %B %Y", "%b. %Y", "%B %Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(value.replace("Sept.", "Sep."), fmt).date().isoformat()
            except ValueError:
                pass
    return TODAY.isoformat()


def fetch_ieee_xplore(api_key, since):
    """Federated learning papers in IEEE Transactions inserted in IEEE Xplore since `since` (a date).
    Returns None if the API can't be used (key pending or rejected, limit reached, outage)."""
    papers = []
    returned, inserts = 0, []
    for content_type in IEEE_CONTENT_TYPES:
        start = 1
        for _ in range(IEEE_MAX_PAGES):
            params = urllib.parse.urlencode({
                # start_date alone was ignored (IEEE returned papers inserted as far back as 2002), so the
                # range is sent in full and bounded by publication year as well; insert_date is then checked
                # again below, because the server-side date filter cannot be relied on.
                "apikey": api_key, "querytext": "radar", "content_type": content_type,
                "start_date": since.strftime("%Y%m%d"), "end_date": TODAY.strftime("%Y%m%d"),
                "start_year": since.year, "end_year": TODAY.year + 1,
                "max_records": 200, "start_record": start,
                "sort_field": "article_number", "sort_order": "desc", "format": "json",
            })
            try:
                data = json.loads(get("https://ieeexploreapi.ieee.org/api/v1/search/articles?" + params))
            except urllib.error.HTTPError as e:
                print(f"IEEE Xplore not available (HTTP {e.code}: {e.read()[:120]!r}); using OpenAlex only")
                return None
            except (urllib.error.URLError, json.JSONDecodeError) as e:
                print(f"IEEE Xplore failed ({type(e).__name__}: {e}); using OpenAlex only")
                return None
            articles = data.get("articles") or []
            returned += len(articles)
            since_key = since.strftime("%Y%m%d")
            for a in articles:
                insert = str(a.get("insert_date") or "")
                inserts.append(insert)
                if insert < since_key:
                    continue  # older than requested: IEEE's own date filter is not dependable
                title = clean(re.sub(r"<[^>]+>", "", a.get("title") or ""))
                venue = clean(a.get("publication_title") or "")
                abstract = clean(re.sub(r"<[^>]+>", "", a.get("abstract") or ""))
                if not title or not IEEE_TX_RE.search(venue) or not is_topic(title + " " + abstract, title):
                    continue
                doi = norm_doi(a["doi"]) if a.get("doi") else None
                links = {"Publisher": a.get("html_url") or (f"https://doi.org/{doi}" if doi else None)}
                if a.get("access_type") in ("OPEN_ACCESS", "Open Access") and a.get("pdf_url"):
                    links["PDF"] = a["pdf_url"]
                papers.append({
                    "id": doi or f"ieee:{a.get('article_number')}",
                    "title": title,
                    "authors": [x.get("full_name", "") for x in (a.get("authors") or {}).get("authors") or []],
                    "abstract": abstract,
                    "published": ieee_date(a),
                    "venue": venue,
                    "dois": [doi] if doi else [],
                    "links": {k: v for k, v in links.items() if v},
                })
            start += len(articles)
            if not articles or start > int(data.get("total_records") or 0):
                break
            time.sleep(0.2)  # the free key allows 10 calls a second
    seen = sorted(x for x in inserts if x)
    print(f"IEEE Xplore: {len(papers)} radar human-sensing papers in IEEE journals inserted since {since} "
          f"({returned} articles returned, insert_date {seen[0] if seen else '-'}..{seen[-1] if seen else '-'})")
    if seen and seen[0] < since.strftime("%Y%m%d"):
        print("  note: IEEE ignored the date filter; older papers were dropped here instead")
    return papers


# ---------------------------------------------------------------------------------------------------------
# OpenAlex (filter-only listings: $0.0001 per page of 100)
# ---------------------------------------------------------------------------------------------------------
OPENALEX_SELECT = ("id,doi,title,publication_date,authorships,abstract_inverted_index,primary_location,"
                   "open_access,type,primary_topic,topics")


def abstract_from_index(inverted):
    if not inverted:
        return ""
    words = {pos: word for word, positions in inverted.items() for pos in positions}
    return clean(" ".join(words[i] for i in sorted(words)))


def openalex_list(path, params, api_key):
    """Every result of a filter-only OpenAlex list, via cursor paging."""
    cursor = "*"
    while cursor:
        data = json.loads(get(f"https://api.openalex.org/{path}?" + urllib.parse.urlencode(
            {**params, "per_page": 100, "cursor": cursor, "api_key": api_key})))
        yield from data["results"]
        cursor = data["meta"].get("next_cursor") if data["results"] else None


def paper_from_work(w):
    """One OpenAlex work as a feed paper, or None if it has no title."""
    if not w.get("title"):
        return None
    doi = norm_doi(w["doi"]) if w.get("doi") else None
    loc = w.get("primary_location") or {}
    links = {}
    page = loc.get("landing_page_url") or w.get("doi")
    if page:
        links["Publisher"] = page
    pdf = loc.get("pdf_url") or (w.get("open_access") or {}).get("oa_url")
    if pdf:
        links["PDF"] = pdf
    return {
        "id": doi or w["id"],
        "title": clean(re.sub(r"<[^>]+>", "", w["title"])),  # some titles carry <i>, <sub> tags
        "authors": [a["author"]["display_name"] for a in w.get("authorships", [])],
        "abstract": abstract_from_index(w.get("abstract_inverted_index")),
        "published": w["publication_date"],
        "venue": (loc.get("source") or {}).get("display_name"),
        "dois": [doi] if doi else [],
        "links": links,
    }


def cached(cache, days=30):
    return cache if cache and cache.get("checked", "") >= (TODAY - timedelta(days=days)).isoformat() else None


IEEE_SOURCES_VERSION = 3  # bump to make every run look the journals up again


def ieee_transactions_sources(api_key, cache):
    """OpenAlex IDs of IEEE Transactions journals active this year or last (looked up once a month)."""
    if cached(cache) and cache.get("version") == IEEE_SOURCES_VERSION:
        return cache
    # Start from a journal that is certainly IEEE's (TPAMI, ISSN 0162-8828). OpenAlex may file it under an
    # IEEE society (such as the IEEE Computer Society), so climb from there to the top publisher, IEEE itself;
    # its lineage then covers every society's journals. Publisher lookups by ID are free.
    tpami = json.loads(get("https://api.openalex.org/sources?" + urllib.parse.urlencode(
        {"filter": "issn:0162-8828", "select": "id,host_organization", "api_key": api_key})))["results"]
    publisher = tpami[0]["host_organization"].rsplit("/", 1)[-1]
    for _ in range(5):
        pub = json.loads(get(f"https://api.openalex.org/publishers/{publisher}?" + urllib.parse.urlencode(
            {"select": "id,display_name,parent_publisher", "api_key": api_key})))
        parent = pub.get("parent_publisher")
        if not parent:
            break
        publisher = (parent["id"] if isinstance(parent, dict) else parent).rsplit("/", 1)[-1]
    print(f"IEEE publisher in OpenAlex: {pub.get('display_name')} ({publisher})")
    recent, found = {TODAY.year, TODAY.year - 1}, {}
    params = {"select": "id,display_name,counts_by_year"}
    try:
        sources = list(openalex_list("sources", {**params, "filter": f"host_organization_lineage:{publisher},type:journal"}, api_key))
    except urllib.error.HTTPError:  # older API without the lineage filter
        sources = list(openalex_list("sources", {**params, "filter": f"host_organization:{publisher},type:journal"}, api_key))
    for s in sources:
        active = any(c["year"] in recent and c["works_count"] for c in s.get("counts_by_year") or [])
        if active and IEEE_TX_RE.search(s.get("display_name") or ""):
            found[s["id"].rsplit("/", 1)[-1]] = s["display_name"]
    print(f"IEEE Transactions journals found in OpenAlex: {len(found)} (of {len(sources)} IEEE journals)")
    if len(found) < 50:  # far fewer than IEEE has: say so, but still use what was found
        print("  fewer IEEE Transactions journals than expected; found: " + "; ".join(sorted(found.values())[:20]))
    return {"checked": TODAY.isoformat(), "version": IEEE_SOURCES_VERSION, "ids": sorted(found)} if found else cache


def journal_sources(names, api_key, cache):
    """OpenAlex IDs of journals by exact name (looked up once a month; one search call per journal)."""
    if cached(cache) and set(cache["names"]) == set(names):
        return cache
    ids = {}
    for name in names:
        params = urllib.parse.urlencode({"search": name, "per_page": 25, "select": "id,display_name", "api_key": api_key})
        results = json.loads(get("https://api.openalex.org/sources?" + params))["results"]
        match = next((r["id"] for r in results if norm_title(r["display_name"]) == norm_title(name)), None)
        if match:
            ids[name] = match.rsplit("/", 1)[-1]
        else:
            print(f"Journal not found in OpenAlex, skipped: {name}")
    return {"checked": TODAY.isoformat(), "names": names, "ids": ids} if ids else cache


def list_works(source_ids, api_key, days, search=None):
    """Works published in the last `days` days in these journals. With `search`, only those whose title or
    abstract matches it, which is the whole point for a big set of journals: listing every paper in all the
    IEEE Transactions for a year is tens of thousands of records and times out."""
    for i in range(0, len(source_ids), 50):  # OpenAlex allows up to 100 OR'ed values; 50 keeps URLs short
        params = {
            "filter": f"primary_location.source.id:{'|'.join(source_ids[i:i + 50])},"
                      f"from_publication_date:{TODAY - timedelta(days=days)},to_publication_date:{TODAY}"
                      + (f",title_and_abstract.search:{search}" if search else ""),
            "select": OPENALEX_SELECT,
        }
        yield from openalex_list("works", params, api_key)


def enrich_abstracts(papers, api_key, tried):
    """Fill in missing abstracts from OpenAlex by DOI, 50 DOIs per list call. `tried` remembers when each
    DOI was last asked for, so a missing abstract is asked for again only once a week."""
    retry_before = (TODAY - timedelta(days=ABSTRACT_RETRY_DAYS)).isoformat()
    todo = {}
    for p in papers:
        if p["abstract"]:
            continue
        for d in p["dois"]:
            if not d.startswith("10.48550/") and tried.get(d, "") < retry_before:
                todo[d] = p
    dois, found = list(todo), 0
    for i in range(0, len(dois), 50):
        chunk = dois[i:i + 50]
        params = urllib.parse.urlencode({"filter": "doi:" + "|".join(chunk), "per_page": 50,
                                         "select": "doi,abstract_inverted_index", "api_key": api_key})
        try:
            results = json.loads(get("https://api.openalex.org/works?" + params))["results"]
        except (urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
            print(f"OpenAlex abstract lookup failed ({type(e).__name__}: {e})")
            break
        for w in results:
            p = todo.get(norm_doi(w.get("doi") or ""))
            abstract = abstract_from_index(w.get("abstract_inverted_index"))
            if p and abstract and not p["abstract"]:
                p["abstract"] = abstract
                found += 1
        for d in chunk:
            tried[d] = TODAY.isoformat()
    if dois:
        print(f"Abstracts: looked up {len(dois)} DOIs, found {found}")


# ---------------------------------------------------------------------------------------------------------
# Merging
# ---------------------------------------------------------------------------------------------------------
class Store:
    """Papers keyed so that the same paper from two sources becomes one entry (match on DOI, else title)."""

    def __init__(self, papers, stamp):
        self.papers, self.by_doi, self.by_title, self.stamp = [], {}, {}, stamp
        for p in papers:
            p.pop("tags", None)  # from the old tab system
            if p.pop("date_exact", None):   # from an earlier version of this script
                p["date_q"] = DATE_DAY
            if VOLUME_DATE.search(p["published"]) and p.get("date_q", 0) >= DATE_DAY:
                # an earlier version took "issued 1 January" for a real day; let it be looked at again
                p.pop("date_q", None)
                p.pop("date_checked", None)
            p.setdefault("added", p["published"])
            self.add(p)

    def _index(self, p):
        for d in p["dois"]:
            self.by_doi[d] = p
        self.by_title[norm_title(p["title"])] = p

    def add(self, new):
        match = next((self.by_doi[d] for d in new["dois"] if d in self.by_doi), None) \
            or self.by_title.get(norm_title(new["title"]))
        if match is None:
            new.setdefault("added", self.stamp)  # when the feed first saw it, for "new since your last visit"
            self.papers.append(new)
            self._index(new)
            return
        match["dois"] = sorted(set(match["dois"]) | set(new["dois"]))
        for label, url in new["links"].items():
            match["links"].setdefault(label, url)
        match["abstract"] = match["abstract"] or new["abstract"]
        if len(new["authors"]) > len(match["authors"]):
            match["authors"] = new["authors"]
        # The published version decides the tab and the date: a preprint that turns up in a journal or at a
        # conference moves there, dated by that version.
        if new["venue"] and not match["venue"]:
            match["venue"], match["published"] = new["venue"], new["published"]
        elif bool(new["venue"]) == bool(match["venue"]):
            nq, mq = date_quality(new), date_quality(match)
            if nq > mq:
                match["published"] = new["published"]   # the better-known date wins, whichever came first
            elif nq == mq:
                match["published"] = min(match["published"], new["published"])
        if date_quality(new) > date_quality(match):
            match["date_q"] = date_quality(new)
            match.pop("date_exact", None)
        if new.get("conf"):
            match.setdefault("conf", new["conf"])
        if "score" in new:
            match["score"] = new["score"]
        if new.get("note") and not match.get("note"):
            match["note"] = new["note"]
        self._index(match)


def tab_of(p):
    if p.get("conf"):
        return "conf"
    if not p["venue"]:
        return "preprint"
    if IEEE_TX_RE.search(p["venue"]):
        return "ieee"
    return None  # any other venue (another publisher's journal, say): not shown


def key_venue(p):
    """The KEY_VENUES label of a paper's venue, or None."""
    name = p["conf"].rsplit(" ", 1)[0] if p.get("conf") else (p.get("venue") or "")
    return next((label for label, pattern in KEY_VENUES if re.search(pattern, name, re.I)), None)


def still_current(p, tab, pose):
    if tab == "conf":
        return int(p["conf"].rsplit(" ", 1)[1]) >= TODAY.year - (CONF_YEARS - 1)
    days = KEEP_DAYS["preprint-pose" if tab == "preprint" and pose else tab]
    return p["published"] >= (TODAY - timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------------------------------------
def main():
    try:
        with open(OUT) as f:
            saved = json.load(f)
    except FileNotFoundError:
        saved = {"papers": []}
    # The 18:17 run is a backup: if the 06:17 run already updated the feed today, stop before any API call.
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and saved.get("updated", "")[:10] == TODAY.isoformat():
        print("Feed already updated today: skipping this backup run.")
        return
    stamp = datetime.now(timezone.utc).isoformat(timespec="minutes")
    store = Store(saved["papers"] + saved.get("pending", []), stamp)
    state = {k: saved.get(k) for k in ("conf_done", "full_sweep", "ieee_sources", "conf_journal_sources",
                                        "abs_tried", "ieee_xplore_checked", "ieee_swept_ids", "crossref_created", "crossref_version")}
    conf_done = set(state["conf_done"] or [])
    full_sweep = state["full_sweep"] or {}
    abs_tried = state["abs_tried"] or {}

    # arXiv
    arxiv_n, arxiv_err = 0, ""
    for i, (query, max_results) in enumerate(ARXIV_QUERIES):
        if i:
            time.sleep(3)  # arXiv asks for 3 s between API calls
        try:
            for p in fetch_arxiv(query, max_results):
                store.add(p)
                arxiv_n += 1
        except (urllib.error.URLError, ET.ParseError) as e:
            arxiv_err = f"{type(e).__name__}: {e}"
            print(f"arXiv failed ({arxiv_err})")
    note("arXiv", not arxiv_err, arxiv_err or f"{arxiv_n} papers")

    # OpenReview: NeurIPS, ICML, ICLR, with abstracts
    or_user, or_pass = os.environ.get("OPENREVIEW_USERNAME"), os.environ.get("OPENREVIEW_PASSWORD")
    or_token = openreview_login(or_user, or_pass) if or_user and or_pass else None
    or_failed = bool(or_user and or_pass and not or_token)  # had a login and it did not work
    if not (or_user and or_pass):
        print("OPENREVIEW_USERNAME/OPENREVIEW_PASSWORD not set: NeurIPS, ICML and ICLR come from dblp only")
    for year in range(TODAY.year, TODAY.year - CONF_YEARS, -1):
        for conference in OPENREVIEW_CONFS if or_token else []:
            if f"{conference} {year}" in conf_done:
                continue
            result = fetch_openreview(conference, year, or_token)
            if result is None:
                or_failed = True
                continue  # failed: try again next run
            papers, accepted = result
            for p in papers:
                store.add(p)
            if accepted:  # no accepted papers yet means decisions aren't out, so check again later
                conf_done.add(f"{conference} {year}")
            print(f"OpenReview {conference} {year}: {accepted} accepted, {len(papers)} on radar human sensing")
            time.sleep(1)
    note("OpenReview", not or_failed, "" if or_token else "no login set")

    # dblp: every other conference, one SPARQL query. Conference proceedings appear in batches a few times a
    # year, so this runs weekly rather than every run; dblp rate-limits callers that ask more often.
    last_dblp = full_sweep.get("dblp")
    if last_dblp and (TODAY - date.fromisoformat(last_dblp)).days < 7:
        print(f"dblp: last read {last_dblp}, next in {7 - (TODAY - date.fromisoformat(last_dblp)).days} days")
        note("dblp", True, f"last read {last_dblp}")
    else:
        papers = fetch_dblp()
        for p in papers or []:
            store.add(p)
        if papers is not None:
            full_sweep["dblp"] = TODAY.isoformat()
        note("dblp", papers is not None, "" if papers is not None else "could not be read")

    # IEEE Xplore (optional): new IEEE Transactions papers, early access included, with abstracts
    ieee_key = os.environ.get("IEEE_API_KEY")
    if ieee_key and IEEE_XPLORE_ENABLED:
        last = state["ieee_xplore_checked"]
        since = (date.fromisoformat(last) - timedelta(days=3)) if last else TODAY - timedelta(days=KEEP_DAYS["ieee"])
        papers = fetch_ieee_xplore(ieee_key, since)
        if papers is not None:
            for p in papers:
                store.add(p)
            state["ieee_xplore_checked"] = TODAY.isoformat()

    # Crossref: IEEE papers the day they are registered, months before OpenAlex lists them
    last_cr = state["crossref_created"] if state["crossref_version"] == CROSSREF_VERSION else None
    cr_since = (date.fromisoformat(last_cr) - timedelta(days=CROSSREF_OVERLAP)) if last_cr \
        else TODAY - timedelta(days=CROSSREF_FIRST_DAYS)
    cr_papers = fetch_crossref(cr_since.isoformat())
    cr_confs = fetch_crossref(cr_since.isoformat(), conferences=True) if cr_papers is not None else None
    for p in (cr_papers or []) + (cr_confs or []):
        store.add(p)
    if cr_papers is not None and cr_confs is not None:
        state["crossref_created"] = TODAY.isoformat()  # only move on when both passes succeeded
        state["crossref_version"] = CROSSREF_VERSION
        note("Crossref", True, f"{len(cr_papers)} journal, {len(cr_confs)} conference papers")
    elif cr_papers is not None:
        note("Crossref", False, "conference papers could not be read")
    else:
        note("Crossref", False, "could not be read")

    # OpenAlex: IEEE journals (searched by OPENALEX_SEARCH_WORDS) and IMWUT, filtered here
    api_key = os.environ.get("OPENALEX_API_KEY")
    if api_key:
        def window(tab):
            # The whole window is read the first time a tab is seen and whenever KEEP_DAYS has been raised
            # since, so widening a window backfills on the next run. The weekly sweep, which only catches
            # papers OpenAlex indexed late, reads the last SWEEP_DAYS.
            backfill = tab not in full_sweep or (full_sweep.get(tab + "-days") or 0) < KEEP_DAYS[tab]
            if backfill:
                return True, KEEP_DAYS[tab]
            if TODAY.weekday() == FULL_SWEEP_WEEKDAY:
                return False, min(KEEP_DAYS[tab], SWEEP_DAYS)
            return False, min(KEEP_DAYS[tab], RECENT_DAYS)

        try:
            state["ieee_sources"] = ieee_transactions_sources(api_key, state["ieee_sources"])
            ids = state["ieee_sources"]["ids"]
            if set(ids) - set(state["ieee_swept_ids"] or []):
                full_sweep.pop("ieee", None)  # journals never fully read: read their whole window
            full, days = window("ieee")
            seen = kept = 0
            for word in OPENALEX_SEARCH_WORDS:   # one listing per word; the same paper twice is merged
                for w in list_works(ids, api_key, days, search=word):
                    seen += 1
                    p = paper_from_work(w)
                    if p and (is_topic(p["title"] + " " + p["abstract"], p["title"])
                              or (not p["abstract"] and RADAR_RE.search(p["title"]))):
                        store.add(p)
                        kept += 1
            print(f"IEEE journals: {seen} papers matching {OPENALEX_SEARCH_WORDS} listed ({days} days), {kept} kept")
            note("IEEE journals (OpenAlex)", True, f"{kept} papers")
            if full:
                full_sweep["ieee"] = TODAY.isoformat()
                full_sweep["ieee-days"] = days
                state["ieee_swept_ids"] = ids
        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
            print(f"IEEE journals failed ({type(e).__name__}: {e}); trying again next run")
            note("IEEE journals (OpenAlex)", False, f"{type(e).__name__}")

        # Journals that publish conference papers (IMWUT for UbiComp): every recent paper listed, then filtered.
        try:
            state["conf_journal_sources"] = journal_sources(list(CONF_JOURNALS), api_key, state["conf_journal_sources"])
            full, days = window("conf-journals")
            seen = kept = 0
            ids = (state["conf_journal_sources"] or {}).get("ids") or {}
            for name, source_id in ids.items():
                for w in list_works([source_id], api_key, days):
                    seen += 1
                    p = paper_from_work(w)
                    if p and p["published"] and is_topic(p["title"] + " " + p["abstract"], p["title"]):
                        p["venue"], p["conf"] = CONF_JOURNALS[name], f"{CONF_JOURNALS[name]} {p['published'][:4]}"
                        store.add(p)
                        kept += 1
            print(f"Conference journals ({', '.join(CONF_JOURNALS.values())}): {seen} papers listed ({days} days), {kept} kept")
            note("IMWUT (OpenAlex)", True, f"{kept} papers")
            if full:
                full_sweep["conf-journals"] = TODAY.isoformat()
                full_sweep["conf-journals-days"] = days
        except (urllib.error.URLError, json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
            print(f"Conference journals failed ({type(e).__name__}: {e}); trying again next run")
            note("IMWUT (OpenAlex)", False, f"{type(e).__name__}")

        enrich_abstracts([p for p in store.papers if tab_of(p) in ("conf", "ieee")], api_key, abs_tried)
    else:
        print("OPENALEX_API_KEY not set: skipping IEEE journals, IMWUT and conference abstracts")
        note("IEEE journals (OpenAlex)", False, "no API key")

    repair_volume_dates(store.papers)

    # Decide each paper's tab and whether it is still current.
    papers, pending = [], []
    wait_until = (TODAY - timedelta(days=PENDING_DAYS)).isoformat()
    for p in store.papers:
        tab = tab_of(p)
        text = p["title"] + " " + p["abstract"]
        if not is_topic(text, p["title"]):
            # A radar title with no abstract yet: kept aside for a few weeks while OpenAlex catches up.
            if not p["abstract"] and RADAR_RE.search(p["title"]) and p.get("added", "") >= wait_until:
                pending.append(p)
            continue
        pose = is_pose(text)
        for old in ("fl", "graph", "score"):   # fields of the federated learning feed this was made from
            p.pop(old, None)
        if tab and still_current(p, tab, pose):
            p["tab"], p["pose"] = tab, pose
            papers.append(p)
    papers.sort(key=lambda p: p["published"], reverse=True)
    live = {d for p in papers + pending for d in p["dois"]}
    abs_tried = {d: t for d, t in abs_tried.items() if d in live}

    with open(OUT, "w") as f:
        json.dump({"updated": stamp, **state, "conf_done": sorted(conf_done), "full_sweep": full_sweep,
                   "abs_tried": abs_tried, "papers": papers, "pending": pending}, f, indent=1)
    write_feed_files(papers, stamp)
    counts = {t: sum(p["tab"] == t for p in papers) for t in ("preprint", "ieee", "conf")}
    counts["key"] = sum(bool(key_venue(p)) for p in papers)
    print(f"{len(papers)} papers in feed: {counts}")
    cost = openalex_calls["search"] * 0.001 + openalex_calls["list"] * 0.0001
    print(f"OpenAlex calls this run: {openalex_calls['search']} search, {openalex_calls['list']} list "
          f"(about ${cost:.3f} of the free $1/day)")


# ---------------------------------------------------------------------------------------------------------
# Files for the web page
# ---------------------------------------------------------------------------------------------------------
TAB_TITLES = {"preprint": "Preprints", "ieee": "IEEE journals", "conf": "Conferences", "key": "Key venues"}
LITE_FIELDS = ("id", "title", "authors", "venue", "published", "links", "conf", "note", "pose", "added")


def main_link(p):
    links = p["links"]
    return links.get("Publisher") or links.get("OpenReview") or links.get("arXiv") or links.get("PDF") or SITE_URL


def write_feed_files(papers, updated):
    """Per tab: feed/<tab>.json (papers with a 300-character preview, loaded when the tab opens),
    feed/<tab>-abs.json (full abstracts by id, loaded in the background) and feed/<tab>.xml (RSS).
    feed/meta.json has the update time and per-tab counts for the menu."""
    os.makedirs(FEED_DIR, exist_ok=True)
    compact = {"separators": (",", ":"), "ensure_ascii": False}
    meta = {"updated": updated, "tabs": {}, "sources": health}
    for tab, title in TAB_TITLES.items():
        # "key" is a view across the other tabs: the papers from KEY_VENUES, wherever they are listed.
        rows = [p for p in papers if key_venue(p)] if tab == "key" else [p for p in papers if p["tab"] == tab]
        lite = []
        for p in rows:
            row = {k: p[k] for k in LITE_FIELDS
                   if (p.get(k) not in (None, "", [], {}) and p.get(k) is not False) or k in ("authors", "links")}
            if key_venue(p):
                row["kv"] = key_venue(p)
            row["preview"] = p["abstract"][:PREVIEW_CHARS]
            row["doi"] = next((d for d in p["dois"] if not d.startswith("10.48550/")), p["dois"][0] if p["dois"] else "")
            lite.append(row)
        with open(f"{FEED_DIR}/{tab}.json", "w", encoding="utf-8") as f:
            json.dump({"updated": updated, "papers": lite}, f, **compact)
        long_abs = [p for p in rows if len(p["abstract"]) > PREVIEW_CHARS]
        for name, part in (("-abs", long_abs[:ABS_RECENT]), ("-abs-older", long_abs[ABS_RECENT:])):
            with open(f"{FEED_DIR}/{tab}{name}.json", "w", encoding="utf-8") as f:
                json.dump({p["id"]: p["abstract"] for p in part}, f, **compact)
        meta["tabs"][tab] = {"count": len(rows), "pose": sum(p["pose"] for p in rows)}
        write_rss(tab, title, rows)
        if tab == BOOT_TAB:
            boot_papers = lite[:BOOT_COUNT]
    with open(f"{FEED_DIR}/meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, **compact)
    write_boot(meta, boot_papers)


def write_boot(meta, papers):
    """Put the update info and the opening tab's first papers inside index.html, so a first visit shows papers
    as soon as the page itself arrives, without waiting for any other file."""
    try:
        with open(PAGE, encoding="utf-8") as f:
            page = f.read()
    except FileNotFoundError:
        return
    data = json.dumps({**meta, "tab": BOOT_TAB, "papers": papers}, separators=(",", ":"), ensure_ascii=False)
    data = data.replace("</", "<\\/")  # can't end the <script> element early
    new, n = re.subn(r'(<script type="application/json" id="boot">).*?(</script>)',
                     lambda m: m.group(1) + data + m.group(2), page, count=1, flags=re.S)
    if not n:
        print(f"{PAGE} has no boot element; the page will load its papers the slower way")
    elif new != page:
        with open(PAGE, "w", encoding="utf-8") as f:
            f.write(new)


def write_rss(tab, title, rows):
    newest = sorted(rows, key=lambda p: (p.get("added", ""), p["published"]), reverse=True)[:RSS_ITEMS]
    items = []
    for p in newest:
        venue = p["venue"] or "arXiv preprint"
        try:
            when = datetime.fromisoformat(p.get("added", p["published"])).replace(tzinfo=timezone.utc)
        except ValueError:
            when = datetime.now(timezone.utc)
        items.append(
            "<item>"
            f"<title>{escape(p['title'])}</title>"
            f"<link>{escape(main_link(p))}</link>"
            f"<guid isPermaLink=\"false\">{escape(p['id'])}</guid>"
            f"<pubDate>{when.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>"
            f"<description>{escape(venue + ' · ' + ', '.join(p['authors'][:6]) + chr(10) + chr(10) + p['abstract'])}</description>"
            "</item>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
           f"<title>radar human sensing feed: {escape(title)}</title><link>{SITE_URL}#{tab}</link>"
           f"<description>New papers in {escape(title)}, updated daily.</description>"
           + "".join(items) + "</channel></rss>\n")
    with open(f"{FEED_DIR}/{tab}.xml", "w", encoding="utf-8") as f:
        f.write(xml)


if __name__ == "__main__":
    main()
