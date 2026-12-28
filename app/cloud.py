"""AWS services, which run on this computer through LocalStack. Off unless AWS_ENDPOINT_URL is set.

S3 keeps copies of each person's plans. Secrets Manager can hold the AI key.
The app keeps working when LocalStack is stopped.
"""
import datetime
import json
import os

from . import planner

BUCKET = os.getenv("BACKUP_BUCKET", "meal-planner-backups")
SECRET = "meal-planner/gemini"
KEEP = 20  # copies per person


def is_on():
    return bool(os.getenv("AWS_ENDPOINT_URL"))


def _client(service):
    import boto3  # loaded only when it is used
    from botocore.config import Config
    # boto3 reads AWS_ENDPOINT_URL and the login from the environment, so the same code works on real AWS.
    return boto3.client(service, config=Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 1}))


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
