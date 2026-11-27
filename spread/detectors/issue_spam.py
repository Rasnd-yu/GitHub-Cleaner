"""
Issue Spam (IS): issues unrelated to the project that deliver phishing, scams, promotion, adult, gambling or illicit
content. An issue counts as spam when all three hold:
1. the text classifier (reference/issue_spam_model.pkl, TF-IDF + MLP) labels title + body as spam
   (only the max_issues_to_check most recent issues);
2. the author is unrelated to the project (not a member / contributor / owner / core developer, not a GitHub App or a
   service account that opens issues on behalf of the repository);
3. the text carries a harmful signal: a short link, contact details, a promotion / scam / adult / gambling / illicit
   term, or an external link that recurs (same author twice, or the same domain from two unrelated authors and never in
   issues the classifier considers normal).
A repository is flagged when it has >= min_spam_issues spam issues.
"""

import logging
import pickle
import re
import unicodedata
import warnings
from collections import Counter, defaultdict
from typing import Dict, List

from spread.base import Detector, Result
from spread.data import ROOT, Repo, db_time
from spread.detectors.reputation_farming import MEMBER_ASSOCIATIONS, ReputationFarming

log = logging.getLogger(__name__)
SERVICE_ACCOUNTS = ('utterances-bot',)       # opens issues on behalf of the repository (comment system)

_URL = re.compile(r'(?:\bhttps?://|\bwww\.)([^\s/<>()\[\]{}"\'`|\\]+)', re.I)
SHORTENERS = ('bit.ly', 'bit.do', 'tinyurl.com', 't.co', 't.ly', 't.me', 'goo.gl', 'goo.su', 'is.gd', 'v.gd', 'cutt.ly', 'cutt.us',
              'rb.gy', 'shorturl.at', 'wa.me', 'linktr.ee', 'tiny.cc', 'ow.ly', 'buff.ly', 's.id', 'rebrand.ly', 'clck.ru',
              'lnkd.in', 'u.to', 'heylink.me', 'shorturl.asia', 'urlz.fr', 'tr.ee')
_SHORT = re.compile(r'(?<![\w.])(' + '|'.join(re.escape(d) for d in SHORTENERS) + r')/\S+', re.I)
OK_HOSTS = ('github.com', 'github.io', 'githubusercontent.com', 'github.blog', 'githubassets.com', 'ghcr.io',
            'stackoverflow.com', 'stackexchange.com', 'imgur.com')
_LOCAL = re.compile(r'^(?:localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|'
                    r'(?:.+\.)?example\.(?:com|org|net)$|.+\.(?:local|test|example|invalid|localhost)$)')
_PHONE = re.compile(r'(?<![\w.])\+?\(?\d{1,4}\)?(?:[\s.\-]{0,2}\(?\d{2,4}\)?){2,5}(?![\w.])')
_CONTACT = re.compile(r'\b(?:call|calling|phone|helpline|hotline|toll[\s-]?free|customer\s+(?:service|support|care)|'
                      r'support\s+(?:team\s+)?number|contact\s+(?:us|number)|whats\s?app)\b|客服|电话|热线|联系方式', re.I)
_MESSENGER = re.compile(r'(?:\b(?:whats\s?app|telegram|tg|wechat|skype|kakao(?:\s?talk)?|viber|line|signal|qq)\b|微信|薇信|扣扣)'
                        r'\s*(?:id|number|no\.?|号码?|群)?\s*[:：]\s*[@+\w]'
                        r'|加\s*(?:微信|薇信|[vV]信?|QQ|qq|扣扣)|联系\s*(?:微信|QQ|qq|电报)', re.I)


def _terms(*patterns: str) -> re.Pattern:
    return re.compile('|'.join(f'(?:{p})' for p in patterns), re.I)


