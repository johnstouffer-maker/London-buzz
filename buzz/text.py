"""Rule-based text handling: keywords for grouping, numeric claims for the
factuality pillars, and a proximity score for local voices. No AI involved."""
import re

STOP = set("""
a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having
he her here hers herself him himself his how i if in into is it its itself just me more most my myself no
nor not now of off on once only or other our ours out over own same she should so some such than that the
their theirs them themselves then there these they this those through to too under until up very was we
were what when where which while who whom why will with would you your yours new news says said say live
latest update updates video watch read people year years day days week weeks today yesterday tonight
told after amid one two three first last could get got make made back like time just been being still
london londoner londoners londons uk britain british england english city capital mr mrs ms
breaking exclusive inside revealed reveals report reports how why what more here
next weekend sure around everything something anything nothing everyone someone anyone think thing
things really great good nice neat lovely love lol yes yeah well going want need know see look looking
way lot bit even much many tonight tomorrow morning evening night soon ever never always maybe
""".split())

# "I'm", "don't", "we'll": chat glue, never a topic or a name.
CONTRACTION_RE = re.compile(r"^[a-z]+'(?:m|ll|ve|d|re|t)$|^[a-z]+n't$")

GENERIC_CAPS = {"The", "A", "An", "In", "On", "At", "For", "And", "But", "This", "That", "It", "He",
                "She", "They", "We", "I", "You", "His", "Her", "Their", "Our", "Why", "How", "What",
                "When", "Where", "Who", "London", "UK", "BBC", "Live", "Watch", "New", "After",
                "Breaking", "Exclusive", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                "Saturday", "Sunday", "Mr", "Mrs", "Ms"}

COMMON_LOWER = None  # filled below

WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]+")
CAPS_RE = re.compile(r"\b([A-Z][a-zA-Z'\-]+(?:\s+(?:of\s+|the\s+)?[A-Z][a-zA-Z'\-]+)*)")


def stem(w):
    w = w.lower().strip("'-")
    if w.endswith("'s"):
        w = w[:-2]
    for suf in ("ing", "ers", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def entities(text):
    out = set()
    for mt in CAPS_RE.finditer(text or ""):
        m = mt.group(1)
        before = (text[:mt.start()]).rstrip()
        sentence_start = not before or before[-1] in ".!?:\"'"
        if sentence_start and " " not in m and m.lower() in COMMON_LOWER:
            continue                      # "Details on ..." is not a name
        if " " not in m and (CONTRACTION_RE.match(m.lower()) or m.lower() in STOP):
            continue                      # "I'm", "I'll", "Next": not names anywhere in a sentence
        words = [w for w in m.split() if w not in GENERIC_CAPS]
        if words:
            out.add("E:" + " ".join(words).lower())
    return out


def keywords(text):
    return {stem(w) for w in WORD_RE.findall(text or "")
            if w.lower() not in STOP and len(w) > 2 and not CONTRACTION_RE.match(w.lower())} - {""}


def features(item):
    """Feature set used for grouping items into stories."""
    head = item["title"] or item["text"][:200]
    body = item["text"][:240] if item["title"] else ""
    return keywords(head) | entities(head) | (keywords(body) & keywords(head)) | entities(body)


def title_key(title):
    """Normalised title, so syndicated copies of one article count once."""
    return " ".join(sorted(keywords(title)))[:200]


# ---------------------------------------------------------------- numeric claims

NUM_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
NUM_WORDS.update({"dozen": 12, "a dozen": 12, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100})

UNITS = {
    "dead": r"(?:dead|died|deaths?|killed|fatalities|bodies)",
    "injured": r"(?:injured|injuries|hurt|wounded|hospitali[sz]ed|casualties)",
    "arrested": r"(?:arrests?|arrested|held|detained)",
    "charged": r"(?:charged)",
    "firefighters": r"(?:firefighters)",
    "fire engines": r"(?:fire engines)",
    "evacuated": r"(?:evacuated|evacuees)",
    "homes": r"(?:homes|houses|flats)",
}
NUM = r"(\d{1,3}(?:,\d{3})+|\d+|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + r")"
UNIT_RES = {u: [re.compile(NUM + r"\s+(?:[a-z\-]+\s+){0,2}?(?:people\s+|men\s+|women\s+|children\s+|teenagers?\s+|others\s+)?(?:were\s+|have\s+been\s+|are\s+)?" + p, re.I),
                re.compile(p + r"\s+(?:\w+\s+){0,2}?(?:rose|rises|risen|climbs?|climbed|stands?|reached)\s+to\s+" + NUM, re.I)]
            for u, p in UNITS.items()}


def to_num(s):
    s = s.lower().replace(",", "")
    if s.isdigit():
        return int(s)
    return NUM_WORDS.get(s)


def claims(text):
    """Numeric claims as {unit: [numbers]} in order of appearance."""
    out = {}
    for unit, pats in UNIT_RES.items():
        found = []
        for pat in pats:
            for m in pat.finditer(text or ""):
                if _is_age(text, m.start(1), m.end(1)):
                    continue
                n = to_num(m.group(1))
                if n is not None and n < 100000:
                    found.append((m.start(), n))
        if found:
            out[unit] = [n for _, n in sorted(found)]
    return out


AGE_BEFORE = re.compile(r"(aged|in (his|her|their)|,)\s*$", re.I)
AGE_AFTER = re.compile(r"^(s\b|-year|\s*years? old|,)", re.I)


def _is_age(text, start, end):
    """'Man, 24, arrested' or 'a woman in her 40s' give an age, not a count."""
    return bool(AGE_BEFORE.search(text[max(0, start - 12):start]) and AGE_AFTER.search(text[end:end + 10])) or \
        bool(re.match(r"^(s\b|-year)", text[end:end + 6]))


