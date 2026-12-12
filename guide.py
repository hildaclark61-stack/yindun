"""Guided desktop screens. The professional workspace owns file processing and review edits."""
import tempfile
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from tkinterdnd2 import DND_FILES
import audit
import rules
import help_ui
import usage_notice
from core import Project, scan
from restoration import restore_text, text_hash

BG, WHITE, INK, BLUE, MUTED = '#f3f7fc', '#ffffff', '#12294a', '#195ddd', '#536987'


def frame(parent, bg=WHITE, **options):
    return tk.Frame(parent, bg=bg, **options)


def label(parent, text, size=15, color=INK, bold=False, **options):
    return tk.Label(parent, text=text, bg=parent['bg'], fg=color, anchor='w', justify='left',
                    font=('Microsoft YaHei UI', -size, 'bold' if bold else 'normal'), **options)


def mark(canvas, x, y):
    canvas.create_rectangle(x,y,x+36,y+36,fill=BLUE,outline='')
    canvas.create_arc(x+6,y+6,x+31,y+30,start=-90,extent=180,fill=WHITE,outline='')
    canvas.create_rectangle(x+8,y+6,x+19,y+30,fill=WHITE,outline='')
    canvas.create_rectangle(x+5,y+14,x+20,y+21,fill=BLUE,outline='')
    canvas.create_line(x+5,y+18,x+17,y+18,fill='#85dfff',width=3)


def illustration(canvas):
    canvas.create_oval(55,0,275,220,fill='#f5faff',outline='')
    canvas.create_polygon(118,30,259,51,233,202,90,181,fill='#77a6fc')
    canvas.create_polygon(66,40,190,20,218,177,93,197,fill=WHITE,outline='#cddfff')
    for x,y,w in [(93,65,55),(97,86,89),(108,150,61)]:
        canvas.create_line(x,y,x+w,y-w*.16,fill='#dce9fb',width=8,capstyle='round')
    canvas.create_line(53,113,150,113,fill='#173971',width=35,capstyle='round')
    for x in range(55,155,19):
        canvas.create_oval(x,109,x+8,117,fill=WHITE,outline='')
    canvas.create_polygon(230,95,271,113,265,155,251,176,230,191,207,175,194,154,188,113,
                          fill=BLUE,outline=WHITE,width=4)
    canvas.create_line(211,139,226,154,251,124,fill=WHITE,width=7,capstyle='round',joinstyle='round')


