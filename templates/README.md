# Input templates

What an entity copies to build the input folder of a run (see [../tool/README.md](../tool/README.md)).

```
templates/
├── parameters.xlsx          # how to fill (sheet Read me), run settings (sheet Run), one row per peril folder (sheet Perils)
├── peril_folder/            # the files of one peril folder, with 3 example LoBs
│   ├── Distributions_LoB.csv                    # severity law of each scenario LoB
│   ├── Multiline_loss_scenarios.csv             # threshold, two scenarios (RP, loss) and PML of each scenario LoB
│   ├── Multiline_miss_factors.csv               # miss factor of every LoB
│   ├── Multiline_severity_correlation_matrix.csv # correlations between every LoB
│   ├── Multiline_loss_custom.csv                # optional: loss table of the custom LoBs (percentile -> loss)
│   └── LoB_mapping_previous_year.csv            # optional, year-on-year: LoBs renamed since the previous year
├── example_inputs/          # a complete example, ready to run (also the inputs of the tests of tool/tests)
│   ├── previous/            # previous year (N-1) input folder
│   ├── current/             # N input folder; its Run sheet points to ../previous (year-on-year analysis)
│   └── known_changes.csv    # what was changed between the two years, and the step that shows it
└── make_templates.py        # regenerates parameters.xlsx (model owner)
```

## Building an input folder

1. Create the input folder and copy `parameters.xlsx` into it.
2. Create one folder per peril (for example `AXA France/Aviation`) and copy the files of
   `peril_folder/` into it; replace the example LoBs by yours. A LoB is either a scenario LoB
   (a row in `Distributions_LoB.csv` and `Multiline_loss_scenarios.csv`) or a custom LoB (a
   column in `Multiline_loss_custom.csv`); every LoB has a miss factor and a row and a column
   in the correlation matrix. Delete `Multiline_loss_custom.csv` when the peril has no custom
   LoB, and `LoB_mapping_previous_year.csv` when no LoB was renamed.
3. Fill the sheet Run of `parameters.xlsx`, then one row of the sheet Perils per peril
   folder, until both statuses show ✔.
4. To choose the law of each scenario LoB in `Distributions_LoB.csv`, run the decision helper
   (`python main.py path\to\inputs path\to\outputs decision-helper`, see `tool/docs/decision_helper.md`):
   it proposes a law for every LoB and writes a `Distributions_LoB.csv` ready to copy.

The CSV files may use `,` or `;` as separator and `.` or `,` as decimal mark: the tool
detects the format of each file.

## Running the example

From the `tool` folder:

```
python main.py ../templates/example_inputs/previous ../templates/example_inputs/outputs calibration
python main.py ../templates/example_inputs/current ../templates/example_inputs/outputs calibration
```

The second run holds the year-on-year analysis from the previous year to N. Without the
output folder of the previous year run, the published figures of the previous year (step 0a)
are not shown: give the `inputs_snapshot` folder of the previous year run as "Previous year
input folder" (sheet Run) to get them. The year-on-year analysis of AXA UK/Aviation shows every
kind of change listed in `known_changes.csv`, including a renamed LoB.

The tests of the tool (`tool/tests`) run this example. A change of its files changes the frozen
results of the non-regression test: run it, and freeze the new results only when the change is
intended (`python tests/test_regression.py --update` from the `tool` folder).
