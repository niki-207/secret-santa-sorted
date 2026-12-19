"""
Secret Santa, Sorted - backend (AWS Lambda, Python 3.12)

One Lambda handles every route (API Gateway HTTP API -> $default route).
Data lives in one DynamoDB table with partition key `groupId` (String).
  - group item:  groupId = "<id>"
  - token item:  groupId = "TOKEN#<token>"  -> points to (group, participant)
For local tests set env LOCAL=1 to use an in-memory store instead of DynamoDB.
"""
import json
import os
import random
import re
import secrets

# --------------------------------------------------------------------------
# 1. CORE ALGORITHM (pure Python, no AWS) - this is the "hard part"
# --------------------------------------------------------------------------

def pair_key(a, b):
    return frozenset((a, b))


def make_draw(ids, forbidden, rng=None):
    """
    Return {giver: giftee} so that everyone gives once and receives once,
    nobody draws themselves, and no forbidden pair is used.
    forbidden: set of frozenset({a, b}) (applies in both directions).
    Returns None if no valid draw exists.
    Randomised backtracking (most-constrained giver first).
    """
    rng = rng or random.Random()
    ids = list(ids)
    if len(ids) < 2:
        return None

    def ok(a, b):
        return a != b and pair_key(a, b) not in forbidden

    options = {g: [r for r in ids if ok(g, r)] for g in ids}
    for g in ids:
        rng.shuffle(options[g])
    order = sorted(ids, key=lambda g: len(options[g]))  # fewest choices first

    result, taken = {}, set()

    def solve(i):
        if i == len(order):
            return True
        g = order[i]
        for r in options[g]:
            if r in taken:
                continue
            result[g] = r
            taken.add(r)
            if solve(i + 1):
                return True
            taken.discard(r)
            del result[g]
        return False

    return dict(result) if solve(0) else None


def repair_dropout(assignments, dropped, forbidden, rng=None):
    """
    Remove `dropped` from a finished draw, changing as few assignments as possible.
    Returns (new_assignments, changed_givers) or (None, None) if impossible.

    A = the person who was giving to `dropped` (now has no giftee)
    B = the person `dropped` was giving to (now has no giver)
    Best case: A simply gives to B -> exactly ONE assignment changes.
    """
    rng = rng or random.Random()
    if dropped not in assignments:
        return dict(assignments), []

    a = next(g for g, r in assignments.items() if r == dropped)
    b = assignments[dropped]
    new = {g: r for g, r in assignments.items() if g != dropped and r != dropped}
    # `a` has no giftee now. If a == dropped's giver chain is trivial (2 people), fail.
    remaining = set(new) | {a}
    if len(remaining) < 2:
        return None, None

    def ok(x, y):
        return x != y and pair_key(x, y) not in forbidden

    # Case 1: A simply gives to B (one change)
    if ok(a, b):
        new[a] = b
        return new, [a]

    # Case 2: swap with one other giver C  (two changes): a -> C's giftee, C -> b
    others = [c for c in new if c != a]
    rng.shuffle(others)
    for c in others:
        gc = new[c]
        if ok(a, gc) and ok(c, b):
            new[a] = gc
            new[c] = b
            return new, [a, c]

    # Case 3: fall back to a brand-new draw among the remaining people
    redraw = make_draw(list(remaining), forbidden, rng)
    if redraw is None:
        return None, None
    changed = [g for g in redraw if assignments.get(g) != redraw[g]]
    return redraw, changed


# --------------------------------------------------------------------------
# 2. STORAGE (DynamoDB in AWS, in-memory for local tests)
# --------------------------------------------------------------------------

class MemoryStore:
    def __init__(self):
        self.items = {}

    def get(self, key):
        return json.loads(json.dumps(self.items[key])) if key in self.items else None

    def put(self, item):
        self.items[item["groupId"]] = json.loads(json.dumps(item))


class DynamoStore:
    def __init__(self, table_name):
        import boto3  # available by default in the Lambda runtime
        self.table = boto3.resource("dynamodb").Table(table_name)

    def get(self, key):
        return self.table.get_item(Key={"groupId": key}).get("Item")

    def put(self, item):
        self.table.put_item(Item=item)


