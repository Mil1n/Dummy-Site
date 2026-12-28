import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import control_monitor as m


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = 1800000000

    def tearDown(self):
        self.temp.cleanup()

    def test_strict_response_and_fixed_request(self):
        body = json.dumps(m.EXPECTED).encode()
        self.assertEqual(m.validate_response(200, 'application/json; charset=utf-8', body), 'ok')
        for value in [b'{}', b'{"status":"ok","service":"Other"}', b'{"status":"ok","service":"MilinCloud demo","extra":1}', b'{"status":"ok","status":"ok","service":"MilinCloud demo"}', b'\xff']:
            self.assertEqual(m.validate_response(200, 'application/json', value), 'invalid_response')
        self.assertEqual(m.validate_response(200, 'text/html', body), 'invalid_response')
        self.assertEqual(m.validate_response(302, 'application/json', body), 'http_error')
        self.assertEqual(m.validate_response(200, 'application/json', b'x'*(m.MAX_RESPONSE_BYTES+1)), 'too_large')
        with patch.object(m.http.client, 'HTTPConnection') as constructor:
            conn = constructor.return_value
            conn.sock = MagicMock()
            response = conn.getresponse.return_value
            response.status = 200
            response.getheader.side_effect = lambda name: {'Content-Length':str(len(body)), 'Content-Type':'application/json'}.get(name)
            response.read.return_value = body
            sample = m.probe_status()
            self.assertEqual(sample.status, 'ok')
            constructor.assert_called_once_with('127.0.0.1',8080,timeout=m.TIMEOUT_SECONDS)
            conn.request.assert_called_once_with('GET','/api/lab/status',headers={'Accept':'application/json','Connection':'close'})
            response.read.assert_called_once_with(m.MAX_RESPONSE_BYTES+1)
            response.close.assert_called_once()
            conn.close.assert_called_once()
        with patch.object(m.http.client, 'HTTPConnection') as constructor:
            conn = constructor.return_value
            conn.sock = MagicMock();response=conn.getresponse.return_value;response.status=302
            self.assertEqual(m.probe_status().status,'http_error')
            response.read.assert_not_called();conn.request.assert_called_once()

    def test_empty_storage_read_does_not_create_database(self):
        target=self.root/'missing'
        data=m.read_monitor(target,'1h',self.now)
        self.assertFalse(target.exists());self.assertEqual(data['freshness'],'never');self.assertIsNone(data['successRate']);self.assertIsNone(data['lastSample']);self.assertTrue(all(b['count']==0 and b['latencyMeanMs'] is None for b in data['buckets']))
        self.assertRaises(ValueError,m.data_directory,Path(m.__file__).parent)

    def test_exact_aggregates_gaps_and_freshness(self):
        g=[m.Sample(self.now-90,'ok',20),m.Sample(self.now-60,'timeout',3000),m.Sample(self.now-30,'ok',40),m.Sample(self.now-8000,'ok',99),m.Sample(self.now+1,'ok',88)]
        data=m.summarize_samples(g,'1h',self.now)
        self.assertEqual(data['sampleCount'],3);self.assertEqual(data['successCount'],2);self.assertEqual(data['failureCount'],1);self.assertEqual(data['successRate'],66.67);self.assertEqual(data['latencyMeanMs'],30);self.assertEqual(data['latencyMaxMs'],40);self.assertEqual(data['failureReasons']['timeout'],1)
        self.assertEqual(sum(b['count'] for b in data['buckets']),3);self.assertEqual(data['freshness'],'recent');self.assertEqual(data['lastSample']['ageSeconds'],30);self.assertTrue(any(b['count']==0 and b['latencyMeanMs'] is None for b in data['buckets']))
        stale=m.summarize_samples([m.Sample(self.now-4000,'ok',3)],'1h',self.now)
        self.assertEqual(stale['sampleCount'],0);self.assertIsNone(stale['successRate']);self.assertEqual(stale['freshness'],'stale');self.assertEqual(stale['lastSample']['status'],'ok')
        for period in m.PERIODS:self.assertLessEqual(len(m.summarize_samples([],period,self.now)['buckets']),m.MAX_BUCKETS)

    def test_sqlite_retention_and_sanitized_fields(self):
        m.write_sample(self.root,m.Sample(self.now-m.PERIODS['7d']-1,'ok',17))
        m.write_sample(self.root,m.Sample(self.now,'timeout',3000))
        path=self.root/m.DB_NAME
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM samples').fetchone()[0],1)
            conn.executemany('INSERT INTO samples(timestamp,status,latency_ms) VALUES(?,?,?)',((self.now,'ok',i%50) for i in range(m.MAX_SAMPLES+1)))
        m.write_sample(self.root,m.Sample(self.now,'ok',30))
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM samples').fetchone()[0],m.MAX_SAMPLES)
            self.assertEqual({row[1] for row in conn.execute('PRAGMA table_info(samples)')},{'id','timestamp','status','latency_ms'})
        data=m.read_monitor(self.root,'7d',self.now);self.assertEqual(data['sampleCount'],m.MAX_SAMPLES);self.assertEqual(data['successCount'],m.MAX_SAMPLES);self.assertEqual(data['successRate'],100)
        self.assertRaises(ValueError,m.write_sample,self.root,m.Sample(self.now,'raw_response',0))

    def test_single_writer_and_explicit_once(self):
        with m.exclusive_writer(self.root):
            with self.assertRaises(RuntimeError):
                with m.exclusive_writer(self.root):pass
        with patch.dict('os.environ',{'MILIN_DATA':str(self.root)}),patch.object(m,'probe_status',return_value=m.Sample(self.now,'ok',7)) as probe:
            self.assertEqual(m.main(['--once']),0);probe.assert_called_once()
        self.assertEqual(m.read_monitor(self.root,'1h',self.now)['sampleCount'],1)

    def test_operator_route_and_query_strictness(self):
        try:from flask import Flask,abort,request
        except ImportError:self.skipTest('Flask not installed')
        app=Flask(__name__)
        def gate():
            if request.headers.get('X-Fixture-Operator')!='yes':abort(403)
        m.register_monitor(app,gate,self.root)
        client=app.test_client();headers={'X-Fixture-Operator':'yes'}
        self.assertEqual(client.get('/api/control/monitor').status_code,403)
        for query in ['period=bad','period=1h&period=7d','url=http://example.invalid','period=1h&target=x']:
            self.assertEqual(client.get('/api/control/monitor?'+query,headers=headers).status_code,400)
        m.write_sample(self.root,m.Sample(int(m.time.time()),'ok',4));response=client.get('/api/control/monitor?period=1h',headers=headers)
        self.assertEqual(response.status_code,200);self.assertEqual(response.json['sampleCount'],1);self.assertEqual(response.json['lastSample']['status'],'ok');self.assertNotIn('service',response.json)


if __name__=='__main__':unittest.main()
