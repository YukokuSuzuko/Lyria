"""Raw-first adaptive subtitle OCR; all local retries preserve original source pixels."""
from dataclasses import replace
import unicodedata

PREPROCESS_VERSION = "v070-raw-local-lab-band-v1"


def text_key(text):
    # Preserve punctuation and Japanese small kana; never use reference lyrics.
    return "".join(unicodedata.normalize("NFKC", text).split())


def subtitle_image(image):
    import cv2
    import numpy as np
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3 or not image.size:
        raise ValueError("OCR 图像必须是非空的 uint8 BGR 图像")
    return cv2.cvtColor(image.min(axis=2), cv2.COLOR_GRAY2BGR)


def needs_raw_recovery(detections):
    return not detections or any(d.confidence < .90 for d in detections)


def recover_clipped_subtitle(image, lines, read):
    """Recheck a wide low-confidence edge-joined box on the same frame."""
    from .model import normalized
    from .ocr_spatial import same_slot
    from .vision import box_overlap
    height, width = image.shape[:2]
    if width < 4*height:
        return lines
    def verification_box(line):
        if line.confidence >= .8:
            return None
        box = line.box
        if (box[2]-box[0] > 3*height and box[1] <= 1 and box[3] >= height-2
                and (box[0] <= 1 or box[2] >= width-2)):
            return box
        # Min-channel and raw detections can disagree on the extent of a line
        # when an illustration touches both vertical edges of a subtitle band.
        from .ocr_spatial import component
        evidence = component(line)
        boxes = [part['box'] for part in (evidence, *evidence.get('provenance', []))
                 if part.get('box') and same_slot(part['box'], box)]
        clipped = [b for b in boxes if b[1] <= height*.05 and b[3] >= height*.94
                   and b[2]-b[0] >= height*1.6 and box_overlap(b, box) >= .8]
        return max(clipped, key=lambda b: b[2]-b[0], default=None)

    affected = [(i, envelope) for i, line in enumerate(lines)
                if (envelope := verification_box(line)) is not None]
    if not affected:
        return lines
    x, right = width//4, round(width*.75)
    local = read(image[:,x:right])
    results = list(lines)
    for i, envelope in affected:
        old = lines[i]
        supported = []
        for d in local:
            if (d.confidence < max(.88, old.confidence+.10) or not normalized(d.text)
                    or normalized(d.text).isdecimal() or d.box[0]<=2 or d.box[2]>=right-x-2):
                continue
            box = [d.box[0]+x,d.box[1],d.box[2]+x,d.box[3]]
            if same_slot(box,old.box) and box_overlap(box,envelope) >= .8:
                supported.append((d,box))
        if len(supported)==1:
            d,box=supported[0]
            evidence=dict(d.evidence, local_verification_box=[x,0,right,height],
                          original_edge_reading={'text':old.text,'box':old.box,'confidence':old.confidence})
            # Component boxes in observations are relative to the original crop.
            from copy import deepcopy
            components=deepcopy(evidence.get('components',[]))
            for component in components:
                for part in (component,*component.get('provenance',[])):
                    if 'box' in part:
                        a,b,c,e=part['box'];part['box']=[a+x,b,c+x,e]
            evidence['components']=components
            results[i]=replace(d,box=box,evidence=evidence)
    return results



def recover_empty_wide_subtitle(image, read):
    """One bounded center retry for an empty, very wide subtitle strip.

    Do not split a successful outer detection, or promote a clipped fragment or
    incidental number. The full-width pass remains the source for side lanes.
    Coordinates of both the reading and its evidence are local to the input ROI.
    """
    from copy import deepcopy
    from .model import normalized
    from .ocr_spatial import deduplicate
    height, width = image.shape[:2]
    if width < 6*height:
        return []
    shift, right = round(.29*width), round(.71*width)
    window = [shift, 0, right, height]
    result = []
    for d in read(image[:,shift:right]):
        x1,y1,x2,y2 = d.box
        key = normalized(d.text)
        if (d.confidence < .88 or len(key)<2 or key.isdecimal()
                or not (2 < x1 < x2 < right-shift-2) or y2-y1 < .18*height
                or d.evidence.get('eligible_for_alignment') is False):
            continue
        evidence = deepcopy(d.evidence)
        visited = set()
        def restore(node):
            if not isinstance(node, (dict,list)) or id(node) in visited:
                return
            visited.add(id(node))
            if isinstance(node, list):
                for value in node: restore(value)
            else:
                box = node.get('box')
                if isinstance(box,(list,tuple)) and len(box)==4:
                    node['box'] = [box[0]+shift,box[1],box[2]+shift,box[3]]
                for value in node.values(): restore(value)
        restore(evidence)
        evidence['wide_empty_recovery_box'] = window
        result.append(replace(d, box=[x1+shift,y1,x2+shift,y2], evidence=evidence))
    return deduplicate(result)


