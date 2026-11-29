"""A closed grammar maps transcripts to catalog actions. It never writes."""
import re
import unicodedata
from dataclasses import dataclass

CATALOG = {
    "engine oil": ("ఇంజిన్ ఆయిల్", "oil", "ఆయిల్"),
    "labour": ("లేబర్", "labor", "service charge", "labour charge"),
    "front brake pads": ("ముందు బ్రేక్ ప్యాడ్లు", "front brake pad", "front pads"),
    "rear brake pads": ("వెనుక బ్రేక్ ప్యాడ్లు", "rear brake pad", "rear pads"),
    "spark plug": ("స్పార్క్ ప్లగ్", "plug"),
    "air filter": ("ఎయిర్ ఫిల్టర్", "filter"),
    "chain lube": ("చైన్ లూబ్", "chain lubrication"),
}
BRAKES = {"brake pad", "brake pads", "pads", "బ్రేక్ ప్యాడ్లు", "బ్రేక్ ప్యాడ్స్"}
SMALL = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
TELUGU = {"వంద": 100, "నూట యాభై": 150, "రెండు వందలు": 200, "రెండు వందల యాభై": 250,
          "మూడు వందలు": 300, "నాలుగు వందలు": 400, "ఐదు వందలు": 500,
          "ఆరు వందలు": 600, "ఏడు వందలు": 700, "ఎనిమిది వందలు": 800,
          "తొమ్మిది వందలు": 900, "వెయ్యి": 1000}

@dataclass(frozen=True)
class Action:
    kind: str
    target: str = ""
    paise: int = 0

class Clarify(ValueError):
    pass

def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)
    text = re.sub(r"[!?।]+$", "", text.strip())
    if text.endswith(".") and not text[-2:-1].isdigit():
        text = text[:-1]
    return " ".join(text.split())

def short_number(words: str) -> int | None:
    if words in SMALL:
        return SMALL[words]
    if words in TENS:
        return TENS[words]
    head, _, tail = words.partition(" ")
    if head in TENS and 1 <= SMALL.get(tail, -1) <= 9:
        return TENS[head] + SMALL[tail]
    match = re.fullmatch(r"(\w+) hundred(?: (?:and )?(.+))?", words)
    if match and 1 <= SMALL.get(match[1], -1) <= 9:
        rest = short_number(match[2]) if match[2] else 0
        if rest is not None and rest < 100:
            return SMALL[match[1]] * 100 + rest
    return None

def amount(text: str) -> int:
    text = re.sub(r"^(?:₹|rs\.? |inr )\s*|\s+(?:rupees?|రూపాయలు|రూపాయల|రూపాయలు మాత్రమే)$", "", text)
    if text.endswith("."):
        text = text[:-1]
    paise = 0
    if re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?", text):
        whole, _, fraction = text.replace(",", "").partition(".")
        paise = int(whole) * 100 + int(fraction.ljust(2, "0"))
    else:
        words = text.replace("-", " ")
        number = TELUGU.get(words)
        if number is None:
            number = short_number(words)
        if number is None:
            match = re.fullmatch(r"(\w+) thousand(?: (?:and )?(.+))?", words)
            if match and SMALL.get(match[1], 0) > 0:
                rest = short_number(match[2]) if match[2] else 0
                if rest is not None:
                    number = SMALL[match[1]] * 1000 + rest
        if number is not None:
            paise = number * 100
    if not 0 < paise <= 10_000_000:
        raise Clarify("Give one exact amount in rupees, for example 250 or 250.50.")
    return paise

def item(label: str, candidates: list[str]) -> str:
    if label in BRAKES:
        matches = [key for key in candidates if key.endswith("brake pads")]
    else:
        matches = [key for key in candidates if label == key or label in CATALOG[key]]
    if len(matches) > 1:
        raise Clarify("Which item: " + " or ".join(matches) + "?")
    if not matches:
        raise Clarify("Name an exact item, for example engine oil, front brake pads or labour.")
    return matches[0]

SIMPLE = {
    "review": ("review", "review job card", "show total", "మొత్తం చెప్పు", "రివ్యూ"),
    "save": ("save", "save job card", "finalize", "సేవ్ చేయి"),
    "confirm": ("confirm", "yes", "yes confirm", "అవును", "కన్ఫర్మ్"),
    "cancel": ("cancel", "no", "cancel that", "వద్దు", "రద్దు"),
    "undo": ("undo", "undo last change", "అన్డు", "వెనక్కి తీసుకో"),
}

def parse(raw: str, existing: list[str]) -> Action:
    text = normalize(raw)
    for kind, aliases in SIMPLE.items():
        if text in aliases:
            return Action(kind)
    match = re.fullmatch(r"(?:new job(?: card)?(?: for)?|create job(?: card)? for|కొత్త జాబ్(?: కార్డ్)?) (.+)", text)
    if match:
        vehicle = match[1].removesuffix(".")
        if re.fullmatch(r"(?:[a-z]{2}[ -]?\d{1,2}[ -]?[a-z]{1,3}[ -]?\d{1,4}|activa|jupiter|access|splendor|pulsar|dio|ntorq)(?: [a-z0-9]{1,10})?", vehicle):
            return Action("create", vehicle.upper())
        raise Clarify("Give one vehicle model or registration, for example New job for Activa.")
    match = re.fullmatch(r"(?:add|జోడించు) (.+?) (?:for |at )?((?:₹|rs\.? )?[0-9].*|(?:[a-z]+|[ఁ-౿]+).*)", text)
    if match or text.endswith((" జోడించు", " పెట్టు")):
        body = text.split(" ", 1)[1] if match else text.rsplit(" ", 1)[0]
        labels = sorted({*CATALOG, *(a for aliases in CATALOG.values() for a in aliases), *BRAKES}, key=len, reverse=True)
        for label in labels:
            if body.startswith(label + " "):
                value = re.sub(r"^(?:for|at) ", "", body[len(label) + 1:])
                return Action("add", item(label, list(CATALOG)), amount(value))
        raise Clarify("Say Add, one catalog item, and its exact price.")
    match = re.fullmatch(r"(?:set|change) (.+?) (?:to|at) (.+)", text)
    if not match:
        match = re.fullmatch(r"(.+?) (.+?) (?:చేయి|మార్చు)", text) if not text.startswith(("పేమెంట్ ", "చెల్లింపు ")) else None
        if match:
            # Telugu amounts can have multiple tokens, as can the item alias.
            labels = sorted({*existing, *(a for key in existing for a in CATALOG[key]), *BRAKES}, key=len, reverse=True)
            for label in labels:
                if text.startswith(label + " "):
                    value = text[len(label) + 1:].rsplit(" ", 1)[0]
                    return Action("set", item(label, existing), amount(value))
            match = None
    if match:
        return Action("set", item(match[1], existing), amount(match[2]))
    match = re.fullmatch(r"(?:remove|delete|తొలగించు) (.+)|(.+) తీసేయి", text)
    if match:
        return Action("remove", item(match[1] or match[2], existing))
    match = re.fullmatch(r"(?:record payment(?: of)?|add payment(?: of)?|payment|paid|received|పేమెంట్|చెల్లింపు) (.+)", text)
    if not match:
        match = re.fullmatch(r"(.+) (?:చెల్లించారు|పేమెంట్)", text)
    if match:
        return Action("payment", paise=amount(match[1]))
    raise Clarify("Give one command at a time, for example Add engine oil for 650.")

