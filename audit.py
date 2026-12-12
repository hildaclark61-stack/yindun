"""Local operation history; ordinary SQLite records, not a tamper-proof audit trail."""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
import rules
import chinese_ner
import admin_regions
from version import VERSION

LABELS = {'scan_file': '文件识别', 'mask_file': '文件脱敏', 'restore_file': '文件还原', 'mask_text': '文字脱敏', 'restore_text': '文字还原', 'review': '审核记录', 'legacy_report': '旧版报告', 'library_import': '企业名录导入'}
STATUS_LABELS = {'running': '进行中/可能中断', 'succeeded': '完成', 'unverified': '未确认与脱敏前原件一致', 'with_differences': '发现差异，待复核', 'failed': '失败', 'legacy': '旧报告，明细不完整'}


def now():
    return datetime.now(timezone.utc).isoformat()


def text_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def initialize(project):
    project.db.executescript('''
        CREATE TABLE IF NOT EXISTS operations (
            id TEXT PRIMARY KEY, started TEXT NOT NULL, finished TEXT,
            action TEXT NOT NULL, batch_id TEXT, source TEXT, target TEXT,
            source_hash TEXT, target_hash TEXT, status TEXT NOT NULL,
            verification TEXT, details TEXT NOT NULL, rules_snapshot TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS operation_items (
            id INTEGER PRIMARY KEY, operation_id TEXT NOT NULL, action TEXT NOT NULL,
            location TEXT, kind TEXT, before_text TEXT, after_text TEXT,
            before_type TEXT, after_type TEXT, context TEXT,
            start_position INTEGER, end_position INTEGER, applied INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS operation_time ON operations(started);
        CREATE INDEX IF NOT EXISTS operation_item_owner ON operation_items(operation_id);
    ''')


class Operation:
    def __init__(self, project, action, source='', target='', source_hash='', batch_id=''):
        self.project, self.action = project, action
        self.source_hash = source_hash
        self.id, self.buffer = uuid.uuid4().hex, []
        with project.db:
            project.db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (self.id, now(), None, action, batch_id, str(source), str(target), source_hash, '', 'running', '', json.dumps({'software_version': VERSION}), json.dumps(project.rules, ensure_ascii=False)))

    def item(self, location, before, after, kind='', action=None, context='', start=None, end=None):
        action = action or ('restore' if self.action.startswith('restore') else 'replace')
        self.buffer.append((self.id, action, location, kind,
                            '' if before is None else str(before), '' if after is None else str(after),
                            type(before).__name__, type(after).__name__, context, start, end))
        if len(self.buffer) >= 500:
            self.flush()

    def callback(self, location):
        def record(change):
            self.item(location, change['before'], change['after'], change['kind'],
                      action='unresolved' if change.get('unresolved') else None,
                      context=change['context'], start=change['start'], end=change['end'])
        return record

    def flush(self):
        if self.buffer:
            with self.project.db:
                self.project.db.executemany('''INSERT INTO operation_items
                    (operation_id,action,location,kind,before_text,after_text,before_type,after_type,context,start_position,end_position)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)''', self.buffer)
            self.buffer.clear()

    def finish(self, status, verification, details=None, target_hash=''):
        self.flush()
        counts = dict(self.project.db.execute('SELECT action,count(*) FROM operation_items WHERE operation_id=? GROUP BY action', (self.id,)))
        change_items = sum(counts.get(action, 0) for action in ('replace', 'restore', 'restore_from_original', 'formula_replace', 'formula_restore'))
        statistics = {'item_counts': counts, 'change_items': change_items,
                      'part_restorations': counts.get('restore_part_from_original', 0), 'changes_confirmed': bool(change_items and status in ('succeeded', 'unverified', 'with_differences'))}
        details = {'software_version': VERSION, 'rules_fingerprint': rules.fingerprint(self.project.rules), 'administrative_regions': admin_regions.description(), 'chinese_model_configuration': chinese_ner.description(self.project.rules['ner_enabled']), **(details or {}), **statistics}
        self.source_hash = details.get('source_hash', self.source_hash)
        with self.project.db:
            self.project.db.execute('UPDATE operations SET finished=?,status=?,verification=?,details=?,target_hash=?,source_hash=? WHERE id=?',
                (now(), status, verification, json.dumps(details, ensure_ascii=False, default=str), target_hash, self.source_hash, self.id))
            if status in ('succeeded', 'unverified', 'with_differences'):
                self.project.db.execute("UPDATE operation_items SET applied=1 WHERE operation_id=? AND action NOT IN ('difference','unresolved','candidate')", (self.id,))
        return statistics


