import unittest
from pathlib import Path
from unittest.mock import patch
from course import adjacent_reference,sha
from export_study import control_table
import csv,io
from course import checked,progress,compile_plan,interpolate,REST,channels,topics,timing,prioritize

class TestCourse(unittest.TestCase):
    def setUp(self):
        self.plans={'20':{'intent':'test','keys':[dict(ms=200,AngleX=-32),
            dict(ms=2000,Cheek=.2),dict(ms=4500,EyeROpen=0)]}}
        self.verdict={'20':{'seen':True,'evidence':'saw','feeling':'test','lesson':'more',
                            'perceived':10,'satisfied':False}}

    def test_no_hands(self):
        self.assertEqual(len(topics),36)
        self.assertEqual(len(channels),22)
        for name in 'Gesture Gaming WaveWrist WaveSwing BookTilt BookLift PadLift Steer'.split():
            self.plans['20']['keys'][0][name]=0
            with self.assertRaises(ValueError):compile_plan(self.plans,[20])
            del self.plans['20']['keys'][0][name]

    def test_review_reference(self):
        good=dict(folder='14-006',sha256=sha(b'full'),targets=[20,80],
                  plans={'80':{}},verdict={'20':{'satisfied':False},'80':{'satisfied':True}})
        prev=dict(folder='14-037',verdict={'100':{'satisfied':False}})
        with patch.object(Path,'read_bytes',return_value=b'full'):
            path,brief=adjacent_reference(prev,[good,prev],100)
            self.assertEqual(path,Path('14-006/full.mp4'))
            self.assertIn('5–10 秒',brief)
            self.assertIn('80 档',brief)
            self.assertEqual(adjacent_reference(prev,[good,prev],50),(None,''))
        with patch.object(Path,'read_bytes',return_value=b'wrong video'):
            with self.assertRaises(AssertionError):adjacent_reference(prev,[good,prev],100)

    def test_catalog_labels(self):
        rows=list(csv.reader(io.StringIO(control_table().decode('utf-8-sig'))))
        self.assertTrue(all(len(r)==8 for r in rows))
        self.assertEqual(set(r[1] for r in rows[1:]),set(REST))
        self.assertEqual(set(r[1] for r in rows if r[2].startswith('Param')),set(channels))
        self.assertTrue(any(r[1]=='LipCurve' and r[0]=='独立渲染器扩展' and not r[2] for r in rows))

    def test_rest_and_timing(self):
        track,=compile_plan(self.plans,[20],hold=False)
        self.assertEqual(interpolate(track,0),REST)
        self.assertEqual(interpolate(track,5000),REST)
        self.assertEqual(interpolate(track,2000)['AngleX'],-32)
        self.assertEqual(interpolate(track,4500)['EyeROpen'],0)
        self.assertEqual(interpolate(track,4500)['EyeLOpen'],1)
        for t in [75,2000,5100]:
            self.plans['20']['keys'][0]['ms']=t
            with self.assertRaises(ValueError):compile_plan(self.plans,[20])

    def test_must_see_all(self):
        with self.assertRaises(ValueError):checked(self.verdict,[20,50])
        self.verdict['20'].update(seen=False,satisfied=True)
        with self.assertRaises(ValueError):checked(self.verdict,[20])
        self.verdict['20'].update(seen=True,satisfied='true')
        with self.assertRaises(ValueError):checked(self.verdict,[20])

    def test_placement_optional_and_bounded(self):
        track,=compile_plan(self.plans,[20])
        for k in ('PositionX','PositionY','Approach'):
            self.assertEqual(interpolate(track,2500)[k],0)
        row=self.plans['20']['keys'][0]
        row.update(Approach=.18,PositionY=-.15,PositionX=.13)
        track,=compile_plan(self.plans,[20])
        self.assertAlmostEqual(interpolate(track,100)['Approach'],.09)
        self.assertAlmostEqual(interpolate(track,2500)['PositionY'],-.15)
        row['PositionX']=.14
        with self.assertRaises(ValueError):compile_plan(self.plans,[20])

    def test_score_does_not_imply_satisfaction(self):
        self.verdict['20']['perceived']=20
        entry={'idx':2,'folder':'02-001','verdict':checked(self.verdict,[20])}
        self.assertEqual(progress([entry]),{})
        self.verdict['20']['satisfied']=True
        self.assertEqual(progress([entry]),{'02-20':'02-001'})
        entry['retired']={'20':'visual defect'}
        self.assertEqual(progress([entry]),{})

    def test_face_color_does_not_carry_over(self):
        self.plans['20']['keys'][1].update(FaceBlue=.79)
        self.plans['50']={'intent':'test','keys':[dict(ms=150,AngleX=8),dict(ms=250,Cheek=1),dict(ms=700,Cheek=0)]}
        a,b=compile_plan(self.plans,[20,50])
        self.assertAlmostEqual(interpolate(a,5000)['FaceBlue'],.79)
        self.assertEqual(interpolate(b,0)['FaceBlue'],1)
        self.plans['20']['keys'][1].update(FaceRed=-1)
        with self.assertRaises(ValueError):compile_plan(self.plans,[20,50])

    def test_timing_choice(self):
        self.plans['20'].update(seconds=6,framing='upper')
        self.assertEqual(timing(self.plans,[20],'close'),(6,'upper'))
        for value in (11,-2,0,True,4.5,'4'):
            self.plans['20']['seconds']=value
            with self.assertRaises(ValueError):timing(self.plans,[20],'close')
        self.plans['20'].update(seconds=3,framing='upper')
        with self.assertRaises(ValueError):compile_plan(self.plans,[20],seconds=3)

    def test_rotation(self):
        prior=[{'targets':[20,50,80,100]}]*12
        self.assertEqual(prioritize([50,80,100],prior),[50])
        prior.append({'targets':[50]})
        self.assertEqual(prioritize([50,80,100],prior),[80])
        prior.append({'targets':[80]})
        self.assertEqual(prioritize([50,80,100],prior),[100])

    def test_actor_controls_start_and_end(self):
        self.plans["20"]["keys"][0].update(ms=0,MouthForm=-.74)
        track,=compile_plan(self.plans,[20])
        self.assertEqual(interpolate(track,0)["MouthForm"],-.74)
        self.assertEqual(interpolate(track,5000)["MouthForm"],-.74)
        self.plans["20"]["keys"][-1].update(ms=5000,MouthForm=.35)
        track,=compile_plan(self.plans,[20])
        self.assertAlmostEqual(interpolate(track,5000)["MouthForm"],.35)
        self.assertEqual(REST["MouthForm"],0)

    def test_rotation_among_long_running_topics(self):
        from course import next_priority
        entries=[dict(idx=14,at='10:00')]*76 + [dict(idx=22,at='10:05')]*48
        self.assertLess(next_priority(14, entries), next_priority(22, entries))
        entries.append(dict(idx=14,at='10:09'))
        self.assertLess(next_priority(22, entries), next_priority(14, entries))

    def test_directing_notes_distinct_from_review(self):
        from from_observation import reference_review
        labels=['everyday','mouth','peak','anger','panic','focus','check']
        notes={key:'note_'+key for key in labels}
        review=reference_review(notes,22)
        self.assertIn('note_panic', review)
        self.assertIn('note_peak', review)
        self.assertNotIn('note_anger', review)
        self.assertNotIn('note_focus', review)

    def test_unavailable_cache_uses_original_request(self):
        from study import cached_reference
        self.assertEqual(cached_reference(None,b'test'),('cat',b'test'))
        with patch.object(Path,'exists',return_value=False):
            self.assertEqual(cached_reference(Path('media.mp4'),b'test'),('cat',b'test'))
