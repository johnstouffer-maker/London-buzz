"""Places: the 33 London boroughs, used to put every post and article on the map.

A place comes from (in order) coordinates (GDELT), then a borough or well-known
neighbourhood named in the text. Centroids are approximate and only used to draw pins
and to match coordinates to the nearest borough."""
import math
import re

BOROUGHS = {
    "Barking and Dagenham": (51.554, 0.134), "Barnet": (51.625, -0.152), "Bexley": (51.455, 0.150),
    "Brent": (51.559, -0.282), "Bromley": (51.372, 0.051), "Camden": (51.551, -0.159),
    "City of London": (51.515, -0.092), "Croydon": (51.372, -0.099), "Ealing": (51.513, -0.309),
    "Enfield": (51.652, -0.081), "Greenwich": (51.483, 0.058), "Hackney": (51.545, -0.055),
    "Hammersmith and Fulham": (51.492, -0.223), "Haringey": (51.590, -0.111), "Harrow": (51.588, -0.334),
    "Havering": (51.577, 0.212), "Hillingdon": (51.534, -0.452), "Hounslow": (51.468, -0.361),
    "Islington": (51.546, -0.106), "Kensington and Chelsea": (51.502, -0.194),
    "Kingston upon Thames": (51.386, -0.284), "Lambeth": (51.457, -0.123), "Lewisham": (51.445, -0.020),
    "Merton": (51.410, -0.188), "Newham": (51.525, 0.035), "Redbridge": (51.590, 0.082),
    "Richmond upon Thames": (51.442, -0.326), "Southwark": (51.473, -0.081), "Sutton": (51.362, -0.194),
    "Tower Hamlets": (51.515, -0.035), "Waltham Forest": (51.591, -0.018), "Wandsworth": (51.457, -0.192),
    "Westminster": (51.497, -0.137),
}