class Guide:
    active = reviewing = False
    demo = None
    draft = None
    text_items = None

    def __init__(self, app):
        self.app, self.root = app, app.root
        self.layer = frame(self.root, BG)
        self.notice_pending = True

    def startup(self):
        self.home()
        self.confirm_notice()

    def confirm_notice(self):
        if self.notice_pending:
            self.notice_pending = not usage_notice.ensure_acknowledged(self.root)
            if not self.notice_pending:
                self.home()
        return not self.notice_pending

    def reset(self):
        self.reviewing = False
        self.draft = self.text_items = None

    def button(self, parent, title, action, primary=False, side='left'):
        b = tk.Button(parent, text=title, command=lambda:self.app.run(action), relief='flat',
                      cursor='hand2', bg=BLUE if primary else WHITE, fg=WHITE if primary else BLUE,
                      activebackground='#cadaff', activeforeground=INK, bd=0, padx=14, pady=8,
                      font=('Microsoft YaHei UI',-15,'bold' if primary else 'normal'))
        b.pack(side=side,padx=4)
        return b

    def page(self, title='', inline_notice=False):
        self.active, self.reviewing = True, False
        self.root.configure(menu='')
        for w in self.layer.winfo_children():
            w.destroy()
        self.app.workbench.pack_forget()
        self.layer.pack(fill='both',expand=True)
        self.layer.lift()
        self.layer.focus_set()
        head = frame(self.layer,padx=22,pady=12)
        head.pack(fill='x')
        logo = tk.Canvas(head,width=36,height=36,bg=WHITE,highlightthickness=0)
        logo.pack(side='left')
        mark(logo,0,0)
        label(head,' 大白不白',22,bold=True).pack(side='left')
        if self.demo:
            self.button(head,'结束体验',self.end_demo,side='right')
            label(head,'虚构样本 · 临时客户库',14,BLUE).pack(side='right')
        else:
            if title:
                self.button(head,'返回首页',self.home,side='right')
            self.button(head,'专业模式',self.professional,side='right')
            self.button(head,'使用帮助',lambda:help_ui.document(self.root,'快速入门','QUICKSTART.txt'),side='right')
            if self.notice_pending and not inline_notice:
                self.button(head,'阅读使用须知',self.confirm_notice,side='right')
            if self.app.project:
                name = self.app.project.path.stem
                label(head,'    当前客户  '+name[:21],14,MUTED).pack(side='left')
        label(self.layer,'本机处理   ·   还原记录未加密，请妥善保管，勿交给 AI',13,MUTED).pack(side='bottom',pady=8)
        body = frame(self.layer,BG)
        body.pack(fill='both',expand=True,padx=36,pady=(16,0))
        if title:
            label(body,title,23,bold=True).pack(anchor='w',pady=(0,10))
        return body

    def professional(self):
        if not self.confirm_notice():
            return
        if self.text_items is not None and not messagebox.askyesno('退出文字审核','切换后会清空本次文字审核。继续吗？'):
            return
        if self.text_items is not None:
            self.reset()
            self.app.clear_batch()
        self.reset()
        self.active = False
        self.layer.pack_forget()
        self.app.workbench.pack(fill='both',expand=True)
        self.root.configure(menu=self.app.menubar)
        self.app.refresh()
        self.app.tree.focus_set()

    def wait(self):
        self.cover = frame(self.layer,BG)
        self.cover.place(relwidth=1,relheight=1)
        label(self.cover,'',18,BLUE,True,textvariable=self.app.status).place(relx=.5,rely=.45,anchor='center')
        label(self.cover,'正在本机处理，请稍候…',15,MUTED).place(relx=.5,rely=.54,anchor='center')

    def stop_wait(self):
        self.cover.destroy()

    def drop(self, widget):
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind('<<Drop>>',lambda e:self.app.run(lambda:self.start('file',self.root.tk.splitlist(e.data))) or 'copy')

    def home(self):
        a = self.app
        body = self.page()
        actions = frame(body,BG)
        actions.pack(fill='x',side='bottom',pady=6)
        self.button(actions,'新建客户',self.create)
        self.button(actions,'打开客户',self.open)
        if a.project:
            self.button(actions,'历史记录',a.history)
            self.button(actions,'高级设置',a.settings)
            if a.paths or self.text_items is not None:
                self.button(actions,'继续审核 →',self.review,True,'right')
        hero = frame(body,'#e3efff')
        hero.pack(fill='both',expand=True)
        art = tk.Canvas(hero,bg=hero['bg'],width=315,height=218,highlightthickness=0)
        illustration(art)
        def fit(e):
            if e.width>850 and e.height>=212:
                art.place(relx=.96,rely=.5,anchor='e')
            else:
                art.place_forget()
        hero.bind('<Configure>',fit)
        copy = frame(hero,hero['bg'])
        copy.place(x=30,rely=.5,anchor='w')
        label(copy,'AI 资料脱敏与还原助手',15,BLUE,True).pack(anchor='w')
        slogan = frame(copy,hero['bg'])
        slogan.pack(anchor='w',pady=6)
        label(slogan,'让事实大白，',32,INK,True).pack(side='left')
        label(slogan,'让隐私留白。',32,BLUE,True).pack(side='left')
        label(copy,'把文件拖到这里，先隐藏敏感信息，再交给 AI 分析。',16,MUTED).pack(anchor='w')
        bar = frame(copy,hero['bg'])
        bar.pack(anchor='w',pady=(14,0))
        self.button(bar,'选择文件开始  →',lambda:self.start('file'),True)
        self.button(bar,'体验一次脱敏',self.sample)
        self.drop(hero)
        self.drop(art)
        self.drop(copy)
        label(body,'你想处理什么？',19,bold=True).pack(anchor='w',pady=(12,8))
        cards = frame(body,BG)
        cards.pack(fill='x')
        for i,(title,sub,route,color) in enumerate([
            ('文件脱敏','隐藏客户名称、账号等信息','file',BLUE),
            ('文件还原','找回文件里的真实名称和号码','restore','#087c73'),
            ('文字处理','粘贴文字，脱敏或还原 AI 回复','text','#6944bf')]):
            cards.columnconfigure(i,weight=1,uniform='cards')
            card = frame(cards,padx=19,pady=15,highlightthickness=1,highlightbackground='#dce6f4')
            card.grid(row=0,column=i,sticky='nsew',padx=(0 if not i else 6,0 if i==2 else 6))
            label(card,'0'+str(i+1)+'   /   '+title+'   ↗',18,color,True).pack(anchor='w')
            label(card,sub,14,MUTED).pack(anchor='w',pady=(6,0))
            for w in [card,*card.winfo_children()]:
                w.configure(cursor='hand2')
                w.bind('<Button-1>',lambda e,r=route:self.app.run(lambda:self.start(r)))
            if not i:
                self.drop(card)

    def discard(self):
        return not (self.app.batch_paths or self.text_items is not None) or messagebox.askyesno(
            '开始新任务','将离开上一次审核，未导出的选择不会保留。已生成的文件不受影响。继续吗？')

    def create(self):
        if not self.confirm_notice() or not self.discard():
            return
        old = self.app.project
        self.app.create()
        if old is not self.app.project:
            if not rules.DEFAULTS_PATH.exists():
                self.app.project.set_rules(rules.preset('综合财税'))
                self.app.sync_profile()
            self.home()

    def open(self):
        if self.confirm_notice() and self.discard():
            old = self.app.project
            self.app.open()
            if old is not self.app.project:
                self.home()

    def start(self, route, paths=None):
        a = self.app
        if route=='file':
            if paths is None:
                paths = a.pick_files()
            if not paths:
                return
        if (route!='file' or a.project) and not self.confirm_notice():
            return
        if not a.project:
            if route=='restore':
                messagebox.showinfo('找到对应客户','请打开脱敏时保存的客户记录文件（.db）。新建客户无法还原旧文件。')
                self.open()
            else:
                pending = self.notice_pending
                text = usage_notice.notice_text() if pending else ''
                title = f'已选择 {len(paths)} 个文件，请选择客户' if paths else '先选一个客户，方便日后还原'
                body = self.page(title, inline_notice=pending)
                card = frame(body,padx=32,pady=28)
                card.pack(fill='x')
                if paths:
                    first = Path(paths[0]).name
                    label(card,first[:55]+('…' if len(first)>55 else '')+(' 等' if len(paths)>1 else '')+'  ·  尚未读取内容',15,BLUE).pack(anchor='w',pady=(0,10))
                label(card,'第一次使用？点“新建客户”，用客户简称保存还原记录。',18,INK,True).pack(anchor='w')
                label(card,'每个客户一个 .db 文件。以后处理同一客户的资料，请打开原来的记录。',15,MUTED).pack(anchor='w',pady=12)
                bar = frame(card)
                bar.pack(anchor='w',pady=12)
                def choose(action):
                    if self.notice_pending:
                        if not read.get():
                            return
                        usage_notice.save_acknowledgement(text)
                        self.notice_pending = False
                    action()
                    if a.project:
                        self.start(route,paths)
                if pending:
                    read = tk.BooleanVar(master=card,value=False)
                    row = frame(card)
                    row.pack(before=bar,anchor='w')
                    def update():
                        for b in bar.winfo_children():
                            b.configure(state='normal' if read.get() else 'disabled')
                    ttk.Checkbutton(row,text='我已阅读使用须知，了解仍需人工复核',variable=read,command=update).pack(side='left')
                    self.button(row,'查看使用须知与免责声明',lambda:help_ui.show_text(self.root,'使用须知与免责声明',text))
                self.button(bar,'新建客户',lambda:choose(self.create),True)
                self.button(bar,'打开已有客户',lambda:choose(self.open))
                if pending:
                    update()
                return
            if not a.project:
                return
        if route=='restore':
            a.restore()
        elif route=='text':
            self.text_page()
        elif self.discard():
            a.analyze(paths)

    def sample(self):
        if not self.discard():
            return
        self.previous = self.app.project.path if self.app.project else None
        self.demo = tempfile.TemporaryDirectory(prefix='DabaiDemo-')
        folder = Path(self.demo.name)
        sample = folder/'示例银行流水.csv'
        sample.write_text('对方户名,对方账号,金额,交易日期\n河北第一科技有限公司,6222000000008899,180000.00,2026-05-01\n',encoding='utf-8-sig')
        self.app.select(folder/'体验.db')
        self.app.project.set_rules(rules.switch(rules.preset(),'银行流水','核对优先'))
        self.page('示例银行流水 · 只处理虚构数据')
        self.app.analyze([str(sample)])

    def demo_folder(self):
        return self.demo.name if self.demo else None

    def cleanup(self):
        if self.demo:
            self.demo.cleanup()
            self.demo = None

    def end_demo(self):
        self.reset()
        self.app.project.db.close()
        self.app.project = None
        self.app.project_label.set('未打开项目')
        for selector in self.app.selectors.values():
            selector.set('')
            selector.configure(state='disabled')
        self.app.clear_batch()
        self.app.file_checks = {}
        self.cleanup()
        if self.previous:
            self.app.select(self.previous)
        self.home()

    def review(self):
        a = self.app
        text = self.text_items is not None
        body = self.page('确认要隐藏的信息')
        top = frame(body,BG)
        top.pack(fill='x',pady=(0,8))
        self.counter = label(top,'',15,BLUE,True)
        self.counter.pack(side='left')
        self.all_rows = tk.BooleanVar(value=all(i.approved for i in a.candidates))
        tk.Checkbutton(top,text='显示全部',variable=self.all_rows,command=self.fill,bg=BG).pack(side='left',padx=10)
        if not text and not self.demo:
            self.button(top,'文件清单',self.files,side='right')
        if any(Path(f).suffix.lower() in ('.pdf','.jpg','.jpeg','.png') for f in a.paths):
            self.button(top,'逐页检查遮盖区域',a.review_visual,side='right')
        if a.scan_failures:
            label(body,f'{len(a.scan_failures)} 个文件无法识别，不会导出。请查看文件清单。',15,'#ac4900').pack(anchor='w')
        bottom = frame(body,BG)
        bottom.pack(side='bottom',fill='x',pady=8)
        self.button(bottom,'确认隐藏',a.accept,True)
        self.button(bottom,'保留原文',a.exclude)
        self.button(bottom,'修改',a.edit)
        self.button(bottom,'补充遗漏',a.add)
        self.next = self.button(bottom,'生成脱敏文字' if text else '生成脱敏文件 →',
                                self.mask_text if text else a.export,True,'right')
        self.preview = tk.Text(body,height=4,wrap='word',font=('Microsoft YaHei UI',-14),
                               bg='#e7f0ff',fg=INK,padx=12,pady=7,relief='flat')
        self.preview.pack(side='bottom',fill='x',pady=(8,0))
        panel = frame(body)
        panel.pack(fill='both',expand=True)
        self.table = ttk.Treeview(panel,show='headings',columns=('状态','类型','原文','处理后（简写）','出现次数'),height=4)
        for key,width in zip(self.table['columns'],(76,66,280,280,80)):
            self.table.heading(key,text=key,anchor='w')
            self.table.column(key,width=width,minwidth=52,anchor='w',stretch=width>100)
        bar=ttk.Scrollbar(panel,command=self.table.yview)
        bar.pack(side='right',fill='y')
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(fill='both',expand=True)
        self.table.bind('<<TreeviewSelect>>',lambda event:self.context() if self.reviewing else None)
        self.table.bind('<Control-a>',lambda event:self.table.selection_set(self.table.get_children()))
        self.reviewing = True
        self.fill()

    def files(self):
        a = self.app
        win = tk.Toplevel(self.root)
        win.title('本批文件 · 移除不会删除原件')
        win.transient(self.root)
        win.grab_set()
        box = tk.Listbox(win,width=80,height=14,selectmode='extended',exportselection=False)
        box.pack(fill='both',expand=True,padx=16,pady=16)
        errors = {f['source']:f['error'] for f in a.scan_failures}
        for path in a.batch_paths:
            box.insert('end',errors.get(path,'已识别')+'  ·  '+path)
        def remove():
            if box.curselection() and messagebox.askyesno('重新识别','移除所选文件后，剩余文件将重新审核。继续吗？',parent=win):
                a.file_tree.selection_set([str(i) for i in box.curselection()])
                win.destroy()
                self.home()
                a.remove_files()
        self.button(win,'移除选中文件',remove)
        self.button(win,'返回',win.destroy,side='right')

    def selection(self):
        return [self.app.candidates[int(i)] for i in self.table.selection()]

    def fill(self):
        from core import short_display
        items = self.app.candidates
        pending = sum(not c.approved for c in items)
        self.counter.configure(text=f'{pending} 项待确认  /  共 {len(items)} 项    ·    '+self.app.project.rules['template'])
        selected = self.table.selection()
        anchor = int(selected[0]) if selected else 0
        self.table.delete(*self.table.get_children())
        if not pending:
            self.all_rows.set(True)
        for i,c in enumerate(items):
            if self.all_rows.get() or not c.approved:
                status = '待确认' if not c.approved else '隐藏' if c.replacement else '保留'
                self.table.insert('','end',iid=str(i),values=(status,c.kind,c.original,short_display(c.replacement) or '保留原文',len(c.evidence)))
        ids = self.table.get_children()
        if ids:
            target = next((i for i in ids if int(i)>=anchor),ids[-1])
            self.table.selection_set(target)
            self.table.see(target)
        self.next.configure(state='disabled' if pending or not (self.app.paths or self.text_items is not None) else 'normal')
        self.context()

    def context(self):
        selected = self.selection()
        text = '未识别到敏感项，请检查原件。可以补充遗漏，或切换专业模式检查规则。'
        if selected:
            item = selected[0]
            source,loc,ctx = item.evidence[0] if item.evidence else ('手动添加','','')
            text = (f'已选 {len(selected)} 项    {Path(source).name}  {loc}    {item.reason}\n'
                    f'原文片段   {ctx}\n处理后   {item.replacement or "保留原文"}')
        self.preview.configure(state='normal')
        self.preview.delete('1.0','end')
        self.preview.insert('1.0',text)
        self.preview.configure(state='disabled')

    def result(self, messages, results, reverse):
        outputs = [row for row in results if row.get('status') in ('succeeded','unverified','with_differences')]
        body = self.page(('文件还原' if reverse else '文件脱敏')+f'  /  已生成 {len(outputs)} 个文件，未生成 {len(results)-len(outputs)} 个')
        label(body,'请逐项查看比对结果。代号恢复不代表 AI 没有改动业务内容。' if reverse else
              '请先复核生成的副本。不要把原件、报告或客户记录库上传给 AI。',16,BLUE).pack(anchor='w')
        bar = frame(body,BG)
        bar.pack(side='bottom',fill='x',pady=12)
        if self.demo:
            if outputs and not reverse:
                path = str(self.app.output_folder/outputs[0]['output'])
                self.button(bar,'体验还原并核对原件 →',lambda:self.app.file_job([path],self.demo.name,True),True)
        else:
            self.button(bar,'打开输出文件夹',self.app.open_output_folder,True)
            if not reverse and outputs:
                self.button(bar,'还原文件',self.app.restore)
        self.button(bar,'查看本次报告',self.app.open_report)
        box = tk.Text(body,wrap='word',relief='flat',font=('Microsoft YaHei UI',-15),padx=18,pady=16,fg=INK)
        box.pack(fill='both',expand=True,pady=14)
        if self.demo and outputs:
            box.insert('end','示例内容\n'+(self.app.output_folder/outputs[0]['output']).read_text(encoding='utf-8-sig')+'\n')
        errors = [f"文件{r['input_index']}未识别：{r['error']}" for r in results if r['status']=='not_checked']
        box.insert('end','\n\n'.join(errors+messages))
        box.configure(state='disabled')

    def text_page(self, value='', note='请粘贴原文或带完整代号的 AI 回复。复制前请核对内容。'):
        body = self.page('文字脱敏与还原')
        label(body,note,15,BLUE).pack(anchor='w')
        bar = frame(body,BG)
        bar.pack(side='bottom',fill='x',pady=10)
        box = tk.Text(body,wrap='word',font=('Microsoft YaHei UI',-16),padx=16,pady=15,relief='flat')
        box.pack(fill='both',expand=True,pady=10)
        box.insert('1.0',value)
        box.focus_set()
        def content():
            raw = box.get('1.0','end-1c')
            if not raw.strip():
                raise ValueError('请先粘贴文字。')
            return raw
        def restore():
            output,count,_ = restore_text(self.app.project,content())
            self.text_page(output,f'已还原 {count} 处。请自行核对 AI 返回的业务内容。')
        def copy():
            data = content()
            self.root.clipboard_clear()
            self.root.clipboard_append(data)
            messagebox.showinfo('已复制','文字已复制到系统剪贴板。')
        self.button(bar,'识别并脱敏',lambda:self.scan_text(content()),True)
        self.button(bar,'还原代号',restore)
        self.button(bar,'复制文字',copy,side='right')

    def scan_text(self, raw):
        a = self.app
        if not self.discard():
            return
        a.project.reload_rules()
        fingerprint = rules.fingerprint(a.project.rules)
        path = a.project.path
        a.status.set('正在识别文字…')
        def job():
            p = Project(path)
            try:
                return scan(p,[('粘贴文字','正文',raw,'')])
            finally:
                p.db.close()
        def done(items):
            a.clear_batch()
            a.analysis_rules = fingerprint
            a.batch_id = uuid.uuid4().hex
            a.candidates = self.text_items = items
            self.draft = raw
            self.review()
        a.background(job,done)

    def mask_text(self):
        a = self.app
        p = a.project
        p.reload_rules()
        if rules.fingerprint(p.rules)!=a.analysis_rules:
            raise ValueError('规则已更改，请重新识别文字。')
        p.save_review(a.candidates,a.batch_id)
        op = audit.Operation(p,'mask_text',source='粘贴文字',source_hash=text_hash(self.draft),batch_id=a.batch_id)
        try:
            p.set_exclusions(a.candidates)
            output,count = p.substitute(self.draft,record_change=op.callback('正文'))
            if p.substitute(output,reverse=True)[0]!=self.draft:
                raise ValueError('文字反向还原比对不一致，未输出。')
            op.finish('succeeded','文字反向还原一致',{'replacements':count},text_hash(output))
        except Exception as error:
            op.finish('failed','文字脱敏未完成',{'error':str(error)})
            raise
        finally:
            p.set_exclusions([])
        self.reset()
        a.clear_batch()
        self.text_page(output,f'已替换 {count} 处。请检查有无遗漏，再复制给 AI。')
