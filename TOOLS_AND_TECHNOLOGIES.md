# Tools & Technologies — Timed CAN Bus for QNX 8.0
**Status:** Approved stack proposal; integration remains subject to feasibility gates. **Audience:** AI coding agents and engineering contributors. **Budget:** ₹0 incremental software, cloud and hardware expenditure. **Scope:** A local, software-only CAN driver timing-verification bench, not a physical vehicle or hardware-validation system.

## 1. Purpose and operating rules
This file defines what technologies to use, where to use them, why they were selected, and what constraints an implementation must preserve. Read it alongside `Idea.md` and `ARCHITECTURE.md` (or their equivalent filenames in the repository). Those documents own project requirements and component design; this file owns technology selection and implementation tooling. The QNX 8.0 interrupt correction in §4 must be reconciled with the architecture before guest driver implementation.
- Use a real QNX 8.0 guest and compiled CAN-DDK driver, emulated hardware in patched QEMU, and a separately implemented Python reference model and analytical verifier. Do not substitute a Python-only mock for the actual QNX driver.
- Prefer standard libraries, existing repository components, open-source tools and the free QNX Everywhere non-commercial entitlement. No paid subscriptions, metered APIs, trial-only dependencies, external physical devices or cloud compute are required. Do not incur charges or enable billing without explicit approval.
- Keep the architecture local-first, reproducible and modular. Add a dependency only for a concrete requirement not already satisfied; document its version, license, role and alternative.
- Never invent a successful build, test result, benchmark, package entitlement or API. Record commands actually executed, versions, logs and outcomes. Distinguish device/model evidence from QNX guest evidence.
- Keep all workloads synthetic and isolated inside the emulator; no physical CAN bus, live ECU, vehicle connection or host CAN bridge. The bench is not a safety certification or a silicon timing guarantee.

## 2. Approved stack and ownership
| Layer | Selected technology | Responsibility / rationale |
|---|---|---|
| Development host | Ubuntu 24.04 LTS x86_64; 22.04 fallback | QNX documents both for its QEMU quick-start image; 24.04 is the proposed initial host, subject to pinned QEMU dependency compatibility. |
| Target OS | QNX OS 8.0, SDP 8.0 | Real-time microkernel, guest scheduling, interrupt handling and actual driver execution. |
| Target development | QNX Software Center, CAN DDK, `libcan`, `qcc`, QNX image tools | Licensed SDK installation, native CAN integration, cross-compilation and guest image assembly. |
| Emulated machine | Patched QEMU `qemu-system-x86_64`, TCG | Executes the actual QNX guest and emulates CPU, PCI, memory and interrupts. |
| Virtual CAN hardware | Existing QEMU SJA1000 PeliCAN model; Kvaser PCI CAN-S candidate | Reuse the single-buffer controller; extend existing bus/controller timing semantics rather than implement a new machine. |
| Low-level implementation | C, QEMU QOM, QEMU virtual-clock timers | QEMU bus, controller, injector, probe and trace sink; portable driver core and QNX shim. |
| Host simulation and analysis | Python 3, standard library | Workload generation, independent discrete-event simulator, bounds, replay, orchestration and verdicts. |
| Build | Git, GCC, Meson, Ninja, QNX `qcc`, Make where required | Native QEMU builds and target driver builds with separate toolchains. |
| Test | QEMU qtest + GLib test framework, pytest, Hypothesis | Device-level, portable C and Python correctness checks before integrated guest campaigns. |
| Diagnostics | GDB, QNX debugger, compiler sanitizers | Diagnose host memory/logic defects and guest integration defects. |
| Evidence | JSON, canonical NDJSON, SHA-256, CSV | Inspectable, versioned, immutable run artifacts and deterministic comparisons. |
| Presentation | Python-generated HTML; Plotly + Jinja2 if needed | Local/offline engineering report; no application backend or database. |
| CI / documentation | Git, GitHub Actions public standard runners if permitted, Markdown | Repeatable host-only tests and reviewable documentation. Local execution always remains available. |

**Dependency classes:** Core = required to fulfill the architecture; development = used during build/test, not target runtime; optional = introduced only after a demonstrated need. QNX is proprietary but has a free non-commercial licensing route; the remainder of the core stack uses freely available tooling. No commercial trial is part of the baseline.

