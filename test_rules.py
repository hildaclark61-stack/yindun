import tempfile
from pathlib import Path
from unittest.mock import patch
from core import Project, scan, short_display
import rules
from files import records, export_file
from test_core import expect_error


def approve(project, text, header=''):
    items = scan(project, [('test', 'field', text, header)])
    for item in items:
        item.approved = True
    project.save_review(items, 'test')
    return items


def test_finance(folder):
    from openpyxl import Workbook, load_workbook
    from openpyxl.comments import Comment
    from reports import readable_report, write_report
    from validation import privacy_check
    p = Project(folder / 'finance.db')
    try:
        for job, scenes in rules.OCCUPATIONS.items():
            for scene in scenes:
                assert rules.occupation(scene) == job
                for level in rules.STRENGTHS:
                    config = rules.switch(rules.preset(), scene, level)
                    assert rules.strength(config) == level
                    assert rules.validate(config) == config
        old = rules.preset()
        old['headers'] = {key: [] for key in rules.KINDS[:9]}
        assert rules.validate(old) == rules.preset()
        for scene in rules.SCENES:
            rules.validate(rules.preset(scene))
        p.set_rules(dict(rules.preset('综合财税'), ner_enabled=False))
        assert any(i.kind == '企业' for i in scan(p, [('file','A3','河北示例科技有限公司','工资')]))
        source = folder / '交易.xlsx'
        book = Workbook()
        book.properties.creator = '示例作者'
        sheet = book.active
        sheet.append(['交易流水号','邮箱','家庭地址','员工编号','公积金账号','固定电话','合同编号','金额','凭证号'])
        sheet.append(['A-00017','test@example.com','河北省衡水市示例路12号',12345,'00123456','0318-1234567','CN-558',12345,12345])
        sheet['H3'] = '=H2+1'
        sheet.row_dimensions[2].hidden = True
        sheet.column_dimensions['C'].hidden = True
        hidden = book.create_sheet('备份')
        hidden.sheet_state = 'veryHidden'
        hidden['A1'] = 'hidden@example.org'
        hidden['A1'].comment = Comment('测试', '测试作者')
        hidden.oddHeader.center.text = '测试'
        book.save(source)
        flow = scan(p,[('file','A2','13812345678','交易流水号')])
        assert [c.kind for c in flow] == ['流水号']
        rows = list(records(source,p.rules))
        assert rules.suggest_scene('银行流水.xlsx', []) == '银行流水'
        assert rules.suggest_scene(source, rows) == '综合财税'
        items = scan(p,rows)
        assert {i.kind for i in items} == {'流水号','邮箱','地址','员工编号','社保号','电话','合同号'}, items
        for item in items:
            item.approved = True
        p.save_review(items, 'finance')
        target = folder / 'out.xlsx'
        details = {}
        export_file(p,source,target,details=details)
        out = load_workbook(target)
        assert all('〔' in c.value for c in out.active[2][:7])
        assert [c.value for c in out.active[2][7:]] == [12345,12345]
        assert out.active['H3'].value == '=H2+1'
        assert p.substitute(out['备份']['A1'].value,reverse=True)[0] == 'hidden@example.org'
        out.close()
        payroll = folder / 'payroll.csv'
        payroll.write_text('员工编号,实发工资,凭证号,其他数值\n12345,12345,12345,12345\n', encoding='utf-8-sig')
        payroll_out = folder / 'payroll-out.csv'
        export_file(p, payroll, payroll_out)
        values = payroll_out.read_text(encoding='utf-8-sig').splitlines()[1].split(',')
        assert '〔员工编号' in values[0] and values[1:] == ['12345'] * 3
        assert details['validation']['business_checked']['金额'] == 1
        assert details['validation']['formulas_checked'] == 1
        from validation import verify_export
        config = rules.switch(p.rules, '自定义', '加强脱敏')
        labels = ['借方金额', '实发工资', '合同金额', '价税合计', '余额', '数量', '税率', '会计期间']
        config['headers']['账号'] = labels
        p.set_rules(config)
        protected = folder / 'protected.csv'
        protected.write_text('员工编号,' + ','.join(labels) + '\n' + ','.join(['12345'] * 9) + '\n', encoding='utf-8-sig')
        checked = folder / 'checked.csv'
        check = {}
        export_file(p, protected, checked, details=check)
        assert check['validation']['business_checked'] == {'金额':5, '数量':1, '比例及税率':1, '日期及期间':1}
        content = checked.read_text(encoding='utf-8-sig')
        assert content.splitlines()[1].split(',') == [values[0]] + ['12345'] * 8
        checked.write_text(content.replace(',12345,', ',99999,', 1), encoding='utf-8-sig')
        try:
            verify_export(p, protected, checked)
        except ValueError as error:
            assert '行2列2' in str(error), error
        else:
            raise AssertionError('金额被修改后未拦截')
        p.set_rules(dict(rules.preset('综合财税'), ner_enabled=False))
        report = details['privacy']
        assert report['counts'].get('邮箱',0) == 0
        assert report['workbook']['attributes'] and all(report['workbook']['structure'].values())
        assert '文件属性' in readable_report(write_report(p,[details],items,'mask'))
        missed = privacy_check(p,source,folder/'河北第一有限公司.xlsx')
        assert missed['counts']['邮箱'] >= 2 and missed['counts']['企业']
        assert 'hidden@example.org' not in str(missed)
    finally:
        p.db.close()


