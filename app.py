import queue
import re
import json
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from pathlib import Path
import uuid
from tkinterdnd2 import COPY, REFUSE_DROP, TkinterDnD

from core import Candidate, Project, TAG, digest, scan, short_display
from files import excel_convert, export_file, records
import rules as rule_settings
from rule_editor import RuleEditor
from reports import write_report
import audit
from history_ui import HistoryDialog, RestoreDialog
from restoration import restore_text as audited_restore_text
from version import NAME, DISPLAY_VERSION
import help_ui
import desktop_ui


class App:
    def __init__(self, root):
        self.root, self.project = root, None
        self.paths, self.candidates, self.hashes = [], [], {}
        self.analysis_rules = None
        self.scan_failures = []
        self.batch_paths = ()
        self.batch_id = ''
        self.file_checks = {}
        self.last_operation_id = None
        self.last_report = None
        self.busy = False
        self.queue = queue.Queue()
        root.title(f'{NAME} · {DISPLAY_VERSION}')
        self.build_menu()
        desktop_ui.build_ui(self)
        from guide import Guide
        self.guide = Guide(self)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(150, self.poll)
        self.refresh()

    def close(self):
        if self.busy:
            messagebox.showinfo('正在处理', '请等待当前任务完成再关闭。')
            return
        if self.project:
            self.project.db.close()
        self.guide.cleanup()
        self.root.destroy()

    def select_rows(self, tree):
        tree.selection_set(tree.get_children())
        return 'break'

    def clear_search(self):
        self.search_text.set('')
        self.refresh()

    def toggle_all_reviews(self):
        rows = self.tree.get_children()
        if rows and set(rows) == set(self.tree.selection()):
            self.tree.selection_remove(rows)
        else:
            self.tree.selection_set(rows)
        self.context()

    def review_click(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == '#0':
            if row in self.tree.selection():
                self.tree.selection_remove(row)
            else:
                self.tree.selection_add(row)
            self.tree.focus(row)
            self.context()
            return 'break'

    def toggle_sidebar(self):
        if str(self.sidebar) in self.workspace.panes():
            self.workspace.forget(self.sidebar)
            self.sidebar_button.configure(text='展开文件栏')
        else:
            self.workspace.insert(0, self.sidebar, weight=0)
            self.sidebar_button.configure(text='收起文件栏')

    def project_info(self):
        self.need_project()
        help_ui.show_text(self.root, '当前客户项目', str(self.project.path.resolve()) + '\n规则模板：' + self.project.rules['template'])

    def build_menu(self):
        self.menubar = tk.Menu(self.root)
        self.menus = {}
        groups = [
            ('客户项目', [('新建项目', self.create), ('打开项目', self.open), ('打开项目所在文件夹', self.open_project_folder), ('退出', self.close)]),
            ('脱敏', [('导入文件并识别', self.analyze), ('导出脱敏副本', self.export)]),
            ('还原', [('还原文件', self.restore), ('还原文字', self.focus_restore_text)]),
            ('记录', [('操作历史', self.history), ('查看本次报告', self.open_report), ('溯源查询', self.trace)]),
            ('设置', [('规则设置', self.settings)]),
            ('工具', [('导入企业名录（可选）', self.import_library), ('清空企业名录（保留映射）', self.clear_library), ('转换旧版 XLS', self.convert)]),
            ('帮助', [('快速入门', lambda: help_ui.document(self.root, '快速入门', 'QUICKSTART.txt')),
                     ('使用说明', lambda: help_ui.document(self.root, '使用说明', 'README.txt')),
                     ('使用须知与免责声明', lambda: help_ui.document(self.root, '使用须知与免责声明', 'USAGE_NOTICE.md')),
                     ('更新说明', lambda: help_ui.document(self.root, '更新说明', 'CHANGELOG.txt')),
                     ('联系我们', lambda: help_ui.contact(self.root)),
                     ('开源许可', lambda: help_ui.document(self.root, '开源组件与许可', 'THIRD_PARTY_NOTICES.txt')),
                     ('关于软件', lambda: help_ui.about(self.root))]),
        ]
        for title, commands in groups:
            menu = tk.Menu(self.menubar, tearoff=False)
            for label, action in commands:
                menu.add_command(label=label, command=lambda f=action: self.run(f))
            if title in ('客户项目', '工具', '帮助'):
                self.menubar.add_cascade(label=title, menu=menu)
            self.menus[title] = menu
        self.root.configure(menu=self.menubar)

    def open_project_folder(self):
        self.need_project()
        os.startfile(str(self.project.path.resolve().parent))

    def import_library(self):
        self.need_project()
        from company_library import LibraryDialog
        path = filedialog.askopenfilename(title='选择可选企业名录', filetypes=[('企业名录','*.xlsx *.csv *.txt')])
        if path:
            def imported(message):
                self.clear_batch()
                self.status.set(message)
            LibraryDialog(self.root, self.project, path, imported)

    def clear_library(self):
        self.need_project()
        if messagebox.askyesno('清空当前项目名录', '仅清空导入的企业名录，已经确认的代号映射和历史记录保留。当前批次需重新识别，是否继续？'):
            from company_library import clear_library
            count = clear_library(self.project)
            self.clear_batch()
            self.status.set(f'已清空 {count} 个名录关系；既有映射保留。')

    def focus_restore_text(self):
        self.pages.select(self.restore_page)
        self.text.focus_set()
        self.status.set('请在下方粘贴 AI 返回文字，再点击“还原上方文本”；此操作会记录历史。')

    def run(self, action):
        if self.busy:
            return
        try:
            action()
        except Exception as error:
            messagebox.showerror('未完成', str(error))

    def need_project(self):
        if not self.project:
            raise ValueError('请先新建或打开客户项目。')

    def sync_profile(self):
        if not self.project:
            return
        config = self.project.rules
        scene = config['template']
        job = rule_settings.occupation(scene)
        self.selectors['场景'].configure(values=rule_settings.OCCUPATIONS[job])
        for key, value in [('职业', job), ('场景', scene), ('强度', rule_settings.strength(config))]:
            self.selectors[key].set(value)
            self.selectors[key].configure(state='disabled' if self.busy else 'readonly')

    def change_profile(self, key):
        self.need_project()
        config = self.project.rules
        scene = self.selectors['场景'].get()
        level = self.selectors['强度'].get()
        if key == '职业':
            job = self.selectors[key].get()
            if job == rule_settings.occupation(config['template']):
                return
            scene = rule_settings.OCCUPATIONS[job][0]
            if job == '法律':
                level = '加强脱敏'
        updated = rule_settings.switch(config, scene, level)
        if updated == config:
            return
        paths = self.batch_paths
        try:
            if paths and self.candidates and not messagebox.askyesno('切换项目规则', '切换后将重新识别本批文件，未导出的审核选择会重置。继续吗？'):
                return
            self.project.set_rules(updated)
        finally:
            self.sync_profile()
        self.clear_batch()
        self.status.set('已保存至当前项目。旧代号固定，若需全部使用新强度，请新建项目。')
        if paths:
            self.analyze(paths)

    def background(self, job, done):
        self.busy = True
        self.sync_profile()
        for button in self.buttons:
            button.configure(state='disabled')

        def worker():
            try:
                self.queue.put((done, job(), None))
            except Exception as error:
                self.queue.put((done, None, error))
        if self.guide.active:
            self.guide.wait()
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            done, result, error = self.queue.get_nowait()
            self.busy = False
            self.sync_profile()
            for button in self.buttons:
                button.configure(state='normal')
            if self.guide.active:
                self.guide.stop_wait()
            if error:
                if self.guide.active and not self.guide.reviewing and not self.guide.demo:
                    self.guide.home()
                self.status.set('操作未完成，请检查错误信息。')
                messagebox.showerror('未完成', str(error))
            else:
                self.run(lambda: done(result))
            self.update_export_state()
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def update_export_state(self):
        pending = sum(not c.approved for c in self.candidates)
        ready = bool(self.paths) and self.project is not None and self.analysis_rules == rule_settings.fingerprint(self.project.rules)
        self.export_button.configure(state='normal' if ready and not pending and not self.busy else 'disabled')
        self.export_hint.set(f'还有 {pending} 项待审核' if pending else '识别项审核完成，可导出复核' if ready else '请先导入文件并识别')
        if ready and not pending and any(Path(p).suffix.lower() in ('.pdf','.png','.jpg','.jpeg') for p in self.paths):
            self.export_hint.set('识别项已审核；图片/PDF还需逐页复核')

    def clear_batch(self):
        self.search_text.set('')
        self.paths, self.candidates, self.hashes = [], [], {}
        self.batch_paths, self.scan_failures = (), []
        self.analysis_rules, self.last_report, self.output_folder = None, None, None
        self.batch_id, self.last_operation_id = '', None
        self.refresh()
        self.detail_text('本批次已清空；原文件、项目映射及既有历史记录保留。')
        self.status.set('本批次已清空，可重新导入。')

    def remove_files(self):
        removed = {self.batch_paths[int(i)] for i in self.file_tree.selection()}
        if not removed:
            raise ValueError('请先在文件列表选中要移除的文件。')
        remaining = tuple(p for p in self.batch_paths if p not in removed)
        self.clear_batch()
        if remaining:
            self.analyze(remaining)

    def open_output_folder(self):
        if not self.output_folder or not Path(self.output_folder).is_dir():
            raise ValueError('本次尚无输出文件夹。')
        os.startfile(str(self.output_folder))

    def select(self, path):
        self.search_text.set('')
        project = Project(path)
        if self.project:
            self.project.db.close()
        self.project = project
        self.paths, self.candidates, self.hashes = [], [], {}
        self.analysis_rules, self.scan_failures, self.last_report = None, [], None
        self.batch_paths = ()
        self.batch_id, self.last_operation_id = '', None
        self.output_folder = None
        self.project_label.set(project.path.stem)
        self.guide.reset()
        self.sync_profile()
        self.refresh()
        self.status.set('当前客户项目：' + Path(path).name)

    def create(self):
        path = filedialog.asksaveasfilename(title='新建客户 · 用客户简称保存还原记录，勿与脱敏副本一同分享', defaultextension='.db', filetypes=[('本地映射库', '*.db')])
        if path:
            if Path(path).exists():
                raise ValueError('新项目请使用尚不存在的文件名。')
            self.select(path)

    def open(self):
        path = filedialog.askopenfilename(filetypes=[('本地映射库', '*.db')])
        if path:
            self.select(path)

    def on_drop(self, event):
        if self.busy:
            return REFUSE_DROP
        try:
            # Windows provides a Tcl list; splitting on spaces corrupts valid file paths.
            paths = self.root.tk.splitlist(event.data)
            if not paths:
                return REFUSE_DROP
            self.analyze(paths)
        except Exception as error:
            messagebox.showerror('无法导入拖入的文件', str(error))
            return REFUSE_DROP
        return COPY

    def pick_files(self):
        return filedialog.askopenfilenames(parent=self.root, title='选择要脱敏的文件（可多选）',
            filetypes=[('支持的文件', '*.xlsx *.csv *.txt *.pdf *.png *.jpg *.jpeg'), ('所有文件', '*.*')])

    def analyze(self, paths=None):
        self.need_project()
        self.project.reload_rules()
        self.sync_profile()
        if paths is None:
            paths = self.pick_files()
        if not paths:
            return
        paths = tuple(dict.fromkeys(str(Path(path).resolve()) for path in paths))
        invalid = [path for path in paths if not Path(path).is_file() or Path(path).suffix.lower() not in ('.xlsx', '.csv', '.txt', '.pdf', '.png', '.jpg', '.jpeg')]
        if invalid:
            raise ValueError('请导入 XLSX / CSV / TXT / PDF / PNG / JPG，暂不接收文件夹或其他格式：\n' + '\n'.join(invalid))
        self.guide.reset()
        self.paths, self.candidates, self.hashes = [], [], {}
        self.scan_failures = []
        self.file_checks = {}
        self.batch_paths = paths
        self.batch_id = uuid.uuid4().hex
        self.review_filter.set('待审核')
        self.search_text.set('')
        self.last_report, self.output_folder = None, None
        self.pages.select(self.mask_page)
        batch_id = self.batch_id
        self.analysis_rules = rule_settings.fingerprint(self.project.rules)
        expected_rules = self.analysis_rules
        self.refresh()
        self.status.set('正在自动识别；首次加载本地中文模型需要一些时间……' if self.project.rules['ner_enabled'] else '正在按规则识别（中文模型已关闭）……')
        project_path = self.project.path

        def job():
            project = Project(project_path)
            try:
                if rule_settings.fingerprint(project.rules) != expected_rules:
                    raise ValueError('规则已变化，请重新识别。')
                hashes, all_records, accepted, failures, scans = {}, [], [], [], []
                checks = {}
                for index, path in enumerate(paths, 1):
                    operation = audit.Operation(project, 'scan_file', source=path, batch_id=batch_id)
                    original_hash = ''
                    try:
                        original_hash = digest(path)
                        file_records = list(records(path, project.rules, project))
                        from validation import workbook_privacy
                        filename = Path(path).stem
                        flagged = any(pattern.search(filename) for pattern in (rule_settings.EMAIL, rule_settings.PHONE, rule_settings.ADDRESS)) or re.search(r'公司|事务所|合伙企业|\d{15,}', filename)
                        checks[path] = {'scene': rule_settings.suggest_scene(path, file_records),
                                        'filename_check': ('原文件名疑含敏感信息。' if flagged else '请人工检查原文件名。') + '导出将使用随机文件名。'}
                        if Path(path).suffix.lower() == '.xlsx':
                            checks[path]['workbook'] = workbook_privacy(path)
                        hashes[str(Path(path).resolve())] = original_hash
                        all_records.extend(file_records)
                        accepted.append(path)
                        scans.append((path, original_hash, operation))
                    except Exception as error:
                        operation.finish('failed', '文件未检查成功，未脱敏', {'error': str(error), 'source_hash': original_hash})
                        failures.append({'input_index': index, 'source': path, 'status': 'not_checked', 'error': str(error), 'operation_id': operation.id})
                try:
                    findings = scan(project, all_records)
                    for item in findings:
                        if any(Path(e[0]).suffix.lower() in ('.pdf', '.png', '.jpg', '.jpeg') for e in item.evidence):
                            item.approved = False
                            item.reason = 'OCR 候选，需核对文字及遮盖区域；' + item.reason
                except Exception as error:
                    for path, original_hash, operation in scans:
                        operation.finish('failed', '联合识别未完成，未脱敏', {'error': str(error), 'source_hash': original_hash})
                    raise
                for path, original_hash, operation in scans:
                    count = 0
                    for item in findings:
                        for evidence_source, location, context in item.evidence:
                            if evidence_source == path:
                                operation.item(location, item.original, item.replacement, item.kind, action='candidate', context=context)
                                count += 1
                    operation.finish('succeeded', '识别候选已记录；建议代号未必已确认，尚未脱敏',
                                     {'source_hash': original_hash, 'candidate_occurrences': count, 'model_inference_requested': project.rules['ner_enabled'], 'inference_scope': '批次合并推理'})
                report = write_report(project, failures + [{'input_index': i, 'source': path, 'status': 'scanned_not_exported', **checks[path]} for i, path in enumerate(paths, 1) if path in accepted], findings, 'scan', batch_id)
                return findings, hashes, tuple(accepted), failures, report, checks
            finally:
                project.db.close()

        def done(result):
            self.candidates, self.hashes, self.paths, self.scan_failures, self.last_report, self.file_checks = result
            self.refresh()
            if self.scan_failures:
                self.detail_text('\n'.join(f'文件{r["input_index"]}无法检查：{r["error"]}' for r in self.scan_failures))
            scenes = {self.file_checks[path]['scene'] for path in self.paths}
            suggestion = next(iter(scenes)) if len(scenes) == 1 else '综合财税'
            hint = f' 建议模板：{suggestion}（可在规则设置中选择）。' if scenes else ''
            self.status.set(f'识别完成：{len(self.paths)}个文件可处理，{len(self.scan_failures)}个无法检查，{sum(not c.approved for c in self.candidates)}项待审核。' + hint)
            if self.guide.active:
                self.guide.review()
        self.background(job, done)

    def refresh(self):
        previous = self.tree.selection()
        anchor = int(previous[0]) if previous else 0
        self.tree.delete(*self.tree.get_children())
        counts = dict.fromkeys(('待审核', '已确认', '已排除', '全部'), 0)
        for i, item in enumerate(self.candidates):
            state = '已排除' if item.approved and not item.replacement else '已确认' if item.approved else '待审核'
            counts[state] += 1
            counts['全部'] += 1
            query = self.search_text.get().strip().casefold()
            display = short_display(item.replacement)
            if self.review_filter.get() in ('全部', state) and (not query or query in (item.original + ' ' + item.replacement + ' ' + display).casefold()):
                self.tree.insert('', 'end', iid=str(i), text='☐', values=(state, item.kind, item.original, display, len(item.evidence), item.reason, Path(item.evidence[0][0]).name if item.evidence else '人工补充'), tags=(state,))
        for label, button in self.filter_buttons.items():
            button.configure(text=f'{label}（{counts[label]}）')
        children = self.tree.get_children()
        if children:
            next_id = next((i for i in children if int(i) >= anchor), children[-1])
            self.tree.selection_set(next_id)
            self.tree.see(next_id)
        self.context()
        if self.guide.reviewing:
            self.guide.fill()
        self.file_tree.delete(*self.file_tree.get_children())
        errors = {f['source']: f['error'] for f in self.scan_failures}
        for i, path in enumerate(self.batch_paths):
            failed = path in errors
            state = '失败' if failed else '已识别' if path in self.paths else '待识别/识别中'
            self.file_tree.insert('', 'end', iid=str(i), values=(Path(path).name, state), tags=('failed',) if failed else ())
        self.file_selection_label.set('已选 0 个文件 · Ctrl/Shift 多选')
        self.file_count_label.set(f'本批次文件 {len(self.batch_paths)}')
        self.remove_button.configure(text='移除选中 0 个文件')
        self.update_export_state()
        if self.candidates:
            pending = sum(not item.approved for item in self.candidates)
            self.status.set(f'共 {len(self.candidates)} 项，待审核 {pending} 项；请核对后导出。')

    def selected(self):
        if self.guide.reviewing:
            return self.guide.selection()
        return [self.candidates[int(i)] for i in self.tree.selection()]

    def detail_text(self, text):
        desktop_ui.render_inspector(self, [])
        self.inspector_count.set('操作结果 / 文件详情')
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('1.0', text)
        self.detail.configure(state='disabled')

    def context(self):
        items = self.selected()
        selected_ids = set(self.tree.selection())
        for row in self.tree.get_children():
            self.tree.item(row, text='☑' if row in selected_ids else '☐')
        self.tree.heading('#0', text='☑' if selected_ids and selected_ids == set(self.tree.get_children()) else '☐')
        self.review_selection_label.set(f'已选 {len(items)} 项')
        self.review_buttons['接受选中项'].configure(text=f'接受选中 {len(items)} 项')
        self.review_buttons['排除选中项'].configure(text=f'排除选中 {len(items)} 项')
        desktop_ui.render_inspector(self, items)

    def file_context(self):
        count = len(self.file_tree.selection())
        self.file_selection_label.set(f'已选 {count} 个文件 · Ctrl/Shift 多选')
        self.remove_button.configure(text=f'移除选中 {count} 个文件')
        if not count:
            return
        errors = {f['source']: f['error'] for f in self.scan_failures}
        messages = []
        for i in self.file_tree.selection():
            path = self.batch_paths[int(i)]
            check = self.file_checks.get(path, {})
            message = errors.get(path, '文件保留在本机；移除不会删除原文件。')
            if check and path not in errors:
                message += f"\n建议模板：{check['scene']}\n{check['filename_check']}"
                if check.get('workbook'):
                    message += f"\n文件属性及批注作者 {len(check['workbook']['attributes'])} 项，详见本次报告。"
            messages.append(path + '\n' + message)
        self.detail_text('\n\n'.join(messages))

    def accept(self):
        selected = self.selected()
        for item in selected:
            if not item.replacement:
                raise ValueError('此项替换值为空，请先修改。')
        if selected:
            self.last_operation_id = audit.review(self.project, selected, 'accept', self.batch_id)
        for item in selected:
            item.approved = True
            if not item.reason.startswith('人工已审核；'):
                item.reason = '人工已审核；' + item.reason.replace('；未经人工逐项核对。', '。')
        self.refresh()

    def exclude(self):
        if self.selected() and messagebox.askyesno('排除识别项', '本批次中这些相同原值将保留原文（不只当前单元格）；已确认的更长名称仍正常替换。确定无需脱敏？'):
            self.last_operation_id = audit.review(self.project, self.selected(), 'exclude', self.batch_id)
            for item in self.selected():
                item.replacement, item.approved = '', True
            self.refresh()

    def edit(self):
        items = self.selected()
        if len(items) != 1:
            raise ValueError('请选择一项修改。')
        item = items[0]
        kind = simpledialog.askstring('类型', '请输入：' + ' / '.join(self.project.rules['enabled']), initialvalue=item.kind)
        if kind is None:
            return
        if kind not in self.project.rules['enabled']:
            raise ValueError('类型不正确。')
        original = simpledialog.askstring('原值边界', '确认要替换的原始内容（可修正提取边界）', initialvalue=item.original)
        if not original:
            return
        self.project.validate_source(original, item.evidence)
        new = simpledialog.askstring('替换值', '修改替换值；保留唯一编号，以便还原。', initialvalue=item.replacement)
        if not new:
            return
        if not any(m['kind'] == kind for m in TAG.finditer(new)):
            raise ValueError('替换值需保留类型和唯一编号。')
        operation = audit.Operation(self.project, 'review', batch_id=self.batch_id)
        operation.item('审核列表', json.dumps({'kind': item.kind, 'original': item.original, 'replacement': item.replacement}, ensure_ascii=False),
                       json.dumps({'kind': kind, 'original': original, 'replacement': new}, ensure_ascii=False), kind, action='edit')
        operation.finish('succeeded', '审核项修改已记录，不代表文件已处理')
        self.last_operation_id = operation.id
        item.kind, item.original, item.replacement, item.approved = kind, original, new, False
        item.reason = '修改后待重新审核；' + item.reason.removeprefix('人工已审核；')
        self.refresh()

    def add(self):
        self.need_project()
        original = simpledialog.askstring('补充遗漏', '输入漏识别的完整公司名，或带标签号码（例如：账号：123456）')
        if original:
            added = scan(self.project, [('人工补充', '手工', original, '')])
            if not added:
                if '企业' not in self.project.rules['enabled']:
                    raise ValueError('未识别到启用类型；如需补充公司名，请先启用企业规则。')
                # Plain aliases may not have a legal-company suffix.
                added = [Candidate('企业', original, reason='人工补充，请修改替换值后确认。')]
            existing = {(c.kind, c.original) for c in self.candidates}
            inserted = []
            for item in added:
                if (item.kind, item.original) in existing:
                    continue
                used = [int(m['id']) for c in self.candidates for m in TAG.finditer(c.replacement) if m['kind'] == item.kind]
                ident = max([self.project.next_id(item.kind) - 1] + used) + 1
                item.replacement = self.project.render(item.original, item.kind, ident)
                self.candidates.append(item)
                inserted.append(item)
            if inserted:
                self.last_operation_id = audit.review(self.project, inserted, 'add', self.batch_id)
            self.refresh()

    def export(self):
        self.need_project()
        self.project.reload_rules()
        if self.analysis_rules != rule_settings.fingerprint(self.project.rules):
            raise ValueError('规则已变化，请重新识别并审核后导出。')
        if not self.paths:
            raise ValueError('请先选择文件并自动识别。')
        if any(not c.approved for c in self.candidates):
            raise ValueError('请先处理全部待审核项目。')
        from visual_files import EXTENSIONS, cached, preview_plan, signature
        for path in self.paths:
            if Path(path).suffix.lower() in EXTENSIONS:
                document = cached(self.project,path)
                if not document:
                    raise ValueError('缺少图片/PDF识别记录，请重新导入。')
                for i,(page,regions) in enumerate(zip(document['pages'],preview_plan(self.project,path,document,self.candidates)),1):
                    if page['reviewed'] != signature(regions):
                        raise ValueError(f'{Path(path).name} 第{i}页未复核或内容已变化，请点击“图片/PDF 逐页复核”。')
        if not self.candidates and not messagebox.askyesno('零命中', '没有发现敏感项，不代表文件已安全。确认仍要导出副本？'):
            return
        folder = self.guide.demo_folder() or filedialog.askdirectory(title='选择脱敏文件保存目录（勿上传映射库）')
        if not folder:
            return
        for path, old_hash in self.hashes.items():
            if digest(path) != old_hash:
                raise ValueError('源文件在审核期间发生变化，请重新识别。')
        self.project.save_review(self.candidates, self.batch_id)
        self.file_job(self.paths, folder, False)

    def review_visual(self):
        self.need_project()
        from visual_ui import VisualReview
        from visual_files import EXTENSIONS
        paths = [p for p in self.paths if Path(p).suffix.lower() in EXTENSIONS]
        if not paths:
            raise ValueError('请先导入并识别 PDF / PNG / JPG 文件。')
        VisualReview(self, paths)

    def restore(self):
        self.need_project()
        paths = filedialog.askopenfilenames(filetypes=[('待还原文件', '*.xlsx *.csv *.txt *.pdf *.png *.jpg *.jpeg')])
        if not paths:
            return
        folder = filedialog.askdirectory(title='选择还原文件保存目录')
        if folder:
            RestoreDialog(self.root, self.project, paths, lambda references: self.run(lambda: self.file_job(paths, folder, True, references)))

    def file_job(self, paths, folder, reverse, references=None):
        project_path = self.project.path
        hashes = dict(self.hashes) if not reverse else {}
        candidates = list(self.candidates) if not reverse else []
        scan_failures = list(self.scan_failures) if not reverse else []
        batch_paths = tuple(self.batch_paths)
        batch_id = uuid.uuid4().hex if reverse else self.batch_id
        expected_rules = self.analysis_rules
        self.status.set('正在还原……' if reverse else '正在导出脱敏副本……')

        def job():
            project = Project(project_path)
            project.set_exclusions(candidates)
            messages = []
            file_results = scan_failures
            try:
                if not reverse and rule_settings.fingerprint(project.rules) != expected_rules:
                    raise ValueError('规则在导出前发生变化，请重新识别。')
                for i, path in enumerate(paths, 1):
                    input_index = batch_paths.index(path) + 1 if not reverse and path in batch_paths else i
                    source_info = {'input_index': input_index, 'source': str(path)}
                    target = Path(folder) / f'{"还原" if reverse else "脱敏"}_{uuid.uuid4().hex[:12]}{Path(path).suffix.lower()}'
                    try:
                        details = {}
                        export_file(project, path, target, reverse=reverse, expected_hash=hashes.get(str(Path(path).resolve())), details=details,
                                    reference=(references or {}).get(str(Path(path).resolve())), batch_id=batch_id)
                        label = details['comparison']['label'] if reverse else details['privacy']['summary']
                        messages.append(f'文件{input_index}：{target.name}（变更明细{details["change_items"]}条，部件恢复{details["part_restorations"]}项）\n{label}')
                        file_results.append({**source_info, 'output': target.name, 'status': details['history_status'], **details})
                    except Exception as error:
                        messages.append(f'文件{input_index}失败：{error}')
                        file_results.append({**source_info, 'output': target.name, 'status': 'failed_no_final_output', 'error': str(error), **details})
                report = write_report(project, file_results, candidates, 'restore' if reverse else 'mask', batch_id)
                return messages, report, file_results
            finally:
                project.db.close()

        def done(result):
            messages, self.last_report, results = result
            self.output_folder = Path(folder)
            self.pages.select(self.mask_page)
            summary = '\n'.join(messages) + '\n本地处理报告：' + str(self.last_report)
            if not reverse:
                from usage_notice import EXPORT_REMINDER
                summary += '\n' + EXPORT_REMINDER
            self.detail_text(summary)
            if self.guide.active:
                self.guide.result(messages, results, reverse)
            self.status.set('本批次处理结束。点击“本次报告”查看每个文件的校验结果和隐私提示。' if not reverse else '本批次处理结束，成功与失败结果见下方；请复核后使用。')
        self.background(job, done)

    def settings(self):
        self.need_project()

        def saved(message):
            self.paths, self.candidates, self.hashes = [], [], {}
            self.analysis_rules, self.scan_failures = None, []
            self.batch_paths = ()
            self.batch_id = ''
            self.last_report, self.output_folder = None, None
            self.project_label.set(self.project.path.stem)
            self.sync_profile()
            self.refresh()
            self.status.set(message)
            if self.guide.active:
                self.guide.reset()
                self.guide.home()
        RuleEditor(self.root, self.project, saved)

    def open_report(self):
        if not self.last_report or not Path(self.last_report).is_file():
            raise ValueError('本次尚未生成报告。')
        from reports import readable_report
        if json.loads(self.last_report.read_text(encoding='utf-8'))['operation'] in ('scan', 'mask'):
            help_ui.show_text(self.root, '本次报告 · 文件隐私与复核', readable_report(self.last_report))
        else:
            os.startfile(self.last_report)

    def restore_text(self):
        self.need_project()
        try:
            text, hits, operation_id = audited_restore_text(self.project, self.text.get('1.0', 'end-1c'))
        except Exception:
            self.status.set('本次文字还原失败，窗口内容保持原样；失败原因可在历史记录中查询。')
            raise
        self.last_operation_id = operation_id
        self.text.delete('1.0', 'end')
        self.text.insert('1.0', text)
        self.status.set(f'已还原 {hits} 处，代号及其余文字核对通过；未比原文。日志见历史记录。')

    def history(self):
        self.need_project()
        HistoryDialog(self.root, self.project)

    def trace(self):
        self.need_project()
        query = simpledialog.askstring('溯源查询', '输入原值、替换值或编号片段')
        if query:
            self.detail_text('\n'.join(' | '.join('' if v is None else str(v) for v in row) for row in self.project.trace(query)) or '没有匹配记录。')

    def convert(self):
        source = filedialog.askopenfilename(filetypes=[('旧版 Excel', '*.xls')])
        if not source:
            return
        target = filedialog.asksaveasfilename(defaultextension='.xlsx', filetypes=[('新版 Excel', '*.xlsx')])
        if target:
            self.background(lambda: excel_convert(source, target), lambda result: self.status.set('转换结束，请选择生成的 XLSX 执行识别。'))


if __name__ == '__main__':
    import sys
    root = TkinterDnD.Tk()
    app = App(root)
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        import tempfile
        root.withdraw()
        root.update_idletasks()
        assert DISPLAY_VERSION in root.title()
        assert list(app.menus) == ['客户项目', '脱敏', '还原', '记录', '设置', '工具', '帮助']
        for filename in ('QUICKSTART.txt', 'README.txt', 'CHANGELOG.txt', 'THIRD_PARTY_NOTICES.txt'):
            help_window = help_ui.document(root, filename, filename)
            root.update_idletasks()
            help_window.destroy()
        help_ui.about(root).destroy()
        help_ui.contact(root).destroy()
        with tempfile.TemporaryDirectory() as folder:
            from test_rules import test_finance
            test_finance(Path(folder))
            project = Project(Path(folder) / 'test.db')
            project.set_rules(rule_settings.preset())
            items = scan(project, [('self-test', 'cell', '河北雄峰科技有限公司', '')])
            project.save_review(items, 'self-test')
            result, hits = project.substitute('河北雄峰科技有限公司')
            assert hits == 1 and 'XF' in result
            assert project.substitute(result, reverse=True)[0] == '河北雄峰科技有限公司'
            dialog = RuleEditor(root, project, lambda message: None)
            assert dialog.collect() == project.rules
            dialog.window.destroy()
            source = Path(folder) / 'self-test.csv'
            source.write_text('公司名称,银行账号,金额\n河北雄峰科技有限公司,123456,123456\n', encoding='utf-8')
            candidates = scan(project, records(source, project.rules))
            for item in candidates:
                item.approved = True
            project.save_review(candidates, 'self-test-file')
            details = {}
            export_file(project, source, Path(folder) / 'masked.csv', details=details)
            assert details['validation']['status'] == 'passed'
            assert write_report(project, [details], candidates, 'self-test').is_file()
            restored_details = {}
            export_file(project, Path(folder) / 'masked.csv', Path(folder) / 'restored.csv', reverse=True, details=restored_details)
            assert restored_details['comparison']['status'] == 'exact_match'
            assert digest(source) == digest(Path(folder) / 'restored.csv')
            text_token = project.substitute('河北雄峰科技有限公司')[0]
            restored_text, _, text_operation = audited_restore_text(project, '分析：' + text_token)
            assert '河北雄峰科技有限公司' in restored_text
            assert audit.detail(project, text_operation)[1]
            history = HistoryDialog(root, project)
            assert history.operations.get_children()
            history.window.destroy()
            from company_library import prepare, import_pairs, LibraryDialog
            config = dict(project.rules)
            config['ner_enabled'] = False
            project.set_rules(config)
            library_file = Path(folder) / 'library.csv'
            library_file.write_text('公司全称,简称\n河北名录示例科技有限公司,示库\n', encoding='utf-8')
            pairs, invalid = prepare([['公司全称', '简称'], ['河北名录示例科技有限公司', '示库']], 0, 1)
            assert not invalid and import_pairs(project, pairs, library_file) == 2
            listed = scan(project, [('self-test', 'A1', '支付示库货款', '摘要')])
            assert any(c.original == '示库' and not c.approved for c in listed)
            assert not any(c.original == '示库' for c in scan(project, [('self-test', 'A2', '北京示库科技有限公司', '公司名称')]))
            library_dialog = LibraryDialog(root, project, library_file, lambda message: None)
            assert library_dialog.pairs
            library_dialog.window.destroy()
            project.db.close()
        from test_guide import check
        with tempfile.TemporaryDirectory() as folder:
            check(app, Path(folder))
        from test_visual import test as test_visual
        test_visual()
        from test_company_noise import test as test_company_noise
        test_company_noise()
        from test_usage_notice import test as test_usage_notice
        test_usage_notice()
        Path(sys.argv[2]).write_text('PASS: guided demo, text masking, project isolation, payroll value protection, finance templates and privacy reports, desktop menus, offline help, Chinese model, verified export/restore/audit, real local OCR, image pixel preservation, raster PDF, visual restoration guards', encoding='utf-8')
        root.destroy()
    else:
        app.guide.startup()
        root.mainloop()
