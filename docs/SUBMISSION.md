# Text for the submission form (copy and edit)

**Project name:** Secret Santa, Sorted

**One-line description:** A private, fair and drop-out-proof Secret Santa app for friends in different cities.

**Who is it for and why:** Friends and families who celebrate Christmas across cities. Today someone has to run the
draw and ends up knowing everyone's secret, couples draw each other, and one late dropout forces a full redraw.

**What it does:** The organizer creates a group with a budget and "can't draw each other" pairs. Each person gets a
private link to add a wishlist and, after the draw, see only their own giftee. The organizer never sees assignments.
If someone drops out, the draw is repaired so that only one (rarely two) person's giftee changes.

**How we used AWS:** Amplify (hosting), API Gateway (HTTP API), Lambda (Python draw and repair logic),
DynamoDB (groups, participants, assignments).

**The hard part we solved:** Constrained random matching with forbidden pairs (randomised backtracking), and a minimal
repair of a finished draw after a dropout without revealing or changing anyone else's assignment.

**What's next:** Email or SMS links, Cognito sign-in for organizers, several exchanges per organizer.

**Links to add:** GitHub repo URL, live Amplify URL, demo video URL.
