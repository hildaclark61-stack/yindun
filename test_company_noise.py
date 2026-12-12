"""Regression cases for financial terms and screenshot toolbar ORG false positives."""
from unittest.mock import patch
from core import Project, scan
import rules


def test():
    p=Project(':memory:')
    try:
        config=rules.preset()
        p.set_rules(config)
        texts=['xls','微软雅黑','政府补助','河北有限公司','微软（中国）有限公司','支付星桥货款']
        detected={'xls':[(0,3,'ORG')], '微软雅黑':[(0,2,'ORG')], '政府补助':[(0,2,'ORG')]}
        with patch('chinese_ner.entities',return_value=detected):
            items=scan(p,[('demo',str(i),s,'') for i,s in enumerate(texts)])
        assert not {'xls','微软','政府','星桥'} & {c.original for c in items},[c.original for c in items]
        assert any(c.original=='微软（中国）有限公司' for c in items)
        fragment=next(c for c in items if c.original=='河北有限公司')
        assert not fragment.approved and '字号' in fragment.reason
        # A company column alone must not convert a font, extension or arbitrary
        # short word into an enterprise; explicit user terms remain available.
        config['ner_enabled']=False
        p.set_rules(config)
        assert not scan(p,[('demo',str(i),s,'单位名称') for i,s in enumerate(['xls','微软','政府','星桥'])])
        config['terms']=[{'kind':'企业','text':'微软'}]
        p.set_rules(config)
        assert any(c.original=='微软' for c in scan(p,[('demo','A1','微软','')]))
        config['terms']=[]
        p.set_rules(config)
        p.db.execute('INSERT INTO company_library VALUES (?,?)',('星桥','河北星桥科技有限公司'))
        p.db.commit()
        assert any(c.original=='星桥' and c.canonical=='河北星桥科技有限公司' and not c.approved for c in scan(p,[('demo','A1','支付星桥货款','')]))
        # Full names still yield context-backed aliases, never arbitrary ORGs.
        items=scan(p,[('demo','A1','河北雄峰科技有限公司','公司名称'),('demo','A2','支付雄峰货款','')])
        assert any(c.original=='雄峰' and c.canonical=='河北雄峰科技有限公司' for c in items)
        assert not scan(p,[('demo','A1','XLS','单位名称')])
        # Previously confirmed false positives stay reversible; they must be
        # visible for exclusion instead of silently blocking the whole batch.
        old=p.render('政府','企业',900)
        p.db.execute('INSERT INTO entries VALUES (?,?,?)',('企业','政府',old))
        p.db.commit()
        prior=scan(p,[('demo','A1','政府补助','')])
        assert len(prior)==1 and not prior[0].approved and '通用词' in prior[0].reason
        prior[0].approved=True
        prior[0].replacement=''
        p.save_review(prior,'exclude-old')
        assert p.substitute('政府补助')[0]=='政府补助'
        assert p.substitute(old,reverse=True)[0]=='政府'
    finally:
        p.db.close()
    print('PASS: toolbar/financial ORGs and unlinked short names filtered; complete names, explicit terms and linked aliases retained; incomplete-name review gate')


if __name__=='__main__':
    test()