# Terms that, in an issue tracker, almost only occur in advertising or scams; broad words (bitcoin, airdrop, ...) only
# count together with their context.
SIGNAL_TERMS: Dict[str, re.Pattern] = {
    'promotion': _terms(
        r'\bbuy\s+(?:cheap\s+)?(?:followers|likes|views|subscribers|reviews|backlinks|accounts?)\b',
        r'\b(?:tiktok|instagram|insta|youtube|twitter|facebook|spotify)\s+(?:followers|likes|views|subscribers|fans)\b',
        r'\bfree\s+(?:followers|likes|views|subscribers|robux|v-?bucks|gift\s*cards?|coins|gems|diamonds|spins)\b',
        r'\b(?:gift\s*card|robux|v-?bucks|coins?|gems|followers)\s+generator\b',
        r'\bseo\s+(?:services?|agency|experts?)\b', r'\bbacklinks?\b', r'\bguest\s+post(?:ing)?\b',
        r'\b(?:promo|coupon|discount)\s+codes?\b',
        r'\b(?:watch|stream(?:ing)?)\b(?:\s+\S+){0,6}?\s+(?:live\s+stream(?:ing)?|online\s+free|free\s+online|full\s+movie|'
        r'full\s+episodes?|live\s+free|free\s+live)\b',
        r'\blive\s*stream(?:ing)?\s+(?:free|online)\b', r'\bfull\s+movie\b', r'\b(?:123movies|putlocker|fmovies)\b',
        r'\b(?:live\s*)?streams?\s+(?:free|online|live)\b',
        r'\bwatch\b(?:\s+\S+){0,6}?\s+(?:tv|movies?|match|fights?|episodes?|series|serials?|dramas?|ufc|nfl|nba)\b',
        r'\bfree\s+(?:download|movies?|streaming)\b',
        r'\b(?:best|top|leading|affordable|professional)\b(?:\s+\S+){0,4}?\s+(?:services?|agency|company|planners?|planning|experts?)\s+in\s+\w+',
        r'\bmod\s+apk\b', r'\b(?:crack(?:ed)?|keygen|serial\s+key|activation\s+key)\s+(?:free|download|full)\b',
        r'\bmake\s+money\b', r'\bearn\s+(?:money|\$\s?\d+)', r'\bwork\s+from\s+home\b', r'\bpassive\s+income\b',
        r'\b(?:payday|personal|instant)\s+loans?\b', r'\bloan\s+(?:app|offer)s?\b',
        r'\b(?:essay|thesis)\s+(?:writing|writers?|help)\b', r'\b(?:assignment|homework|dissertation)\s+help\b',
        r'\b(?:buy|fake|real)\s+(?:diplomas?|degrees?|passports?|driver\'?s?\s+licen[cs]es?|id\s+cards?|documents)\b',
        r'\b(?:diploma|degree)s?\s+(?:for\s+sale|certificates?)\b',
        r'刷粉|代刷|刷赞|涨粉|引流|兼职|网赚|日赚|日结|网贷|办证|代办证件|代开发票|发票代开|假文凭|文凭|学历(?:认证|代办)',
        r'机场(?:节点|订阅|推荐)|翻墙(?:节点|机场)|免费观看|在线观看'),
    'scam/phishing': _terms(
        r'\bcustomer\s+(?:service|support|care)\s+(?:number|phone|helpline|line)\b', r'\bhelp\s*line\b', r'\bhot\s*line\b',
        r'\btoll[\s-]?free\b', r'\bsupport\s+(?:phone\s+)?number\b',
        r'\brecover(?:y)?\s+(?:your\s+|my\s+)?(?:hacked\s+|lost\s+|stolen\s+|scammed\s+)?(?:account|wallet|funds|crypto|bitcoin|money)\b',
        r'\b(?:hacked|stolen|scammed)\s+(?:account|wallet|funds|crypto|bitcoin)\b',
        r'\b(?:crypto|bitcoin|btc|funds?|asset)\s+recovery\b', r'\brecovery\s+(?:expert|specialist|agent|hackers?|services?)\b',
        r'\bhire\s+(?:a\s+)?hackers?\b', r'\b(?:ethical|genuine|legit|professional)\s+hackers?\b',
        r'\b(?:seed|recovery|mnemonic)\s+phrase\b', r'\bgiveaway\b',
        r'\b(?:crypto|token|nft|coin)\s+airdrop\b', r'\bairdrop\s+(?:claim|tokens?|rewards?|event|is\s+live)\b',
        r'\bclaim\s+(?:your\s+|the\s+)?(?:free\s+)?(?:rewards?|tokens?|airdrop|nfts?|prizes?)\b',
        r'\bfree\s+(?:crypto|bitcoin|btc|eth|usdt|nfts?|tokens)\b', r'\bdouble\s+your\s+(?:crypto|bitcoin|btc|money)\b',
        r'\b(?:binary\s+options?|forex)\s+(?:trading|investment|signals?)\b', r'\binvestment\s+(?:platform|opportunity|plan)s?\b',
        r'\b(?:coinbase|binance|metamask|trust\s*wallet|kraken|crypto\.com|cash\s*app|paypal|venmo|robinhood|facebook|instagram|'
        r'whatsapp|gmail|yahoo|outlook|hotmail|quickbooks|norton|mcafee|geek\s*squad|expedia|airlines?)\b[\s\S]{0,60}?'
        r'\b(?:best[\s_-]+support|support[\s_-]+(?:number|phone|line|team)|help[\s_-]*desk|customer[\s_-]+(?:service|care|support)|'
        r'help[\s_-]*line|phone[\s_-]+number|contact[\s_-]+number)\b',
        r'\bsecurity\s+alert\b', r'\b(?:account|repository)\s+(?:has\s+been\s+|was\s+|is\s+)?(?:suspended|flagged|compromised)\b',
        r'\bverify\s+your\s+(?:account|wallet|identity)\b',
        r'客服|热线|刷单|返利|投资理财|理财平台|高回报|稳赚|空投领取|代币领取|资金(?:追回|找回)|黑客(?:追回|服务)'),
    'adult': _terms(
        r'\bporn\w*', r'\bxxx\b', r'\bsex(?:y|ual|ting)?\b', r'\bnudes?\b', r'\bnaked\b', r'\bonlyfans\b', r'\bescorts?\b',
        r'\bhook\s?ups?\b', r'\bcam\s?girls?\b', r'\badult\s+(?:content|sites?|videos?|dating)\b', r'\bdating\s+(?:sites?|apps?)\b',
        r'\bbokep\b', r'\bhot\s+(?:pics|photos|girls|singles)\b', r'\bhorny\b', r'\bjerk(?:ing)?\s+off\b', r'\bmasturbat\w*',
        r'色情|成人(?:网站|视频|直播)|约炮|裸聊|黄色(?:网站|视频)|AV女优|一夜情|上门服务|援交'),
    'gambling': _terms(
        r'\bcasinos?\b', r'\bgambl\w+', r'\bbetting\b', r'\bsports?\s*books?\b', r'\bslots?\s+(?:online|gacor|machines?)\b',
        r'\bgacor\b', r'\btogel\b', r'\bjudi\b', r'\bpoker\s+online\b', r'\bbaccarat\b', r'\b(?:1xbet|bet365|melbet)\b',
        r'赌博|博彩|赌场|百家乐|时时彩|六合彩|体育投注|彩票(?:平台|网站|代理)|网赌|棋牌(?:平台|游戏)'),
    'illicit goods': _terms(
        r'\b(?:viagra|cialis|levitra|kamagra|nembutal|pentobarbital|adderall|xanax|oxycodone|oxycontin|percocet|fentanyl|'
        r'tramadol|hydrocodone|ketamine|mdma|cocaine|methamphetamine)\b', r'\bcrystal\s+meth\b',
        r'\b(?:buy|order)\s+(?:\S+\s+){0,2}(?:pills|weed|cannabis|marijuana)\s+online\b', r'\bonline\s+pharmacy\b',
        r'\bwithout\s+(?:a\s+)?prescription\b',
        r'冰毒|大麻|毒品|摇头丸|迷药|听话水|K粉'),
}


