"""Non-OCR capsule pairing. Original evidence and every cue time stay intact."""
from copy import deepcopy
import uuid
from .model import Mapping, Project, Translation, stable_id, valid_time
from .editing import mapping_text
from .graphemes import validate_character_gap

KEY = 'translation_capsules_v022'

def _id(prefix):
    return prefix + '-' + uuid.uuid4().hex

def _validate_state(saved):
    try:
        if saved['version'] != 1 or not isinstance(saved['pieces'],list) or not isinstance(saved['groups'],list):
            raise ValueError
        ids=[];groups=[];bound=[];cues=[]
        for p in saved['pieces']:
            if not isinstance(p['id'],str) or not p['id'] or not isinstance(p['text'],str):raise ValueError
            if not isinstance(p['origins'],list) or not p['origins'] or any(not isinstance(x,str) for x in p['origins']):raise ValueError
            ids.append(p['id'])
        for g in saved['groups']:
            if not isinstance(g['id'],str) or not isinstance(g['cue_id'],str) or not isinstance(g['piece_ids'],list):raise ValueError
            if any(x not in ids for x in g['piece_ids']):raise ValueError
            groups.append(g['id']);cues.append(g['cue_id']);bound.extend(g['piece_ids'])
        if any(len(x)!=len(set(x)) for x in (ids,groups,cues,bound)):raise ValueError
    except (KeyError,TypeError,ValueError):
        raise ValueError('配对记录格式损坏，未修改原文或译文；请恢复此前工程副本。') from None


def state(project):
    saved = project.settings.get(KEY)
    if saved:
        _validate_state(saved)
        result = deepcopy(saved)
        known = {origin for piece in result['pieces'] for origin in piece['origins']}
        # Later imports join the pool; split originals never reappear as duplicates.
        for t in project.translations:
            if not t.subtitle_metadata.get('capsule_derived') and t.id not in known:
                result['pieces'].append({'id': t.id, 'text': t.text, 'origins': [t.id]})
        return result
    return {'version': 1, 'pieces': [
        {'id': t.id, 'text': t.text, 'origins': [t.id]}
        for t in project.translations
        if not t.subtitle_metadata.get('capsule_derived')], 'groups': []}

def source_text_for_mapping(project, row, *, lyrics=None, before=None):
    if lyrics is None:
        lyrics = {lyric.id: lyric for lyric in project.lyrics}
    if before is None:
        saved = project.settings.get(KEY) or {}
        before = {g['cue_id']: g['before'] for g in saved.get('groups', ()) if g.get('before')}
    linked = [lyrics[i] for i in row.lyric_ids if i in lyrics and not i.startswith('ocr-source-')]
    edited = [lyric.text for lyric in linked if lyric.subtitle_metadata.get('cue_source_edit')]
    if edited:
        return '\n'.join(edited)
    original = before.get(row.id, {})
    role = original.get('text_role', row.text_role)
    value = original.get('text_override', row.text_override)
    if role in ('source_import', 'source_original', 'source_asr') and value is not None:
        return value
    return '\n'.join(lyric.text for lyric in linked)


def sources(project):
    lyrics = {r.id: r for r in project.lyrics}
    saved = project.settings.get(KEY)
    before = {}
    if saved:
        _validate_state(saved)
        before = {g['cue_id']: g['before'] for g in saved['groups'] if g.get('before')}
    result = []
    for row in project.mappings:
        if row.lyric_ids and any(i not in lyrics for i in row.lyric_ids):
            continue
        if not row.lyric_ids and (row.start is None or row.end is None):
            continue
        original = source_text_for_mapping(project, row, lyrics=lyrics, before=before)
        if original.strip():
            result.append({'id': row.id, 'text': original, 'start': row.start, 'end': row.end})
    return result


def _check_row(project, identity):
    row = next((r for r in project.mappings if r.id == identity), None)
    if row is None:
        raise ValueError('原词时间段已变化，请重新选择。')
    if row.locked or row.confirmed or identity in project.settings.get('manual_locked_ids', []):
        raise ValueError('该句已锁定或确认，请先解锁，未改动配对。')
    return row

def _bound(st):
    return {p for g in st['groups'] for p in g['piece_ids']}

