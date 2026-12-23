"""Freight Autopilot leads: small and mid-size independent freight forwarders in the UK and UAE.

Two ways in, one pipeline and one sheet tab ("Freight Leads"):
    python -m v2.freight                         # Google Maps searches below
    python -m v2.freight --limit 10
    python -m v2.freight --import leads.csv      # any list: trade show exhibitors, BIFA, LinkedIn finds
                                                 # columns: name, website, city, country (UK/UAE), source

Each lead gets a channel:
    UAE + a WhatsApp number  -> WHATSAPP (sent by hand from the WhatsApp Business app)
    otherwise                -> EMAIL    (UK: company inbox rules for PECR)
Sends nothing. Messages are filled in later.
"""

import argparse
import csv
import re
from datetime import date

import gspread

from scraper import scrape_maps
from v2 import config
from v2.accounting import pick_email
from v2.enrich import enrich
from v2.draft import greeting
from v2.queue import _retry, open_queue

TAB = "Freight Leads"          # UK (and any non-UAE) leads
TAB_UAE = "Freight Leads UAE"  # UAE leads, split out 2026-12-07
COLUMNS = ["Status", "Channel", "Business", "City", "Country", "Website", "Phone", "WhatsApp",
           "Email", "Contact", "Reviews", "Source", "Why it fits", "Message", "Date Added",
           "Sent", "FU1 Sent", "Notes", "Subject", "FU1 Text", "FU2 Text"]

MIN_REVIEWS = 3          # small forwarders have few Google reviews
MAX_REVIEWS = 200        # more than this is a big operation (Al Fares, 1,168 reviews; Elite Shipping, 218, too big)
LISTINGS_PER_SEARCH = 15
MAX_PER_RUN = 30
# UAE is the main channel since Dec 2026 (WhatsApp replies ~30%); UK gets a small daily share.
COUNTRY_CAP = {"UAE": 30, "UK": 0}  # UK freight paused 11 Dec 2026: all focus on UAE

UAE_SEARCHES = [
    ("freight forwarder", "Dubai, UAE"),
    ("freight forwarding company", "Jebel Ali, Dubai, UAE"),
    ("freight forwarding company", "Al Qusais, Dubai, UAE"),
    ("cargo company", "Deira, Dubai, UAE"),
    ("freight forwarder", "Al Quoz, Dubai, UAE"),
    ("freight forwarder", "Dubai Airport Freezone, UAE"),
    ("logistics company", "Ras Al Khor, Dubai, UAE"),
    ("shipping company", "Bur Dubai, UAE"),
    ("freight forwarder", "Al Karama, Dubai, UAE"),
    ("freight forwarder", "Umm Ramool, Dubai, UAE"),
    ("cargo company", "Port Saeed, Dubai, UAE"),
    ("freight forwarder", "Dubai Investment Park, UAE"),
    ("logistics company", "Al Garhoud, Dubai, UAE"),
    ("freight forwarding company", "Business Bay, Dubai, UAE"),
    ("freight forwarder", "Sharjah, UAE"),
    ("cargo company", "Al Nahda, Sharjah, UAE"),
    ("freight forwarder", "Ajman, UAE"),
    ("freight forwarder", "Abu Dhabi, UAE"),
    ("freight forwarder", "Mussafah, Abu Dhabi, UAE"),
    ("freight forwarder", "Ras Al Khaimah, UAE"),
    ("freight forwarder", "Fujairah, UAE"),
    ("freight forwarder", "Al Ain, UAE"),
    ("cargo company", "Al Muhaisnah, Dubai, UAE"),
    ("customs clearance company", "Dubai, UAE"),
    ("sea freight company", "Dubai, UAE"),
    ("air cargo company", "Dubai, UAE"),
]
# 21 Dec 2026: the 26 fixed searches were exhausted (Maps shows ~top 20 each, mostly
# already in the sheet). Cross more business types with the main areas, plus new zones,
# so each search surfaces a different top 20.
UAE_EXTRA_TERMS = ["cargo services", "shipping and logistics", "sea freight", "air cargo",
                   "customs clearance", "logistics company", "freight forwarder"]
