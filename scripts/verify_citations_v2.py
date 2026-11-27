#!/usr/bin/env python3
# unjangled-research v3.5: network citation verifier (second checker).
# Locally authored. Stdlib only, Python 3.10+.
"""
verify_citations_v2.py -- re-fetch each CITED source and confirm:
  1. the source URL resolves (any 2xx; 4xx/5xx or network error = unreachable, recorded)
  2. each direct_quote row attributed to that source appears in the fetched
      visible page text (script, style, template and comments dropped; tags
      stripped; entities decoded; whitespace and quote characters normalised),
      on word boundaries, case-sensitive

This is the SECOND checker. verify_citations.py checks DOIs and URLs;
this re-fetches each cited source and checks the quoted text. Disagreements
between the two are findings, not noise. Bot-walls (403) are expected
weather: they mean "unverifiable this pass," not "fabricated."

The checked set is the run's display_numbers.json -- the cited map
citation_manager.py assign-display-numbers and renumber-report write.
Uncited registered sources are not fetched and are counted as
'uncited (not checked)'. Without display_numbers.json every registered
source is checked, as before, and a NOTE says renumber-report writes
the map. Plain-text output carries no hex ids (--json keeps them).

Exit codes:
    0  every reachable checked source verified, zero fidelity misses
    1  any fidelity miss on a reachable source, no sources to check
       (empty sources.jsonl), a run store file missing, unreadable or
       malformed (sources.jsonl, evidence.jsonl), a display number
       whose source is not registered, or an unreadable
       display_numbers.json
    2  every checked source unreachable (nothing verifiable — recorded, not failed)
    4  no network: citations could not be checked — every fetch failed
       with a network error (deliver the report marked "citations not
       checked"; reference/quality-gates.md step 11)
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import argparse
import html
import json
import os
import re
import sys
import urllib.request
import urllib.error

# Shared "no network" rule (epic 2, E2-R1): imported after the scripts
# dir is guaranteed on sys.path (it is sys.path[0] when run as a script;
# tests insert it; the explicit insert keeps -I runs working).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from network_errors import (NO_NETWORK_EXIT, NO_NETWORK_NOTE,  # noqa: E402
                            is_network_error, no_network)

UA = 'unjangled-research/3.5 (citation-verifier)'
MIN_QUOTE_LEN = 20

# Content a reader never sees: comments, scripts, styles, templates.
_HIDDEN_RE = re.compile(
    r'<!--.*?-->|<(script|style|template)\b[^>]*>.*?</\1\s*>', re.S | re.I)
# A tag: '<' + letter (or '/', '!', '?'), attributes may quote a '>'.
_TAG_RE = re.compile(
    r'<(/?)([A-Za-z][A-Za-z0-9-]*)(?:"[^"]*"|\'[^\']*\'|[^\'">])*>|<[!?][^>]*>')
# Inline elements render without a break, so removing them must not split a
# word ('<span>T</span>he' reads 'The'). Every other tag becomes a space.
_INLINE_TAGS = frozenset({
    'a', 'abbr', 'b', 'bdi', 'bdo', 'cite', 'code', 'data', 'del', 'dfn', 'em',
    'font', 'i', 'ins', 'kbd', 'mark', 'q', 's', 'samp', 'small', 'span',
    'strike', 'strong', 'sub', 'sup', 'time', 'tt', 'u', 'var', 'wbr',
})
_WS_RE = re.compile(r'\s+')
_QUOTE_TRANS = str.maketrans({
    '\u201c': '"', '\u201d': '"', '\u2033': '"',
    '\u2018': "'", '\u2019': "'", '\u2032': "'",
    # invisible characters that break a match: soft hyphen, zero-width space, BOM
    '\u00ad': None, '\u200b': None, '\ufeff': None,
})


def norm_text(s: str) -> str:
    """Whitespace collapsed, quote characters folded to ASCII."""
    return _WS_RE.sub(' ', s.translate(_QUOTE_TRANS)).strip()


def _tag_sub(m: re.Match) -> str:
    name = (m.group(2) or '').lower()
    return '' if name in _INLINE_TAGS else ' '


def page_text(body: str) -> str:
    """HTML body -> visible page text: hidden blocks dropped, tags stripped,
    then entities decoded (in that order, so an encoded '&lt;' stays text),
    then normalised."""
    text = _HIDDEN_RE.sub(' ', body)
    text = _TAG_RE.sub(_tag_sub, text)
    text = html.unescape(text)
    return norm_text(text)


def quote_in_page(quote: str, page: str) -> bool:
    """True if the normalised quote occurs in the page text on word boundaries,
    so 'profit rose' does not match inside 'nonprofit rose'."""
    pat = re.escape(quote)
    if re.match(r'\w', quote):
        pat = r'(?<!\w)' + pat
    if re.search(r'\w$', quote):
        pat += r'(?!\w)'
    return re.search(pat, page) is not None


def fetch(url: str, timeout: int = 30) -> "tuple[str, int, Exception | None]":
    """Return (body, status, exception). Non-fatal on any error; the
    exception is returned (not raised) so the caller can classify it
    against the shared no-network rule. The union is quoted so the def
    survives Python 3.9 (where X | Y on types is a TypeError at def
    time, e.g. under -I runs the version guard cannot intercept)."""
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(2_000_000).decode('utf-8', errors='replace'), r.status, None
    except urllib.error.HTTPError as e:
        return '', e.code, None
    except Exception as e:
        return '', -1, e


def _reason(exc: "Exception | None") -> str:
    """Short human reason for a fetch failure (no hex ids, one line)."""
    if exc is None:
        return 'fetch failed'
    inner = getattr(exc, 'reason', None)
    text = str(inner if inner is not None else exc)
    text = text.strip() or exc.__class__.__name__
    return text[:80]


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='verify_citations_v2',
        description='Quote-fidelity check for unjangled-research: re-fetch '
                    'each cited source and\nconfirm its stored direct quotes '
                    'appear in the page text',
        epilog="""\