def _bind(draft, group, row, ordered_ids, pieces, translations):
    if group.get('before') and (row.translation_ids != group.get('applied_ids') or row.text_override != group.get('applied_text')):
        raise ValueError('此句配对后已有其他文字修改，不能追加覆盖；请先核对。')
    if group.get('applied_fields') and any(getattr(row,key) != value for key,value in group['applied_fields'].items()):
        raise ValueError('此句配对后已有其他属性修改，不能追加覆盖；请先核对。')
    if row.text_segments:
        raise ValueError('该句有已分配的文字片段，请先完成片段整理。')
    if 'before' not in group:
        group['before'] = {'translation_ids': list(row.translation_ids),
            'text_override': row.text_override, 'text_role': row.text_role,
            'human_edited': row.human_edited, 'confirmed': row.confirmed,
            'reasons': list(row.reasons)}
    group['piece_ids'] = list(ordered_ids)
    derived = []
    for identity in ordered_ids:
        piece = pieces[identity]
        translation_id = 'capsule-' + identity
        if translation_id not in translations:
            item = Translation(translation_id, piece['text'], subtitle_metadata={
                'capsule_derived': True, 'origin_ids': list(piece['origins'])})
            draft.translations.append(item)
            translations[translation_id] = item
        derived.append(translation_id)
    row.translation_ids = derived
    combined = ''
    previous = None
    for identity in group['piece_ids']:
        piece = pieces[identity]
        separator = '' if previous is None or previous['origins'][-1:] == piece['origins'][:1] else '\n'
        combined += separator + piece['text']
        previous = piece
    row.text_override = combined
    row.text_role = 'translation'
    row.human_edited = True
    row.confirmed = False
    row.reasons = list(dict.fromkeys(row.reasons + ['用户拖动配对已有译文；原词时间未改']))
    draft.settings.setdefault('subtitle_content_mode', 'bilingual_source_first')
    group['applied_text'] = row.text_override
    group['applied_ids'] = derived
    group['applied_fields'] = {key: deepcopy(getattr(row,key)) for key in group['before']}


def _restore(group, row):
    if not group.get('before'):
        return
    if row.translation_ids != group['applied_ids'] or row.text_override != group['applied_text']:
        raise ValueError('此句配对后已在其他位置编辑，请先核对，未覆盖新修改。')
    if group.get('applied_fields') and any(getattr(row,key) != value for key,value in group['applied_fields'].items()):
        raise ValueError('此句配对后已有其他属性修改，未覆盖；请先核对。')
    for key, value in group['before'].items():
        setattr(row, key, deepcopy(value))
    for key in ('before', 'applied_ids', 'applied_text', 'applied_fields'):
        group.pop(key, None)
    group['piece_ids'] = []


def _collect_unreferenced(draft, st, translations):
    # Snapshots and tombstones can still require a derived record after a rebind.
    referenced = set()
    def include(ids, segments=()):
        referenced.update(ids)
        referenced.update(part['id'] for part in segments)
    for row in draft.mappings:
        include(row.translation_ids, row.text_segments)
    for row in draft.settings.get('deleted_mappings', ()):
        include(row.get('translation_ids', ()), row.get('text_segments', ()))
    for group in st['groups']:
        include(group.get('applied_ids', ()))
        include(group.get('before', {}).get('translation_ids', ()))
        include(['capsule-' + i for i in group['piece_ids']])
    todo = list(referenced)
    while todo:
        item = translations.get(todo.pop())
        if item is None:
            continue
        meta = item.subtitle_metadata
        parents = set(meta.get('origin_ids', ()))
        if meta.get('origin_translation_id'):
            parents.add(meta['origin_translation_id'])
        todo.extend(parents - referenced)
        referenced.update(parents)
    draft.translations = [t for t in draft.translations
                          if not t.subtitle_metadata.get('capsule_derived') or t.id in referenced]


def auto_prepair(project):
    return operate(project, 'auto_prepair')


