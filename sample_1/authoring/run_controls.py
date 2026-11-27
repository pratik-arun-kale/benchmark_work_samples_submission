"""Run the hidden tests against every variant of the service and check each outcome.

    python authoring/run_controls.py [--runs N]

Variants: the base the agent starts from (must fail), the reference solution and a
structurally different correct design (must pass every case on every run), and each
mutation (must fail at least one case). Runs on the host with Python 3.10+ and pytest;
each variant is copied to a temporary directory, so nothing in this package changes.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

TASK = Path(__file__).resolve().parent.parent
APP = TASK / "environment" / "app"
TESTS = TASK / "tests" / "test_ledger.py"
REFERENCE = TASK / "solution" / "files"
ALT = TASK / "authoring" / "alt_design"
MUTATIONS = TASK / "authoring" / "mutations"


def variants():
    yield "base", [], "fail"
    yield "reference", [REFERENCE], "pass"
    yield "alt_design", [ALT], "pass"
    for mutation in sorted(p for p in MUTATIONS.iterdir() if p.is_dir()):
        yield mutation.name, [REFERENCE, mutation], "fail"


def run(overlays, workdir):
    app = workdir / "app"
    shutil.copytree(APP, app)
    for overlay in overlays:
        shutil.copytree(overlay, app, dirs_exist_ok=True)
    report = workdir / "report.xml"
    subprocess.run(
        [sys.executable, "-m", "pytest", str(TESTS), "-q", "-p", "no:cacheprovider", f"--junitxml={report}"],
        env={**__import__("os").environ, "LEDGER_APP_DIR": str(app)},
        cwd=workdir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    failed = []
    total = 0
    for case in ET.parse(report).iter("testcase"):
        total += 1
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(case.get("name"))
    return total, failed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3, help="runs per variant that must pass")
    args = parser.parse_args()

    ok = True
    for name, overlays, expected in variants():
        runs = args.runs if expected == "pass" else 1
        for attempt in range(1, runs + 1):
            with tempfile.TemporaryDirectory() as tmp:
                total, failed = run(overlays, Path(tmp))
            good = (not failed) if expected == "pass" else bool(failed)
            ok &= good
            verdict = "OK  " if good else "BAD "
            print(f"{verdict}{name:38} run {attempt}/{runs}: {total - len(failed)}/{total} passed (expected: {expected})")
            for case in failed:
                print(f"        failed: {case}")
    print("ALL CONTROLS AS EXPECTED" if ok else "SOME CONTROLS DID NOT BEHAVE AS EXPECTED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