UPDATE_RE = re.compile(r"\b(rose|rises|risen|climb|climbed|now|updated|revised|latest|toll)\b", re.I)


QUOTE_RE = re.compile(r"[‘'\"“]([^‘’'\"“”]{8,120})[’'\"”]")
AGE_RE = re.compile(r"(?:,\s*(\d{1,3})\s*,|\baged\s+(\d{1,3})\b|\b(\d{1,3})-year-old\b|\((\d{1,3})\))", re.I)
MONEY_RE = re.compile(r"£\s?(\d[\d,]*(?:\.\d+)?)\s*(bn|billion|m|million|k)?\b", re.I)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", re.I)
JAIL_RE = re.compile(r"(?:jailed|sentenced|locked up|imprisoned)\D{0,40}?\b(\d{1,2}|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True))
                     + r")\s+years?|\b(\d{1,2})\s+years?\s+(?:in prison|in jail|behind bars)", re.I)
MULT = {"bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3}


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (s or "").lower())).strip()


def facts(text):
    """Checkable facts in a piece of text, as {kind: set(values)}: the incident counts above,
    plus ages, money, percentages and prison terms."""
    out = {u: set(v) for u, v in claims(text).items()}
    ages = {int(next(g for g in m.groups() if g)) for m in AGE_RE.finditer(text or "")}
    ages = {a for a in ages if 0 < a < 120}
    if ages:
        out["age"] = ages
    money = set()
    for m in MONEY_RE.finditer(text or ""):
        try:
            money.add(round(float(m.group(1).replace(",", "")) * MULT.get((m.group(2) or "").lower(), 1)))
        except ValueError:
            pass
    if money:
        out["money"] = money
    pct = {float(m.group(1)) for m in PCT_RE.finditer(text or "")}
    if pct:
        out["percent"] = pct
    jail = set()
    for m in JAIL_RE.finditer(text or ""):
        v = to_num(m.group(1) or m.group(2))
        if v is not None:
            jail.add(v)
    if jail:
        out["prison years"] = jail
    return out


P1_VERSION = 3
SUPPORT_ONLY = {"age", "money", "percent", "prison years"}


def internal_conflicts(item, full_article=False):
    """Pillar 1: does the headline match its own article? Each checkable fact in the headline
    (a count, an age, a sum of money, a percentage, a prison term) is looked up in the summary
    or, for audits, the full article. Supported if the same value appears. A conflict if the
    body gives only different values of that kind and no update wording ("rose to", "now");
    against a short summary, ages, sums, percentages and prison terms can only be supported,
    since a summary often mentions a different person or figure.
    Full-article audits also check that quotes in the headline appear in the article.
    Returns (checkable, conflicts)."""
    title, body = item.get("title") or "", item.get("text") or ""
    if not title or not body:
        return False, []
    th, tb = facts(title), facts(body)
    checkable, conflicts = False, []
    updating = bool(UPDATE_RE.search(body))
    for kind, vals in th.items():
        if kind not in tb:
            continue
        hit = bool(vals & tb[kind])
        if not full_article and kind in SUPPORT_ONLY and not hit:
            continue        # a short summary may give a different person's age or another sum: not a conflict
        checkable = True
        if not hit and not updating:
            conflicts.append({"unit": kind, "headline": sorted(vals),
                              ("article" if full_article else "summary"): sorted(tb[kind])[:5]})
    if full_article:
        nb = _norm(body)
        for q in QUOTE_RE.findall(title):
            nq = _norm(q)
            if len(nq) < 8 or " " not in nq:
                continue
            checkable = True
            if nq not in nb:
                conflicts.append({"unit": "quote", "headline": [q], "summary": ["not found in the article"]})
    return checkable, conflicts


# ---------------------------------------------------------------- local voices

BOROUGHS = """barking dagenham barnet bexley brent bromley camden croydon ealing enfield greenwich hackney
hammersmith fulham haringey harrow havering hillingdon hounslow islington kensington chelsea kingston
lambeth lewisham merton newham redbridge richmond southwark sutton tower hamlets waltham forest wandsworth
westminster brixton peckham shoreditch stratford soho clapham dalston walthamstow wembley tottenham
hampstead whitechapel bermondsey deptford woolwich canary wharf""".split()
FIRST_HAND = re.compile(r"\b(just (heard|saw|seen)|outside my|from my (window|flat|balcony)|i can (see|hear)|"
                        r"near me|my street|on my way|right now|here in|i'm (at|in|near)|we're (at|in)|"
                        r"currently (at|in)|happening now)\b", re.I)


def local_score(item):
    """0..1 confidence that a social post comes from someone near the event."""
    text = item.get("text", "").lower()
    s = 0.0
    if FIRST_HAND.search(text):
        s += 0.4
    if any(re.search(r"\b" + b + r"\b", text) for b in BOROUGHS):
        s += 0.3
    bio = (item.get("bio") or "").lower() + " " + (item.get("handle") or "").lower()
    if "london" in bio or any(b in bio for b in BOROUGHS[:40]):
        s += 0.3
    return round(min(s, 1.0), 2)


# Words that start sentences but are not names: everything in STOP plus a small list of common
# words. A capitalised single word at a sentence start counts as a name only if not in here.
COMMON_LOWER = STOP | set("""details police man woman boy girl fire crash protest protesters council
residents officers emergency services plans warning warns rents rise crowds charity tributes family
families concerns calls government ministers mayor teenager victim victims a an the""".split())
