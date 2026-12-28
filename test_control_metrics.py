import os
from collections import namedtuple
from pathlib import Path
import tempfile
import threading
import unittest

from control_metrics import (
    CACHE_SECONDS, CPU_SAMPLE_SECONDS, MetricsCache, collect_metrics, cpu_percent,
    parse_cpu_stat, parse_meminfo, parse_uptime, register_metrics,
)

Disk = namedtuple("Disk", ["total", "used", "free"])


class Metrics(unittest.TestCase):
    def test_cpu_uses_aggregate_delta_without_double_counting_guest(self):
        first = parse_cpu_stat("cpu 100 10 20 400 20 5 5 0 30 2")
        second = parse_cpu_stat("cpu 110 10 30 460 30 10 10 0 999 99")
        # Delta: 10+0+10+60+10+5+5=100; idle+iowait=70.
        self.assertEqual(cpu_percent(first, second), 30.0)
        self.assertIsNone(cpu_percent(first, first))
        self.assertIsNone(cpu_percent(second, first))
        self.assertIsNone(parse_cpu_stat("cpu0 1 2 3 4"))
        self.assertIsNone(parse_cpu_stat("cpu 1 2 -3 4"))
        self.assertIsNone(parse_cpu_stat("cpu 1 2 3"))
        self.assertEqual(parse_cpu_stat("cpu 1 2 3 4"), (1,2,3,4,0,0,0,0))
        self.assertIsNone(cpu_percent(None, second))

    def test_memory_available_not_memfree_and_bad_units_do_not_fabricate_values(self):
        self.assertEqual(parse_meminfo("MemTotal: 1024 kB\nMemFree: 1 kB\nMemAvailable: 600 kB\n"), {"total_bytes":1048576,"available_bytes":614400})
        self.assertEqual(parse_meminfo("MemTotal: 100 kB\nMemFree: 50 kB"), {"total_bytes":102400,"available_bytes":None})
        self.assertEqual(parse_meminfo("MemTotal: 100 kB\nMemAvailable: 0 kB"), {"total_bytes":102400,"available_bytes":0})
        self.assertEqual(parse_meminfo("MemTotal: 100 kB\nMemAvailable: 101 kB"), {"total_bytes":102400,"available_bytes":None})
        self.assertEqual(parse_meminfo("MemTotal: 100 MB\nMemAvailable: 10 kB"), {"total_bytes":None,"available_bytes":None})
        self.assertIsNone(parse_meminfo("MemTotal: 100 kB\nMemAvailable: 10 kB\nMemAvailable: 11 kB")["available_bytes"])

    def test_uptime_only_first_value_and_missing_data(self):
        self.assertEqual(parse_uptime("123.95 500.00"), 123)
        for raw in ("", "NaN 100", "-1 100", "Infinity 0", "bad"):
            self.assertIsNone(parse_uptime(raw))

    def test_synthetic_proc_and_disk_collection_bounded_numeric_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path/"stat").write_text("cpu 100 10 20 400 20 5 5 0 30 2\ncpu0 123\n")
            (path/"meminfo").write_text("MemTotal: 1024 kB\nMemAvailable: 600 kB\n")
            (path/"uptime").write_text("999.9 1000\n")
            calls = []
            def sleeper(seconds):
                calls.append(seconds)
                (path/"stat").write_text("cpu 110 10 30 460 30 10 10 0 999 99\n")
            data = collect_metrics(path, proc_root=path, linux=True, sleeper=sleeper, wallclock=lambda:123,
                                   disk_usage=lambda directory: Disk(1000,400,600))
            self.assertEqual(calls, [CPU_SAMPLE_SECONDS])
            self.assertEqual(data, {"scope":"linux-proc","sampled_at":123,"cpu_percent":30.0,
                                    "memory":{"total_bytes":1048576,"available_bytes":614400},
                                    "uptime_seconds":999,"disk":{"total_bytes":1000,"free_bytes":600}})
            # No path, node name, process, or raw proc content in the result.
            self.assertNotIn(str(path), str(data))

    def test_non_linux_or_missing_proc_fields_and_unavailable_disk_are_null(self):
        with tempfile.TemporaryDirectory() as temp:
            def failed(_): raise PermissionError("fixture")
            for linux in (False,True):
                data=collect_metrics(temp,proc_root=Path(temp),linux=linux,
                    sleeper=lambda _:self.fail("No valid CPU sample"),disk_usage=failed,wallclock=lambda:1)
                self.assertIsNone(data["cpu_percent"]);self.assertIsNone(data["uptime_seconds"])
                self.assertEqual(data["memory"],{"total_bytes":None,"available_bytes":None})
                self.assertEqual(data["disk"],{"total_bytes":None,"free_bytes":None})
            bad=collect_metrics(temp,linux=False,disk_usage=lambda _:Disk(100,0,101))
            self.assertIsNone(bad["disk"]["total_bytes"])

    def test_cache_ttl_and_independent_snapshot_objects(self):
        moment=[0.0];calls=[]
        def collect(_):
            calls.append(moment[0]);return {"count":len(calls)}
        cache=MetricsCache("/fixture",collect=collect,clock=lambda:moment[0])
        first=cache.get();first["count"]=999
        moment[0]=CACHE_SECONDS-.001
        self.assertEqual(cache.get(),{"count":1});self.assertEqual(len(calls),1)
        moment[0]=CACHE_SECONDS+.001
        self.assertEqual(cache.get(),{"count":2});self.assertEqual(len(calls),2)

    def test_concurrent_refreshes_coalesce_single_collection(self):
        calls=[];started=threading.Event();release=threading.Event();values=[]
        def collect(_):
            calls.append(1);started.set();release.wait(2);return {"fixture":1}
        cache=MetricsCache("/fixture",collect=collect,clock=lambda:0)
        workers=[threading.Thread(target=lambda:values.append(cache.get())) for _ in range(5)]
        for t in workers:t.start()
        self.assertTrue(started.wait(1));release.set()
        for t in workers:t.join(2)
        self.assertEqual(len(values),5);self.assertEqual(calls,[1])

    def test_permission_guard_runs_before_collection_and_cache_access(self):
        # Compatible decorator fixture tests the exact registered handler,
        # without requiring an active Flask server or any actual user data.
        class App:
            def get(self,path):
                self.path=path
                return lambda fn:setattr(self,"handler",fn)
        app=App();role=[401];calls=[]
        class AccessError(Exception):pass
        def guard():
            if role[0]!=200:raise AccessError(role[0])
        def collector(_):calls.append(1);return {"fixture":1}
        register_metrics(app,guard,"/fixture",collector=collector,clock=lambda:0)
        self.assertEqual(app.path,"/api/control/metrics")
        for code in (401,403):
            role[0]=code
            with self.assertRaises(AccessError):app.handler()
        self.assertEqual(calls,[])
        role[0]=200
        payload,status,headers=app.handler()
        self.assertEqual((payload,status,headers["Cache-Control"]),({"fixture":1},200,"no-store"))
        role[0]=403
        with self.assertRaises(AccessError):app.handler()
        self.assertEqual(calls,[1])


if __name__=="__main__":
    unittest.main()
