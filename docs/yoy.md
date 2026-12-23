# Year-on-year analysis (YoY): design

Status: **design (phase Y0) validated on 2026-12-23; phase Y1 (inputs of the previous year) done:
`multiline/yoy_inputs.py`, tests YOY-001 to YOY-008; phase Y2 (step engine) done: `multiline/yoy.py`,
tests YOY-009 to YOY-017 and YOY-025; phase Y3 (published figures, step 0a) done: tests YOY-018 to
YOY-020; phase Y4 (outputs) done: `multiline/yoy_outputs.py`, tests YOY-021 to YOY-024 and
YOY-026**. Replaces the analysis of change
(AoC) of the R tool. Decisions of 2026-12-20, 2026-12-22 and 2026-12-23 are marked as such;
the open questions are listed at the end.

## 1. Purpose

For each peril, explain the move from the figures of the previous year (N-1) to those of the
current year (N): switch the inputs from N-1 to N one group at a time, recompute the peril after
each switch, and report the effect of each group on the mean annual loss, the AEP 200, the
OEP 200 and the STEC, for the total and each LoB.

## 2. What the R tool did, and what changes

R (`0-*.R` scripts, `I.Main.AoC`, Excel template "FYN_Peril_AoC.xlsx") ran 9 full models: Step0
(N-1 rebuilt from the Input_parameters and Raw data sheets of the N-1 Result Report), Step0bis
(LoB deletion), Step1 frequency, Step2 severity points (threshold, return periods, losses and
PML together), Step3 severity laws, Step4 correlation, Step5 miss factors, Step6 new LoBs, Step7
simulation (the seed, i.e. the target year). The user copied the Raw data of each step into the
Excel template to read the analysis.

| R | Python |
|---|---|
| N-1 rebuilt from its Result Report | N-1 read from its **input folder** (current format; an R folder converted once), decisions of 2026-12-20 and 2026-12-23 |
| code copied 8 times, global variables | one step engine, each step = the inputs of the previous step + one group switched |
| threshold, scenarios and PML in one step | three steps: PML, threshold, scenarios |
| miss factors after correlations | miss factors with the frequency (they thin it), decision of 2026-12-22 |
| each step has its own Monte Carlo noise; a "simulation" step for the seed | **common random numbers**: all steps share the random numbers of the N peril, no noise between steps, no seed step |
| every step recomputed | a step that changes nothing is not computed; only the LoBs it changes are recalibrated and resimulated |
| Excel template filled by hand | `yoy.csv`, waterfall in `result_report.xlsx`, YoY tab in `report.html` |
| no method effect | step 0b: N-1 recomputed with the current tool, against N-1 as published |

## 3. Steps (order of 2026-12-22: frequency before severity)

Each step starts from the inputs of the previous step and switches one group to N:

| Step | Name | Switched to N | Applies to |
|---|---|---|---|
| 0a | N-1 published | – (figures read from the N-1 outputs) | – |
| 0b | N-1 recomputed | – (N-1 inputs, current tool) | – |
| 1 | Deleted LoBs | LoBs of N-1 absent from N are removed | perimeter |
| 2 | Frequency | mean and variance of the peril | peril |
| 3 | Miss factors | miss factor of each LoB | common LoBs |
| 4 | PML | PML (Limit) of each scenario LoB | common scenario LoBs |
| 5 | Threshold | threshold of each scenario LoB | common scenario LoBs |
| 6 | Scenarios | RP1, Loss_RP1, RP2, Loss_RP2; the new table of a custom LoB | common LoBs |
| 7 | Severity laws | law of each scenario LoB; a LoB that changes between custom and fitted switches here in one go | common LoBs |
| 8 | Correlations | correlation matrix between the common LoBs | common LoBs |
| 9 | New LoBs | LoBs of N absent from N-1 are added, with their correlations | perimeter → **N** |

Why this order (see the discussion of 2026-12-22): deletions first and additions last so that
steps 2 to 8 act on the common LoBs only; frequency and miss factors before the severity because
the severity is refitted at each step on the scenarios given the frequency of the LoB; PML and
threshold (frame of the severity) before the scenario losses (expert judgement); laws after the
points; dependence last.

