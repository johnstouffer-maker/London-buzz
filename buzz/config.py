"""Settings you are likely to tweak. Everything else reads from here."""

# Outlets. `lean` is a rough starting label on a -1 (left) .. +1 (right) scale,
# taken from widely cited UK public-perception surveys (e.g. YouGov). It is only
# used by pillar 3 to decide which stories are "the other side's" for a source,
# never to score a source directly. Edit freely; None = not labelled.
# `owner` = owner group: outlets with the same owner count as one independent witness (idea 1).
# `local` = London-focused outlet; national feeds are kept only when an item
# mentions London.
OUTLETS = {
    "bbc":         {"name": "BBC",              "lean": 0.0, "owner": "BBC",  "domains": ["bbc.co.uk", "bbc.com"]},
    "guardian":    {"name": "The Guardian",     "lean": -1.0, "owner": "Guardian Media Group", "domains": ["theguardian.com"]},
    "mirror":      {"name": "Daily Mirror",     "lean": -1.0, "owner": "Reach plc", "domains": ["mirror.co.uk"]},
    "independent": {"name": "The Independent",  "lean": -0.5, "owner": "Lebedev / ESI", "domains": ["independent.co.uk"]},
    "sky":         {"name": "Sky News",         "lean": 0.0, "owner": "Comcast (Sky)",  "domains": ["news.sky.com", "sky.com"]},
    "standard":    {"name": "Evening Standard", "lean": 0.5, "owner": "Lebedev / ESI",  "domains": ["standard.co.uk"]},
    "telegraph":   {"name": "The Telegraph",    "lean": 1.0, "owner": "Telegraph Media Group",  "domains": ["telegraph.co.uk"]},
    "mail":        {"name": "Daily Mail",       "lean": 1.0, "owner": "DMGT",  "domains": ["dailymail.co.uk"]},
    "express":     {"name": "Daily Express",    "lean": 1.0, "owner": "Reach plc",  "domains": ["express.co.uk"]},
    "gbnews":      {"name": "GB News",          "lean": 1.0, "owner": "All Perspectives Ltd",  "domains": ["gbnews.com"]},
    "mylondon":    {"name": "MyLondon",         "lean": None, "owner": "Reach plc", "domains": ["mylondon.news"]},
    "londonist":   {"name": "Londonist",        "lean": None, "owner": "Londonist Ltd", "domains": ["londonist.com"]},
    "cityam":      {"name": "City AM",          "lean": None, "owner": "City AM Ltd", "domains": ["cityam.com"]},
    "hackneycitizen": {"name": "Hackney Citizen", "lean": None, "owner": "Hackney Citizen", "domains": ["hackneycitizen.co.uk"]},
    "southwarknews": {"name": "Southwark News", "lean": None, "owner": "Southwark News", "domains": ["southwarknews.co.uk"]},
    "slp":         {"name": "South London Press", "lean": None, "owner": "South London Press", "domains": ["londonnewsonline.co.uk"]},
    "enfielddispatch": {"name": "Enfield Dispatch", "lean": None, "owner": "Social Spider CIC", "domains": ["enfielddispatch.co.uk"]},
    "brixtonbuzz": {"name": "Brixton Buzz",     "lean": None, "owner": "Brixton Buzz", "domains": ["brixtonbuzz.com"]},
    "ealingtimes": {"name": "Ealing Times",     "lean": None, "owner": "Newsquest", "domains": ["ealingtimes.co.uk"]},
    "harrowtimes": {"name": "Harrow Times",     "lean": None, "owner": "Newsquest", "domains": ["harrowtimes.co.uk"]},
    "localguardian": {"name": "Your Local Guardian (south-west London)", "lean": None, "owner": "Newsquest", "domains": ["yourlocalguardian.co.uk"]},
    "hamhigh":     {"name": "Ham & High",       "lean": None, "owner": "Newsquest", "domains": ["hamhigh.co.uk"]},
}

RSS_FEEDS = [
    # London-focused
    {"outlet": "bbc",       "local": True,  "url": "https://feeds.bbci.co.uk/news/england/london/rss.xml"},
    {"outlet": "standard",  "local": True,  "url": "https://www.standard.co.uk/news/london/rss"},
    {"outlet": "mylondon",  "local": True,  "url": "https://www.mylondon.news/news/?service=rss"},
    {"outlet": "guardian",  "local": True,  "url": "https://www.theguardian.com/uk/london/rss"},
    {"outlet": "londonist", "local": True,  "url": "https://londonist.com/feed"},
    {"outlet": "cityam",    "local": True,  "url": "https://www.cityam.com/feed/"},
    # borough and south/north London local papers
    # (Hackney Citizen has no feed at /feed/; Southwark News and South London Press block automated readers)
    {"outlet": "enfielddispatch", "local": True, "url": "https://enfielddispatch.co.uk/feed/"},
    {"outlet": "brixtonbuzz",     "local": True, "url": "https://www.brixtonbuzz.com/feed/"},
    {"outlet": "ealingtimes",     "local": True, "url": "https://www.ealingtimes.co.uk/news/rss/"},
    {"outlet": "harrowtimes",     "local": True, "url": "https://www.harrowtimes.co.uk/news/rss/"},
    {"outlet": "localguardian",   "local": True, "url": "https://www.yourlocalguardian.co.uk/news/rss/"},
    {"outlet": "hamhigh",         "local": True, "url": "https://www.hamhigh.co.uk/news/rss/"},
    # National, kept only when they mention London (gives pillar 3 a spread of leans)
    {"outlet": "bbc",         "local": False, "url": "https://feeds.bbci.co.uk/news/uk/rss.xml"},
    {"outlet": "guardian",    "local": False, "url": "https://www.theguardian.com/uk-news/rss"},
    {"outlet": "mirror",      "local": False, "url": "https://www.mirror.co.uk/news/?service=rss"},
    {"outlet": "independent", "local": False, "url": "https://www.independent.co.uk/news/uk/rss"},
    {"outlet": "sky",         "local": False, "url": "https://feeds.skynews.com/feeds/rss/uk.xml"},
    {"outlet": "telegraph",   "local": False, "url": "https://www.telegraph.co.uk/news/rss.xml"},
    {"outlet": "mail",        "local": False, "url": "https://www.dailymail.co.uk/news/index.rss"},
    {"outlet": "express",     "local": False, "url": "https://www.express.co.uk/posts/rss/1/uk"},
    {"outlet": "gbnews",      "local": False, "url": "https://www.gbnews.com/feeds/news.rss"},
]

