"""Fictional geographic bounds; no external connections or owner files."""
from pathlib import Path
import struct
import io
import json
import urllib.error
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from offline_basemap import ARCHIVE, archive_info, build_url, extract, regional_bounds, status, latest_build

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

    def test_select_latest_published_build_without_guessing_date(self):
        rows=[{'key':'20260102.pmtiles'},{'key':'20260101.pmtiles'},
              {'key':'29990101.pmtiles'},{'key':'https://example.invalid/20260103.pmtiles'},
              {'key':'20260231.pmtiles'},{'key':'20260103.layerstats.parquet'}]
        def opener(request,timeout):
            self.assertEqual(request.full_url,'https://build-metadata.protomaps.dev/builds.json')
            return io.BytesIO(json.dumps(rows).encode())
        self.assertEqual(latest_build(opener=opener),'20260102')

    def test_unavailable_build_inventory_has_specific_error(self):
        def unavailable(*args,**kwargs):
            raise urllib.error.URLError('private transport details')
        with self.assertRaisesRegex(ValueError,'Protomaps: listen'):
            latest_build(opener=unavailable)
        with self.assertRaisesRegex(ValueError,'Protomaps: listen'):
            latest_build(opener=lambda *args,**kwargs:io.BytesIO(b'[]'))

    def test_local_tile_renderer_draws_fictional_geometry(self):
        from offline_tiles import render,tile_id
        def var(v):
            out=bytearray()
            while v>=128:out.append((v&127)|128);v>>=7
            out.append(v)
            return bytes(out)
        def field(n,v):
            return var(n*8+2)+var(len(v))+v if isinstance(v,bytes) else var(n*8)+var(v)
        feature=field(3,2)+field(4,b''.join(var(v) for v in [9,0,0,10,100,100]))
        layer=field(1,b'roads')+field(2,feature)+field(5,256)
        svg=render(field(3,layer),15)
        self.assertIn(b'M0.0,0.0 L50.0,50.0',svg)
        from offline_tiles import label_anchor
        self.assertEqual(label_anchor([[(0,16),(256,16)]],(32,0,32)),(48,16))
        self.assertEqual(label_anchor([[(0,100),(256,100)]],(32,0,32)),None)
        child=render(field(3,layer),18,(0,0,32))
        self.assertIn(b'viewBox="0 0 32 32"',child)
        named=field(3,2)+field(2,b'\\x00\\x00')+field(4,b''.join(var(v) for v in [9,0,32,10,512,0]))
        named_layer=field(1,b'roads')+field(2,named)+field(3,b'name')+field(4,field(1,b'Test'))+field(5,256)
        full=render(field(3,named_layer),15)
        zoom=render(field(3,named_layer),18,(0,0,32))
        self.assertIn(b'font-size="10.0"',full)
        self.assertIn(b'font-size="1.25"',zoom)
        self.assertIn(b'>Test</text>',zoom)
        self.assertEqual([tile_id(1,x,y) for x,y in [(0,0),(0,1),(1,1),(1,0)]],[1,2,3,4])
