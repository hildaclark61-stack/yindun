"""Integration contracts independent of statistical model accuracy."""
from unittest.mock import patch
from core import Project, scan
from test_core import expect_error
import rules
import chinese_ner


def test():
    p = Project(':memory:')
    try:
        legacy = rules.preset()
        legacy.pop('ner_enabled')
        legacy['schema'] = 1
        assert rules.validate(legacy)['schema'] == 2
        assert rules.validate(legacy)['ner_enabled'] is True
        config = rules.preset('法律')
        p.set_rules(config)
        text = '张三代表河北雄峰科技有限公司签订合同。'
        with patch('chinese_ner.entities', return_value={text: [(0, 2, 'PERSON'), (4, 6, 'GPE'), (6, 14, 'ORG')]}) as detector:
            items = scan(p, [('test', 'cell', text, '')])
            assert detector.called
            assert any(c.kind == '姓名' and c.original == '张三' and not c.approved for c in items)
            assert any(c.kind == '企业' and c.original == '河北雄峰科技有限公司' and not c.approved for c in items)
        config['ner_enabled'] = False
        p.set_rules(config)
        with patch('chinese_ner.entities', side_effect=AssertionError('disabled model must not run')):
            assert not any(c.kind == '姓名' for c in scan(p, [('test', 'cell', text, '')]))
        config['ner_enabled'] = True
        config['enabled'].remove('姓名')
        p.set_rules(config)
        with patch('chinese_ner.entities', return_value={text: [(0, 2, 'PERSON')]}):
            assert not any(c.kind == '姓名' for c in scan(p, [('test', 'cell', text, '')]))
        config['enabled'].append('姓名')
        config['whitelist'] = ['张三']
        p.set_rules(config)
        with patch('chinese_ner.entities', return_value={'  ' + text[2:]: []}):
            assert not any(c.original == '张三' for c in scan(p, [('test', 'cell', text, '')]))
        with patch('chinese_ner.entities', side_effect=ValueError('synthetic missing model')):
            expect_error(lambda: scan(p, [('test', 'cell', text, '')]), 'model load failure must not silently become completed scan')
    finally:
        p.db.close()
    print('PASS: schema migration; model toggle; enabled categories; whitelist; model-only review gate')


if __name__ == '__main__':
    test()