**Custom ↔ fitted LoB** (decision of 2026-12-22): during steps 4 to 6 the LoB keeps its N-1
severity (table or fitted law: the PML, threshold and scenario steps do not apply to it); at step
7 it takes its N severity in one go (law with its N PML, threshold and scenarios, or N table).
A custom LoB that stays custom takes its new table at step 6.

## 4. Inputs

* **Previous year folder**: cell "Previous year input folder" of the Run sheet of
  `parameters.xlsx` (already in the workbook, ignored until now with a warning). Path to the N-1
  input folder, in the current format (`parameters.xlsx` + peril folders), read by the existing
  readers and checked by the existing checks. **No R-specific code in the year-on-year analysis**
  (decision of 2026-12-23): for the first YoY after the R tool, the last R input folder is converted
  once with `tools/convert_legacy_inputs.py` (its `simulation_size` and `simulation_catfile` go to
  the Run sheet); a legacy folder given as it is gets the error YOY-FOLDER with this hint. At the
  final clean-up, the legacy reading leaves the package too (N run): only the conversion tool keeps
  the R format.
* **Published N-1 figures (step 0a, decision of 2026-12-23)**: computed from the **N-1 catfile**
  (ReMetrica format, whatever tool wrote it); compared with the N-1 report of the Python tool
  when available, the catfile prevailing and a gap giving a warning. The R Result Report is not
  read. Location: cell "Previous year output folder" of the Run sheet; empty, the run folder when the
  previous year input folder is the `inputs_snapshot` of a run. Implemented in phase Y3: the catfile
  `<peril>/catfile/<catfile name>` of the previous year peril is taken first; otherwise the only
  catfile of the folder (header Model_ID, Year, EventID, LoBs) whose LoB columns are those of the
  previous year peril and whose name holds its entity and peril codes, e.g. a catfile of the R tool
  (its name has the legal entity in more): nothing specific to R in the code. The amounts are
  converted to the unit of N and the renamed LoBs take their N names, as the inputs. The
  `backtests/stec.csv` next to the catfile (mean, AEP 200, STEC) is compared with the figures of
  the catfile (relative 1e-9). Not found, several, unreadable or different: warning YOY-PUBLISHED;
  without 0a the analysis starts at 0b.
* **Matching of the perils**: by entity and peril (codes), e.g. "AXA France / Marine" of N with
  "AXA France / Marine" of N-1. A peril of N without N-1 peril: no YoY for it (information
  message). A peril of N-1 without N peril: listed in the run report.
* **Matching of the LoBs**: by name. Optional file `LoB_mapping_previous_year.csv` in the N peril
  folder, columns `LoB_previous_year;LoB`, one row per **renamed** LoB (one N-1 LoB → one N LoB):
  the LoB is then a common LoB and goes through every step. Splits and merges are not handled
  (decision of 2026-12-23: a new cut of the LoBs cannot be derived from the old one): an N-1 LoB
  absent from N leaves at step 1, an N LoB absent from N-1 comes at step 9. A LoB mapped twice in
  the file is an error.
* **Amount unit**: N-1 amounts converted to the unit of N (Units, Thousands, Millions).
* **Currency**: must be the same in N-1 and N; otherwise no YoY for the peril (error YOY-CURRENCY,
  no conversion rate in the model).
* **Problems with N-1** (phase Y1): they never block or change the N run. Codes YOY-FOLDER,
  YOY-PREVIOUS-INPUTS, YOY-PERIL-MATCH, YOY-MAPPING, YOY-CURRENCY (errors: no YoY for the peril or
  the run, exit code 1, every error and its reason repeated at the end of the log) and
  YOY-TARGET-YEAR (warning; the target year only names the files), in `input_checks.csv`; the
  issues of the N-1 perils are listed as `previous year/<folder>`. A previous year folder inside the
  N input folder is not read as N perils. The N-1 run settings come from the Run sheet of its
  `parameters.xlsx`.

