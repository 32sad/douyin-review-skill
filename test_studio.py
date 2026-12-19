"""Optional local smoke test. Install first. Run: py -3.11 test_studio.py

Reads only the bundled demo and the installation under LOCALAPPDATA.
Creates a demo report and three tracks in the local workbench. No downloads.
"""
import json
import os
import subprocess
import unittest
from pathlib import Path

BASE = Path(os.environ['LOCALAPPDATA']) / 'DouyinReviewKit'
DEMO = Path(__file__).resolve().with_name('demo.mp4')
STUDIO = BASE / 'studio2/studio.py'
PYTHON = BASE / '.venv/Scripts/python.exe'


def run(*args):
    result = subprocess.run(
        [str(PYTHON), '-X', 'utf8', '-I', str(STUDIO), *map(str, args)],
        capture_output=True, timeout=300, encoding='utf8', errors='replace',
    )
    if result.returncode:
        raise RuntimeError((result.stdout + result.stderr)[-600:])
    return json.loads(result.stdout)


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DEMO.is_file():
            raise FileNotFoundError('请在发布包运行，或先用 make_demo.py 生成 demo.mp4')
        cls.result = run('analyze', DEMO, '--mode', 'motion')
        cls.key = cls.result['id']

    def test_report(self):
        self.assertEqual(self.result['phase'], '完成')
        self.assertEqual(self.result['frames'], 90)
        self.assertTrue(Path(self.result['report']).is_file())
        self.assertTrue(Path(self.result['csv']).is_file())
        self.assertTrue(Path(run('frames', self.key, 0, '--count', 6)['image']).is_file())

    def measure(self, name, box):
        data = run('track', self.key, 0, 2, box, '--mode', 'motion', '--name', name)
        for kind in ('ae', 'csv', 'remotion'):
            self.assertTrue(Path(data[kind]).is_file())
        obj = json.loads((Path(self.result['folder']) / data['file']).read_bytes())
        self.assertEqual(len(obj['rows']), 60)
        return obj['rows']

    def test_three_layers(self):
        panel = self.measure('外框', '0.235,0.126,0.53,0.745')
        title = self.measure('文字', '0.376,0.35,0.242,0.21')
        boat = self.measure('小船', '0.378,0.57,0.064,0.15')
        self.assertLess(max(abs(r['scale_pct'] - 100) for r in panel), 1)
        self.assertAlmostEqual(max(r['scale_pct'] for r in title), 160, delta=5)
        self.assertAlmostEqual(max(r['dx'] for r in boat), 230, delta=5)
        self.assertAlmostEqual(boat[-1]['dx'], 215, delta=5)


if __name__ == '__main__':
    unittest.main()
