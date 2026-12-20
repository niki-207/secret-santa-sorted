# Secret Santa, Sorted

**A Christmas gift-exchange app for friends in different cities. Private, fair and drop-out proof.**

Built by Nikita Kumari (individual entry) for the WeMakeDevs x AWS Builder Center **Winter Hacks 2026**.

**Status:** the backend is written for AWS Lambda, API Gateway and DynamoDB, but in this submission it runs locally with an in-memory store. It is not deployed on AWS.

## The problem
In a normal Secret Santa, whoever runs the draw learns everyone's secret. Couples draw each other, people draw
themselves, and when someone drops out at the last minute the whole draw is redone and every assignment changes.

## Our solution
1. **True secrecy.** The app does the draw. Each person sees only their own giftee through a private link.
   The organizer cannot see the assignments either (the API never returns them).
2. **Forbidden pairs.** The organizer can say "Riya and Aman can't draw each other". Every draw respects it.
3. **Smart drop-out repair.** If someone leaves after the draw, only one person's giftee changes (two in rare cases).
   Everyone else keeps their assignment.

## How it works
Organizer creates a group -> shares private links on WhatsApp -> everyone adds a wishlist -> organizer runs the draw ->
everyone opens their link and taps to reveal their giftee and wishlist.

## Architecture (AWS)
```
Static website - HTML, CSS, JavaScript (AWS Amplify Hosting)
        |
AWS API Gateway (HTTP API, $default route)
        |
AWS Lambda (Python 3.12)  - draw, reveal, drop-out repair
        |
Amazon DynamoDB (table: SantaGroups, key: groupId)
```

## The algorithm
- **Draw:** randomised backtracking that picks the most constrained giver first. It guarantees nobody draws
  themselves, nobody draws a forbidden person, and everyone gives and receives exactly once. If the rules make a draw
  impossible, the app says so at group creation.
- **Drop-out repair:** let A be the person who was giving to the dropout X, and B the person X was giving to.
  Usually A simply gives to B, so exactly one assignment changes. If that pair is forbidden, A swaps with one other
  giver (two changes). Only as a last resort is a fresh draw made. If no valid repair exists, the drop-out is refused
  and the existing draw is left untouched.

## Project structure
```
backend/lambda_function.py   AWS Lambda handler + draw/repair algorithm
backend/test_santa.py        8 automated tests (algorithm + full API flow)
frontend/index.html          the website (3 pages: create, organizer dashboard, participant)
local_server.py              run everything on a laptop, no AWS needed
docs/                        demo script and submission text
```

## Run locally (no AWS)
```
python local_server.py
```
Open http://localhost:8000. Run the tests with `python backend/test_santa.py`.

## Deploy on AWS
1. **DynamoDB:** create table `SantaGroups`, partition key `groupId` (String), on-demand capacity.
2. **Lambda:** create function `santa-api` (Python 3.12), paste `backend/lambda_function.py`, Deploy.
   Add environment variable `TABLE_NAME=SantaGroups`, set timeout to 10 s, and attach
   `AmazonDynamoDBFullAccess` to its role.
3. **API Gateway:** create an HTTP API with a Lambda integration for `santa-api` and a `$default` route.
   Leave CORS off (the Lambda sends the CORS headers). Copy the Invoke URL.
4. **Frontend:** in `frontend/index.html` set `const API_BASE = "<your Invoke URL>"`, zip the `frontend` folder
   contents, and deploy with **Amplify -> Deploy without Git provider** (drag and drop the zip).

## Security notes
- No passwords: each participant has an unguessable link token, the organizer has a separate organizer token.
- The organizer endpoint never returns assignments; tokens are compared in constant time.
- All user text is escaped in the UI to prevent script injection.

## Possible next steps
Email or SMS delivery of links, Cognito sign-in for organizers, multiple exchanges per organizer, price-range voting.
