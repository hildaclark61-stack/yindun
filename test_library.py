import tempfile
from pathlib import Path
from tkinterdnd2 import TkinterDnD
from openpyxl import Workbook
from core import Project, scan, TAG
from company_library import prepare, import_pairs, read_tables, LibraryDialog, clear_library
import rules


def test():
    with tempfile.TemporaryDirectory() as directory:
        folder=Path(directory)
        project=Project(folder/'client.db')
        config=rules.preset(); config['ner_enabled']=False; project.set_rules(config)
        try:
            first,second='河北示例甲科技有限公司','河北示例乙科技有限公司'
            rows=[['公司全称','简称'],[first,'示甲'],[second,'示乙'],[first,'示甲']]
            pairs,bad=prepare(rows,0,1)
            assert not bad and len(pairs)==4
            assert import_pairs(project,pairs,'demo.csv')==4
            assert import_pairs(project,pairs,'demo.csv')==0
            assert not project.entries()  # A directory import does not assign restore IDs.
            nested=scan(project,[('demo','N1','北京示甲科技有限公司','公司名称')])
            assert not any(c.original=='示甲' for c in nested)
            items=scan(project,[('demo','A1','支付示甲货款','摘要')])
            assert len(items)==1 and items[0].canonical==first and not items[0].approved
            items[0].approved=True; project.save_review(items,'test')
            alias_id=TAG.search(items[0].replacement)['id']
            full=next(new for kind,old,new in project.entries() if old==first)
            assert TAG.search(full)['id']==alias_id
            assert project.substitute(items[0].replacement,reverse=True)[0]=='示甲'
            import_pairs(project,[('示甲',second)],'ambiguous.csv')
            ambiguous=scan(project,[('demo','B1','支付示甲货款','摘要')])
            assert not ambiguous[0].approved and not ambiguous[0].canonical
            assert not prepare([['银行','银行']],0,1,False)[0]
            other=Project(folder/'other.db')
            assert not list(other.db.execute('SELECT * FROM company_library'))
            legal=rules.preset('法律');legal['ner_enabled']=False;other.set_rules(legal)
            import_pairs(other,[(first,first),('示甲',first)],'demo.csv')
            aliases=scan(other,[('demo','A1','示甲','公司名称')])
            for item in aliases:item.approved=True
            other.save_review(aliases,'legal-test')
            assert other.substitute(aliases[0].replacement,reverse=True)[0]=='示甲'
            assert other.substitute(other.substitute(first)[0],reverse=True)[0]==first
            other.db.close()
            text=folder/'names.txt'; text.write_text(first+'\n'+second,encoding='utf-8')
            assert len(read_tables(text)['文本'])==2
            book=Workbook(); book.active.append(rows[0]); book.active.append(rows[1]); book.save(folder/'names.xlsx');book.close()
            assert list(read_tables(folder/'names.xlsx').values())[0][1][0]==first
            root=TkinterDnD.Tk();root.withdraw()
            dialog=LibraryDialog(root,project,folder/'names.xlsx',lambda message:None)
            assert dialog.pairs and not dialog.invalid
            assert len(dialog.table.get_children())==2
            dialog.window.destroy();root.destroy()
            assert project.db.execute("SELECT count(*) FROM operations WHERE action='library_import'").fetchone()[0]==3
            assert clear_library(project)>0
            assert not list(project.db.execute('SELECT * FROM company_library'))
            assert project.substitute(items[0].replacement,reverse=True)[0]=='示甲'
        finally:
            project.db.close()
    print('PASS: dictionary import/preview, dedup, optional aliases, ambiguity review, stable owner ID, project isolation, local audit, TXT/XLSX input')


if __name__=='__main__':
    test()
