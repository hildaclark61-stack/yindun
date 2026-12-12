"""Local summaries omit identified values; source paths may still identify clients."""
import json
import uuid
from collections import Counter
from datetime import datetime, timezone
import rules
import chinese_ner


def write_report(project, files, candidates, operation, batch_id=''):
    target = project.path.parent / (project.path.stem + '_reports') / (uuid.uuid4().hex + '.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter(c.kind for c in candidates if c.approved and c.replacement)
    report = {
        'schema': 2, 'operation': operation, 'batch_id': batch_id, 'time_utc': datetime.now(timezone.utc).isoformat(),
        'project_id': project.project_id, 'template': project.rules['template'],
        'rules_fingerprint': rules.fingerprint(project.rules), 'enabled': project.rules['enabled'],
        'chinese_model': chinese_ner.description(project.rules['ner_enabled']),
        'review': {'confirmed_by_type': dict(counts), 'excluded': sum(c.approved and not c.replacement for c in candidates), 'pending': sum(not c.approved for c in candidates), 'whitelist_items': len(project.rules['whitelist'])},
        'files': files,
        'limits': ['报告不证明未识别内容不存在。', 'PDF及图片尚未支持；被拦截的内容没有完成脱敏。', '公式仅核对文本与引用，不重新计算结果。', '保留首尾及公司首字母的方案不是完全匿名。', '报告仅留本机，错误说明可能包含本地文件信息。'],
    }
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return target
