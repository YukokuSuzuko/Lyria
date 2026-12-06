"""Frame-local spatial line assembly, independent of reference lyrics.

Raw components remain evidence. A vertical slot is never made from string
newlines alone; separated Y bands keep independent lifetimes in Tracker.
"""
from copy import deepcopy
from dataclasses import replace
from statistics import median
from .model import Detection, normalized

SPATIAL_VERSION = 'spatial-lines-v2-color-valleys'


def channels(detection):
    return list(detection.evidence.get('source_channels', []))


def component(detection):
    """A component plus flat original-reading provenance, never nested copies.

    Assembly may combine already deduplicated/spatially split detections. Keep
    every original text/box/channel and split marker across those stages. Walk
    existing provenance iteratively with identity guards, then emit flat leaves:
    a repeated assembly cannot grow recursive evidence chains or follow cycles.
    """
    keys=('text','box','confidence','source_channels','spatial_split','line_index',
          'observation_status','eligible_for_alignment','local_color_retry','color_split_from','chromatic_band_recovery')
    def leaf(record):
        return {key:deepcopy(record[key]) for key in keys if key in record}
    current={'text':detection.text,'box':list(detection.box),
             'confidence':detection.confidence,'source_channels':channels(detection)}
    for key in keys[4:]:
        if key in detection.evidence:current[key]=deepcopy(detection.evidence[key])
    pending=[detection.evidence];visited=set();records=[]
    while pending:
        node=pending.pop()
        if not isinstance(node,(dict,list,tuple)) or id(node) in visited:continue
        visited.add(id(node))
        if isinstance(node,(list,tuple)):
            pending.extend(reversed(node));continue
        if 'text' in node and 'box' in node:
            item=leaf(node)
            if item!=current and item not in records:records.append(item)
        for key in ('alternatives','components','block_original','provenance','evidence'):
            if key in node:pending.append(node[key])
    if records:current['provenance']=records
    return current


def tagged(detections, channel):
    result=[]
    for d in detections:
        evidence=deepcopy(d.evidence)
        evidence['source_channels']=list(dict.fromkeys(channels(d)+[channel]))
        result.append(replace(d,box=list(d.box),evidence=evidence))
    return result


def vertical_overlap(a,b):
    return max(0,min(a[3],b[3])-max(a[1],b[1]))/max(1,min(a[3]-a[1],b[3]-b[1]))


def same_slot(a,b):
    ha,hb=max(1,a[3]-a[1]),max(1,b[3]-b[1])
    return vertical_overlap(a,b)>=.65 and abs((a[1]+a[3]-b[1]-b[3])/2)<=.45*max(ha,hb)


def contained_text(whole, envelope, part, box, minimum_overlap, *, fuzzy=False):
    """A proper text fragment inside the same physical subtitle line."""
    outer, inner = normalized(whole), normalized(part)
    if not inner or len(inner) >= len(outer) or not same_slot(envelope, box):
        return False
    if inner not in outer:
        if not fuzzy or len(inner) < 4:
            return False
        if not any(sum(a != b for a,b in zip(inner, outer[i:])) <= 1
                   for i in range(len(outer)-len(inner)+1)):
            return False
    width = box[2] - box[0]
    overlap = max(0, min(envelope[2], box[2]) - max(envelope[0], box[0]))
    return 0 < width < envelope[2] - envelope[0] and overlap >= minimum_overlap * width


def duplicate_region(a,b):
    """Near-coincident boxes, not just text equality or touching characters."""
    if not same_slot(a,b):return False
    overlap=max(0,min(a[2],b[2])-max(a[0],b[0]))
    wa,wb=max(1,a[2]-a[0]),max(1,b[2]-b[0])
    return overlap/min(wa,wb)>=.72


def deduplicate(detections):
    result=[]
    # Wide boxes take precedence over subword detections of the same region.
    for item in sorted(detections,key=lambda d:((d.box[2]-d.box[0]),d.confidence),reverse=True):
        other=next((d for d in result if duplicate_region(d.box,item.box)),None)
        if other is None:
            result.append(replace(item,box=list(item.box),evidence=deepcopy(item.evidence)))
            continue
        original=component(other)
        alternative=component(item)
        evidence=deepcopy(other.evidence)
        evidence['alternatives']=list(evidence.get('alternatives',[]))+[alternative]
        evidence['source_channels']=list(dict.fromkeys(channels(other)+channels(item)))
        if (abs((other.box[2]-other.box[0])-(item.box[2]-item.box[0]))<=.2*(other.box[2]-other.box[0])
                and item.confidence>other.confidence):
            evidence['alternatives'].append(original)
            selected=replace(item,box=list(item.box),evidence=evidence)
        else:selected=replace(other,evidence=evidence)
        result[result.index(other)]=selected
    return sorted(result,key=lambda d:(d.box[1],d.box[0]))


