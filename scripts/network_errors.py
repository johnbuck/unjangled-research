#!/usr/bin/env python3
"""The one "no network" rule both citation verifiers share (epic 2, E2-R1).

A run is a no-network run when it had at least one URL or DOI to check
and every attempt failed with a network error. The errors measured under
'unshare -rn' (a network namespace with no interfaces, Linux 6.x):

- urllib.request.urlopen raises urllib.error.URLError wrapping
  OSError(101, 'Network is unreachable') (ENETUNREACH) for DNS-name and
  IP-literal URLs alike; socket.create_connection raises the bare
  OSError. A caching nscd can still answer DNS inside the namespace, so
  a no-network DNS lookup may fail at connect, not at resolution.
- When the resolver itself cannot answer (no cached entry, no reachable
  server), urlopen raises URLError wrapping socket.gaierror, e.g.
  gaierror(-2, 'Name or service not known'); socket.getaddrinfo raises
  the bare gaierror.
- macOS spells the unreachable errnos 51 (ENETUNREACH) and 64
  (EHOSTUNREACH); the errno names below resolve per platform.

A timeout (socket.timeout / TimeoutError) is a slow network, not a
missing one, and is NOT a network error here. A mix of network errors
and real HTTP answers (any HTTPError, any status) keeps the caller's
normal outcome: the rule fires only when every attempt failed with a
network error.

Internal module of unjangled-research: run with --help for the note.
"""

try:
    import python_guard
except ModuleNotFoundError:  # python -I / -P: script dir not on sys.path
    pass

import errno
import os
import socket
import sys
import urllib.error
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:  # python -I / -P: script dir not on sys.path
    sys.path.insert(0, _HERE)
from forum_sources import is_reddit_url  # noqa: E402

REDDIT_REDIRECT = 'redirects to Reddit, which is never requested'


class RedditRedirect(urllib.error.URLError):
    """A server answered with a redirect to Reddit, and it was not followed.
    The URL counts as not checked."""

    def __init__(self):
        super().__init__(REDDIT_REDIRECT)


class _NoRedditRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if is_reddit_url(newurl):
            fp.close()
            raise RedditRedirect()
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def refuse_reddit_redirects():
    """Make urllib.request.urlopen raise RedditRedirect instead of following
    a redirect to Reddit. Both citation verifiers call it before a request."""
    urllib.request.install_opener(urllib.request.build_opener(_NoRedditRedirect))


# The errnos that mean "no route to any network": ENETUNREACH and
# EHOSTUNREACH (101/113 on Linux, 51/64 on macOS).
NETWORK_ERRNOS = frozenset({errno.ENETUNREACH, errno.EHOSTUNREACH})

# The one-line message both citation verifiers print on the no-network
# result (E2-R1, message rules E2-R10), and its exit code — no other
# outcome of either verifier uses it.
NO_NETWORK_NOTE = (
    'NOTE: no network: citations could not be checked. Deliver the '
    'report marked "citations not checked" (reference/quality-gates.md) '
    'and tell the user; do not retry.')
NO_NETWORK_EXIT = 4

# E2-R9: an internal module says what it is, not argparse usage.
INTERNAL_NOTE = (
    'NOTE: network_errors.py is an internal module of unjangled-research, '
    'not a user command; see SKILL.md for the commands.')


def is_network_error(exc):
    """True when exc (or any exception it wraps) is a no-network error:
    a DNS failure (socket.gaierror) or an OSError whose errno is
    ENETUNREACH or EHOSTUNREACH. urllib.error.URLError carries its cause
    in .reason (and in args), so wrapped and bare forms both classify.
    Timeouts, HTTP errors and everything else return False."""
    if not isinstance(exc, BaseException):
        return False
    seen = set()
    stack = [exc]
    while stack:
        e = stack.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, socket.gaierror):
            return True
        if isinstance(e, OSError) and getattr(e, 'errno', None) in NETWORK_ERRNOS:
            return True
        reason = getattr(e, 'reason', None)
        if isinstance(reason, BaseException):
            stack.append(reason)
        for arg in getattr(e, 'args', ()):
            if isinstance(arg, BaseException):
                stack.append(arg)
    return False


def no_network(attempts, network_failures):
    """The E2-R1 rule: the run had at least one URL or DOI to check
    (attempts > 0) and every attempt failed with a network error
    (network_failures == attempts)."""
    return attempts > 0 and network_failures == attempts


if __name__ == '__main__':
    # Internal module (E2-R9): --help and -h say what this is, exit 0,
    # and nothing else runs.
    print(INTERNAL_NOTE)
    sys.exit(0)
