"""Settings you are likely to tweak. Everything else reads from here."""

# Outlets. `lean` is a rough starting label on a -1 (left) .. +1 (right) scale,
# taken from widely cited UK public-perception surveys (e.g. YouGov). It is only
# used by pillar 3 to decide which stories are "the other side's" for a source,
# never to score a source directly. Edit freely; None = not labelled.
# `local` = London-focused outlet; national feeds are kept only when an item
# mentions London.
OUTLETS = {
    "bbc":         {"name": "BBC",              "lean": 0.0,  "domains": ["bbc.co.uk", "bbc.com"]},
    "guardian":    {"name": "The Guardian",     "lean": -1.0, "domains": ["theguardian.com"]},
    "mirror":      {"name": "Daily Mirror",     "lean": -1.0, "domains": ["mirror.co.uk"]},
    "independent": {"name": "The Independent",  "lean": -0.5, "domains": ["independent.co.uk"]},
    "sky":         {"name": "Sky News",         "lean": 0.0,  "domains": ["news.sky.com", "sky.com"]},
    "standard":    {"name": "Evening Standard", "lean": 0.5,  "domains": ["standard.co.uk"]},
    "telegraph":   {"name": "The Telegraph",    "lean": 1.0,  "domains": ["telegraph.co.uk"]},
    "mail":        {"name": "Daily Mail",       "lean": 1.0,  "domains": ["dailymail.co.uk"]},
    "express":     {"name": "Daily Express",    "lean": 1.0,  "domains": ["express.co.uk"]},
    "gbnews":      {"name": "GB News",          "lean": 1.0,  "domains": ["gbnews.com"]},
    "mylondon":    {"name": "MyLondon",         "lean": None, "domains": ["mylondon.news"]},
    "londonist":   {"name": "Londonist",        "lean": None, "domains": ["londonist.com"]},
}

RSS_FEEDS = [
    # London-focused
    {"outlet": "bbc",       "local": True,  "url": "https://feeds.bbci.co.uk/news/england/london/rss.xml"},
    {"outlet": "standard",  "local": True,  "url": "https://www.standard.co.uk/news/london/rss"},
    {"outlet": "mylondon",  "local": True,  "url": "https://www.mylondon.news/news/?service=rss"},
    {"outlet": "guardian",  "local": True,  "url": "https://www.theguardian.com/uk/london/rss"},
    {"outlet": "londonist", "local": True,  "url": "https://londonist.com/feed"},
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

GDELT_QUERY = '"london" sourcelang:english sourcecountry:UK'
BLUESKY_QUERY = "london"
MASTODON_INSTANCES = ["mastodon.social", "mastodon.online", "mas.to", "mastodon.org.uk"]
MASTODON_TAGS = ["london"]

# Buzz
WINDOW_HOURS = 3
BUZZ_WEIGHTS = {"coverage": 0.35, "social": 0.30, "spread": 0.20, "velocity": 0.15}
BASELINE_DAYS = 7
MIN_BASELINE_SAMPLES = 200        # story-hours; below this or MIN_BASELINE_RUNS, use the priors below
MIN_BASELINE_RUNS = 24
PRIORS = {"coverage": (1.0, 1.0), "social": (0.5, 1.5), "spread": (1.0, 0.7), "velocity": (0.0, 1.0)}
STORY_ACTIVE_HOURS = 48
STORY_MAX_AGE_HOURS = 72          # older stories stop absorbing items, so a recurring topic becomes a new story

# Alerts
STORY_ALERT_BUZZ = 4.0            # weighted z-score
STORY_ALERT_MIN_OUTLETS = 3       # never alert on fewer independent outlets than this
REGION_ALERT_Z = 3.0              # London's overall new-item volume vs its 7-day hourly baseline
MAX_ALERTS_PER_RUN = 3

# Factuality
PILLAR3_LOOKBACK_DAYS = 30
PILLAR3_MIN_STORIES = 5           # per side, before a source gets a pillar 3 score
SOCIAL_KEEP_HOURS = 72            # social posts kept inside story state this long
RAW_SOCIAL_KEEP_DAYS = 30         # raw daily social files pruned after this