def test():
    with tempfile.TemporaryDirectory() as directory, patch.object(rules, 'DEFAULTS_PATH', Path(directory) / 'defaults.json'):
        folder = Path(directory)
        test_finance(folder)
        p, other = Project(folder / 'a.db'), Project(folder / 'b.db')
        try:
            legacy = rules.preset()
            legacy.pop('person_mode')
            assert rules.validate(legacy)['person_mode'] == 'code'
            config = dict(rules.preset(), company_mode='review', person_mode='partial', ner_enabled=False)
            config['enabled'].append('姓名')
            with tempfile.TemporaryDirectory() as tmp:
                q = Project(Path(tmp) / 'review.db')
                try:
                    q.set_rules(config)
                    for raw, expected in [('河北第一科技有限公司', 'HB第一KJ有限公司'), ('第一科技有限公司', '第一KJ有限公司'),
                                          ('第一科技（河北）有限公司', '第一KJ（HB）有限公司'), ('第一(河北)科技有限公司', '第一(HB)KJ有限公司'),
                                          ('第一科技河北有限公司', '第一KJHB有限公司'), ('衡水雄峰钢结构有限公司', 'HS雄峰GJG有限公司')]:
                        assert not scan(q, [('demo', 'A1', raw, '公司名称')])[0].approved
                        approve(q, raw)
                        token = q.substitute(raw)[0]
                        assert token.startswith(expected + '〔'), token
                        assert q.substitute(token, reverse=True)[0] == raw
                        assert approve(q, raw)[0].replacement == token
                    for raw, expected in [('张伟', '张W#001'), ('张威', '张W#002'), ('欧阳建华', '欧阳J华#003')]:
                        approve(q, raw, '姓名')
                        token = q.substitute(raw)[0]
                        assert short_display(token) == expected
                        assert q.substitute(token, reverse=True)[0] == raw
                        expect_error(lambda: p.substitute(token, reverse=True), 'cross-project restore')
                    for mode, expected in [('review', 'Z建国'), ('initials', '张JG'), ('code', '姓名')]:
                        q.set_rules(dict(config, person_mode=mode))
                        assert short_display(q.render('张建国', '姓名', 1000)) == expected + '#1000'
                    for i, raw in enumerate(('1234567890123456', '1234000090123456'), 1):
                        approve(q, raw, '账号')
                        token = q.substitute(raw, number_kind='账号')[0]
                        assert short_display(token) == f'1234…3456#{i:03d}'
                        assert q.substitute(token, reverse=True)[0] == raw
                finally:
                    q.db.close()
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
