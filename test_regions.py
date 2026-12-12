"""Real-name prefix matching and regressions derived from reviewed screenshots."""
from unittest.mock import patch
from core import Project, scan, company_parts, company_display
from test_core import expect_error
import admin_regions
import rules


def test():
    data, _, _ = admin_regions.dataset()
    assert len(data['rows']) > 3000 and data['snapshot'] == '2023-06-30'
    assert len([r for r in data['rows'] if len(r[0]) == 2]) == 34
    assert company_parts('山东青禾集团超市有限公司')[:2] == ('山东', '青禾集团超市')
    assert company_display('山东青禾集团超市有限公司', 1).startswith('山东QHJTCS有限公司')
    assert '青禾' not in company_display('山东青禾集团超市有限公司', 1)
    assert company_parts('衡水星桥电力建设有限责任公司景县分公司')[0] == '衡水'
    assert company_parts('泰安星桥钢经贸有限公司')[0] == '泰安'
    assert company_parts('河北衡水景县雄峰科技有限公司')[0] == '河北衡水景县'
    assert company_parts('山东衡水雄峰科技有限公司')[0] == '山东'  # Do not concatenate unrelated regions.
    assert company_display('河北省有限公司', 1) == '〔企业00000001〕'
    project = Project(':memory:')
    try:
        config = rules.preset()
        config['ner_enabled'] = False
        project.set_rules(config)
        records = [('demo','A1','天津银行股份有限公司','公司名称'),('demo','A2','银行','单位名称'),
                   ('demo','A3','回滚规则（主报表/底稿审计）：任一户客户确认与判定不符','单位名称')]
        items = scan(project, records)
        assert any(c.original == '天津银行股份有限公司' for c in items)
        assert not any(c.original in ('银行', records[2][2]) for c in items)
        for item in items:
            assert '请检查名称边界' not in item.reason if item.approved else True
        texts = ['通用','国家税务总局','税务局','德州市德城区','德城区']
        config['ner_enabled'] = True
        project.set_rules(config)
        with patch('chinese_ner.entities', return_value={s:[(0,len(s),'ORG')] for s in texts}):
            assert not scan(project, [('demo',str(i),s,'单位名称') for i,s in enumerate(texts)])
        # Keep old mappings usable for restoring prior outputs, but block new leakage.
        original='山东青禾集团超市有限公司'
        unsafe='山东青禾集团超市SDQHJTCSYXGS有限公司〔企业00000001〕'
        project.db.execute('INSERT INTO entries VALUES (?,?,?)',('企业',original,project.scope(unsafe)))
        project.db.commit()
        config['ner_enabled'] = False
        project.set_rules(config)
        items=scan(project,[('demo','A1',original,'公司名称')])
        assert items and not items[0].approved
        expect_error(lambda:project.substitute(original),'unsafe old mapping must block new masking')
        assert project.substitute(project.scope(unsafe),reverse=True)[0] == original
    finally:
        project.db.close()
    print('PASS: offline region coverage/version, hierarchy, supermarket leak, alias stopwords, boilerplate/place/agency filtering, old unsafe mapping block and reversible history')


if __name__ == '__main__':
    test()
