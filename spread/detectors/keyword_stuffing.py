"""
Keyword Stuffing (KS): many topics unrelated to the repository, added to surface in unrelated searches.

A topic is grounded when it, or one of its official GitHub aliases (github/explore), occurs in the visible README
text, the description or the name (stemmed, with code blocks, images, link targets and HTML removed), or names the
primary language. Ungrounded topics are then checked semantically: the maximum cosine similarity between the topic and
the README passages (multilingual-e5-base) must exceed the topic's own null distribution, i.e. the 1 - alpha quantile
of its similarity to 1,000 unrelated reference READMEs. Topics still ungrounded count as related when their NPMI with
a grounded topic of the same repository is high (topic co-occurrence). Community-event topics (hacktoberfest, ...)
are ignored. A repository is flagged when >= min_irrelevant topics and >= min_irrelevant_ratio of its content topics
remain irrelevant.
"""

import json
import re
from functools import lru_cache
from html.parser import HTMLParser
from typing import Dict, Iterable, List, Optional, Set, Tuple

import snowballstemmer
from markdown_it import MarkdownIt

from spread.base import Detector, Result
from spread.data import ROOT, Repo
from spread.store import readmes

_STEMMER = snowballstemmer.stemmer('english')
# language names with symbols are rewritten before tokenization
_SYMBOLS = [(re.compile(r'c\+\+', re.I), ' cpp '), (re.compile(r'(?<!\w)c#', re.I), ' csharp '),
            (re.compile(r'(?<!\w)f#', re.I), ' fsharp '), (re.compile(r'(?<!\w)\.net\b', re.I), ' dotnet ')]
_WORD = re.compile(r'[^\W_]+')
_CJK = r'\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af\U00020000-\U0002ffff'
_SCRIPT_BOUNDARY = re.compile(
    rf'(?<=[{_CJK}])(?=[A-Za-z0-9]|\.(?i:net)(?![A-Za-z0-9_]))|(?<=[A-Za-z0-9])(?=[{_CJK}])')
_CAMEL = re.compile(r'(?<=[a-z0-9])(?=[A-Z])')
_URL = re.compile(r'(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+', re.I)
_MD = MarkdownIt('commonmark', {'html': True}).enable(['table', 'strikethrough'])
CASE_SENSITIVE_WORDS = {'go'}         # common English word: only the case-sensitive spelling (Go) counts
MAX_JOIN = 3                          # max adjacent words joined (node + js -> nodejs)


@lru_cache(maxsize=500_000)
def stem(word: str) -> str:
    return _STEMMER.stemWord(word)


def _symbols(text: str) -> str:
    for pattern, repl in _SYMBOLS:
        text = pattern.sub(repl, text)
    return text


def words(text: str) -> List[str]:
    """Lower-case words without symbols (not stemmed)."""
    return _WORD.findall(_symbols(_SCRIPT_BOUNDARY.sub(' ', text or '')).lower())


def split_name(name: str) -> str:
    """Repository name MoneyPrinterTurbo / money-printer_turbo -> 'Money Printer Turbo'"""
    return _CAMEL.sub(' ', re.sub(r'[-_.]+', ' ', name or ''))


def key(name: str) -> str:
    """Normalized form for alias lookup: stems joined by spaces."""
    return ' '.join(stem(w) for w in words(name.replace('-', ' ')))