Exit codes:
  0  every reachable checked source verified, zero fidelity misses
  1  any fidelity miss on a reachable source, no sources to check, a
     run store file missing, unreadable or malformed (sources.jsonl,
     evidence.jsonl), a display number whose source is not registered,
     or an unreadable display_numbers.json
  2  every checked source unreachable (recorded, not failed)
  4  no network: citations could not be checked -- deliver the report
     marked "citations not checked" (reference/quality-gates.md step 11)

Only the sources in the run's display_numbers.json are checked; uncited
registered sources are counted as uncited (not checked). Without that
map every registered source is checked and a NOTE says so.
""",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='Run directory')
    ap.add_argument('--json', action='store_true', help='JSON output')
    args = ap.parse_args()

    def emit_note(line: str) -> None:
        """Plain-text NOTE/ERROR lines go to stdout; under --json stdout
        stays pure JSON, so they go to stderr there."""
        print(line, file=sys.stderr if args.json else sys.stdout)

    def read_store(path: str) -> "list[dict]":
        """Read one JSONL store; a file that is missing or unreadable is
        one ERROR line and exit 1, not a traceback."""
        try:
            with open(path, encoding='utf-8') as f:
                return [json.loads(l) for l in f if l.strip()]
        except FileNotFoundError:
            emit_note(f'ERROR: {os.path.basename(path)} is missing in '
                      f'{args.dir}; run citation_manager.py init-run and '
                      'register sources first, then run '
                      'verify_citations_v2 again')
            sys.exit(1)
        except OSError as exc:
            emit_note(f'ERROR: {path} could not be read '
                      f'({exc.strerror or exc}); fix its permissions, '
                      'then run verify_citations_v2 again')
            sys.exit(1)
        except ValueError as exc:
            emit_note(f'ERROR: {path} is not valid JSON Lines ({exc}); '
                      'fix the file or re-create the run, then run '
                      'verify_citations_v2 again')
            sys.exit(1)

    sources = read_store(os.path.join(args.dir, 'sources.jsonl'))
    evidence = read_store(os.path.join(args.dir, 'evidence.jsonl'))

    # E2-R5: the checked set is the cited set in display_numbers.json.
    # Without the map, every registered source is checked (today's
    # behaviour) and a NOTE names the command that writes the map.
    display: "dict | None" = None
    map_path = os.path.join(args.dir, 'display_numbers.json')
    if os.path.exists(map_path):
        # An unreadable map must not crash with a traceback, nor fall
        # back silently: neither tells the agent the numbering is broken.
        try:
            with open(map_path) as f:
                display = json.load(f)
        except (OSError, ValueError):
            display = None
        if not isinstance(display, dict):
            emit_note('ERROR: display_numbers.json in the run directory is '
                      'not a readable display-number map — re-run the '
                      'numbering steps (quality-gates.md#phase-8-gate-chain, '
                      'steps 1-5)')
            sys.exit(1)
    if display is None:
        emit_note('NOTE: no display_numbers.json in the run directory: could '
                  'not tell cited from uncited sources, so every registered '
                  'source was checked; citation_manager.py renumber-report '
                  'writes the map.')

    results = []
    misses = []
    unreachable = 0
    skipped_short = 0
    uncited = 0
    # E2-R1 accounting: every fetch of a checked source is one attempt;
    # the ones that failed with a network error feed the shared rule.
    net_attempts = 0
    net_failures = 0

    def label(src: dict) -> str:
        """Plain-text source label: display number, title, URL — no hex ids."""
        url = src.get('raw_url') or src.get('canonical_locator', '') or ''
        title = src.get('title') or '(untitled)'
        if display is not None and src['source_id'] in display:
            return f"[{display[src['source_id']]}] {title} ({url})"
        return f"{title} ({url})"

    # A cited display number whose source is not registered is a defect
    # the network cannot explain; it keeps exit 1 even without a network.
    registered = {src.get('source_id') for src in sources}
    missing_ids = []
    if display is not None:
        for sid, num in display.items():
            if sid not in registered:
                missing_ids.append((num, sid))

    check_list = []
    for src in sources:
        sid = src.get('source_id')
        url = src.get('raw_url') or src.get('canonical_locator', '')
        if display is not None and sid not in display:
            uncited += 1
            results.append({'source_id': sid, 'url': url[:80],
                            'status': 'uncited (not checked)'})
            emit_note(f'NOTE: {label(src)} uncited — not checked')
            continue
        check_list.append(src)
        if not url.startswith('http'):
            results.append({'source_id': sid, 'url': url,
                            'status': 'skipped (non-http)'})
            emit_note(f'NOTE: {label(src)} skipped (non-http locator) — '
                      'nothing to fetch')
            continue
        body, code, exc = fetch(url)
        net_attempts += 1
        if exc is not None and is_network_error(exc):
            net_failures += 1
        if 200 <= code < 300 and body:
            page = page_text(body)
            src_quotes = [e for e in evidence
                          if e.get('source_id') == sid and e.get('evidence_type') == 'direct_quote']
            for q_row in src_quotes:
                q = norm_text(q_row.get('quote', ''))
                if len(q) < MIN_QUOTE_LEN:
                    skipped_short += 1
                    results.append({'source_id': sid, 'evidence_id': q_row['evidence_id'],
                                    'status': f'skipped (short quote, <{MIN_QUOTE_LEN} chars)'})
                    emit_note(f'NOTE: {label(src)} quote too short to check '
                              f'(under {MIN_QUOTE_LEN} characters) — skipped, not a miss')
                    continue
                ok = quote_in_page(q, page)
                results.append({'source_id': sid, 'evidence_id': q_row['evidence_id'],
                                'status': 'verified' if ok else 'MISS'})
                if ok:
                    emit_note(f'NOTE: {label(src)} quote verified')
                else:
                    misses.append(q_row['evidence_id'])
                    emit_note(f'ERROR: {label(src)} quote not found: '
                              f'"{q[:80]}" — correct or remove this quote')
        else:
            unreachable += 1
            reason = f'HTTP {code}' if code != -1 else _reason(exc)
            results.append({'source_id': sid, 'url': url[:80],
                            'status': f'unreachable ({reason})'})
            emit_note(f'NOTE: {label(src)} unreachable ({reason}) — '
                      'quotes not checked')

    report = {
        'run_dir': os.path.abspath(args.dir),
        'sources_checked': len(check_list),
        'reachable': len(check_list) - unreachable,
        'unreachable': unreachable,
        'skipped_short_quotes': skipped_short,
        'fidelity_misses': len(misses),
        'miss_ids': misses,
        'detail': results,
    }
    if display is not None:
        report['cited_only'] = True
        report['uncited'] = uncited

    # Exit order (E2-R1/E2-R5): a defect the network cannot explain keeps
    # exit 1; then the no-network result (exit 4) replaces every other
    # outcome, exactly as in verify_citations.py; then today's rules.
    hit_no_network = not missing_ids and no_network(net_attempts, net_failures)
    if hit_no_network:
        report['no_network'] = True

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"--- {report['reachable']} reachable / {unreachable} unreachable / "
              f"{len(misses)} misses / {skipped_short} skipped (short quotes)"
              + (f" / {uncited} uncited (not checked)" if display is not None else ""))

    for num, _sid in sorted(missing_ids, key=lambda t: str(t[0])):
        emit_note(f'ERROR: display number [{num}] names a source that is not '
                  'registered in sources.jsonl — re-run the numbering steps '
                  '(quality-gates.md#phase-8-gate-chain, steps 1-5)')
    if hit_no_network:
        emit_note(NO_NETWORK_NOTE)
        sys.exit(NO_NETWORK_EXIT)
    if missing_ids:
        sys.exit(1)
    if misses:
        sys.exit(1)
    if not sources:
        print('no sources to verify: nothing was checked', file=sys.stderr)
        sys.exit(1)
    if check_list and unreachable == len(check_list):
        sys.exit(2)
    sys.exit(0)


if __name__ == '__main__':
    main()