def external_hosts(text: str) -> List[str]:
    """Domains of external links (GitHub, Stack Overflow, imgur, local / example hosts and shorteners excluded)."""
    out = set()
    for m in _URL.finditer(text):
        h = m.group(1).lower().split('@')[-1].split(':')[0].rstrip('.,;!?')
        if '.' not in h or _LOCAL.match(h) or h in SHORTENERS or any(h == d or h.endswith('.' + d) for d in OK_HOSTS):
            continue
        out.add(h)
    return sorted(out)


def analyze(text: str):
    """(strong signals, external link domains), e.g. (['short-link bit.ly', 'contact', 'gambling'], ['example.shop'])"""
    text = unicodedata.normalize('NFKC', text or '')
    strong = []
    short = sorted({m.group(1).lower() for m in _SHORT.finditer(text)})
    if short:
        strong.append('short-link ' + ', '.join(short[:3]))
    phone = any(10 <= sum(c.isdigit() for c in m.group(0)) <= 15 and '.' not in m.group(0)
                and any(c in m.group(0) for c in '+(-')
                and _CONTACT.search(text[max(0, m.start() - 40):m.end() + 40]) for m in _PHONE.finditer(text))
    if phone or _MESSENGER.search(text):
        strong.append('contact')
    strong.extend(name for name, pat in SIGNAL_TERMS.items() if pat.search(text))
    return strong, external_hosts(text)


