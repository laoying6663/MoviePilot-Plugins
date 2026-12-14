"""Ensure the federated UI theme stays scoped and reproducibly built."""
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'frontend.v3/mtcardmanager'
ASSETS = ROOT / 'plugins.v3/mtcardmanager/dist/assets'
BUILT_CSS = ASSETS / 'Workbench-eMOfdwFg.css'

# 与上游 check_federation_css.py 的 GLOBAL_SELECTOR_PATTERN 保持一致。
GLOBAL_SELECTOR_PATTERN = re.compile(
    r"^(?:html\b|body\b|:root\b|\*\s*(?:$|[,>+~.#[:])|"
    r"\.v-|\.mdi-|\.rounded(?:\b|-)|\.elevation-\d+\b)"
)


def _strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def _rules(css, context=()):
    """Yield (at-rule context, selector, body) for every style rule."""
    position = 0
    while position < len(css):
        opening = css.find('{', position)
        if opening < 0:
            return
        header = css[position:opening].strip()
        depth, end = 1, opening + 1
        while end < len(css) and depth:
            if css[end] == '{':
                depth += 1
            elif css[end] == '}':
                depth -= 1
            end += 1
        assert depth == 0, 'unbalanced CSS braces'
        body = css[opening + 1:end - 1]
        if header.startswith(('@media', '@supports')):
            yield from _rules(body, context + (header,))
        elif not header.startswith('@'):
            for selector in header.split(','):
                yield context, selector.strip(), body
        position = end


def _source_rules(name):
    css = _strip_comments((SOURCE / name).read_text(encoding='utf-8'))
    return list(_rules(css))


def _built_rules():
    css = _strip_comments(BUILT_CSS.read_text(encoding='utf-8'))
    return list(_rules(css))


def _flat(body):
    return ' '.join(body.split())


def test_generated_theme_matches_source():
    def read(name):
        return (SOURCE / name).read_text(encoding='utf-8').replace('\r\n', '\n').rstrip()
    expected = read('base.css') + '\n\n' + read('theme.css') + '\n'
    assert BUILT_CSS.read_text(encoding='utf-8') == expected
    assert 'Workbench-eMOfdwFg.css' in (ASSETS / 'remoteEntry.js').read_text(encoding='utf-8')


def test_theme_selectors_are_scoped_to_plugin():
    for name in ('base.css', 'theme.css'):
        css = _strip_comments((SOURCE / name).read_text(encoding='utf-8'))
        assert not re.search(r'@import\b|url\s*\(', css, flags=re.I)
        for _, selector, _ in _source_rules(name):
            assert '.mt-card' in selector, f'{name}: unscoped selector {selector}'


def test_no_global_vuetify_selectors_in_source_or_built_css():
    """Mirror the upstream federation CSS gate, including the built artifact."""
    for name in ('base.css', 'theme.css'):
        for _, selector, _ in _source_rules(name):
            normalized = re.sub(r'\s+', ' ', selector).strip()
            assert not GLOBAL_SELECTOR_PATTERN.match(normalized), (
                f'{name}: global Vuetify selector {normalized}'
            )
    for _, selector, _ in _built_rules():
        normalized = re.sub(r'\s+', ' ', selector).strip()
        assert not GLOBAL_SELECTOR_PATTERN.match(normalized), (
            f'built CSS: global Vuetify selector {normalized}'
        )


def test_teleported_dialog_styles_stay_scoped_and_keep_effect():
    overlay_rules = [
        (selector, _flat(body))
        for _, selector, body in _source_rules('theme.css')
        if '.v-overlay' in selector
    ]
    assert len(overlay_rules) == 3
    for selector, _ in overlay_rules:
        assert not selector.startswith('.v-'), selector
        assert ':has(' in selector
        assert '.mt-card.mt-detail' in selector, selector

    content_rules = [
        rule for rule in overlay_rules
        if '.v-overlay__content' in rule[0] and '.v-overlay__scrim' not in rule[0]
    ]
    assert len(content_rules) == 1
    content_selector, content_body = content_rules[0]
    assert ':where(' in content_selector
    assert 'width: calc(100% - 16px) !important' in content_body
    assert 'max-width: min(760px, calc(100% - 16px)) !important' in content_body
    assert 'margin: 8px auto !important' in content_body

    scrim_rules = [rule for rule in overlay_rules if '.v-overlay__scrim' in rule[0]]
    assert len(scrim_rules) == 2
    light = [rule for rule in scrim_rules if 'v-theme--dark' not in rule[0]]
    dark = [rule for rule in scrim_rules if 'v-theme--dark' in rule[0]]
    assert len(light) == 1 and len(dark) == 1
    assert 'background: rgba(0, 0, 0, .46) !important' in light[0][1]
    assert 'opacity: 1 !important' in light[0][1]
    assert 'background: rgba(0, 0, 0, .62) !important' in dark[0][1]
    # 暗色规则覆盖背景；透明度由同时匹配的通用遮罩规则提供。


def test_indeterminate_loaders_are_visible_and_targeted():
    rules = _source_rules('base.css')

    # 默认隐藏仍然保留，卡片内部 loader 不会因为修复而被点亮。
    hidden = [
        body for _, selector, body in rules
        if selector == '.mt-card .v-progress-linear__indeterminate'
    ]
    assert hidden and 'opacity: 0' in _flat(hidden[0])

    visible = [
        (selector, _flat(body)) for _, selector, body in rules
        if 'v-progress-linear__indeterminate' in selector and 'opacity: 1' in body
    ]
    assert visible, 'no rule makes the page-level indeterminate loader visible'
    for selector, body in visible:
        assert ':has(> .v-progress-linear__indeterminate)' in selector, selector
        assert ':not(.v-progress-linear--rounded)' in selector, selector
        assert ':not(.v-card__loader .v-progress-linear)' in selector, selector
        assert ':not(.v-progress-linear--absolute)' in selector, selector
    assert any('background-color: transparent' in body for _, body in visible)
    assert any('background-color: var(--mt-primary)' in body for _, body in visible)

    # 不允许再有任何“把所有 indeterminate 直接 display:none”的规则。
    for _, selector, body in rules:
        if '.v-progress-linear__indeterminate' not in selector:
            continue
        if selector.endswith('> .short') or selector.endswith('.short'):
            continue
        assert 'display: none' not in _flat(body), selector


def test_reduced_motion_loader_keeps_static_visible_hint():
    reduced = [
        (selector, _flat(body))
        for context, selector, body in _source_rules('base.css')
        if any('prefers-reduced-motion' in item for item in context)
        and 'v-progress-linear__indeterminate' in selector
    ]
    assert reduced

    long_rules = [(selector, body) for selector, body in reduced if '> .long' in selector]
    assert len(long_rules) == 1
    selector, body = long_rules[0]
    assert ':has(> .v-progress-linear__indeterminate)' in selector
    assert ':not(.v-card__loader .v-progress-linear)' in selector
    assert 'display: block !important' in body
    assert 'width: 35% !important' in body
    assert 'height: 100% !important' in body
    assert 'animation: none !important' in body
    assert 'background-color: var(--mt-primary) !important' in body

    short_rules = [(selector, body) for selector, body in reduced if '> .short' in selector]
    assert len(short_rules) == 1
    assert 'display: none !important' in short_rules[0][1]
