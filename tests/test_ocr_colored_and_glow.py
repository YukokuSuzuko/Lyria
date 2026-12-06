"""v0.7.0 color OCR: actual synthetic pixels & provider paths, with deterministic model outputs."""
from copy import deepcopy
from dataclasses import asdict
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from lyricsync.model import Detection, Project, Visual
from lyricsync.ocr_preprocess import chromatic_band_box
from lyricsync.ocr_spatial import spatial_lines
from lyricsync.qc_ocr_cache import CachedOCR
from lyricsync.vision import RapidOCRProvider, Tracker, edge_mask, visibility_score, patch


def provider(read, line):
    p = RapidOCRProvider.__new__(RapidOCRProvider)
    p.preprocess = 'subtitle'
    p.signature = {'device':'cpu', 'fixture':'synthetic-color-v070'}
    p._recognize_input = read
    p._recognize_line_pixels = line
    return p


def paint(image, text, xy, color, width=2):
    cv2.putText(image, text, xy, cv2.FONT_HERSHEY_SIMPLEX, .80, color, width, cv2.LINE_8)


@pytest.mark.parametrize('background,ink', [
    ((76,76,76),(0,0,255)),             # gray / pure red
    ((162,178,110),(169,120,221)),       # mint / rose: <2 luma levels
])
def test_equiluminant_letter_shape_survives_tracking_and_then_disappears(background, ink):
    img=np.full((82,260,3), background, np.uint8)
    blank=img.copy()
    paint(img, 'COLOR', (48,51), ink)
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    assert int(gray.max())-int(gray.min()) <= 2
    box=[45,30,144,55]
    seed=edge_mask(patch(img,box))
    assert np.count_nonzero(seed)>=50
    assert visibility_score(seed,img,box)>.85 and visibility_score(seed,blank,box)==0
    tracker=Tracker(.1)
    tracker.feed(.1,img,[Detection('COLOR',box,.95)])
    tracker.feed(.2,img,[])
    assert tracker.active[0].shape_hits==1 and tracker.active[0].last==.2
    tracker.feed(.3,blank,[])
    assert len(tracker.active)==0


@pytest.mark.parametrize('score,reason', [(.72,'low_confidence'),(.90,'color_halo')])
def test_local_white_core_glow_recheck_keeps_raw_box_and_enters_qc_cache(score, reason):
    img=np.zeros((105,350,3),np.uint8)
    glyph = np.zeros_like(img)
    paint(glyph,'MOON',(48,67),(255,255,255))
    core = glyph[:,:,0] > 120
    # Explicitly synthesize a saturated glow footprint; text drawing APIs vary
    # in their antialiasing/thickness defaults across bundled OpenCV versions.
    halo = cv2.dilate(core.astype(np.uint8), np.ones((7,7),np.uint8)).astype(bool)
    img[halo] = (255,12,190)
    img[core] = (255,255,255)
    assert np.count_nonzero(halo & ~core)>100
    raw=Detection('M00N',[43,44,125,73],score)
    pristine=img.copy()
    reads=[]
    def detect(view):
        assert view is img
        return [raw]
    def single(view):
        reads.append(view.copy())
        return ('MOON',.97) if len(reads)==1 else ('M0ON',.80)
    result=provider(detect,single).recognize(img)
    assert len(result)==1 and result[0].text=='MOON'
    assert len(reads)==2 and reads[0].shape==(39,92,3)
    assert np.array_equal(reads[0][:,:,0],pristine[39:78,38:130].min(axis=2))
    assert np.array_equal(img,pristine) and raw.evidence=={} and raw.text=='M00N'
    item=result[0]
    assert item.box==raw.box and item.confidence==.97
    note=item.evidence['local_color_retry']
    assert (note['raw_text'],note['box'],note['raw_confidence'],note['reason'])==('M00N',raw.box,score,reason)
    assert [v['method'] for v in note['attempts']]==['minimum','lab_projection']
    data=[asdict(item)]
    assert CachedOCR.valid(data)
    for key,bad in [('window',[-1,0,12,3]),('raw_confidence',float('nan')),('attempts',[{}]*3),
                    ('selected','unknown'),('raw_text','z'*4097)]:
        mutation=deepcopy(data)
        mutation[0]['evidence']['local_color_retry'][key]=bad
        assert not CachedOCR.valid(mutation)