## 5. Computation

* **Random numbers**: every step (0b to 9) uses the random streams of the **N peril** (its seed
  and its LoB names): common random numbers. With the random numbers at fixed addresses
  (`multiline.simulation.RandomStreams`, commit "adaptation seed"), a change of input moves only
  what it changes. A renamed LoB uses the random numbers of its N name at every step.
* **Simulated and catfile years**: those of the N-1 run for step 0b, those of the N run from step 1
  on (see the method effect).
* **Basis of the figures** (decision of 2026-12-23): every step is measured on its **catfile**
  (downsizing of its simulation to the catfile years), the figures that are published. The effect of
  the downsizing is not isolated. On the sample folders, the catfile STEC of the total is within
  0.5 % of the full-simulation STEC (median 0.2 %); for a LoB the gap is larger (median 2 %, up to
  14 %), because the downsizing is stratified on the total (docs/limitations.md): the effects by LoB
  carry this noise, the effects on the total hardly any.
* **Method effect** (0a → 0b, decision of 2026-12-23): N-1 as published against N-1 recomputed
  with the current tool **and the N-1 run settings** (simulated and catfile years), so that only
  model effects are isolated. With the random numbers at fixed addresses, a Python N-1 recomputed by
  an unchanged tool gives its published figures (method effect 0, up to the 15 significant digits of
  the numbers written in the catfile: at most 2e-14 relative on the 19 perils of the sample folder,
  YOY-020); the effect holds the code
  changes, and the first year the move from R to Python (other random numbers, R bugs fixed). If the
  run settings of N differ from those of N-1, a step "run settings" after 0b switches them (not
  computed when they are the same, the usual case).
* **Intermediate inputs that are not valid** (decision of 2026-12-23): a mix of N-1 and N inputs
  can break a rule that both years meet (e.g. N PML below the N-1 loss at RP2 at step 4, N threshold
  above the N-1 loss at RP1 at step 5, a law that cannot be fitted). The step is then merged with the
  next one for that LoB (e.g. PML and threshold switched together at step 5), and the merge is
  reported in "what changed".
* **Optimisation** (decision of 2026-12-22):
  * a step whose inputs are those of the previous step is not computed (effect 0);
  * calibration cache by LoB inputs: a step recalibrates only the LoBs it changes;
  * simulation: the losses of the LoBs that a step does not change are kept; only the changed
    columns and the total are recomputed (frequency and correlation steps change every LoB);
  * step 9 is the N run itself (not recomputed);
  * no plots, backtest or output file for the steps; the catfile of a step is built in memory for
    its figures only;
  * perils in parallel (one per processor, as the run).

**Implementation notes (phase Y2, 2026-12-23)**

* Step numbering: an extra step **0c Run settings** is computed only when the simulated or catfile
  years of N differ from those of N-1.
* Validity of an intermediate LoB: the rules of the input checks (scenario values, return periods
  reachable with the LoB frequency, `multiline.checks.scenario_value_problems` and
  `infeasible_return_periods`) and a successful fit of the chosen law. A LoB switch that breaks
  them is deferred to the next step (several times if needed); the frequency, which concerns every
  LoB, is deferred for the whole peril. Every deferral is a warning `YOY-DEFERRED` and a line of
  "what changed". By step 7 every common LoB has its N inputs (valid with the N frequency), so a
  deferral always ends by step 7.
