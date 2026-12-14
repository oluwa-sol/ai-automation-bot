"""Fixed email templates for the accounting niche (Document Chaser offer).

No AI writes these emails. The only per-firm facts are checked on the firm's own
website: its everyday name and that it does personal / individual tax returns.
UK, US and Australia each get their own deadline and documents.
Emails are drafted for review and sent by hand from dami@automatesit.co.
"""

import os
import re

from v2 import config
from v2.enrich import _is_generic
from v2.gap import short_name

DEMO_URL = "https://youtu.be/c3VCUS2RGwg"

# Evidence that the firm prepares personal tax returns (the first line of the email depends on it).
PERSONAL_TAX_RE = re.compile(
    r"self[\s-]?assessment|personal tax|individual tax|individual (income )?tax returns?|"
    r"personal (income )?tax returns?|form 1040|\b1040\b|individual returns?|"
    r"tax returns? for individuals|sole traders?|landlords?", re.I)

# National and multi-office firms. Too big to need a small done-for-you build.
BIG_FIRM_NAMES = re.compile(
    r"\b(azets|bdo|kpmg|deloitte|pwc|pricewaterhouse|ernst|\bey\b|grant thornton|rsm|mazars|forvis|"
    r"crowe|moore kingston|moore stephens|haines watts|menzies|bishop fleming|saffery|bdo|baker tilly|"
    r"cla\b|cliftonlarsonallen|h&r block|h & r block|jackson hewitt|liberty tax|cbiz|plante moran|"
    r"armanino|eide bailly|ryan llc|bentleys|pitcher partners|william buck|nexia|hlb|"
    r"taxassist|tax assist|ets tax|itp accounting|etax|hood sweeney)\b", re.I)
BIG_FIRM_URL = re.compile(r"/(our-)?(locations|offices)/|/en-(uk|gb|us|au)/", re.I)


def big_firm(lead: dict) -> str:
    """Return a reason if this looks like a national chain or multi-office firm, else ''."""
    m = BIG_FIRM_NAMES.search(lead.get("name", ""))
    if m:
        return m.group(0)
    if BIG_FIRM_URL.search(lead.get("website", "")):
        return "multi-office website"
    return ""


COMPANY_RE = re.compile(r"\b(ltd|limited|llp|plc)\b\.?", re.I)

TEMPLATES = {
    "UK": {
        "subject": "self assessment documents at {name}",
        "opener": "How much of January at {name} goes on chasing self assessment clients for P60s and bank statements that never arrive on time?",
    },
    "US": {
        "subject": "tax season documents at {name}",
        "opener": "How much of tax season at {name} goes on chasing clients for W-2s, 1099s and receipts that never arrive on time?",
    },
    "AU": {
        "subject": "tax time documents at {name}",
        "opener": "How much of tax time at {name} goes on chasing clients for income statements and receipts that never arrive on time?",
    },
}

# No link in the first email (links hurt deliverability). The demo link goes in the reply once they say yes.
ASK = "Want me to send the 1-minute demo?"

# Follow-ups are sent by hand as replies in the same thread (day 4 and day 9).
FU1_LINE = {
    "UK": "Most practices lose the most January hours on the last few clients, the ones who need four or five reminders before they send anything.",
    "US": "Most practices lose the most tax-season hours on the last few clients, the ones who need four or five reminders before they send anything.",
    "AU": "Most practices lose the most tax-time hours on the last few clients, the ones who need four or five reminders before they send anything.",
}


def short_sig(ctry: str) -> str:
    """Follow-ups need the opt-out too, and the postal address for US leads (CAN-SPAM)."""
    address = os.environ.get("POSTAL_ADDRESS", "").strip() if ctry == "US" else ""
    return "Damilola" + (f"\n{address}" if address else "") + "\n\n" + OPT_OUT


def followups(greet: str, name: str, ctry: str) -> tuple[str, str]:
    fu1 = "\n\n".join([greet,
        "One more thought. " + FU1_LINE[ctry] + " That's the part this handles, and each reminder only asks for what that client still owes.",
        "Happy to send the 1-minute demo if it's useful.",
        short_sig(ctry)])
    fu2 = "\n\n".join([greet,
        "Last note from me on this. If chasing client documents ever becomes a headache before "
        f"the deadline, just reply to this email and I'll set up a version for {name} to try.",
        short_sig(ctry)])
    return fu1, fu2


MIDDLE = ("I build automations that do this kind of chasing. One I set up for a client's overdue invoices "
          "cut late payments by 65% and saved over 60 hours a month. I've now built the same idea for tax "
          "documents. Each client gets their own checklist, reminders only ask for what's still missing, "
          "you see who is done in one tracker, and you approve every message before it goes out.")


