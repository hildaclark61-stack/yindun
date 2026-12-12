"""Local history and explicit restoration-reference selection."""
import json
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
import audit


class HistoryDialog:
    def __init__(self, parent, project):
        self.project, self.offset, self.item_offset = project, 0, 0
        self.operation_id = None
        self.window = tk.Toplevel(parent)
        self.window.title('操作历史 · ' + project.path.name + ' · 明细含原文（未加密）')
        self.window.geometry('1200x820')
        self.window.transient(parent)
        self.window.grab_set()
        bar = ttk.Frame(self.window, padding=8)
        bar.pack(fill='x')
        self.keyword, self.action, self.status = tk.StringVar(), tk.StringVar(value='全部'), tk.StringVar(value='全部')
        ttk.Label(bar, text='文件/原值/代号/日期(UTC)').pack(side='left')
        ttk.Entry(bar, textvariable=self.keyword, width=28).pack(side='left', padx=5)
        ttk.Combobox(bar, textvariable=self.action, values=['全部', *audit.LABELS.values()], state='readonly', width=12).pack(side='left')
        ttk.Combobox(bar, textvariable=self.status, values=['全部', *audit.STATUS_LABELS.values()], state='readonly', width=24).pack(side='left', padx=5)
        ttk.Button(bar, text='查询', command=lambda: self.run(self.reset)).pack(side='left')
        ttk.Button(bar, text='导入旧版记录', command=lambda: self.run(self.legacy)).pack(side='left', padx=5)
        self.operations = self.table(self.window, ('time', 'action', 'status', 'source', 'target', 'count', 'verification'),
                                     ('时间 UTC', '操作', '状态', '来源', '输出', '明细数', '校验结果'), (165, 90, 150, 180, 180, 60, 300), 7)
        self.operations.bind('<<TreeviewSelect>>', lambda event: self.run(self.select))
        navigation = ttk.Frame(self.window, padding=5)
        navigation.pack(fill='x')
        ttk.Button(navigation, text='上一页操作', command=lambda: self.run(lambda: self.page(-100))).pack(side='left')
        ttk.Button(navigation, text='下一页操作', command=lambda: self.run(lambda: self.page(100))).pack(side='left', padx=5)
        ttk.Button(navigation, text='导出本条完整明细 JSON', command=lambda: self.run(self.export)).pack(side='right')
        self.summary = tk.Text(self.window, height=7, wrap='word', state='disabled')
        self.summary.pack(fill='x', padx=8)
        detail_bar = ttk.Frame(self.window, padding=5)
        detail_bar.pack(fill='x')
        self.only_differences = tk.BooleanVar()
        ttk.Checkbutton(detail_bar, text='只看还原差异', variable=self.only_differences, command=lambda: self.run(self.reset_items)).pack(side='left')
        ttk.Button(detail_bar, text='上一页明细', command=lambda: self.run(lambda: self.item_page(-300))).pack(side='left', padx=5)
        ttk.Button(detail_bar, text='下一页明细', command=lambda: self.run(lambda: self.item_page(300))).pack(side='left')
        self.items = self.table(self.window, ('action', 'location', 'kind', 'before', 'after', 'phase'),
                               ('动作', '位置', '类型', '前值', '后值', '动作状态'), (125, 240, 65, 260, 260, 120), 9)
        self.items.bind('<<TreeviewSelect>>', lambda event: self.show_context())
        self.context = tk.Text(self.window, height=4, wrap='word', state='disabled')
        self.context.pack(fill='x', padx=8, pady=5)
        ttk.Label(self.window, text='失败/中断记录的变更仅为尝试；差异项前值是对照文件、后值是还原结果。未比原件不等于完全还原。').pack(anchor='w', padx=8, pady=5)
        self.item_rows = []
        self.reset()

    def table(self, parent, columns, labels, widths, height):
        frame = ttk.Frame(parent, padding=8)
        frame.pack(fill='both', expand=True)
        tree = ttk.Treeview(frame, columns=columns, show='headings', height=height, selectmode='browse')
        for key, label, width in zip(columns, labels, widths):
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=50)
        vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    def run(self, action):
        try:
            action()
        except Exception as error:
            messagebox.showerror('历史记录', str(error), parent=self.window)

    def reset(self):
        self.offset = 0
        self.load()

    def load(self):
        action = next((k for k, v in audit.LABELS.items() if v == self.action.get()), '')
        status = next((k for k, v in audit.STATUS_LABELS.items() if v == self.status.get()), '')
        rows = audit.search(self.project, self.keyword.get().strip(), action, status, self.offset)
        self.operation_id, self.item_rows = None, []
        self.items.delete(*self.items.get_children())
        self.set_text(self.summary, '')
        self.set_text(self.context, '')
        self.operations.delete(*self.operations.get_children())
        for ident, started, action, status, verification, source, target, count in rows:
            self.operations.insert('', 'end', iid=ident, values=(started or '未知（旧版未记时间）', audit.LABELS.get(action, action), audit.STATUS_LABELS.get(status, status), source, target, count, verification))

    def page(self, step):
        self.offset = max(0, self.offset + step)
        self.load()

    def select(self):
        selected = self.operations.selection()
        if not selected:
            return
        self.operation_id = selected[0]
        self.item_offset = 0
        operation, _ = audit.detail(self.project, self.operation_id)
        self.set_text(self.summary, json.dumps(operation, ensure_ascii=False, indent=2))
        self.load_items()

    def reset_items(self):
        self.item_offset = 0
        self.load_items()

    def item_page(self, step):
        self.item_offset = max(0, self.item_offset + step)
        self.load_items()

    def load_items(self):
        if not self.operation_id:
            return
        _, self.item_rows = audit.detail(self.project, self.operation_id, 'difference' if self.only_differences.get() else '', self.item_offset)
        self.items.delete(*self.items.get_children())
        names = {'candidate': '识别建议（未脱敏）', 'replace': '替换', 'restore': '还原', 'restore_from_original': '从原件恢复', 'restore_part_from_original': '原件部件恢复', 'difference': '与对照有差异', 'exclude': '排除', 'accept': '接受', 'confirm_for_export': '导出前确认', 'edit': '修改', 'add': '人工补充', 'unresolved': '未还原代号', 'formula_replace': '公式字段替换', 'formula_restore': '公式字段还原'}
        for i, row in enumerate(self.item_rows):
            phase = '识别建议，未脱敏' if row['action'] == 'candidate' else '差异提示' if row['action'] == 'difference' else '动作完成' if row['applied'] else '未确认完成/尝试'
            self.items.insert('', 'end', iid=str(i), values=(names.get(row['action'], row['action']), row['location'], row['kind'], row['before'][:600], row['after'][:600], phase))

    def show_context(self):
        selected = self.items.selection()
        if selected:
            self.set_text(self.context, json.dumps(self.item_rows[int(selected[0])], ensure_ascii=False, indent=2))

    def set_text(self, widget, text):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', text)
        widget.configure(state='disabled')

    def export(self):
        if not self.operation_id:
            raise ValueError('请先选择一条操作。')
        path = filedialog.asksaveasfilename(parent=self.window, title='明细含原文，仅留本机', defaultextension='.json', filetypes=[('完整操作明细', '*.json')])
        if path:
            audit.export_detail(self.project, self.operation_id, path)

    def legacy(self):
        count = audit.import_legacy(self.project)
        messagebox.showinfo('导入完成', f'新增导入 {count} 条旧报告/文件索引；未记录过的时间和明细无法补造。', parent=self.window)
        self.reset()


