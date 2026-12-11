# CAN transmit workbench — local entry points.
#
# Everything runs on this machine: no cloud, no database, no external service.
# `make` is available in WSL/Linux/macOS. On Windows without make, run the
# Python command printed by `make help` directly in PowerShell.
#
#   make demo       boot QNX on QEMU and record a fresh run (WSL required)
#   make dashboard  serve the live workbench for the recorded QEMU run
#   make report     write the standalone offline report (newest feed)
#   make sim        build/run the deterministic C model and serve its workbench
#   make test       run the C model suite, driver suite and host tests

# The QNX/QEMU tooling and the host test dependencies live on the Windows
# side, so when make itself runs inside WSL the scripts must run under the
# Windows interpreter (available through interop as python.exe).
WSL := $(shell grep -qi microsoft /proc/version 2>/dev/null && echo 1)
ifeq ($(WSL),1)
PY ?= python.exe
else
PY ?= python
endif

.PHONY: help demo dashboard report sim report-sim test sim-test driver-test host-test clean

help:
	@echo "CAN transmit workbench"
	@echo "  make demo         record a fresh QNX + QEMU run (needs WSL)"
	@echo "  make dashboard    live workbench for the recorded QEMU run"
	@echo "  make report       standalone offline report (newest trace)"
	@echo "  make sim          deterministic C model + workbench"
	@echo "  make report-sim   standalone report for the C model trace"
	@echo "  make test         C model suite + driver suite + host tests"
	@echo ""
	@echo "Using interpreter: $(PY) (override with PY=...)"
	@echo "Windows without make: python scripts/can_scope.py --source sim"

demo:
	$(PY) scripts/run_qemu_demo.py --quiet --timeout 150

dashboard:
	$(PY) scripts/can_scope.py --source qemu

report:
	$(PY) scripts/build_report.py --source auto

sim:
	$(PY) scripts/can_scope.py --source sim

report-sim:
	$(PY) scripts/build_report.py --source sim

sim-test:
	$(MAKE) -C tests/sim test

driver-test:
	$(MAKE) -C tests/driver test

host-test:
	$(PY) -m pytest -q

test: sim-test driver-test host-test
	@echo "all suites completed (see output above for pass/fail)"

clean:
	$(MAKE) -C tests/sim clean
	$(MAKE) -C tests/driver clean
	rm -rf .pytest_cache build/report