def _split_multiline_box(d,image):
    """Require real horizontal whitespace bands, otherwise abstain.

    This handles providers returning a block with actual newlines, but does not
    assign equal-height fake boxes. Each resulting crop goes to its own track.
    """
    lines=[text for text in d.text.splitlines() if text.strip()]
    if len(lines)<=1:return [d]
    from .vision import edge_mask
    x1,y1,x2,y2=map(int,d.box);crop=image[max(0,y1):y2,max(0,x1):x2]
    if crop.size:
        edges=edge_mask(crop)
        active=(edges>0).sum(axis=1)>=max(3,crop.shape[1]*.015)
        # Close only sub-glyph holes, not the whitespace between text lines.
        for i in range(1,len(active)-1):
            if active[i-1] and active[i+1]:active[i]=True
        bands=[];start=None
        for i,on in enumerate(list(active)+[False]):
            if on and start is None:start=i
            elif not on and start is not None:
                if i-start>=3:bands.append((start,i))
                start=None
        if len(bands)==len(lines) and all(b-a>=max(4,crop.shape[0]/(len(lines)*4)) for a,b in bands):
            result=[]
            for number,(text,(a,b)) in enumerate(zip(lines,bands)):
                evidence=deepcopy(d.evidence)
                evidence.update(spatial_split='observed_horizontal_edge_bands',block_original=component(d),line_index=number)
                result.append(replace(d,text=text,box=[x1,y1+a,x2,y1+b],evidence=evidence))
            return result
    evidence=deepcopy(d.evidence)
    evidence.update(observation_status='unresolved_multiline_block',eligible_for_alignment=False)
    return [replace(d,evidence=evidence)]


def split_colored_line(d, image, recognize_line=None):
    """Split only a measured blank valley between two consistent, distinct colors.

    Text comes from each real half crop, not proportional character allocation.
    Without a recognizer only an explicit, unambiguous two-part reading is used.
    """
    import numpy as np
    from .ocr_preprocess import _pixel_window, _readable, _runs, local_lab_distance
    a,b,c,e = _pixel_window(image.shape, d.box)
    h,w = e-b,c-a
    if (h < 5 or w < 4.5*h or len(d.text) > 4096 or d.evidence.get('eligible_for_alignment') is False
            or d.evidence.get('color_split_from') or '\n' in d.text):
        return [d]
    x,y,r,bottom = _pixel_window(image.shape, d.box, 5)
    inner = (a-x,b-y,c-x,e-y)
    lab, distance = local_lab_distance(image[y:bottom,x:r], inner)
    lab = lab[b-y:e-y,a-x:c-x]
    distance = distance[b-y:e-y,a-x:c-x]
    fg = distance > max(16., float(np.percentile(distance, 92))*.23)
    active = fg.sum(axis=0) >= max(2, h*.11)
    if not active.any():
        return [d]
    gaps = sorted(((int(l),int(u)) for l,u in _runs(~active)
                   if u-l >= max(5., .72*h) and active[:l].sum() >= .6*h
                   and active[u:].sum() >= .6*h), key=lambda g:g[0]-g[1])
    for left, right in gaps:
        colors = []
        for pixels in (lab[:,:left][fg[:,:left]], lab[:,right:][fg[:,right:]]):
            if len(pixels) < max(10, h):
                break
            ink = np.median(pixels, axis=0)
            # Mixed/background regions do not constitute a coherent singer color.
            if np.linalg.norm(ink[1:]) < 15 or (np.linalg.norm(pixels-ink, axis=1)<27).mean() < .56:
                break
            colors.append(ink)
        if len(colors) != 2:
            continue
        delta = float(np.linalg.norm(colors[0]-colors[1]))
        if delta <= 28 or np.linalg.norm(colors[0][1:]-colors[1][1:]) < 20:
            continue
        boxes = ([a,b,a+left,e], [a+right,b,c,e])
        words = d.text.split()
        if recognize_line is not None:
            readings = [_readable(recognize_line(box)) for box in boxes]
        else:
            readings = [(word,d.confidence) for word in words] if len(words) == 2 else []
        if len(readings) != 2 or not all(item and item[1] >= .75 for item in readings):
            continue
        # A hallucination repeating the unbroken parent is not a split reading.
        if any(normalized(item[0]) == normalized(d.text) for item in readings):
            continue
        result = []
        for i, (box, (text, confidence)) in enumerate(zip(boxes, readings)):
            note = {'box':list(d.box), 'text':d.text, 'confidence':float(d.confidence),
                    'valley':[a+left,a+right], 'delta_e':delta, 'part':i}
            result.append(replace(d, text=text, confidence=confidence, box=box,
                                  evidence=dict(deepcopy(d.evidence), color_split_from=note)))
        return result
    return [d]


