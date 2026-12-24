"""Migration phases: which tests prove which phase, and which part of the R tool each phase covers.

Single source of the evidence package (validation/build_evidence_package.py) and of TST-004,
which checks that every test belongs to exactly one phase.

R coverage statuses:
    Migrated              same behaviour in Python, proven by the listed tests
    Replaced              same purpose, new design (the reason is given)
    Fixed                 migrated with an R bug corrected (see validation/docs/r_bugs.md)
    Planned (phase N)     not migrated yet: belongs to a later phase
    Dropped (dead code)   never called by the R tool
    Dropped (decision)    removed on purpose (the decision is given)
"""

R_FUNCTIONS = "R tool, 02_functions/"


def _ids(prefix, numbers):
    return [f"{prefix}-{n:03d}" for n in numbers]


PHASES = [
    {
        "id": 0,
        "name": "Foundation",
        "scope": (
            "Project skeleton: entry point main.py (installs missing packages, no parameter in the code), "
            "package layout, run log, traceable test framework (documented tests, recorded evidence, "
            "test catalogue and reports) and frozen R reference results used by the parity tests."
        ),
        "python": ["main.py", "requirements.txt", "multiline/common/logs.py", "multiline/run/orchestration.py (run, output folder)",
                   "tests/evidence.py", "tests/phases.py", "validation/run_tests.py", "validation/parity/run_r_reference.py",
                   "validation/parity/extract_r_reference.py", "validation/parity/dump_r_fits.R"],
        "tests": _ids("TST", [1, 2, 3, 4]) + _ids("REF", [1, 2]) + _ids("APP", [1, 3]),
        "r_coverage": [
            ("PS6_multiline_main_eframe_Local.R", "library loading", "main.py ensure_dependencies()", "Replaced",
             "missing packages installed from requirements.txt at start", "APP-003"),
            ("PS6_multiline_main_eframe_Local.R", "hard-coded paths, zip / unzip of the inputs",
             "main.py [input folder]; inputs snapshot in the output folder", "Replaced",
             "no path to edit: the input folder is an argument (default ./inputs)", "APP-001, APP-003, APP-005"),
            ("1-initialisation.R", "gc(), initialisation of the I. / O. lists", "Python data model (multiline/common/model.py)",
             "Replaced", "no global state", "APP-003"),
            ("1-generalfunctions.R", "GF_dirOutput (Central and Step0-7 output folders)",
             "run.resolve_output_dir (timestamped run folder)", "Replaced",
             "AoC step folders come with the AoC topic (after the migration)", "APP-005"),
            ("1-generalfunctions.R", "destroy (memory clean-up)", "-", "Dropped (decision)",
             "not needed in Python", "-"),
        ],
        "bugs": [],
    },
    {
        "id": 1,
        "name": "Inputs and checks",
        "scope": (
            "Reading of the input folder: single workbook parameters.xlsx (sheet Run for the run settings, "
            "sheet Perils with one row per peril folder), CSV files in any regional format, R input folders "
            "converted once (convert_r_inputs.py, the run reads the current format only), every input keyed by LoB name, all consistency checks with clear messages, "
            "a faulty peril skipped while the others go on, frequency model of the peril and of each LoB."
        ),
        "python": ["multiline/inputs/parameters.py", "multiline/inputs/reading.py", "multiline/inputs/csv_format.py",
                   "multiline/inputs/checks.py", "multiline/inputs/legacy.py", "multiline/common/issues.py",
                   "multiline/common/referential.py", "multiline/common/model.py",
                   "multiline/frequency/laws.py (peril model, thinning, minimum RP)", "multiline/run/orchestration.py",
                   "templates/make_templates.py", "tool/convert_r_inputs.py"],
        "tests": (_ids("INP", [n for n in range(1, 25) if n != 11]) + _ids("CHK", [n for n in range(1, 27) if n != 16])
                  + _ids("APP", [2, 4, 5, 6, 7]) + _ids("FRQ", [1, 2, 3, 4]) + ["BUG-001"]),
        "r_coverage": [
            ("PS6_multiline_main_eframe_Local.R", "loop over the peril folders, user_choice_parameters.xlsx (cols 1:3)",
             "inputs/parameters.py, inputs/reading.py read_parameters: one row per peril in parameters.xlsx", "Replaced",
             "one workbook for the whole run; a user_choice file is converted once, never read by the run", "INP-012, INP-016, INP-017, INP-019..INP-022, INP-024, CHK-021, CHK-025, CHK-026, APP-002, APP-007"),
            ("PS6_multiline_main_eframe_Local.R", "switch mappings: entity, sub-entity, peril, zone, currency, unit, date format",
             "referential.py (lists, codes) + workbook drop-downs", "Replaced",
             "entity, zone and currency are free values; the peril is checked; legal entity and Billions removed",
             "INP-013..INP-015, INP-023, CHK-019, CHK-024"),
            ("PS6_multiline_main_eframe_Local.R", "input / output CSV format, decimal separator",
             "csv_files.py: separator and decimal detected automatically; outputs always ',' and '.'", "Replaced",
             "nothing to set by the user", "INP-001..INP-010"),
            ("PS6_multiline_main_eframe_Local.R", "target year, AoC_bool", "Run sheet of parameters.xlsx", "Replaced",
             "AoC / YoY itself is a post-migration topic", "INP-016, CHK-023, APP-006"),
            ("1-datatreatment.R", "read Multiline_miss_factors, correlation, Distributions_LoB, scenarios, custom",
             "inputs.read_miss_factors / read_correlation / read_distributions / read_scenarios / read_custom",
             "Migrated", "columns matched by name, not by position", "INP-012, INP-018, CHK-004, CHK-005"),
            ("1-datatreatment.R", "stop: empty data folder; missing correlation / miss factors; no scenarios nor custom",
             "CHK-FILE-MISSING, CHK-PERIL-FOLDER", "Migrated", "message instead of stop(); the other perils go on",
             "CHK-003, CHK-025, APP-004"),
            ("1-datatreatment.R", "stop: number / names of LoBs differ between the files", "CHK-LOB-SETS, CHK-LOB-BOTH, CHK-DUPLICATE-LOB",
             "Migrated", "every difference listed by name", "CHK-002, CHK-006, CHK-007, CHK-008"),
            ("1-datatreatment.R", "LoBs reordered by the correlation matrix, Distributions_LoB read by position",
             "every input keyed by LoB name", "Fixed", "BUG-001", "BUG-001"),
            ("1-datatreatment.R", "PML from Limit, custom PMLs added", "inputs.assemble_peril", "Migrated", "", "INP-012, INP-018"),
            ("1-datatreatment.R", "lines 155-330: AoC N-1 inputs",
             "year-on-year analysis (phase 8)", "Replaced",
             "the year-on-year analysis is asked for in parameters.xlsx; AoC_bool is not converted",
             "YOY-002"),
            ("1-datatreatmentfunctions.R", "treatment.scenarios, apply_filters_scenarios, scenario.check.*, checkLowLevel, checkDateFormat",
             "-", "Dropped (dead code)", "never called by the R tool", "-"),
            ("-", "checks absent from R: correlation shape / symmetry / diagonal / range / PSD, numbers, "
                  "scenario values, feasibility, laws, custom tables, parameters, catfile name",
             "checks.py", "Replaced", "new checks; R failed later or silently", "CHK-001, CHK-005, CHK-009..CHK-015, CHK-017, CHK-018, CHK-020, CHK-022"),
            ("2-fit_frequency_functions.R", "fit.MME.nbinom (Poisson if mean >= variance, else NegBin by moments)",
             "frequency.peril_frequency", "Migrated", "", "FRQ-001"),
            ("2-fit_scenarios.R", "thinning of the peril frequency by the LoB miss factors", "frequency.thin",
             "Migrated", "", "FRQ-002, FRQ-003"),
            ("2-fit_scenarios.R", "minimum return period 1 / P(N >= 1)", "frequency.minimum_return_period",
             "Migrated", "", "FRQ-004"),
            ("1-generalfunctions.R", "Summary_of_Input_parameters.addNew", "report.py (inputs of each peril)",
             "Replaced", "inputs shown in report.html and result_report.xlsx (phase 6)", "RPT-004, RPT-008"),
        ],
        "bugs": ["BUG-001"],
    },
    {
        "id": 2,
        "name": "Distributions",
        "scope": (
            "Severity laws (Lognormal, Weibull, Generalized Pareto, Pareto right truncated, custom table): "
            "cdf, quantile, moments, R and ReMetrica parameters; frequency generating function and its "
            "inverse; OEP curve (loss for a return period and return period of a loss). Migration of "
            "0-DistributionS4.R and of OEP_builder / get.RP.fct, compared with R on 58,417 values."
        ),
        "python": ["multiline/severity/laws.py", "multiline/frequency/laws.py (pgf, inverse, parameters)",
                   "multiline/severity/oep.py",
                   "validation/parity/dump_r_distributions.R", "validation/parity/r_eval_distributions.R", "validation/parity/compare_distributions_with_r.py"],
        "tests": _ids("DST", range(1, 11)) + _ids("FRQ", [5, 6]) + ["PAR-001", "REF-003"] + _ids("BUG", [2, 3, 4]),
        "r_coverage": [
            ("0-DistributionS4.R", "classes lnorm, weibull, GPareto, RTPareto, Custom: get.cdf, get.quantile",
             "distributions.py: cdf, quantile", "Migrated", "accurate formulas near p = 0 and p = 1; cdf clipped to [0, 1]",
             "DST-001, DST-002, DST-004, DST-005, DST-006, DST-007"),
            ("0-DistributionS4.R", "get.mean, get.var", "distributions.py: mean, variance", "Fixed",
             "BUG-002; inf where the moment does not exist; exact custom moments", "DST-003, DST-004, BUG-002"),
            ("0-DistributionS4.R", "get.parameter (R and liability / ReMetrica names)",
             "parameters(), remetrica_parameters()", "Migrated", "", "DST-003"),
            ("0-DistributionS4.R", "invalid parameters", "ValueError naming the law", "Replaced",
             "R accepted invalid parameters silently", "DST-008"),
            ("0-DistributionS4.R", "classes Poisson, NegBin: pgf, inverse pgf, get.mean, get.var, get.parameter",
             "frequency.py", "Fixed", "BUG-004 (NegBin variance)", "FRQ-005, FRQ-006, BUG-004"),
            ("0-DistributionS4.R", "get.quantile(GPareto) below the threshold", "NaN", "Fixed", "BUG-003", "BUG-003, DST-009"),
            ("1-generalfunctions.R", "OEP_builder, get.RP.fct", "oep.oep_loss, oep.oep_return_period", "Migrated",
             "", "DST-009, DST-010, PAR-001"),
            ("0-DistributionS4.R", "get.name, write.distr", "-", "Planned (phase 5)", "outputs", "-"),
            ("0-DistributionS4.R", "get.random.number, is.positive.semi.definite (simulation use)", "-",
             "Planned (phase 4)", "simulation (PSD check already in CHK-CORR-PSD)", "-"),
            ("2-fit_frequency_functions.R", "writeFrequency", "-", "Planned (phase 5)", "outputs", "-"),
            ("0-DistributionS4.R", "fit.MME, fit.MLE, get.L.fct, get.simulated.*, read.distr, get.OEP.table, "
                                   "get.min.RP, qpareto, qgpd, class Pareto",
             "-", "Dropped (dead code)", "never called by the R tool", "-"),
            ("0-DistributionS4.R", "get.quantile(Poisson) S4 method", "-", "Dropped (dead code)",
             "refers to an undefined variable; not used", "-"),
        ],
        "bugs": ["BUG-002", "BUG-003", "BUG-004"],
    },
    {
        "id": 3,
        "name": "Calibration",
        "scope": (
            "Calibration of each LoB: thinned frequency, fit of the four laws (Lognormal, Weibull, "
            "Generalized Pareto, Pareto right truncated) on the two OEP scenarios with the R algorithms "
            "(closed forms, Newton on the GPD shape, Nelder-Mead ported bit for bit from R's optim), "
            "fitting errors as in R, law chosen in Distributions_LoB.csv, custom LoBs with their table. "
            "Failures, scenario gaps and laws unable to reach the PML reported per LoB. Compared with R on "
            "28,800 fits."
        ),
        "python": ["multiline/severity/fitting.py", "multiline/severity/optimizer.py", "multiline/run/orchestration.py (calibration step)",
                   "validation/parity/r_eval_calibration.R", "validation/parity/compare_calibration_with_r.py", "validation/parity/dump_r_calibration.py",
                   "validation/parity/dump_r_optim.R"],
        "tests": _ids("CAL", range(1, 11)) + ["PAR-002", "REF-004"] + _ids("BUG", [5, 6]),
        "r_coverage": [
            ("R base, optim()", "Nelder-Mead (src/appl/optim.c, nmmin)", "optimize.nelder_mead", "Migrated",
             "bit-for-bit port", "CAL-001"),
            ("2-fit_scenarios_poisson.R", "fit.scenariosOEP.FPoisson.LogNormal / Weibull / ParetoRT / GPareto",
             "calibration.fit_poisson_*", "Migrated", "closed forms, Newton, Nelder-Mead fallbacks",
             "CAL-002, CAL-003, CAL-004, CAL-005"),
            ("2-fit_scenarios_negbin.R", "fit.scenariosOEP.BinNeg.LogNormal / Weibull / ParetoRT / GPareto, "
                                         "BN.OEP.Compute",
             "calibration.fit_negbin_*", "Migrated", "", "CAL-002, CAL-003, CAL-004"),
            ("2-fit_scenarios_negbin.R", "fit.scenariosOEP.BinNeg.GPareto: 3-value Nelder-Mead start",
             "2-value start", "Fixed", "BUG-005 (no effect: only reached by infeasible scenarios)", "BUG-005"),
            ("2-fit_scenarios_*.R", "search_xi (Newton on the GPD shape)", "calibration._search_xi", "Migrated",
             "", "CAL-003, CAL-004, CAL-010"),
            ("2-fit_scenarios_*.R", "fitting error (squared return period gaps)", "FitResult.error", "Migrated",
             "kept for display; scenarios judged on the OEP losses (the R error is meaningless for a GPD ending "
             "just above Loss2)", "CAL-005, CAL-010"),
            ("2-fit_scenarios.R", "driver: thinned frequency, 4 fits per LoB, fitting errors, failed fits dropped",
             "calibration.calibrate_lob / calibrate_peril", "Migrated", "failures kept with their reason",
             "CAL-002, CAL-006"),
            ("PS6_multiline_main_eframe_Local.R", "choice of the law per LoB (grep on the model name)",
             "calibrate_lob (law of the LoB, by name)", "Fixed", "BUG-001; a failed chosen law stops the peril "
                                                                 "with a message (R crashed)", "CAL-007, BUG-001"),
            ("-", "warning when the chosen law misses the scenarios", "CAL-SCENARIO-GAP", "Replaced",
             "new (R showed only the fitting error)", "CAL-008"),
            ("-", "warning when the chosen law cannot reach the PML", "CAL-BOUNDED-LAW", "Replaced",
             "new (R said nothing)", "CAL-010"),
            ("2-fit_custom.R", "custom LoB: percentile table, thinned frequency", "calibrate_lob (Custom)",
             "Migrated", "", "CAL-009"),
            ("PS6_multiline_main_eframe_Local.R", "customs_action loop over all LoBs", "LoBs handled by name", "Fixed",
             "BUG-006", "BUG-006"),
            ("2-fit_custom.R", "set.seed(Target.year) in the custom loop", "-", "Dropped (decision)",
             "seed fixed once for the simulation (phase 4)", "-"),
            ("2-fit_scenarios.R", "fitting_errors.csv, option_choices.csv, Severity_<LoB>.csv (write.distr)", "-",
             "Planned (phase 5)", "outputs", "-"),
            ("2-scenarios_graphicalfunctions.R", "trace.scenarios, trace.fitted.models",
             "report.py calibration charts (report.html)", "Replaced",
             "interactive chart per LoB: scenarios, OEP of every fitted law, simulated OEP (phase 6)", "RPT-006"),
            ("0-fit_scenarios.R, 0-fit_custom.R", "AoC N-1 calibration", "-", "Planned (post-migration)",
             "AoC / YoY topic", "-"),
            ("2-fit_scenarios_poisson.R", "fit.scenariosOEP.LPoisson.* (frequency fitted with the severity), "
                                          "fit.scenariosOEP.FPoisson.Custom",
             "-", "Dropped (dead code)", "never called by the R tool", "-"),
            ("2-fit_scenarios_negbin.R", "fit.scenariosOEP.BinNeg.Custom", "-", "Dropped (dead code)",
             "never called (commented out in 2-fit_scenarios.R)", "-"),
        ],
        "bugs": ["BUG-005", "BUG-006"],
    },
    {
        "id": 4,
        "name": "Simulation",
        "scope": (
            "Simulation of the event losses of each peril: number of events per year (Poisson or Negative "
            "Binomial), Gaussian copula between the LoBs (LoBs at 1 sharing a variate, singular matrices "
            "accepted), severity quantiles capped at the PML, miss factors; annual AEP / OEP of the total and "
            "of each LoB with R's quantile type 4; scenario backtest against the exact OEP with a Monte Carlo "
            "band. Statistical parity with R: its test runs and 20 perils x 1,000,000 years run through R's "
            "own simulation function."
        ),
        "python": ["multiline/simulation/", "multiline/run/peril.py (simulation step)", "multiline/run/parallel.py",
                   "validation/parity/r_eval_simulation.R", "validation/parity/compare_simulation_with_r.py", "validation/parity/dump_r_quantiles.R",
                   "validation/parity/extract_r_event_years.py"],
        "tests": _ids("SIM", range(1, 14)) + ["PAR-003", "REF-005", "BUG-007"],
        "r_coverage": [
            ("0-DistributionS4.R", "get.random.number(Poisson / NegBin): rpois, rnbinom", "simulation.simulate_counts",
             "Migrated", "inversion of the frequency cdf, random numbers at fixed addresses (statistical parity)",
             "SIM-001, SIM-011, SIM-012, PAR-003"),
            ("3-random_loss_generatorfunctions.R", "reduce_correlation_matrix (LoBs at 1 share a variate)",
             "simulation.copula_factor", "Migrated", "singular positive semi-definite matrices also accepted "
                                                     "(R's chol() stops)", "SIM-002"),
            ("3-random_loss_generatorfunctions.R", "get_correlated_sample: rnorm, Cholesky, pnorm",
             "simulation.simulate_peril", "Migrated", "", "SIM-002, PAR-003"),
            ("3-random_loss_generatorfunctions.R", "get_multiline_losses: quantile, pmin(PML)",
             "simulation.simulate_peril", "Migrated", "", "SIM-003, SIM-004, SIM-007"),
            ("3-random_loss_generatorfunctions.R", "multiline_losses: miss factors (rbinom), Total_Loss",
             "simulation.simulate_peril, SimulationResult.total", "Migrated", "", "SIM-003, SIM-006"),
            ("3-random_loss_generatorfunctions.R", "get_AEP_OEP (sum / max by year, years without event at 0)",
             "SimulationResult.annual", "Migrated", "", "SIM-006, PAR-003"),
            ("3-random_loss_generator.R", "quantile(type = 4) of the AEP / OEP at RP 1 to 1,000 and 2,000",
             "simulation.r_quantile_type4, curves", "Migrated", "bit-for-bit port", "SIM-005, SIM-006"),
            ("PS6_multiline_main_eframe_Local.R, 3-random_loss_generator.R", "set.seed(Target.year) for every peril",
             "simulation.peril_seed", "Fixed", "BUG-007: one random stream per peril, independent of the year",
             "BUG-007, SIM-009"),
            ("3-random_loss_generator.R", "Scenarios_RP: simulated loss at RP1, RP2, RP 200 (interpolated "
                                          "between integer RPs); theoretical losses at RP 100 / 200 for custom LoBs",
             "simulation.scenario_backtest", "Replaced", "empirical quantile at the exact RP, exact OEP loss, "
                                                         "z-score and 95 % band", "SIM-007, PAR-003"),
            ("3-random_loss_generator.R", "loop adding simulated years (auto_trials, criterion, "
                                          "SMART_trials_incr_plus_1)",
             "SIM-PRECISION", "Replaced", "dead code in R (auto_trials always FALSE); warning when the simulation "
                                          "is too short", "SIM-008"),
            ("3-random_loss_generator.R", "Simulated RPs check, Full simulation size AEP and OEP, "
                                          "Simul. correl. check (CSV)", "-", "Planned (phase 5)",
             "outputs (values computed in phase 4)", "-"),
            ("3-random_loss_generator.R", "downsizing, catfile, full-size catfile, AEP check", "-",
             "Planned (phase 5)", "", "-"),
            ("3-random_loss_generatorfunctions.R", "plot_AEP_OEP, create_STEC_AEP_OEP_per_lob", "-",
             "Planned (phase 5)", "", "-"),
            ("3-random_loss_generator.R", "save.image (RData)", "-", "Dropped (decision)", "RData removed", "-"),
            ("0-random_loss_generator.R", "AoC N-1 simulation", "-", "Planned (post-migration)", "AoC / YoY topic",
             "-"),
        ],
        "bugs": ["BUG-007"],
    },
    {
        "id": 5,
        "name": "Downsizing and outputs",
        "scope": (
            "Downsizing of the full simulation to the ReMetrica catfile (same years, events, event IDs and file "
            "format as R), STEC and AEP / OEP of the catfile, downsizing backtest, and the output files of each "
            "peril (calibration files for ReMetrica, backtests, catfile, optional full-size catfile and plots) "
            "plus summary.xlsx for the run. Exact parity with R on R's own simulations; statistical parity of "
            "the STEC on the R test runs."
        ),
        "python": ["multiline/downsizing/", "multiline/reporting/tables.py", "multiline/reporting/summary.py",
                   "multiline/run/peril.py (downsizing and outputs step)",
                   "multiline/simulation/losses.py (sequential_sums)", "multiline/common/model.py (catfile_lob_names)",
                   "validation/parity/dump_r_downsizing.R", "validation/parity/compare_downsizing_with_r.py",
                   "validation/parity/extract_r_reference.py (remetrica_catfile.csv)"],
        "tests": (_ids("DWN", range(1, 6)) + _ids("OUT", range(1, 5)) + ["PAR-004", "PAR-005", "PAR-006", "REF-006"]
                  + _ids("BUG", [8, 9])),
        "r_coverage": [
            ("3-random_loss_generator.R", "downsizing: order(AEP), one year in k, renumbered years",
             "downsizing.kept_years, build_catfile", "Migrated", "", "DWN-001, DWN-002, PAR-004"),
            ("3-random_loss_generator.R", "catfile events: rowSums > 0, EventID = eventIDmin + i - 1, "
                                          "LoB columns in correlation file order",
             "downsizing.build_catfile, PerilInputs.catfile_lob_names", "Migrated", "", "DWN-002, PAR-004, OUT-003"),
            ("3-random_loss_generator.R", "check of the number of events against eventIDmax (commented out)",
             "CatfileError -> OUT-CATFILE", "Fixed", "an overflow is an error on the peril, never silent",
             "DWN-003, OUT-004"),
            ("3-random_loss_generator.R", "write.csv of the ReMetrica catfile (Remetrica/<year>_<entity>_<legal "
                                          "entity>_<peril>_XX_<currency>_<zone>.csv)",
             "outputs.write_remetrica_catfile, checks.catfile_name", "Migrated",
             "same text as R; legal entity removed from the name (decision)", "OUT-001, OUT-003"),
            ("3-random_loss_generator.R", "fwrite of the full-size catfile",
             "outputs.write_full_size_catfile (Run setting)", "Migrated", "optional, as in R", "OUT-003"),
            ("3-random_loss_generator.R", "Catfile downsizing step - AEP check (total AEP, RPs, mean, sd)",
             "downsizing.downsizing_backtest -> backtests/downsizing.csv", "Migrated",
             "also OEP and every LoB", "PAR-004"),
            ("3-random_loss_generatorfunctions.R", "get_AEP_OEP / create_STEC_AEP_OEP_per_lob: sum of the events "
                                                   "of a year in their order",
             "simulation.sequential_sums", "Migrated", "bit-for-bit", "DWN-004, PAR-005"),
            ("3-random_loss_generatorfunctions.R", "create_STEC_AEP_OEP_per_lob (STEC, catfile AEP / OEP)",
             "downsizing.stec, catfile_curves -> backtests/stec.csv, aep_oep_catfile.csv", "Fixed",
             "BUG-009: the catfile years of the run instead of 50,000", "BUG-009, DWN-005, PAR-005, PAR-006"),
            ("3-random_loss_generator.R", "Simulated RPs check, Full simulation size AEP and OEP, "
                                          "Simul. correl. check (CSV)",
             "backtests/scenarios.csv, aep_oep_full_size.csv, correlations.csv", "Replaced",
             "one file per check, AEP and OEP (R's file held the OEP only), English CSV format", "OUT-003"),
            ("3-random_loss_generatorfunctions.R", "plot_AEP_OEP (jpeg)", "outputs.write_plots (PNG, Run setting)",
             "Replaced", "full simulation against catfile, total and each LoB", "OUT-003"),
            ("0-DistributionS4.R", "get.name, write.distr", "outputs.write_severity (Severity_<LoB>.csv)", "Fixed",
             "BUG-008: one table file per custom LoB, relative name", "OUT-002, BUG-008"),
            ("2-fit_frequency_functions.R", "writeFrequency (Frequency.csv)", "outputs.write_frequency",
             "Migrated", "variance added (BUG-004); English CSV format", "OUT-002"),
            ("2-fit_scenarios.R", "fitting_errors.csv, option_choices.csv", "calibration/fitting_errors.csv",
             "Replaced", "one file for all LoBs (R's global files were overwritten by each LoB)", "OUT-002"),
            ("3-random_loss_generator.R", "save.image (RData)", "-", "Dropped (decision)", "RData removed", "-"),
            ("PS6_multiline_main_eframe_Local.R", "Result Report (Excel)", "report.html, result_report.xlsx",
             "Replaced", "see phase 6", "RPT-004, RPT-008"),
        ],
        "bugs": ["BUG-008", "BUG-009"],
    },
    {
        "id": 6,
        "name": "Automatic report",
        "scope": (
            "Replacement of the R Result Report: one self-contained report.html per run (overview, one section "
            "per peril with key figures, interactive AEP / OEP charts of the catfile against the full "
            "simulation, inputs, calibration chart of every LoB, backtests, checks, model limitations, run "
            "settings; every chart also as a table; light and dark mode; works offline) and one short "
            "result_report.xlsx per downsized peril (style of the AXA nuclear model report, figures in "
            "millions, native chart, chart data in a second sheet). The report only shows figures computed and "
            "proven in phases 2 to 5; a report that cannot be written never stops the run."
        ),
        "python": ["multiline/reporting/content.py", "multiline/reporting/html.py", "multiline/reporting/assets/",
                   "multiline/reporting/excel.py", "multiline/reporting/tables.py (PerilFigures, compute_figures)",
                   "multiline/reporting/reports.py (write_reports)"],
        "tests": _ids("RPT", range(1, 11)),
        "r_coverage": [
            ("4-create_output.R", "copy of the template P_XXX_S6_M_ManMade_Result_report_.xlsx, renamed "
                                  "P_Ren<year>_<peril>_<entity>_S6_M_ManMade_Result_Report.xlsx",
             "report_excel.write_excel_report (<peril>/result_report.xlsx)", "Replaced",
             "built by the code, no template to maintain; the users did not like the R report", "RPT-008"),
            ("Result Report template", "sheet Summary AOP OEP (AEP / OEP at 24 return periods, STEC)",
             "Results section of report.html; RESULTS SUMMARY of result_report.xlsx", "Replaced",
             "same 24 return periods; catfile and full simulation side by side", "RPT-001, RPT-005"),
            ("Result Report template", "sheet Per lob severities-AEP-OEP", "report.html (column choice, "
                                                                             "STEC by column)", "Replaced",
             "every LoB and the total, interactive", "RPT-005"),
            ("Result Report template", "sheet User Inputs, sheet Input_parameters",
             "Inputs of each peril section; INPUTS of result_report.xlsx; Run settings of report.html",
             "Replaced", "", "RPT-004, RPT-008"),
            ("Result Report template", "sheet Backtests (scenarios, correlation, downsizing)",
             "Backtests of each peril section; BACKTESTS of result_report.xlsx", "Replaced",
             "values of the backtest files of phase 5", "RPT-005, RPT-008"),
            ("4-create_output.R", "sheets Raw data and Raw data2 (every result as label / value text)", "-",
             "Dropped (decision)", "no raw data in the report: the values are in the CSV files of the peril "
                                   "(defects in validation/docs/r_bugs.md)", "RPT-008"),
            ("4-create_output.R", "sheet Catfile (copy of the ReMetrica catfile)", "-", "Dropped (decision)",
             "the catfile is its own CSV file", "RPT-008"),
            ("3-random_loss_generator.R", "res_CF_dwnzd_excel and flag_catfile_truncated (catfile copy for the "
                                          "report, cut at 65,534 events)", "-", "Dropped (decision)",
             "no catfile copy in the report (defect in validation/docs/r_bugs.md)", "-"),
            ("0-create_output.R", "AoC Result Report (N-1)", "-", "Planned (post-migration)", "AoC / YoY topic",
             "-"),
        ],
        "bugs": [],
    },
    {
        "id": 7,
        "name": "Finalisation",
        "scope": (
            "Robustness on the entities' Windows PCs (folder names, path length, Excel lock files, output "
            "folder, console, unexpected errors, Python version and package installation, optional "
            "run_multiline.bat launcher), Windows line endings of the catfiles, end-to-end runs on the test "
            "cases and on the real example, final R / Python parity, written list of the differences with R, "
            "code review and documentation."
        ),
        "python": ["main.py (check_python_version, ensure_dependencies)", "run_multiline.bat", ".gitattributes",
                   "multiline/inputs/reading.py (safe_folder_name, peril_folder)",
                   "multiline/common/logs.py (SafeStreamHandler)", "multiline/run/orchestration.py (path lengths, snapshot, safety net)",
                   "multiline/reporting/tables.py (CATFILE_EOL)",
                   "multiline/inputs/reading.py (peril named after the input folder when it is the peril folder)",
                   "validation/parity/run_r_reference.py (input folder outside the repository)",
                   "validation/parity/compare_end_to_end_with_r.py"],
        "tests": _ids("WIN", range(1, 9)) + _ids("E2E", range(1, 4)) + ["APP-008"],
        "r_coverage": [
            ("PS6_multiline_main_eframe_Local.R", "hard-coded Windows paths of the eFrame local runs",
             "main.py [input folder], run_multiline.bat", "Replaced",
             "no path to edit; double-click or drop an input folder on the launcher", "WIN-008"),
            ("3-random_loss_generator.R", "write.csv / fwrite of the catfiles on Windows (CRLF line endings)",
             "outputs.CATFILE_EOL", "Migrated", "same bytes as R on the entities' PCs", "OUT-001, OUT-003"),
            ("PS6_multiline_main_eframe_Local.R", "whole run: loop over the peril folders, calibration, "
                                                  "simulation, downsizing, outputs",
             "run.run", "Migrated", "end-to-end parity on the 3 test cases and the real example "
                                         "(validation/parity/compare_end_to_end_with_r.py)", "E2E-001, E2E-003"),
            ("PS6_multiline_main_eframe_Local.R", "set.seed(Target.year): same results for the same inputs",
             "SIMULATION_SEED", "Fixed", "fixed seed, one stream per peril (BUG-007)", "E2E-002"),
        ],
        "bugs": [],
    },
    {
        "id": 8,
        "name": "Year-on-year analysis",
        "scope": (
            "Post-migration: year-on-year analysis replacing the R AoC (tool/docs/yoy.md). Y1: inputs of the previous "
            "year (current format, an R folder converted once, cell 'Previous year input folder' of the Run "
            "sheet), perils matched "
            "by entity and peril, renamed LoBs through LoB_mapping_previous_year.csv (no split or merge), amounts "
            "converted to the unit of N, same currency required; the N run unaffected. Y2: step engine (steps 0b "
            "to 9, one group of inputs switched per step, common random numbers, invalid mixes deferred to the next "
            "step, unchanged steps not computed, calibration cache, only the changed LoBs resimulated, step 9 = the "
            "N run, run in the worker of the peril after its N outputs). Y3: step 0a, the published figures of "
            "the previous year read in its catfile (found in its output folder, or by content), checked against its "
            "stec.csv (the catfile prevails, warning); method effect 0b - 0a. Y4: outputs: yoy/yoy.csv and "
            "yoy/yoy_changes.csv per peril, sheet YoY of result_report.xlsx (waterfall of the total STEC), tab "
            "Year-on-year of report.html, sheet YoY of summary.xlsx; a run without previous year unchanged. Y5: "
            "validation: N-1 folders with known changes (validation/generators/generate_previous_year_inputs.py), the analysis finds "
            "them and only them; every step equal to a standalone run of its inputs (validation/studies/check_yoy_standalone.py); sensitivity of the effects to one input scaled (validation/studies/study_yoy_sensitivity.py); one-off study of the order of the steps (validation/studies/study_yoy_order.py); comparison "
            "with the R AoC (validation/parity/compare_yoy_with_r.py)."
        ),
        "python": ["multiline/yoy/previous_year.py", "multiline/yoy/steps.py",
                   "multiline/run/orchestration.py (read_previous_year, nested_previous_year)", "multiline/run/peril.py (year_on_year)",
                   "multiline/simulation/losses.py (simulate_peril reuse)",
                   "multiline/inputs/checks.py (scenario_value_problems)", "multiline/reporting/yoy_tables.py",
                   "multiline/reporting/content.py (peril_yoy_report)", "multiline/reporting/excel.py (sheet YoY)",
                   "multiline/reporting/assets/report.js (tab Year-on-year)",
                   "multiline/reporting/summary.py (write_summary, sheet YoY)",
                   "validation/generators/generate_previous_year_inputs.py", "validation/studies/study_yoy_order.py", "validation/parity/compare_yoy_with_r.py",
                   "validation/studies/check_yoy_standalone.py", "validation/studies/study_yoy_sensitivity.py"],
        "tests": _ids("YOY", list(range(1, 31))) + ["PAR-007"],
        "r_coverage": [
            ("1-datatreatment.R", "lines 16-60 and 155-330: copy and reading of the N-1 inputs of the AoC (AoC step folders)",
             "yoy_inputs.load_previous_year", "Replaced",
             "folder given in parameters.xlsx, current format only, perils matched by entity and peril, "
             "renamed LoBs, unit conversion, currency check", "YOY-001..YOY-008"),
            ("0-fit_scenarios.R, 0-fit_custom.R, 0-random_loss_generator.R, 0-create_output.R",
             "AoC steps 0 to 7: N-1 inputs switched step by step, each step refitted, resimulated (own seed) and "
             "written as a full set of outputs", "yoy.run_yoy", "Replaced",
             "one step engine; frequency before severity; common random numbers of the N peril; invalid mixes "
             "deferred; unchanged steps not computed; no outputs per step (figures in memory)",
             "YOY-009..YOY-017, YOY-025"),
            ("0-main_inputs.R", "N-1 figures rebuilt from the Result Report of the previous year (sheets "
                                "Input_parameters and Raw data)", "yoy.published_step", "Replaced",
             "N-1 inputs read from its input folder; published figures read from its catfile (ReMetrica format, "
             "any tool); the R Result Report is not read", "YOY-018..YOY-020"),
            ("AoC Excel template", "AoC results copied by hand from the outputs of every step into an Excel "
                                   "template (waterfall)", "reporting: yoy_tables, excel, html", "Replaced",
             "tables, waterfall sheet, report tab and summary sheet written by the run; a run without previous "
             "year unchanged", "YOY-021..YOY-024, YOY-026"),
            ("PS6_multiline_main_eframe_Local.R, 0-*.R (AoC_bool = Yes)",
             "R AoC run: Step0 (N-1, common LoBs only) to Step7 and Central (N)", "yoy.run_yoy", "Replaced",
             "same states compared (N-1, N, intermediate states with the same inputs switched, change N - N-1): "
             "0 unexplained on 7 perils, max |z| 2.10; R Step0 leaves out the deleted LoBs (validation/docs/r_differences.md)",
             "PAR-007, YOY-027, YOY-028"),
        ],
        "bugs": [],
    },
]


def phase_of_tests():
    """{test id: phase id}; a test listed in two phases appears with the last one (TST-004 catches it)."""
    return {test_id: phase["id"] for phase in PHASES for test_id in phase["tests"]}