# Capitalised names as they appear in text -> borough. Ambiguous ones (Bank, Angel, Bow,
# Victoria) are left out; football club names are handled by SPORT below.
ALIASES = {
    "Barking and Dagenham": "Barking Dagenham Becontree",
    "Barnet": "Barnet Finchley Edgware Hendon Golders Green Mill Hill Colindale",
    "Bexley": "Bexley Bexleyheath Sidcup Erith Welling",
    "Brent": "Brent Wembley Kilburn Harlesden Willesden Neasden",
    "Bromley": "Bromley Orpington Beckenham Penge",
    "Camden": "Camden Kentish Town Hampstead King's Cross Kings Cross Euston Holborn Somers Town Swiss Cottage",
    "City of London": "City of London Moorgate Liverpool Street Barbican Cheapside Square Mile",
    "Croydon": "Croydon Purley Thornton Heath Norbury Addiscombe",
    "Ealing": "Ealing Acton Southall Greenford Hanwell Northolt",
    "Enfield": "Enfield Edmonton Palmers Green Southgate Ponders End",
    "Greenwich": "Greenwich Woolwich Eltham Charlton Thamesmead Plumstead",
    "Hackney": "Hackney Shoreditch Dalston Stoke Newington Homerton Hoxton Clapton",
    "Hammersmith and Fulham": "Hammersmith Shepherd's Bush Shepherds Bush White City Parsons Green",
    "Haringey": "Haringey Wood Green Crouch End Muswell Hill Hornsey Seven Sisters Tottenham Hale",
    "Harrow": "Harrow Wealdstone Stanmore Pinner",
    "Havering": "Havering Romford Hornchurch Upminster Rainham",
    "Hillingdon": "Hillingdon Uxbridge Heathrow Hayes Ruislip West Drayton",
    "Hounslow": "Hounslow Chiswick Feltham Isleworth",
    "Islington": "Islington Highbury Holloway Finsbury Park Archway Clerkenwell",
    "Kensington and Chelsea": "Kensington Notting Hill Earls Court Earl's Court Ladbroke Grove Grenfell South Kensington",
    "Kingston upon Thames": "Kingston upon Thames Surbiton New Malden",
    "Lambeth": "Lambeth Brixton Clapham Vauxhall Stockwell Streatham Kennington Waterloo",
    "Lewisham": "Lewisham Deptford Catford New Cross Sydenham Forest Hill Brockley",
    "Merton": "Merton Wimbledon Mitcham Morden Colliers Wood",
    "Newham": "Newham Stratford East Ham Canning Town Forest Gate Plaistow Beckton Silvertown",
    "Redbridge": "Redbridge Ilford Woodford Wanstead",
    "Richmond upon Thames": "Richmond upon Thames Twickenham Teddington Barnes Kew",
    "Southwark": "Southwark Peckham Bermondsey Camberwell Dulwich Elephant and Castle Rotherhithe Walworth",
    "Sutton": "Sutton Cheam Carshalton Wallington",
    "Tower Hamlets": "Tower Hamlets Canary Wharf Whitechapel Poplar Bethnal Green Limehouse Wapping Mile End Isle of Dogs Spitalfields",
    "Waltham Forest": "Waltham Forest Walthamstow Leyton Leytonstone Chingford",
    "Wandsworth": "Wandsworth Tooting Balham Battersea Putney Nine Elms",
    "Westminster": "Westminster Soho Mayfair Covent Garden Oxford Street Marylebone Paddington Pimlico "
                   "Trafalgar Square Leicester Square Piccadilly Circus Whitehall Downing Street Regent Street",
}
# Multi-word names are matched before their parts.
MULTI = ["City of London", "Barking and Dagenham", "Kingston upon Thames", "Richmond upon Thames",
         "Hammersmith and Fulham", "Kensington and Chelsea", "Kentish Town", "King's Cross", "Kings Cross",
         "Somers Town", "Swiss Cottage", "Liverpool Street", "Square Mile", "Thornton Heath", "Golders Green",
         "Mill Hill", "Palmers Green", "Ponders End", "Stoke Newington", "Shepherd's Bush", "Shepherds Bush",
         "White City", "Parsons Green", "Wood Green", "Crouch End", "Muswell Hill", "Seven Sisters",
         "Tottenham Hale", "West Drayton", "Finsbury Park", "Notting Hill", "Earls Court", "Earl's Court",
         "Ladbroke Grove", "South Kensington", "New Malden", "New Cross", "Forest Hill", "Colliers Wood",
         "East Ham", "Canning Town", "Forest Gate", "Elephant and Castle", "Tower Hamlets", "Canary Wharf",
         "Bethnal Green", "Mile End", "Isle of Dogs", "Waltham Forest", "Nine Elms", "Covent Garden",
         "Oxford Street", "Trafalgar Square", "Leicester Square", "Piccadilly Circus", "Downing Street",
         "Regent Street", "Thornton Heath"]
LOOKUP = {}
for b, s in ALIASES.items():
    rest = s
    for m in MULTI:
        if m in rest:
            LOOKUP[m] = b
            rest = rest.replace(m, " ")
    for w in rest.split():
        LOOKUP[w] = b
NAME_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(LOOKUP, key=len, reverse=True)) + r")\b")
SPORT = re.compile(r"\b(fc|f\.c\.|premier league|championship|match|goal|kick-off|v\.? |vs\.? |"
                   r"manager|striker|midfielder|defender|transfer|wsl|lionesses)\b", re.I)


def place_of(text):
    """Most-mentioned borough in the text, or None. Sport stories are not placed by name,
    since club names (Fulham, Brentford, West Ham...) aren't where things happen."""
    if not text or SPORT.search(text):
        return None
    counts = {}
    for m in NAME_RE.findall(text):
        b = LOOKUP[m]
        counts[b] = counts.get(b, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]


def nearest(lat, lon, max_km=12):
    best, bd = None, max_km
    for b, (la, lo) in BOROUGHS.items():
        d = km((lat, lon), (la, lo))
        if d < bd:
            best, bd = b, d
    return best


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def place_for_item(item):
    if item.get("lat") is not None:
        p = nearest(item["lat"], item["lon"])
        if p:
            return p
    return place_of((item.get("title") or "") + " " + (item.get("text") or ""))
