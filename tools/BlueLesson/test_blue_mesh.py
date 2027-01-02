import unittest
import numpy as np
from blue_mesh import changed, deform, extra_controls,lip_weight,lip_profile, render_pose


class TestCorePath(unittest.TestCase):
    def test_resolved_render_order_apis(self):
        from types import SimpleNamespace
        from blue_mesh import render_order_api

        old = SimpleNamespace(csmGetDrawableRenderOrders=object())
        new = SimpleNamespace(csmGetRenderOrders=object())
        self.assertEqual(render_order_api(old), "DrawableRenderOrders")
        self.assertEqual(render_order_api(new), "RenderOrders")
        new.csmGetDrawableRenderOrders = object()
        self.assertEqual(render_order_api(new), "RenderOrders")
        with self.assertRaisesRegex(RuntimeError, "csmGetDrawableRenderOrders"):
            render_order_api(SimpleNamespace(csmGetDrawableDrawOrders=object()))

    def test_core_is_local_and_explicit(self):
        import os
        from pathlib import Path
        from unittest.mock import patch
        from blue_mesh import core_path

        with patch.dict(os.environ, {"BLUE_CUBISM_CORE": ""}):
            self.assertIsNone(core_path())
            for bad in ("lib.dll", "https://example.invalid/Core.dll", str(Path(__file__).resolve() / "missing")):
                os.environ["BLUE_CUBISM_CORE"] = bad
                with self.assertRaises(ValueError):
                    core_path()
            path = str(Path(__file__).resolve())
            os.environ["BLUE_CUBISM_CORE"] = path
            self.assertEqual(core_path(), path)


class TestBlinkWing(unittest.TestCase):
    @staticmethod
    def rig():
        mesh = TestMesh().sample()
        x, y = np.meshgrid(np.linspace(-.016, .022, 14), np.linspace(.015, -.014, 9))
        left = np.stack([x + .03, y + .02], axis=-1).astype(np.float32)
        mesh['EyelashL'] = left.reshape(-1, 2)
        right = left[:, ::-1].copy()
        right[..., 0] *= -1
        mesh['EyelashR'] = right.reshape(-1, 2)
        return mesh

    def test_blink_changes_only_outer_five_columns_on_the_active_eye(self):
        for active in "LR":
            pose = {'Eye'+active+'Open': .447, 'BrowNear': .7, 'LidSlope': -.25}
            before = deform(self.rig(), dict(pose, _revision=8))
            after = deform(self.rig(), dict(pose, _revision=9))
            key = 'Eyelash' + active
            for part in before:
                if part != key:
                    np.testing.assert_array_equal(after[part], before[part])
            direction = 1 if active == 'L' else -1
            original, fixed = (p[key].reshape(9, 14, 2)[:, ::direction]
                               for p in (before, after))
            np.testing.assert_array_equal(fixed[:, :9], original[:, :9])
            self.assertTrue(np.all(np.diff(fixed[:, 9:, 1], axis=0) < 0))
            # The bottom tip of the wing must rise toward the eyelid.
            self.assertGreater(fixed[-1, 10, 1] - original[-1, 10, 1], .006)

    def test_rest_and_smile_match_revision_eight(self):
        for v in (1., .82, .15, 0.):
            pose = dict(EyeLOpen=v, EyeROpen=v)
            before = deform(self.rig(), dict(pose, _revision=8))
            after = deform(self.rig(), dict(pose, _revision=9))
            for key in before:
                np.testing.assert_array_equal(before[key], after[key])

    def test_head_roll_and_mirrored_lashes(self):
        pose = dict(_revision=9, EyeLOpen=.351, EyeROpen=.351)
        base = deform(self.rig(), pose)
        a = base['EyelashL'].reshape(9, 14, 2)
        b = base['EyelashR'].reshape(9, 14, 2)[:, ::-1]
        np.testing.assert_allclose(a, b * [-1, 1], atol=1.e-7)
        rot = np.array([[.8, .6], [-.6, .8]], dtype=np.float32)
        rolled = deform({k: v @ rot for k, v in self.rig().items()}, pose)
        for k in ('EyelashL', 'EyelashR'):
            np.testing.assert_allclose(rolled[k], base[k] @ rot, atol=1.e-7)

    def test_continuous_blink_weight(self):
        from blue_mesh import wing_weight

        weights = np.array([wing_weight(x) for x in np.linspace(.35, 1., 651)])
        self.assertEqual(weights[0], 1.)
        self.assertEqual(weights[-1], 0.)
        self.assertTrue(np.all(np.diff(weights) <= 0.))
        self.assertLess(np.max(np.abs(np.diff(weights))), .005)