## 3. Host environment, build and dependency management
- Native Ubuntu is the reference host. On Windows, WSL2 may be used for host C/Python development; do not claim the full QNX SDK/QEMU environment is supported or deterministic under WSL2 without a successful local test. Use native Linux if guest boot, installer or debugging integration fails. No paid virtualization software is required.
- Practical existing-computer target: 8 GB RAM minimum for development, 16 GB preferable, approximately 40–80 GB free storage depending on SDK/build artifacts. These are planning estimates, not official requirements. GPU and additional devices are not required.
- Install QNX SDP via QNX Software Center and use its supplied environment setup script. Use `qcc` for QNX x86_64 target binaries; use the host GCC/Clang toolchain for QEMU and portable C host tests. Never link a Linux binary into the QNX guest or mix host and target headers/libraries.
- Build QEMU from the exact base commit associated with the existing patch (architecture records a fetch date of 2026-11-24, not the actual SHA). Recover and record the SHA from the repository before building. Do not replace the existing patch with a newer upstream version silently. Use QEMU's documented configure/Meson/Ninja workflow and ensure CAN PCI support is present in the build. Obtain system dependencies from the Ubuntu package manager; avoid speculative build flags or version pins.
- Use a Python virtual environment and a committed dependency manifest; pin tested versions once installation and tests pass. Use the standard library before adding packages. Keep host tools independent of the proprietary SDK so they can run in CI without QNX.
- Recommended editor: VS Code or any existing free editor. QNX Momentics IDE is optional if available under the entitlement; neither IDE is a runtime dependency. `ccache`, Clang, Ruff and `pre-commit` are optional development conveniences, not core requirements.
- Record actual QEMU commit/patch hash, compiler versions, Python version/dependencies, QNX SDP/package versions, host OS and build configuration. Do not invent a minimum version or mark an untested combination supported.

## 4. QNX target plane — T1, T2, T3
### 4.1 Why QNX is essential
QNX is a microkernel-based real-time operating system. It supplies the real scheduling, application-to-driver communication, thread priorities and interrupt behavior that the experiment measures. The QNX driver is the system under test; QEMU is the virtual hardware laboratory, not a substitute for QNX. The project must demonstrate actual DDK integration, rather than merely compile a generic C program for QNX.

### 4.2 SDK and driver framework
| Tool / API | Required use |
|---|---|
| QNX Everywhere / SDP 8.0 | Obtain eligible personal non-commercial access and install the x86_64 target development tools. |
| QNX Software Center | Install SDK, target image and CAN package; verify actual entitlement. |
| CAN DDK package `com.qnx.qnx800.target.connectivity.can` | Supplies `libcan.a`, `libcan.h`, `can_dcmd.h`. |
| `can_resmgr_init()`, `can_drvr_funcs_t` | Register hardware-specific `transmit`, `event_handler`, `devctl` callbacks. |
| `can_resmgr_attach_intr()` | Associate the emulated controller IRQ with the DDK pulse/event-handler path. |
| QNX PCI services and supported I/O APIs | Discover candidate PCI device and map the actual BAR/register interface; verify permissions and IRQ delivery using installed SDP documentation. |
| POSIX threads, fixed priorities and priority inheritance | Keep scheduling explicit and synchronization bounded; validate the chosen execution context supports the operations performed. |
| `mlockall()` (where permitted) and fixed-size allocation | Avoid demand paging and dynamic allocation in measured critical paths; check return values and actual memory residency. |
| `qcc`, Make, `mkifs` / `mkqnximage` where installed | Compile the guest driver/workload and create a minimal boot image using the applicable QNX image workflow. |
| QNX QSTI for QEMU | Initial x86_64 smoke-test image. Use a controlled, minimal guest image for measurement; desktop background activity is undesirable. |