class RestoreDialog:
    def __init__(self, parent, project, paths, confirmed):
        self.project, self.paths, self.confirmed = project, tuple(paths), confirmed
        self.references = {}
        self.window = tk.Toplevel(parent)
        self.window.title('还原与原件比对 · ' + project.path.name)
        self.window.geometry('900x420')
        self.window.transient(parent)
        self.window.grab_set()
        ttk.Label(self.window, text='优先使用历史记录关联原件；AI 改过或原件移动的文件，可人工指定对照。\n不提供原件也可恢复代号，但结果会标记“未比原件”，不宣称完全还原。', padding=10).pack(fill='x')
        self.tree = ttk.Treeview(self.window, columns=('input', 'reference'), show='headings', selectmode='browse')
        self.tree.heading('input', text='待还原文件')
        self.tree.heading('reference', text='原件/对照状态')
        self.tree.column('input', width=330)
        self.tree.column('reference', width=540)
        self.tree.pack(fill='both', expand=True, padx=10)
        for i, path in enumerate(paths):
            self.tree.insert('', 'end', iid=str(i), values=(Path(path).name, '处理时自动核对历史原件；也可人工指定对照'))
        controls = ttk.Frame(self.window, padding=10)
        controls.pack(fill='x')
        ttk.Button(controls, text='为选中文件选择原件/对照', command=self.choose).pack(side='left')
        ttk.Button(controls, text='开始还原', command=self.start).pack(side='right')
        ttk.Button(controls, text='取消', command=self.window.destroy).pack(side='right', padx=8)

    def choose(self):
        selected = self.tree.selection()
        if not selected:
            return
        index = int(selected[0])
        path = filedialog.askopenfilename(parent=self.window, title='选择原件或对照文件', filetypes=[('同格式文件', '*' + Path(self.paths[index]).suffix)])
        if path:
            self.references[str(Path(self.paths[index]).resolve())] = path
            self.tree.set(str(index), 'reference', '人工指定：' + path)

    def start(self):
        self.window.destroy()
        self.confirmed(self.references)