class _HtmlText(HTMLParser):
    """Text between HTML tags, without attributes, comments and <pre>/<script>/<style> content."""
    SKIP = {'pre', 'script', 'style'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def html_text(html: str) -> str:
    parser = _HtmlText()
    parser.feed(html)
    parser.close()
    return ' '.join(parser.parts)


def strip_urls(text: str) -> str:
    return _URL.sub(' ', text or '')


def visible_text(markdown: str, _nested: bool = False) -> str:
    """README (Markdown) -> rendered visible text without code blocks, images, link targets, HTML and URLs."""
    out: List[str] = []
    for tok in _MD.parse(markdown or ''):
        if tok.type in ('fence', 'code_block'):
            continue
        if tok.type == 'html_block':
            # Markdown directly following HTML (without a blank line) belongs to the HTML block; parse it once more
            inner = html_text(tok.content)
            out.append(inner if _nested else visible_text(inner, _nested=True))
        elif tok.type == 'inline':
            for c in tok.children or []:
                if c.type in ('text', 'code_inline'):         # images (including alt text) are skipped
                    out.append(c.content)
                elif c.type in ('softbreak', 'hardbreak'):
                    out.append(' ')
            out.append('\n')
    return strip_urls(''.join(out))


def prose(readme: Optional[str], description: str = '') -> str:
    """Text used for detection: visible README text + description (URLs removed)."""
    return '\n'.join(x for x in (visible_text(readme) if readme else '', strip_urls(description)) if x.strip())


def case_sensitive(tokens: List[str]) -> bool:
    return len(tokens) == 1 and (len(tokens[0]) == 1 or tokens[0] in CASE_SENSITIVE_WORDS)


class Evidence:
    """Textual evidence of a repository (prose, name, primary language)."""

    def __init__(self, text: str, name: str = '', language: str = ''):
        text = '\n'.join(x for x in (text or '', split_name(name)) if x)
        raw = words(text)
        stems = [stem(w) for w in raw]
        self.unigrams: Set[str] = set(stems)
        self.sequence = ' ' + ' '.join(stems) + ' '          # phrase match on the stem sequence
        self.joined: Set[str] = {stem(''.join(raw[i:i + n])) for n in range(2, MAX_JOIN + 1)
                                 for i in range(len(raw) - n + 1)}
        self.cased: Set[str] = set(_WORD.findall(_symbols(_SCRIPT_BOUNDARY.sub(' ', text))))  # C / R / Go
        self.language = key(language) if language else ''

    def has(self, name: str) -> bool:
        """Whether a topic or alias occurs in the text."""
        raw = words(name.replace('-', ' '))
        if not raw:
            return False
        if case_sensitive(raw):
            return raw[0].upper() in self.cased if len(raw[0]) == 1 else raw[0].capitalize() in self.cased
        stems = [stem(w) for w in raw]
        if len(stems) == 1:
            if stems[0] in self.unigrams or stems[0] in self.joined:
                return True
        elif ' ' + ' '.join(stems) + ' ' in self.sequence:
            return True
        joined = stem(''.join(raw))
        return joined in self.unigrams or joined in self.joined


class Aliases:
    """Topic alias groups: key(name) -> all names of the group."""

    def __init__(self, groups: Iterable[Dict]):
        self.index: Dict[str, Set[str]] = {}
        for g in groups:
            names = set(g['names'])
            for n in names:
                k = key(n)
                if k:
                    self.index.setdefault(k, set()).update(names)

    @classmethod
    def load(cls, path) -> 'Aliases':
        return cls(json.loads(path.read_text(encoding='utf-8'))['groups'])

    def names(self, topic: str) -> List[str]:
        """The topic followed by its aliases (sorted)."""
        others = self.index.get(key(topic), set()) - {topic}
        return [topic] + sorted(others)


def topic_evidence(topic: str, ev: Evidence, aliases: Aliases) -> Optional[str]:
    """Evidence for a topic: 'text' / 'alias:<name>' / 'language', or None."""
    names = aliases.names(topic)
    if ev.has(topic):
        return 'text'
    for n in names[1:]:
        if ev.has(n):
            return f'alias:{n}'
    if ev.language and any(key(n) == ev.language for n in names):
        return 'language'
    return None


def judge(topics: List[str], ev: Evidence, aliases: Aliases) -> Tuple[List[str], Dict[str, str]]:
    """-> (ungrounded topics, {grounded topic: evidence})"""
    irrelevant, found = [], {}
    for t in topics:
        how = topic_evidence(t, ev, aliases)
        if how is None:
            irrelevant.append(t)
        else:
            found[t] = how
    return irrelevant, found


def is_stuffing(n_topics: int, n_irrelevant: int, min_irrelevant: int, min_ratio: float) -> bool:
    return n_topics > 0 and n_irrelevant >= min_irrelevant and n_irrelevant / n_topics >= min_ratio


# Community-event and contributor-recruiting topics do not describe the content and are ignored.
META_TOPIC = re.compile(r'^(hacktoberfest(-?\d{2,4})?(-accepted)?|hacktober(fest)?-?\d{0,4}|good-?first-?issues?|first-?timers?(-only)?|'
                        r'up-?for-?grabs|beginner-?friendly|help-?wanted|contributions?-?welcome|open-?source|opensource|foss)$', re.I)


def is_meta(topic: str) -> bool:
    return bool(META_TOPIC.match(topic))


def chunks(text: str, name: str = '', max_chars: int = 500, max_chunks: int = 64) -> List[str]:
    """Passages for semantic matching: README / description lines merged into <= max_chars characters (at most
    max_chunks passages), plus the split repository name."""
    if max_chars <= 0 or max_chunks < 0:
        raise ValueError('max_chars must be positive and max_chunks nonnegative')
    out, cur = [], ''
    for line in (l.strip() for l in (text or '').splitlines()):
        if not line:
            continue
        for start in range(0, len(line), max_chars):
            part = line[start:start + max_chars]
            if cur and len(cur) + len(part) + 1 > max_chars:
                out.append(cur)
                cur = ''
            if len(out) >= max_chunks:
                break
            cur = (cur + ' ' + part).strip() if cur else part
        if len(out) >= max_chunks:
            break
    if cur and len(out) < max_chunks:
        out.append(cur)
    if name:
        out.append(split_name(name))
    return out


def topic_query(topic: str, aliases: 'Aliases') -> str:
    """Query text of a topic, e.g. 'k8s (kubernetes)'."""
    names = aliases.names(topic)
    q = topic.replace('-', ' ')
    others = [n.replace('-', ' ') for n in names[1:4]]
    return f"{q} ({', '.join(others)})" if others else q


class Cooccurrence:
    """Topic coherence: a topic is related when its NPMI with a grounded topic of the repository exceeds tau
    (95th percentile of random topic pairs; Bouma 2009). Built from the topics of 22k repositories outside the scan
    (reference/topic_cooccurrence.npz); the repository's own contribution is removed (leave-one-out)."""

    def __init__(self, path: str):
        import numpy as np
        z = np.load(ROOT / path)
        names = [str(t) for t in z['topics']]
        self.index = {t: i for i, t in enumerate(names)}
        self.count = z['count'].astype(int)
        self.pairs = {(int(i), int(j)): int(c) for (i, j), c in zip(z['pairs'], z['pair_count'])}
        self.n = int(z['n_repos'])
        self.tau = float(z['tau'])
        self.min_co = int(z['min_co'])
        self.corpus = set(int(i) for i in z['corpus_ids'])

    def npmi(self, a: str, b: str, own: bool) -> Optional[float]:
        """own: the repository itself is in the corpus with both topics; its own co-occurrence is removed."""
        import math
        a, b = a.lower(), b.lower()
        if a == b or a not in self.index or b not in self.index:
            return None
        i, j = sorted((self.index[a], self.index[b]))
        c = self.pairs.get((i, j), 0) - (1 if own else 0)
        n = self.n - (1 if own else 0)
        if c < self.min_co:
            return None
        ca, cb = self.count[self.index[a]] - (1 if own else 0), self.count[self.index[b]] - (1 if own else 0)
        pab, pa, pb = c / n, ca / n, cb / n
        return math.log(pab / (pa * pb)) / -math.log(pab)

    def coherent(self, topic: str, grounded: List[str], repo_id: int) -> Optional[Tuple[str, float]]:
        own = repo_id in self.corpus
        best = None
        for g in grounded:
            v = self.npmi(topic, g, own)
            if v is not None and v > self.tau and (best is None or v > best[1]):
                best = (g, v)
        return best


class Semantic:
    """Semantic relevance: max cosine similarity between a topic and the repository passages, compared with the
    topic's null distribution over 1,000 unrelated reference READMEs (reference/ks_semantic_reference.*)."""

    def __init__(self, model: str, reference: str, alpha: float):
        import numpy as np
        from spread.detectors.text_embedding import Embedder
        self.np, self.alpha = np, alpha
        self.emb = Embedder.get(ROOT / 'reference' / 'models' / model)
        reference_path = ROOT / reference
        meta = json.loads(reference_path.with_suffix('.json').read_text(encoding='utf-8'))
        with np.load(reference_path, allow_pickle=False) as z:
            self.vectors, offsets = z['vectors'].astype(np.float32), z['offsets']
        self.starts = offsets[:-1]
        self.ref_topics = [{t.lower() for t in r['topics']} for r in meta['repos']]
        self.ref_evidence = [Evidence(r['text'], r['full_name'].split('/')[-1], r.get('language') or '') for r in meta['repos']]
        self._thresholds: Dict[str, float] = {}

    def threshold(self, topic: str, qv, aliases: 'Aliases') -> float:
        if topic not in self._thresholds:
            np = self.np
            per_ref = np.maximum.reduceat(self.vectors @ qv, self.starts)
            names = aliases.names(topic)
            keep = [i for i in range(len(per_ref))
                    if topic.lower() not in self.ref_topics[i] and not any(self.ref_evidence[i].has(n) for n in names)]
            self._thresholds[topic] = float(np.quantile(per_ref[keep], 1 - self.alpha)) if keep else 1.0
        return self._thresholds[topic]

    def scores(self, topics: List[str], passages: List[str], aliases: 'Aliases') -> Dict[str, Tuple[float, float]]:
        """{topic: (score, threshold of the topic)}"""
        if not topics:
            return {}
        q = self.emb.queries([topic_query(t, aliases) for t in topics])
        d = self.emb.passages(passages) if passages else None
        out = {}
        for i, t in enumerate(topics):
            s = float((d @ q[i]).max()) if d is not None else 0.0
            out[t] = (round(s, 4), round(self.threshold(t, q[i], aliases), 4))
        return out


class KeywordStuffing(Detector):
    category = 'keyword_stuffing'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.aliases = Aliases.load(ROOT / params['aliases_path'])
        self.semantic = (Semantic(params['semantic_model'], params['semantic_reference'], params['semantic_alpha'])
                         if params.get('semantic_model') else None)
        self.cooccur = Cooccurrence(params['cooccurrence_reference']) if params.get('cooccurrence_reference') else None

    def detect(self, repo: Repo) -> Result:
        p = self.params
        if not repo.has_snapshot:
            return self.missing('no repository metadata')
        topics = repo.topics
        if not topics:
            return self.skip('no topics')
        if repo.id not in (got := readmes(self.ch, [repo.id])):
            return self.missing('README not available', {'topics': topics})
        content_readme = got[repo.id]
        notes = [] if content_readme is not None else ['no README; description only']
        if content_readme is None and not repo.description:
            return self.skip('no README and no description', {'topics': topics}, notes)
        text = prose(content_readme, repo.description)
        length = len(re.sub(r'\s+', ' ', text).strip())
        if length < p['min_readme_length']:
            return self.skip(f"too little text ({length} characters < {p['min_readme_length']})",
                             {'text_length': length, 'topics': topics}, notes)
        meta = [t for t in topics if is_meta(t)]
        content = [t for t in topics if not is_meta(t)]
        if not content:
            return self.no(f"only community-event topics ({', '.join(meta)})", {'meta_topics': meta}, notes)
        ev = Evidence(text, repo.name, repo.language)
        unmatched, found = judge(content, ev, self.aliases)
        scores = self.semantic.scores(unmatched, chunks(text, repo.name), self.aliases) if self.semantic else {}
        irrelevant = [t for t in unmatched if t not in scores or scores[t][0] <= scores[t][1]]
        for t in unmatched:
            if t not in irrelevant:
                found[t] = f'semantic:{scores[t][0]:.3f}>{scores[t][1]:.3f}'
        if self.cooccur and irrelevant:
            grounded = list(found)
            for t in list(irrelevant):
                hit = self.cooccur.coherent(t, grounded, repo.id)
                if hit:
                    irrelevant.remove(t)
                    found[t] = f'cooccur:{hit[0]}:{hit[1]:.3f}'
        n, k = len(content), len(irrelevant)
        ratio = k / n
        details = {'total_topics': n, 'irrelevant_count': k, 'irrelevant_ratio': round(ratio, 4),
                   'irrelevant_topics': irrelevant, 'irrelevant_scores': {t: scores.get(t) for t in irrelevant},
                   'evidence': found, 'meta_topics': meta, 'language': repo.language,
                   'semantic_model': p.get('semantic_model'), 'semantic_alpha': p.get('semantic_alpha'),
                   'cooccurrence_tau': self.cooccur.tau if self.cooccur else None, 'min_irrelevant': p['min_irrelevant'],
                   'min_irrelevant_ratio': p['min_irrelevant_ratio'],
                   'text_length': length}
        summary = f'{k}/{n} topics ({ratio:.0%}) unrelated to the repository (no textual, semantic or co-occurrence evidence)'
        if is_stuffing(n, k, p['min_irrelevant'], p['min_irrelevant_ratio']):
            return self.yes(summary + ': ' + ', '.join(irrelevant[:8]) + (' ...' if k > 8 else ''), details, notes)
        return self.no(summary + f" (requires >= {p['min_irrelevant']} and >= {p['min_irrelevant_ratio']:.0%})", details, notes)