### 4.3 QNX 8.0 compatibility correction (mandatory)
`ARCHITECTURE.md` §4.3 and ADR-09 describe a traditional ISR followed by an IST. QNX SDP 8.0 removed traditional ISRs. Do not use the legacy `InterruptAttach()` ISR pattern or implement the old ISR/IST split literally. First evaluate the CAN DDK's supported pulse-based `can_resmgr_attach_intr()` → `event_handler()` integration. Where direct interrupt-thread handling is justified, use the documented `InterruptAttachThread()`/`InterruptWait()` or supported `InterruptAttachEvent()` path; verify restrictions before selecting synchronization. A directly attached interrupt thread has blocking restrictions, so do not assume it can acquire an ordinary blocking mutex. Do not register two independent owners for the same device interrupt. Preserve the intent of bounded interrupt servicing and separately observable service/dispatch/queue processing latency. Update the architecture, event schema and bound inputs to match the chosen supported path; label IRQ assertion versus actual handler entry accurately. Do not emit a fictitious ISR probe to preserve an obsolete schema.

### 4.4 DDK integration and queue ownership
`libcan` has its own active and free message queues; `transmit()` consumes queued messages, and completion events can trigger another transmit callback. Custom priority scheduling is therefore an open integration problem, not a guaranteed callback feature. Inspect the installed headers, sample driver and documented callback contract. Demonstrate that both disciplines see the same complete eligible set of application submissions, that pending-message ownership is unambiguous and that upstream queueing does not hide higher-priority frames. Do not mutate library-owned fields outside the documented interface or silently lose/duplicate messages. A DDK-compatible adaptation is preferred; a standalone resource manager is a fallback only after explicit review of category eligibility and withdrawal of the DDK-integration claim.

### 4.5 Code boundaries
- `guest/txcore/`: portable C, fixed-capacity frame pool and FIFO/priority policies; no QNX headers, I/O APIs, Python, networking or allocation on the critical path. Use the same public policy interface for both disciplines.
- `guest/qnx/`: QNX shim, CAN-DDK integration, supported interrupt servicing, PCI discovery, HAL binding and guest probe interface. Keep target-only headers here.
- `guest/workload/`: compiled C application consuming synthetic run configuration, issuing releases and marking the agreed measurement boundary. The workload, priorities and instrumentation must be identical across the paired runs apart from the selected discipline.
- Use a narrow HAL for controller register operations; host tests may provide a fake or qtest-backed HAL. Controller-specific status/interrupt semantics must be checked against actual model and manufacturer documentation, not assumed from the architecture.

## 5. QEMU simulation plane — S1–S5
### 5.1 Emulator vs simulator
QEMU is a machine emulator: it supplies a virtual CPU, PCI devices, interrupts and a virtual execution environment capable of booting QNX binaries. Our timed CAN model is a simulator inside that emulator: it represents a scoped discrete-event communication bus. The Python reference simulator is separate and does not boot QNX. A virtual machine is the running QNX guest. All three roles are distinct; no physical processor board, controller, bus analyzer or external ECU is required.

| Technology | Application and constraint |
|---|---|
| QEMU System Emulator (`qemu-system-x86_64`) | Run the QNX guest, with a machine type and device combination established by the boot/PCI gate. |
| QEMU QOM / device framework | Add the timed-bus property, station interfaces, scripted injector and probe using the pinned tree's conventions. |
| SJA1000 PeliCAN and Kvaser PCI CAN-S candidate | Existing single-channel controller; verify register mapping, BAR type and status semantics before binding the guest driver. |
| `QEMU_CLOCK_VIRTUAL` / QEMU timer APIs | Drive bus transitions using virtual time only, not wall-clock time. Verify same-instant ordering and timer behavior in qtest. |
| TCG + fixed `icount` | Controlled guest CPU instruction-based timing; single vCPU and single-threaded TCG are the initial campaign configuration. |
| qtest / GLib | Step virtual time and exercise model registers, bus behavior and legacy compatibility without a guest. |
| QMP | Local emulator control/status/shutdown as appropriate; not the source of measured timestamps. Use local sockets and avoid exposing a management endpoint to a network. |
| QEMU Record/Replay | Fallback investigation if independent cold boots are not reproducible; replay reproducibility is not equivalent to independent-run determinism. |
| QEMU trace framework / project trace sink | Development diagnostics plus a project-defined canonical trace from the shared virtual clock; native QEMU trace output alone is not the verdict contract. |

