"""Candidate-only placement smoke test for the existing isolated dev.job lane.

Checks the actual Git checkout and pinned source, not an authority grant.
"""
import json, pathlib, subprocess, sys, unittest
HERE=pathlib.Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
from cu40_next_installed import candidate_revision
from cu40_next_adapters import verify_adopted_manifest_authority,verify_adopted_source_tree

class CandidatePlacementTests(unittest.TestCase):
    def test_tracked_source_and_native_cli(self):
        manifest=json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
        verify_adopted_manifest_authority(manifest)
        self.assertEqual(verify_adopted_source_tree(ROOT,manifest['blobs']),ROOT)
        head=subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
        self.assertEqual(candidate_revision(),head)
        for argv in ([sys.executable,'-B',str(HERE/'cu40_next_cli.py'),'--help'],[sys.executable,'-B','-m','scripts.cu40_next_cli','--help']):
            result=subprocess.run(argv,cwd=ROOT,check=True,capture_output=True,timeout=5)
            self.assertIn(b'--active-only',result.stdout)

if __name__=='__main__':unittest.main()
