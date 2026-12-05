import base64
import datetime
import json
import os
import re

import boto3

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
ALLOWED_ORIGIN = os.environ["ALLOWED_ORIGIN"]


def handler(event, context):
    headers = event.get("headers") or {}
    origin = headers.get("origin", "")
    request_context = event.get("requestContext") or {}
    http_context = request_context.get("http") or {}
    method = http_context.get("method", "POST").upper()
    response_headers = {
        "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Access-Control-Allow-Headers": "content-type",
        "Cache-Control": "no-store",
        "Content-Type": "application/json",
    }
    if origin != ALLOWED_ORIGIN:
        return {"statusCode": 403, "headers": response_headers, "body": "{}"}

    if method == "GET":
        rows = []
        scan_args = {"ProjectionExpression": "#day, #page, #views, #ips",
                     "ExpressionAttributeNames": {
                         "#day": "day", "#page": "page", "#views": "views", "#ips": "ipAddresses"
                     }}
        while True:
            result = table.scan(**scan_args)
            for item in result.get("Items", []):
                rows.append({
                    "day": item.get("day", ""),
                    "page": item.get("page", "/"),
                    "views": int(item.get("views", 0)),
                    "ipAddresses": sorted(item.get("ipAddresses", set())),
                })
            last_key = result.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_args["ExclusiveStartKey"] = last_key
        rows.sort(key=lambda row: (row["day"], row["page"]), reverse=True)
        return {"statusCode": 200, "headers": response_headers,
                "body": json.dumps({"items": rows})}

    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    try:
        page = json.loads(body).get("page", "/")
    except (ValueError, AttributeError):
        page = "/"
    if not isinstance(page, str):
        page = "/"
    # Keep only an ordinary local path; discard query strings, fragments, and control chars.
    page = page.split("?", 1)[0].split("#", 1)[0]
    page = re.sub(r"[^\w/.-]", "", page)[:200] or "/"
    if not page.startswith("/"):
        page = "/" + page

    source_ip = http_context.get("sourceIp") or (request_context.get("identity") or {}).get("sourceIp")
    if not isinstance(source_ip, str) or not source_ip:
        source_ip = "unknown"

    now = datetime.datetime.now(datetime.timezone.utc)
    day = now.date().isoformat()
    expires_at = int((now + datetime.timedelta(days=90)).timestamp())
    table.update_item(
        Key={"day": day, "page": page},
        UpdateExpression="SET #expiry = :expiry ADD #count :one, #ips :ip_set",
        ExpressionAttributeNames={
            "#count": "views",
            "#ips": "ipAddresses",
            "#expiry": "expiresAt",
        },
        ExpressionAttributeValues={
            ":one": 1,
            ":ip_set": {source_ip},
            ":expiry": expires_at,
        },
    )
    return {"statusCode": 204, "headers": response_headers, "body": ""}
