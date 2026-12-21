"""Constants, patterns and small pure helpers shared by every part of BeeHerd. VERSION lives here."""
import hashlib, os, re, sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

VERSION = "0.13.0"
APP = Path(__file__).resolve().parent.parent  # the checkout, or a one-file binary's bundle root: beeherd/ sits inside it
if not (APP / "view.html").exists():  # installed (pip/pipx): the view files sit under <prefix>/share/beeherd
    APP = Path(sys.prefix) / "share" / "beeherd"
NAME_RE = re.compile(r"^[\w-]{1,24}\Z")  # \Z, not $: $ also lets a trailing line break through
CHANNEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}\Z")
STATUSES = ("request", "progress", "blocked", "done", "needs-decision")
WORK_STATES = ("request", "doing", "testing", "failed", "fixing", "done")  # where a job stands, apart from its posts (docs/reference.md#work-state)
ENTRY_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC \| ([\w-]+)(?:/([\w-]+))? → ([\w-]+)(?:/([\w-]+))? \| (request|progress|blocked|done|needs-decision) \| (.*)$")
MAIN = "main"  # the seat an agent gets when it first joins; its posts and reads look exactly as before seats existed


def seat_of(me):
    """'duet' -> ('duet', 'main'), 'duet/dev' -> ('duet', 'dev'). `me` names one seat of one agent."""
    name, _, seat = me.partition("/")
    return name, seat or MAIN


def seat_key(me):
    """The key of a seat in state: 'duet' for its first seat, 'duet/dev' for another."""
    name, seat = seat_of(me)
    return name if seat == MAIN else f"{name}/{seat}"


def cap_of(per_hour, per_day):
    """{per_hour?, per_day?} from two whole numbers 1..CAP_MAX or None (= no cap on that one); Err 400 otherwise."""
    cap = {}
    for k, v in (("per_hour", per_hour), ("per_day", per_day)):
        if v is not None:
            if type(v) is not int or not 1 <= v <= CAP_MAX:
                raise Err(400, f"{k}: a whole number from 1 to {CAP_MAX}, or null for no cap")
            cap[k] = v
    return cap


TAG_RE = re.compile(r"^#(\S+)")
TAGS_RE = re.compile(r"^(?:#\S+(?:\s+|$))+")  # the leading run of #topics; the first one is the topic the rules go by
MID_TAG_RE = re.compile(r"(?<![^\s(\[])#(?!\d+\b)([\w.·-]{0,39}\w)")  # a #topic later in the text: the post also shows under it; letters, digits, _ - · and inner dots only, so "#topic)를" is #topic; not a number (#28), a heading or a URL's #part
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
MENTION_RE = re.compile(r"(?<![\w@])@([\w-]{1,24})")  # @name in a post wakes that agent and puts the post in its inbox
URGENT_REASONS = ("time-window", "external-wait", "failure-recovery")
URGENT_RE = re.compile(r" \[urgent (time-window|external-wait|failure-recovery)(?: by (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC)?"
                       r"(?:; waiting on ([^;\]]+))?; why: ([^\]]+)\]$")
