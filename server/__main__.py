"""Entry point: python3 -m mcm"""
import sys

from . import config, collector as _collector, server


def main():
    col = _collector.Collector()
    col.start()
    httpd = server.serve(col)
    url = "http://%s:%d/" % (config.HTTP_HOST, config.HTTP_PORT)
    print("[mcm] Mac Studio Cluster Monitor v%s" % config.VERSION)
    print("[mcm] nodes: %s (head %s)" % (", ".join(config.NODES), config.HEAD))
    print("[mcm] polling every %.1fs, oMLX every %.1fs" %
          (config.NODE_POLL_S, config.OMLX_POLL_S))
    print("[mcm] serving %s" % url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[mcm] shutting down")
    finally:
        httpd.shutdown()
        col.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