* A fitted LoB is refitted on its scenarios at every step where its frequency (step 2) or its miss
  factor (step 3) changes: its loss at each scenario return period is kept, so the effect of a
  frequency change on a fitted LoB is mostly offset by its severity. The frequency of a custom LoB
  adds events with an unchanged severity. Example (exact calibration, frequency of the peril 0.10 ->
  0.15, i.e. +50 %):

  | | fitted LoB (Lognormal, threshold 1 M, RP 20: 5 M, RP 200: 40 M) | custom LoB (table 1 M to 100 M) |
  |---|---|---|
  | severity | refitted: meanlog 15.25 -> 14.55, sdlog 1.36 -> 1.60 | unchanged |
  | median loss of an event | 5.2 M -> 3.1 M | unchanged |
  | mean loss of an event | 11.2 M -> 8.1 M | 50.5 M |
  | OEP at RP 20 / RP 200 | 5 M / 40 M -> 5 M / 40 M (the scenarios) | up (more events) |
  | annual mean loss | 1.12 M -> 1.22 M (+8 %) | 5.05 M -> 7.58 M (+50 %) |

  More events, but smaller ones: the scenarios say "a 40 M loss every 200 years" whatever the
  frequency. In the waterfall, step 2 of a peril of fitted LoBs is therefore small; the change of
  frequency shows in full only where the severity does not depend on it (custom LoBs). Explained to the
  users in the README (user guide, "Frequency and severity of a fitted LoB").
* Common random numbers make the effect of a change on the **total** regular (YOY-015: more events
  or fewer hits move every simulated year in the same direction, hence every order statistic kept
  in the catfile). The figures of **one LoB** in the catfile still carry the noise of the downsizing
  (stratified on the total, section 5); and the steps that change the set of correlated LoBs or the
  matrix (1, 8, 9) redraw the correlated normal variates of the other LoBs (same distribution,
  other values: the Cholesky factor changes), so their own figures move by Monte Carlo noise at
  these steps. See docs/limitations.md (year-on-year: LoB figures at steps 1, 8 and 9);
  stated next to the LoB effects in the outputs (phase Y4: note of the YoY sheet and tab, steps
  marked * when a LoB is shown).
* The sum of the effects closes on N by construction (differences of consecutive steps); the
  substantive checks are that the inputs after step 9 are those of N (`YoyError` otherwise) and
  that step 8 gives the figures of the N run when step 9 adds nothing (warning `YOY-CHECK`
  otherwise). On the sample folder with N-1 = N, the 19 perils give step 8 = N to the last digit:
  the engine reproduces the run exactly.
* A problem in the steps of a peril (`YOY-STEPS`) gives no year-on-year analysis for it; it never
  changes the N run.
* Cost measured on the sample folder (19 perils, 1,000,000 years, N-1 = N): 15.2 s without and
  17.7 s with year-on-year analysis. The steps take about 0.2 s per peril; the difference comes
  from the memory kept for the steps (x 1.5 measured), which lets 5 perils run at once instead of 7.

## 6. Results

For each step, the total and each LoB: mean annual loss, AEP 200, OEP 200, STEC (AEP 200 −
mean); in addition (decision of 2026-12-22): the description of what changed at the step
("Frequency: mean 0.21 → 0.25", "Scenarios: 3 LoBs changed (Hull, Cargo, PI)"), the
diversification benefit (sum of the LoB STECs − total STEC) and the total AEP at RP 10, 50, 100,
200 and 500.

Outputs:
* `<peril>/yoy/yoy.csv`: one row per step and column (total, LoBs), figures and effects;
* `<peril>/yoy/yoy_changes.csv`: what changed at each step, LoB by LoB, N-1 and N values;
* `result_report.xlsx`: sheet YoY with the waterfall N-1 → N (style of the nuclear report);
* `report.html`: YoY tab per peril (waterfall, table of the steps, what changed);
* `summary.xlsx`: sheet YoY (one row per peril: N-1 published, method, each step, N published).

Implemented in phase Y4 (`multiline/yoy_outputs.py`):
* the waterfall starts from the published N-1 figure (step 0a), then the method effect (0b − 0a),
  then one bar per step (0c to 9, a step without change has a bar of 0: the bars are always the
  same, in the same order), and ends on N; without published figures it starts from the N-1
  recomputed figure. Excel: stacked bars with an invisible base (nuclear report), increases in
  orange, decreases in blue, N-1 and N in navy; HTML: the same for any column and figure (STEC,
  AEP 200, OEP 200, mean), hover text per bar, tables of the figures;
* a LoB absent at a step (removed at step 1, added at step 9) has no figure; its effect at that
  step counts from 0;