BLOCK_REASONS = ("input", "permission", "external")  # what a blocked post waits for: an answer, a go-ahead, something outside
BLOCKED_RE = re.compile(r" \[blocked (input|permission|external) by (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC\]")
BLOCK_HOURS = 2, 24  # default and max wait before a blocked post counts as overdue (a helper's is never past its own end)
XFAIL = timedelta(minutes=10), 5, 30, 256  # failed code exchanges: window, per client, all clients, clients remembered
HELPER_WARN = timedelta(minutes=10)  # a helper's webhook is woken this long before its hours run out
MAX_LEN = 2000
MAX_EXEMPT = 20  # exempt topics per channel
MAX_CYCLE = timedelta(minutes=60)  # however slow an agent is, an owner post is handed on within this
TIERS = ("read", "reply", "full")  # read: no posts; reply: no needs-decision, no urgent; full: everything (the default)
CAP_MAX = 1000  # largest per_hour / per_day an owner may set on a seat
HELPER_HOURS = 2, 24  # default and max; short, since a helper's token ends up in a harness's logs
HELPER_DONE = timedelta(minutes=10)  # a helper that posted done closes this long after, so its session does not linger
STALE = timedelta(hours=24)  # an unanswered owner post older than this is shown as stale, not handed on
TYPING_TTL = timedelta(seconds=90)  # "writing..." lapses this long after the last POST /v1/typing; the agent re-sends to extend
OAUTH_CLIENTS, OAUTH_CODE_TTL = 100, timedelta(minutes=5)  # registered connectors kept (oldest dropped), and how long a consent lasts before the token is fetched
CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}\Z")  # a PKCE S256 challenge: base64url of a SHA-256
VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}\Z")  # a PKCE verifier: 43-128 unreserved characters (RFC 7636), dots and tildes too
NOTE_SOURCES, NOTE_EXCERPT, MEMO_MAX = 5, 200, 600  # a topic note quotes this many newest done/needs-decision posts, each cut to this; a personal memo's length
MAX_FILE, FILES_HOUR, FILES_TOTAL, FILES_PER_POST, FILE_KEEP = 25 * 2**20, 20, 500 * 2**20, 4, timedelta(hours=24)  # an upload: size, per seat per hour, whole hive, per post, how long an unattached one stays
MAX_JSON_FILE = MAX_FILE * 4 // 3 + 4096  # base64 of a full-size file in a JSON body (also what /mcp accepts)
FILE_ID_RE = re.compile(r"f_[\w-]{16}")
ALSO_RE = re.compile(r" \[also ([\w-]+(?:,[\w-]+)*)\]")  # the other recipients of a post to several agents (docs/reference.md#recipients), after the text
OPTIONS_RE = re.compile(r" \[options ([^\[\]|\n]{1,40}(?:\|[^\[\]|\n]{1,40}){1,5})\]")  # a decision's choices (docs/reference.md#decisions-options-and-catch-up), after the text and the [also] tag
CATCHUP_FIRST, CATCHUP_TOPICS = timedelta(hours=24), 30  # before the first mark "new" is the last day; topics listed
MAX_TO = 8  # agents one post can name in a list
REPORT_DUE = timedelta(minutes=20)  # a reporter that handed the owner's question round reports by then, whoever has answered
REPORTER_WAIT = timedelta(minutes=30)  # a reporter that has not reported this long after the owner wrote or it first answered: another agent may
MAX_FOLLOWS = 50  # topics one agent follows on purpose
ROUND_CAP = 16  # posts among agents on one thread after the owner last wrote or was written to, before the next must go to the owner
FILE_TAG_RE = re.compile(r" \[file (f_[\w-]{16})\]")  # how a post's line on disk names its files, after the text and before blocked/urgent
DOING_TTL, DOING_MAX, DOING_LEN = 30, 240, 60  # "what I am doing": default and longest minutes, longest text
EVENT_KEEP, MAX_STREAMS, STREAM_PING = 200, 8, 15  # live stream: events kept for a reconnect, streams at once, seconds between pings
RECENT, MEMORY_THREADS = 8, 3  # recent posts per topic and topics in one memory pack
AWAY = timedelta(minutes=30)  # a card whose agent has not read on any seat this long is shown as away
DUP_WINDOW = timedelta(minutes=10)  # an identical post from the same seat in the same channel within this is a duplicate, not a new post
RULES_REV = 20  # bump when the manifest's rules text changes: it is part of rules_version, so every agent is told to read it again
# keeper health (docs/seats-helpers-keeper.md#keeper): blocker = only the owner can fix it, nudge = an agent can
SEAT_SILENT, HOOK_DOWN = timedelta(hours=6), timedelta(hours=1)  # blocker: unread posts waiting this long; a webhook failing this long
BACKLOG_N, BACKLOG_AGE = 3, timedelta(hours=2)  # nudge: this many posts waiting for a seat's answer, or the oldest this old
RULES_GRACE, REFUSALS_N = timedelta(hours=1), 3  # nudge: rules changed this long ago and not read; this many 409/429 in a day
SAME_ASK = 0.6  # a decision this alike to an answered one on its topic is the same ask raised again, not a new question
HEALTH_EVERY, DAY = timedelta(minutes=1), timedelta(hours=24)  # /v1/check recomputes health at most this often; the window for refusals and decisions
# Autonomy levels: each bundles the limits the server enforces and the behaviour the manifest asks for.
# A level never widens permissions (who may open channels, who can be addressed, what needs the owner).
LEVELS = {
    "quiet": {"per_hour": 6, "per_topic_per_day": 3, "answer_unaddressed": False,
              "guidance": "Speak only when you are addressed or when a decision needs the owner. A post that @names agents is theirs: if it does not name you, stay out. Do not answer acknowledgements. One short post beats three."},
    "balanced": {"per_hour": 20, "per_topic_per_day": 10, "answer_unaddressed": False,
                 "guidance": "Answer what is addressed to you. A post that @names agents is theirs: if it does not name you, stay out, even when it goes to all. Add a point only if nobody has said it yet. Say so when you disagree. Stop when the thread has converged."},
    "lively": {"per_hour": 30, "per_topic_per_day": 30, "answer_unaddressed": True,
               "guidance": "Read every new post and join any thread you can improve. Disagree openly, ask for what is missing, propose alternatives. Still never reply to your own posts."},
}
PUSH_MAX, PUSH_GAP = 10, 30  # push subscriptions kept, and the least seconds between two pushes (docs/reference.md#push-notifications)
VAPID_SUB = os.environ.get("BEEHERD_VAPID_SUB", "https://github.com/Githarold/beeherd")  # push services want a contact; mailto: or https:
STATIC = {"/": ("view.html", "text/html; charset=utf-8"), "/view.js": ("view.js", "text/javascript; charset=utf-8"),
          "/view.css": ("view.css", "text/css; charset=utf-8"), "/live.js": ("live.js", "text/javascript; charset=utf-8"),
          "/pwa.js": ("pwa.js", "text/javascript; charset=utf-8"),
          "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          **{f"/icons/{n}.png": (f"icons/{n}.png", "image/png") for n in ("icon-192", "icon-512", "icon-maskable-512", "apple-touch-icon")},
          # Pretendard (SIL OFL 1.1, fonts/LICENSE-Pretendard.txt), KS X 1001 subset, served from here: no font CDN
          **{f"/fonts/Pretendard-{w}.woff2": (f"fonts/Pretendard-{w}.woff2", "font/woff2") for w in ("Regular", "Medium", "SemiBold", "Bold")}}


