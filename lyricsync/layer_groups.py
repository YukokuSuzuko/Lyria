"""Group and edit coincident ASS effects without mutating imported text pools."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict, dataclass
import math
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from .ass_fx_presets import _character_gaps, build_glow_underlay_text
from .editing import _delete_pending, mapping_text, split_timing_evidence
from .export import (_ASS_ESCAPES, _ass_fragments, _ass_prefix, _first_anchor, _map_anchors,
                     _only_ass_drawing, _pos_tag, strip_ass_tags_and_drawings)
from .model import Mapping, Project, valid_time

_DERIVATIONS = {"lyria-glow", "lyria-layer"}


@dataclass(frozen=True)
class LayerGroup:
    group_id: str
    primary_id: str
    member_ids: tuple[str, ...]
    secondary_ids: tuple[str, ...]
    layers: tuple[int, ...]
    clean_text: str
    start: float | None
    end: float | None
    has_glow: bool
    badge_text: str

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("member_ids", "secondary_ids", "layers"):
            result[key] = list(result[key])
        return result


def _effects(project: Project) -> dict:
    return project.settings.get("cue_ass_effects") or {}


def _effect(effects: dict, cue_id: str) -> str:
    return str((effects.get(cue_id) or {}).get("effect") or "")


def _relation(effect: str) -> tuple[str, str]:
    kind, _, parent = effect.partition(":")
    return (kind, parent) if kind in _DERIVATIONS and parent else ("", "")


def _layer(effects: dict, cue_id: str) -> int:
    value = (effects.get(cue_id) or {}).get("layer", 0)
    return value if type(value) is int else 0


def _is_vector(mapping: Mapping, raw: str, effect: str) -> bool:
    return mapping.id.startswith("svg-") or effect.startswith("lyria-svg") or _only_ass_drawing(raw)


def is_vector_drawing_cue(
    project: Project, mapping: Mapping, translations_lookup: dict[str, str] | None = None,
) -> bool:
    effects = _effects(project)
    prefix = _ass_prefix((effects.get(mapping.id) or {}).get("prefix_tags"))
    return _is_vector(mapping, prefix + mapping_text(project, mapping, translations_lookup),
                      _effect(effects, mapping.id))


def clean_comparable_text(raw_text: str) -> str:
    return strip_ass_tags_and_drawings(raw_text, inline_placeholder="\ufffc").strip()


def _number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _valid(start: float | None, end: float | None) -> bool:
    return _number(start) and _number(end) and valid_time(start, end)


def build_layer_groups(project: Project, *, time_tol: float = 0.002) -> list[LayerGroup]:
    if not _number(time_tol) or time_tol < 0:
        raise ValueError("时间容差必须为有限非负数。")
    rows = list(project.mappings)
    lookup = {item.id: item.text for item in project.translations}
    effects = _effects(project)
    raw = [mapping_text(project, row, lookup) for row in rows]
    clean = [clean_comparable_text(value) for value in raw]
    effect_texts = [_effect(effects, row.id) for row in rows]
    relations = [_relation(value) for value in effect_texts]
    layers = [_layer(effects, row.id) for row in rows]
    active = [not row.ignored and not _is_vector(row,
              _ass_prefix((effects.get(row.id) or {}).get("prefix_tags")) + value, effect)
              for row, value, effect in zip(rows, raw, effect_texts)]
    timed = [_valid(row.start, row.end) for row in rows]
    # Timed clusters use extrema on both axes. A chain of near neighbors
    # cannot merge endpoints that are themselves outside the tolerance.
    timed_sets: list[list[int]] = []
    ranges: list[tuple[float, float, float, float]] = []
    catalog: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        if not (active[i] and timed[i] and clean[i]):
            continue
        start, end = row.start, row.end
        for group_idx in catalog[clean[i]]:
            lo_s, hi_s, lo_e, hi_e = ranges[group_idx]
            limits = min(lo_s, start), max(hi_s, start), min(lo_e, end), max(hi_e, end)
            if (limits[1] - limits[0] <= time_tol + 1e-12
                    and limits[3] - limits[2] <= time_tol + 1e-12):
                timed_sets[group_idx].append(i)
                ranges[group_idx] = limits
                break
        else:
            catalog[clean[i]].append(len(timed_sets))
            timed_sets.append([i])
            ranges.append((start, start, end, end))

    leaders = list(range(len(rows)))
    def find(i):
        while leaders[i] != i:
            leaders[i] = leaders[leaders[i]]
            i = leaders[i]
        return i

    def union(a, b):
        left, right = find(a), find(b)
        if left != right:
            leaders[max(left, right)] = min(left, right)

    for cluster in timed_sets:
        for i in cluster[1:]:
            union(cluster[0], i)

    # Explicit relations link untimed rows of the same text (including blank
    # effects). Blank timed rows require the same explicit edge and timing.
    indices = {row.id: i for i, row in enumerate(rows)}
    binding_hubs = {}
    for i, row in enumerate(rows):
        if not active[i] or (not timed[i] and row.start is not None) or (timed[i] and clean[i]):
            continue
        parent = relations[i][1]
        # A shared ancestry is not enough to collapse empty lyric placeholders:
        # only an ASS effect binding establishes ownership in that case.
        ancestors = [*row.lineage_ids] if clean[i] else []
        if parent:
            ancestors.append(parent)
        if timed[i]:
            j = indices.get(parent)
            if (j is not None and active[j] and timed[j] and clean[j] == clean[i]
                    and abs(row.start - rows[j].start) <= time_tol + 1e-12
                    and abs(row.end - rows[j].end) <= time_tol + 1e-12):
                union(i, j)
            continue
        for ancestor in ancestors:
            j = indices.get(ancestor)
            if j is not None and active[j] and rows[j].start is None and clean[j] == clean[i]:
                union(i, j)
            key = ancestor, clean[i]
            union(i, binding_hubs.setdefault(key, i))

    groups = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)
    result = []
    for members in groups.values():
        best = max(members, key=lambda i: (
            not relations[i][0], layers[i], bool(rows[i].translation_ids or rows[i].lyric_ids), i,
        ))
        primary = rows[best]
        has_glow = any(relations[i][0] == "lyria-glow" for i in members)
        badge = f"{'发光' if has_glow else 'FX'}·{len(members)}层" if len(members) > 1 else ""
        result.append(LayerGroup(
            primary.id, primary.id, tuple(rows[i].id for i in members),
            tuple(rows[i].id for i in members if i != best),
            tuple(sorted({layers[i] for i in members})), clean[best], primary.start,
            primary.end, has_glow, badge,
        ))
    return result


def list_project_layer_groups(
    project: Project, *, include_singletons: bool = False, time_tol: float = 0.002,
) -> dict[str, Any]:
    groups = build_layer_groups(project, time_tol=time_tol)
    return {
        "total_mappings": len(project.mappings), "visible_when_collapsed": len(groups),
        "collapsed_hidden_count": len(project.mappings) - len(groups),
        "multi_layer_group_count": sum(len(group.member_ids) > 1 for group in groups),
        "groups": [g.to_dict() for g in groups if include_singletons or len(g.member_ids) > 1],
    }


def visible_mappings_when_collapsed(
    project: Project, *, time_tol: float = 0.002,
) -> list[Mapping]:
    representatives = {group.primary_id for group in build_layer_groups(project, time_tol=time_tol)}
    return [row for row in project.mappings if row.id in representatives]


def _group_index(project: Project, time_tol: float) -> dict[str, LayerGroup]:
    return {mid: group for group in build_layer_groups(project, time_tol=time_tol)
            for mid in group.member_ids}


def expand_group_cue_ids(
    project: Project, cue_ids: list[str] | tuple[str, ...], *, time_tol: float = 0.002,
) -> list[str]:
    groups = _group_index(project, time_tol)
    return list(dict.fromkeys(mid for cue_id in cue_ids
                               for mid in (groups[cue_id].member_ids if cue_id in groups else (cue_id,))))


def _require_unlocked(project: Project, rows: list[Mapping]) -> None:
    locked = set(project.settings.get("manual_locked_ids") or ())
    # Mapping.locked is automatic alignment state, not the manual edit lock.
    if any(row.id in locked for row in rows):
        raise ValueError("组内包含手动锁定句，请先解锁。")


def _single_group(project: Project, cue_id: str, time_tol: float) -> tuple[LayerGroup, list[Mapping]]:
    group = _group_index(project, time_tol).get(cue_id)
    if group is None:
        raise ValueError("找不到指定字幕句。")
    by_id = {row.id: row for row in project.mappings}
    return group, [by_id[mid] for mid in group.member_ids]


def _selection(project: Project, cue_ids: list[str], time_tol: float) -> list[Mapping]:
    ids = expand_group_cue_ids(project, cue_ids, time_tol=time_tol)
    rows = {row.id: row for row in project.mappings}
    if any(mid not in rows for mid in ids):
        raise ValueError("找不到指定字幕句。")
    return [rows[mid] for mid in ids]


def _leading_tags(raw: str) -> str:
    result = []
    for kind, value in _ass_fragments(raw):
        if kind != "tag":
            break
        result.append(value)
    return "".join(result)


def sync_group_text(
    project: Project, cue_id: str, new_text: str, *, time_tol: float = 0.002,
) -> dict[str, Any]:
    if not isinstance(new_text, str):
        raise ValueError("字幕文本必须为字符串。")
    group, rows = _single_group(project, cue_id, time_tol)
    _require_unlocked(project, rows)
    # The object-replacement mark is a comparison aid, never editable ASS.
    # Preserve real inline paths on derived rows instead of writing the mark.
    plain = "".join(raw for kind, raw in _ass_fragments(new_text) if kind != "tag").strip()
    underlay = build_glow_underlay_text(new_text).strip()
    lookup = {item.id: item.text for item in project.translations}
    effects = _effects(project)
    mutations = []
    for row in rows:
        kind, _ = _relation(_effect(effects, row.id))
        glow = kind == "lyria-glow"
        prefix = "" if glow else _leading_tags(mapping_text(project, row, lookup))
        text = new_text if row.id == cue_id else prefix + (underlay if glow else plain)
        # The selected row need not be the representative. In particular, a
        # text edit entered on a glow layer must not orphan the primary cue's
        # source. Coincident, genuinely imported rows also retain provenance;
        # overrides never write into shared translation/lyric pools.
        derived = bool(kind) or row.id.startswith(("glow-", "layer-"))
        detach = row.id not in (cue_id, group.primary_id) and derived and (glow or not prefix)
        mutations.append((row, text, detach))
    for row, text, detach in mutations:
        row.text_override = text
        row.human_edited = True
        if detach:
            row.translation_ids = []
            row.lyric_ids = []
            row.text_segments = []
    return {"updated_ids": list(group.member_ids), "primary_id": group.primary_id}


def _position_members(project, cue_id, time_tol):
    groups = _group_index(project, time_tol)
    if cue_id not in groups:
        raise ValueError("找不到指定字幕句。")
    by_id = {row.id: row for row in project.mappings}
    target = by_id[cue_id]
    if is_vector_drawing_cue(project, target) or target.ignored:
        return [target]

    effects = _effects(project)
    def coincident(a, b):
        return ((a.start is None and a.end is None and b.start is None and b.end is None)
                or _valid(a.start, a.end) and _valid(b.start, b.end)
                and abs(a.start-b.start) <= time_tol + 1e-12
                and abs(a.end-b.end) <= time_tol + 1e-12)

    # Inserting an inline icon may edit the top text before the underlay is
    # regenerated. Its explicit, co-timed owner still drives its position.
    kind, parent_id = _relation(_effect(effects, cue_id))
    parent = by_id.get(parent_id)
    if (kind == "lyria-glow" and parent and not parent.ignored and coincident(target, parent)
            and not is_vector_drawing_cue(project, parent)):
        target = parent
    owners = set(groups[target.id].member_ids)
    ids = owners.copy()
    for row in project.mappings:
        kind, parent_id = _relation(_effect(effects, row.id))
        if (kind == "lyria-glow" and parent_id in owners and not row.ignored
                and coincident(row, by_id[parent_id]) and not is_vector_drawing_cue(project, row)):
            ids.add(row.id)
    return [row for row in project.mappings if row.id in ids]


def _set_anchor(text, tag, *, add):
    used = False
    def place(_match):
        nonlocal used
        if used:
            return ""
        used = True
        return tag
    result = _map_anchors(text, place)
    if add and not used:
        return ("{" + tag + result[1:]) if result.startswith("{") else ("{" + tag + "}" + result)
    return result


def sync_group_position(
    project: Project, cue_id: str, *, x: float, y: float, time_tol: float = 0.002,
) -> dict[str, Any]:
    """Set a local base anchor for a cue and its linked layers; keep all offsets."""
    if not _number(x) or not _number(y):
        raise ValueError("目标坐标必须为有限数值。")
    width = project.video.get("width") or 1920
    height = project.video.get("height") or 1080
    x = round(max(-200., min(width + 200., float(x))), 1)
    y = round(max(-200., min(height + 200., float(y))), 1)
    rows = _position_members(project, cue_id, time_tol)
    _require_unlocked(project, rows)
    tag = _pos_tag(x, y)
    effects = dict(_effects(project))
    lookup = {item.id: item.text for item in project.translations}
    changes = []
    for row in rows:
        entry = dict(effects.get(row.id) or {})
        raw = mapping_text(project, row, lookup)
        anchored = _first_anchor(raw) is not None
        vector = is_vector_drawing_cue(project, row, lookup)
        prefix = _ass_prefix(entry.get("prefix_tags"))
        # A standalone SVG usually embeds its position in the drawing itself.
        # Do not introduce a redundant stored position for this case.
        if not vector or not anchored or _first_anchor(prefix):
            entry["prefix_tags"] = _set_anchor(prefix, tag, add=True)
            effects[row.id] = entry
        changes.append((row, _set_anchor(raw, tag, add=False) if anchored else None))
    for row, text in changes:
        if text is not None:
            row.text_override = text
        row.human_edited = True
    if effects:
        project.settings["cue_ass_effects"] = effects
    return {"updated_ids": [row.id for row in rows], "x": x, "y": y}


def sync_group_timing(
    project: Project, cue_id: str, *, start: float | None, end: float | None,
    clear: bool = False, time_tol: float = 0.002,
) -> dict[str, Any]:
    if type(clear) is not bool or not clear and not _valid(start, end):
        raise ValueError("字幕需要合法的起止时间。")
    group, rows = _single_group(project, cue_id, time_tol)
    _require_unlocked(project, rows)
    from .editing import retime_karaoke_units
    for row in rows:
        old_start, old_end = row.start, row.end
        if clear:
            row.start, row.end = None, None
            row.karaoke_units = []
        else:
            ns, ne = float(start), float(end)
            if row.karaoke_units:
                row.karaoke_units = retime_karaoke_units(row.karaoke_units, old_start, old_end, ns, ne)
            row.start, row.end = ns, ne
        row.human_edited = True
    return {"updated_ids": list(group.member_ids)}


def sync_group_confirm(
    project: Project, cue_ids: list[str], confirmed: bool, *, time_tol: float = 0.002,
) -> dict[str, Any]:
    if type(confirmed) is not bool:
        raise ValueError("确认状态必须为布尔值。")
    rows = _selection(project, cue_ids, time_tol)
    _require_unlocked(project, rows)
    for row in rows:
        row.confirmed = confirmed
        row.human_edited = True
    return {"updated_ids": [row.id for row in rows]}


def sync_group_speaker_and_style(
    project: Project, cue_ids: list[str], *, speaker_id: str | None = None,
    speaker_name: str | None = None, style_id: str | None = None, time_tol: float = 0.002,
) -> dict[str, Any]:
    values = {"speaker_id": speaker_id, "speaker_name": speaker_name, "style_id": style_id}
    if any(value is not None and not isinstance(value, str) for value in values.values()):
        raise ValueError("说话人与样式字段必须为字符串。")
    rows = _selection(project, cue_ids, time_tol)
    _require_unlocked(project, rows)
    for row in rows:
        for field, value in values.items():
            if value is not None:
                setattr(row, field, value)
    return {"updated_ids": [row.id for row in rows]}


def sync_group_delete(
    project: Project, cue_ids: list[str], *, time_tol: float = 0.002,
) -> dict[str, Any]:
    rows = _selection(project, cue_ids, time_tol)
    _require_unlocked(project, rows)
    ids = [row.id for row in rows]
    drop = set(ids)
    if drop:
        # Mirror single-cue deletion: retain imported text ranges as explicitly
        # removed, and rewire pending text-allocation edges before committing.
        # Plan on a detached list/settings so a bad pending edge cannot leave
        # the caller with a partially deleted group.
        settings = project.settings
        deleted = [*settings.get("deleted_mappings", ()), *(asdict(row) for row in rows)]
        pending = settings.get("pending_text_splits")
        if pending:
            plan = SimpleNamespace(mappings=list(project.mappings), translations=project.translations,
                                   settings={"pending_text_splits": deepcopy(pending)})
            for row in rows:
                plan.mappings.remove(row)
                _delete_pending(plan, row.id)
            pending = plan.settings.get("pending_text_splits")
        changes = {"deleted_mappings": deleted}
        if "cue_ass_effects" in settings:
            changes["cue_ass_effects"] = {
                key: value for key, value in _effects(project).items() if key not in drop}
        if "manual_locked_ids" in settings:
            changes["manual_locked_ids"] = [mid for mid in settings["manual_locked_ids"] or () if mid not in drop]
        project.mappings = [row for row in project.mappings if row.id not in drop]
        settings.update(changes)
        if pending:
            settings["pending_text_splits"] = pending
        else:
            settings.pop("pending_text_splits", None)
    return {"removed_ids": ids}


def _split_text(raw: str, plain_index: int) -> tuple[str, str]:
    """Map a clean-text offset to the source without cutting an ASS escape or path."""
    fragments = list(_ass_fragments(raw))
    def visible(kind, piece):
        if kind == "drawing":
            return "\ufffc"
        if kind == "tag":
            return ""
        return _ASS_ESCAPES[piece] if kind == "escape" else piece
    plain = "".join(visible(kind, piece) for kind, piece in fragments)
    remaining = len(plain) - len(plain.lstrip()) + plain_index
    position = 0
    for kind, piece in fragments:
        if remaining <= 0:
            break
        size = len(visible(kind, piece))
        if size > remaining:       # Only a plain lyric run can span this gap.
            position += remaining
            break
        remaining -= size
        position += len(piece)
    return raw[:position], _leading_tags(raw) + raw[position:]


def split_group_timing(effects, primary, row, left, right, cut, *, character=None, text=None):
    _, parent = _relation(_effect(effects, row.id))
    inherited_from = primary if parent == primary.id and row.id != primary.id else None
    split_timing_evidence(row, left, right, cut, character=character, text=text, inherited_from=inherited_from)


def sync_group_split(
    project: Project, cue_id: str, *, split_char_index: int, cut_time: float,
    time_tol: float = 0.002,
) -> dict[str, Any]:
    group, rows = _single_group(project, cue_id, time_tol)
    _require_unlocked(project, rows)
    primary = next(row for row in rows if row.id == group.primary_id)
    gaps = _character_gaps(group.clean_text)
    if type(split_char_index) is not int or not 0 < split_char_index < len(gaps) - 1:
        raise ValueError("切分点必须位于两个完整字素之间。")
    if not all(_valid(row.start, cut_time) and _valid(cut_time, row.end) for row in rows):
        raise ValueError("切分时刻必须位于组内每句的有效时间范围内。")
    if is_vector_drawing_cue(project, primary):
        raise ValueError("独立矢量句不支持按文本切分。")

    effects = dict(_effects(project))
    lookup = {item.id: item.text for item in project.translations}
    used = {row.id for row in project.mappings} | effects.keys()
    ids = {}
    for row in rows:
        prefix = "glow-" if row.id.startswith("glow-") else "layer-"
        new_id = prefix + uuid4().hex
        while new_id in used:
            new_id = prefix + uuid4().hex
        used.add(new_id)
        ids[row.id] = new_id

    planned = {}
    for row in rows:
        raw = mapping_text(project, row, lookup)
        left_text, right_text = _split_text(raw, gaps[split_char_index])
        left, right = deepcopy(row), deepcopy(row)
        left.end, left.text_override = float(cut_time), left_text
        right.id, right.start, right.text_override = ids[row.id], float(cut_time), right_text
        left.human_edited = right.human_edited = True
        left.locked = right.locked = True
        right.lineage_ids = list(dict.fromkeys([*row.lineage_ids, row.id]))
        split_group_timing(effects, primary, row, left, right, cut_time,
                           character=gaps[split_char_index], text=group.clean_text)
        planned[row.id] = (left, right)
        if row.id in effects:
            entry = deepcopy(effects[row.id])
            kind, parent_id = _relation(_effect(effects, row.id))
            if kind and parent_id in ids:
                entry["effect"] = f"{kind}:{ids[parent_id]}"
            effects[right.id] = entry

    replacement = []
    for row in project.mappings:
        replacement.extend(planned.get(row.id, (row,)))
    project.mappings = replacement
    if effects:
        project.settings["cue_ass_effects"] = effects
    return {
        "left_ids": list(group.member_ids), "right_ids": [ids[mid] for mid in group.member_ids],
        "primary_left_id": group.primary_id, "primary_right_id": ids[group.primary_id],
    }
