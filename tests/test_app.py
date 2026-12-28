import asyncio
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import build_db
from app import accounts, cloud, planner

WEEK = "2026-12-28"


class AppTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "test.db"
        build_db.build(self.path)
        patch = mock.patch.object(planner, "DB_PATH", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.con = planner.connect()
        self.user = accounts.create_user(self.con, "me@example.com", "correct horse")
        self.con.commit()
        self.recipes = {r["id"]: r for r in planner.list_recipes(self.con)}

    def tearDown(self):
        self.con.close()
        self.dir.cleanup()


class PlannerTest(AppTest):
    def put(self, day, meal, recipe, servings=2):
        planner.set_meal(self.con, self.user, WEEK, day, meal, recipe, servings)
        self.con.commit()

    def names(self, recipe_id):
        return [i["name"].lower() for i in planner.get_recipe(self.con, recipe_id)["ingredients"]]

    def suggest(self, **kw):
        return planner.suggest(self.con, self.user, WEEK, **{"seed": 1, **kw})

    def test_a_suggested_total_equals_the_grocery_list_after_adding_it(self):
        planner.set_meal(self.con, self.user, WEEK, 0, "dinner", "beef-stew", 6)
        planner.set_at_home(self.con, self.user, WEEK, ["salt"], True)
        p = self.suggest(servings=3, at_home=["rice", "eggs"])
        planner.apply_proposal(self.con, self.user, WEEK, p["meals"], [i["id"] for i in p["at_home"]])
        self.assertEqual(len(planner.get_week(self.con, self.user, WEEK)["meals"]), 21)
        self.assertAlmostEqual(planner.get_groceries(self.con, self.user, WEEK)["total"], p["grocery_total"], 2)
        self.assertAlmostEqual(planner.get_week(self.con, self.user, WEEK)["grocery_total"], p["grocery_total"], 2)

    def test_every_diet_is_respected(self):
        for diet, banned in planner.DIETS.items():
            p = self.suggest(diets=[diet])
            for m in p["meals"]:
                tags = {r[0] for r in self.con.execute("SELECT tag FROM recipe_tags WHERE recipe_id = ?", (m["recipe_id"],))}
                self.assertFalse(tags & banned, (diet, m["title"]))

    def test_budget_is_met_or_flagged(self):
        p = self.suggest(servings=2, budget=70, meal_types=["dinner"], at_home=["basics"])
        self.assertTrue(p["within_budget"])
        self.assertLessEqual(p["grocery_total"], 70)
        p = self.suggest(servings=6, budget=5)
        self.assertFalse(p["within_budget"])
        self.assertIn("over the budget", p["notes"][-1])

    def test_a_tight_budget_is_met_by_repeating_meals(self):
        build_db.build(self.path, include_imported=True)
        for seed in range(5):
            p = self.suggest(servings=2, budget=60, days=range(6), avoid=["beef", "pork", "turkey", "lamb", "seafood"], include=["chicken"], seed=seed)
            self.assertTrue(p["within_budget"], p["grocery_total"])
            self.assertGreaterEqual(len({m["recipe_id"] for m in p["meals"]}), 7)
            self.assertTrue([m for m in p["meals"] if "chicken" in " ".join(self.names(m["recipe_id"]))])

    def test_a_free_week_does_not_repeat_dinners(self):
        dinners = [m["recipe_id"] for m in self.suggest(meal_types=["dinner"])["meals"]]
        self.assertEqual(len(set(dinners)), 7)

    def test_planned_meals_are_kept_unless_asked(self):
        planner.set_meal(self.con, self.user, WEEK, 0, "dinner", "beef-stew", 6)
        self.assertNotIn((0, "dinner"), {(m["day"], m["meal_type"]) for m in self.suggest()["meals"]})
        self.assertIn((0, "dinner"), {(m["day"], m["meal_type"]) for m in self.suggest(replace=True)["meals"]})

    def test_avoid_and_time(self):
        for m in self.suggest(avoid=["mushrooms", "tomatoes", "nuts"], max_minutes=30)["meals"]:
            r = self.recipes[m["recipe_id"]]
            self.assertLessEqual(r["total_minutes"], 30)
            self.assertFalse([n for n in r["ingredient_names"] if "omato" in n or "ushroom" in n or "Peanut" in n])

    def test_words_match_the_right_groceries(self):
        self.assertEqual(planner.find_at_home(self.con, ["onions", "eggs"])[0], ["onion", "eggs"])
        ids, unclear = planner.find_at_home(self.con, ["beans", "unicorn"])
        self.assertEqual((ids, len(unclear)), ([], 2))
        self.assertNotIn("eggplant", planner.find_to_avoid(self.con, ["eggs"])[0])
        self.assertNotIn("black_pepper", planner.find_to_avoid(self.con, ["peppers"])[0])
        self.assertIn("mayo", planner.find_to_avoid(self.con, ["egg"])[0])

    def test_groceries_start_unmarked_and_can_be_marked_both_ways(self):
        def marked():
            return [i["ingredient_id"] for i in planner.get_groceries(self.con, self.user, WEEK)["items"] if i["at_home"]]
        self.con.execute("INSERT INTO pantry VALUES ('salt')")  # left over from an older version
        planner.set_meal(self.con, self.user, WEEK, 0, "dinner", "chicken-curry", 4)
        full = planner.get_groceries(self.con, self.user, WEEK)["total"]
        self.assertEqual(marked(), [])
        planner.set_at_home(self.con, self.user, WEEK, ["rice", "salt"], True)
        self.assertEqual(sorted(marked()), ["rice", "salt"])
        self.assertLess(planner.get_groceries(self.con, self.user, WEEK)["total"], full)
        planner.set_at_home(self.con, self.user, WEEK, ["rice", "salt"], False)
        self.assertEqual(planner.get_groceries(self.con, self.user, WEEK)["total"], full)
        planner.set_at_home(self.con, self.user, WEEK, ["rice"], True)
        planner.remove_meal(self.con, self.user, WEEK, 0, "dinner")
        planner.set_meal(self.con, self.user, WEEK, 1, "dinner", "chicken-curry", 4)
        self.assertEqual(marked(), [])  # it left the list, so it comes back unmarked

    def test_shared_items_are_listed_once(self):
        planner.apply_proposal(self.con, self.user, WEEK, self.suggest()["meals"])
        names = [i["name"] for i in planner.get_groceries(self.con, self.user, WEEK)["items"]]
        self.assertEqual(len(names), len(set(names)))

    def test_impossible_requests_are_explained(self):
        p = self.suggest(max_minutes=1)
        self.assertEqual(p["meals"], [])
        self.assertTrue(p["notes"])
        for bad in ({"diets": ["keto"]}, {"servings": 0}, {"days": [9]}):
            with self.assertRaises(planner.PlannerError):
                self.suggest(**bad)
        with self.assertRaises(planner.PlannerError):
            planner.get_week(self.con, self.user, "2026-12-29")  # a Tuesday

    # The agent runs through the real ADK runner. Only the model is replaced, by one that follows a script.
    def chat(self, *steps, talks=("hello",)):
        """Run a chat where the model's answers are scripted: a (tool, arguments) pair or a text."""
        from google.adk.models import BaseLlm, LlmResponse
        from google.genai import types
        from app import agent
        script, self.requests = list(steps), []
        requests = self.requests

        class Scripted(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                requests.append(llm_request)
                step = script.pop(0)
                calls = step if isinstance(step, list) else [step]
                parts = [types.Part(text=c) if isinstance(c, str) else types.Part.from_function_call(name=c[0], args=c[1]) for c in calls]
                yield LlmResponse(content=types.Content(role="model", parts=parts))

        async def talk():
            helper = agent.Helper([Scripted(model="scripted")])
            return [[u async for u in helper.ask(self.user, "session-1", text, WEEK, 2)] for text in talks]

        return asyncio.run(talk())

    def test_the_helper_plans_swaps_and_undoes(self):
        self.put(0, "breakfast", "avocado-egg-toast")
        first, second, third = self.chat(
            ("plan_meals", {"servings": 4, "budget": 90, "days": ["weekdays"], "meals": ["dinner"], "diets": ["Vegetarian"],
                            "already_at_home": ["basics"]}),
            [("offer_replies", {"replies": ["Swap Tuesday", "Looks good"]})],
            "Five vegetarian dinners.",
            [("change_meals", {"changes": ["Tuesday dinner chana-masala", "Friday dinner none"]}),
             ("change_servings", {"servings": 6, "days": ["Monday"], "meals": ["dinner"]})],
            "Swapped.",
            ("plan_meals", {"diets": ["keto"]}), "I can't filter for keto.",
            talks=("plan", "swap", "keto"))
        self.assertEqual(first[-1]["replies"], ["Swap Tuesday", "Looks good"])
        self.assertIn({"did": "Added 5 meals to your week"}, first)
        dinners = {m["day"]: m for m in planner.get_week(self.con, self.user, WEEK)["meals"] if m["meal_type"] == "dinner"}
        self.assertEqual({d: m["servings"] for d, m in dinners.items()}, {0: 6, 1: 4, 2: 4, 3: 4})
        self.assertEqual(dinners[1]["recipe_id"], "chana-masala")
        self.assertEqual(third[-1]["changes"], [])
        self.assertIn("can't filter for keto", str(self.requests[-1].contents[-1].parts[0].function_response.response) )
        with self.assertRaises(planner.PlannerError):  # the second message changed the week, so the first can't be undone alone
            planner.restore(self.con, self.user, **first[-1]["changes"][0])
        for answer in (second, first):
            planner.restore(self.con, self.user, **answer[-1]["changes"][0])
        week = planner.get_week(self.con, self.user, WEEK)
        self.assertEqual(([m["recipe_id"] for m in week["meals"]], week["budget"]), (["avocado-egg-toast"], None))
        self.assertFalse([i for i in planner.get_groceries(self.con, self.user, WEEK)["items"] if i["at_home"]])

    def test_the_helper_crosses_groceries_off(self):
        self.put(0, "dinner", "chana-masala")
        self.put(1, "dinner", "chicken-curry")
        [answer] = self.chat(("update_groceries", {"have": ["rice", "Onions", "caviar"]}), ("update_groceries", {"need": ["onion"]}),
                             ("get_groceries", {}), "Done.")
        home = [i["name"] for i in planner.get_groceries(self.con, self.user, WEEK)["items"] if i["at_home"]]
        self.assertEqual(home, ["White rice"])
        self.assertIn("caviar” is not on this week", str(self.requests[1].contents[-1]))
        planner.restore(self.con, self.user, **answer[-1]["changes"][0])
        self.assertFalse([i for i in planner.get_groceries(self.con, self.user, WEEK)["items"] if i["at_home"]])

    def test_only_the_item_that_was_meant_is_crossed_off(self):
        self.assertEqual(planner.find_at_home(self.con, ["rice"], {"rice_vinegar"})[0], [])
        self.assertEqual(planner.find_at_home(self.con, ["chicken"], {"chicken_broth"})[0], [])
        self.assertEqual(planner.find_at_home(self.con, ["rice", "onions"], {"rice", "rice_vinegar", "onion"})[0], ["rice", "onion"])

    def test_the_helper_can_be_told_to_undo(self):
        *_, last = self.chat(("change_meals", {"changes": ["weekdays dinner chana-masala"]}), "Done.", "You have five dinners.",
                             ("undo_last_changes", {}), "Undone.", talks=("add", "how many?", "undo that"))
        self.assertIn({"did": "Took back the last changes"}, last)
        self.assertEqual(planner.get_week(self.con, self.user, WEEK)["meals"], [])

    def test_a_failed_tool_changes_nothing(self):
        self.put(0, "dinner", "chana-masala")
        [answer] = self.chat(("change_meals", {"changes": ["Monday dinner none", "Tuesday dinner no-such-recipe"]}), "Sorry.")
        self.assertEqual([u for u in answer if "did" in u], [])
        self.assertEqual(len(planner.get_week(self.con, self.user, WEEK)["meals"]), 1)

    def test_the_helper_moves_to_another_week(self):
        [answer] = self.chat(("go_to_week", {"date": "2027-01-06"}), ("set_people", {"people": 3}), ("set_budget", {"budget": 70}),
                             ("change_meals", {"changes": ["Sunday lunch chana-masala"]}), "Done.")
        self.assertEqual((answer[-1]["week"], answer[-1]["people"]), ("2027-01-04", 3))
        week = planner.get_week(self.con, self.user, "2027-01-04")
        self.assertEqual((week["budget"], week["meals"][0]["servings"]), (70, 3))
        self.assertEqual(planner.get_week(self.con, self.user, WEEK)["meals"], [])

    def test_cooking_with_what_is_at_home(self):
        found, unknown = planner.recipes_using(self.con, ["chicken", "spinach", "unicorn"], diets=["dairy_free"])
        self.assertEqual(unknown, ["unicorn"])
        self.assertTrue(found)
        for r in found:
            self.assertTrue(set(r["uses"]) & {"chicken", "spinach"})
            self.assertIn("dairy_free", planner.get_recipe(self.con, r["id"])["diets"])

    def test_a_busy_model_is_replaced_and_errors_end_the_wait(self):
        from google.adk.models import BaseLlm, LlmResponse
        from google.genai import types
        from app import agent

        class Fake(BaseLlm):
            async def generate_content_async(self, llm_request, stream=False):
                after_tool = bool(llm_request.contents[-1].parts[0].function_response)
                if self.model in ("busy", "limit", "bad key") or (self.model == "stops halfway" and after_tool):
                    raise RuntimeError({"busy": "503 UNAVAILABLE", "limit": "429 RESOURCE_EXHAUSTED",
                                        "bad key": "400 API key not valid"}.get(self.model, "503 UNAVAILABLE"))
                if self.model == "silent":
                    await asyncio.sleep(60)
                part = types.Part(text="Done.") if after_tool else types.Part.from_function_call(
                    name="plan_meals", args={"days": ["Monday"], "meals": ["dinner"]})
                yield LlmResponse(content=types.Content(role="model", parts=[part]))

        def ask(*names):
            async def go():
                helper = agent.Helper([Fake(model=n) for n in names])
                return [u async for u in helper.ask(self.user, "session-2", "plan", WEEK, 2)], helper.models[0].model
            return asyncio.run(go())

        with mock.patch.dict(agent.WAIT_SECONDS, gemini=0.5):
            updates, first = ask("busy", "silent", "limit", "good")
            self.assertEqual((updates[-1]["reply"], len(updates[-1]["changes"][0]["after"]["meals"]), first), ("Done.", 1, "good"))
            planner.remove_meal(self.con, self.user, WEEK, 0, "dinner")
            self.con.commit()
            halfway = ask("stops halfway", "good")[0][-1]  # what was changed stays, and is not done twice
            self.assertIn("stopped before finishing", halfway["reply"])
            self.assertEqual(len(planner.get_week(self.con, self.user, WEEK)["meals"]), 1)
            self.assertIn("too busy", ask("busy", "silent")[0][-1]["error"])
            self.assertIn("free limit", ask("busy", "limit")[0][-1]["error"])
            self.assertIn("API key", ask("bad key", "good")[0][-1]["error"])


class ServerTest(AppTest):
    def test_plan_a_meal_over_http(self):
        from fastapi.testclient import TestClient
        from app.main import app
        with mock.patch.dict("os.environ", {"GOOGLE_API_KEY": "", "AGENT_MODEL": ""}), \
                TestClient(app, base_url="http://localhost") as http:
            for path in ("/api/recipes", f"/api/weeks/{WEEK}", f"/api/weeks/{WEEK}/groceries", "/api/me"):
                self.assertEqual(http.get(path).status_code, 401)
            self.assertEqual(http.post(f"/api/weeks/{WEEK}/chat", json={"session_id": "12345678", "message": "hi"}).status_code, 401)
            login = {"email": "Me@Example.com ", "password": "correct horse"}
            self.assertEqual(http.post("/api/login", json={**login, "password": "wrong"}).status_code, 400)
            answer = http.post("/api/login", json=login)
            self.assertEqual(answer.json()["email"], "me@example.com")
            self.assertIn("httponly", answer.headers["set-cookie"].lower())
            self.assertEqual(len(http.get("/api/recipes").json()), 151)
            url = f"/api/weeks/{WEEK}"
            days = [{"day": d, "meal_type": "lunch", "recipe_id": "dal-tadka-rice", "servings": 2} for d in (0, 2, 4)]
            self.assertEqual(len(http.post(f"{url}/apply", json={"meals": days}).json()["meals"]), 3)
            self.assertEqual(http.put(f"{url}/meals/0/dinner", json={"recipe_id": "beef-chili", "servings": 3}).status_code, 200)
            self.assertEqual(http.put(f"{url}/meals/0/dinner", json={"recipe_id": "nope", "servings": 3}).status_code, 400)
            total = http.get(f"{url}/groceries").json()["total"]
            self.assertGreater(total, 0)
            self.assertLess(http.put(f"{url}/groceries", json={"items": ["ground_beef"], "at_home": True}).json()["total"], total)
            self.assertEqual(http.post(f"{url}/chat", json={"session_id": "12345678", "message": "hi"}).status_code, 503)
            with ThreadPoolExecutor(8) as pool:  # the pages load several things at once
                answers = pool.map(lambda _: http.get(url).status_code, range(40))
                self.assertEqual(set(answers), {200})
            self.assertEqual(http.get("/api/recipes", headers={"host": "evil.example"}).status_code, 400)

    def test_accounts_are_separate(self):
        from fastapi.testclient import TestClient
        from app.main import app
        with TestClient(app, base_url="http://localhost") as ann, TestClient(app, base_url="http://localhost") as bob:
            for http, name in ((ann, "ann"), (bob, "bob")):
                self.assertEqual(http.post("/api/signup", json={"email": f"{name}@example.com", "password": "password1"}).status_code, 200)
            url = f"/api/weeks/{WEEK}"
            ann.put(f"{url}/meals/0/dinner", json={"recipe_id": "beef-chili", "servings": 3})
            ann.put(f"{url}/budget", json={"budget": 50})
            ann.put(f"{url}/groceries", json={"items": ["salt"], "at_home": True})
            ann.put("/api/me", json={"people": 5})
            self.assertEqual(bob.get(url).json(), {"week": WEEK, "meals": [], "budget": None, "grocery_total": 0})
            self.assertEqual(bob.get("/api/me").json(), {"email": "bob@example.com", "people": 2})
            bob.put(f"{url}/meals/0/dinner", json={"recipe_id": "beef-chili", "servings": 1})
            self.assertFalse([i for i in bob.get(f"{url}/groceries").json()["items"] if i["at_home"]])
            bob.delete(f"{url}/meals/0/dinner")
            self.assertEqual(ann.get(url).json()["meals"][0]["servings"], 3)
            token = ann.cookies["meal_planner_login"]
            ann.post("/api/logout")
            self.assertEqual(ann.get(url).status_code, 401)
            self.assertEqual(ann.get(url, headers={"cookie": f"meal_planner_login={token}"}).status_code, 401)


class CloudTest(AppTest):
    """Uses moto, which imitates AWS. Skipped when it is not installed: pip install "moto[server]"."""

    def setUp(self):
        super().setUp()
        try:
            from moto.server import ThreadedMotoServer
        except ImportError:
            self.skipTest("moto is not installed")
        self.server = ThreadedMotoServer(port=0, verbose=False)
        self.server.start()
        self.addCleanup(self.server.stop)
        host, port = self.server.get_host_and_port()
        env = mock.patch.dict("os.environ", {"AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}", "AWS_DEFAULT_REGION": "us-east-1",
                                             "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "GOOGLE_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)
        cloud._client("s3").meta  # fails here if the address is wrong
        import urllib.request
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/moto-api/reset", method="POST"))

    def test_a_copy_can_be_brought_back(self):
        self.assertEqual(cloud.list_copies(self.user), [])
        planner.set_meal(self.con, self.user, WEEK, 0, "dinner", "beef-chili", 3)
        planner.set_at_home(self.con, self.user, WEEK, ["salt"], True)
        planner.set_budget(self.con, self.user, WEEK, 80)
        before = planner.snapshot(self.con, self.user, WEEK)
        name = cloud.save_copy(self.con, self.user)
        planner.remove_meal(self.con, self.user, WEEK, 0, "dinner")
        planner.set_meal(self.con, self.user, "2027-01-04", 1, "lunch", "chana-masala", 2)
        cloud.restore_copy(self.con, self.user, name)
        self.assertEqual(planner.snapshot(self.con, self.user, WEEK), before)
        self.assertEqual(planner.get_week(self.con, self.user, "2027-01-04")["meals"], [])
        self.assertEqual(len(cloud.list_copies(self.user)), 2)
        self.con.commit()
        other = accounts.create_user(self.con, "other@example.com", "password1")
        self.assertEqual(cloud.list_copies(other), [])
        for wrong in (name, f"../user-{self.user}/{name}"):
            with self.assertRaisesRegex(planner.PlannerError, "copy is gone"):
                cloud.restore_copy(self.con, other, wrong)

    def test_the_key_can_come_from_secrets_manager(self):
        from app import config
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "ROOT", Path(folder)):
            self.assertIsNone(config.load()[0])
            secrets = cloud._client("secretsmanager")
            secrets.create_secret(Name=cloud.SECRET, SecretString="abc")
            self.assertEqual((config.load()[0], config.os.environ["GOOGLE_API_KEY"]), ("gemini-flash-latest", "abc"))
            secrets.put_secret_value(SecretId=cloud.SECRET, SecretString='{"GOOGLE_API_KEY": "def"}')
            config.load()
            self.assertEqual(config.os.environ["GOOGLE_API_KEY"], "def")
            secrets.delete_secret(SecretId=cloud.SECRET, ForceDeleteWithoutRecovery=True)
            self.assertIsNone(config.load()[0])

    def test_the_table_follows_the_plans(self):
        import boto3
        self.con.commit()
        cloud.update_table(self.user)  # no table yet, so nothing happens
        table = boto3.resource("dynamodb").create_table(
            TableName=cloud.TABLE, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "user", "KeyType": "HASH"}, {"AttributeName": "slot", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("user", "slot")])

        def slots():
            cloud._worker.submit(lambda: None).result()  # wait for the background work
            return {i["slot"]: i for i in table.scan()["Items"]}

        from fastapi.testclient import TestClient
        from app.main import app
        with TestClient(app, base_url="http://localhost") as http:
            http.post("/api/login", json={"email": "me@example.com", "password": "correct horse"})
            url = f"/api/weeks/{WEEK}"
            http.put(f"{url}/meals/0/dinner", json={"recipe_id": "beef-chili", "servings": 3})
            http.put(f"{url}/meals/1/lunch", json={"recipe_id": "chana-masala", "servings": 2})
            http.put(f"{url}/budget", json={"budget": 60.5})
            found = slots()
            self.assertEqual(sorted(found), [f"{WEEK}#1-Monday#3-dinner", f"{WEEK}#2-Tuesday#2-lunch", f"{WEEK}#total"])
            self.assertEqual((found[f"{WEEK}#1-Monday#3-dinner"]["recipe"], found[f"{WEEK}#1-Monday#3-dinner"]["servings"]),
                             ("Beef and bean chili", 3))
            self.assertEqual(float(found[f"{WEEK}#total"]["groceries"]), http.get(url).json()["grocery_total"])
            http.delete(f"{url}/meals/0/dinner")
            self.assertEqual(len(slots()), 2)
            for item in slots().values():
                table.delete_item(Key={"user": item["user"], "slot": item["slot"]})
            http.get("/api/me")  # opening the app fills an emptied table again
            self.assertEqual(len(slots()), 2)

    def test_the_app_works_when_localstack_is_stopped(self):
        with mock.patch.dict("os.environ", {"AWS_ENDPOINT_URL": "http://127.0.0.1:9"}):
            self.assertEqual(cloud.secret_key(), "")
            cloud.update_table(self.user)
            with self.assertRaisesRegex(planner.PlannerError, "not answering"):
                cloud.save_copy(self.con, self.user)


class SettingsTest(unittest.TestCase):
    def test_the_key_is_found_in_the_ways_people_save_it(self):
        from app import config
        line = "# note\nGOOGLE_API_KEY=abc123\n"
        cases = {".env": line.encode(), ".env.txt": line.encode("utf-16"), "env.txt": line[7:].encode("utf-8-sig"),
                 ".env.example": b'GOOGLE_API_KEY = "abc123"'}
        for name, content in cases.items():
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "ROOT", Path(folder)), \
                    mock.patch.dict("os.environ", {"GOOGLE_API_KEY": "", "AGENT_MODEL": ""}):
                self.assertIn("no .env file", config.load()[1])
                (Path(folder) / ".env").write_text("GOOGLE_API_KEY=\n")
                self.assertIn("has no key", config.load()[1])
                (Path(folder) / name).write_bytes(content)
                self.assertEqual(config.load(), ("gemini-flash-latest", ""), name)
                self.assertEqual(config.os.environ["GOOGLE_API_KEY"], "abc123")


