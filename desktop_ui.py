"""Desktop workbench layout; processing and project rules remain in app/core."""
import re
import help_ui
import rules
import tkinter as tk
from pathlib import Path
from tkinter import ttk

WHITE = '#ffffff'
BLUE = '#245bd6'
INK = '#202735'
GRAY = '#f5f7fa'
LINE = '#dce1e8'


def build_ui(app):
    root = app.root
    root.geometry(f'{min(1500, root.winfo_screenwidth()-80)}x{min(900, root.winfo_screenheight()-140)}+20+20')
    root.minsize(min(900, root.winfo_screenwidth()-80), min(560, root.winfo_screenheight()-140))
    root.configure(background=WHITE)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=('Microsoft YaHei UI', 10), background=WHITE, foreground=INK)
    style.configure('TFrame', background=WHITE)
    style.configure('TButton', padding=(9, 5), background=WHITE, bordercolor=LINE, borderwidth=1, lightcolor=WHITE, darkcolor=WHITE, relief='raised')
    style.map('TButton', background=[('active', '#eef3ff')])
    style.configure('Accent.TButton', background=BLUE, foreground=WHITE, bordercolor=BLUE)
    style.map('Accent.TButton', background=[('disabled', '#e4e7ed'), ('active', '#1647b5')], foreground=[('disabled', '#858d99')])
    style.configure('Outline.TButton', foreground=BLUE, bordercolor=BLUE)
    style.configure('Treeview', rowheight=25, indent=0, background=WHITE, fieldbackground=WHITE, borderwidth=0)
    style.configure('Treeview.Heading', background='#f6f7fa', foreground=INK, relief='flat', padding=(5, 8))
    style.map('Treeview', background=[('selected', '#e3edff')], foreground=[('selected', '#153f88')])
    style.configure('Files.Treeview', background=GRAY, fieldbackground=GRAY, rowheight=32)
    style.layout('Workbench.TNotebook.Tab', [])
    style.configure('Workbench.TNotebook', borderwidth=0, tabmargins=0)
    style.layout('Filter.TRadiobutton', [('Radiobutton.border', {'sticky':'nswe', 'children': [('Radiobutton.padding', {'sticky':'nswe', 'children': [('Radiobutton.label', {'sticky':'nswe'})]})]})])
    style.configure('Filter.TRadiobutton', padding=(10, 7), background=WHITE, bordercolor=LINE, borderwidth=1, relief='solid')
    style.map('Filter.TRadiobutton', background=[('selected', '#fff9e7')], foreground=[('selected', BLUE)], bordercolor=[('selected', '#a9bfff')])
    app.buttons = []
    app.workbench = root = tk.Frame(root, bg=WHITE)
    root.pack(fill='both', expand=True)

    header = tk.Frame(root, background=WHITE, padx=18, pady=9)
    header.pack(fill='x')
    shield = tk.Canvas(header, width=26, height=29, background=WHITE, highlightthickness=0)
    shield.pack(side='left', padx=(0, 8))
    shield.create_polygon(13,2,24,6,23,18,13,27,3,18,2,6, fill=WHITE, outline=BLUE, width=2)
    shield.create_line(8,15,12,18,19,10, fill=BLUE, width=2)
    tk.Label(header, text='大白不白', font=('Microsoft YaHei UI',16,'bold'), background=WHITE, foreground=INK).pack(side='left')
    ttk.Button(header, text='简易首页', command=lambda:app.run(app.guide.home)).pack(side='right')
    app.selectors = {}
    for label, choices, width in [('职业', tuple(rules.OCCUPATIONS), 9), ('场景', (), 14), ('强度', tuple(rules.STRENGTHS), 10)]:
        ttk.Label(header, text=label).pack(side='left', padx=(16, 5))
        box = ttk.Combobox(header, values=choices, width=width, state='disabled')
        box.pack(side='left')
        box.bind('<<ComboboxSelected>>', lambda event, name=label: app.run(lambda: app.change_profile(name)))
        app.selectors[label] = box
    ttk.Label(header, text='仅新增映射使用所选强度', foreground='#586272').pack(side='left', padx=12)
    tk.Frame(root, height=1, background=LINE).pack(fill='x')

    nav = tk.Frame(root, background=WHITE, padx=18)
    nav.pack(fill='x')
    app.nav_buttons = {}
    for label, command in [('脱敏审核', lambda: app.pages.select(app.mask_page)), ('还原', lambda: app.pages.select(app.restore_page)), ('操作记录', lambda: app.run(app.history)), ('规则设置', lambda: app.run(app.settings))]:
        box = tk.Frame(nav, background=WHITE)
        box.pack(side='left', padx=(0, 24))
        button = tk.Button(box, text=label, command=command, background=WHITE, foreground=INK, activebackground=WHITE, activeforeground=BLUE, borderwidth=0, font=('Microsoft YaHei UI',11), padx=6, pady=12)
        button.pack()
        underline = tk.Frame(box, height=3, background=WHITE)
        underline.pack(fill='x')
        app.nav_buttons[label] = (button, underline)
    tk.Frame(root, height=1, background=LINE).pack(fill='x')

    toolbar = ttk.Frame(root, padding=(18, 12))
    toolbar.pack(fill='x')
    ttk.Label(toolbar, text='当前项目：').pack(side='left')
    app.project_label = tk.StringVar(value='未打开项目')
    app.project_button = ttk.Button(toolbar, textvariable=app.project_label, command=lambda: app.run(app.open if app.project is None else app.project_info))
    app.project_button.pack(side='left', padx=(2, 6))
    app.new_project_button = ttk.Button(toolbar, text='+ 新建项目', command=lambda: app.run(app.create))
    app.new_project_button.pack(side='left', padx=(0, 12))
    app.buttons.extend((app.project_button, app.new_project_button))
    ttk.Button(toolbar, text='单项设置', command=lambda: app.run(app.settings)).pack(side='left')
    app.sidebar_button = ttk.Button(toolbar, text='收起文件栏', command=app.toggle_sidebar)
    app.sidebar_button.pack(side='left', padx=10)
    import_button = ttk.Button(toolbar, text='↑  导入文件', style='Outline.TButton', command=lambda: app.run(app.analyze))
    import_button.pack(side='right')
    app.buttons.append(import_button)
    app.pages = ttk.Notebook(root, style='Workbench.TNotebook')
    app.pages.pack(fill='both', expand=True)
    app.mask_page, app.restore_page = ttk.Frame(app.pages), ttk.Frame(app.pages)
    app.pages.add(app.mask_page, text='脱敏审核')
    app.pages.add(app.restore_page, text='还原')
    app.pages.bind('<<NotebookTabChanged>>', lambda event: sync_nav(app))
    page = app.mask_page
    page.rowconfigure(0, weight=1)
    page.columnconfigure(0, weight=1)
    app.workspace = ttk.Panedwindow(page, orient='horizontal')
    app.workspace.grid(row=0, column=0, sticky='nsew')
    app.sidebar = ttk.Frame(app.workspace, width=235)
    app.review_area = ttk.Frame(app.workspace)
    app.detail_area = ttk.Frame(app.workspace, width=330)
    for panel, weight in ((app.sidebar,0),(app.review_area,1),(app.detail_area,0)):
        app.workspace.add(panel, weight=weight)
    app.sidebar.columnconfigure(0, weight=1)
    app.sidebar.rowconfigure(2, weight=1)
    app.file_count_label = tk.StringVar(value='本批次文件 0')
    ttk.Label(app.sidebar, textvariable=app.file_count_label, padding=(12, 14), font=('Microsoft YaHei UI',10,'bold')).grid(row=0,column=0,sticky='ew')
    app.drop_zone = tk.Label(app.sidebar, text='拖入表格 / TXT / PDF / PNG / JPG', background=GRAY, foreground='#758094', padx=6, pady=8)
    app.drop_zone.grid(row=1,column=0,sticky='ew')
    file_frame = ttk.Frame(app.sidebar)
    file_frame.grid(row=2,column=0,sticky='nsew')
    app.file_tree = ttk.Treeview(file_frame, columns=('file','state'), show='', selectmode='extended', style='Files.Treeview')
    app.file_tree.column('file',width=165,minwidth=80)
    app.file_tree.column('state',width=65,minwidth=55)
    app.file_tree.tag_configure('failed',background='#ffe6e6')
    file_scroll = ttk.Scrollbar(file_frame,command=app.file_tree.yview)
    app.file_tree.configure(yscrollcommand=file_scroll.set)
    file_scroll.pack(side='right',fill='y')
    app.file_tree.pack(fill='both',expand=True)
    app.file_tree.bind('<<TreeviewSelect>>', lambda event: app.file_context())
    file_actions = ttk.Frame(app.sidebar,padding=8)
    file_actions.grid(row=3,column=0,sticky='ew')
    app.file_selection_label = tk.StringVar(value='已选 0 个文件')
    ttk.Label(file_actions,textvariable=app.file_selection_label).pack(anchor='w',pady=(0,6))
    app.remove_button = ttk.Button(file_actions,text='移除选中 0 个文件',command=lambda:app.run(app.remove_files))
    app.remove_button.pack(fill='x')
    app.buttons.append(app.remove_button)
    ttk.Button(file_actions,text='清空本批次',command=lambda:app.run(app.clear_batch)).pack(fill='x',pady=4)
    for label,command in [('全选文件',lambda:app.select_rows(app.file_tree)),('取消选择',lambda:app.file_tree.selection_remove(app.file_tree.selection()))]:
        ttk.Button(file_actions,text=label,command=command).pack(side='left')

    area = app.review_area
    area.columnconfigure(0,weight=1)
    area.rowconfigure(2,weight=1)
    filters = ttk.Frame(area,padding=(12,12))
    filters.grid(row=0,column=0,sticky='ew')
    filters.columnconfigure(1,weight=1)
    choices = ttk.Frame(filters)
    choices.grid(row=0,column=0,sticky='w')
    app.review_filter = tk.StringVar(value='待审核')
    app.filter_buttons = {}
    for label in ('待审核','已确认','已排除','全部'):
        button=ttk.Radiobutton(choices,text=label,value=label,variable=app.review_filter,style='Filter.TRadiobutton',command=app.refresh)
        button.pack(side='left',padx=(0,5))
        app.filter_buttons[label]=button
    search=ttk.Frame(filters)
    search.grid(row=0,column=1,sticky='e',padx=(10,0))
    app.search_text=tk.StringVar()
    entry=ttk.Entry(search,textvariable=app.search_text,width=16)
    entry.pack(side='left')
    entry.bind('<Return>',lambda event:app.refresh())
    ttk.Button(search,text='搜索',command=app.refresh,width=5).pack(side='left',padx=3)
    ttk.Button(search,text='清除',command=app.clear_search,width=5).pack(side='left')
    def fit_filters(event):
        if event.width < 750:
            search.grid(row=1,column=0,columnspan=2,sticky='ew',padx=0,pady=(8,0))
        else:
            search.grid(row=0,column=1,columnspan=1,sticky='e',padx=(10,0),pady=0)
    filters.bind('<Configure>',fit_filters)
    controls=ttk.Frame(area,padding=(12,7))
    controls.grid(row=1,column=0,sticky='ew')
    visual_button=ttk.Button(area,text='图片/PDF 逐页复核',command=lambda:app.run(app.review_visual))
    visual_button.grid(row=4,column=0,sticky='w',padx=12,pady=5)
    app.review_selection_label=tk.StringVar(value='已选 0 项')
    ttk.Label(controls,textvariable=app.review_selection_label).grid(row=0,column=0,padx=(0,10))
    app.review_buttons={}
    for index,(label,command) in enumerate([('接受选中项',app.accept),('排除选中项',app.exclude),('修改选中项',app.edit),('补充遗漏项',app.add)],1):
        button=ttk.Button(controls,text=label,style='Accent.TButton' if index==1 else 'TButton',command=lambda f=command:app.run(f))
        button.grid(row=0,column=index,padx=3)
        app.review_buttons[label]=button
        app.buttons.append(button)
    def fit_actions(event):
        narrow=event.width<650
        for index,label in enumerate(('修改选中项','补充遗漏项')):
            app.review_buttons[label].grid(row=1 if narrow else 0,column=index+1 if narrow else index+3,pady=(5,0) if narrow else 0)
    controls.bind('<Configure>',fit_actions)
    table=ttk.Frame(area,padding=(10,0))
    table.grid(row=2,column=0,sticky='nsew')
    table.columnconfigure(0,weight=1)
    table.rowconfigure(0,weight=1)
    columns=('state','kind','original','replacement','count','reason','source')
    app.tree=ttk.Treeview(table,columns=columns,displaycolumns=('kind','original','replacement','source','reason'),show='tree headings',selectmode='extended')
    app.tree.heading('#0',text='☐',command=app.toggle_all_reviews)
    app.tree.column('#0',width=30,minwidth=30,stretch=False)
    for key,label,width in zip(columns,('状态','类型','原值','替换值','位置数','审核原因','来源'),(70,65,165,220,55,145,110)):
        app.tree.heading(key,text=label,anchor='w')
        app.tree.column(key,width=width,minwidth=45)
    app.tree.tag_configure('待审核',background='#fffbef')
    vertical=ttk.Scrollbar(table,command=app.tree.yview)
    horizontal=ttk.Scrollbar(table,orient='horizontal',command=app.tree.xview)
    app.tree.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
    app.tree.grid(row=0,column=0,sticky='nsew')
    vertical.grid(row=0,column=1,sticky='ns')
    horizontal.grid(row=1,column=0,sticky='ew')
    app.tree.bind('<Button-1>',app.review_click)
    app.tree.bind('<Double-1>',lambda event:'break' if app.tree.identify_column(event.x)=='#0' else app.run(app.edit))
    app.tree.bind('<<TreeviewSelect>>',lambda event:app.context())
    ttk.Label(area,text='点击方框勾选 · Ctrl 点选多项 · Shift 连选 · Ctrl+A 全选',foreground='#7a8494',padding=(12,9)).grid(row=3,column=0,sticky='ew')
    for tree in (app.tree,app.file_tree):
        tree.bind('<Control-a>',lambda event,t=tree:app.select_rows(t))
        tree.bind('<Control-A>',lambda event,t=tree:app.select_rows(t))
    build_inspector(app)
    from tkinterdnd2 import DND_FILES
    for target in (page,app.drop_zone,app.tree,app.file_tree):
        target.drop_target_register(DND_FILES)
        target.dnd_bind('<<Drop>>',app.on_drop)
    footer=ttk.Frame(page,padding=(14,10))
    footer.grid(row=1,column=0,sticky='ew')
    from usage_notice import EXPORT_REMINDER
    app.export_reminder=ttk.Label(footer,text=EXPORT_REMINDER,foreground='#8a5a10',padding=(0,5))
    app.export_reminder.pack(side='bottom',fill='x')
    footer.bind('<Configure>',lambda event:app.export_reminder.configure(wraplength=max(200,event.width-30)))
    ttk.Label(footer,text='本地处理 · 映射库未加密').pack(side='left')
    for label,command in [('本次报告',app.open_report),('输出文件夹',app.open_output_folder)]:
        ttk.Button(footer,text=label,command=lambda f=command:app.run(f)).pack(side='left',padx=6)
    app.export_button=ttk.Button(footer,text='导出脱敏副本',style='Accent.TButton',state='disabled',command=lambda:app.run(app.export))
    app.export_button.pack(side='right')
    app.buttons.append(app.export_button)
    app.export_hint=tk.StringVar(value='请先导入文件')
    ttk.Label(footer,textvariable=app.export_hint).pack(side='right',padx=12)
    app.output_folder=None
    app.status=tk.StringVar(value='点击“未打开项目”选择已有项目，或点击“新建项目”，再导入文件。')
    ttk.Label(root,textvariable=app.status,padding=(14,4),foreground='#7a8494').pack(fill='x')
    build_restore(app)
    positioned=[False]
    def position(event):
        if not positioned[0] and event.width>600:
            app.workspace.sashpos(0,min(235,event.width//5))
            app.workspace.sashpos(1,event.width-min(335,event.width//3))
            positioned[0]=True
    app.workspace.bind('<Configure>',position)
    sync_nav(app)


def sync_nav(app):
    active='还原' if app.pages.select()==str(app.restore_page) else '脱敏审核'
    for name,(button,line) in app.nav_buttons.items():
        button.configure(foreground=BLUE if name==active else INK,font=('Microsoft YaHei UI',11,'bold' if name==active else 'normal'))
        line.configure(background=BLUE if name==active else WHITE)


def build_inspector(app):
    panel=app.detail_area
    ttk.Label(panel,text='审核详情',font=('Microsoft YaHei UI',11,'bold'),padding=(14,12)).pack(anchor='w')
    app.inspector_count=tk.StringVar(value='请选择审核项')
    ttk.Label(panel,textvariable=app.inspector_count,padding=(14,0),foreground='#7a8494').pack(anchor='w')
    canvas=tk.Canvas(panel,background=GRAY,highlightthickness=0,width=330)
    scroll=ttk.Scrollbar(panel,command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    canvas.pack(fill='both',expand=True,pady=8)
    body=tk.Frame(canvas,background=GRAY,padx=12,pady=8)
    window=canvas.create_window(0,0,window=body,anchor='nw')
    body.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')))
    app.inspector={}
    labels=[]
    for key,title in [('original','原值'),('replacement','替换值'),('reason','审核原因'),('source','来源'),('location','位置')]:
        row=tk.Frame(body,background=GRAY)
        row.pack(fill='x',pady=(0,10))
        tk.Label(row,text=title,background=GRAY,foreground=INK,font=('Microsoft YaHei UI',10,'bold'),width=7,anchor='w').pack(side='left',anchor='n',pady=6)
        app.inspector[key]=tk.StringVar()
        label=tk.Label(row,textvariable=app.inspector[key],font=('Microsoft YaHei UI',10),background=WHITE,foreground=INK,anchor='w',justify='left',wraplength=205,padx=8,pady=6,highlightthickness=1,highlightbackground=LINE)
        label.pack(side='left',fill='x',expand=True)
        labels.append(label)
        if key=='source':
            label.configure(cursor='hand2')
            label.bind('<Button-1>',lambda event:help_ui.show_text(app.root,'来源文件完整路径',app.inspector_source_path or '暂无来源文件'))
    app.location_choice=ttk.Combobox(body,state='readonly')
    app.location_choice.pack(fill='x',pady=(0,10))
    app.location_choice.bind('<<ComboboxSelected>>',lambda event:render_location(app))
    for attr,title,height in [('detail','原文上下文',3),('preview_text','本项替换预览',3)]:
        tk.Label(body,text=title,background=GRAY,foreground=INK,font=('Microsoft YaHei UI',9,'bold'),anchor='w').pack(fill='x',pady=(5,6))
        card=tk.Frame(body,background=WHITE)
        card.pack(fill='x',pady=(0,10))
        widget=tk.Text(card,height=height,width=28,wrap='word',font=('Microsoft YaHei UI',10),background=WHITE,foreground=INK,padx=10,pady=9,relief='flat',highlightthickness=1,highlightbackground=LINE,state='disabled')
        card_scroll=ttk.Scrollbar(card,command=widget.yview)
        widget.configure(yscrollcommand=card_scroll.set)
        card_scroll.pack(side='right',fill='y')
        widget.pack(side='left',fill='x',expand=True)
        setattr(app,attr,widget)
    app.detail.tag_configure('sensitive',background='#ffedac')
    tk.Label(body,text='预览仅展示本项替换，完整结果以导出复核为准。',background=GRAY,foreground='#7a8494',wraplength=280,justify='left').pack(fill='x')
    def resize(event):
        canvas.itemconfigure(window,width=event.width)
        for label in labels:
            label.configure(wraplength=max(90,event.width-95))
    canvas.bind('<Configure>',resize)
    def wheel(event):
        canvas.yview_scroll(-int(event.delta/120),'units')
        return 'break'
    def bind_wheel(widget):
        if not isinstance(widget,tk.Text):
            widget.bind('<MouseWheel>',wheel)
        for child in widget.winfo_children():
            bind_wheel(child)
    bind_wheel(body)
    app.inspected_item=None
    app.inspector_source_path=''


def set_text(widget,text):
    widget.configure(state='normal')
    widget.delete('1.0','end')
    widget.insert('1.0',text)
    widget.configure(state='disabled')


def render_inspector(app,items):
    app.inspected_item=items[0] if items else None
    app.inspector_count.set(f'第 1 项 / 已选 {len(items)} 项' if items else '请选择审核项')
    for value in app.inspector.values():
        value.set('')
    app.inspector_source_path=''
    item=app.inspected_item
    if not item:
        app.location_choice.configure(values=())
        app.location_choice.set('')
        set_text(app.detail,'')
        set_text(app.preview_text,'')
        return
    for key in ('original','replacement','reason'):
        app.inspector[key].set(getattr(item,key) or ('保留原文' if key=='replacement' else ''))
    app.location_choice.configure(values=[f'{i+1}. {Path(source).name} · {location}' for i,(source,location,_) in enumerate(item.evidence)])
    if item.evidence:
        app.location_choice.current(0)
    else:
        app.location_choice.set('人工补充，无文件位置')
    render_location(app)


def render_location(app):
    item=app.inspected_item
    if not item:
        return
    index=max(0,app.location_choice.current())
    source,location,text=item.evidence[index] if item.evidence else ('人工补充','无文件位置',item.original)
    app.inspector_source_path=source
    app.inspector['source'].set(Path(source).name)
    app.inspector['location'].set(location)
    set_text(app.detail,text)
    start='1.0'
    while item.original:
        found=app.detail.search(item.original,start,stopindex='end',exact=True)
        if not found:
            break
        end=f'{found}+{len(item.original)}c'
        app.detail.tag_add('sensitive',found,end)
        start=end
    pattern=re.escape(item.original)
    if re.fullmatch('[A-Za-z0-9]+',item.original):
        pattern=r'(?<![A-Za-z0-9])'+pattern+r'(?![A-Za-z0-9])'
    preview=re.sub(pattern,lambda match:item.replacement,text) if item.replacement else text
    set_text(app.preview_text,preview)


def build_restore(app):
    page=app.restore_page
    ttk.Button(page,text='选择文件还原并比对',command=lambda:app.run(app.restore)).pack(anchor='w',padx=16,pady=14)
    ttk.Label(page,text='粘贴 AI 返回文字后还原代号。请保留原件与本项目映射库。').pack(anchor='w',padx=16,pady=8)
    app.text=tk.Text(page,height=12,wrap='word',font=('Microsoft YaHei UI',10),relief='flat',highlightthickness=1,highlightbackground=LINE)
    app.text.pack(fill='both',expand=True,padx=16)
    ttk.Button(page,text='还原上方文本',style='Accent.TButton',command=lambda:app.run(app.restore_text)).pack(pady=10)
    ttk.Label(page,text='支持 XLSX / CSV / TXT / PDF / PNG / JPG；图片/PDF 还原须匹配历史记录及原件哈希。').pack(pady=6)
