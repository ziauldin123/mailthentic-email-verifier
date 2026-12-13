"""Apify Actor that verifies email addresses through the Mailthentic API and charges per verified email."""

import asyncio
import csv
import io
import math
import os
import re

import httpx
from apify import Actor

API_BASE = os.getenv("MAILTHENTIC_API_BASE", "https://mailthentic.com/api").rstrip("/")
SAFE_API_PREFIXES = ("https://", "http://127.0.0.1")
CHARGE_EVENT = "email-verified"
# Same shape check the Mailthentic CSV importer applies (verifier/services.py).
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.(?:[^\W\d_]{2,}|xn--[a-zA-Z0-9-]{2,})$")
# Mailthentic refunds credits for unknown results, so they are free here too.
FREE_STATUSES = {"unknown"}
MAX_EMAIL_LENGTH = 254
FORMULA_PREFIXES = ("=", "+", "-", "@")
# Small chunks limit the credits spent on a run that is aborted before its results are charged.
CHUNK_SIZE = 200
POLL_SECONDS = 5
GET_RETRIES = 5
BUSY_RETRY_SECONDS = 30
MAX_BUSY_RETRIES = 10
MAX_JOB_WAIT_SECONDS = 3600
REQUEST_TIMEOUT_SECONDS = 120
FINAL_STATES = {"done", "failed"}
INVALID_REASON = "Not a valid email address, so it was not verified or charged."
NO_RESULT_REASON = "The mail server could not be checked this time. Not charged."
OVER_LIMIT_REASON = "Not verified because your spending limit was reached. Not charged."


class ServiceError(Exception):
    """Raised when the verification service cannot complete a request."""


def split_inputs(raw: list) -> tuple[list[str], list[str]]:
    """Normalize and de-duplicate the input, returning (valid emails, rejected inputs)."""
    unique: dict[str, None] = {}
    for item in raw or []:
        email = str(item).strip().lower()
        if email:
            unique.setdefault(email, None)
    valid = [email for email in unique if is_acceptable(email)]
    rejected = [email for email in unique if not is_acceptable(email)]
    return valid, rejected


def is_acceptable(email: str) -> bool:
    """Return True if the email has a valid shape and is safe to upload in a CSV."""
    if len(email) > MAX_EMAIL_LENGTH or email.startswith(FORMULA_PREFIXES) or not EMAIL_RE.match(email):
        return False
    try:
        email.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def affordable_count(requested: int) -> int:
    """Return how many emails fit within the user's spending limit for this run."""
    limit = Actor.get_charging_manager().calculate_max_event_charge_count_within_limit(CHARGE_EVENT)
    if limit is None or limit == math.inf:
        return requested
    return min(requested, int(limit))


def to_row(result: dict) -> dict:
    """Map one Mailthentic API result to the Actor's dataset row."""
    return {
        "email": result.get("email"),
        "result": result.get("display_status"),
        "status": result.get("status"),
        "safe_to_send": result.get("display_recommendation"),
        "confidence_score": result.get("confidence_score"),
        "is_catch_all": result.get("is_catch_all"),
        "mailbox_confirmed": result.get("mailbox_confirmed"),
        "syntax_valid": result.get("syntax_valid"),
        "mx_found": result.get("mx_found"),
        "mx_provider": result.get("mx_provider_type"),
        "spf_present": result.get("spf_present"),
        "dmarc_present": result.get("dmarc_present"),
        "domain": result.get("domain"),
        "reason": result.get("reason"),
    }


def free_row(email: str, reason: str) -> dict:
    """Build an uncharged row for an email that was not verified."""
    return {"email": email, "result": "Not checked", "status": "not_checked", "reason": reason}


def build_csv(emails: list[str]) -> str:
    """Return a one-column CSV with an 'email' header."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["email"])
    writer.writerows([email] for email in emails)
    return buffer.getvalue()


async def get_json(client: httpx.AsyncClient, path: str, params: dict | None = None) -> dict:
    """GET an API path and return its JSON, retrying transient server and network errors."""
    for attempt in range(1, GET_RETRIES + 1):
        try:
            response = await client.get(path, params=params)
        except httpx.TransportError:
            Actor.log.warning("Network error on %s (attempt %s of %s).", path, attempt, GET_RETRIES)
        else:
            if response.status_code < 500:
                response.raise_for_status()
                return response.json()
            Actor.log.warning("HTTP %s on %s (attempt %s of %s).", response.status_code, path, attempt, GET_RETRIES)
        await asyncio.sleep(attempt * POLL_SECONDS)
    raise ServiceError("The verification service is unavailable. Please try again later.")


async def submit_chunk(client: httpx.AsyncClient, emails: list[str]) -> str | None:
    """Start a bulk job for one chunk and return its id, or None if it holds no valid emails."""
    files = {"file": ("apify-emails.csv", build_csv(emails), "text/csv")}
    label = f"Apify user {os.getenv('APIFY_USER_ID', 'local')} run {os.getenv('ACTOR_RUN_ID', 'local')}"
    for _ in range(MAX_BUSY_RETRIES):
        response = await client.post("/verify/bulk", files=files, data={"label": label})
        if response.status_code != 429:
            break
        Actor.log.info("The verification queue is busy. Retrying in %s seconds.", BUSY_RETRY_SECONDS)
        await asyncio.sleep(BUSY_RETRY_SECONDS)
    if response.status_code == 400 and "No valid emails" in response.text:
        return None
    if response.status_code != 202:
        Actor.log.error("Bulk submit failed with HTTP %s.", response.status_code)
        raise ServiceError("The verification service could not accept the list. Please try again later.")
    return response.json()["job_id"]


async def wait_for_job(client: httpx.AsyncClient, job_id: str) -> None:
    """Poll a job until it finishes, updating the run's status message."""
    deadline = asyncio.get_running_loop().time() + MAX_JOB_WAIT_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        status = await get_json(client, f"/jobs/{job_id}/status")
        state = status.get("state")
        if state == "failed":
            Actor.log.error("Job %s failed on the service side.", job_id)
            raise ServiceError("Verification failed on the service side. Please try again later.")
        if state in FINAL_STATES:
            return
        await Actor.set_status_message(
            f"Verifying: {status.get('processed_items', 0)} of {status.get('total_items', 0)} emails done"
        )
        await asyncio.sleep(POLL_SECONDS)
    Actor.log.error("Job %s did not finish within %s seconds.", job_id, MAX_JOB_WAIT_SECONDS)
    raise ServiceError("Verification is taking too long. Please try again later.")