def operate(project, action, *, ids=(), target='', offset=None):
    """One explicit operation -> one validated draft, committed by caller history."""
    draft = Project.from_dict(deepcopy(project.to_dict()))
    before = [(r.id, r.start, r.end) for r in draft.mappings]
    original_lyrics = deepcopy(draft.to_dict()['lyrics'])
    translations = {t.id: t for t in draft.translations}
    original_translations = {t.id: t.text for t in draft.translations if not t.subtitle_metadata.get('capsule_derived')}
    st = state(draft)
    pieces = {p['id']: p for p in st['pieces']}
    selected = list(ids)
    if len(selected) != len(set(selected)):
        raise ValueError('选择包含重复项。')
    if action == 'source':
        ordered_sources = sources(draft)
        order_idx = {item['id']: idx for idx, item in enumerate(ordered_sources)}
        allowed = set(order_idx)
        used = {g['cue_id'] for g in st['groups']}
        if not selected or any(i not in allowed or i in used for i in selected):
            raise ValueError('请选择尚未放入配对区的原词。')
        for identity in selected:
            _check_row(draft, identity)
            st['groups'].append({'id': _id('pair'), 'cue_id': identity, 'piece_ids': []})
        st['groups'].sort(key=lambda g: order_idx.get(g['cue_id'], len(order_idx)))
    elif action in ('split', 'merge'):
        if not selected or any(i not in pieces or i in _bound(st) for i in selected):
            raise ValueError('请先在右栏选择尚未配对的译文。')
        ordered = [p for p in st['pieces'] if p['id'] in selected]
        if action == 'split':
            if len(ordered) != 1:
                raise ValueError('剃刀一次切割一条译文。')
            item = ordered[0]
            validate_character_gap(item['text'], offset)
            if offset in (0, len(item['text'])):
                raise ValueError('请在文字内部的字间切割。')
            values = [dict(id=_id('piece'), text=x, origins=list(item['origins']))
                      for x in (item['text'][:offset], item['text'][offset:])]
        else:
            if len(ordered) < 2:
                raise ValueError('请按 Ctrl / Shift 选择至少两条译文。')
            positions = [st['pieces'].index(x) for x in ordered]
            if positions != list(range(min(positions), max(positions) + 1)):
                raise ValueError('请合并相邻译文，以保持原有文字顺序。')
            # Preserve exact split text; distinct original lines retain a newline.
            text = ordered[0]['text']
            origins = list(ordered[0]['origins'])
            for item in ordered[1:]:
                text += ('' if origins[-1:] == item['origins'][:1] else '\n') + item['text']
                origins.extend(x for x in item['origins'] if x not in origins)
            values = [dict(id=_id('piece'), text=text, origins=origins)]
        pos = st['pieces'].index(ordered[0])
        st['pieces'] = [p for p in st['pieces'] if p['id'] not in selected]
        st['pieces'][pos:pos] = values
    elif action == 'bind':
        group = next((g for g in st['groups'] if g['id'] == target), None)
        if not group or not selected or any(i not in pieces or i in _bound(st) for i in selected):
            raise ValueError('请把未配对译文拖到中间的原词胶囊。')
        row = _check_row(draft, group['cue_id'])
        wanted = set(group['piece_ids']) | set(selected)
        _bind(draft, group, row, [i for i in pieces if i in wanted], pieces, translations)
    elif action == 'auto_prepair':
        bound = _bound(st)
        available = [i for i in pieces if i not in bound]
        if not available:
            return project
        used = {g['cue_id'] for g in st['groups']}
        locked = set(draft.settings.get('manual_locked_ids', ()))
        editable = {r.id: r for r in draft.mappings if not (r.locked or r.confirmed or r.id in locked or r.text_segments)}
        ordered = sources(draft)
        order = {item['id']: i for i, item in enumerate(ordered)}
        for item in ordered:
            identity = item['id']
            if identity in editable and identity not in used:
                st['groups'].append({'id': _id('pair'), 'cue_id': identity, 'piece_ids': []})
        empty = sorted((g for g in st['groups'] if not g['piece_ids'] and g['cue_id'] in editable),
                       key=lambda g: order.get(g['cue_id'], len(order)))
        if not empty:
            return project
        for group, identity in zip(empty, available):
            _bind(draft, group, editable[group['cue_id']], [identity], pieces, translations)
    elif action in ('shift_down', 'shift_up'):
        position = next((i for i, g in enumerate(st['groups']) if g['id'] == target), None)
        if position is None:
            raise ValueError('请选择起始配对槽。')
        tail = st['groups'][position:]
        rows = [_check_row(draft, g['cue_id']) for g in tail]
        old = [list(g['piece_ids']) for g in tail]
        free = [i for i in pieces if i not in _bound(st)]
        replacement = ([[]] + old[:-1] if action == 'shift_down' else old[1:] + [free[:1]])
        for group, row in zip(tail, rows):
            _restore(group, row)
        for group, row, ids_for_slot in zip(tail, rows, replacement):
            if ids_for_slot:
                _bind(draft, group, row, ids_for_slot, pieces, translations)
    elif action in ('remove', 'detach_keep_text'):
        chosen = [g for g in st['groups'] if g['id'] in selected]
        if not chosen or len(chosen) != len(selected):
            raise ValueError('请选择配对区条目。')
        for group in chosen:
            # A removed original must not strand its translation in an invisible group.
            row = next((r for r in draft.mappings if r.id == group['cue_id']), None)
            if row is None:
                continue
            row = _check_row(draft, group['cue_id'])
            if action == 'detach_keep_text':
                # Explicit exit: preserve the current authoritative text and
                # its references, release only the workbench binding.
                continue
            _restore(group, row)
        st['groups'] = [g for g in st['groups'] if g['id'] not in selected]
    else:
        raise ValueError('未知配对操作。')
    draft.settings[KEY] = st
    if 'pending_translation_ids' in draft.settings:
        bound = _bound(st)
        completed = {o for p in st['pieces'] if p['id'] in bound for o in p['origins']}
        incomplete = {o for p in st['pieces'] if p['id'] not in bound for o in p['origins']}
        completed -= incomplete
        draft.settings['pending_translation_ids'] = [t.id for t in draft.translations
            if not t.subtitle_metadata.get('capsule_derived') and t.id not in completed]
    if action in ('bind', 'auto_prepair', 'remove', 'shift_down', 'shift_up', 'detach_keep_text'):
        _collect_unreferenced(draft, st, translations)
    assert before == [(r.id, r.start, r.end) for r in draft.mappings]
    assert original_lyrics == draft.to_dict()['lyrics']
    assert original_translations == {t.id: t.text for t in draft.translations if not t.subtitle_metadata.get('capsule_derived')}
    draft.validate_timeline()
    return draft