class AccountTest(AppTest):
    def test_bad_sign_ups(self):
        for email, password in (("me@example.com", "password1"), ("nope", "password1"), ("new@example.com", "short")):
            with self.assertRaises(planner.PlannerError):
                accounts.create_user(self.con, email, password)
            self.con.rollback()

    def test_passwords_are_not_stored_and_guessing_is_slowed(self):
        self.assertNotIn("correct horse", "".join(map(str, self.con.execute("SELECT * FROM users").fetchone())))
        self.addCleanup(accounts._failures.clear)
        for _ in range(accounts.TRIES):
            with self.assertRaisesRegex(planner.PlannerError, "don't match"):
                accounts.check_password(self.con, "me@example.com", "guess")
        with self.assertRaisesRegex(planner.PlannerError, "Too many"):
            accounts.check_password(self.con, "me@example.com", "correct horse")

    def test_expired_and_reset_logins_stop_working(self):
        token = accounts.start_session(self.con, self.user)
        self.assertEqual(accounts.find_user(self.con, token), self.user)
        self.con.execute("UPDATE sessions SET expires_at = 1")
        self.assertIsNone(accounts.find_user(self.con, token))
        token = accounts.start_session(self.con, self.user)
        accounts.set_password(self.con, "me@example.com", "a new password")
        self.assertIsNone(accounts.find_user(self.con, token))
        self.assertEqual(accounts.check_password(self.con, "me@example.com", "a new password"), self.user)


