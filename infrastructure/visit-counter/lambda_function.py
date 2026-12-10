import base64
import datetime
import ipaddress
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import urlopen

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
ip_cache = boto3.resource("dynamodb").Table(os.environ["IP_LOOKUP_CACHE_TABLE"])
sessions = boto3.resource("dynamodb").Table(os.environ["SESSIONS_TABLE"])
dynamodb = boto3.client("dynamodb")
ALLOWED_ORIGIN = os.environ["ALLOWED_ORIGIN"]


def registered_network(ip):
    try:
        with urlopen(f"https://rdap.org/ip/{ip}", timeout=4) as response:
            record = json.load(response)
        organization = None
        registered_address = None
        for entity in record.get("entities", []):
            if "registrant" not in entity.get("roles", []):
                continue
            vcard = entity.get("vcardArray") or [None, []]
            organization = next((field[3] for field in vcard[1]
                                 if field[0] == "fn"), None)
            registered_address = next((field[1].get("label") for field in vcard[1]
                                       if field[0] == "adr"), None)
            if organization:
                break
        return {key: value for key, value in {
            "registeredTo": organization,
            "registeredAddress": registered_address,
            "registeredRange": " – ".join(filter(None, [
                record.get("startAddress"), record.get("endAddress")
            ])),
        }.items() if value}
    except Exception:
        return {}