* the CSV files keep full precision (values of what changed in R's notation); the reports show
  amounts with separators;
* the tables are written in the worker of the peril, after its steps (`YOY-WRITE` if they cannot
  be); the reports and the summary are written at the end of the run;
* a run without previous year folder writes none of these outputs; its other outputs are
  unchanged (YOY-024).

## 7. Automatic checks (run time)

* step 9 = the N run (same figures, to the last digit);
* the effects add up: N-1 recomputed + sum of the effects of steps 1 to 9 = N, exactly;
* a step whose inputs do not change has an effect of exactly 0;
* every intermediate step whose inputs are valid is computed (no silent skip): merges listed.

## 8. Validation (phase Y5)

* Unit tests on constructed cases: one input changed at a time, its effect at its step and
  only there (see the test list).
* Parity with R where comparable: step 0b against R's Step0 of an R AoC run, and step 9
  against the N run, within Monte Carlo noise; the intermediate R steps are not comparable one
  to one (other cut), a table maps the R steps to the Python steps.
* Generator of an N-1 folder with known changes for the sample folder; run on it.
* One-off study of the order effect (decision of 2026-12-22, at the end, not in the run):
  steps run in reverse order on the sample folder and the real inputs, documented.

## 9. Test list (phases Y1 to Y5; YOY-001 to YOY-008 written in phase Y1)

| ID | Purpose |
|---|---|
| YOY-001 | The previous year folder is read in the current format |
| YOY-002 | An R input folder converted once to the current format serves as previous year; unconverted: refused |
| YOY-003 | Missing or unreadable previous year folder: clear message, the N run goes on |
| YOY-004 | Perils matched by entity and peril; N peril without N-1, N-1 peril without N reported |
| YOY-005 | LoBs matched by name; renamed LoBs through the mapping file |
| YOY-006 | Mapping file checks (unknown LoB, a LoB mapped twice: no split or merge, format) |
| YOY-007 | N-1 amounts converted to the unit of N |
| YOY-008 | Different currency: no YoY for the peril, error YOY-CURRENCY |
| YOY-009 | Step inputs: each step switches its group only (constructed peril, all groups changed) |
| YOY-010 | Custom ↔ fitted LoB switches at step 7, new custom table at step 6 |
| YOY-011 | Invalid intermediate inputs: the step is merged with the next one and reported |
| YOY-012 | A step without change is not computed and has an effect of exactly 0 |
| YOY-013 | Only the changed LoBs are recalibrated (calibration cache) |
| YOY-014 | One input changed at a time: its effect appears at its step only (one case per step) |
| YOY-015 | Common random numbers: the effect of a small change is smooth (no Monte Carlo noise) |
| YOY-016 | Step 9 = the N run, to the last digit |
| YOY-017 | N-1 recomputed + sum of the effects = N, exactly |
| YOY-018 | Step 0a: published figures read from the outputs of the previous year run |
| YOY-019 | Step 0a from a catfile outside the layout of the tool (found by content); report different from the catfile: warning, catfile used |
| YOY-020 | Method effect: 0 for an unchanged Python N-1; run settings step when they differ |
| YOY-021 | yoy.csv and yoy_changes.csv content |
| YOY-022 | Waterfall sheet of result_report.xlsx |
| YOY-023 | YoY tab of report.html and YoY sheet of summary.xlsx |
| YOY-024 | Run without previous year folder: unchanged (same outputs as before) |
| YOY-025 | Run with YoY: the N outputs are identical to the run without YoY |
| YOY-026 | Performance: YoY time compared with the N run (measured, reported) |
| PAR-YOY-001 | Step 0b against R's Step0, step 9 against R's N run (sample folder, R AoC run) |

## 10. Questions decided on 2026-12-23

* **Q1. Basis of the figures**: decided 2026-12-23, catfile of every step.
* **Q2. Split and merged LoBs**: decided 2026-12-23, not handled (renames only).
* **Q3. Invalid intermediate inputs**: decided 2026-12-23, merged with the next step.
* **Q4. Method effect settings**: decided 2026-12-23, N-1 run settings.
