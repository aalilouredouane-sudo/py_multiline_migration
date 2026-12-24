# Year-on-year analysis (YoY): design

Status: **design (phase Y0) validated on 2026-12-23; phase Y1 (inputs of the previous year) done:
`multiline/yoy/previous_year.py`, tests YOY-001 to YOY-008; phase Y2 (step engine) done: `multiline/yoy/steps.py`,
tests YOY-009 to YOY-017 and YOY-025; phase Y3 (published figures, step 0a) done: tests YOY-018 to
YOY-020; phase Y4 (outputs) done: `multiline/reporting/yoy_tables.py`, tests YOY-021 to YOY-024 and
YOY-026; phase Y5 (validation) done: tests YOY-027 to YOY-030 and PAR-007, section 8**. Replaces the analysis of change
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
| 9 | New LoBs | LoBs of N absent from N-1 are added, with their correlations; renamed LoBs take their N names (their random numbers) | perimeter → **N** |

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
  once with `tool/convert_r_inputs.py` (its `simulation_size` and `simulation_catfile` go to
  the Run sheet); a legacy folder given as it is gets the error YOY-FOLDER with this hint. The N run
  does not read the R format either (decision of 2026-12-23): only the conversion tool keeps it.
* **Published N-1 figures (step 0a, decision of 2026-12-23)**: computed from the **N-1 catfile**
  (ReMetrica format, whatever tool wrote it); compared with the N-1 report of the Python tool
  when available, the catfile prevailing and a gap giving a warning. The R Result Report is not
  read. Location: cell "Previous year output folder" of the Run sheet; empty, the run folder when the
  previous year input folder is the `inputs_snapshot` of a run. Implemented in phase Y3: the catfile
  `catfiles/<catfile name>` of the previous year peril is taken first; otherwise the only
  catfile of the folder (header Model_ID, YEAR, EVENTID, LoBs, any case) whose LoB columns are those of the
  previous year peril and whose name holds its entity and peril codes, e.g. a catfile of the R tool
  (its name has the legal entity in more): nothing specific to R in the code. The amounts are
  converted to the unit of N and the renamed LoBs take their N names, as the inputs. The
  rows of the peril in `details/stec.csv` of the same run (mean, AEP 200, STEC) are compared with the figures of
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

* **Random numbers**: every step (0b to 9) uses the random streams of the peril (its seed, which
  does not depend on the year): common random numbers. With the random numbers at fixed addresses
  (`multiline.simulation.RandomStreams`, commit "adaptation seed"), a change of input moves only
  what it changes. Within the peril, the random numbers of a LoB are addressed by its **name**, not
  by its position: removing, adding or reordering LoBs leaves the random numbers of the others
  unchanged (with a position, every LoB after a removed one would take the numbers of its
  neighbour; in R one sequential stream made any change of frequency or perimeter redraw
  everything). Decision of 2026-12-23: a **renamed LoB** is simulated under its **N-1 name** from
  0b to 8 (its random numbers and the order of the copula are those of the N-1 run, so 0b is the
  N-1 run itself and the method effect is 0) and takes its N name at step 9, which shows the
  noise of its new random numbers (change "LoB renamed"). The figures are shown under the N names
  at every step.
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
diversification benefit (sum of the LoB STECs − total STEC) and the total AEP at RP 5, 10, 20, 50,
100, 200, 500, 1,000 and 2,000 (return periods of the reports, decision of 2026-12-24).

Outputs:
* `details/yoy.csv`: one row per peril, step and column (total, LoBs), figures and effects;
* `details/yoy_changes.csv`: what changed at each step, LoB by LoB, N-1 and N values (the published
  catfile by its path in the previous year output folder: no path of the computer in the outputs);
* `result_report.xlsx`: sheet YoY with the waterfall N-1 → N of the line of business (or Total) and the
  figure chosen in two drop-down lists (formulas computed by Excel on opening; source: sheet YoY data);
* `report.html`: YoY tab per peril (waterfall, table of the steps, what changed);
* `summary.xlsx`: sheet YoY (one row per peril: N-1 published, method, each step, N published).

Implemented in phase Y4 (`multiline/reporting/yoy_tables.py`):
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
* the rows are built in the worker of the peril, after its steps; the tables, the reports and the
  summary are written at the end of the run (`OUT-TABLES` if the tables cannot be);
* a run without previous year folder writes none of these outputs; its other outputs are
  unchanged (YOY-024).

## 7. Automatic checks (run time)

* step 9 = the N run (same figures, to the last digit);
* the effects add up: N-1 recomputed + sum of the effects of steps 1 to 9 = N, exactly;
* a step whose inputs do not change has an effect of exactly 0;
* every intermediate step whose inputs are valid is computed (no silent skip): merges listed.

## 8. Validation (phase Y5, done on 2026-12-23)

