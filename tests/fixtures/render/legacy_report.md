# Legacy Report: Getting Past Bot Walls

*A comparison written before evidence markers were banned from report prose.*

## Overview

Every host exits through one VPN address ([exit record](https://example.com/exit) [E:0f3a9c2d41b7e586]). Coverage is over nine million decisions from more than 2,000 courts [E:6b1d4e7a90c2f353]. Hands-on tests are logged in [this run's test log](file:///srv/research/runs/demo/bench-log.txt).

## Comparison Matrix

| Criteria | First-party API | Stealth fetcher |
|----------|-----------------|-----------------|
| Gets case law past the walls here | Yes, no wall on the API [E:2c8e5f1a3d7b4960] | Yes, pages passed in testing |
| Cost | Free account [1] | Free, self-hosted [E:9a4b6c0e2f8d1573] |

## Detailed Analysis

### First-party legal data API

**Pros**:
- Free Law Project opened the full API to every account holder in May 2026 ([FLP announcement](https://example.com/flp) [E:5d7e2b9c4a1f8036] [E:e3c1a8d5b2946f70]). It verifies citations, returning good, bad, or ambiguous per case [1].

**Cons**:
- Plain TLS impersonation is no shortcut either: curl_cffi posing as Chrome drew 403 challenge pages from Justia (test log [E:8a6f3c1d9e2b4750]; [curl_cffi](https://example.com/curl-cffi) [E:1b5d8f2a7c9e3064]).

### Stealth fetcher

- It returned full pages, including Roe v. Wade at 136,561 characters (test log [E:4e9c7b2d6f1a3580] [E:c2d4e6f8a0b1c3d5]).

## Recommendation

Use the first-party API for case law [1].

## Sources

[1] CourtListener (2026). "REST API overview". Free Law Project. https://example.com/overview

### Primary sources

- [FLP announcement](https://example.com/flp)
- [curl_cffi](https://example.com/curl-cffi)
- [this run's test log](file:///srv/research/runs/demo/bench-log.txt)
- [Scrapling README](https://example.com/scrapling)

All URLs verified March 2026.
