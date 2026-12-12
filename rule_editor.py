"""Rule settings UI. Edits are applied only by an explicit save action."""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import rules
from core import Project, scan


COMPANY_MODES = {'initials': '地域＋首字母＋行业', 'review': '核对优先 · HB第一KJ有限公司', 'code': '企业代号'}
PERSON_MODES = {'code': '姓名代号', 'review': '核对优先 · Z建国', 'partial': '部分保留 · 张J国', 'initials': '常规脱敏 · 张JG'}


class RuleEditor:
    def __init__(self, parent, project, on_saved):
        self.project, self.on_saved = project, on_saved
        self.window = tk.Toplevel(parent)
        self.window.title('规则设置：客户专用规则优先于全局默认')
        self.window.geometry('900x780')
        self.window.transient(parent)
        self.window.grab_set()
        toolbar = ttk.Frame(self.window, padding=10)
        toolbar.pack(fill='x')
        ttk.Label(toolbar, text='场景模板').pack(side='left')
        self.template = tk.StringVar()
        templates = ttk.Combobox(toolbar, textvariable=self.template, values=rules.TEMPLATES, state='readonly', width=16)
        templates.pack(side='left', padx=8)
        templates.bind('<<ComboboxSelected>>', self.select_template)
        ttk.Button(toolbar, text='导入规则', command=lambda: self.run(self.import_rules)).pack(side='left', padx=5)
        ttk.Button(toolbar, text='导出规则', command=lambda: self.run(self.export_rules)).pack(side='left')
        tabs = ttk.Notebook(self.window)
        tabs.pack(fill='both', expand=True, padx=10)
        main = ttk.Frame(tabs, padding=12)
        words = ttk.Frame(tabs, padding=12)
        preview = ttk.Frame(tabs, padding=12)
        tabs.add(main, text='范围与替换')
        tabs.add(words, text='表头与固定词')
        tabs.add(preview, text='白名单与预览')
        ttk.Label(main, text='勾选本轮脱敏类型。切换场景会载入模板，保存后重新导入文件生效。').pack(anchor='w')
        toggles = ttk.Frame(main)
        toggles.pack(fill='x', pady=12)
        self.enabled = {kind: tk.BooleanVar() for kind in rules.KINDS}
        for i, (kind, value) in enumerate(self.enabled.items()):
            ttk.Checkbutton(toggles, text=kind, variable=value).grid(row=i // 5, column=i % 5, padx=12, pady=3, sticky='w')
        self.ner_enabled = tk.BooleanVar()
        ttk.Checkbutton(main, text='本地中文模型辅助识别（新增发现进入审核，不联网）', variable=self.ner_enabled).pack(anchor='w', pady=6)
        self.company_mode, self.person_mode, self.number_mode = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for label, variable, choices in [('公司替换方式', self.company_mode, tuple(COMPANY_MODES.values())), ('姓名替换方式', self.person_mode, tuple(PERSON_MODES.values())), ('号码替换方式', self.number_mode, ('保留首尾', '全部代号'))]:
            row = ttk.Frame(main)
            row.pack(fill='x', pady=5)
            ttk.Label(row, text=label, width=18).pack(side='left')
            ttk.Combobox(row, textvariable=variable, values=choices, state='readonly', width=36).pack(side='left')
        self.numbers = {}
        for key, label in [('long_head', '长号码保留前几位'), ('long_tail', '长号码保留后几位'), ('short_width', '短号码阈值及左补零宽度'), ('short_head', '短号码保留前几位'), ('short_tail', '短号码保留后几位')]:
            row = ttk.Frame(main)
            row.pack(fill='x', pady=7)
            ttk.Label(row, text=label, width=28).pack(side='left')
            value = tk.StringVar()
            self.numbers[key] = value
            ttk.Spinbox(row, from_=0, to=32, textvariable=value, width=8).pack(side='left')
        ttk.Label(main, text='已有原值继续使用其历史代号；替换样式变化作用于新识别的原值。\n关闭类型或加入白名单会停止本轮对应替换，但不删除还原映射。\n姓名需勾选启用。核对优先会保留字号或名字，适合内部核对。对外分享建议在新项目中选择纯代号。\n审核列表显示短编号，导出与还原使用详情中的完整代号。', wraplength=800).pack(anchor='w', pady=18)
        ttk.Label(words, text='补充表头：每行“类型|表头关键词”，例如：账号|交易对手账户').pack(anchor='w')
        self.headers = tk.Text(words, height=9)
        self.headers.pack(fill='both', expand=True, pady=8)
        ttk.Label(words, text='补充固定词：每行“类型|原文”，例如：企业|雄峰。仅在启用对应类型时生效。').pack(anchor='w')
        self.terms = tk.Text(words, height=9)
        self.terms.pack(fill='both', expand=True, pady=8)
        ttk.Label(words, text='规则按文字匹配，不执行代码或正则表达式。规则文件可能含真实名称，请仅在本机保存。').pack(anchor='w')
        ttk.Label(preview, text='白名单：每行一个原文，匹配位置保持原样。请确认确实允许保留。').pack(anchor='w')
        self.whitelist = tk.Text(preview, height=5)
        self.whitelist.pack(fill='x', pady=6)
        ttk.Label(preview, text='输入示例文本（本次预览不保存映射、不代替人工审核）').pack(anchor='w')
        self.input = tk.Text(preview, height=5)
        self.input.pack(fill='x', pady=6)
        ttk.Button(preview, text='预览当前规则', command=lambda: self.run(self.preview)).pack()
        self.output = tk.Text(preview, height=8, state='disabled')
        self.output.pack(fill='both', expand=True, pady=8)
        footer = ttk.Frame(self.window, padding=10)
        footer.pack(fill='x')
        for label, action in [('保存到当前客户', self.save_project), ('保存为全局默认', self.save_global), ('当前客户改用全局默认', self.use_global)]:
            ttk.Button(footer, text=label, command=lambda f=action: self.run(f)).pack(side='left', padx=5)
        ttk.Button(footer, text='关闭', command=self.window.destroy).pack(side='right')
        self.populate(project.rules)

    def run(self, action):
        try:
            action()
        except Exception as error:
            messagebox.showerror('规则未保存', str(error), parent=self.window)

    def populate(self, value):
        self.template.set(value['template'])
        self.ner_enabled.set(value['ner_enabled'])
        for kind, variable in self.enabled.items():
            variable.set(kind in value['enabled'])
        self.company_mode.set(COMPANY_MODES[value['company_mode']])
        self.person_mode.set(PERSON_MODES[value['person_mode']])
        self.number_mode.set('全部代号' if value['number_mode'] == 'code' else '保留首尾')
        for key, variable in self.numbers.items():
            variable.set(str(value[key]))
        for widget, text in [(self.headers, '\n'.join(f'{kind}|{word}' for kind, words in value['headers'].items() for word in words)), (self.terms, '\n'.join(f'{term["kind"]}|{term["text"]}' for term in value['terms'])), (self.whitelist, '\n'.join(value['whitelist']))]:
            widget.delete('1.0', 'end')
            widget.insert('1.0', text)

    def select_template(self, event):
        if self.template.get() != '自定义':
            self.populate(rules.preset(self.template.get()))

    def collect(self):
        value = rules.preset(self.template.get())
        value['ner_enabled'] = self.ner_enabled.get()
        value['enabled'] = [kind for kind, variable in self.enabled.items() if variable.get()]
        value['company_mode'] = next(k for k, v in COMPANY_MODES.items() if v == self.company_mode.get())
        value['person_mode'] = next(k for k, v in PERSON_MODES.items() if v == self.person_mode.get())
        value['number_mode'] = 'code' if self.number_mode.get() == '全部代号' else 'partial'
        for key, variable in self.numbers.items():
            value[key] = int(variable.get())
        for widget, section in [(self.headers, 'headers'), (self.terms, 'terms')]:
            for line in widget.get('1.0', 'end').splitlines():
                if not line.strip():
                    continue
                kind, separator, text = line.partition('|')
                kind, text = kind.strip(), text.strip()
                if not separator or kind not in rules.KINDS or not text:
                    raise ValueError('每行需为有效的“类型|文字”。')
                if section == 'headers':
                    value['headers'][kind].append(text)
                else:
                    value['terms'].append({'kind': kind, 'text': text})
        value['whitelist'] = [line.strip() for line in self.whitelist.get('1.0', 'end').splitlines() if line.strip()]
        return rules.validate(value)

    def import_rules(self):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[('规则文件', '*.json')])
        if path:
            self.populate(rules.load(path))

    def export_rules(self):
        value = self.collect()
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension='.json', filetypes=[('规则文件', '*.json')])
        if path:
            rules.save(path, value)

    def save_project(self):
        self.project.set_rules(self.collect())
        self.on_saved('客户专用规则已保存，请重新识别资料。')
        self.window.destroy()

    def save_global(self):
        rules.save(rules.DEFAULTS_PATH, self.collect())
        self.project.reload_rules()
        self.on_saved('全局默认已保存；已有客户专用规则优先，请重新识别资料。')
        self.window.destroy()

    def use_global(self):
        with self.project.db:
            self.project.db.execute("DELETE FROM settings WHERE key='rules'")
        self.project.reload_rules()
        self.on_saved('当前客户已改用全局默认，请重新识别资料。')
        self.window.destroy()

    def preview(self):
        value = self.collect()
        project = Project(':memory:')
        try:
            project.project_id, project.namespace = self.project.project_id, self.project.namespace
            project.set_rules(value)
            project.db.executemany('INSERT INTO entries VALUES (?,?,?)', self.project.entries())
            project.db.commit()
            text = self.input.get('1.0', 'end-1c')
            items = scan(project, [('预览', '文本', text, '')])
            for item in items:
                item.approved = True
            project.save_review(items, 'preview')
            masked, hits = project.substitute(text)
            output = f'演示替换 {hits} 处，实际处理仍需审核疑点：\n{masked}\n\n' + '\n'.join(f'{c.kind}：{c.original} → {c.replacement}' for c in items)
            self.output.configure(state='normal')
            self.output.delete('1.0', 'end')
            self.output.insert('1.0', output)
            self.output.configure(state='disabled')
        finally:
            project.db.close()