_store = None


def get_store():
    global _store
    if _store is None:
        if os.environ.get("LOCAL") == "1":
            _store = MemoryStore()
        else:
            _store = DynamoStore(os.environ.get("TABLE_NAME", "SantaGroups"))
    return _store


# --------------------------------------------------------------------------
# 3. API HELPERS
# --------------------------------------------------------------------------

HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,X-Organizer-Token",
    "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
}


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def respond(status, body):
    return {"statusCode": status, "headers": HEADERS, "body": json.dumps(body)}


def new_id(n=6):
    return secrets.token_hex(n // 2 + 1)[:n]


def clean(text, limit=60):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def active_ids(group):
    return [p["id"] for p in group["participants"] if p["active"]]


def forbidden_set(group):
    return {pair_key(a, b) for a, b in group["forbidden"]}


def load_group(group_id):
    g = get_store().get(group_id)
    if not g:
        raise ApiError(404, "Group not found")
    return g


def require_organizer(group, event):
    sent = (event.get("headers") or {})
    token = sent.get("x-organizer-token") or sent.get("X-Organizer-Token")
    if not token or not secrets.compare_digest(token, group["organizerToken"]):
        raise ApiError(403, "Organizer token missing or wrong")


# --------------------------------------------------------------------------
# 4. ROUTES
# --------------------------------------------------------------------------

def create_group(body):
    name = clean(body.get("name")) or "Secret Santa"
    budget = clean(body.get("budget"), 30)
    names = [clean(n) for n in body.get("participants", []) if clean(n)]
    if len(names) < 3:
        raise ApiError(400, "Add at least 3 participants")
    if len(set(n.lower() for n in names)) != len(names):
        raise ApiError(400, "Participant names must be different")

    group_id = new_id(8)
    participants = [{"id": f"p{i+1}", "name": n, "token": secrets.token_urlsafe(12),
                     "wishlist": "", "active": True} for i, n in enumerate(names)]
    by_name = {p["name"].lower(): p["id"] for p in participants}

    forbidden = []
    for pair in body.get("forbidden", []):
        if len(pair) == 2:
            a, b = by_name.get(clean(pair[0]).lower()), by_name.get(clean(pair[1]).lower())
            if a and b and a != b:
                forbidden.append([a, b])

    group = {"groupId": group_id, "name": name, "budget": budget,
             "organizerToken": secrets.token_urlsafe(16),
             "participants": participants, "forbidden": forbidden,
             "assignments": {}, "status": "draft"}

    # Fail early if the rules make a draw impossible
    if make_draw([p["id"] for p in participants], forbidden_set(group)) is None:
        raise ApiError(400, "These rules make a valid draw impossible. Remove some forbidden pairs.")

    store = get_store()
    store.put(group)
    for p in participants:
        store.put({"groupId": f"TOKEN#{p['token']}", "group": group_id, "pid": p["id"]})
    return 201, {"groupId": group_id, "organizerToken": group["organizerToken"],
                 "participants": [{"id": p["id"], "name": p["name"], "token": p["token"]}
                                  for p in participants]}


def organizer_view(group_id, event):
    g = load_group(group_id)
    require_organizer(g, event)
    # NOTE: assignments are deliberately NEVER returned here (organizer must not see them)
    return 200, {"groupId": g["groupId"], "name": g["name"], "budget": g["budget"],
                 "status": g["status"],
                 "participants": [{"id": p["id"], "name": p["name"], "token": p["token"],
                                   "active": p["active"], "hasWishlist": bool(p["wishlist"])}
                                  for p in g["participants"]]}


def run_draw(group_id, event):
    g = load_group(group_id)
    require_organizer(g, event)
    if g["status"] == "drawn":
        raise ApiError(400, "Draw already done")
    result = make_draw(active_ids(g), forbidden_set(g))
    if result is None:
        raise ApiError(400, "No valid draw exists with the current rules")
    g["assignments"], g["status"] = result, "drawn"
    get_store().put(g)
    return 200, {"status": "drawn"}


def dropout(group_id, body, event):
    g = load_group(group_id)
    require_organizer(g, event)
    pid = body.get("participantId")
    person = next((p for p in g["participants"] if p["id"] == pid and p["active"]), None)
    if not person:
        raise ApiError(404, "Active participant not found")
    if len(active_ids(g)) <= 3:
        raise ApiError(400, "At least 3 people are needed")

    changed = 0
    if g["status"] == "drawn":
        new, changed_givers = repair_dropout(g["assignments"], pid, forbidden_set(g))
        if new is None:
            raise ApiError(400, "Could not repair the draw with the current rules")
        g["assignments"], changed = new, len(changed_givers)
    person["active"] = False
    get_store().put(g)
    # Only a COUNT is returned - the organizer never learns who changed.
    return 200, {"removed": person["name"], "assignmentsChanged": changed}


def me_view(token):
    t = get_store().get(f"TOKEN#{token}")
    if not t:
        raise ApiError(404, "Invalid link")
    g = load_group(t["group"])
    me = next(p for p in g["participants"] if p["id"] == t["pid"])
    out = {"name": me["name"], "groupName": g["name"], "budget": g["budget"],
           "status": g["status"], "active": me["active"], "wishlist": me["wishlist"]}
    if g["status"] == "drawn" and me["active"]:
        giftee_id = g["assignments"].get(me["id"])
        giftee = next(p for p in g["participants"] if p["id"] == giftee_id)
        out["giftee"] = {"name": giftee["name"], "wishlist": giftee["wishlist"]}
    return 200, out


def save_wishlist(token, body):
    t = get_store().get(f"TOKEN#{token}")
    if not t:
        raise ApiError(404, "Invalid link")
    g = load_group(t["group"])
    me = next(p for p in g["participants"] if p["id"] == t["pid"])
    me["wishlist"] = clean(body.get("wishlist"), 500)
    get_store().put(g)
    return 200, {"saved": True}


# --------------------------------------------------------------------------
# 5. LAMBDA ENTRY POINT
# --------------------------------------------------------------------------
#  POST /groups                      create group
#  GET  /groups/{id}                 organizer dashboard   (X-Organizer-Token header)
#  POST /groups/{id}/draw            run the draw          (X-Organizer-Token header)
#  POST /groups/{id}/dropout         remove participant    (X-Organizer-Token header)
#  GET  /me/{token}                  participant page / reveal
#  PUT  /me/{token}/wishlist         save wishlist

def lambda_handler(event, context=None):
    try:
        http = event.get("requestContext", {}).get("http", {})
        method = (http.get("method") or event.get("httpMethod") or "GET").upper()
        path = (event.get("rawPath") or event.get("path") or "/").rstrip("/") or "/"
        parts = [p for p in path.split("/") if p]
        raw = event.get("body") or "{}"
        try:
            body = json.loads(raw)
        except ValueError:
            raise ApiError(400, "Body must be valid JSON")
        event["headers"] = {k.lower(): v for k, v in (event.get("headers") or {}).items()}

        if method == "OPTIONS":
            return respond(200, {})
        if method == "POST" and parts == ["groups"]:
            return respond(*create_group(body))
        if method == "GET" and len(parts) == 2 and parts[0] == "groups":
            return respond(*organizer_view(parts[1], event))
        if method == "POST" and len(parts) == 3 and parts[0] == "groups" and parts[2] == "draw":
            return respond(*run_draw(parts[1], event))
        if method == "POST" and len(parts) == 3 and parts[0] == "groups" and parts[2] == "dropout":
            return respond(*dropout(parts[1], body, event))
        if method == "GET" and len(parts) == 2 and parts[0] == "me":
            return respond(*me_view(parts[1]))
        if method == "PUT" and len(parts) == 3 and parts[0] == "me" and parts[2] == "wishlist":
            return respond(*save_wishlist(parts[1], body))
        raise ApiError(404, "Route not found")
    except ApiError as e:
        return respond(e.status, {"error": e.message})
    except Exception as e:  # never leak internals
        print("ERROR", repr(e))
        return respond(500, {"error": "Something went wrong"})
