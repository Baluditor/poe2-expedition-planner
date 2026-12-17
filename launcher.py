import sys
import tempfile
import traceback


if __name__ == "__main__":
    try:
        from expedition.__main__ import main
        main()
    except Exception:
        if sys.argv[1:] != ["--self-test"]:
            raise
        with tempfile.NamedTemporaryFile(mode="w", prefix="Expedition-test-", suffix=".log",
                                         encoding="utf-8", delete=False) as report:
            traceback.print_exc(file=report)
        sys.exit(1)