def ip_info(event, response_headers):
    raw_ip = (event.get("queryStringParameters") or {}).get("ip", "")
    try:
        address = ipaddress.ip_address(raw_ip)
        if not address.is_global:
            raise ValueError("Not a public IP address")
    except ValueError:
        return {"statusCode": 400, "headers": response_headers, "body": '{"error":"Invalid IP address"}'}
    ip = str(address)

    # Only enrich addresses already recorded by this portfolio.
    scan_args = {
        "FilterExpression": Attr("ipAddresses").contains(ip),
        "ProjectionExpression": "#day",
        "ExpressionAttributeNames": {"#day": "day"},
    }
    found = False
    while True:
        result = table.scan(**scan_args)
        if result.get("Items"):
            found = True
            break
        last_key = result.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_args["ExclusiveStartKey"] = last_key
    if not found:
        return {"statusCode": 404, "headers": response_headers, "body": '{"error":"IP not found in visits"}'}

    cached = ip_cache.get_item(Key={"ip": ip}).get("Item")
    if cached:
        details = dict(cached["details"])
        if "asn" in details:
            details["asn"] = int(details["asn"])
        looked_up_at = cached.get("lookedUpAt")
        if "registeredTo" not in details:
            registration = registered_network(ip)
            if registration:
                details.update(registration)
                ip_cache.update_item(
                    Key={"ip": ip},
                    UpdateExpression="SET #details = :details",
                    ExpressionAttributeNames={"#details": "details"},
                    ExpressionAttributeValues={":details": details},
                )
    else:
        secret = boto3.client("secretsmanager").get_secret_value(
            SecretId=os.environ["ABSTRACT_SECRET_ID"]
        )["SecretString"]
        url = "https://ip-intelligence.abstractapi.com/v1?" + urlencode({
            "api_key": secret, "ip_address": ip
        })
        try:
            with urlopen(url, timeout=4) as response:
                result = json.load(response)
        except Exception:
            return {"statusCode": 502, "headers": response_headers,
                    "body": '{"error":"IP lookup is temporarily unavailable"}'}
        if not isinstance(result, dict) or result.get("error"):
            return {"statusCode": 502, "headers": response_headers,
                    "body": '{"error":"IP lookup is temporarily unavailable"}'}
        location = result.get("location") or {}
        asn = result.get("asn") or {}
        company = result.get("company") or {}
        security = result.get("security") or {}
        details = {key: value for key, value in {
            "city": location.get("city"),
            "region": location.get("region"),
            "country": location.get("country"),
            "countryCode": location.get("country_code"),
            "organization": company.get("name"),
            "organizationType": company.get("type"),
            "asn": asn.get("asn"),
            "asOrganization": asn.get("name"),
            "asType": asn.get("type"),
            "isVpn": security.get("is_vpn"),
            "isProxy": security.get("is_proxy"),
            "isTor": security.get("is_tor"),
            "isHosting": security.get("is_hosting"),
            "isMobile": security.get("is_mobile"),
        }.items() if value is not None}
        details.update(registered_network(ip))
        looked_up_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        ip_cache.put_item(Item={"ip": ip, "details": details,
                                "lookedUpAt": looked_up_at})
    return {"statusCode": 200, "headers": response_headers,
            "body": json.dumps({"ipAddress": ip, "details": details,
                                "lookedUpAt": looked_up_at})}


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

    if method == "GET" and event.get("rawPath") == "/ip-info":
        return ip_info(event, response_headers)

    if method == "GET":
        rows = []
        total_views = 0
        tracked_ip_views = 0
        all_ips = set()
        locations = {}
        scan_args = {"ProjectionExpression": "#day, #page, #views, #ips, #ipviews, #visited, #spent",
                     "ExpressionAttributeNames": {
                         "#day": "day", "#page": "page", "#views": "views",
                         "#ips": "ipAddresses", "#ipviews": "viewsByIp",
                         "#visited": "lastVisitedAtByIp", "#spent": "timeSpentSecondsByIp"
                     }}
        while True:
            result = table.scan(**scan_args)
            for item in result.get("Items", []):
                day = item.get("day", "")
                page = item.get("page", "/")
                total_views += int(item.get("views", 0))
                ip_view_counts = item.get("viewsByIp", {})
                last_visited_by_ip = item.get("lastVisitedAtByIp", {})
                time_spent_by_ip = item.get("timeSpentSecondsByIp", {})
                ips = set(item.get("ipAddresses", set())) | set(ip_view_counts)
                all_ips.update(ips)
                tracked_ip_views += sum(int(count) for count in ip_view_counts.values())
                for ip in sorted(ips):
                    if ip not in locations:
                        cached_lookup = ip_cache.get_item(Key={"ip": ip}).get("Item")
                        cached_details = (cached_lookup or {}).get("details") or {}
                        locations[ip] = ", ".join(filter(None, [
                            cached_details.get("city"), cached_details.get("region"),
                            cached_details.get("country")
                        ])) or None
                    rows.append({
                        "day": day,
                        "page": page,
                        "ipAddress": ip,
                        "visits": int(ip_view_counts[ip]) if ip in ip_view_counts else None,
                        "lastVisitedAt": last_visited_by_ip.get(ip),
                        "timeSpentSeconds": int(time_spent_by_ip.get(ip, 0)),
                        "location": locations[ip],
                    })
            last_key = result.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_args["ExclusiveStartKey"] = last_key
        rows.sort(key=lambda row: (row["day"], row["page"], row["ipAddress"]), reverse=True)
        return {"statusCode": 200, "headers": response_headers,
                "body": json.dumps({"items": rows, "totalViews": total_views,
                                    "trackedIpViews": tracked_ip_views,
                                    "distinctIpCount": len(all_ips)})}

    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    try:
        payload = json.loads(body)
        page = payload.get("page", "/")
    except (ValueError, AttributeError):
        payload = {}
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
    event_type = payload.get("event", "start") if isinstance(payload, dict) else "start"
    session_id = payload.get("sessionId") if isinstance(payload, dict) else None
    duration_seconds = payload.get("durationSeconds", 0) if isinstance(payload, dict) else 0
    if not isinstance(duration_seconds, int) or isinstance(duration_seconds, bool):
        duration_seconds = 0
    duration_seconds = max(0, min(duration_seconds, 86400))

    if event_type in {"heartbeat", "end"} and isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,100}", session_id):
        session = sessions.get_item(Key={"sessionId": session_id}).get("Item")
        if not session or session.get("day") != day or session.get("page") != page:
            return {"statusCode": 204, "headers": response_headers, "body": ""}
        previous_duration = int(session.get("reportedSeconds", 0))
        if duration_seconds <= previous_duration:
            return {"statusCode": 204, "headers": response_headers, "body": ""}
        try:
            dynamodb.transact_write_items(TransactItems=[
                {
                    "Update": {
                        "TableName": os.environ["SESSIONS_TABLE"],
                        "Key": {"sessionId": {"S": session_id}},
                        "UpdateExpression": "SET #reported = :duration",
                        "ConditionExpression": "#reported = :previous",
                        "ExpressionAttributeNames": {"#reported": "reportedSeconds"},
                        "ExpressionAttributeValues": {
                            ":duration": {"N": str(duration_seconds)},
                            ":previous": {"N": str(previous_duration)},
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": os.environ["TABLE_NAME"],
                        "Key": {"day": {"S": day}, "page": {"S": page}},
                        "UpdateExpression": "ADD #spent.#ip :delta",
                        "ConditionExpression": "attribute_exists(#day)",
                        "ExpressionAttributeNames": {
                            "#spent": "timeSpentSecondsByIp", "#ip": source_ip, "#day": "day"
                        },
                        "ExpressionAttributeValues": {":delta": {"N": str(duration_seconds - previous_duration)}},
                    }
                },
            ])
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"TransactionCanceledException", "ConditionalCheckFailedException"}:
                return {"statusCode": 204, "headers": response_headers, "body": ""}
            raise
        return {"statusCode": 204, "headers": response_headers, "body": ""}

    if event_type not in {"start", "visit"}:
        return {"statusCode": 204, "headers": response_headers, "body": ""}

    if isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,100}", session_id):
        try:
            sessions.put_item(
                Item={"sessionId": session_id, "day": day, "page": page,
                      "reportedSeconds": 0, "expiresAt": expires_at},
                ConditionExpression="attribute_not_exists(sessionId)",
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return {"statusCode": 204, "headers": response_headers, "body": ""}
            raise

    # DynamoDB cannot update a nested map key before the parent map exists.
    # Initialize it without replacing counts written by a concurrent request.
    table.update_item(
        Key={"day": day, "page": page},
        UpdateExpression="SET #ipviews = if_not_exists(#ipviews, :empty), #visited = if_not_exists(#visited, :empty), #spent = if_not_exists(#spent, :empty)",
        ExpressionAttributeNames={"#ipviews": "viewsByIp", "#visited": "lastVisitedAtByIp", "#spent": "timeSpentSecondsByIp"},
        ExpressionAttributeValues={":empty": {}},
    )
    table.update_item(
        Key={"day": day, "page": page},
        UpdateExpression="SET #expiry = :expiry, #ipviews.#ip = if_not_exists(#ipviews.#ip, :zero) + :one, #visited.#ip = :visited_at ADD #count :one, #ips :ip_set",
        ExpressionAttributeNames={
            "#count": "views",
            "#ips": "ipAddresses",
            "#expiry": "expiresAt",
            "#ipviews": "viewsByIp",
            "#ip": source_ip,
            "#visited": "lastVisitedAtByIp",
        },
        ExpressionAttributeValues={
            ":one": 1,
            ":zero": 0,
            ":ip_set": {source_ip},
            ":expiry": expires_at,
            ":visited_at": now.isoformat(),
        },
    )
    return {"statusCode": 204, "headers": response_headers, "body": ""}