class TestMesh(unittest.TestCase):
    def test_v7_eyelids_preserve_source_and_saved_revisions(self):
        source = dict(EyeLOpen=.25, EyeROpen=.30, ClosedArc=-.42, MouthOpenY=.28)
        before = source.copy()
        self.assertEqual(render_pose(source, 7),
                         dict(before, _revision=7, EyeLOpen=.15, EyeROpen=.35))
        self.assertEqual(render_pose(source, 6), dict(before, _revision=6))
        self.assertEqual(source, before)

    def test_v7_eyelid_sweep_keeps_safe_openings_and_blinks(self):
        openings = [i / 1000 for i in range(1001)]
        result = [render_pose(dict(EyeLOpen=x), 7)["EyeLOpen"] for x in openings]
        self.assertEqual(result, sorted(result))
        for x, y in zip(openings, result):
            self.assertFalse(.15 < y < .35)
            if x <= .15 or x >= .35:
                self.assertEqual(y, x)

    def sample(self):
        data = {}
        for label, x in (("R", -.03), ("L", .03)):
            for mesh in ("Eyebrow","Irides","Eyewhite","Eyelash","EyeClose"):
                data[mesh+label] = np.array([(x-.01,.02),(x,.022),(x+.01,.02)], dtype=np.float32)
        for mesh in ("MouthClose","FaceDetail","FaceDetail2","FaceDetail3","FaceDetail4","FaceDetail5"):
            data[mesh] = np.array([[-.009,0.],[0.,.002],[.009,0.]], dtype=np.float32)
        data["HandwearR"] = np.array([[-.1,-.2]], dtype=np.float32)
        return data

    def test_neutral(self):
        original = self.sample()
        adjusted = deform(self.sample(),{})
        for mesh in original:
            np.testing.assert_array_equal(original[mesh],adjusted[mesh])
        self.assertEqual(changed({"20":{"keys":[{k:v[2] for k,v in extra_controls.items()}]}}),[])
        self.assertEqual(changed({"50":{"keys":[{"LidSlope":.3},{"LidSlope":0,"InnerR":.8}]}}),["InnerR","LidSlope"])

    def test_direction_and_isolation(self):
        mesh = deform(self.sample(),{"InnerL":-1,"InnerR":-1,"LidSlope":-1,"LipCurve":-1})
        for label in ("Eyebrow","Eyelash","Eyewhite"):
            self.assertLess(mesh[label+"L"][0,1],mesh[label+"L"][-1,1])
            self.assertLess(mesh[label+"R"][-1,1],mesh[label+"R"][0,1])
        self.assertLess(mesh["MouthClose"][0,1],0)
        np.testing.assert_array_equal(mesh["HandwearR"],self.sample()["HandwearR"])

    def test_turn_and_nod_share_rigid_groups(self):
        original = self.sample()
        tilted = deform(self.sample(),dict(Turn=.96,Nod=-.76,Lean=-.56))
        for group in (['MouthClose', 'FaceDetail', 'FaceDetail5'],
                      ['EyewhiteL', 'IridesL','EyelashL'],
                      ['EyewhiteR', 'IridesR','EyeCloseR']):
            before = np.concatenate([original[name] for name in group])
            after = np.concatenate([tilted[name] for name in group])
            def distances(v):
                return np.linalg.norm(v[:,None,:]-v[None,:,:],axis=2)
            np.testing.assert_allclose(distances(after),distances(before),atol=1e-7)
        np.testing.assert_array_equal(tilted['HandwearR'], original['HandwearR'])

    def test_cheeks_and_brows_do_not_resize_eyes_or_mouth(self):
        base=self.sample()
        base['Face']=np.array([[-.045,-.012],[.045,-.012],[0,-.012]],dtype=np.float32)
        result=deform({k:v.copy() for k,v in base.items()},dict(Puff=1,BrowFlat=1))
        for name in ('MouthClose','EyewhiteR','IridesL','EyelashL'):
            np.testing.assert_allclose(result[name],base[name],atol=1e-7)
        self.assertLess(result['Face'][0,0],base['Face'][0,0])
        self.assertGreater(result['Face'][1,0],base['Face'][1,0])
        self.assertEqual(result['Face'][2,0],0)

    def test_legacy_neutral_composition(self):
        old=deform(self.sample(),dict(BrowNear=.2,Clench=.6))
        new=deform(self.sample(),dict(BrowNear=.2,Clench=.6,Turn=0,Nod=0,Lean=0))
        for name in old:
            np.testing.assert_array_equal(old[name],new[name])
        self.assertEqual(changed({'50':{'keys':[dict(ms=0,Turn=.35,Nod=.4,Lean=-.4)]}}),['Lean','Nod','Turn'])

    def test_local_oscillation_is_opt_in_and_bounded(self):
        from blue_mesh import oscillation
        raw={'LipSlant':.3,'ShrugL':.91,'ShrugR':-.8,'PulseHz':4}
        self.assertIs(oscillation(raw,.123),raw)
        for t in np.linspace(0,1,48):
            p=oscillation(dict(raw,LipPulse=1,ShoulderPulse=1),t)
            for k,limit in [('LipSlant',.47),('ShrugL',.28),('ShrugR',.28)]:
                self.assertLessEqual(abs(p[k]),1)
                self.assertLessEqual(abs(p[k]-raw[k]),limit+1e-7)

    def test_spinal_pulse_preserves_face_and_anchor(self):
        original=self.sample()
        for t in np.linspace(0,1,24):
            data=self.sample()
            data['Topwear']=np.array([[0.,.081],[0.,.228]],dtype=np.float32)
            result=deform(data,dict(ChestPulse=1,PulseHz=2.5),t)
            shift=result['MouthClose'][0]-original['MouthClose'][0]
            self.assertAlmostEqual(shift[0],0.)
            self.assertLessEqual(abs(shift[1]),.00641)
            for key in ('MouthClose','EyewhiteL','IridesR','EyebrowR'):
                np.testing.assert_allclose(result[key],original[key]+shift,atol=1e-7)
            self.assertAlmostEqual(result['Topwear'][0,1],.081)
            self.assertAlmostEqual(result['Topwear'][1,1],.228+.0086*np.sin(t*5*np.pi))
            np.testing.assert_array_equal(result['HandwearR'],original['HandwearR'])

    def test_one_shoulder(self):
        model=self.sample()
        model['Topwear']=np.array([[-.063,.23],[.063,.23],[0.,.23]],dtype=np.float32)
        result=deform(model,{'ShrugL':1,'ShrugR':0})
        np.testing.assert_allclose(result['Topwear'][:,1],[.23,.242,.23],atol=1e-7)
        np.testing.assert_array_equal(result['HandwearR'],self.sample()['HandwearR'])

    def test_local_axes(self):
        settings = {"LidSlope":.7,"LipCurve":-.8,"LookX":.3,"IrisSize":.8,"InnerL":.4,"InnerR":-.6}
        rotate = np.array([[.8,.6],[-.6,.8]], dtype=np.float32)
        expected = deform(self.sample(),settings)
        actual = deform({k:v@rotate for k,v in self.sample().items()},settings)
        for name in expected:
            np.testing.assert_allclose(expected[name]@rotate,actual[name],atol=1e-6)

    def test_tuck_and_independent_corners(self):
        self.assertEqual(lip_weight(dict(LipTuck=1.)),1.)
        self.assertEqual(lip_weight(dict(LipTuck=1.,MouthOpenY=.3)),0.)
        original=self.sample()['MouthClose']
        m=deform(self.sample(),dict(CornerL=-1.))['MouthClose']
        np.testing.assert_array_equal(original[:2],m[:2])
        self.assertLess(m[-1,1],original[-1,1])
        m=deform(self.sample(),dict(CornerR=1.))['MouthClose']
        np.testing.assert_array_equal(original[1:],m[1:])
        self.assertGreater(m[0,1],original[0,1])

    def test_recoil(self):
        m=deform(self.sample(),dict(Recoil=1.))
        self.assertLess(m['EyewhiteR'][0,1],self.sample()['EyewhiteR'][0,1])
        np.testing.assert_array_equal(m['HandwearR'],self.sample()['HandwearR'])

    def test_brow_distance_and_lash_shape(self):
        m=self.sample()
        m['EyebrowL'][:,1]+=.03
        m['EyebrowR'][:,1]+=.03
        m=deform(m,dict(BrowNear=.9,LashFlat=.6))
        self.assertLess(m['EyebrowL'][:,1].mean(),.04)
        self.assertGreater(m['EyebrowL'][:,1].min(),m['EyelashL'][:,1].max())
        self.assertLess(m['EyelashR'][1,1],.022)
        np.testing.assert_array_equal(m['IridesL'],self.sample()['IridesL'])

    def test_mouth_profile_boundaries(self):
        for strength in np.linspace(0,1,21):
            p=dict(_revision=4,Clench=strength,LipCurve=-1.,LipWidth=2.1,Press=1.-strength)
            w,b,h=lip_profile(p)
            self.assertLess(w,.012)
            self.assertLess(abs(b),.0025)
            self.assertLess(h,.0012)
            self.assertEqual(lip_weight(p),1.)
        self.assertEqual(lip_weight(dict(_revision=4)),0.)
        # Subtle jaw tension now opens only a tiny gap. A strong native
        # downturn uses one connected line, even when Press is omitted.
        self.assertEqual(lip_weight(dict(_revision=4,LipCurve=-1.)),1.)
        self.assertEqual(lip_profile(dict(Clench=0.))[2],0.)
        self.assertLess(lip_profile(dict(Clench=.5))[2],.00035)
        self.assertEqual(lip_weight(dict(_revision=2,LipCurve=-1.)),0.)


