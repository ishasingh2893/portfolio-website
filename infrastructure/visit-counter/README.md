# Private aggregate visit counter

This stack accepts page paths from the portfolio and increments daily totals in DynamoDB. It does not store individual visit records, IP addresses, referrers, user agents, cookies, or visitor identifiers. The API service necessarily sees network metadata while handling requests; API access logging is not enabled.

## Deploy

Requirements: AWS CLI v2, AWS SAM CLI, and an authenticated AWS CLI session. In this folder:

```sh
sam deploy --stack-name isha-portfolio-visit-counter --resolve-s3 --capabilities CAPABILITY_IAM --no-confirm-changeset --parameter-overrides AllowedOrigin=https://www.ishasingh.cv
```

Copy the `VisitApiUrl` output from the completed deployment into `VISIT_API_URL` at the top of `../../dist/visit-counter.js`. The URL includes `/visit`. Publish the updated `dist` directory through the existing GitHub Pages workflow.

To see counts by day and page, use the output `VisitsTableName` and run:

```sh
aws dynamodb scan --table-name TABLE_NAME --output table
```

The table is pay-per-request. Remove the stack when you no longer want the counter:

```sh
sam delete --stack-name isha-portfolio-visit-counter
```

