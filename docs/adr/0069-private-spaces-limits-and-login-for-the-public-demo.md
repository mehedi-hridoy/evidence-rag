# ADR-0069: Private Spaces, Daily Limits and Optional Login for the Public Demo

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: PRD §2 and §8 and ADR-0037 ("no accounts", the shared access key as the gate of the public instance), for demo mode only. The rate limits of ADR-0037 stay.
- Narrows: ADR-0027 (builds are never deleted), ADR-0028 §1 (traces are never deleted), ADR-0056 (a deletion only hides), for data that a visitor owns
- Relates to: ADR-0031 (one process), ADR-0065 to ADR-0067, issue #250

## Context

The public demo (#250) is one instance for strangers: pages on Vercel, the API on Render (512 MB, one process that sleeps after 15 minutes and forgets its memory), the database on Neon (1 GB). Today every caller sees and can delete everything. The user asks that nobody sees what another person adds, that this needs no sign-up, that a demo opens with one click, and that a simple login exists for those who want one.

The free allowance is shared by all visitors: 500 model requests a day for each of two models, 1,000 embedded texts a day, reset at midnight Pacific time. Each passage of an uploaded file counts as one text.

## Options considered

**Who a visitor is**
- **A cookie set by the API.** The pages and the API are different sites, so it is a third-party cookie. Several browsers block those, and it would need CSRF protection.
- **A secret made by the browser and sent in a header.** Our client uses `fetch` for everything, event streams included, so it can send one. A script injected into the page could read it. Chosen.

**Where privacy is enforced**
- **A filter in every query.** One forgotten filter is a leak.
- **Row-level security in Postgres.** Strong, but Neon's default role bypasses it, so it needs a second role and a session variable on every pooled connection. Live answers are read from memory, which it cannot protect.
- **One check in front of every route, closed unless listed.** Chosen.

**The demo account**
- **One account shared by all.** Everyone would see everyone's files. Rejected: it breaks the first requirement.
- **A button that opens the visitor's own space with the shared samples.** Chosen.

**Login**
- **Email and password.** Passwords to store and reset, and an email service.
- **GitHub.** Needs a client secret, a redirect and a code exchange on our server. Fewer people have an account.
- **Google.** Its button gives the page a signed token that the API can check. No client secret and no redirect. Chosen.

**Deleting data**
- **Hiding it (ADR-0056).** Not honest for files of strangers, and it fills 1 GB.
- **Emptying the whole database now and then.** Simple, but it deletes work in progress and pays for the samples again.
- **Really deleting what a visitor owns.** Needs an exception in the immutability triggers. Chosen.

## Decision

1. **Setting.** `EVIDENCERAG_DEMO=true` turns all of this on. Off, the default, the app behaves as today. With it on, startup fails if `/docs` is exposed, rate limits are off or no trusted proxy is set.

2. **Identity.** The browser makes 32 random bytes and sends them as `X-Visitor`. The API stores only `v:` plus their SHA-256, as the owner of what they create. "Try the demo" is this visitor and nothing more: the page makes the secret on the first click and opens the samples. Later clicks in the same browser return to the same space; "Delete my data" starts a new one. A lost secret cannot be recovered: the space is out of reach and expires.

3. **Ownership.** `collections` and `conversations` get a nullable `owner`: a visitor (`v:<hash>`), an account (`g:<hash>`), `sample`, or NULL for the operator's own data. Everything else is reached through these two. A trace belongs to the owner of its conversation, never to the owner of its build, because all visitors share the build of a sample. NULL is visible to nobody in demo mode, so turning it on over an existing database exposes nothing. Samples are marked by a command, not over HTTP.

4. **One gate.** A dependency of the whole app runs before every route. It looks the route up in one table, which says `OPEN`, `READ` (own or sample), `OWN` or `CLOSED`, and checks the owner of every id in the path and in the JSON body. A route that is not in the table, or has an id the gate does not know, is closed. Another person's id gets the same 404 as an id that does not exist. Changing a sample gets 403 `samples_read_only`. Routes without an id (create, list) get the visitor as a required argument. Closed to visitors: runs, comparisons, evaluation, pipeline configs, similarities and promoting a trace.

5. **Daily limits.** Counts are kept in Postgres, per owner, per network address (IPv6 by /64) and for the whole site, for a Pacific day. All three rise in the same transaction as the work they pay for, so a refused or repeated request costs nothing.

   | Counted | Visitor | Network | Site |
   |---|---|---|---|
   | Questions, regenerated ones too | 20 | 40 | 150 |
   | New passages embedded | 120 | 180 | 480 |
   | Files | 5 | 10 | 60 |
   | New collections and chats | 40 | 80 | 1,000 |

   A question can cost up to 6 model requests (rewrite, route, answer, translation, second answer, claim check) and 3 embeddings. So in the worst case the site uses 900 of 1,000 requests and 930 of 1,000 embeddings, plus retries after an error. At most 5 questions a minute are accepted for the whole site. Over a daily limit: 429 `daily_limit` with `Retry-After` and a plain message: "You have used today's 20 questions. You can ask again in 5 hours."

6. **Uploads.** One file at a time, at most 5 MB, 40 PDF pages and 60 passages (about 12 pages of English). Passages are counted right after the file is read, before it is stored or embedded: 413 `too_long_for_demo`. The build counts the passages that are not in the cache just before it embeds them; that count is the one that binds. Builds embed 20 passages at a time and at most 60 a minute, so that questions still get through.

7. **Expiry.** A chat is deleted 7 days after its last message; a collection 7 days after its last upload, once no chat uses it. For an account it is 30 days. What a visitor deletes, and "Delete my data", goes at the next sweep. The sweep runs when the process starts and every hour while it is awake. It really deletes rows. The triggers allow this only inside a transaction that asks for it, and builds only when a visitor or account owns them.

8. **Login (last).** "Continue with Google", through Google Identity Services. The page passes the token to `POST /login`; the API checks signature, audience, issuer, expiry, and a nonce that ties the token to this browser's secret. It stores the owner `g:` plus the SHA-256 of Google's user id and a row that says this browser's secret now stands for that owner. No name, email or picture is stored. The visitor's files and chats move to the account in the same transaction. The session is the same header, so no cookie is involved. It ends after 30 days (401 `login_expired`). Logging out deletes the row and the browser makes a new secret. "Delete my data" on an account also removes its logins.

9. **Accounts get longer storage and several devices, not more questions.** The daily limits are the same, and the network and site limits apply to them too.

## Consequences (trade-offs accepted)

- Anyone who has a browser's secret is that visitor. The security headers of `deploy/Caddyfile` do not reach Vercel, so the pages must set them themselves.
- A few people with several addresses can use up the day for everyone. The site limit protects the allowance, not fairness.
- People behind one address (an office, a mobile network) share 40 questions a day.
- A small-talk message counts as a question.
- If nobody opens the site, the process sleeps and expired data waits for the next visitor. The page says "about a week", not an exact time.
- After 15 quiet minutes the first visitor waits about a minute for the server, whatever the button promises.
- The network address is stored as it is and removed by the first sweep after two days. A hash would not hide it: there are too few addresses.
- The number of passages per page and Google's token limit for Bangla (30,000 a minute) are estimates until measured on the real service.
- Loading the samples uses the same daily allowance, so it is not done on the day the demo opens.

## Left out

Sharing between people, roles, passwords, email, recovery of a lost space, a CAPTCHA, a display of what is left today, row-level security, and ready-made answers for the sample questions.

## Revisit if

- One person regularly uses up the day: a CAPTCHA before the first question.
- A second API process is needed: the per-minute limits and live answers are still in memory (ADR-0031).
- People want to share a collection: ownership by one owner is then not enough.