class TestNaturalFace(unittest.TestCase):
    def test_legacy_and_quiet_reaction(self):
        from blue_mesh import facial_response
        for version in range(1,5):
            raw=dict(_revision=version,LidSize=1.24,IrisSize=.65,LipWidth=1.78)
            self.assertEqual(facial_response(raw),raw)
        raw=dict(_revision=5,EyeLOpen=0,EyeROpen=0,ClosedArc=-.45,LipCurve=.55,
                 MouthForm=.5,Cheek=.35,AngleZ=5.5,BodyAngleZ=3.2,Shoulders=.18)
        self.assertEqual(facial_response(raw),raw)

    def test_panic_100_combined_controls(self):
        from blue_mesh import facial_response
        raw=dict(_revision=5,LidSize=1.24,IrisSize=.65,LidSlope=.65,
                 EyeBallX=-.95,LookX=-.90,EyeLOpen=1.,EyeROpen=1.,
                 LipCurve=-1.,LipWidth=1.78,LipHeight=1.45,MouthOpenY=.82,
                 MouthForm=-.9,Clench=.98,Bow=.48,Shoulders=1.,BodyAngleZ=-4.2)
        original=raw.copy()
        p=facial_response(raw)
        self.assertEqual(raw,original)
        self.assertGreater(p['IrisSize']/p['LidSize'],.89)
        self.assertLess(p['IrisSize'],1.)
        self.assertTrue(1.<p['LidSize']<=1.047)
        self.assertTrue(1.<p['LipWidth']<=1.16)
        self.assertTrue(1.<p['LipHeight']<=1.105)
        self.assertTrue(-.2<p['LookX']<0)
        self.assertLess(lip_profile(p)[2],.00073)
        for k in ('EyeBallX','EyeLOpen','EyeROpen','MouthOpenY','MouthForm','Bow','Shoulders','BodyAngleZ'):
            self.assertEqual(raw[k],p[k])

    def test_soft_bounds_are_smooth_and_monotone(self):
        from blue_mesh import soft_limit
        x=np.linspace(-1.,1.,1001)
        y=np.array([soft_limit(v,.22,.47) for v in x])
        self.assertTrue(np.all(np.diff(y)>=0))
        np.testing.assert_allclose(y,-y[::-1],atol=1e-12)
        self.assertAlmostEqual((soft_limit(.220001,.22,.47)-.22)/1e-6,1.,places=6)

    def test_asymmetric_eyes_and_opposite_corrections(self):
        from blue_mesh import facial_response
        p=facial_response(dict(_revision=5,EyeLOpen=0.,EyeROpen=1.,
                              EyeBallY=-.9,LookY=.30,EyeBallX=.91,LookX=.3))
        self.assertEqual(p['EyeLOpen'],0.)
        self.assertEqual(p['EyeROpen'],1.)
        self.assertEqual(p['LookY'],.3)
        self.assertLess(p['LookX'],.3)

    def test_asymmetric_corner_has_no_jump_when_crossing_zero(self):
        sample=TestMesh()
        p=dict(_revision=5,LipCurve=.55)
        a=deform(sample.sample(),p)['MouthClose']
        b=deform(sample.sample(),dict(p,CornerL=1.e-7))['MouthClose']
        np.testing.assert_allclose(a,b,atol=1e-8)


