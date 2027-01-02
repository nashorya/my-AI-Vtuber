import json
from contextlib import chdir
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from from_observation import own_note
from study import cached_reference, encode, save, sha


class ReferenceTests(unittest.TestCase):
    def test_round_trip_preserves_real_video_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            clip=folder/'source.mp4'
            clip.write_bytes(b'123')
            job='b'+'a'*16
            save(folder/(job+'.in'),dict(videos=['MTIz']))
            save(folder/'watch.json',dict(job=job,mp4_sha256=sha(clip.read_bytes())))
            request=encode(dict(prompt='回看',videos=['MTI=','MTIz'])).encode()
            command,packet=cached_reference(clip,request)
            self.assertEqual(json.loads(packet)['videos'],['MTI='])
            output=subprocess.check_output(command,cwd=tmp,shell=True,input=packet)
            self.assertEqual(output,request)
            clip.write_bytes(b'new')
            self.assertEqual(cached_reference(clip,request),('cat',request))

    def test_review_must_match_selected_video(self):
        rec=dict(video='everyday/2/full.mp4',sha256=sha(b'clip'),
                 verdict=dict(satisfied=True,seen=True,lesson='微微歪头'))
        answer=dict(answer=rec['verdict'],mp4_sha256=rec['sha256'],model='gemini-helium-low')
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            Path("everyday/2").mkdir(parents=True)
            save("everyday/selection.json", rec)
            save("everyday/2/review.json", answer)
            with patch.object(Path,'read_bytes',return_value=b'clip'):
                self.assertIn('微微歪头',own_note())
            with patch.object(Path,'read_bytes',return_value=b'different'):
                with self.assertRaises(AssertionError):own_note()
