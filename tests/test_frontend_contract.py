"""Static UI contract and theme checks: no browser or model download required."""
from html.parser import HTMLParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
        self.scripts=[]
        self.buttons=[]
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if 'id' in attrs:self.ids.append(attrs['id'])
        if tag=='script' and attrs.get('src'):self.scripts.append(attrs['src'])
        if tag=='button':self.buttons.append(attrs)


def test_ui_contract_unique_ids_and_local_assets():
    parser=Document()
    html=(ROOT/'web/index.html').read_text(encoding='utf8')
    parser.feed(html)
    assert len(parser.ids)==len(set(parser.ids))
    for ident in ('theme-toggle','theme-label','focus-results','focus-label','open-latest-result','export-svg','results-panel','run-prediction','result-summary','gene-search','download-source'):
        assert ident in parser.ids
    assert '<html lang="zh-CN" data-theme="dark">' in html
    assert '<span id="theme-label">深色</span>' in html
    assert parser.scripts[0]=='/theme-init.js'
    assert all(src.startswith('/') and not src.startswith('//') for src in parser.scripts)
    for src in parser.scripts:assert (ROOT/'web'/src.lstrip('/')).is_file()
    for button in parser.buttons:
        if button.get('id') in ('theme-toggle','focus-results','open-latest-result','export-svg'):
            assert button.get('type')=='button'


def test_semantic_chart_tokens_match_both_themes():
    css=(ROOT/'web/styles.css').read_text(encoding='utf8')
    script=(ROOT/'web/app.js').read_text(encoding='utf8')
    used=set(re.findall(r'var\((--chart-[\w-]+)',script))
    for variable in used:
        assert css.count(variable+':')>=2, f'{variable} must be defined in light and dark themes'
    assert '[hidden]' in css and 'display: none !important' in css
    assert 'prefers-reduced-motion' in css


def test_public_source_has_attribution_and_no_placeholder_repository():
    for name in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md','CONTRIBUTING.md','SECURITY.md'):
        assert (ROOT/name).is_file()
    readme=(ROOT/'README.md').read_text(encoding='utf8')
    assert 'Apache' in readme and 'docs/images/workspace-light.png' in readme
    assert 'github.com/your-' not in readme.lower()