UAE_EXTRA_AREAS = [
    "Deira, Dubai, UAE", "Port Saeed, Dubai, UAE", "Al Qusais, Dubai, UAE", "Al Quoz, Dubai, UAE",
    "Jebel Ali, Dubai, UAE", "Jebel Ali Free Zone (JAFZA), Dubai, UAE", "Dubai South, UAE",
    "International City, Dubai, UAE", "Al Karama, Dubai, UAE", "Ras Al Khor, Dubai, UAE",
    "Sharjah, UAE", "Sharjah Airport Freezone (SAIF), UAE", "Hamriyah Free Zone, Sharjah, UAE",
    "Umm Al Quwain, UAE", "Ajman, UAE", "Mussafah, Abu Dhabi, UAE",
    "KIZAD Khalifa Port, Abu Dhabi, UAE", "Abu Dhabi, UAE",
]
_have = set(UAE_SEARCHES)
UAE_SEARCHES += [(t, a) for a in UAE_EXTRA_AREAS for t in UAE_EXTRA_TERMS if (t, a) not in _have]
FREIGHT_TIME_BUDGET = 45 * 60  # seconds; the GitHub job has 90 min shared with accounting
UK_SEARCHES = [
    ("freight forwarder", "Felixstowe, UK"),
    ("freight forwarder", "Southampton, UK"),
    ("freight forwarder", "Manchester, UK"),
    ("freight forwarder", "Hounslow, UK"),          # Heathrow
    ("freight forwarder", "Birmingham, UK"),
    ("freight forwarder", "Liverpool, UK"),
    ("freight forwarder", "Coventry, UK"),
    ("freight forwarder", "Leeds, UK"),
    ("freight forwarder", "Glasgow, UK"),
    ("freight forwarder", "Tilbury, UK"),
]


def _rotate(lst):
    """Start at a different search each day, so the same areas don't eat the whole run."""
    # Jump ~55 searches a day (about one run's worth in the time budget) so days don't overlap.
    k = (date.today().toordinal() * 55) % len(lst)
    return lst[k:] + lst[:k]


SEARCHES = _rotate(UAE_SEARCHES)  # add + _rotate(UK_SEARCHES) to resume UK freight

# House movers, relocation firms and unrelated shops that Maps returns for cargo searches (22 Dec 2026).
NOT_FORWARDER = re.compile(r"\b(movers?|packers?|moving|relocations?|removals?|t.?shirts?|uniforms?|furniture|documents? clearing|typing|chillers?|dubai trade)\b", re.I)

# Global and national networks: too big to need us, and the inbox goes to a central team.
BIG_NAMES = re.compile(
    r"\b(dhl|dsv|kuehne|nagel|maersk|schenker|ceva|expeditors|nippon express|bollor|agility|aramex|"
    r"kerry logistics|geodis|hellmann|rhenus|panalpina|c\.?h\.? robinson|ups|fedex|tnt|yusen|nyk|"
    r"sinotrans|toll group|gac|al futtaim|emirates skycargo|dp world|transworld|kintetsu|cmacgm|cma cgm|"
    r"msc|hapag|evergreen|cosco|one line|flexport|db schenker|seko|crane worldwide|scan global|"
    r"bertling|damco|apex logistics|savino del bene|dachser|fr8|cargolux|consolidated shipping services|redington|sharaf|compass logistics|cli middle east|"
    r"lulu|kanoo|al naboodah|al futtaim|gulftainer)\b|\bcorporate office\b", re.I)
BIG_SITE = re.compile(r"offices in (over |more than )?\d{2,} countries|\d{3,} offices|"
                      r"(over|more than) \d{1,3},\d{3} (employees|staff|people)|"
                      # 'a team of 250+ professionals', '120 employees', '15 branches across'
                      r"\b([1-9]\d{2,}|[5-9]\d)\+? (employees|staff|professionals|team members)\b|"
                      r"\b\d{2,} (branches|offices) (across|in|worldwide)", re.I)