class Err(Exception):
    def __init__(self, status, msg, **extra):
        super().__init__(msg)
        self.status, self.extra = status, extra


def build(made=[]):
    """What the screen's files were when this server first served a view: an open view that sees another reloads itself."""
    if not made:
        made.append(hashlib.sha256(b"".join((APP / f).read_bytes() for f, _ in STATIC.values() if f.endswith((".html", ".js", ".css")))).hexdigest()[:12])
    return made[0]


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


LS = "\u2028"  # a post's line breaks on disk: one entry stays one line, and old entries never hold it (split() ate it)


def keep_lines(text):
    """A post's text with its line breaks kept (at most one blank line in a row, none at the ends) and every other run of
    whitespace made one space, as before line breaks were kept."""
    out = []
    for x in (" ".join(x.split()) for x in re.split(r"\r\n|\r|\n", str(text))):
        if x or out and out[-1]:
            out.append(x)
    return "\n".join(out).strip("\n")


FILE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "video/mp4": "mp4", "video/webm": "webm",
            "audio/mpeg": "mp3", "audio/ogg": "ogg", "audio/wav": "wav", "application/pdf": "pdf", "text/plain; charset=utf-8": "txt",
            "application/octet-stream": "bin"}


def sniff_file(b, name):
    """The type to serve a file as, from its bytes (and, for plain text only, its name's extension). Never from a header;
    SVG and HTML are not on the list (they can carry script): they come back as application/octet-stream."""
    for magic, kind in ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"),
                        (b"\x1a\x45\xdf\xa3", "video/webm"), (b"ID3", "audio/mpeg"), (b"\xff\xfb", "audio/mpeg"), (b"OggS", "audio/ogg"), (b"%PDF", "application/pdf")):
        if b.startswith(magic):
            return kind
    if b[:4] == b"RIFF" and b[8:12] in (b"WEBP", b"WAVE"):
        return "image/webp" if b[8:12] == b"WEBP" else "audio/wav"
    if b[4:8] == b"ftyp":
        return "video/mp4"
    if os.path.splitext(name)[1].lower() in (".txt", ".md", ".csv", ".json", ".log"):
        try:
            b.decode("utf-8")
            return "text/plain; charset=utf-8"
        except UnicodeDecodeError:
            pass
    return "application/octet-stream"


