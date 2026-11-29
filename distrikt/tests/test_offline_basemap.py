"""Fictional geographic bounds; no external connections or owner files."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from offline_basemap import ARCHIVE, archive_info, build_url, extract, regional_bounds, status

POINTS = [[10.001,55.001],[10.01,55.001],[10.01,55.01]]


def fake_archive(path,bounds):
    h=bytearray(127)
    h[:8]=b'PMTiles\x03'
    struct.pack_into('<QQQQQQQQ',h,8,127,1,128,1,129,0,129,1)
    h[99:102]=bytes([1,0,15])
    struct.pack_into('<iiii',h,102,*(round(v*1e7) for v in bounds))
    Path(path).write_bytes(h+b'abc')


class OfflineBasemapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.cli=self.root/'fictional-pmtiles'
        self.cli.touch()
        self.bounds=regional_bounds(POINTS)
        self.calls=[]

    def run_fake(self,args,**kwargs):
        self.calls.append((args,kwargs))
        if args[1]=='extract':
            fake_archive(args[3],self.bounds)

    def test_regional_extract_has_fixed_source_and_verified_atomic_replacement(self):
        progress=[]
        result=extract(self.root,POINTS,'20260101',self.cli,runner=self.run_fake,progress=lambda **kw:progress.append(kw))
        self.assertEqual([a[0][1] for a in self.calls],['extract','verify'])
        self.assertEqual(self.calls[0][0][2],'https://build.protomaps.com/20260101.pmtiles')
        self.assertIn('--download-threads=2',self.calls[0][0])
        self.assertTrue(all(kw['check'] and kw['timeout']>0 for _,kw in self.calls))
        self.assertEqual([p['completed'] for p in progress],[0,1,2])
        self.assertTrue(result['bounds_cover_area'])
        self.assertTrue(status(self.root,POINTS)['bounds_cover_area'])
        self.assertFalse(status(self.root,[[11,56],[11.01,56],[11,56.01]])['bounds_cover_area'])
        self.assertEqual(list(self.root.glob('.offline-basemap-*')),[])

    def test_failure_keeps_previous_archive(self):
        target=self.root/ARCHIVE
        fake_archive(target,self.bounds)
        before=target.read_bytes()
        def fail(args,**kw):
            self.run_fake(args,**kw)
            if args[1]=='verify':raise subprocess.CalledProcessError(1,args)
        with self.assertRaises(ValueError):extract(self.root,POINTS,'20260101',self.cli,runner=fail)
        self.assertEqual(target.read_bytes(),before)
        self.assertEqual(list(self.root.glob('.offline-basemap-*')),[])

    def test_missing_coverage_and_invalid_input(self):
        target=self.root/ARCHIVE
        target.write_bytes(b'incomplete')
        self.assertFalse(status(self.root,POINTS)['available'])
        with self.assertRaises(ValueError):archive_info(target)
        for bad in ('https://example.invalid','20260231','29990101'):
            with self.assertRaises(ValueError):build_url(bad)
        for bad in ([],[[0,0],[1,1],[float('nan'),0]],[[0,0],[100,0],[100,50]]):
            with self.assertRaises(ValueError):regional_bounds(bad)

    def test_wrong_area_does_not_replace_existing_file(self):
        target=self.root/ARCHIVE
        fake_archive(target,self.bounds)
        before=target.read_bytes()
        def wrong(args,**kwargs):
            if args[1]=='extract':fake_archive(args[3],(11,56,11.1,56.1))
        with self.assertRaises(ValueError):extract(self.root,POINTS,'20260101',self.cli,runner=wrong)
        self.assertEqual(target.read_bytes(),before)
