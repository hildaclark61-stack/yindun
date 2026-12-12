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
        'occupation': rules.occupation(project.rules['template']), 'strength': rules.strength(project.rules),
        'rules_fingerprint': rules.fingerprint(project.rules), 'enabled': project.rules['enabled'],
        'chinese_model': chinese_ner.description(project.rules['ner_enabled']),
        'review': {'confirmed_by_type': dict(counts), 'excluded': sum(c.approved and not c.replacement for c in candidates), 'pending': sum(not c.approved for c in candidates), 'whitelist_items': len(project.rules['whitelist'])},
        'files': files,
        'limits': ['报告不证明未识别内容不存在。', '图片和 PDF 二次 OCR 可能漏识别，公章、签字和二维码须人工复核。', '公式仅核对文本与引用，不重新计算结果。', '保留首尾及公司首字母的方案不是完全匿名。', '报告仅留本机，错误说明可能包含本地文件信息。'],
    }
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return target


def readable_report(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    review = data['review']
    lines = [f"职业  {data['occupation']}    新增映射强度  {data['strength']}    已有代号继续沿用",
             f"规则模板  {data['template']}    启用  {'、'.join(data['enabled'])}",
             f"待审核 {review['pending']} 项    已排除 {review['excluded']} 项    白名单 {review['whitelist_items']} 项",
             '已确认映射数  ' + '  '.join(f'{k} {v}' for k,v in review['confirmed_by_type'].items()),
             '报告仅供本地复核，含原始文件路径。提示数按类型和位置统计，可能重复。']
    for item in data['files']:
        lines.extend(['', f"文件 {item.get('input_index', '')}   {item.get('source', '')}"])
        if item.get('error'):
            lines.append('处理失败  ' + item['error'])
            continue
        if item.get('scene'):
            lines.append('建议模板  ' + item['scene'] + '（请在规则设置中选择）')
        if item.get('filename_check'):
            lines.append(item['filename_check'])
        if item.get('output'):
            lines.append('输出  ' + item['output'])
        checks = item.get('validation', {})
        if checks:
            lines.append('校验  ' + checks.get('scope', ''))
            if 'cells' in checks:
                lines.append(f"共核对 {checks['cells']} 个单元格。按表头分类，空值和表头不计，公式单列。")
                for category, count in checks['business_checked'].items():
                    lines.append(f"  {category}    核对 {count} 项    差异 0" if count else f"  {category}    未单独识别")
                lines.append(f"  公式    核对 {checks['formulas_checked']} 项    差异 0" if checks['formulas_checked'] else '  公式    无适用项')
            if item.get('visual_format'):
                lines.append('图像仅复核遮盖、页面及 OCR 提示，金额、日期等未逐格比对。')
        report = item.get('privacy', {})
        book = report.get('workbook') or item.get('workbook')
        if book:
            lines.append('  '.join(f'{k} {v}' for k,v in book['structure'].items()))
            lines.append(f"需核对文件属性或批注作者 {len(book['attributes'])} 项")
            lines.extend(book['attributes'][:10])
        if report:
            lines.append(report['summary'])
            if report['ocr_pages']:
                lines.append(f"已逐页重新识别 {report['ocr_pages']} 页，图像内容仍需人工核对。")
            else:
                lines.append(f"已比对项目映射的代号出现次数 {report['mapped_tokens']}（含文件结构中的重复引用）")
            lines.append('  '.join(f'{k} {v}' for k,v in report['counts'].items()))
            lines.extend(f"  {row['type']}    {row['location']}" for row in report['first_100'])
            if report['total'] > 100:
                lines.append('仅列前 100 条，请调整规则后重新检查。')
    return '\n'.join(lines + ['', *data['limits'], '', '本地 JSON 报告  ' + str(path)])
