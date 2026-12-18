"""Offline regression tests. Run with the installed virtual environment."""
import inspect,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
import creator as c
from public_video import checked

class ProfileTests(unittest.TestCase):
    def test_default_and_limits(self):
        self.assertEqual(inspect.signature(c.start).parameters['count'].default,10)
        for count in [0,21]:
            with self.assertRaises(ValueError):c.start('demo',count)
    def test_profile_links(self):
        self.assertEqual(c.parse_source('抖音号：demo_87'),('demo_87',None))
        self.assertEqual(c.parse_source('看看主页 https://www.douyin.com/user/demo123?modal_id=42'),(None,'demo123'))
        for bad in ['https://example.org/user/demo123','https://www.douyin.com/video/12345','https://evil.com@www.douyin.com/user/demo123','https://www.douyin.com:8123/user/demo123','../source']:
            with self.assertRaises(ValueError):c.parse_source(bad)
    def test_redirect_scope(self):
        for bad in ['https://abcdef.v1d.pkoplink.com/path','https://localhost/','file:///data']:
            with self.assertRaises(ValueError):checked(bad,True)
        with self.assertRaises(ValueError):checked('https://abcdef.v1d.pkoplink.com/path',True,'evil.example')
    def test_date_order(self):
        data=dict(candidates=[('old',True),('other',False),('two',False),('one',True),('one',True),('bad',False)],url='demo',handle='demo',notes=1,sec_uid='user')
        def metadata(vid):
            dates={'old':100,'other':500,'two':200,'one':300,'bad':0}
            return dict(id=vid,author='same name',sec_uid='user' if vid!='other' else 'different',title=vid,created=dates[vid],page_seconds=2,url='local'),[]
        r=c.verify(data,2,metadata)
        self.assertEqual([v['id'] for v in r['videos']],['one','two'])
        self.assertEqual(r['older_pinned'],['old'])
        self.assertEqual(r['duplicates'],1)
        self.assertEqual([a['id'] for a in r['excluded']],['other','bad'])
    def test_batch_paths(self):
        with self.assertRaises(ValueError):c.batch.batchdir('../x')
        with self.assertRaises(ValueError):c.batch.video('../x')
if __name__=='__main__':unittest.main()
