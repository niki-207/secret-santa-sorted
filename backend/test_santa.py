import json, os, random, unittest
os.environ["LOCAL"] = "1"
import lambda_function as lf


def call(method, path, body=None, org=None):
    ev = {"requestContext": {"http": {"method": method}}, "rawPath": path,
          "headers": {"X-Organizer-Token": org} if org else {},
          "body": json.dumps(body) if body is not None else None}
    r = lf.lambda_handler(ev)
    return r["statusCode"], json.loads(r["body"])


def valid(assign, forbidden):
    gifts = list(assign.values())
    return (len(set(gifts)) == len(gifts) and set(gifts) == set(assign)
            and all(g != r and lf.pair_key(g, r) not in forbidden for g, r in assign.items()))


class AlgoTests(unittest.TestCase):
    def test_draw_many_random(self):
        for seed in range(300):
            rng = random.Random(seed)
            ids = [f"p{i}" for i in range(rng.randint(3, 12))]
            forb = {lf.pair_key(*rng.sample(ids, 2)) for _ in range(rng.randint(0, 4))}
            d = lf.make_draw(ids, forb, rng)
            if d is not None:
                self.assertTrue(valid(d, forb))

    def test_impossible_returns_none(self):
        ids = ["a", "b", "c"]
        forb = {lf.pair_key("a", "b"), lf.pair_key("a", "c")}  # a can give to nobody
        self.assertIsNone(lf.make_draw(ids, forb))

    def test_dropout_changes_only_one(self):
        ids = [f"p{i}" for i in range(8)]
        forb = set()
        for seed in range(200):
            rng = random.Random(seed)
            d = lf.make_draw(ids, forb, rng)
            x = rng.choice(ids)
            new, changed = lf.repair_dropout(d, x, forb, rng)
            rest = [i for i in ids if i != x]
            self.assertTrue(valid(new, forb) and set(new) == set(rest))
            unchanged = [g for g in rest if d[g] == new[g]]
            self.assertGreaterEqual(len(unchanged), len(rest) - 2)

    def test_dropout_always_valid_with_rules(self):
        ids = [f"p{i}" for i in range(7)]
        for seed in range(300):
            rng = random.Random(seed)
            forb = {lf.pair_key(*rng.sample(ids, 2)) for _ in range(3)}
            d = lf.make_draw(ids, forb, rng)
            if d is None:
                continue
            x = rng.choice(ids)
            new, _ = lf.repair_dropout(d, x, forb, rng)
            if new is not None:
                rest = [i for i in ids if i != x]
                self.assertTrue(valid(new, forb) and set(new) == set(rest))


class ApiFlowTests(unittest.TestCase):
    def setUp(self):
        lf._store = lf.MemoryStore()

    def make(self):
        s, g = call("POST", "/groups", {"name": "Friends", "budget": "Rs 500",
                    "participants": ["Riya", "Aman", "Priya", "Sam", "Neha"],
                    "forbidden": [["Riya", "Aman"]]})
        self.assertEqual(s, 201)
        return g

    def test_full_flow(self):
        g = self.make()
        org, gid = g["organizerToken"], g["groupId"]
        tok = {p["name"]: p["token"] for p in g["participants"]}

        for n, t in tok.items():
            s, _ = call("PUT", f"/me/{t}/wishlist", {"wishlist": f"{n}'s wish"})
            self.assertEqual(s, 200)

        s, dash = call("GET", f"/groups/{gid}", org=org)
        self.assertEqual(s, 200)
        self.assertNotIn("assignments", json.dumps(dash))   # organizer can't see draw

        self.assertEqual(call("POST", f"/groups/{gid}/draw", org="wrong")[0], 403)
        self.assertEqual(call("POST", f"/groups/{gid}/draw", org=org)[0], 200)
        self.assertEqual(call("POST", f"/groups/{gid}/draw", org=org)[0], 400)

        s, dash = call("GET", f"/groups/{gid}", org=org)
        self.assertNotIn("giftee", json.dumps(dash))

        gifts = {}
        for n, t in tok.items():
            s, me = call("GET", f"/me/{t}")
            self.assertEqual(s, 200)
            gifts[n] = me["giftee"]["name"]
            self.assertTrue(me["giftee"]["wishlist"].endswith("wish"))
        self.assertEqual(sorted(gifts.values()), sorted(tok))
        self.assertNotEqual(gifts["Riya"], "Aman")
        self.assertNotEqual(gifts["Aman"], "Riya")
        self.assertTrue(all(k != v for k, v in gifts.items()))

        # Drop one person (need >3 active, so add nothing: 4 -> would leave 3, allowed)
        pid = next(p["id"] for p in g["participants"] if p["name"] == "Sam")
        s, out = call("POST", f"/groups/{gid}/dropout", {"participantId": pid}, org=org)
        self.assertEqual(s, 200)
        if True:
            self.assertLessEqual(out["assignmentsChanged"], 2)
            after = {}
            for n, t in tok.items():
                if n == "Sam":
                    continue
                after[n] = call("GET", f"/me/{t}")[1]["giftee"]["name"]
            self.assertNotIn("Sam", after.values())
            self.assertEqual(sorted(after.values()), sorted(after))
            self.assertEqual(call("GET", f"/me/{tok['Sam']}")[1]["active"], False)

    def test_impossible_dropout_is_refused_and_state_kept(self):
        s, g = call("POST", "/groups", {"participants": ["Riya", "Aman", "Priya", "Sam"],
                    "forbidden": [["Riya", "Aman"]]})
        org, gid = g["organizerToken"], g["groupId"]
        call("POST", f"/groups/{gid}/draw", org=org)
        tok = {p["name"]: p["token"] for p in g["participants"]}
        before = {n: call("GET", f"/me/{t}")[1]["giftee"]["name"] for n, t in tok.items()}
        sam = next(p["id"] for p in g["participants"] if p["name"] == "Sam")
        s, out = call("POST", f"/groups/{gid}/dropout", {"participantId": sam}, org=org)
        self.assertEqual(s, 400)
        after = {n: call("GET", f"/me/{t}")[1]["giftee"]["name"] for n, t in tok.items()}
        self.assertEqual(before, after)

    def test_validation(self):
        self.assertEqual(call("POST", "/groups", {"participants": ["A", "B"]})[0], 400)
        self.assertEqual(call("POST", "/groups", {"participants": ["A", "A", "B"]})[0], 400)
        self.assertEqual(call("GET", "/me/nope")[0], 404)
        self.assertEqual(call("GET", "/nothing")[0], 404)
        s, _ = call("POST", "/groups", {"participants": ["A", "B", "C"],
                    "forbidden": [["A", "B"], ["A", "C"]]})
        self.assertEqual(s, 400)  # impossible rules caught at creation

    def test_options_cors(self):
        s, _ = call("OPTIONS", "/groups")
        self.assertEqual(s, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
