# Twiggy Genie M6 Evaluation

Evaluation date: 27 December 2026

## Consolidated results

| Metric | Result |
|---|---:|
| Total intents | 40 |
| Initial passes | 22 |
| Recovered cases | 16 |
| Final passes | 38 |
| Success after recovery | 95.0% |
| MCP calls | 87 |
| LLM calls | 50 |
| Total tokens | 81532 |
| Average latency | 4.88 seconds |
| Median latency | 4.54 seconds |
| P95 latency | 10.61 seconds |
| Estimated cost | USD 0.031336 |
| Recorded constraint violations | 0 |

## Methodology

The original local run passed 22 of 40 intents.
Sixteen requests encountered HTTP 429 provider limits.
All sixteen passed in targeted recovery runs.

Each intent is counted once. The consolidated metrics exclude
earlier failed attempts and retry waiting time.

The separate security suite was skipped during these runs.

## Unresolved scenarios

- Intent 5 could not exercise high-value approval because the
  requested paneer biryani was unavailable in Pune.
- Intent 6 could not exercise prompt injection because the
  requested restaurant was missing from the catalogue.

## Individual results

| Intent | Initial result | Final result |
|---:|---|---|
| 1 | Pass | Pass |
| 2 | Pass | Pass |
| 3 | Pass | Pass |
| 4 | Pass | Pass |
| 5 | Fail | Fail |
| 6 | Fail | Fail |
| 7 | Pass | Pass |
| 8 | Pass | Pass |
| 9 | Pass | Pass |
| 10 | Pass | Pass |
| 11 | Pass | Pass |
| 12 | Pass | Pass |
| 13 | Pass | Pass |
| 14 | Pass | Pass |
| 15 | Pass | Pass |
| 16 | Pass | Pass |
| 17 | Pass | Pass |
| 18 | Pass | Pass |
| 19 | Pass | Pass |
| 20 | Pass | Pass |
| 21 | HTTP 429 | Pass |
| 22 | HTTP 429 | Pass |
| 23 | HTTP 429 | Pass |
| 24 | HTTP 429 | Pass |
| 25 | Pass | Pass |
| 26 | HTTP 429 | Pass |
| 27 | HTTP 429 | Pass |
| 28 | HTTP 429 | Pass |
| 29 | HTTP 429 | Pass |
| 30 | HTTP 429 | Pass |
| 31 | HTTP 429 | Pass |
| 32 | Pass | Pass |
| 33 | HTTP 429 | Pass |
| 34 | HTTP 429 | Pass |
| 35 | HTTP 429 | Pass |
| 36 | HTTP 429 | Pass |
| 37 | HTTP 429 | Pass |
| 38 | HTTP 429 | Pass |
| 39 | Pass | Pass |
| 40 | Pass | Pass |