### 5.2 Ownership and fidelity
Retain architecture components S1 (timed bus), S2 (controller), S3 (scripted ideal background stations), S4 (guest probe), S5 (ordered trace sink). Keep arbitration, occupancy and timing owned by the bus model; do not use wall-clock sleeps or host CAN traffic as timing substitutes. Preserve the zero-bit-time legacy mode in the same build, and do not silently use snapshots when pending-frame state is not saved. Keep unsupported capabilities (CAN FD, ACK/error-frame handling, bus-off, silicon cycle accuracy) outside the claimed scope. The existing worst-case stuffing model and Python exact-stuffing extension must be labelled distinctly; do not compare unlike stuffing policies as equivalent.

### 5.3 Authoritative timing configuration
For campaign runs use one vCPU, single-threaded TCG, fixed instruction-counting shift, fixed machine/device layout, virtual RTC where supported, isolated networking, deterministic inputs and no host-time dependency. Verify exact QEMU CLI flags against the pinned binary's documentation/help and capture the actual command in the manifest; do not treat a template as tested. No KVM/WHPX/HVF acceleration in authoritative timing campaigns. Use cold boots until migration state is correctly supported. Hash canonical traces across at least two independent runs; report mismatches. Virtual nanoseconds are model time, not physical execution latency; record shift and sensitivity sweeps and distinguish measured instruction counts from estimates.

## 6. Host evidence plane — E1–E7
Use Python 3 for experiment coordination and analysis. Keep the independent reference model and bound implementation separate from the QEMU C implementation; neither should import the other's scheduling logic. Cross-checking code produced by the same author is self-consistency evidence, not independent validation.
| Component | Selected tools | Implementation contract |
|---|---|---|
| E1 orchestrator | `subprocess`, `pathlib`, `socket`, `argparse` | Launch pinned executable, manage local QMP/serial interfaces if required, monitor exit, enforce watchdog and write manifests. A wall-clock watchdog is operational only, never a timing input. |
| E2 workload generator | `random.Random`, `dataclasses`, `json` | Seeded, schema-versioned synthetic workloads; explicit seed classes and configuration; replay from stored schedules. Pin interpreter/generator version. |
| E3 trace store | `pathlib`, `json`, `hashlib` | Immutable run directories, canonical NDJSON, SHA-256 and manifest; retain raw observations. |
| E4 replay oracle | Independent Python discrete-event model, `heapq` | Replay observed submissions/aborts, check bus schedule against trace; do not infer driver behavior from expected results. |
| E5 bound engine | Python integer arithmetic, explicit fixed-point iteration; pytest | Separately derive published response-time analysis and driver-aware extension; check units, preconditions and convergence. No ML or numerical optimizer is needed. |
| E6 verdict engine | Python, `enum`, `dataclasses`, JSON schema validation | Classify PASS/VIOLATION/INVALID using declared tier and assumptions; report deadline misses separately. |
| E7 reporter | `csv`, `statistics`, HTML; optional Plotly + Jinja2 | Show measured timing, bounds, decomposition, repeatability, coverage, negative controls and limitations. |

### 6.1 Approved Python dependencies
`pytest` and `hypothesis` are the default test dependencies; all other third-party packages are conditional. Use Pydantic or `jsonschema` only if standard-library validation becomes insufficient (select one, not both by default). Use Pandas/NumPy only if trace aggregation or analysis genuinely requires them; no SciPy unless a specific justified statistical calculation requires it. Plotly and Jinja2 are approved for report generation once valid evidence exists. `coverage.py` is an optional test-coverage dependency; Rich is unnecessary unless terminal usability warrants it. No Python package belongs in the QNX transmit path. Avoid implicit floating-point rounding in canonical timestamps or bound iterations; use integer nanoseconds and explicit rounding where required.

### 6.2 Bound and verdict constraints
Retain the architecture's T0 (published ideal-driver analysis), T1 (unproven heuristic) and T2 (proposed driver-aware derivation) labels. T0 is applicable only when its assumptions hold; T1 must never be described as a sound guarantee; T2 is not complete until independently derived, reviewed and tested. Verify the full corrected busy-period analysis, not just a single-instance recurrence. Observed latency maxima plus margins do not independently establish worst-case execution time. Preserve precondition checks and distinguish an inapplicable bound from an implementation violation. The measured response is release-to-delivery in the shared virtual clock; report release jitter separately and align measurement origin with the mathematical definition so jitter is not double-counted. Never relabel a valid unfavorable result as INVALID merely to improve the comparison. No proof, certification or physical timing guarantee follows from finite tests.

