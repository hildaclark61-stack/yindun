"""Small, disclosed synthetic evaluation; not a production accuracy benchmark."""
import json
from pathlib import Path
from unittest.mock import patch
from core import Project, scan
import rules
import chinese_ner

CASES = [
    ('签约陈述', '张三代表河北雄峰科技有限公司签订合同。', [('姓名', '张三'), ('企业', '河北雄峰科技有限公司')]),
    ('无全称的公司简称', '李四向华信科技支付货款12345.67元。', [('姓名', '李四'), ('企业', '华信科技')]),
    ('诉讼陈述', '原告王伟委托律师赵敏向上海远航商贸有限公司追讨货款。', [('姓名', '王伟'), ('姓名', '赵敏'), ('企业', '上海远航商贸有限公司')]),
    ('两个公司', '北京示例贸易有限公司向杭州海星科技有限公司采购设备。', [('企业', '北京示例贸易有限公司'), ('企业', '杭州海星科技有限公司')]),
    ('完整地址', '王小明住在北京市海淀区中关村大街1号。', [('姓名', '王小明'), ('地址', '北京市海淀区中关村大街1号')]),
    ('不应脱敏的财务数据', '2026年12月10日，金额为123456.78元，凭证号00012345。', []),
    ('有标签的联系信息', '联系人姓名：刘洋，联系电话：13812345678。', [('姓名', '刘洋'), ('电话', '13812345678')]),
    ('完整公司字段', '河北雄峰科技有限公司', [('企业', '河北雄峰科技有限公司')]),
    ('银行机构名', '开户行：中国工商银行石家庄支行。', [('企业', '中国工商银行石家庄支行')]),
    ('有上下文的简称', '客户简称为华信科技。', [('企业', '华信科技')]),
]


def evaluate(target):
    results = []
    # Make network use a test failure, including during the first real model load.
    with patch('socket.socket.connect', side_effect=AssertionError('Inference must stay offline')):
        for name, text, expected in CASES:
            baseline = Project(':memory:')
            augmented = Project(':memory:')
            try:
                config = rules.preset('法律')
                config['ner_enabled'] = False
                baseline.set_rules(config)
                config['ner_enabled'] = True
                augmented.set_rules(config)
                before = scan(baseline, [('虚构样本', name, text, '')])
                after = scan(augmented, [('虚构样本', name, text, '')])
                detected = {(c.kind, c.original) for c in after}
                expected = set(expected)
                results.append({'case': name, 'text': text, 'expected': sorted(expected),
                                'rules_only': sorted((c.kind, c.original) for c in before),
                                'rules_and_model': sorted(detected),
                                'missed_exact_entities': sorted(expected - detected),
                                'extra_candidates_for_review': sorted(detected - expected),
                                'new_model_findings_pending': all(not c.approved for c in after if (c.kind, c.original) not in {(x.kind, x.original) for x in before})})
            finally:
                baseline.db.close()
                augmented.db.close()
    report = {'dataset': '10条人工编写的虚构样本，完整公开预期和实际结果',
              'model': chinese_ner.description(True), 'offline_inference_check': 'passed',
              'cases': results,
              'limitations': ['非真实客户样本，不代表总体准确率。', '实体必须原文和类型完全一致才算命中。', '地点片段不算完整地址；漏识别和额外候选均保留展示。', '模型产生的新增候选需人工审核，不保证公司简称归属正确。']}
    Path(target).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for row in results:
        print(row['case'], 'missed=', row['missed_exact_entities'], 'extra=', row['extra_candidates_for_review'])
    assert all(r['new_model_findings_pending'] for r in results)
    print('PASS: actual offline model evaluation and review gating; misses disclosed in report')


if __name__ == '__main__':
    import sys
    evaluate(sys.argv[1] if len(sys.argv) > 1 else 'NLP_EVALUATION.json')
