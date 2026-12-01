#!/usr/bin/env python3
"""Check one fixed stock synthetic listing via GET in an already bound browser scope."""
from dataclasses import dataclass, field
from html.parser import HTMLParser
from http.client import HTTPException
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

LISTING_URL = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'
TITLE = 'Kareero Fixture — Synthetic Research Associate'
EXCERPT = 'Synthetic vacancy for the local Kareero recruitment fixture.'
SCHEMA = 'kar17-stock-listing-preflight-v1'
MAX_BODY = 2 * 1024 * 1024
REQUEST_DEADLINE_SECONDS = 8
CHILD_CODE = "import runpy, sys; runpy.run_path(sys.argv[1])['print_worker_result']()"
MATCH = 'STOCK_HTML_MATCHED'
REASON_CODES = frozenset({
    'MARKUP_LIMIT', 'DUPLICATE_ATTRIBUTE', 'BODY_LIMIT', 'GENERATOR_MISMATCH', 'SOURCE_MISMATCH',
    'LISTING_SHAPE_MISMATCH', 'TITLE_MISMATCH', 'EXCERPT_MISMATCH', 'JOB_ID_MISMATCH',
    'EMPLOYER_MISMATCH', 'GET_RESPONSE_UNAVAILABLE', 'GET_OR_MARKUP_UNAVAILABLE',
})
VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())
EXCLUDE = frozenset('a button canvas details form iframe input noscript option script select style summary svg template textarea'.split())
PLACEHOLDERS = frozenset(('', 'my company', 'your company', 'company name', 'company', 'unknown', 'n/a'))