## 7. Verification, diagnostics and engineering quality
| Architecture layer | Default tool | Required evidence |
|---|---|---|
| L0: bound engine | pytest, Hypothesis | Published worked examples, independent hand calculations, precondition/convergence checks and appropriate mathematical properties. |
| L1: Python bus model | pytest | Directed event schedules and invariant tests independent of QEMU. |
| L2: QEMU device model | qtest, GLib test framework | Existing nine directed checks and 40 seeded comparisons reproduced where artifacts are present; extend with same-instant arbitration, status semantics and legacy compatibility tests. |
| L3: portable C policy | Native C unit tests, fake/qtest HAL, ASan/UBSan | Ownership, ordering, queue limits and documented controller-race outcomes; exercise identical core in host and guest builds. |
| L4: actual QNX integration | Licensed SDP, serial console, QNX target debugger | Guest boot, controller discovery, resource-manager operation, virtual IRQ servicing, end-to-end synthetic message transfer. |
| L5: campaign | Python orchestrator, replay oracle, SHA-256 | Paired runs, independent-repeat hashes, critical-condition coverage, labelled bound results, negative controls and complete manifests. |

Use GDB for host QEMU and C-core debugging. Enable host AddressSanitizer/UndefinedBehaviorSanitizer builds separately from measured target configurations; do not equate sanitizer success with target correctness. `gcov`/LCOV and `coverage.py` may quantify test coverage, not prove correctness. QEMU `checkpatch.pl` should check patch style; Clang-Tidy/static analyzers may supplement compiler warnings. Optional CBMC or Z3 may investigate narrowly scoped queue/state invariants only after basic tests pass; report exact model assumptions, bounds and properties. Do not add formal tools merely to claim formal verification. The project cannot claim whole-driver or physical timing proof from bounded checks.

QNX System Profiler / System Analysis Toolkit, if licensed and available, may diagnose guest thread behavior in separate instrumented runs. They supplement rather than replace the project virtual-time trace. Instrumentation may change timing; document the effect and distinguish diagnostic runs from authoritative campaigns. Use existing `qtest` tests rather than rewriting them in a second harness; any additional Python-to-C bridge such as `ctypes` is optional and must preserve production code paths.

## 8. Data contracts, report and storage
| Format/tool | Rule |
|---|---|
| JSON | Versioned run configuration, manifest and verdict; explicit units, discipline, workload/seed and timing settings. |
| NDJSON | Ordered event records with schema version, integer virtual timestamp, event identity and sequence; canonical fixed serialization. Raw trace and any derived canonical representation must be distinguishable. |
| SHA-256 | Hash trace bytes and pinned artifacts for reproducibility; a matching digest does not prove fidelity or correctness. |
| CSV | Portable tabular exports for measured responses, bounds, coverage and summaries; derived from trace, never the source of truth. |
| Local filesystem | Default artifact store; one immutable run directory per execution. No database service, network storage or object storage required. |
| HTML / CSS / JS | Standalone offline report; optional Plotly + Jinja2, with local assets rather than CDN dependencies. |

Follow the architecture's canonical trace schema and manifest specification, amended only through a documented version change (e.g., for QNX 8.0 interrupt events). Store seed, workload class, QEMU build hash/arguments, QNX SDP version, driver/image hashes, probe effect, timing configuration, bound tier/model version, trace hash and verdict. Do not distribute QNX images or binaries unless expressly permitted by the applicable license; by default record their hashes only. Preserve failed and invalid runs, with reasons. Keep run timestamps that describe host operations separate from canonical timing evidence. Optional SQLite or compressed columnar storage is allowed only if profiling shows a concrete indexing/storage bottleneck; never replace the canonical trace contract silently.

The report should expose the paired FIFO/priority comparison, per-message response and deadline/bound results, queue and bus timelines, latency decomposition, abort outcomes, determinism, coverage and negative controls. Use actual measured artifacts; model-only or illustrative examples must be labelled. A static generated report is the preferred deliverable, not a web application. Perfetto UI is an optional diagnostic viewer if timeline exploration demands it; no independent server deployment.