UAE_MOBILE = re.compile(r"^(?:\+?971|0)\s*5\d")


def country_of(location: str) -> str:
    return "UAE" if re.search(r"\b(uae|dubai|sharjah|abu dhabi|ajman|jebel ali)\b", location, re.I) else "UK"


def digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def site_matches_name(lead: dict) -> bool:
    """Maps listings sometimes link to another company's website (22 Dec: Lak Derana Cargo
    linked to syn-pros.com, so we pitched a building-material trader). Trust a website's
    WhatsApp only if the domain shares a word with the business name."""
    dom = re.sub(r"^https?://(www\.)?", "", (lead.get("website") or "").lower()).split("/")[0]
    dom = re.sub(r"[^a-z]", "", dom.rsplit(".", 2)[0] if "." in dom else dom)
    words = [w for w in re.findall(r"[a-z]{3,}", (lead.get("name") or "").lower())
             if w not in {"llc", "the", "and", "cargo", "shipping", "services", "logistics", "freight", "transport", "general", "trading"}]
    return bool(dom) and any(w[:5] in dom for w in words)


def whatsapp_for(lead: dict, ctry: str) -> tuple[str, str]:
    """Return (number, how we know). Only UAE leads are pitched on WhatsApp."""
    if ctry != "UAE":
        return "", ""
    ph = (lead.get("phone") or "").strip()
    if lead.get("whatsapp") and (site_matches_name(lead) or not UAE_MOBILE.search(ph.replace(" ", ""))):
        return lead["whatsapp"], "WhatsApp link on website"
    if UAE_MOBILE.search(ph.replace(" ", "")):
        d = digits(ph)
        d = "971" + d[1:] if d.startswith("05") else d
        return d, "UAE mobile on Google listing (check it's on WhatsApp)"
    return "", ""


def open_tab(name: str = TAB):
    ws = open_queue(config.SHEET_NAME, config.QUEUE_TAB).spreadsheet
    try:
        tab = ws.worksheet(name)
    except gspread.WorksheetNotFound:
        tab = ws.add_worksheet(name, rows=2000, cols=len(COLUMNS))
    if _retry(tab.row_values, 1) != COLUMNS:
        _retry(tab.update, values=[COLUMNS], range_name="A1")
    return tab


def clean_name(name: str) -> str:
    """Maps names are often keyword-stuffed: "Alma Cargo Services | Best Logistics Company in Dubai"."""
    return re.split(r"\s*[|]\s*|\s*-\s+(?=best|top|freight|cargo|shipping|logistics)", name.strip(), maxsplit=1, flags=re.I)[0].strip()


LEGAL_WORDS = {"llc", "l", "c", "fzco", "fze", "fzc", "fz", "dmcc", "ltd", "limited", "co", "company", "est",
               "trading", "group", "branch", "br", "head", "office", "main", "warehouse", "the", "and", "uae",
               "dubai", "sharjah", "ajman", "jafza", "deira", "abu", "dhabi", "jebel", "ali"}


def name_key(name: str) -> str:
    """'MAC World Logistic LLC' and 'Mac World Logistic' -> 'mac world logistic'.
    Drops legal suffixes, branch/location words, brackets, Arabic text and anything after a comma or dash."""
    n = re.sub(r"\(.*?\)", " ", name.lower())
    n = re.split(r",|\s[-|–]\s|\|", n)[0].replace("&", " and ")
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    words = [w for w in n.split() if w not in LEGAL_WORDS]
    return " ".join(words)


def phone_key(p: str) -> str:
    d = re.sub(r"\D", "", str(p or ""))
    return d[-9:] if len(d) >= 9 else ""


def domain_key(url: str) -> str:
    m = re.match(r"(?:https?://)?(?:www\.)?([^/?#]+)", str(url or "").strip().lower())
    return m.group(1) if m and "." in m.group(1) else ""


