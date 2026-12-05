# Aggregate visit counter and public dashboard

This stack accepts page paths from the portfolio and increments daily totals in DynamoDB. Each daily page row tracks a count for each source IP address, as well as the aggregate total. It does not store individual visit records, referrers, user agents, cookies, or visitor identifiers. Rows expire 90 days after the latest hit for that day and page. The API service necessarily sees network metadata while handling requests; API access logging is not enabled. IP addresses can identify a network connection, not reliably a person or device, and can be shared or change over time.

The `/visits/` dashboard reads the daily page and per-IP counts from a public read-only API route. It is not linked from the portfolio homepage and is marked `noindex`, but anyone who discovers the dashboard or API URL can view the counts and source IP addresses. Per-IP counts begin when the updated Lambda is deployed; the earlier aggregate rows cannot be split into per-IP counts retroactively.

## Deploy

Requirements: AWS CLI v2, AWS SAM CLI, and an authenticated AWS CLI session. In this folder:

```sh
sam deploy --stack-name isha-portfolio-visit-counter --resolve-s3 --capabilities CAPABILITY_IAM --no-confirm-changeset --parameter-overrides AllowedOrigin=https://www.ishasingh.cv
```

Copy the `VisitApiUrl` output from the completed deployment into `VISIT_API_URL` at the top of `../../dist/visit-counter.js`. The URL includes `/visit`. Publish the updated `dist` directory through the existing GitHub Pages workflow.

The stack also outputs `StatsApiUrl`, used by `../../dist/visits/index.html`. Publish the updated `dist` directory to make the dashboard available at `https://www.ishasingh.cv/visits/`. The dashboard does not load the visit counter and is not counted as a portfolio visit.

To see counts and source IP addresses by day and page, use the output `VisitsTableName` and run:

```sh
aws dynamodb scan --table-name TABLE_NAME --output table
```

The table is pay-per-request. Remove the stack when you no longer want the counter:

```sh
sam delete --stack-name isha-portfolio-visit-counter
```