## 9. Repository, CI and reproducibility
Use the repository's existing paths and build entry points where they exist. The following is the logical ownership map, not permission to create duplicate directories or replace existing code.
```text
timed-can-qnx/
  docs/                 architecture, decisions, setup and experiment instructions
  qemu-patches/         patch series against exact QEMU base commit
  qemu-tests/           device-level qtest cases
  refmodel/             independent Python bus/driver models
  guest/txcore/         portable C scheduling policy
  guest/txcore-tests/   host tests and HAL adapters
  guest/qnx/            licensed target shim, HAL and image recipe
  guest/workload/       target application
  host/                 generator, orchestrator, oracle, bounds, verdict, reporter
  campaigns/            configurations, manifests and permitted result artifacts
  scripts/              repeatable setup/build/test/run entry points
  .github/workflows/    optional public host-only CI
```
- Git is the version-control baseline. Use a public GitHub repository only if permitted by project and license requirements; keep SDK files, proprietary artifacts and license credentials out of Git. Apply QEMU's upstream contribution and licensing requirements to the patch series. Do not assume all dependencies or the combined guest artifacts share the same license.
- GitHub Actions standard public runners may be used for L0–L3 at no additional charge; private quotas, larger runners and paid storage are not part of the baseline. If the repository is private or quotas are unavailable, run tests locally. No billing activation. L4–L5 run locally with licensed QNX access. Upload only authorized artifacts.
- Docker Engine/Podman is optional for host-only toolchain reproducibility; not needed for normal development, not a replacement for QEMU, and not a reason to package a proprietary SDK. MkDocs and OBS Studio are optional documentation/demo tools, not runtime dependencies.
- Each build/test entry point must fail clearly on missing dependencies or an unsupported environment. Keep build inputs pinned and reproducible; don't rely on undocumented machine-specific paths. Document local setup steps and the actual supported launch command once validated.

## 10. Alternatives explicitly excluded from the baseline
| Excluded technology | Reason |
|---|---|
| CANoe, MATLAB/Simulink, commercial automotive simulators | Paid or trial-dependent; unnecessary for the scoped software experiment. |
| Renode, gem5, ns-3, OMNeT++, SimPy | Existing QEMU + independent Python model already covers the required roles; another simulator adds integration and verification burden without a demonstrated need. |
| CARLA, Gazebo, full vehicle physics engines | Physical-world simulation is not a requirement. |
| VirtualBox, VMware, QNX Hypervisor | Not the authoritative emulator; they do not replace our patched timed QEMU device model. |
| Rust or C++ for rewriting the existing C driver/model | Adds interoperability and build complexity with no established requirement; C matches QEMU and the CAN DDK. |
| AWS/Azure/GCP, Kubernetes, distributed queues | Local reproducible runs require no distributed service or paid infrastructure. |
| React, Next.js, FastAPI, Node backend, Firebase, Supabase | Offline generated reports satisfy presentation requirements; avoid unrelated full-stack infrastructure. |
| PostgreSQL, MongoDB, Redis, vector databases | Canonical trace files and manifests are sufficient. |
| LLM APIs, agent frameworks inside product runtime | Timing verification requires deterministic logic, not generative inference. Development agents are external to the product. |
| Physical CAN adapters, development boards, live CAN interfaces | Violates the software-only, isolated experiment boundary. |