def lead_keys(name="", phone="", whatsapp="", website="") -> set:
    """Every way we might recognise a company we've already contacted."""
    keys = {"n:" + name_key(name)} if name_key(name) else set()
    keys |= {"p:" + k for k in (phone_key(phone), phone_key(whatsapp)) if k}
    if domain_key(website):
        keys.add("d:" + domain_key(website))
    return keys


def build(lead: dict, location: str, source: str, seen: set) -> dict | None:
    lead["name"] = clean_name(lead["name"])
    name = lead["name"]
    if lead_keys(name, lead.get("phone", ""), "", lead.get("website", "")) & seen:
        print(f"  [skip] already in sheet (same name, phone or website): {name}")
        return None
    try:
        n_reviews = int(lead.get("reviews") or 0)
    except ValueError:
        n_reviews = 0
    if n_reviews > MAX_REVIEWS:
        print(f"  [skip] {n_reviews} reviews, too big: {name}")
        return None
    m = NOT_FORWARDER.search(name)
    if m:
        print(f"  [skip] not a freight forwarder ({m.group(0)}): {name}")
        return None
    m = BIG_NAMES.search(name)
    if m:
        print(f"  [skip] big network ({m.group(0)}): {name}")
        return None
    lead = enrich(lead)
    if not lead.get("site_ok"):
        print(f"  [skip] website did not load: {name}")
        return None
    big = BIG_SITE.search(lead.get("site_text", ""))
    if big:
        print(f"  [skip] large firm ('{big.group(0)}'): {name}")
        return None

    ctry = country_of(location)
    wa, wa_note = whatsapp_for(lead, ctry)
    email, why_no = pick_email(lead, ctry) if lead.get("site_emails") else ("", "no email on site")
    # Prefer the company inbox (enquiries@, sales@, quotes@, info@) over a random staff address:
    # sites that list the whole team would otherwise hand us e.g. the compliance manager.
    inbox = next((e for e in lead.get("site_emails", []) if re.match(r"(enquir|sales|quote|info|contact|hello|ops|operations|export|import|freight|bookings?)", e.split("@")[0], re.I)), "")
    if inbox:
        email = inbox
    channel = "WHATSAPP" if wa else ("EMAIL" if email else "")
    status = "REVIEW"
    if ctry == "UAE" and not wa:
        # No WhatsApp: don't cold-email the site inbox (bounces hurt the domain). The user
        # finds a direct decision-maker email on Apollo instead. Site email kept in Notes only.
        channel, status = "EMAIL", "NEED EMAIL"
        wa_note = (f"No WhatsApp. Find decision-maker email on Apollo. Site email (unverified): {email}"
                   if email else "No WhatsApp. Find decision-maker email on Apollo.")
        email = ""
    if not channel:
        print(f"  [skip] no WhatsApp or usable email ({why_no}): {name}")
        return None
    keys = lead_keys(name, lead.get("phone", ""), wa, lead.get("website", ""))
    if keys & seen:  # the WhatsApp number found on the site may match one we already messaged
        print(f"  [skip] already in sheet (same WhatsApp number): {name}")
        return None

    fits = []
    if lead.get("reviews"):
        fits.append(f"{lead['reviews']} Google reviews")
    if lead.get("contact_name"):
        fits.append(f"named contact {lead['contact_name']}")
    if lead.get("has_form") and not lead.get("chat_tools"):
        fits.append("quote form, no instant reply")
    if lead.get("slow_reply_text"):
        fits.append(f'site says "{lead["slow_reply_text"]}"')
    seen |= keys
    msg = messages({**lead, "site_emails": [email] if email else lead.get("site_emails", [])}, channel)
    return {**msg,
        "Status": status, "Channel": channel, "Business": name, "City": location, "Country": ctry,
        "Website": lead.get("website", ""), "Phone": lead.get("phone", ""), "WhatsApp": wa,
        "Email": email, "Contact": f"{lead.get('contact_name','')} ({lead.get('contact_title','')})".strip(" ()"),
        "Reviews": lead.get("reviews", ""), "Source": source, "Why it fits": "; ".join(fits),
        "Date Added": str(date.today()), "Notes": wa_note,
    }


