#!/usr/bin/env python3
"""
Citation Verification Script

Catches fabricated citations by checking:
1. DOI resolution (via doi.org)
2. Basic metadata matching (title similarity, year match)
3. URL accessibility verification
4. Hallucination pattern detection (generic titles, suspicious patterns)
5. Flags suspicious entries for manual review

The bibliography is found and parsed with the shared rule in
scripts/bibliography.py (E1-R1): the section starts at an exact
'## Bibliography' or '## Sources' line, ends at the next '## ' heading
only (a '###' subsection inside does not end it), and entries are
'[N]', '- [N]' or '* [N]' lines. A report with neither heading fails
before any network call (E3-R2): a near-miss heading such as
'## References' is reported with the one shared rename message, and a
report with no bibliography at all fails naming '## Sources'.

An entry whose only locator is not http(s) — a local file's 'file://'
path, for example — is not checked: nothing is fetched for it, it is
reported as not checked beside the verified and suspicious counts, and
it is never suspicious or unverified for that reason. It is left out of
the "at least half verified" share and --strict does not fail on it, so
such an entry cannot fail the run (the second checker,
verify_citations_v2.py, skips the same sources as non-http). The offline
title and year rules still read it, so a placeholder title or a future
year on a file:// entry is suspicious as on any other. An entry with no
locator at all is suspicious, as before.

Usage:
    python3 verify_citations.py --report [path]
    python3 verify_citations.py --report [path] --strict

Exit codes:
    0  no suspicious citations and at least half the checkable entries
       verified (entries with a DOI or an http(s) URL; with --strict:
       every checkable entry verified by DOI or URL)
    1  any suspicious citation, fewer than half the checkable entries
       verified, no bibliography section or no parseable entries,
       unreadable report, or (with --strict) any checkable entry that
       verified by neither DOI nor URL
    4  no network: citations could not be checked — every URL and DOI
       attempt failed with a network error and no entry is suspicious
       (deliver the report marked "citations not checked";
       reference/quality-gates.md step 11)

Does NOT require API keys - uses free DOI resolver and heuristics.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import sys
import argparse
import os
import re
from pathlib import Path
from typing import List, Dict, Tuple
from urllib import request, error
from urllib.parse import quote
import json
import time
from datetime import datetime

# Shared bibliography rule (E1-R1): this script must not keep its own
# split or entry regex. Imported after the scripts dir is guaranteed
# on sys.path (it is sys.path[0] when run as a script; tests insert it).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from bibliography import (
    misnamed_heading,
    parse_entries,
    rename_message,
    split_bibliography,
)
from forum_sources import is_reddit_url
from network_errors import (NO_NETWORK_EXIT, NO_NETWORK_NOTE, REDDIT_REDIRECT,
                            RedditRedirect, is_network_error, no_network,
                            refuse_reddit_redirects)

# A locator with a scheme: 'https://…', 'file:///…', 'ftp://…'. An entry
# whose only locator is not http(s) is not checked: nothing is fetched
# for it and it is never suspicious for that (verify_entry).
_LOCATOR_RE = re.compile(r'[A-Za-z][A-Za-z0-9+.\-]*://[^\s\)]+')
NOT_CHECKED = 'not_checked'
SNAPSHOT_VERIFIED = 'snapshot_verified'


def _is_http(locator) -> bool:
    """True for an http(s) locator, in any letter case."""
    return bool(locator) and re.match(r'https?://', locator, re.I) is not None


class CitationVerifier:
    """Verify citations in research report"""

    def __init__(self, report_path: Path, strict_mode: bool = False):
        self.report_path = report_path
        self.strict_mode = strict_mode
        self.content = self._read_report()
        self.suspicious = []
        self.verified = []
        self.errors = []
        # E2-R1 accounting: every DOI/URL check is an attempt; the ones
        # that failed with a network error (scripts/network_errors.py)
        # feed the no-network rule. self.no_network is set when the run
        # ends on that result (exit 4).
        self.net_attempts = 0
        self.net_failures = 0
        self.no_network = False

        # Hallucination detection patterns (2025 CiteGuard enhancement)
        self.suspicious_patterns = [
            # Generic academic-sounding but fake patterns
            (r'^(A |An |The )?(Study|Analysis|Review|Survey|Investigation) (of|on|into)',
             "Generic academic title pattern"),
            (r'^(Recent|Current|Modern|Contemporary) (Advances|Developments|Trends) in',
             "Generic 'advances' title pattern"),
            # Too perfect, templated titles
            (r'^[A-Z][a-z]+ [A-Z][a-z]+: A (Comprehensive|Complete|Systematic) (Review|Analysis|Guide)$',
             "Too perfect, templated structure"),
        ]

    def _read_report(self) -> str:
        """Read report file"""
        try:
            with open(self.report_path, 'r', encoding='utf-8') as f:
                return f.read()
        except Exception as e:
            print(f"L ERROR: Cannot read report: {e}")
            sys.exit(1)

    def extract_bibliography(self) -> List[Dict]:
        """Extract bibliography entries from the report.

        Boundaries and entry forms come from the shared rule in
        scripts/bibliography.py (E1-R1): the section starts at an exact
        '## Bibliography' or '## Sources' line, ends only at the next
        '## ' heading (a '###' subsection inside does not end it), and
        entries are '[N]', '- [N]' or '* [N]' lines. Non-entry lines in
        the section (blank lines, '###' notes) are skipped.

        When the report has no accepted heading, the run fails before
        any network call: a near-miss heading such as '## References'
        is reported with the one shared rename message (E3-R1/E3-R2),
        and a report with no bibliography at all fails naming '## Sources'.

        Each entry carries 'url' (an http(s) URL) and 'locator' (a
        non-http scheme:// locator such as a local file:// path, set
        only when the entry has no http(s) URL). 'locator' is never
        fetched: verify_entry reports it as not checked.
        """
        before, section = split_bibliography(self.content)

        if section is None:
            bad = misnamed_heading(self.content)
            if bad is not None:
                self.errors.append(rename_message(bad))
            else:
                self.errors.append(
                    'no "## Sources" section found; add one (the legacy '
                    '"## Bibliography" is still accepted) with a "[N]" '
                    'entry for every cited source')
            return []

        entries = []
        for num, rest in parse_entries(section):
            # Try to parse: Author (Year). "Title". Venue. URL
            year_match = re.search(r'\((\d{4})\)', rest)
            title_match = re.search(r'"([^"]+)"', rest)
            doi_match = re.search(r'doi\.org/(10\.\S+)', rest)
            url_match = re.search(r'https?://[^\s\)]+', rest)
            locator_match = _LOCATOR_RE.search(rest)
            locator = locator_match.group(0) if locator_match else None
            if url_match or _is_http(locator):
                locator = None

            entries.append({
                'num': num,
                'raw': rest,
                'year': year_match.group(1) if year_match else None,
                'title': title_match.group(1) if title_match else None,
                'doi': doi_match.group(1) if doi_match else None,
                'url': url_match.group(0) if url_match else None,
                'locator': locator
            })

        return entries

    def verify_doi(self, doi: str) -> Tuple[bool, Dict]:
        """
        Verify DOI exists and get metadata.
        Returns (success, metadata_dict)
        """
        if not doi:
            return False, {}

        self.net_attempts += 1
        try:
            # Use content negotiation to get JSON metadata
            url = f"https://doi.org/{quote(doi)}"
            req = request.Request(url)
            req.add_header('Accept', 'application/vnd.citationstyles.csl+json')
            refuse_reddit_redirects()

            with request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))

                return True, {
                    'title': data.get('title', ''),
                    'year': data.get('issued', {}).get('date-parts', [[None]])[0][0],
                    'authors': [
                        f"{a.get('family', '')} {a.get('given', '')}"
                        for a in data.get('author', [])
                    ],
                    'venue': data.get('container-title', '')
                }
        except RedditRedirect:
            return False, {'error': REDDIT_REDIRECT}
        except error.HTTPError as e:
            if e.code == 404:
                return False, {'error': 'DOI not found (404)'}
            return False, {'error': f'HTTP {e.code}'}
        except Exception as e:
            if is_network_error(e):
                self.net_failures += 1
            return False, {'error': str(e)}

    def verify_url(self, url: str) -> Tuple[bool, str]:
        """
        Verify URL is accessible (2025 CiteGuard enhancement).
        Returns (accessible, status_message)
        """
        if not url:
            return False, "No URL"

        self.net_attempts += 1
        try:
            # HEAD request to check accessibility without downloading
            req = request.Request(url, method='HEAD')
            req.add_header('User-Agent', 'Mozilla/5.0 (Research Citation Verifier)')
            refuse_reddit_redirects()

            with request.urlopen(req, timeout=10) as response:
                if response.status == 200:
                    return True, "URL accessible"
                else:
                    return False, f"HTTP {response.status}"
        except RedditRedirect:
            return False, REDDIT_REDIRECT
        except error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except error.URLError as e:
            if is_network_error(e):
                self.net_failures += 1
            return False, f"URL error: {e.reason}"
        except Exception as e:
            if is_network_error(e):
                self.net_failures += 1
            return False, f"Connection error: {str(e)[:50]}"

    def detect_hallucination_patterns(self, entry: Dict) -> List[str]:
        """
        Detect common LLM hallucination patterns in citations (2025 CiteGuard).
        Returns list of detected issues.
        """
        issues = []
        title = entry.get('title', '')

        if not title:
            return issues

        # Check against suspicious patterns
        for pattern, description in self.suspicious_patterns:
            if re.match(pattern, title, re.IGNORECASE):
                issues.append(f"Suspicious title pattern: {description}")

        # Check for overly generic titles
        generic_words = ['overview', 'introduction', 'guide', 'handbook', 'manual']
        if any(word in title.lower() for word in generic_words) and len(title.split()) < 5:
            issues.append("Very generic short title")

        # Check for placeholder-like titles
        if any(x in title.lower() for x in ['tbd', 'todo', 'placeholder', 'example']):
            issues.append("Placeholder text in title")

        # Check for inconsistent metadata
        if entry.get('year'):
            year = int(entry['year'])
            current_year = datetime.now().year
            # Very recent without DOI or URL is suspicious. A non-http
            # locator (a local file:// path) is a locator: the entry is
            # not checked (verify_entry), not a recent year with nothing
            # behind it.
            if (year >= current_year - 1 and not entry.get('doi')
                    and not entry.get('url') and not entry.get('locator')):
                issues.append(f"Recent year ({year}) with no verification method")
            # Future year is definitely wrong
            if year > current_year:
                issues.append(f"Future year: {year} (current: {current_year})")
            # Very old with modern phrasing is suspicious
            if year < 2000 and any(word in title.lower() for word in ['ai', 'llm', 'gpt', 'transformer']):
                issues.append(f"Anachronistic: pre-2000 ({year}) citation mentioning modern AI terms")

        return issues

    def check_title_similarity(self, title1: str, title2: str) -> float:
        """
        Simple title similarity check (word overlap).
        Returns score 0.0-1.0
        """
        if not title1 or not title2:
            return 0.0

        # Normalize: lowercase, remove punctuation, split
        def normalize(s):
            s = s.lower()
            s = re.sub(r'[^\w\s]', ' ', s)
            return set(s.split())

        words1 = normalize(title1)
        words2 = normalize(title2)

        if not words1 or not words2:
            return 0.0

        overlap = len(words1 & words2)
        total = len(words1 | words2)

        return overlap / total if total > 0 else 0.0

    def verify_entry(self, entry: Dict) -> Dict:
        """Verify a single bibliography entry (Enhanced 2025 with CiteGuard).

        An entry whose only locator is not http(s) (``entry['locator']``,
        a local file:// path) is not checked: nothing is fetched for it,
        it is never called suspicious for lacking a DOI or an http(s)
        URL, and its status is ``not_checked`` unless an offline title
        or year rule flagged it (those rules read it like any entry).

        A reddit.com entry is never requested: it is counted as verified
        by its snapshot, which verify_citations_v2.py checks, and the
        title rules do not read a thread's title."""
        result = {
            'num': entry['num'],
            'status': 'unknown',
            'issues': [],
            'metadata': {},
            'verification_methods': []
        }

        if is_reddit_url(entry['url']):
            result['status'] = SNAPSHOT_VERIFIED
            print(f"  [{entry['num']}] reddit.com is not requested — verified by snapshot")
            return result

        # STEP 1: Run hallucination detection (CiteGuard 2025)
        hallucination_issues = self.detect_hallucination_patterns(entry)
        if hallucination_issues:
            result['issues'].extend(hallucination_issues)
            result['status'] = 'suspicious'

        # STEP 2: Has DOI?
        if entry['doi']:
            print(f"  [{entry['num']}] Checking DOI {entry['doi']}...", end=' ')
            success, metadata = self.verify_doi(entry['doi'])

            if success:
                result['metadata'] = metadata
                result['status'] = 'verified'
                print("")

                # Check title similarity if we have both
                if entry['title'] and metadata.get('title'):
                    similarity = self.check_title_similarity(
                        entry['title'],
                        metadata['title']
                    )

                    if similarity < 0.5:
                        result['issues'].append(
                            f"Title mismatch (similarity: {similarity:.1%})"
                        )
                        result['status'] = 'suspicious'

                # Check year match
                if entry['year'] and metadata.get('year'):
                    if int(entry['year']) != int(metadata['year']):
                        result['issues'].append(
                            f"Year mismatch: report says {entry['year']}, DOI says {metadata['year']}"
                        )
                        result['status'] = 'suspicious'

            else:
                print(f"✗ {metadata.get('error', 'Failed')}")
                result['status'] = 'unverified'
                result['issues'].append(f"DOI resolution failed: {metadata.get('error', 'unknown')}")

        # STEP 3: Check URL accessibility (if no DOI or DOI failed)
        if entry['url'] and result['status'] != 'verified':
            url_ok, url_status = self.verify_url(entry['url'])
            if url_ok:
                result['verification_methods'].append('URL')
                # Upgrade status if URL verifies
                if result['status'] in ['unknown', 'no_doi', 'unverified']:
                    result['status'] = 'url_verified'
                print(f"  [{entry['num']}] URL accessible ✓")
            elif url_status == REDDIT_REDIRECT:
                # not followed, so not checked; an offline finding still stands
                result['issues'].append(f"Not checked: {entry['url']} {url_status}")
                result['refused_redirect'] = True
                if result['status'] != 'suspicious':
                    result['status'] = NOT_CHECKED
            else:
                result['issues'].append(f"URL check failed: {url_status}")

        # STEP 4: Final fallback - no verification method
        if not entry['doi'] and not entry['url']:
            if entry.get('locator'):
                # A non-http locator (a local file:// path) is nothing
                # this gate can fetch: not checked, never suspicious for
                # that. An offline rule's finding above still stands.
                result['issues'].append(
                    f"Non-http locator, not checked: {entry['locator']}")
                if result['status'] != 'suspicious':
                    result['status'] = NOT_CHECKED
            else:
                if 'No DOI provided' not in ' '.join(result['issues']):
                    result['issues'].append("No DOI or URL - cannot verify")
                result['status'] = 'suspicious'

        return result

    def verify_all(self):
        """Verify all bibliography entries"""
        print(f"\n{'='*60}")
        print(f"CITATION VERIFICATION: {self.report_path.name}")
        print(f"{'='*60}\n")

        entries = self.extract_bibliography()

        if not entries:
            for e in self.errors or [
                'no "[N]" entries under "## Sources"; list every cited '
                'source as a "[N] Author (Year). \\"Title\\". URL" entry',
            ]:
                print(f"ERROR: {e}")
            print()
            return False

        print(f"Found {len(entries)} citations\n")

        results = []
        for entry in entries:
            result = self.verify_entry(entry)
            results.append(result)

            # Rate limiting
            time.sleep(0.5)

        # Summarize
        print(f"\n{'='*60}")
        print(f"VERIFICATION SUMMARY")
        print(f"{'='*60}\n")

        verified = [r for r in results if r['status'] == 'verified']
        url_verified = [r for r in results if r['status'] == 'url_verified']
        suspicious = [r for r in results if r['status'] == 'suspicious']
        unverified = [r for r in results if r['status'] in ['unverified', 'no_doi', 'unknown']]
        # Entries whose only locator is not http(s): checked by nothing
        # here, so they sit in none of the lists above and outside the
        # "at least half verified" share, which is over the checkable
        # entries (a DOI or an http(s) URL).
        not_checked = [r for r in results if r['status'] == NOT_CHECKED]
        checkable = len(results) - len(not_checked)

        print(f'DOI Verified: {len(verified)}/{len(results)}')
        print(f'URL Verified: {len(url_verified)}/{len(results)}')
        print(f'Suspicious: {len(suspicious)}/{len(results)}')
        print(f'Unverified: {len(unverified)}/{len(results)}')
        refused = [r for r in not_checked if r.get('refused_redirect')]
        why_not = ('non-http locator or redirect to Reddit' if refused
                   else 'non-http locator')
        print(f'Not checked: {len(not_checked)}/{len(results)} ({why_not})')
        by_snapshot = [r for r in results if r['status'] == SNAPSHOT_VERIFIED]
        if by_snapshot:
            print(f'Snapshot Verified: {len(by_snapshot)}/{len(results)}')
        print()

        if suspicious:
            print('SUSPICIOUS CITATIONS (Manual Review Needed):')
            for r in suspicious:
                print(f"\n  [{r['num']}]")
                for issue in r['issues']:
                    print(f"    - {issue}")
            print()

        if unverified and len(unverified) > 0:
            print('UNVERIFIED CITATIONS (Could not check):')
            for r in unverified:
                print(f"  [{r['num']}] {r['issues'][0] if r['issues'] else 'Unknown'}")
            print()

        if not_checked:
            print(f'NOT CHECKED CITATIONS ({why_not} — nothing to fetch):')
            for r in not_checked:
                print(f"  [{r['num']}] {r['issues'][0] if r['issues'] else 'Non-http locator'}")
            print()

        # Decision: the default run fails on any suspicious citation or
        # when fewer than half the checkable entries verified (E1-R4).
        # --strict additionally fails when any checkable entry verified
        # by neither DOI nor URL, i.e. it demands every checkable entry
        # verified; a not-checked entry fails neither mode.
        #
        # The no-network result (E2-R1) comes first and instead of the
        # pass/fail decision: nothing was checkable, which is not a
        # citation failure. main() turns the flag into exit 4. A
        # suspicious entry is the exception: the offline checks (the
        # hallucination patterns, an entry with no DOI and no URL) found
        # a defect that fails with or without a network, so the run keeps
        # its FAIL decision and exit 1 rather than "deliver, do not retry".
        total_verified = len(verified) + len(url_verified) + len(by_snapshot)

        if not suspicious and no_network(self.net_attempts, self.net_failures):
            print(NO_NETWORK_NOTE)
            self.no_network = True
            return False

        passed = True

        if suspicious:
            print('FAIL: Suspicious citations detected')
            passed = False

        # a refused redirect is left in the share as if it had verified, so it
        # can never be why a report fails
        share = checkable + len(refused)
        if share and (total_verified + len(refused)) / share < 0.5:
            print(f'FAIL: Less than 50% of citations verified '
                  f'({total_verified}/{checkable})')
            passed = False

        if self.strict_mode and unverified:
            print('STRICT MODE: Unverified citations found')
            passed = False

        if passed:
            print('CITATION VERIFICATION PASSED')
        return passed


def main():
    parser = argparse.ArgumentParser(
        description="Verify the citations in an unjangled-research report",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 verify_citations.py --report report.md

Exit codes:
  0  no suspicious citations and at least half the checkable entries
     verified (a DOI or an http(s) URL; --strict: every checkable entry)
  1  any suspicious citation, fewer than half the checkable entries
     verified, no bibliography section, or an unreadable report
  2  command-line usage error (argparse convention)
  4  no network: citations could not be checked — deliver the report
     marked "citations not checked" (reference/quality-gates.md step 11)

An entry whose only locator is not http(s) — a local file:// path — is
not checked: nothing is fetched for it, it is never suspicious or
unverified for that, it is left out of the half-verified share, and
--strict does not fail on it. An offline title or year rule still reads
it, and an entry with no locator at all is suspicious.

Note: Requires internet connection to check DOIs.
Uses free DOI resolver - no API key needed.
        """
    )

    parser.add_argument(
        '--report', '-r',
        type=str,
        required=True,
        help='Path to research report markdown file'
    )

    parser.add_argument(
        '--strict',
        action='store_true',
        help='Strict mode: additionally fail when any citation verified '
             'by neither DOI nor URL (default already fails on suspicious '
             'citations or fewer than half verified)'
    )

    args = parser.parse_args()
    report_path = Path(args.report)

    if not report_path.exists():
        print(f"ERROR: Report file not found: {report_path}")
        sys.exit(1)

    verifier = CitationVerifier(report_path, strict_mode=args.strict)
    passed = verifier.verify_all()

    if verifier.no_network:
        sys.exit(NO_NETWORK_EXIT)
    sys.exit(0 if passed else 1)


if __name__ == '__main__':
    main()
