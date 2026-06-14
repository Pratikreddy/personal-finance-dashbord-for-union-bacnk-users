# GPT Pro Repo Note

Prepared: 2026-06-14 IST

## This Repo

- Path: `/Users/p/Desktop/main/statements/unionbank_service`
- Remote:
  `https://github.com/Pratikreddy/personal-finance-dashbord-for-union-bacnk-users.git`
- Branch: `pro-review`
- Remote `pro-review` tip verified by `git ls-remote`:
  `6f24b9177b436bb07f6b4c7805c901415282dfa8`
- Remote `main` tip verified by `git ls-remote`:
  `35c527983cd60d388fc05e3b4be3680b4de571c4`
- Role: private finance provider candidate for Palimpsest.

## Related Repos

Suite source/control repo:

- Path: `/Users/p/Desktop/suite`
- Remote: `https://github.com/Pratikreddy/suite.git`
- Branch: `suite`
- Current remote tip verified by `git ls-remote`:
  `82340aa0867f016cbcceddcbea41dc65a922e0ab`
- Review packet commit in branch history:
  `e49cb3bfcd81ff25337ec38afd2cd6b7939b847d`
- Review packet file:
  `documentation/2026-06-14-suite-gpt-pro-review-packet.md`
- Role: private Suite, Palimpsest, Agent Ops, Switchboard, searchability, and
  newspaper source/control system.

Website receiver:

- Path: `/Users/p/Desktop/main/pratikr`
- Remote: `https://github.com/Pratikreddy/pratikr.git`
- Branch: `main`
- Remote tip verified by `git ls-remote`:
  `7c6406cc99f174c41436d498d72ffce16358fcfb`
- Role: the website receiver for curated/cleared Suite exports.

## Connector Warning

Git remote verification works through `git ls-remote`.

GitHub API/connector commit lookup returned 404 for commit objects even where
the repo itself was visible through `gh repo view`. If GPT Pro cannot cite the
`pratikr` or finance commits, treat that as connector/API visibility failure, not
as proof that the Git remote SHA is absent.

## Data Direction

Private providers -> Suite/Palimpsest annotation/search/newspaper -> curated
export -> `pratikr` website receiver.

This repo is a private provider. It should provide derived finance summaries,
categories, trends, balances, and source references to Suite/Palimpsest only
after a privacy gate. Do not export raw bank DBs or raw payloads to the website
or public repos.