class TestMouthTransition(unittest.TestCase):
    @staticmethod
    def model():
        mesh = TestMesh().sample()
        for name in mesh:
            if name.startswith("FaceDetail"):
                mesh[name] = np.array([[-.011, -.002], [0., -.004], [.011, -.002]],
                                      dtype=np.float32)
        mesh["MouthClose"][:, 1] = 0.
        return mesh

    def test_shallow_smile_keeps_expression_without_stretching_tips(self):
        raw = self.model()
        pose = dict(MouthForm=.96, MouthOpenY=.20, LipCurve=.68)
        legacy = deform(self.model(), dict(pose, _revision=5))
        fixed = deform(self.model(), dict(pose, _revision=6))
        def rise(points):
            delta = points["FaceDetail3"] - raw["FaceDetail3"]
            return delta[0, 1] - delta[1, 1]
        self.assertAlmostEqual(rise(legacy), .006 * .68 * (.011/.009)**2)
        self.assertGreater(rise(fixed), .0005)
        self.assertLess(rise(fixed), .0018)
        for part in ("EyewhiteL", "IridesR", "HandwearR", "EyelashR"):
            np.testing.assert_array_equal(legacy[part], fixed[part])

    def test_blend_tracks_one_center_and_preserves_layer_order(self):
        for t in (.015, .05, .075, .115, .145):
            motion = dict(_revision=6, MouthOpenY=t, Press=.85)
            saved = motion.copy()
            points = deform(self.model(), motion)
            mid = points['MouthClose'][:, 1].mean()
            oral = points['FaceDetail3'][:, 1]
            self.assertAlmostEqual(mid, (oral.min()+oral.max())/2, delta=.0003)
            self.assertGreater(oral[0], oral[1])
            for name in ("FaceDetail", "FaceDetail2", "FaceDetail4", "FaceDetail5"):
                np.testing.assert_allclose(points[name], points['FaceDetail3'], atol=1e-8)
            self.assertEqual(saved, motion)

    def test_blend_has_no_jump_at_either_end(self):
        for t in (0., .00001, .14999, .15):
            def sample(value):
                return deform(self.model(), dict(_revision=6, MouthOpenY=value, LipCurve=.4))
            a, b = sample(t), sample(t+.00001)
            for name in ("MouthClose", "FaceDetail3"):
                np.testing.assert_allclose(a[name], b[name], atol=.000002)
        closed = deform(self.model(), dict(_revision=6, MouthOpenY=0., Press=.8))
        np.testing.assert_allclose(closed["MouthClose"], self.model()["MouthClose"])
        opened = deform(self.model(), dict(_revision=6, MouthOpenY=.2))
        np.testing.assert_allclose(opened["FaceDetail3"], self.model()["FaceDetail3"])
