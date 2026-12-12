from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from tkinterdnd2 import TkinterDnD
from app import App
from core import digest
import rules


def check(a,folder):
    g=a.guide
    import usage_notice as notice
    with patch.object(rules,'DEFAULTS_PATH',folder/'test-settings.json'):
        def dismiss():
            win=next(w for w in a.root.winfo_children() if w.winfo_class()=='Toplevel')
            win.tk.call(win.protocol('WM_DELETE_WINDOW'))
        a.root.after_idle(dismiss)
        g.startup()
        assert a.root.winfo_exists() and g.active and not notice.state_path().exists()
        with patch.object(notice,'ensure_acknowledged',return_value=False) as prompt:
            g.professional()
            import tkinter as tk
            def widgets(parent):
                for child in parent.winfo_children():
                    yield child
                    yield from widgets(child)
            def button(title):
                return next(w for w in widgets(g.layer) if isinstance(w,tk.Button) and w['text'].startswith(title))
            paths=(str(folder/'甲 1.csv'),str(folder/'乙.xlsx'))
            with patch('guide.filedialog.askopenfilenames',return_value=()) as pick:
                button('选择文件开始').invoke()
                pick.assert_called_once()
                assert prompt.call_count==1 and not a.project
                pick.return_value=paths
                button('选择文件开始').invoke()
                assert pick.call_count==2 and prompt.call_count==1
                assert not notice.state_path().exists()
                assert button('新建客户')['state']=='disabled'
                g.home()
                g.start('file',paths)
                assert pick.call_count==2 and prompt.call_count==1
                from tkinter import ttk
                next(w for w in widgets(g.layer) if isinstance(w,ttk.Checkbutton)).invoke()
                with patch('app.filedialog.asksaveasfilename',return_value=str(folder/'picked.db')), patch.object(a,'analyze') as analyze:
                    button('新建客户').invoke()
                    analyze.assert_called_once_with(paths)
                    assert notice.acknowledged(notice.notice_text()) and pick.call_count==2
                a.project.db.close()
                a.project=None
                g.notice_pending=True
                notice.state_path().unlink()
                g.home()
            g.start('restore')
            g.start('text')
            g.open()
            g.create()
            assert prompt.call_count==5 and g.active and not a.project
        def later(parent,text):
            dialog=real_dialog(parent,text)
            parent.after_idle(dialog.later_button.invoke)
            return dialog
        real_dialog=notice.NoticeDialog
        with patch.object(notice,'NoticeDialog',side_effect=later):
            g.startup()
        assert g.active and a.root.winfo_exists() and not notice.state_path().exists()
        with patch.object(notice,'ensure_acknowledged',return_value=True):
            g.professional()
            assert not g.active
    g.home()
    a.background=lambda job,done:done(job())
    a.select(folder/'客户.db')
    a.project.set_rules(dict(rules.preset('综合财税'),ner_enabled=False))
    g.sample()
    assert g.reviewing and g.demo and a.paths and a.candidates
    a.root.update_idletasks()
    assert g.table.get_children()
    g.table.selection_set(g.table.get_children())
    a.accept()
    assert all(c.approved for c in a.candidates)
    a.export()
    demo=Path(g.demo.name)
    target=next(demo.glob('脱敏_*.csv'))
    data=target.read_text(encoding='utf-8-sig')
    assert '180000.00' in data and '河北第一' not in data and '6222000000008899' not in data,data
    a.file_job([str(target)],demo,True)
    assert digest(next(demo.glob('还原_*.csv')))==digest(a.paths[0])
    g.end_demo()
    assert not demo.exists() and not a.project.entries() and a.project.path==folder/'客户.db'
    g.text_page()
    raw='收到河北第一科技有限公司支付的货款，金额180000.00元。'
    g.scan_text(raw)
    assert g.reviewing and g.selection()
    g.table.selection_set(g.table.get_children())
    a.accept()
    with patch.object(g,'text_page') as result:
        g.mask_text()
        output=result.call_args.args[0]
    assert '〔' in output
    assert '河北第一' not in output and '180000.00' in output
    assert a.project.substitute(output,reverse=True)[0]==raw
    assert a.project.db.execute("select count(*) from operations where action='mask_text' and status='succeeded'").fetchone()[0]
    g.home()
    source=folder/'流水.csv'
    source.write_text('对方户名,收入\n河北第一科技有限公司,12345.00\n',encoding='utf-8-sig')
    g.start('file',[source])
    assert g.reviewing and a.candidates
    g.professional()
    assert not g.active and a.paths
    g.home()
    g.review()
    g.table.selection_set(g.table.get_children())
    a.accept()
    with patch('app.filedialog.askdirectory',return_value=str(folder)):
        a.export()
    masked=next(folder.glob('脱敏_*.csv'))
    assert '12345.00' in masked.read_text(encoding='utf-8-sig')
    a.file_job([str(masked)],folder,True)
    assert digest(next(folder.glob('还原_*.csv')))==digest(source)
    a.project.db.close()
    a.project=None
    print('PASS guided sample, isolated projects, text, files, amounts, restoration and mode switch')


if __name__=='__main__':
    root=TkinterDnD.Tk()
    root.withdraw()
    try:
        with TemporaryDirectory() as temp,patch('app.messagebox.showerror',side_effect=AssertionError):
            check(App(root),Path(temp))
    finally:
        root.destroy()
