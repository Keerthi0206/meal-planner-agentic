"""AWS services, which run on this computer through LocalStack. Off unless AWS_ENDPOINT_URL is set.

S3 keeps copies of each person's plans. Secrets Manager can hold the AI key. DynamoDB shows the current plans.
The app keeps working when LocalStack is stopped.
"""
import contextlib
import datetime
import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from . import planner

BUCKET = os.getenv("BACKUP_BUCKET", "meal-planner-backups")
SECRET = "meal-planner/gemini"
TABLE = "meal-planner-plans"
KEEP = 20  # copies per person
log = logging.getLogger("uvicorn.error")


def is_on():
    return bool(os.getenv("AWS_ENDPOINT_URL"))


def _settings():
    from botocore.config import Config
    return Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 1})


def _client(service):
    import boto3  # loaded only when it is used
    # boto3 reads AWS_ENDPOINT_URL and the login from the environment, so the same code works on real AWS.
    return boto3.client(service, config=_settings())


def secret_key():
    """The AI key from Secrets Manager, or "" if there is none. It may be plain text or {"GOOGLE_API_KEY": "..."}."""
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        text = _client("secretsmanager").get_secret_value(SecretId=SECRET).get("SecretString", "").strip()
    except (BotoCoreError, ClientError):
        return ""
    try:
        value = json.loads(text)
    except ValueError:
        return text
    return str(value.get("GOOGLE_API_KEY", "")).strip() if isinstance(value, dict) else ""


def _s3(work):
    """Run something on S3 and turn its errors into a message for the person."""
    from botocore.exceptions import BotoCoreError, ClientError
    if not is_on():
        raise planner.PlannerError("Copies need LocalStack. The README says how to turn it on.")
    try:
        return work(_client("s3"))
    except ClientError as error:
        if error.response["Error"]["Code"] in ("NoSuchBucket", "NoSuchKey"):
            raise planner.PlannerError("That copy is gone. LocalStack may have been restarted.") from None
        raise planner.PlannerError(f"S3 refused that: {error.response['Error'].get('Message') or 'no reason given'}") from None
    except BotoCoreError:
        raise planner.PlannerError("LocalStack is not answering. Check that it is running.") from None


def _folder(user):
    return f"plans/user-{user}/"


def save_copy(con, user):
    """Save all of a person's weeks to S3 as one JSON file."""
    weeks = [r["week_start"] for r in con.execute("SELECT week_start FROM meal_plans WHERE user_id = ? ORDER BY week_start", (user,))]
    copy = {"weeks": {week: planner.snapshot(con, user, week) for week in weeks}}
    copy["weeks"] = {week: saved for week, saved in copy["weeks"].items() if saved["meals"] or saved["budget"]}
    name = f"{datetime.datetime.now(datetime.UTC):%Y-%m-%dT%H-%M-%S-%f}.json"

    def work(s3):
        if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
            s3.create_bucket(Bucket=BUCKET)
        s3.put_object(Bucket=BUCKET, Key=_folder(user) + name, Body=json.dumps(copy, indent=2), ContentType="application/json",
                      Metadata={"meals": str(sum(len(w["meals"]) for w in copy["weeks"].values()))})
        for old in _names(s3, user)[KEEP:]:
            s3.delete_object(Bucket=BUCKET, Key=_folder(user) + old)
    _s3(work)
    return name


def _names(s3, user):
    found = s3.list_objects_v2(Bucket=BUCKET, Prefix=_folder(user)).get("Contents", [])
    return sorted((f["Key"].removeprefix(_folder(user)) for f in found), reverse=True)


def list_copies(user):
    """Names of a person's copies, newest first."""
    def work(s3):
        try:
            return _names(s3, user)
        except s3.exceptions.NoSuchBucket:
            return []
    return _s3(work)


def restore_copy(con, user, name):
    """Put every week back to how it was in a copy. What is there now is saved as a new copy first."""
    def work(s3):
        if name not in _names(s3, user):  # also keeps people out of each other's folders
            raise planner.PlannerError("That copy is gone. LocalStack may have been restarted.")
        return json.loads(s3.get_object(Bucket=BUCKET, Key=_folder(user) + name)["Body"].read())
    copy = _s3(work)
    save_copy(con, user)
    con.execute("DELETE FROM meal_plans WHERE user_id = ?", (user,))
    for week, saved in copy["weeks"].items():
        planner.restore(con, user, week, saved, planner.snapshot(con, user, week))


# ---------- DynamoDB ----------
# The app's own database stays in charge. After every change the table is made to match it, in the background.

def _items(con, user):
    """What the table should hold for a person: {slot: item}."""
    items = {}
    for row in con.execute("SELECT week_start FROM meal_plans WHERE user_id = ?", (user,)).fetchall():
        week = planner.get_week(con, user, row["week_start"])
        if not week["meals"] and not week["budget"]:
            continue
        found = [{"slot": f"{week['week']}#total", "groceries": week["grocery_total"], "budget": week["budget"]}]
        for m in week["meals"]:
            day = planner.DAYS[m["day"]]
            found.append({"slot": f"{week['week']}#{m['day'] + 1}-{day}#{planner.MEALS.index(m['meal_type']) + 1}-{m['meal_type']}",
                          "day": day, "meal": m["meal_type"], "recipe": m["title"], "recipe_id": m["recipe_id"],
                          "servings": m["servings"]})
        for item in found:
            item = {k: Decimal(str(v)) if isinstance(v, float) else v for k, v in item.items() if v is not None}
            items[item["slot"]] = {"user": f"user-{user}", "week": week["week"], **item}
    return items


def update_table(user):
    """Make the table match a person's plans. Does nothing if Terraform has not created the table."""
    import boto3
    from boto3.dynamodb.conditions import Key
    from botocore.exceptions import BotoCoreError, ClientError
    with contextlib.closing(planner.connect()) as con:
        wanted = _items(con, user)
    table = boto3.resource("dynamodb", config=_settings()).Table(TABLE)
    try:
        there, page = {}, {}
        while True:
            answer = table.query(KeyConditionExpression=Key("user").eq(f"user-{user}"), **page)
            there |= {item["slot"]: item for item in answer["Items"]}
            if "LastEvaluatedKey" not in answer:
                break
            page = {"ExclusiveStartKey": answer["LastEvaluatedKey"]}
        with table.batch_writer() as batch:
            for slot, item in wanted.items():
                if there.get(slot) != item:
                    batch.put_item(Item=item)
            for slot in there.keys() - wanted.keys():
                batch.delete_item(Key={"user": f"user-{user}", "slot": slot})
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            log.warning("DynamoDB refused an update: %s", error)
    except BotoCoreError:
        pass  # LocalStack is stopped. The next change or page load tries again


_worker = ThreadPoolExecutor(1)  # one at a time, so an older plan never overwrites a newer one
_waiting, _lock = set(), threading.Lock()


def update_table_soon(user):
    """Update the table without making the person wait."""
    def work():
        with _lock:
            _waiting.discard(user)  # a change from here on needs another update
        try:
            update_table(user)
        except Exception:
            log.exception("Updating the DynamoDB table failed")
    with _lock:
        if user in _waiting:
            return
        _waiting.add(user)
    _worker.submit(work)