def review(project, candidates, decision, batch_id=''):
    operation = Operation(project, 'review', batch_id=batch_id)
    for item in candidates:
        for source, location, context in item.evidence or [('', '人工补充', '')]:
            item_action = ('exclude' if not item.replacement else 'confirm_for_export') if decision == 'export_review' else decision
            operation.item(f'{source} | {location}', item.original, '' if decision == 'exclude' else item.replacement, item.kind,
                           action=item_action, context=context)
    operation.finish('succeeded', '审核决定已记录，不代表文件已完成处理', {'decision': decision, 'items': len(candidates)})
    return operation.id


def search(project, keyword='', action='', status='', offset=0, limit=100):
    conditions, params = [], []
    if keyword:
        conditions.append('''(instr(o.source,?) OR instr(o.target,?) OR instr(o.started,?) OR instr(o.id,?)
            OR EXISTS (SELECT 1 FROM operation_items i WHERE i.operation_id=o.id AND (instr(i.before_text,?) OR instr(i.after_text,?) OR instr(i.context,?) OR instr(i.location,?))))''')
        params.extend([keyword] * 8)
    for name, value in [('action', action), ('status', status)]:
        if value:
            conditions.append('o.' + name + '=?')
            params.append(value)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    return project.db.execute('''SELECT o.id,o.started,o.action,o.status,o.verification,o.source,o.target,
        (SELECT count(*) FROM operation_items i WHERE i.operation_id=o.id) FROM operations o''' + where + ' ORDER BY o.started DESC,o.rowid DESC LIMIT ? OFFSET ?', params + [limit, offset]).fetchall()


def detail(project, operation_id, action='', offset=0, limit=300):
    row = project.db.execute('SELECT * FROM operations WHERE id=?', (operation_id,)).fetchone()
    if not row:
        raise ValueError('未找到该操作记录。')
    keys = ('id', 'started', 'finished', 'action', 'batch_id', 'source', 'target', 'source_hash', 'target_hash', 'status', 'verification', 'details', 'rules_snapshot')
    operation = dict(zip(keys, row))
    operation['details'] = json.loads(operation['details'])
    operation['rules_snapshot'] = json.loads(operation['rules_snapshot'])
    where, params = 'operation_id=?', [operation_id]
    if action:
        where += ' AND action=?'
        params.append(action)
    rows = project.db.execute('''SELECT action,location,kind,before_text,after_text,before_type,after_type,context,start_position,end_position,applied
        FROM operation_items WHERE ''' + where + ' ORDER BY id LIMIT ? OFFSET ?', params + [limit, offset]).fetchall()
    item_keys = ('action', 'location', 'kind', 'before', 'after', 'before_type', 'after_type', 'context', 'start', 'end', 'applied')
    return operation, [dict(zip(item_keys, item)) for item in rows]


def export_detail(project, operation_id, path):
    operation, _ = detail(project, operation_id)
    path = Path(path)
    if path.exists() or path.suffix.lower() != '.json':
        raise ValueError('请选择尚不存在的 JSON 文件，避免覆盖资料。')
    with path.open('x', encoding='utf-8') as stream:
        stream.write('{"operation":')
        json.dump(operation, stream, ensure_ascii=False, default=str)
        stream.write(',"items":[')
        offset, first = 0, True
        while True:
            _, rows = detail(project, operation_id, offset=offset)
            if not rows:
                break
            for row in rows:
                if not first:
                    stream.write(',')
                json.dump(row, stream, ensure_ascii=False)
                first = False
            offset += len(rows)
        stream.write(']}')


def import_legacy(project):
    folder = project.path.parent / (project.path.stem + '_reports')
    count = 0
    for path in sorted(folder.glob('*.json')):
        try:
            payload = json.loads(path.read_text(encoding='utf-8-sig'))
        except (ValueError, OSError):
            continue
        if not isinstance(payload, dict) or payload.get('schema') != 1 or payload.get('project_id') != project.project_id:
            continue
        ident = 'legacy-' + text_hash(path.read_text(encoding='utf-8-sig'))
        with project.db:
            cursor = project.db.execute('INSERT OR IGNORE INTO operations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (ident, payload.get('time_utc', now()), payload.get('time_utc', now()), 'legacy_report', '', str(path), '', '', '', 'legacy', '仅导入原有报告；不能补造当时未记录的逐项明细', json.dumps(payload, ensure_ascii=False), '{}'))
            count += cursor.rowcount
    for output_hash, source, source_hash, action in project.db.execute('SELECT output_hash,source,source_hash,operation FROM files').fetchall():
        if project.db.execute('SELECT 1 FROM operations WHERE target_hash=? LIMIT 1', (output_hash,)).fetchone():
            continue
        with project.db:
            cursor = project.db.execute('INSERT OR IGNORE INTO operations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                ('legacy-index-' + output_hash, '', '', 'legacy_report', '', source, '', source_hash, output_hash, 'legacy',
                 '仅旧文件索引；时间、输出路径与逐项明细未记录，不证明文件当前仍存在', json.dumps({'legacy_operation': action}, ensure_ascii=False), '{}'))
            count += cursor.rowcount
    return count