def country(location: str) -> str:
    if config.is_us(location):
        return "US"
    if "australia" in location.lower():
        return "AU"
    return "UK"


OPT_OUT = 'If this is not useful, just reply "no thanks" and I won\'t email again.'


def signature(ctry: str) -> str:
    """Name only. The postal address is required by CAN-SPAM, so US emails only.
    The opt-out line stays for every country (UK GDPR art. 21, Australian Spam Act)."""
    address = os.environ.get("POSTAL_ADDRESS", "").strip() if ctry == "US" else ""
    return "Damilola Akinbobola" + (f"\n{address}" if address else "") + "\n\n" + OPT_OUT


def pick_email(lead: dict, ctry: str) -> tuple[str, str]:
    """Return (email, reason_if_skipped). UK partnerships and sole traders are individuals
    under PECR, so for UK firms that aren't Ltd/LLP we only use a shared business inbox."""
    emails = lead.get("site_emails") or []
    if not emails:
        return "", "no email"
    if ctry != "UK" or COMPANY_RE.search(lead["name"]):
        return emails[0], ""
    generic = [e for e in emails if _is_generic(e)]
    if generic:
        return generic[0], ""
    return "", "UK firm not shown as Ltd/LLP and only a personal email found"


CASE_STUDY_URL = "automatesit.co/case-studies/document-chaser"
FULL_SIG = "Warm regards,\nDamilola Akinbobola\nFounder | automatesit.co"


def uk_greeting(lead: dict, name: str, email: str) -> str:
    """Name only when that person owns the inbox (same rule as freight). Guessing names
    from the email's local part produced greetings like 'Hi Tirupur,' (a city)."""
    first = (lead.get("contact_name") or "").split(" ")[0]
    if len(first) >= 3 and first.isalpha() and email.split("@")[0].lower().startswith(first.lower()):
        return f"Hi {first},"
    return f"Hi {name} team,"


def uk_sequence(lead: dict, name: str, email: str, evidence: str) -> dict:
    """UK Document Chaser sequence (approved 11 Dec 2026): question + offer video,
    then video link + free 7-day trial, then close the loop."""
    hi = uk_greeting(lead, name, email)
    end = FULL_SIG + "\n\n" + OPT_OUT
    body = "\n\n".join([hi,
        "How many of your self-assessment clients are you still chasing for paperwork before 31 January?",
        "I built a system for accounting practices that sends each client a checklist and an upload link, files "
        "what they send into the right folder, and reminds them automatically, listing only what's still missing. "
        "After three reminders it flags the client for a call. You approve every message, and documents stay in "
        "your own Google Drive.",
        "Mind if I send over a 60-second video showing how it works?", end])
    fu1 = "\n\n".join([hi,
        f"Here's the short video I mentioned: {CASE_STUDY_URL}",
        "The easiest way to judge it is on your own clients. I can set it up for 7 days, free, on a handful of "
        "your self-assessment clients. You approve every message, and you decide after.",
        "Would you want me to set it up?", end])
    fu2 = "\n\n".join([hi,
        f"Last note from me. If chasing paperwork isn't a problem at {name} this year, no worries at all. If that "
        "changes before the deadline, just reply here and the free 7-day trial is yours.", end])
    return {"subject": f"Self-assessment paperwork at {name}", "body": body, "email": email,
            "fu1": fu1, "fu2": fu2, "evidence": f"UK: site mentions \"{evidence}\"", "skip": ""}


def build(lead: dict, location: str, greet: str) -> dict:
    """Return {subject, body, email, evidence, skip}. skip is a reason string when we must not draft."""
    ctry = country(location)
    if ctry == "US" and not os.environ.get("POSTAL_ADDRESS", "").strip():
        return {"skip": "US lead but POSTAL_ADDRESS is not set"}
    m = PERSONAL_TAX_RE.search(lead.get("site_text", ""))
    if not m:
        return {"skip": "no sign on their site that they do personal tax returns"}
    email, why = pick_email(lead, ctry)
    if not email:
        return {"skip": why}
    name = re.sub(r"[\s,]+(ltd|limited|llp|plc|inc|llc|pllc|pty|pty ltd|p\.?c\.?)\.?$", "", short_name(lead["name"]), flags=re.I).strip()
    if ctry == "UK":
        return uk_sequence(lead, name, email, m.group(0))
    t = TEMPLATES[ctry]
    body = "\n\n".join([greet, t["opener"].format(name=name), MIDDLE, ASK, signature(ctry)])
    fu1, fu2 = followups(greet, name, ctry)
    return {"subject": t["subject"].format(name=name), "body": body, "email": email, "fu1": fu1, "fu2": fu2,
            "evidence": f"{ctry}: site mentions \"{m.group(0)}\"", "skip": ""}