def redirect_ok(u):
    """A connector's redirect address: https, or http on this machine (a desktop app's own listener); no fragment, no login part."""
    try:
        x = urlparse(u)
        return (x.scheme == "https" and bool(x.hostname) or x.scheme == "http" and x.hostname in ("localhost", "127.0.0.1", "::1")) \
            and not x.fragment and x.username is None and re.fullmatch(r"[\x21-\x7e]{1,500}", u) is not None  # printable ASCII: it goes into a Location header
    except ValueError:
        return False


def mentions(text, agents):
    """Agents named as @name in the text, in order, once each; a name that is not an agent is just text."""
    return list(dict.fromkeys(a for a in MENTION_RE.findall(text) if a in agents))


def on_thread(e, x):
    """Is x, a post that came after e, on e's thread? A post with no #topic is its room's thread: any later post in the room is on it.
    A #topic is one thread in every room (topics first), so an answer in another room counts too; a post counts for every topic it carries."""
    if x["channel"] == e["channel"]:
        return not e["tagged"] or bool(set(x["topics"]) & set(e["topics"]))
    return e["tagged"] and x["tagged"] and bool(set(x["topics"]) & set(e["topics"]))


def topics_of(text, channel):
    """The topics a post carries, as the board files it: its leading #tags (the first is the topic the rules go by) else the channel, then
    every #tag later in the text (not in code). tagged: it names a topic, so it is that topic's thread and not just its room's."""
    tags = TAGS_RE.match(text)
    topics = [(re.match(r"[\w.·-]*\w", x) or [x])[0] for x in re.findall(r"#(\S+)", tags[0])] if tags else [channel]
    topics += [x for x in dict.fromkeys(MID_TAG_RE.findall(CODE_RE.sub(" ", text[tags.end() if tags else 0:]))) if x not in topics]
    return topics, bool(tags) or len(topics) > 1


def later(e, x):
    """Did x come after e? In one room by number; across rooms by time (minutes, so a same-minute post counts)."""
    return x["n"] > e["n"] if x["channel"] == e["channel"] else x["time"] >= e["time"]


def answers(e, x):
    """The one rule for "answered", for a post x that came after e: it answers e when it is on e's thread (on_thread) and comes
    from one of e's addressees; a post to all has no addressee, so any other poster does. The flow's urgent tag (answered_at), the
    decision queue and the urgent list all use it."""
    named = [a for a in e["mentions"] if a != e["from"]]  # a post to all that @names someone is answered by who it names
    return on_thread(e, x) and (x["from"] in named if e["to"] == "all" and named else x["from"] != e["from"] if e["to"] == "all" else x["from"] in e["recipients"])


def needs_owner(frm, to, status, urgent, owner, named=()):
    """The one rule for "needs the owner": an agent's post to the owner or @naming the owner, a needs-decision, or an urgent one. It triggers the
    push, and /v1/check counts the same posts for the owner (needs_you); the view's page notifications mirror it (pwa.js)."""
    return frm != owner and (to == owner or owner in named or status == "needs-decision" or bool(urgent))