def recover_from_raw(enhanced, original):
    from .vision import box_overlap, ocr_similarity
    from .ocr_spatial import component, channels, duplicate_region
    result = [replace(d, box=list(d.box)) for d in enhanced]
    baselines = [d.confidence for d in enhanced]
    for raw in original:
        matches = [(box_overlap(d.box, raw.box), i) for i, d in enumerate(result)]
        overlap, index = max(matches, default=(0, -1))
        if overlap <= .7 and not (index >= 0 and duplicate_region(result[index].box, raw.box)):
            # Original-only text may be colored text erased by min-channel, or
            # a background false positive. Preserve it as uncertain, not truth.
            baselines.append(raw.confidence)
            result.append(replace(raw, box=list(raw.box), confidence=min(raw.confidence, .7)))
            continue
        current = result[index]
        evidence = dict(current.evidence)
        evidence['alternatives'] = list(evidence.get('alternatives', [])) + [component(current), component(raw)]
        evidence['source_channels'] = list(dict.fromkeys(channels(current) + channels(raw)))
        current = replace(current, evidence=evidence)
        if raw.box[2] - raw.box[0] < .75 * (current.box[2] - current.box[0]):
            result[index] = current
            continue
        if text_key(raw.text) == text_key(current.text):
            result[index] = replace(current, confidence=max(current.confidence, raw.confidence))
        elif ocr_similarity(raw.text, current.text) >= .55 and raw.confidence > max(current.confidence, baselines[index]) + .05:
            result[index] = replace(raw, box=list(raw.box), confidence=min(raw.confidence, .7), evidence=evidence)
        else:
            result[index] = replace(current, confidence=min(current.confidence, .7))
    return result


# All coordinates in the following functions are half-open, in input ROI pixels.
# Never add reference text or model an unobserved timestamp in this stage.
def _pixel_window(shape, box, pad=0):
    h, w = shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    return [max(0, min(w, x1-pad)), max(0, min(h, y1-pad)),
            max(0, min(w, x2+pad)), max(0, min(h, y2+pad))]


def local_lab_distance(crop, inner=None):
    """Distance in physical CIE Lab units to the robust mean of the outer ring."""
    import cv2
    import numpy as np
    lab = cv2.cvtColor(crop.astype(np.float32) * (1/255), cv2.COLOR_BGR2LAB)
    h, w = lab.shape[:2]
    ring = np.ones((h, w), dtype=bool)
    if inner is not None:
        a,b,c,d = inner
        ring[b:d, a:c] = False
    if inner is None or not ring.any():  # ROI clipped at every image edge
        ring[:] = True
        ring[1:-1, 1:-1] = False
    border = lab[ring]
    median = np.median(border, axis=0)
    deviation = np.linalg.norm(border-median, axis=1)
    background = border[deviation <= np.percentile(deviation, 75)].mean(axis=0)
    return lab, np.linalg.norm(lab-background, axis=2)


def _color_projection(distance):
    import cv2
    import numpy as np
    ceiling = max(16., float(np.percentile(distance, 99.5)))
    gray = np.clip(distance*(255./ceiling), 0, 255).astype(np.uint8)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def _visible_halo(crop, inner):
    import cv2
    import numpy as np
    a,b,c,d = inner
    if c <= a or d <= b:
        return False
    low = crop.min(axis=2)
    high = crop.max(axis=2)
    white = (low >= 180) & (high-low < 55)
    if np.count_nonzero(white[b:d, a:c]) < 4:
        return False
    ring = cv2.dilate(white.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool) & ~white
    saturated = (high-low >= 75) & (high >= 100)
    near = np.count_nonzero(ring & saturated)
    far = ~white & ~ring
    # Reject white on a uniformly colored background: local enrichment matters.
    return (near >= 6 and near/max(1, int(ring.sum())) >= .25 and
            (not far.any() or near/ring.sum() > saturated[far].mean()+.12))


def _readable(value):
    import math
    from .model import normalized
    if not value or len(value) != 2:
        return None
    text, confidence = value
    if (not isinstance(text, str) or len(text) > 4096 or not normalized(text)
            or '\ufffd' in text or not math.isfinite(confidence) or not 0 <= confidence <= 1):
        return None
    return text, float(confidence)