OPT_OUT = "If this isn't useful, just reply \"no thanks\" and I won't email again."


def short_co(name: str) -> str:
    """'ARAFA CARGO - ABUDHABI' -> 'Arafa Cargo', 'GSC Cargo AbuDhabi Br' -> 'GSC Cargo'."""
    n = re.split(r"\s+[-|–]\s+|\s*\|\s*", name)[0]
    n = re.sub(r"[\s,]+(abu ?dhabi|dubai|sharjah|ajman)?\s*(br|branch)\.?$", "", n, flags=re.I)
    n = re.sub(r"[\s,]+(ltd|limited|llp|plc|llc|l\.l\.c|fze|fzco|fzc|fz-llc|dmcc)\.?$", "", n, flags=re.I).strip(" ,-")
    if n.isupper():
        n = " ".join(w.capitalize() if len(w) > 3 or w in ("AL", "EL") else w for w in n.split())
    return n


NL2 = "\n\n"


def messages(lead: dict, channel: str) -> dict:
    """Fixed pitches (Dec 2026). Iterate on these once replies come in."""
    co = short_co(lead["name"])
    if channel == "WHATSAPP":
        return {"Subject": "", "Message": NL2.join([
            f"Hi {co} team, quick question. When a shipper sends a quote request on WhatsApp late at night "
            "(or as an incomplete voice note), how much back and forth does it take to get the details needed to price it?",
            "I built a system for forwarders that replies within minutes on WhatsApp, email, and your site in the "
            "shipper's language. It collects missing details (weight, CBM, origin/destination, Incoterms) and logs a "
            "ready-to-price summary for your team.",
            "Can I drop a 60-second video here showing it in action?"]),
            # Touch 2 (day 4, no reply): go straight to the free trial, no "who should I send it to".
            "FU1 Text": (f"Hi {co} team, the easiest way to judge it is on your own enquiries. I can run it on your "
                         "WhatsApp/email/website for 7 days, free. Your team just watches what it does, and you decide "
                         "after.\n\nWould you want me to set it up?"),
            "FU2 Text": ""}
    hi = freight_greeting(lead, co)
    sig = "Warm regards,\nDamilola Akinbobola\nFounder | automatesit.co" + NL2 + OPT_OUT
    short_sig = sig
    return {
        "Subject": f"Quote requests at {co}",
        "Message": NL2.join([hi,
            f"How many quote requests reach {co} after 5pm, or arrive missing basic details, and end up slowing your team down?",
            "I built a system for freight forwarders that replies to incoming requests within minutes across email, your "
            "website form, and WhatsApp (including voice notes). It automatically asks the shipper for whatever is missing "
            "(weight, CBM, origin/destination, Incoterms) and logs a clean, ready-to-price summary in one tracker. Your "
            "team only prices and sends the quote.",
            "Mind if I send over a 60-second video showing how it works?", sig]),
        # Touch 2: go straight to the free trial (restating touch 1 added nothing).
        "FU1 Text": NL2.join([hi,
            "Here's the short video I mentioned, showing one quote request handled from start to finish: "
            "https://youtu.be/h-hbSH7syAM",
            "The easiest way to judge it is on your own enquiries. I can run it on your email, website form and "
            "WhatsApp for 7 days, free. Your team just watches what it does, and you decide after.",
            "Would you want me to set it up?", short_sig]),
        # Touch 3: short close-the-loop, trial still open.
        "FU2 Text": NL2.join([hi,
            f"Last note from me. If quote requests aren't a problem at {co} right now, no worries at all. If that "
            "changes, just reply here and the free 7-day trial is yours.", short_sig]),
    }


def freight_greeting(lead: dict, co: str) -> str:
    """Only greet by name when a real contact on the site owns the inbox. Guessing from the
    email's local part gave "Hi Tirupur," (a city) and "Hi Crating," (a department)."""
    email = (lead.get("site_emails") or [""])[0].lower()
    first = (lead.get("contact_name") or "").split(" ")[0]
    if len(first) >= 3 and first.isalpha() and email.split("@")[0].startswith(first.lower()):
        return f"Hi {first},"
    return f"Hi {co} team,"