class UpgradeTest(unittest.TestCase):
    def test_plans_from_before_accounts_go_to_the_first_account(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "planner.db"
            build_db.build(path)
            con = planner.connect(path)
            con.executescript("""PRAGMA foreign_keys = OFF; DROP TABLE sessions; DROP TABLE users; DROP TABLE meal_plans;
                CREATE TABLE meal_plans (id INTEGER PRIMARY KEY, week_start TEXT NOT NULL UNIQUE, budget REAL);
                INSERT INTO meal_plans VALUES (7, '2026-12-28', 90);
                INSERT INTO meal_plan_entries (plan_id, day, meal_type, recipe_id, servings) VALUES (7, 0, 'dinner', 'beef-chili', 4);
                INSERT INTO grocery_choices VALUES (7, 'salt', 0);""")
            con.close()
            accounts.upgrade_database(path)
            accounts.upgrade_database(path)  # a second start changes nothing
            self.assertTrue((Path(folder) / "planner-before-accounts.db").exists())
            con = planner.connect(path)
            first = accounts.create_user(con, "a@example.com", "password1")
            con.commit()
            second = accounts.create_user(con, "b@example.com", "password1")
            con.commit()
            week = planner.get_week(con, first, WEEK)
            self.assertEqual((week["budget"], week["meals"][0]["title"]), (90, "Beef and bean chili"))
            self.assertTrue([i for i in planner.get_groceries(con, first, WEEK)["items"] if i["at_home"]])
            self.assertEqual(planner.get_week(con, second, WEEK)["meals"], [])
            con.close()


if __name__ == "__main__":
    unittest.main()