def seed_sources_from_reference_lyrics(project):
    """Promote imported reference lyrics (project.lyrics) into source_import rows for pairing."""
    if not project.lyrics:
        raise ValueError('当前工程还没有参考原文，请先导入 .ass / .srt / .lrc / .txt 原文文件。')
    if any(valid_time(r.start, r.end) for r in project.mappings) and sources(project):
        raise ValueError('当前主时间轴已有原文句子，可直接配对。')
    if any(r.locked or r.confirmed for r in project.mappings) or project.settings.get('manual_locked_ids'):
        raise ValueError('主轴包含已锁定或已确认字幕，为保护既有编辑，请先解锁后再载入参考原文。')

    draft = Project.from_dict(deepcopy(project.to_dict()))
    seen_tr_ids = {t.id for t in draft.translations}
    known_tr_texts = [t.text for t in draft.translations if not t.subtitle_metadata.get('capsule_derived')]
    for row in draft.mappings:
        if row.translation_ids:
            continue
        txt = (row.text_override or '').strip()
        if txt and txt not in known_tr_texts:
            tid = stable_id('zh-seed', txt, row.id)
            if tid not in seen_tr_ids:
                draft.translations.append(Translation(tid, txt))
                seen_tr_ids.add(tid)
                known_tr_texts.append(txt)

    new_rows = []
    used_row_ids = set()
    for idx, lyric in enumerate(draft.lyrics):
        rid = stable_id('source-seed', lyric.id, idx)
        while rid in used_row_ids:
            rid = _id('source-seed')
        used_row_ids.add(rid)
        meta = lyric.subtitle_metadata if isinstance(lyric.subtitle_metadata, dict) else {}
        ku = deepcopy(meta.get('karaoke_units', [])) if meta.get('karaoke_units') else []
        new_rows.append(Mapping(
            rid, [], lyric_ids=[lyric.id],
            start=lyric.start, end=lyric.end,
            text_override=lyric.text, text_role='source_import', method='source_import',
            karaoke_units=ku,
        ))

    draft.mappings = new_rows
    draft.settings.pop(KEY, None)
    draft.settings.pop('pending_text_splits', None)
    draft.settings.pop('deleted_mappings', None)
    fx_map = draft.settings.get('cue_ass_effects')
    if isinstance(fx_map, dict):
        kept_fx = {k: v for k, v in fx_map.items() if k in used_row_ids}
        if kept_fx:
            draft.settings['cue_ass_effects'] = kept_fx
        else:
            draft.settings.pop('cue_ass_effects', None)
    if draft.translations:
        draft.settings['untimed_translation_pool'] = True
        draft.settings['pending_translation_ids'] = [
            t.id for t in draft.translations if not t.subtitle_metadata.get('capsule_derived')
        ]
    draft.validate_timeline()
    return draft