def spatial_lines(detections,image,recognize_line=None):
    expanded=[part for d in detections for part in _split_multiline_box(d,image)]
    clean=deduplicate(expanded)
    slots=[]
    for d in sorted(clean,key=lambda d:((d.box[1]+d.box[3])/2,d.box[0])):
        if d.evidence.get('observation_status')=='unresolved_multiline_block':
            slots.append([d]);continue
        group=next((g for g in slots if all(same_slot(d.box,p.box) for p in g)
                    and all(p.evidence.get('observation_status')!='unresolved_multiline_block' for p in g)),None)
        if group is None:slots.append([d])
        else:group.append(d)
    result=[]
    for group in slots:
        group.sort(key=lambda d:d.box[0]);runs=[]
        for d in group:
            if not runs:runs.append([d]);continue
            last=runs[-1][-1]
            # Widely separated same-height captions remain separate regions.
            maximum_gap=2.5*median([p.box[3]-p.box[1] for p in runs[-1]+[d]])
            if d.box[0]-last.box[2]>maximum_gap:runs.append([d])
            else:runs[-1].append(d)
        for run in runs:
            box=[min(d.box[0] for d in run),min(d.box[1] for d in run),max(d.box[2] for d in run),max(d.box[3] for d in run)]
            evidence=deepcopy(run[0].evidence) if len(run)==1 else {}
            evidence.update(line_slot=box[1::2],spatial_version=SPATIAL_VERSION,
                            components=[component(d) for d in run],
                            source_channels=list(dict.fromkeys(c for d in run for c in channels(d))))
            text=''.join(d.text for d in run);confidence=min(d.confidence for d in run)
            if len(run)>1:
                evidence['assembly']='same_frame_same_vertical_slot'
                # Prefer direct recognition of the whole observed spatial line.
                # Keep the component concatenation too; no reference text used.
                if recognize_line is not None:
                    recognized=recognize_line(box)
                    if recognized and normalized(recognized[0]) and recognized[1]>=.55:
                        evidence['component_text']=text
                        text,confidence=recognized
                        evidence['assembly']='whole_spatial_line_rerecognition'
            if any(item.evidence.get('chromatic_band_recovery') for item in run):
                evidence.update(chromatic_band_recovery=True, eligible_for_alignment=False)
            result.extend(split_colored_line(Detection(text,box,confidence,evidence), image, recognize_line))
    return sorted(result,key=lambda d:(d.box[1],d.box[0]))


def classify_events(visuals, decoded_stamps, duration):
    """Keep suspicious fragments as evidence, not automatic lyric landing spots.

    Only a low-confidence partial reading adjacent to a stable same-slot event
    is called transition noise. Isolated uncertain flashes are not called noise.
    High-confidence real one-frame events remain eligible and are flagged.
    """
    from bisect import bisect_left
    from .model import similarity
    if not visuals:
        return visuals
    if not decoded_stamps:
        raise ValueError('OCR 帧时间证据为空，不能把未知长度当作过渡碎片。')
    for v in visuals:
        first=bisect_left(decoded_stamps,v.start-1e-6)
        end=bisect_left(decoded_stamps,v.end-1e-6)
        count=max(0,end-first)
        v.evidence.update(frame_count=count,first_frame_in_scan=first+1,
                          end_frame_in_scan_exclusive=end+1,interval='half-open-pts')
    active = []
    for item in sorted(visuals, key=lambda v: (v.start, -v.end)):
        active = [prior for prior in active if prior.end > item.start]
        for prior in active:
            for child, parent in ((item, prior), (prior, item)):
                duration = child.end - child.start
                overlap = min(child.end, parent.end) - max(child.start, parent.start)
                if (child.evidence.get('roi_owner') == parent.evidence.get('roi_owner')
                        and 0 < duration <= parent.end-parent.start and overlap >= .8*duration
                        and parent.evidence.get('eligible_for_alignment', True)
                        and contained_text(parent.text, parent.box, child.text, child.box, .85, fuzzy=bool(child.evidence.get('roi_owner')))):
                    child.evidence.update(observation_status='subline_fragment', eligible_for_alignment=False,
                                          whole_line_id=parent.id)
        active.append(item)
    for v in visuals:
        count=v.evidence['frame_count']
        status=v.evidence.get('observation_status','normal')
        eligible=v.evidence.get('eligible_for_alignment',True)
        confidence=v.evidence.get('recognition_confidence',v.confidence)
        if count<=2 and confidence<.85 and status not in ('unresolved_multiline_block','subline_fragment'):
            neighbors=[]
            for other in visuals:
                if other is v or other.evidence['frame_count']<5 or not same_slot(v.box,other.box):continue
                overlap=max(0,min(v.box[2],other.box[2])-max(v.box[0],other.box[0]))
                gap=min(abs(v.end-other.start),abs(other.end-v.start))
                partial=normalized(v.text) in normalized(other.text) or similarity(v.text,other.text)>=.45
                if overlap>0 and gap<=max(.08,2*(v.end-v.start)) and partial:neighbors.append(other.id)
            status='transition_noise' if neighbors else 'short_uncertain'
            eligible=False
            v.evidence['neighbor_stable_event_ids']=neighbors
            v.warnings.append('低置信极短片段，仅保留证据，未自动分配歌词；请核对是否为真实闪现字幕')
        elif count<5:
            v.warnings.append('极短画面片段，请人工核对，不按字数延长')
        v.evidence.update(observation_status=status,eligible_for_alignment=eligible)
    return visuals