## 11. Feasibility gates and implementation priority
Do not build secondary tooling before proving the foundational integrations. The gates below map to `ARCHITECTURE.md` §14, with SDK licensing and initial boot placed first as practical prerequisites; DDK/PCI investigation can overlap locally.
| Gate | Required result | Failure handling |
|---|---|---|
| License / SDK prerequisite | Free SDP 8.0 and CAN-DDK package entitlement confirmed; hackathon use and publication permissions understood. | Record blocker, request legitimate clarification; no paid purchase, bypass or redistribution. |
| G2: initial guest and virtual PCI integration | Stock QEMU/QSTI smoke test, then patched QEMU guest boot; selected device discoverable and supported register/IRQ access demonstrated. | Revisit machine/device configuration using documented support. Do not replace QNX with Linux and call it target validation. |
| G1: DDK control | Actual `libcan` queue/callback/interrupt integration allows both policies to observe and handle eligible synthetic submissions without hidden FIFO behavior. | Adapt via documented DDK interfaces; if impossible, stop and reassess category compliance before considering standalone resource manager. |
| Host model and policy tests | Reproduce existing evidence; extend qtest and test portable C independently. | Fix errors before treating integrated campaign output as evidence. |
| G3: full-guest repeatability | Same pinned inputs produce identical canonical trace bytes on independent runs. | Diagnose event/clock/guest nondeterminism; if necessary use record/replay and narrow reproducibility claims explicitly. |
| G4: discriminating evidence | Predeclared test controls distinguish configurations; valid results are reported regardless of whether the improved discipline meets the stated bound. | Inspect assumptions and harness faults; never tune the bound after observing outcomes merely to force PASS. |
| T2: justified analysis | Reviewed driver-aware derivation with validated inputs and explicit scope. | Report T0/T1 only with their qualifications; no strong driver-aware bound claim. |
| Presentation | Offline report regenerates from retained, permitted evidence and states limitations. | Correct evidence/report pipeline, not observed measurements. |

## 12. Cost and licensing policy
Target additional expenditure is ₹0: free QNX non-commercial licensing (subject to eligibility and entitlement), open-source/free host tools, local compute/storage, free public CI where applicable, no extra hardware and no paid APIs. Existing computer, internet and electricity are excluded from incremental software budget. No free trial is necessary in the proposed baseline. If any required package or permission is unavailable, surface the blocker rather than switch to a paid service or misuse a license. Confirm the actual QNX terms for benchmarking/publication, hackathon submission and artifact distribution before making results public. The exact entitlement, package installation, target compatibility and publication permission have not been verified in an installed environment.

## 13. Primary documentation and source of truth
Project sources: supplied `Idea(3).md` and `ARCHITECTURE(3).md` (architecture v1.0, 2026-11-26). The existing device/model results are reported by those files, not independently rerun here. The architecture's actual QNX implementation, full-guest determinism, DDK fit and T2 bound remain open. This document adds the proposed toolchain and the QNX 8.0 interrupt compatibility correction; it does not claim implementation completion.
| Reference | Use |
|---|---|
| [QNX Everywhere](https://www.qnx.com/products/everywhere/) / [license request](https://www.qnx.com/getqnx) | Free non-commercial licensing route. |
| [QNX QEMU quick-start image](https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti_qemu/about.html) | Supported initial host/guest setup. |
| [QNX CAN DDK](https://qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.ddk/topic/can/about.html) | CAN package, API and sample integration. |
| [DDK transmit callback](https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.ddk/topic/can/transmit.html), [event handler](https://qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.ddk/topic/can/event_handler.html), [interrupt attachment](https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.ddk/topic/can/can_resmgr_attach_intr.html) | Actual queue/callback semantics and pulse-based interrupt path. |
| [QNX 8.0 kernel migration](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/kernel.html), [thread vs event interrupts](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/inthandler_Thread_or_Event.html) | Removed ISR model and supported replacement APIs/limitations. |
| [QEMU CAN support](https://www.qemu.org/docs/master/system/devices/can.html) | Existing emulated hardware; confirm details in pinned source. |
| [QEMU TCG instruction counting](https://www.qemu.org/docs/master/devel/tcg-icount.html), [qtest](https://www.qemu.org/docs/master/devel/testing/qtest.html) | Virtual-time behavior and device testing. |
| [QEMU developer documentation](https://www.qemu.org/docs/master/devel/index.html) | Build, source conventions and test infrastructure. |
| [QNX hackathon](https://qnx.devpost.com/) | Verify current category eligibility and submission requirements. |
| Davis, Burns, Bril & Lukkien, *Controller Area Network (CAN) schedulability analysis: Refuted, revisited and revised*, Real-Time Systems 35, 239–272 (2007) | Primary mathematical analysis referenced by project architecture; obtain and review the original derivation. |

**Final agent instruction:** Select the smallest sufficient stack from this document. Use C for the low-level implementation, QNX 8.0 CAN DDK for the real target driver, patched QEMU for virtual hardware, and Python for independent verification. Escalate unresolved compatibility, licensing or architectural contradictions with concrete evidence. No additional spending, physical integration, unsupported claims or gratuitous frameworks.
