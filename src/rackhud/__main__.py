# Copyright (c) 2026 HyprMini
"""Run the RackHUD service or its unprivileged development mode."""
import argparse
import logging
import signal

from .server import App


def main():
    parser = argparse.ArgumentParser(description='Run the RackHUD setup app.')
    parser.add_argument('--dev', action='store_true', help='simulate privileged operations and hardware')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    app = App(dev=args.dev)

    def stop(signum, frame):
        app.stop_event.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        app.start()
        app.stop_event.wait()
    finally:
        app.stop()


if __name__ == '__main__':
    main()
