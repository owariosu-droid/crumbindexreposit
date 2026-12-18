"""Classify a turn without querying the message index or invoking a model."""

import re
from dataclasses import dataclass
from search_engine import tokenize, STOP_WORDS


@dataclass(frozen=True)
class Route:
    kind: str
    follow: bool = False


def classify(question, last=None, follow=False):
    q = " ".join(question.lower().split()).strip(" ?!.")
    if re.fullmatch(
        r"(?:hi|hey|hello|howdy|thanks|thank you|good (?:morning|evening|afternoon))(?: crumbindex)?",
        q,
    ):
        return Route("social")
    if re.match(r"^(?:in general|generally speaking|using general knowledge)\b", q):
        return Route("general")
    if re.search(r"\bback to\b", q):
        return Route("server")
    if re.search(
        r"\b(?:schedules?|shifts?|availability|rota|work(?:ing)? hours)\b", q
    ) and re.search(r"\b(my|mine|previous|prior|old|our)\b", q):
        return Route("server")
    if (
        re.match(r"^(?:how (?:do|can|should) i|explain|what is|how does)\b", q)
        and re.search(
            r"\b(?:linux|python|sqlite|discord bots?|ubuntu|programming|ssh|javascript|windows)\b",
            q,
        )
        and not re.search(r"\b(?:our|this server|posted|here)\b", q)
    ):
        return Route("general")
    explicit = re.search(
        r"<[#@]\d+>|\b(?:our|here in|in here|this server|this channel|on here|"
        r"server (?:rules|info|history|announcements|policy|messages)|"
        r"(?:what are|show me) the (?:rules|guidelines)|(?:in|from) #\w+|"
        r"(?:our|server) announcements|what was said|(?:search|find) (?:for )?messages|"
        r"[\w -]+ (?:setup guide|roster|meeting notes)$|(?:the |my )?(?:schedule|shift) history|"
        r"(?:in|from|on) (?:the )?(?:server|channel|chat|discord history)|"
        r"(?:server|channel) (?:discussions?|posts?|files?)|(?:what|when|where) did we|"
        r"my (?:messages?|posts?|files?|[\w -]+ guide)|"
        r"(?:posted|uploaded|announced|shared|mentioned|agreed|decided)|"
        r"did (?:we|i|anyone|someone) (?:say|post|share|decide|agree|mention|send)|"
        r"(?:search|check|look up|find|summarize) (?:the |our )?(?:server|discord|messages|chat|archive)|"
        r"where (?:is|are|can i find) (?:the |our )?.*(?:guide|audio|file|document|link|roster)|"
        r"what did \w+ say|when is the next meeting)\b",
        q,
    )
    related = re.search(
        r"^(?:and |what about|how about|before that|show all|more$|older$|next page|"
        r"why$|when$|who$|where$|which one|what was the other|what about|how so|go on|continue|elaborate|tell me more|what else|"
        r"can you expand|can you clarify|what changed|compare (?:those|them)|summarize those|what time|what day|who said|what happened next)|\b(?:it|that|those|them|these|they|the same|the previous one)\b",
        q,
    )
    if explicit:
        return Route("server", bool(last == "server" and (follow or related)))
    if follow or related:
        if last:
            return Route(last, True)
        if follow or q in ("before that", "more", "next page", "show all"):
            return Route("clarify")
    return Route("general")


NOISE = set(
    "please could would should find look up search check server discord archive here channel posted post posts messages message shared share uploaded summarize tell give us show latest recent said announce announced anyone everyone send sent decide decided agreed according mine my work works expand elaborate continue details detail else clarify changed expand other ones those these them they earlier before previous old prior one time exact exactly really explain mean means".split()
)


def keywords(question):
    words = [
        w for w in tokenize(question) if len(w) > 1 and w not in STOP_WORDS | NOISE
    ]
    return list(dict.fromkeys(words))[:10]