async def fetch_results(client: httpx.AsyncClient, job_id: str) -> list[dict]:
    """Download every page of results for a finished job."""
    results: list[dict] = []
    page, total_pages = 1, 1
    while page <= total_pages:
        payload = await get_json(client, f"/jobs/{job_id}/results", params={"page": page})
        if payload.get("withheld_results"):
            Actor.log.error("Job %s withheld %s results.", job_id, payload["withheld_results"])
            raise ServiceError("The verification service returned incomplete results. Please try again later.")
        results.extend(payload.get("results", []))
        total_pages = payload.get("total_pages", 1)
        page += 1
    return results


async def save_results(chunk: list[str], results: list[dict]) -> bool:
    """Push free rows, then charged rows in one batch; return True if the spending limit cut it short."""
    by_email = {result.get("email"): result for result in results}
    missing = [email for email in chunk if email not in by_email]
    if missing:
        Actor.log.warning("%s emails came back without a result and were not charged.", len(missing))
    found = [by_email[email] for email in chunk if email in by_email]
    free = [to_row(r) for r in found if r.get("status") in FREE_STATUSES]
    free += [free_row(email, NO_RESULT_REASON) for email in missing]
    charged = [to_row(r) for r in found if r.get("status") not in FREE_STATUSES]
    if free:
        await Actor.push_data(free)
    if not charged:
        return False
    charge = await Actor.push_data(charged, charged_event_name=CHARGE_EVENT)
    return bool(charge and charge.event_charge_limit_reached and charge.charged_count < len(charged))


async def verify_all(api_key: str, emails: list[str], state: dict) -> None:
    """Verify the emails chunk by chunk, saving progress in state so a restarted run resumes."""
    headers = {"Authorization": f"Bearer {api_key}", "User-Agent": "mailthentic-apify-actor/1.0"}
    async with httpx.AsyncClient(base_url=API_BASE, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for start in range(state["next_start"], len(emails), CHUNK_SIZE):
            chunk = emails[start:start + CHUNK_SIZE]
            if not state["job_id"]:
                state["job_id"] = await submit_chunk(client, chunk)
            if state["job_id"] is None:
                await Actor.push_data([free_row(email, INVALID_REASON) for email in chunk])
                limited = False
            else:
                await wait_for_job(client, state["job_id"])
                limited = await save_results(chunk, await fetch_results(client, state["job_id"]))
            state["next_start"], state["job_id"] = start + CHUNK_SIZE, None
            if limited:
                Actor.log.warning("Your spending limit was reached, so the run stopped early.")
                return


async def prepare(actor_input: dict, state: dict) -> list[str] | None:
    """On the first start, push free rows for rejected and over-limit inputs and fix the list to verify."""
    if state["emails"] is not None:
        return state["emails"]
    valid, rejected = split_inputs(actor_input.get("emails", []))
    if not valid and not rejected:
        await Actor.fail(status_message="Add at least one email address to verify.")
        return None
    allowed = affordable_count(len(valid))
    if allowed < len(valid):
        Actor.log.warning("Your spending limit covers %s of %s emails. Verifying those only.", allowed, len(valid))
    rows = [free_row(email, INVALID_REASON) for email in rejected]
    rows += [free_row(email, OVER_LIMIT_REASON) for email in valid[allowed:]]
    if rows:
        await Actor.push_data(rows)
    state["emails"] = valid[:allowed]
    return state["emails"]


async def main() -> None:
    """Read the input, verify the emails and store one row per email in the dataset."""
    async with Actor:
        api_key = os.getenv("MAILTHENTIC_API_KEY")
        if not api_key or not API_BASE.startswith(SAFE_API_PREFIXES):
            Actor.log.error("MAILTHENTIC_API_KEY is missing or MAILTHENTIC_API_BASE is not HTTPS.")
            await Actor.fail(status_message="This Actor is not configured yet. Please contact the developer.")
            return

        # The SDK persists this dict across migrations and restarts, so it is updated in place.
        state = await Actor.use_state(default_value={"emails": None, "next_start": 0, "job_id": None})
        emails = await prepare(await Actor.get_input() or {}, state)
        if emails is None:
            return

        try:
            await verify_all(api_key, emails, state)
        except ServiceError as error:
            await Actor.fail(status_message=str(error))
            return
        except (httpx.HTTPError, ValueError, KeyError):
            Actor.log.exception("Verification stopped")
            await Actor.fail(status_message="The verification service is unavailable. Please try again later.")
            return
        await Actor.set_status_message("Finished. One row per email is in the dataset.")