def merge_source_groups(project, group_ids):
    """Merge two or more adjacent paired source slots into one cue (e.g. 2 JP cues -> 1 ZH translation)."""
    selected = [gid for gid in dict.fromkeys(group_ids or ()) if isinstance(gid, str) and gid]
    if len(selected) < 2:
        raise ValueError('请按 Ctrl / Shift 在配对区选择至少 2 个相邻原文槽后再合并。')
    draft = Project.from_dict(deepcopy(project.to_dict()))
    st = state(draft)
    by_id = {g['id']: g for g in st['groups']}
    chosen = [by_id[gid] for gid in selected if gid in by_id]
    if len(chosen) != len(selected):
        raise ValueError('所选配对槽无效或已变更，请重新选择。')
    positions = sorted(st['groups'].index(g) for g in chosen)
    if positions != list(range(min(positions), max(positions) + 1)):
        raise ValueError('只能合并在配对区中相邻的原文槽，以保持时间顺序。')

    ordered_groups = [st['groups'][pos] for pos in positions]
    target_rows = [_check_row(draft, g['cue_id']) for g in ordered_groups]
    for r in target_rows:
        if r.text_segments:
            raise ValueError('所选句包含已分配文字片段，请先完成片段整理。')

    src_texts = {item['id']: item['text'] for item in sources(draft)}
    merged_lyrics = []
    for r in target_rows:
        for lid in r.lyric_ids:
            if lid not in merged_lyrics:
                merged_lyrics.append(lid)
    starts = [r.start for r in target_rows if r.start is not None]
    ends = [r.end for r in target_rows if r.end is not None]
    new_start = min(starts) if starts else None
    new_end = max(ends) if ends else None
    from .alignment_token_editing import merged_tokens
    from .karaoke import merge_cue_karaoke
    # Account for separators in source spans, without assigning them duration.
    source_lines, parts = [], []
    for r in target_rows:
        text = src_texts.get(r.id) or mapping_text(draft, r)
        if source_lines and text.strip():
            parts.append(([], '\n'))
        if text.strip():
            source_lines.append(text)
        parts.append((r.karaoke_units, text if text.strip() else ''))
    merged_src_text = '\n'.join(source_lines)
    merged_karaoke = merge_cue_karaoke(parts, start=new_start, end=new_end)
    merged_alignment = merged_tokens(target_rows)
    merged_pieces = []
    for g in ordered_groups:
        for pid in g['piece_ids']:
            if pid not in merged_pieces:
                merged_pieces.append(pid)

    primary_group = ordered_groups[0]
    primary_row = target_rows[0]
    translations = {t.id: t for t in draft.translations}
    pieces = {p['id']: p for p in st['pieces']}

    # A later slot may also have edits made outside this pairing draft.
    for group, row in zip(ordered_groups, target_rows):
        _restore(group, row)
    primary_row.lyric_ids = merged_lyrics
    primary_row.start = new_start
    primary_row.end = new_end
    primary_row.karaoke_units = merged_karaoke
    primary_row.alignment_tokens = merged_alignment
    primary_row.text_override = merged_src_text
    primary_row.text_role = 'source_import'
    primary_row.translation_ids = []
    for k in ('before', 'applied_ids', 'applied_text', 'applied_fields'):
        primary_group.pop(k, None)

    absorbed_cue_ids = {r.id for r in target_rows[1:]}
    absorbed_group_ids = {g['id'] for g in ordered_groups[1:]}
    draft.mappings = [m for m in draft.mappings if m.id not in absorbed_cue_ids]
    st['groups'] = [g for g in st['groups'] if g['id'] not in absorbed_group_ids]

    if merged_pieces:
        ordered_pieces = [p_id for p_id in pieces if p_id in set(merged_pieces)]
        _bind(draft, primary_group, primary_row, ordered_pieces, pieces, translations)
    draft.settings[KEY] = st
    if 'pending_translation_ids' in draft.settings:
        bound = _bound(st)
        completed = {o for p in st['pieces'] if p['id'] in bound for o in p['origins']}
        incomplete = {o for p in st['pieces'] if p['id'] not in bound for o in p['origins']}
        completed -= incomplete
        draft.settings['pending_translation_ids'] = [
            t.id for t in draft.translations
            if not t.subtitle_metadata.get('capsule_derived') and t.id not in completed
        ]
    _collect_unreferenced(draft, st, translations)
    draft.validate_timeline()
    return draft
