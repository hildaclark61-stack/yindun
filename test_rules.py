import tempfile
from pathlib import Path
from unittest.mock import patch
from core import Project, scan
import rules
from files import records, export_file
from test_core import expect_error


def approve(project, text, header=''):
    items = scan(project, [('test', 'field', text, header)])
    for item in items:
        item.approved = True
    project.save_review(items, 'test')
    return items


def test():
    with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'defaults.json'):
        folder = Path(directory)
        p, other = Project(folder / 'a.db'), Project(folder / 'b.db')
        try:
            original = '河北雄峰科技有限公司'
            approve(p, original)
            old_token = p.substitute(original)[0]
            assert '@' + p.namespace in old_token
            approve(other, '河北雄丰科技有限公司')
            wrong_token = other.substitute('河北雄丰科技有限公司')[0]
            assert old_token != wrong_token
            expect_error(lambda: other.substitute(old_token, reverse=True), 'wrong non-empty project must block')
            assert p.substitute(old_token, reverse=True)[0] == original
            expect_error(lambda: p.substitute('〔企业00000001〕', reverse=True), 'unscoped legacy text must not be guessed')
            financial = rules.preset()
            financial['company_mode'] = 'code'
            financial['long_head'], financial['long_tail'] = 2, 3
            financial['headers']['账号'] = ['往来码']
            financial['terms'] = [{'kind': '企业', 'text': '示例短称'}]
            financial['whitelist'] = [original]
            p.set_rules(financial)
            assert p.substitute(original)[0] == original
            assert scan(p, [('x', 'y', original, '')]) == []
            approve(p, '示例短称')
            assert p.substitute('示例短称')[0].startswith('〔企业')
            csv_file = folder / 'account.csv'
            csv_file.write_text('往来码,金额\n123456789012,123456789012\n', encoding='utf-8')
            items = scan(p, records(csv_file, p.rules))
            assert any(c.kind == '账号' and c.original == '123456789012' for c in items)
            for item in items:
                item.approved = True
            p.save_review(items, 'headers')
            masked = p.substitute('123456789012', number_kind='账号')[0]
            assert masked.startswith('12…012')
            assert p.substitute('123456789012', number_kind='__keep__')[0] == '123456789012'
            assert p.substitute(masked, reverse=True)[0] == '123456789012'
            export_file(p, csv_file, folder / 'out.csv')
            assert ',123456789012' in (folder / 'out.csv').read_text(encoding='utf-8-sig')
            financial['whitelist'] = []
            financial['number_mode'] = 'code'
            p.set_rules(financial)
            assert p.substitute(original)[0] == old_token  # Existing mapping never silently restyled.
            excluded = scan(p, [('test', 'field', original, '')])
            for item in excluded:
                item.replacement, item.approved = '', True
            p.save_review(excluded, 'exclude-history')
            assert p.substitute(original)[0] == original
            assert p.substitute(old_token, reverse=True)[0] == original
            p.set_exclusions([])
            assert p.substitute(original)[0] == old_token
            assert p.substitute('123456789012', number_kind='账号')[0] == masked
            financial['enabled'].remove('账号')
            p.set_rules(financial)
            assert p.substitute('123456789012', number_kind='账号')[0] == '123456789012'
            assert p.substitute(masked, reverse=True)[0] == '123456789012'
            rules.save(folder / 'exported.json', financial)
            assert rules.load(folder / 'exported.json') == financial
            bad = rules.preset()
            bad['short_head'] = 7
            expect_error(lambda: rules.validate(bad), 'must reject fully exposed number layouts')
            rules.save(rules.DEFAULTS_PATH, rules.preset('法律'))
            other.reload_rules()
            assert '姓名' in other.rules['enabled']
            p.reload_rules()
            assert p.rules['template'] == '财务'  # Client override wins over global default.
            items = approve(other, '张三', '当事人姓名')
            assert any(c.kind == '姓名' for c in items)
            assert '张三' not in other.substitute('张三')[0]
            approve(other, '手机号：13812345678')
            assert '13812345678' not in other.substitute('联系13812345678')[0]
            assert '13812345678' not in other.substitute('手机号：13812345678')[0]
        finally:
            p.db.close()
            other.db.close()
    print('PASS: scoped cross-project restoration; legacy rejection; switches; modes; number settings; headers; terms; whitelist; stable history; rule import/export; legal labels; global/client precedence')


if __name__ == '__main__':
    test()