The scripts, tests and results cited in this section are in the validation archive (GitHub Release `validation-2026-12-23` of the repository): the paths `validation/...`
and `tests/...` are those of its `validation/` folder; the reports cited under
`o_py_multiline_migration/` are in its `results/` folder (the raw runs are not kept).

**Unit tests on constructed cases** (YOY-009 to YOY-026): one input changed at a time, its
effect at its step and only there; invalid mixes; common random numbers; step 9 = N; outputs.

**N-1 folders with known changes** (`validation/generators/generate_previous_year_inputs.py`, YOY-027). From an N
folder (read only), the tool writes an N-1 folder and the list of the changes made: frequency,
miss factor, PML, threshold, scenario loss, custom table, severity law, correlation of one pair, a
LoB of N-1 only (deleted), a LoB of N only (new), a renamed LoB (mapping file) and amounts in
Thousands; the peril with the most LoBs gets every kind, the one with the fewest none, the others
two each. A change that would make N-1 invalid is not made. With `--run`, both years run and the
changes found by the analysis (`yoy_changes.csv`) are checked against the list, and the method
effect (0b − 0a) must be 0. On the sample folder (19 perils, 1,000,000 years): 44 known changes of
the 12 kinds, every one found at its step (renamed LoBs at step 9), no other change, no deferral;
method effect 0 on every peril (largest relative gap 3.6e-15, renamed LoBs and amounts in
Thousands included) (`o_py_multiline_migration/yoy_validation/sample_generated_3`).

Finding and decision: with the random numbers addressed by the N names at every step (first
version), a **renamed LoB** drew other random numbers in 0b than in the published N-1 run, and the
method effect was not 0 (−0.13, −0.93 and −0.63 million on the 3 perils concerned, up to 0.7 % of
the STEC; `sample_generated_2`). The renamed LoBs now keep their N-1 names until step 8: the noise is
at step 9 (−0.93 and −0.63 million on AXA Mexico/Aviation and AXA Switzerland/Construction), the
method effect is 0.

**Each step = a standalone run of its inputs** (`validation/studies/check_yoy_standalone.py`, YOY-029). For
every computed step, the inputs of the step (mix of N-1 and N inputs) are written as an ordinary
input folder and run by the tool on their own, with the run settings of the step; the figures of
that run (read in its catfile) must be those of the step. This checks that the step engine (losses
reused between steps, calibration cache, LoBs under their N names, amounts in the unit of N) adds
nothing of its own: a step is exactly what a user would get by running its inputs. On the generated
sample folder (19 perils, 1,000,000 years): 59 steps run standalone, 3,079 figures (mean, AEP 200,
OEP 200 and STEC of the total and of each LoB, total AEP at 10 to 500 years) equal, largest
relative gap 1.9e-14, the rounding of the catfile file to 15 significant digits
(`o_py_multiline_migration/yoy_validation/standalone_check_2`). Until step 8 a renamed LoB is
written under its N-1 name, as it is simulated.

**Sensitivity** (`validation/studies/study_yoy_sensitivity.py`, one-off study, YOY-030 for the tool). For a
peril, N-1 = the peril as it is and N = one input of every LoB x a factor (0.8 to 1.25): frequency,
hit probability (1 − miss factor), PML, threshold, loss at RP1, loss at RP2, custom table,
correlations (off-diagonal), all amounts. Checked: factor 1 gives no effect; the change is at its
step only; the effect varies monotonically with the factor (a reversal up to 0.2 % of the N-1
figure is tolerated: noise of the catfile selection); the direction where it is known in advance
(on the mean and the AEP 200; the STEC, AEP 200 − mean, can move against both: a higher PML far
above the 200-year loss raises the mean, not the AEP 200, and lowers the STEC); every figure
x factor when all the amounts are scaled (and the custom tables of a peril of custom LoBs only).

**Grand test of 2026-12-23** (`o_py_multiline_migration/grand_test_yoy`, summary in
`grand_test_yoy_report.xlsx`), on new generated folders (seed 20261224):
* R / Python parity without year-on-year on 16 perils (178 LoBs): 9,754 comparisons, 0
  unexplained, largest |z| 3.80;
* known changes on 24 perils (302 LoBs, mixed perils, Pareto RT, Cyber, Liability): 55 changes of
  the 12 kinds found at their step, method effect 0 on every peril;
* N-1 run with other run settings (500,000 / 20,000 years against 1,000,000 / 50,000): step 0c on
  every peril, method effect 0, effect of 0c −1.6 % to +1.8 % of the STEC (noise of a 20,000-year
  catfile);
