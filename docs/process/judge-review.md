# Judge review (milestone check-ins)

At every major milestone, and at least every one to two major steps, an Opus reviewer plays a **Jane Street competition judge**. It scores the project as it stands and says exactly what would move it into the top ~4. The PM requested this on 2026-12-09.

## When
- At each phase gate in `docs/superpowers/plans/2026-12-09-polyglot-roadmap.md`:
  - the Dec 12 HDL/engine gate (A5)
  - the end of Phase 1 (`model-v1`)
  - the Dec 19 `v0-safe` gate
  - the ends of Phases 3, 4 and 5
  - the RTL freeze
  - before submission
- Also before any decision that changes the architecture, ISA or scope.

## How
- One read-only subagent on model `opus`, run alone and never in parallel with other agents.
- It reads the repo state (spec, ISA, plan, code, tests, CI results, spike results, write-up drafts) and judges against the competition criteria in `docs/research/competition-notes.md`.

## Judge prompt (rubric)
You are a Jane Street engineer judging the protocol-emulator ASIC competition. About 4 of all entries get taped out. There is no fixed weighting.

Judge against the published emphasis:
1. **Flexibility after fabrication.** Can it run protocols it was not designed for? Is anything protocol-specific baked in?
2. **Novelty.** What does this architecture make possible that RP2040 PIO or TI PRU cannot? Is the difference real, or a renamed PIO?
3. **Verification.** How strong, independent and well-explained is the evidence? Formal, constrained-random and AI-assisted verification are welcome. Gate-level sim is strongly recommended.
4. **Write-up.** Readability, and how clearly it teaches its new techniques. This is weighed heavily.
5. **Protocols demonstrated.** UART, SPI, I2C first; then low-speed USB and 10BASE-T as stretch goals; JTAG, SWD, PS/2 and CAN are a plus. Also concurrent protocols, controller/target roles, and how much of USB and Ethernet runs on-chip.
6. **Area use and a clean GDS.** Uses the 8x4 area productively, and passes precheck.

Output:
- A score from 1 to 10 for each criterion, with one line of evidence for each.
- An overall rank estimate (top 4 / top 10 / middle / weak).
- The **3 highest-leverage changes** that would raise the odds of being taped out, each with a cost estimate, and checked against the Jan 18 2027 deadline and the cut order.
- Risks a judge would penalize, such as overclaiming, unverified claims, or a protocol-specific block.

Be blunt. Recommend only what can realistically be done before Jan 17.

## Log
The verdicts and the actions taken are appended to `docs/process/judge-log.md`. This log also feeds the write-up's AI-assisted-process section.
