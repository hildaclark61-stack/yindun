"""Optional per-project company dictionary. Importing does not change restore mappings."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from openpyxl import load_workbook
from audit import Operation


def read_tables(path):
    path = Path(path)
    if path.suffix.lower() == '.txt':
        return {'文本': [[s.strip()] for s in path.read_text(encoding='utf-8-sig').splitlines() if s.strip()]}
    if path.suffix.lower() == '.csv':
        from files import csv_data
        return {'CSV': csv_data(path)[0]}
    if path.suffix.lower() != '.xlsx':
        raise ValueError('企业名录仅支持 XLSX、CSV、UTF-8 TXT。')
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        return {sheet.title: list(sheet.values) for sheet in book}
    finally:
        book.close()


def prepare(rows, full_column, alias_column=None, header=True):
    from core import non_company_name, TAG
    from rules import COMPANY_HEADER
    pairs, invalid = set(), []
    for line, row in enumerate(rows[1:] if header else rows, 2 if header else 1):
        value = row[full_column] if full_column < len(row) else None
        if value is None or not str(value).strip():
            continue
        name = str(value).strip()
        if COMPANY_HEADER.fullmatch(name) or name in {'公司全称','企业全称','企业名称','客户','供应商','简称'}:
            continue
        alias = str(row[alias_column]).strip() if alias_column is not None and alias_column < len(row) and row[alias_column] is not None else ''
        if len(name) > 200 or name.startswith('=') or TAG.search(name) or non_company_name(name) or name.isnumeric():
            invalid.append((line, '公司全称不适合作为企业名录项'))
            continue
        if alias and (len(alias) < 2 or len(alias) > 100 or alias.startswith('=') or TAG.search(alias) or non_company_name(alias) or alias.isnumeric()):
            invalid.append((line, '简称为空泛词、地区、号码或格式不正确；请修正后重试'))
            continue
        pairs.add((name, name))
        if alias and alias != name:
            pairs.add((alias, name))
    return sorted(pairs), invalid


def import_pairs(project, pairs, source):
    operation = Operation(project, 'library_import', source=source)
    added = 0
    try:
        with project.db:
            for term, canonical in pairs:
                cursor = project.db.execute('INSERT OR IGNORE INTO company_library VALUES (?,?)', (term, canonical))
                if cursor.rowcount:
                    added += 1
                    operation.item('企业名录', '', term, '企业', action='library_add', context='对应全称：' + canonical)
        operation.finish('succeeded', '名录导入完成；未修改代号映射，未处理文件', {'added_terms': added, 'duplicate_terms': len(pairs)-added})
        return added
    except Exception as error:
        operation.finish('failed', '名录导入未完成', {'error': str(error)})
        raise


def clear_library(project):
    operation = Operation(project, 'library_import', source='清空当前项目名录')
    with project.db:
        count = project.db.execute('SELECT count(*) FROM company_library').fetchone()[0]
        project.db.execute('DELETE FROM company_library')
    operation.finish('succeeded', '已清空名录；既有代号映射及历史记录保留', {'cleared_terms':count})
    return count


class LibraryDialog:
    def __init__(self, parent, project, path, imported):
        self.project, self.path, self.imported = project, path, imported
        self.tables = read_tables(path)
        self.window = tk.Toplevel(parent)
        self.window.title('导入企业名录 · ' + project.path.name)
        self.window.geometry('860x580')
        self.window.transient(parent)
        self.window.grab_set()
        ttk.Label(self.window, text='可选补充，仅存当前客户项目。重复项合并；同一简称可对应多家，识别时交人工审核。\n不会自动生成或更改历史代号。每行一个全称，可选一列明确简称；多简称请分行填写。', padding=12).pack(fill='x')
        bar = ttk.Frame(self.window, padding=10)
        bar.pack(fill='x')
        self.sheet = tk.StringVar(value=next(iter(self.tables), ''))
        selector = ttk.Combobox(bar, textvariable=self.sheet, values=list(self.tables), state='readonly', width=20)
        selector.pack(side='left')
        selector.bind('<<ComboboxSelected>>', lambda event:self.columns())
        self.header = tk.BooleanVar(value=Path(path).suffix.lower() != '.txt')
        ttk.Checkbutton(bar, text='首行为表头', variable=self.header, command=self.preview).pack(side='left', padx=10)
        columns = ttk.Frame(self.window, padding=10)
        columns.pack(fill='x')
        ttk.Label(columns, text='全称列').pack(side='left')
        self.full = ttk.Combobox(columns, state='readonly', width=25)
        self.full.pack(side='left', padx=8)
        ttk.Label(columns, text='简称列（可选）').pack(side='left')
        self.alias = ttk.Combobox(columns, state='readonly', width=25)
        self.alias.pack(side='left', padx=8)
        for widget in (self.full, self.alias):
            widget.bind('<<ComboboxSelected>>', lambda event:self.preview())
        frame = ttk.Frame(self.window, padding=10)
        frame.pack(fill='both', expand=True)
        self.table = ttk.Treeview(frame, columns=('term','canonical'), show='headings')
        for key, label in [('term','识别词'),('canonical','对应全称')]:
            self.table.heading(key,text=label)
            self.table.column(key,width=360)
        scroll = ttk.Scrollbar(frame,command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.table.pack(fill='both',expand=True)
        self.info = tk.StringVar()
        ttk.Label(self.window,textvariable=self.info,padding=10,wraplength=800).pack(fill='x')
        ttk.Button(self.window,text='确认导入当前项目',command=self.commit).pack(side='right',padx=12,pady=10)
        ttk.Button(self.window,text='取消',command=self.window.destroy).pack(side='right',pady=10)
        self.columns()

    def columns(self):
        rows = self.tables.get(self.sheet.get(), [])
        width = max((len(row) for row in rows), default=1)
        titles = [f'{i+1}. {str(rows[0][i] or "未命名") if rows and i < len(rows[0]) else "未命名"}' for i in range(width)]
        self.full.configure(values=titles)
        self.full.current(next((i for i,t in enumerate(titles) if any(w in t for w in ('全称','公司名称','企业名称','客户名称','供应商名称'))),0))
        self.alias.configure(values=['不导入简称']+titles)
        self.alias.current(next((i+1 for i,t in enumerate(titles) if '简称' in t),0))
        self.preview()

    def preview(self):
        self.pairs, self.invalid = prepare(self.tables.get(self.sheet.get(), []),self.full.current(),self.alias.current()-1 if self.alias.current()>0 else None,self.header.get())
        self.table.delete(*self.table.get_children())
        for term,canonical in self.pairs[:300]:
            self.table.insert('', 'end', values=(term,canonical))
        owners = {}
        for term,canonical in list(self.project.db.execute('SELECT term,canonical FROM company_library')) + self.pairs:
            owners.setdefault(term,set()).add(canonical)
        ambiguous = sum(len(names)>1 for names in owners.values())
        self.info.set(f'可导入 {len(self.pairs)} 个识别词关系，预览前300项；重名/简称歧义 {ambiguous} 个，后续需人工审核；不合适行 {len(self.invalid)} 个。' + ('请先修正这些行：'+ '；'.join(f'第{line}行：{reason}' for line,reason in self.invalid[:5]) if self.invalid else ''))

    def commit(self):
        if self.invalid or not self.pairs:
            messagebox.showerror('未导入','名录有不合适行或没有可导入内容，请先修正。',parent=self.window)
            return
        try:
            added = import_pairs(self.project,self.pairs,self.path)
        except Exception as error:
            messagebox.showerror('导入失败',str(error),parent=self.window)
            return
        self.imported(f'企业名录已导入，新增 {added} 个识别词关系；请重新识别文件。')
        self.window.destroy()