def signals(text: str) -> List[str]:
    """Harmful signals of a text (strong signals plus external link domains)."""
    strong, hosts = analyze(text)
    return strong + (['external-link ' + ', '.join(hosts[:3]) + (' ...' if len(hosts) > 3 else '')] if hosts else [])


class IssueSpam(Detector):
    category = 'issue_spam'
    contributors = ReputationFarming.contributors

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self._model = None

    @property
    def model(self):
        if self._model is None:
            path = ROOT / self.params['model_path']
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')                 # saved with scikit-learn 1.5
                with open(path, 'rb') as f:
                    self._model = pickle.load(f)
            log.info('issue spam model loaded: %s', path)
        return self._model

    def issues(self, repo: Repo) -> List[dict]:
        """Most recently opened issues (first 'opened' event per number)."""
        return self.ch.query("""
            SELECT number, argMin(title, created_at) AS title, argMin(body, created_at) AS body,
                   argMin(login, created_at) AS login, argMin(assoc, created_at) AS assoc, toString(min(created_at)) AS created
            FROM (
                SELECT number, created_at, title, JSONExtractString(raw, 'payload', 'issue', 'body') AS body,
                       if(JSONExtractString(raw, 'payload', 'issue', 'user', 'login') != '',
                          JSONExtractString(raw, 'payload', 'issue', 'user', 'login'), actor_login) AS login,
                       upper(if(author_association != '', toString(author_association),
                                JSONExtractString(raw, 'payload', 'issue', 'author_association'))) AS assoc
                FROM events
                WHERE repo_id = {r:UInt64} AND event_type = 'IssuesEvent' AND action = 'opened' AND number > 0
                  AND created_at <= {now:DateTime}
            )
            GROUP BY number ORDER BY created DESC LIMIT {n:UInt32}""",
                              {'r': repo.id, 'n': int(self.params['max_issues_to_check']), 'now': db_time(self.ctx.now)})

    def detect(self, repo: Repo) -> Result:
        issues = self.issues(repo)
        if not issues:
            return self.no('no issues', {'total_issues': 0})
        need = int(self.params['min_spam_issues'])
        texts = [f"{i['title']} {i['body'] or ''}".strip() for i in issues]
        idx = [k for k, t in enumerate(texts) if len(t) >= 5]
        labels = self.model.predict([texts[k] for k in idx]) if idx else []
        flagged = [k for k, label in zip(idx, labels) if label == 'spam']
        ham_hosts = {h for k, label in zip(idx, labels) if label != 'spam' for h in external_hosts(unicodedata.normalize('NFKC', texts[k]))}
        excluded: Counter = Counter()
        insiders = {repo.owner.lower()} | {d.lower() for d in repo.core_developers}
        cands = []
        hosts = {}
        for k in flagged:
            i, low = issues[k], (issues[k]['login'] or '').lower()
            strong, hosts[k] = analyze(texts[k])
            sig = strong + (['external-link ' + ', '.join(hosts[k][:3]) + (' ...' if len(hosts[k]) > 3 else '')] if hosts[k] else [])
            i['_k'], i['_strong'] = k, bool(strong)
            if not sig:
                excluded['no_signal'] += 1
            elif low.endswith('[bot]') or low in SERVICE_ACCOUNTS:
                excluded['github_app'] += 1
            elif not low or i['assoc'] in MEMBER_ASSOCIATIONS or low in insiders:
                excluded['member_or_contributor'] += 1
            else:
                cands.append((i, sig))
        if len(cands) >= need:                                 # the contributor query is slow; only run it when needed
            members = self.contributors(repo)
            kept = [(i, s) for i, s in cands if (i['login'] or '').lower() not in members]
            excluded['member_or_contributor'] += len(cands) - len(kept)
            cands = kept
        per_user = Counter((i['login'] or '').lower() for i, _ in cands)   # link-only issues must recur
        host_users = defaultdict(set)
        for i, _ in cands:
            for h in hosts[i['_k']]:
                host_users[h].add((i['login'] or '').lower())
        kept = [(i, s) for i, s in cands if i['_strong'] or per_user[(i['login'] or '').lower()] >= 2
                or any(len(host_users[h]) >= 2 and h not in ham_hosts for h in hosts[i['_k']])]
        if len(kept) < len(cands):
            excluded['link_only_once'] = len(cands) - len(kept)
        cands = kept
        by_user = defaultdict(list)
        for i, sig in cands:
            title = i['title'] if len(i['title']) <= 80 else i['title'][:80] + '...'
            by_user[i['login']].append({'number': int(i['number']), 'title': title, 'created_at': i['created'],
                                        'url': f"{repo.html_url}/issues/{i['number']}",
                                        'author_association': i['assoc'] or '', 'signals': sig})
        users = sorted(({'username': u, 'user_url': f'https://github.com/{u}', 'spam_count': len(v), 'spam_issues': v}
                        for u, v in by_user.items()), key=lambda x: -x['spam_count'])
        details = {'total_issues': len(issues), 'classifier_spam': len(flagged), 'excluded': dict(excluded),
                   'spam_count': len(cands), 'spam_ratio': round(len(cands) / len(issues), 4), 'spam_evidence': users}
        head = f'{len(flagged)} of the latest {len(issues)} issues classified as spam'
        if not cands:
            return self.no(head + '; none by unrelated accounts with a harmful signal', details)
        who = ', '.join(f"{u['username']}({u['spam_count']})" for u in users[:5])
        kinds = Counter(s.split(' ')[0] if s.startswith(('external-link', 'short-link')) else s for _, sig in cands for s in sig)
        summary = (f"{len(cands)} spam issues ({head}; by unrelated accounts with harmful signals: " +
                   ', '.join(f'{k} {n}' for k, n in kinds.most_common()) +
                   f") from {len(users)} accounts: {who}" + (' ...' if len(users) > 5 else ''))
        if len(cands) >= need:
            return self.yes(summary, details)
        return self.no(summary + f' (< {need})', details)