def test_high_confidence_single_color_no_extra_pass_and_weak_gains_do_not_replace():
    img=np.zeros((100,300,3),np.uint8)
    paint(img,'RED',(10,42),(0,0,255))
    raw=Detection('RED',[6,15,67,47],.97)
    line=Mock(side_effect=AssertionError('no unsolicited local OCR'))
    assert provider(lambda view:[raw],line).recognize(img)[0].text=='RED'
    raw.confidence=.85
    weak=provider(lambda view:[raw],Mock(side_effect=[('BED',.88),('???',.999)])).recognize(img)[0]
    assert (weak.text,weak.confidence)==('RED',.85)
    assert weak.evidence['local_color_retry']['selected']=='raw'


def test_pure_colored_ink_can_win_from_local_background_distance_not_minimum():
    img=np.zeros((100,250,3),np.uint8)
    paint(img,'BLUE',(43,65),(255,0,0))
    raw=Detection('8LUE',[39,41,112,70],.63)
    def single(view):
        # Minimum projection is entirely black for pure blue on black.
        return ('',0.) if not view.any() else ('BLUE', .98)
    d=provider(lambda view:[raw],single).recognize(img)[0]
    assert d.text=='BLUE' and d.box==raw.box
    assert d.evidence['local_color_retry']['selected']=='lab_projection'
    assert CachedOCR.valid([asdict(d)])


def test_two_colors_and_observed_gap_required_for_duet_split():
    def build(right_x, right_color):
        img=np.zeros((75,270,3),np.uint8)
        paint(img,'BLUE',(18,48),(255,60,0))
        paint(img,'PINK',(right_x,48),right_color)
        x2=right_x+60
        d=Detection('BLUEPINK',[14,26,x2,53],.97)
        calls=[]
        def local(box):
            calls.append(box)
            return ('BLUE' if box[0]<30 else 'PINK', .98)
        return spatial_lines([d], img, local), calls
    found,calls=build(119,(145,5,251))
    assert len(calls)==2 and [v.text for v in found]==['BLUE','PINK']
    assert found[0].box[2]<found[1].box[0] and found[0].box[1:4:2]==found[1].box[1:4:2]
    assert [v.evidence['color_split_from']['part'] for v in found]==[0,1]
    assert found[0].evidence['color_split_from']['text']=='BLUEPINK'
    assert CachedOCR.valid([asdict(v) for v in found])
    malformed=asdict(found[0]);malformed['evidence']['color_split_from']['part']=True
    assert not CachedOCR.valid([malformed])
    assert len(build(119,(255,60,0))[0])==1  # a word space alone
    assert len(build(81,(145,5,251))[0])==1   # a hue change alone


def test_empty_raw_pass_recovers_one_band_once_as_review_only():
    img=np.full((142,390,3),76,np.uint8)
    paint(img,'LYRIC MUSIC',(83,85),(0,0,255))
    window=chromatic_band_box(img)
    assert window is not None and window[1]>20 and window[3]<124
    x,y,r,b=window
    calls=[]
    def read(view):
        calls.append(view)
        if len(calls)==1:
            assert view is img
            return []
        assert view.shape==(b-y,r-x,3) and np.array_equal(view[:,:,0],view[:,:,2])
        return [Detection('LYRIC MUSIC',[2,1,r-x-1,b-y-2],.94)]
    item=provider(read,Mock(side_effect=AssertionError('not a re-read candidate'))).recognize(img)[0]
    assert len(calls)==2 and item.box==[x+2,y+1,r-1,b-2]
    assert item.evidence['chromatic_band_recovery'] is True
    assert item.evidence['eligible_for_alignment'] is False
    assert CachedOCR.valid([asdict(item)])
    from lyricsync.video_only import build_empty_translations
    project=Project(visuals=[Visual('v',item.text,1.,2.,item.box,.94,1,evidence=item.evidence)])
    assert not build_empty_translations(project) and not project.mappings