def retry_color_box(image, d, read_line, *, suppress_glow=True):
    """Recognize only the observed box; the raw detector remains its geometry owner."""
    from .ocr_spatial import channels
    x, y, r, bottom = window = _pixel_window(image.shape, d.box, 5)
    a,b,c,e = _pixel_window(image.shape, d.box)
    inner = [a-x, b-y, c-x, e-y]
    if r <= x or bottom <= y or c <= a or e <= b or len(d.text) > 4096:
        return d
    crop = image[y:bottom, x:r]
    weak = d.confidence < .88
    if not weak and not (suppress_glow and _visible_halo(crop, inner)):
        return d
    _, distance = local_lab_distance(crop, inner)
    attempts = []
    for method, view in (('minimum', subtitle_image(crop)), ('lab_projection', _color_projection(distance))):
        result = _readable(read_line(view))
        attempts.append({'method':method, 'text':result[0] if result else '',
                         'confidence':result[1] if result else 0.})
    ranked = sorted((v for v in attempts if v['text']), key=lambda v:v['confidence'], reverse=True)
    winner = ranked[0] if ranked else None
    if winner is not None:
        score = winner['confidence']
        if (score + 1e-9 < d.confidence + .05 or score < (.75 if d.confidence < .5 else .88)
                or any(text_key(v['text']) != text_key(winner['text']) and score-v['confidence'] < .025
                       for v in ranked[1:])):
            winner = None
    note = {'raw_text':d.text, 'raw_confidence':float(d.confidence),
            'box':list(d.box), 'window':window, 'reason':'low_confidence' if weak else 'color_halo',
            'attempts':attempts, 'selected':winner['method'] if winner else 'raw'}
    evidence = dict(d.evidence, local_color_retry=note)
    if winner:
        evidence['source_channels'] = list(dict.fromkeys(channels(d)+[winner['method']]))
        return replace(d, text=winner['text'], confidence=winner['confidence'], box=list(d.box), evidence=evidence)
    return replace(d, box=list(d.box), evidence=evidence)


def _runs(mask):
    import numpy as np
    bounds = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(np.int8)))
    return zip(bounds[::2], bounds[1::2])


def chromatic_band_box(image):
    """Propose at most one glyph-like horizontal band, never merely a strong edge."""
    import cv2
    import numpy as np
    from .vision import edge_mask
    h0, w0 = image.shape[:2]
    if h0 < 10 or w0 < 20:
        return None
    scale = min(1., 1000./w0)
    small = image if scale == 1 else cv2.resize(image, (1000, max(1, round(h0*scale))), interpolation=cv2.INTER_AREA)
    h,w = small.shape[:2]
    if h < 5:
        return None
    sx, sy = w0/w, h0/h
    edges = edge_mask(small)
    density = np.count_nonzero(edges, axis=1)/w
    peak, floor = density.max(), np.percentile(density, 35)
    if peak < .035 or peak-floor < .035 or floor > .16:
        return None
    active = density >= max(.012, 4/w, floor+.20*(peak-floor))
    # Close small holes inside glyphs, not genuine whitespace between lines.
    active = cv2.morphologyEx(active.astype(np.uint8)[:,None], cv2.MORPH_CLOSE,
                              np.ones((3,1), np.uint8)).ravel().astype(bool)
    best = None
    for y, end in _runs(active):
        band_h = end-y
        if not 5 <= band_h <= .80*h:
            continue
        # Reject texture scattered across the picture and long solid graphic borders.
        neighbors = np.r_[density[max(0,y-band_h):y], density[end:min(h,end+band_h)]]
        if not neighbors.size or density[y:end].mean() < 2.0*neighbors.mean()+.012:
            continue
        joined = cv2.morphologyEx(edges[y:end], cv2.MORPH_CLOSE, np.ones((3,2), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(joined)
        glyphs = [(int(x), int(x+gw)) for x,top,gw,gh,n in stats[1:]
                  if max(4, .42*band_h) <= gh <= band_h and 2 <= gw <= 2.0*band_h
                  and n >= .09*gw*gh and top+gh >= .6*band_h]
        if len(glyphs) < 3:
            continue
        glyphs.sort()
        clusters = [[glyphs[0]]]
        current_right = glyphs[0][1]
        for item in glyphs[1:]:
            if item[0] - current_right > 2.3*band_h:
                clusters.append([])
                current_right = item[1]
            else:
                current_right = max(current_right, item[1])
            clusters[-1].append(item)
        for group in clusters:
            left, right = group[0][0], max(v[1] for v in group)
            if len(group) < 3 or right-left < 2.5*band_h:
                continue
            score = (right-left)*float(density[y:end].mean())
            window = [max(0, int((left-4)*sx)), max(0, int((y-4)*sy)),
                      min(w0, int(np.ceil((right+4)*sx))), min(h0, int(np.ceil((end+4)*sy)))]
            if best is None or score > best[0]:
                best = score, window
    return best[1] if best else None


def adaptive_detections(image, read, read_line, *, channel='raw'):
    """One raw ROI pass; bounded local retries. Recovered bands are proposals only."""
    from .ocr_spatial import tagged
    primary = tagged(read(image), channel)
    if primary:
        return [retry_color_box(image, d, read_line) for d in primary]
    window = chromatic_band_box(image)
    if window is None:
        return []
    x,y,r,bottom = window
    crop = image[y:bottom, x:r]
    _, distance = local_lab_distance(crop)
    recovered = []
    for d in read(_color_projection(distance)):
        if not _readable((d.text, d.confidence)) or d.confidence < .75:
            continue
        left,top,right,b = _pixel_window(crop.shape, d.box)
        if right <= left or b <= top:
            continue
        recovered.append(replace(d, box=[x+left,y+top,x+right,y+b],
            evidence=dict(d.evidence, source_channels=[channel,'lab_projection'],
                          chromatic_band_recovery=True, eligible_for_alignment=False)))
    return recovered
