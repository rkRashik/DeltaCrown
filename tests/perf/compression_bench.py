"""EGR-07 local benchmark: CPU and peak memory of SelectiveGZipMiddleware on real rendered pages.
Run: python -m pytest tests/perf/compression_bench.py -o python_files=compression_bench.py -s -p no:cacheprovider --reuse-db
CPU is this workstation's, not Render's 0.1-0.5 vCPU share: compare ratios, then scale by the instance's CPU share."""
import gc
import time
import tracemalloc

from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from deltacrown.middleware.compression import SelectiveGZipMiddleware


class CompressionBench(TestCase):
    def test_bench(self):
        pages = {"Home": self.client.get("/").content, "List": self.client.get("/tournaments/").content}
        pages["TOC-size (435 KB)"] = (pages["Home"] * 5)[:435_000]
        rf = RequestFactory()
        print("\n==EGR07-BEGIN==")
        for name, body in pages.items():
            mw = SelectiveGZipMiddleware(lambda r, b=body: HttpResponse(b, content_type="text/html"))
            req = rf.get("/x/", HTTP_ACCEPT_ENCODING="gzip")
            n, t0 = 40, time.process_time()
            for _ in range(n):
                out = mw(req)
            cpu_ms = (time.process_time() - t0) / n * 1000
            gc.collect(); tracemalloc.start(); mw(req); peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
            print(f"{name}: raw={len(body)} gz={len(out.content)} ({len(out.content)/len(body):.1%}) "
                  f"cpu_ms_per_response={cpu_ms:.2f} peak_extra_mem_KB={peak/1024:.0f}")
        print("==EGR07-END==")