@pytest.mark.parametrize('kind',['blank','texture','stripe','checker'])
def test_no_text_no_blind_second_pass(kind):
    h,w=105,280
    yy,xx=np.indices((h,w))
    img=np.zeros((h,w,3),np.uint8)
    if kind=='texture':
        img=np.random.default_rng(47).integers(0,256,(h,w,3),dtype=np.uint8)
    elif kind=='stripe':
        img[45:52,20:-20]=(0,0,255)
    elif kind=='checker':
        img[((xx//8+yy//8)%2).astype(bool)]=(250,15,180)
    read=Mock(return_value=[])
    assert provider(read,Mock()).recognize(img)==[]
    assert read.call_count==1 and read.call_args.args[0] is img


@pytest.mark.parametrize('bilingual', [False, True], ids=['ocr-only', 'with-original-and-translation'])
def test_first_ocr_scan_never_promotes_band_only_track(tmp_path, monkeypatch, bilingual):
    """Run the actual desktop OCR job synchronously with a known detector failure.

    The synthetic video is really encoded, decoded and seeked. Only inference and
    UI job scheduling are replaced: scan, refinement, both matchers, candidate
    creation and the desktop completion/initial-seed guard run unchanged.
    """
    from types import SimpleNamespace
    import av
    from desktop_qt.controller import Bridge
    from lyricsync import vision
    from lyricsync.frames import FrameIndex
    from lyricsync.project_document import ProjectDocument

    image = np.full((174,426,3), 76, np.uint8)
    paint(image, 'LYRIC MUSIC', (100,94), (0,0,255))
    video = tmp_path/'band.mkv'
    with av.open(str(video), 'w') as mux:
        stream = mux.add_stream('ffv1', rate=10)
        stream.width, stream.height, stream.pix_fmt = 426, 174, 'bgr0'
        for _ in range(8):
            for packet in stream.encode(av.VideoFrame.from_ndarray(image, format='bgr24')):
                mux.mux(packet)
        for packet in stream.encode():
            mux.mux(packet)

    roi = [17,9,407,151]
    window = chromatic_band_box(image[9:151,17:407])
    assert window is not None
    def detect(view):
        if view.shape[:2] == (142,390):
            assert (view[:,:,0] != view[:,:,2]).any()  # original BGR, never minimum first
            return []
        h,w = view.shape[:2]
        assert (h,w) == (window[3]-window[1], window[2]-window[0])
        assert np.array_equal(view[:,:,0],view[:,:,2])
        return [Detection('LYRIC MUSIC',[2,1,w-1,h-2],.94)]
    engine = provider(detect, Mock(side_effect=AssertionError('no local re-read after recovery')))
    monkeypatch.setattr(vision, 'make_ocr', lambda settings, references: engine)
    project = Project(inputs={'video':str(video)}, video={'width':426,'height':174,'duration':.8})
    project.settings.update(roi=roi, sample_fps=5)
    if bilingual:
        for role, line in [('ktv','LYRIC MUSIC'), ('translation','译文')]:
            path = tmp_path/(role+'.txt')
            path.write_text(line,encoding='utf-8')
            project.inputs[role] = str(path)
    doc = ProjectDocument(project=project)
    index = FrameIndex([n/10 for n in range(8)], .8)
    produced = []
    def run_now(label, source, work, completed):
        assert source == 'ocr'
        bundle = work(lambda:False, lambda *args:None)
        produced.append(bundle)
        completed(bundle, None)
    host = SimpleNamespace(document=doc, storage_dir=tmp_path, media_controller=SimpleNamespace(index=index),
                           _valid_roi=Bridge._valid_roi, _candidate_job=None, _candidate_task={},
                           _start_candidate_job=run_now, _ocr_result_notice=Mock(), _candidate_install=Mock())
    Bridge._run_ocr(host)
    (record, cancelled, counts), = produced
    assert not cancelled and counts['tracks']==1 and counts['eligible']==counts['timed']==0
    observed, = record['evidence']['visuals']
    assert observed['text']=='LYRIC MUSIC'
    assert observed['box']==[17+window[0]+2, 9+window[1]+1, 17+window[2]-1, 9+window[3]-2]
    assert observed['evidence']['chromatic_band_recovery'] is True
    assert observed['evidence']['eligible_for_alignment'] is False
    assert all(o['evidence']['chromatic_band_recovery'] for o in observed['evidence']['components'])
    assert not any(r['provenance']['visual_ids'] for r in record['rows'])
    host._candidate_install.assert_not_called()
    assert host._ocr_result_notice.call_args.args[0]=='empty' and not doc.main_timeline