SOURCES_VERSION = 4               # bump when sources change: buzz and volume baselines restart
GDELT_RADIUS_KM = 35              # raw GKG files: places within this distance of central London count
GDELT_MAX_FILES = 8               # 15-minute files per run (4 normally; catches up after a missed hour)
GDELT_MAX_ITEMS = 400             # London articles kept per run (known outlets and .uk sites first)
GDELT_QUERY = '"london" sourcelang:english sourcecountry:UK'
BLUESKY_QUERY = "london"
# Local voices: one search per borough or busy neighbourhood each hour. Names that are also
# places elsewhere (Camden NJ, Richmond VA...) are searched together with "london".
BLUESKY_PLACE_QUERIES = [
    "Hackney", "Croydon", "Lambeth", "Southwark", "Islington", "Lewisham", "Wandsworth", "Haringey",
    "Hounslow", "Hillingdon", "Havering", "Redbridge", "Newham", "Bexley", "Bromley", "Enfield", "Ealing",
    "Brixton", "Peckham", "Shoreditch", "Walthamstow", "Tower Hamlets", "Waltham Forest", "Dagenham",
    "Camden london", "Westminster london", "Greenwich london", "Richmond london", "Kingston london",
    "Sutton london", "Harrow london", "Barnet london", "Brent london", "Merton london", "Kensington london",
    "Hammersmith", "Stratford london", "Wimbledon london", "City of London",
]
# Public Telegram channels, read from the free web preview (t.me/s/<name>); only posts that
# mention London or a borough are kept. A mix on purpose: the pillars, not this list, are
# meant to sink propaganda. Each channel is scored as its own source with no lean label.
TELEGRAM_CHANNELS = ["LondonClub", "unitenews", "BritainChronicle", "UnityNewsNetwork"]
MASTODON_INSTANCES = ["mastodon.social", "mastodon.online", "mas.to", "mastodon.org.uk"]
MASTODON_TAGS = ["london"]

# Buzz
WINDOW_HOURS = 3
# Events are led by local voices; news coverage confirms rather than drives the ranking.
BUZZ_WEIGHTS = {"social": 0.45, "velocity": 0.20, "coverage": 0.20, "spread": 0.15}
BASELINE_DAYS = 7
MIN_BASELINE_SAMPLES = 200        # story-hours; below this or MIN_BASELINE_RUNS, use the priors below
MIN_BASELINE_RUNS = 24
PRIORS = {"coverage": (1.0, 1.0), "social": (0.5, 1.5), "spread": (1.0, 0.7), "velocity": (0.0, 1.0)}
# coverage and social are trust-weighted independent witnesses: ~1 per established outlet / account
STORY_ACTIVE_HOURS = 48
STORY_MAX_AGE_HOURS = 72          # older stories stop absorbing items, so a recurring topic becomes a new story

# Alerts
STORY_ALERT_BUZZ = 2.5            # weighted z-score (inputs are trust-weighted witnesses)
STORY_ALERT_MIN_OUTLETS = 4       # never alert on fewer independent owner groups than this (in the window)
PLACE_ALERT_Z = 4.0               # a borough vs its own normal for this hour
PLACE_ALERT_MIN_VOICES = 4        # ...and at least this many independent voices
REGION_ALERT_Z = 3.0              # London's overall new-item volume vs its 7-day hourly baseline
MAX_ALERTS_PER_RUN = 3

# Factuality
PILLAR3_LOOKBACK_DAYS = 30
PILLAR3_MIN_STORIES = 5           # per side, before a source gets a pillar 3 score
SOCIAL_KEEP_HOURS = 72            # social posts kept inside story state this long
RAW_SOCIAL_KEEP_DAYS = 30         # raw daily social files pruned after this

# Hardening against gaming (ideas 1-7)
NEAR_DUP_THRESHOLD = 0.6          # share of 3-word shingles two texts must share to count as one witness
TRUST_HISTORY_DAYS = 60           # days of history in our data for a source to earn full trust
SETTLE_WINDOW_HOURS = 12          # the settled value of a number = what independent outlets said in the story's last 12h
AUDITS_PER_RUN = 4                # random full-article audits per hourly run (pillar 1)
AUDIT_OUTLET_FRACTION = 0.3       # share of outlets picked (secretly, daily) for audits
IMAGES_PER_RUN = 15               # images downloaded and checked per run (top stories first)
IMAGE_HASH_DISTANCE = 6           # dHash bits that may differ for two photos to count as the same
IMAGE_HASH_KEEP_DAYS = 90         # fingerprints kept this long for recycled-photo checks
FIRMS_BOX = "-0.60,51.25,0.35,51.75"   # west,south,east,north around Greater London