* sensitivity, 24 perils x 9 kinds x 7 factors (1,440 analyses, 204 checks of a kind that applies
  to the peril): 198 OK, 6 warnings, 0 problem. Every warning checked on the full simulation (1,000,000 years): the AEP 200 rises then
  falls with the frequency, and with the loss at RP1 when RP2 is below 200 years (the severity is
  recalibrated so that the scenarios hold; the fitted curve turns around the other scenario point):
  real and smooth; jitter of 0.3 % with the correlations (Cholesky factor, docs/limitations.md).
  A custom LoB of a mixed peril moved by +1.1 % on the catfile for a hit probability x 0.95, -4.9 %
  on the full simulation as expected: the catfile years are selected on the total, the figures of
  one LoB carry that noise (docs/limitations.md);
* every computed step of the 24 perils (73) rerun as a standalone run: 4,549 figures equal
  (largest relative gap 1.7e-14);
* run times (24 perils, 1,000,000 years, all processors): N 19.9 s without plots, 27.8 s with
  plots, N with year-on-year 29.4 s (one peril at a time: 55.2 s and 70.0 s); a step takes 0.2 to
  0.8 s per peril, step 9 nothing (the N run); R about 11 times slower than Python (721 s against
  74 s on the 16 perils of the parity).

**Order of the steps** (`validation/studies/study_yoy_order.py`, one-off study, YOY-028 for the engine). Steps
2 to 8 run in the reverse order (8 down to 2) on the same inputs and random numbers, on the
generated sample folder (19 perils, 1,000,000 years; `order_study_20261223_104024.xlsx`):
* the sum of the effects is the same (N − N-1 recomputed);
* a step whose group does not interact with another changed group has the same effect in both
  orders, to the last digit (11 perils of 19 have no difference at all);
* when two changed groups interact, their effects move between them: at most 0.2 % of the N-1
  STEC on any peril, but up to tens of percent of a step's own effect, e.g. AXA Mexico/Terrorism
  law +27.4 then correlation +7.8 million in the tool order, +22.7 and +12.5 in the reverse order;
  AXA Mexico/Cyber frequency −18.9 then miss factor +3.9 million, −21.6 and +6.6 in reverse.
The order of the tool (decision of 2026-12-22) stays; an effect of a step is to be read as "this
group switched after the previous ones", as in any sequential attribution.

**Against the R AoC** (`validation/parity/compare_yoy_with_r.py`, PAR-007). N-1 folder with known changes
generated from the R-compatible sample folder (`--r-compatible`: no rename, no unit change); for
7 perils covering every kind of change (3 to 19 LoBs), R runs N-1, then N with `AoC_bool = Yes`;
Python runs its steps on the same inputs; 200,000 simulated years and 50,000 catfile years in both.
* The R AoC reads the N-1 Result Report after a user opened and saved it in Excel: its sheet
  Input_parameters holds formulas (VLOOKUP in Raw data) without values otherwise, and the AoC stops.
  `validation/parity/r_recalculate_report.R` writes those values on a copy (stand-in for the manual step).
* R's Step0 already leaves out the LoBs absent from N: it is not the published N-1 when LoBs are
  deleted. The N-1 state is therefore the R N-1 run itself; Step0 matches Python step 1.
* The steps are cut differently (R: severity points in one step, miss factors after the
  correlations, a last step for the seed of N): an intermediate state is compared when both tools
  have switched the same groups of inputs for the peril.
* Result: 102 comparisons (total mean, AEP 200 and STEC of the catfile at N-1, N, 13 intermediate
  states and the change N − N-1), 0 unexplained, max |z| 2.10
  (`o_py_multiline_migration/yoy_validation/r_parity/yoy_parity.xlsx`; frozen extract in
  `tests/data/r_reference/yoy`).
* Cost: R needs 3 to 11 minutes per peril for its AoC (one full run per step), Python a few seconds.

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
| YOY-027 | N-1 folder with known changes: the analysis finds them, and only them |
| YOY-029 | Each step equal to a standalone run of its inputs |
| YOY-030 | Sensitivity study tool: factor 1 no effect, figures x factor, change at its step, expected directions |
| YOY-028 | Order of the steps (one-off study): same total, effects moved only by interactions |
| PAR-007 | Against the R AoC: N-1 (R N-1 run), N, same intermediate states and change N − N-1 within Monte Carlo noise (7 perils) |

## 10. Questions decided on 2026-12-23

* **Q1. Basis of the figures**: decided 2026-12-23, catfile of every step.
* **Q2. Split and merged LoBs**: decided 2026-12-23, not handled (renames only).
* **Q3. Invalid intermediate inputs**: decided 2026-12-23, merged with the next step.
* **Q4. Method effect settings**: decided 2026-12-23, N-1 run settings.
* **Q5. Renamed LoBs** (Y5): decided 2026-12-23, random numbers addressed by the LoB name (not its
  position); a renamed LoB keeps its N-1 name until step 8 and takes its N name at step 9 (section 5).
  Rule for the entities: keep the LoB names from one year to the next, declare a rename in the
  mapping file; a peril with LoBs removed and LoBs added at once gets the warning YOY-RENAME (an
  undeclared rename would be shown at steps 1 and 9, its changes not isolated).
