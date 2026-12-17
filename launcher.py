import sys
import tempfile
import traceback


if __name__ == "__main__":
    try:
        if getattr(sys, "frozen", False):
            import velopack
            # Run lifecycle hooks before importing Tk or OpenCV. Our updater explicitly
            # verifies downloaded packages before applying them at shutdown.
            velopack.App().set_auto_apply_on_startup(False).run()
        if sys.argv[1:] == ["--check-updates"]:
            from expedition.updates import background_check
            background_check()
            sys.exit(0)
        from expedition.__main__ import main
        main()
    except Exception:
        if sys.argv[1:] != ["--self-test"]:
            raise
        with tempfile.NamedTemporaryFile(mode="w", prefix="Expedition-test-", suffix=".log",
                                         encoding="utf-8", delete=False) as report:
            traceback.print_exc(file=report)
        sys.exit(1)