class Unavailable(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Unavailable(reason)


@dataclass
class Element:
    tag: str
    attributes: dict[str, str | None] = field(default_factory=dict)
    children: list = field(default_factory=list)

    def elements(self):
        for child in self.children:
            if isinstance(child, Element):
                yield child
                yield from child.elements()

    def attr(self, key):
        return self.attributes.get(key) or ''

    def has_class(self, name):
        return name in self.attr('class').split()

    def text(self):
        if (self.tag in EXCLUDE or 'hidden' in self.attributes or 'inert' in self.attributes or
                self.attr('aria-hidden').casefold() == 'true'):
            return ''
        return ''.join(child if isinstance(child, str) else child.text() for child in self.children)


class ListingParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.document = Element('')
        self.stack = [self.document]
        self.elements_seen = 0

    def append(self, tag, attributes, push):
        self.elements_seen += 1
        require(self.elements_seen <= 16000 and len(self.stack) <= 64, 'MARKUP_LIMIT')
        unique = dict(attributes)
        require(len(unique) == len(attributes), 'DUPLICATE_ATTRIBUTE')
        node = Element(tag, unique)
        self.stack[-1].children.append(node)
        if push:
            self.stack.append(node)

    def handle_starttag(self, tag, attributes):
        self.append(tag, attributes, tag not in VOID)

    def handle_startendtag(self, tag, attributes):
        self.append(tag, attributes, False)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def normalized(text):
    return ' '.join(text.split())


def one(candidates, reason):
    values = list(candidates)
    require(len(values) == 1, reason)
    return values[0]


def verify_markup(body):
    require(0 < len(body) <= MAX_BODY, 'BODY_LIMIT')
    parser = ListingParser()
    parser.feed(body.decode('utf-8', 'strict'))
    parser.close()
    all_nodes = list(parser.document.elements())
    generator = one((node for node in all_nodes if node.tag == 'meta' and node.attr('name') == 'generator'),
                    'GENERATOR_MISMATCH')
    require(generator.attr('content') == 'Odoo', 'GENERATOR_MISMATCH')
    source = one((node for node in all_nodes if node.tag == 'meta' and node.attr('property') == 'og:url'),
                 'SOURCE_MISMATCH')
    require(source.attr('content') == LISTING_URL, 'SOURCE_MISMATCH')
    root = one((node for node in all_nodes if node.attr('id') == 'wrap' and node.has_class('js_hr_recruitment')),
               'LISTING_SHAPE_MISMATCH')
    listing = one((node for node in root.children if isinstance(node, Element) and
                   'itemscope' in node.attributes and node.attr('itemtype') == 'https://schema.org/JobPosting'),
                  'LISTING_SHAPE_MISMATCH')
    sections = [node for node in listing.children if isinstance(node, Element)]
    header = one((node for node in sections if node.tag == 'section' and any(item.tag == 'h1' for item in node.elements())),
                 'TITLE_MISMATCH')
    heading = one((node for node in header.elements() if node.tag == 'h1'), 'TITLE_MISMATCH')
    title = one((node for node in listing.elements() if node.tag == 'meta' and node.attr('itemprop') == 'title'),
                'TITLE_MISMATCH')
    require(normalized(heading.text()) == TITLE == normalized(title.attr('content')), 'TITLE_MISMATCH')
    later = sections[sections.index(header) + 1:]
    marker = next((index for index, node in enumerate(later) if node.has_class('oe_structure')), None)
    require(marker == 1 and later[0].tag == 'div' and normalized(later[0].text()) == EXCERPT, 'EXCERPT_MISMATCH')
    main_objects = [node.attr('data-main-object') for node in all_nodes if 'data-main-object' in node.attributes]
    require(main_objects == ['hr.job(1,)'], 'JOB_ID_MISMATCH')
    employer = [node.attr('content') for org in listing.elements() if org.attr('itemprop') == 'hiringOrganization'
                for node in org.elements() if node.tag == 'meta' and node.attr('itemprop') == 'name']
    require(len(employer) <= 1 and all(normalized(value).casefold() in PLACEHOLDERS for value in employer),
            'EMPLOYER_MISMATCH')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify_live():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(LISTING_URL, method='GET')
    with opener.open(request, timeout=5) as reply:
        require(reply.status == 200 and reply.geturl() == LISTING_URL and
                reply.headers.get_content_type() == 'text/html', 'GET_RESPONSE_UNAVAILABLE')
        verify_markup(reply.read(MAX_BODY + 1))


def print_worker_result():
    try:
        verify_live()
        print(MATCH)
    except Unavailable as exc:
        reason = str(exc)
        print(reason if reason in REASON_CODES else 'GET_OR_MARKUP_UNAVAILABLE')
    except (OSError, UnicodeError, HTTPException):
        print('GET_OR_MARKUP_UNAVAILABLE')


def collect_worker(command, *, deadline=REQUEST_DEADLINE_SECONDS):
    expires = time.monotonic() + deadline
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        return 'READER_UNAVAILABLE'
    try:
        try:
            child.wait(timeout=max(0, expires - time.monotonic()))
        except subprocess.TimeoutExpired:
            try:
                child.kill()
                child.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                return 'READER_CLEANUP_UNCONFIRMED'
            return 'REQUEST_DEADLINE'
        if time.monotonic() >= expires:
            return 'REQUEST_DEADLINE'
        if child.returncode != 0:
            return 'READER_UNAVAILABLE'
        # The retained worker has exited and writes at most one fixed token.
        output = child.stdout.read(65)
        if len(output) > 64:
            return 'READER_UNAVAILABLE'
        observation = output.decode('ascii', 'strict').rstrip('\r\n')
    except (OSError, UnicodeError):
        return 'READER_UNAVAILABLE'
    finally:
        child.stdout.close()
    return observation if observation == MATCH or observation in REASON_CODES else 'READER_UNAVAILABLE'


def main(argv):
    facts = {'schema': SCHEMA, 'scope': 'LOOPBACK_SYNTHETIC_LISTING', 'outcome': 'INCOMPLETE'}
    if argv == ['--verify-owned-listing']:
        try:
            worker = str(Path(__file__).resolve(strict=True))
        except OSError:
            observation = 'READER_UNAVAILABLE'
        else:
            observation = collect_worker([sys.executable, '-I', '-B', '-c', CHILD_CODE, worker])
        if observation == MATCH:
            facts['outcome'] = MATCH
        else:
            facts['reason'] = observation
    else:
        facts['reason'] = 'EXPLICIT_MODE_REQUIRED'
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] == MATCH else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