def open_tabs():
    """Both tabs plus one 'seen' set across them, so a lead is never added twice."""
    tabs = {"UK": open_tab(TAB), "UAE": open_tab(TAB_UAE)}
    seen = set()
    col = {c: COLUMNS.index(c) for c in ("Business", "Website", "Phone", "WhatsApp")}
    for t in tabs.values():
        for r in _retry(t.get_all_values)[1:]:
            r = r + [""] * (len(COLUMNS) - len(r))
            seen |= lead_keys(r[col["Business"]], r[col["Phone"]], r[col["WhatsApp"]], r[col["Website"]])
    return tabs, seen


def tab_for(row, tabs):
    return tabs["UAE"] if str(row.get("Country", "")).strip().upper() in ("UAE", "UNITED ARAB EMIRATES") else tabs["UK"]


def run_maps(limit: int):
    tabs, seen = open_tabs()
    added = 0
    per = {"UAE": 0, "UK": 0}
    import time
    t0 = time.time()
    found = {}
    for category, location in SEARCHES:
        if added >= limit:
            break
        if time.time() - t0 > FREIGHT_TIME_BUDGET:
            print("\n[time] freight time budget used, stopping (rotation picks up here tomorrow)")
            break
        ctry = country_of(location)
        if per[ctry] >= COUNTRY_CAP.get(ctry, limit):
            continue
        print(f"\n[*] {category} / {location}")
        try:
            listings = scrape_maps(category, location, LISTINGS_PER_SEARCH, min_reviews=MIN_REVIEWS)
        except Exception as e:
            print(f"  [!] scrape failed: {e}")
            continue
        for lead in listings:
            if added >= limit or per[ctry] >= COUNTRY_CAP.get(ctry, limit):
                break
            try:
                row = build(lead, location, "Google Maps", seen)
            except Exception as e:
                print(f"  [!] {lead['name']}: {type(e).__name__}: {e}")
                continue
            if row:
                _retry(tab_for(row, tabs).append_rows, [[row.get(c, "") for c in COLUMNS]], value_input_option="RAW")
                added += 1
                per[ctry] += 1
                found[(category, location)] = found.get((category, location), 0) + 1
                print(f"  [+] {row['Channel']}: {row['Business']}")
        print(f"  [=] {found.get((category, location), 0)} new from this search")
    print(f"\n[done] {added} freight leads added (UAE {per['UAE']}, UK {per['UK']}).")
    for (c, l), n in sorted(found.items(), key=lambda x: -x[1]):
        print(f"  {n:>2}  {c} / {l}")


def run_import(path: str):
    """Leads from any list (trade show exhibitors, BIFA, LinkedIn). Same filters and enrichment."""
    tabs, seen = open_tabs()
    added = 0
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            site = (r.get("website") or "").strip()
            if site and not site.startswith("http"):
                site = "https://" + site
            loc = f"{r.get('city','').strip()}, {r.get('country','UK').strip()}"
            lead = {"name": r["name"].strip(), "website": site, "phone": r.get("phone", ""),
                    "reviews": "", "location": loc}
            try:
                row = build(lead, loc, r.get("source", "import").strip() or "import", seen)
            except Exception as e:
                print(f"  [!] {lead['name']}: {type(e).__name__}: {e}")
                continue
            if row:
                _retry(tab_for(row, tabs).append_rows, [[row.get(c, "") for c in COLUMNS]], value_input_option="RAW")
                added += 1
                print(f"  [+] {row['Channel']}: {row['Business']}")
    print(f"\n[done] {added} imported leads added ('{TAB}' / '{TAB_UAE}').")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=MAX_PER_RUN)
    p.add_argument("--import", dest="imp", help="CSV with name, website, city, country, source")
    a = p.parse_args()
    run_import(a.imp) if a.imp else run_maps(a.limit)
