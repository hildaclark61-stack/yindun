"""Versioned offline region names; hierarchical prefix matching, not suffix guessing."""
import json
import re
import sys
from pathlib import Path
from functools import lru_cache

NON_NAMES = {'市辖区', '县', '城区', '郊区', '矿区', '省直辖县级行政区划', '自治区直辖县级行政区划'}


@lru_cache(maxsize=1)
def dataset():
    path = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'admin_regions.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    rows = data['rows']
    parents = {code: parent for code, _, parent in rows}
    aliases = {}
    for code, name, parent in rows:
        if name in NON_NAMES:
            continue
        values = {name}
        if len(code) == 2:
            values.add(re.sub(r'(?:维吾尔自治区|壮族自治区|回族自治区|自治区|特别行政区|省|市)$', '', name))
        elif len(code) == 4 and name.endswith('市') and len(name) >= 3:
            values.add(name[:-1])
        for value in values:
            aliases.setdefault(value, set()).add(code)
    return data, parents, sorted(aliases.items(), key=lambda pair: (-len(pair[0]), pair[0]))


@lru_cache(maxsize=16384)
def region_prefix(text):
    _, parents, aliases = dataset()
    position, owners = 0, set()
    while position < len(text):
        chosen = None
        for value, codes in aliases:
            if not text.startswith(value, position):
                continue
            eligible = set(codes)
            if owners:
                def descendant(code):
                    parent = parents.get(code, '')
                    while parent:
                        if parent in owners:
                            return True
                        parent = parents.get(parent, '')
                    return False
                eligible = {code for code in codes if descendant(code)}
            # An unqualified ambiguous name is not enough to identify a location.
            if eligible and (owners or len(eligible) == 1):
                chosen = value, eligible
                break
        if chosen is None:
            break
        position += len(chosen[0])
        owners = chosen[1]
    return text[:position], text[position:]


def is_region(text):
    prefix, rest = region_prefix(text)
    return bool(prefix) and not rest


def description():
    data, _, _ = dataset()
    return {key: data[key] for key in ('source', 'commit', 'snapshot', 'coverage')}
