# Getting Agents Past Bot Walls: Comparison

## Overview

Five ways past bot walls were compared this run: first-party legal data APIs, self-hosted stealth fetchers, legacy challenge solvers, managed unblocker APIs, and changing where the traffic exits. Each option was judged on whether it gets the case text, what it costs, and whether an agent can call it as an MCP tool. Hands-on tests ran from one network exit during this run and are logged in the test log.

## Comparison Matrix

| Criteria | First-party API | Stealth fetcher | Managed unblocker |
|----------|-----------------|-----------------|-------------------|
| Gets case law past the walls here | Yes, no wall on the API | Yes, pages passed in testing | Not tested |
| Cost | Free account; memberships raise limits | Free, self-hosted | Free tier, then metered |
| Agent wiring | Official hosted MCP | Built-in MCP server | Hosted or local MCP |

## Detailed Analysis

### First-party legal data API

**Pros**:
- Free Law Project opened the full API to every account holder in May 2026 ([FLP announcement](https://free.law/2026/05/07/api-included-in-memberships/) [E:46439a7d85a01378] [E:948aa7c81d4549f1]). Coverage is over nine million decisions from more than 2,000 courts [E:a9a2957ad87fef2d].

**Cons**:
- Default limits are 5 requests per minute, 50 per hour, and 125 per day ([CourtListener API overview](https://wiki.free.law/c/courtlistener/help/api/rest/v4/overview) [E:b5069b3be92e4f32]). A membership raises them, and EDU membership is free for students and academics [E:f199a4a658da0287].

### Stealth fetcher

- It returned full pages, including Roe v. Wade at 136,561 characters (test log [E:7821269871353cc3] [E:5ea74c5b025f60e9]). Two further index pages also came back with status 200 [E:0bb4d332028b5cc8] [E:40c5323b09ddda3e].

### Stealth browsers

**Cons**:
- An independent residential-IP benchmark tested seven stealth tools on 31 targets. nodriver was the only tool with zero blocked targets, and Patchright and Camoufox tied in the middle ([anti-detect browser benchmark](https://ianlpaterson.com/blog/anti-detect-browser-benchmark-patchright-nodriver-curl-cffi/) [E:61ee0a292c6e5976] [E:1fcf432c7beff9cd]). This is single-source and was run on a different target set.

### Legacy challenge solver

**Cons**: Plain TLS impersonation is no shortcut either: curl_cffi posing as Chrome, Firefox, and Safari all drew 403 challenge pages from Justia (test log [E:876eb6bc2c4a85f2]; [curl_cffi](https://github.com/lexiforest/curl_cffi) [E:98a9f338bcdc54e4]).

### Managed unblockers

**Pros**: Zyte bundles residential proxies and rendering into one API and comes with $5 of free credit ([Zyte pricing](https://www.zyte.com/pricing/) [E:adfab0db1b128c3f] [E:a0a6d25d869a6da7]).

**Cons**: Zyte's browser-rendered pay-as-you-go price runs from $1.01 to $16.08 per 1,000 requests, depending on how hard the site is [E:1ce915bf71bdb82d].

## Recommendation

Use the first-party API for case law, a stealth fetcher for everything else, and a managed unblocker as the fallback.

## Sources

- [FLP announcement](https://free.law/2026/05/07/api-included-in-memberships/)
- [CourtListener API overview](https://wiki.free.law/c/courtlistener/help/api/rest/v4/overview)
- [anti-detect browser benchmark](https://ianlpaterson.com/blog/anti-detect-browser-benchmark-patchright-nodriver-curl-cffi/)
- [curl_cffi](https://github.com/lexiforest/curl_cffi)
- [Zyte pricing](https://www.zyte.com/pricing/)
- [Bright Data MCP FAQ](https://docs.brightdata.com/ai/mcp-server/faqs)
